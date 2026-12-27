"""Web server: takes audio from one host page, sends captions to every viewer."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
from aiohttp import web

from . import qr
from .asr import BYTES_PER_SECOND, AsrError, AsrSession, AsrSettings
from .captions import CaptionLog

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"

_MAX_AUDIO_MESSAGE_BYTES = BYTES_PER_SECOND  # one second
_MAX_QUEUED_AUDIO_BYTES = 10 * BYTES_PER_SECOND
_MAX_QUEUED_EVENTS = 256
_VIEWER_HISTORY = 200
_DRAIN_TIMEOUT_S = 15.0
_MAX_RETRY_DELAY_S = 10.0

_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


@dataclass(frozen=True, slots=True)
class ServerSettings:
    asr: AsrSettings = field(default_factory=AsrSettings)
    # Separate keys: a viewer link must not let anyone send audio.
    host_key: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    view_key: str = field(default_factory=lambda: secrets.token_urlsafe(8))
    # Base URL that viewers on other devices can reach, if there is one.
    public_url: str | None = None
    retry_delay_s: float = 0.5

    def link(self, page: str) -> str | None:
        """The link other devices use to open the "view" or "host" page."""
        if self.public_url is None:
            return None
        path = (
            f"/view?key={self.view_key}" if page == "view" else f"/?key={self.host_key}"
        )
        return self.public_url + path


class AudioFeed:
    """Audio waiting for the ASR server. Drops the oldest audio when it is full."""

    def __init__(self) -> None:
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._ready = asyncio.Event()
        self._closed = asyncio.Event()

    def put(self, chunk: bytes) -> None:
        self._chunks.append(chunk)
        self._size += len(chunk)
        while self._size > _MAX_QUEUED_AUDIO_BYTES:
            self._size -= len(self._chunks.popleft())
        self._ready.set()

    async def get(self) -> bytes | None:
        """Return the next chunk, or None once the feed is closed and empty."""
        while not self._chunks:
            if self._closed.is_set():
                return None
            self._ready.clear()
            await self._ready.wait()
        chunk = self._chunks.popleft()
        self._size -= len(chunk)
        return chunk

    def clear(self) -> None:
        self._chunks.clear()
        self._size = 0

    def close(self) -> None:
        self._closed.set()
        self._ready.set()

    async def closed_within(self, seconds: float) -> bool:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._closed.wait(), seconds)
        return self._closed.is_set()


class Viewer:
    def __init__(self) -> None:
        self.events: asyncio.Queue[dict | None] = asyncio.Queue(_MAX_QUEUED_EVENTS)

    def offer(self, event: dict) -> bool:
        try:
            self.events.put_nowait(event)
        except asyncio.QueueFull:
            return False
        return True


class CaptionRoom:
    """Shared state of one captioned event."""

    def __init__(self, settings: ServerSettings) -> None:
        self.settings = settings
        self.log = CaptionLog()
        self.viewers: set[Viewer] = set()
        self.status = {"type": "status", "state": "idle", "detail": ""}
        self.host_connected = False
        self._started_at: float | None = None

    def publish(self, events: list[dict]) -> None:
        for event in events:
            for viewer in list(self.viewers):
                if not viewer.offer(event):
                    # Too slow to keep up. It reconnects and gets a snapshot.
                    self.viewers.discard(viewer)
                    viewer.events.get_nowait()
                    viewer.events.put_nowait(None)

    def set_status(self, state: str, detail: str = "") -> None:
        status = {"type": "status", "state": state, "detail": detail}
        if status != self.status:
            self.status = status
            self.publish([status])

    def _elapsed_ms(self) -> int:
        if self._started_at is None:
            self._started_at = time.monotonic()
        return int((time.monotonic() - self._started_at) * 1000)

    async def relay(self, http: aiohttp.ClientSession, feed: AudioFeed) -> None:
        """Caption the feed until it closes, reconnecting when the ASR drops."""
        base_delay = self.settings.retry_delay_s
        delay = base_delay
        self.set_status("connecting")
        try:
            while True:
                was_live = False
                try:
                    session = await AsrSession.connect(http, self.settings.asr)
                    was_live = True
                    delay = base_delay
                    await self._run_session(session, feed)
                    return
                except AsrError as exc:
                    logger.warning("%s", exc)
                    if was_live:
                        self.publish(
                            self.log.notice(
                                "Captions were interrupted. Some speech is missing.",
                                self._elapsed_ms(),
                            )
                        )
                    self.set_status("reconnecting", str(exc))
                if await feed.closed_within(delay):
                    return
                # Captions that arrive long after the speech only add confusion.
                feed.clear()
                delay = min(delay * 2, _MAX_RETRY_DELAY_S)
        finally:
            self.publish(self.log.close_open())
            self.set_status("idle")

    async def _run_session(self, session: AsrSession, feed: AudioFeed) -> None:
        async def pump() -> None:
            with contextlib.suppress(AsrError):  # updates() reports the loss
                while (chunk := await feed.get()) is not None:
                    await session.send(chunk)
                await session.finish()

        self.publish(self.log.begin_stream(self._elapsed_ms()))
        self.set_status("live")
        sender = asyncio.create_task(pump())
        try:
            async for update in session.updates():
                self.publish(self.log.apply(update))
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
            await session.close()


ROOM = web.AppKey("room", CaptionRoom)
HTTP = web.AppKey("http", aiohttp.ClientSession)
SOCKETS = web.AppKey("sockets", set[web.WebSocketResponse])


def _has_key(request: web.Request, *accepted: str) -> bool:
    given = request.query.get("key", "").encode()
    return any(secrets.compare_digest(given, key.encode()) for key in accepted)


def _page(name: str):
    async def handler(request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / name)

    return handler


async def host_config(request: web.Request) -> web.Response:
    settings = request.app[ROOM].settings
    if not _has_key(request, settings.host_key):
        raise web.HTTPForbidden
    return web.json_response(
        {
            "view_key": settings.view_key,
            "view_link": settings.link("view"),
            "host_link": settings.link("host"),
        }
    )


async def link_qr(request: web.Request) -> web.Response:
    settings = request.app[ROOM].settings
    if not _has_key(request, settings.host_key):
        raise web.HTTPForbidden
    link = settings.link(request.match_info["page"])
    if link is None:
        raise web.HTTPNotFound
    try:
        image = qr.svg(link)
    except ValueError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    return web.Response(text=image, content_type="image/svg+xml")


async def view_socket(request: web.Request) -> web.WebSocketResponse:
    room = request.app[ROOM]
    settings = room.settings
    if not _has_key(request, settings.view_key, settings.host_key):
        raise web.HTTPForbidden
    is_host = _has_key(request, settings.host_key)
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1024)
    await ws.prepare(request)
    request.app[SOCKETS].add(ws)

    viewer = Viewer()
    viewer.offer(
        {
            "type": "snapshot",
            "captions": room.log.snapshot(None if is_host else _VIEWER_HISTORY),
            "status": room.status,
        }
    )
    room.viewers.add(viewer)

    async def write() -> None:
        with contextlib.suppress(ConnectionError):
            while (event := await viewer.events.get()) is not None:
                await ws.send_json(event)
        await ws.close()

    writer = asyncio.create_task(write())
    try:
        async for _ in ws:  # viewers have nothing to say; this waits for close
            pass
    finally:
        request.app[SOCKETS].discard(ws)
        room.viewers.discard(viewer)
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)
    return ws


async def host_socket(request: web.Request) -> web.WebSocketResponse:
    room = request.app[ROOM]
    if not _has_key(request, room.settings.host_key):
        raise web.HTTPForbidden
    if room.host_connected:
        raise web.HTTPConflict(text="Another host is already sending audio.")
    room.host_connected = True
    feed = AudioFeed()
    relay = None
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=_MAX_AUDIO_MESSAGE_BYTES)
    try:
        await ws.prepare(request)
        request.app[SOCKETS].add(ws)
        relay = asyncio.create_task(room.relay(request.app[HTTP], feed))
        async for message in ws:
            if message.type is aiohttp.WSMsgType.BINARY:
                if len(message.data) % 2:
                    await ws.close(code=1003, message=b"expected PCM16 audio")
                    break
                feed.put(message.data)
            elif message.type is aiohttp.WSMsgType.TEXT:
                if _is_stop(message.data):
                    break
        feed.close()
        # Let the last words arrive before reporting that captioning stopped.
        try:
            await asyncio.wait_for(relay, _DRAIN_TIMEOUT_S)
        except TimeoutError:
            logger.warning("the ASR server did not finish in time")
        await ws.close()
        return ws
    finally:
        if relay is not None:
            relay.cancel()
            await asyncio.gather(relay, return_exceptions=True)
        request.app[SOCKETS].discard(ws)
        room.host_connected = False


def _is_stop(data: str) -> bool:
    try:
        event = json.loads(data)
    except ValueError:
        return False
    return isinstance(event, dict) and event.get("type") == "stop"


async def _http_client(app: web.Application):
    async with aiohttp.ClientSession() as session:
        app[HTTP] = session
        yield


async def _close_sockets(app: web.Application) -> None:
    await asyncio.gather(
        *(ws.close(code=aiohttp.WSCloseCode.GOING_AWAY) for ws in list(app[SOCKETS]))
    )


async def _add_security_headers(
    request: web.Request, response: web.StreamResponse
) -> None:
    response.headers.update(_SECURITY_HEADERS)


def create_app(settings: ServerSettings) -> web.Application:
    app = web.Application()
    app[ROOM] = CaptionRoom(settings)
    app[SOCKETS] = set()
    app.cleanup_ctx.append(_http_client)
    app.on_shutdown.append(_close_sockets)
    app.on_response_prepare.append(_add_security_headers)
    app.router.add_get("/", _page("host.html"))
    app.router.add_get("/view", _page("view.html"))
    app.router.add_get("/api/host-config", host_config)
    app.router.add_get("/api/qr/{page:view|host}.svg", link_qr)
    app.router.add_get("/ws/host", host_socket)
    app.router.add_get("/ws/view", view_socket)
    app.router.add_static("/static", STATIC_DIR)
    return app
