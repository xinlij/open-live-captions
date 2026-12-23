"""Client for SGLang-Omni's realtime transcription WebSocket.

Protocol: ``/v1/realtime?intent=transcription``, mono 16 kHz PCM16 in, whole
segment hypotheses out. A partial replaces the previous text of its segment.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

import aiohttp

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
BYTES_PER_SECOND = SAMPLE_RATE * 2
DEFAULT_ASR_URL = "ws://127.0.0.1:8000/v1/realtime?intent=transcription"

_HANDSHAKE_TIMEOUT_S = 10.0


class AsrError(Exception):
    """The speech recognition server refused or dropped the session."""


@dataclass(frozen=True, slots=True)
class AsrSettings:
    url: str = DEFAULT_ASR_URL
    language: str | None = None
    decode_interval_ms: int = 500
    silence_ms: int = 500

    def session_update(self) -> dict[str, object]:
        session: dict[str, object] = {
            "decode_interval_ms": self.decode_interval_ms,
            "turn_detection": {
                "type": "server_vad",
                # The server requires the padding to fit inside the silence window.
                "prefix_padding_ms": min(300, self.silence_ms - 100),
                "silence_duration_ms": self.silence_ms,
            },
        }
        if self.language:
            session["language"] = self.language
        return {"type": "session.update", "session": session}


@dataclass(frozen=True, slots=True)
class SegmentUpdate:
    segment_id: int
    text: str
    is_final: bool
    start_ms: int
    end_ms: int


class AsrSession:
    """One recognition stream. Use :meth:`connect` to open it."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self._ws = ws

    @classmethod
    async def connect(
        cls, http: aiohttp.ClientSession, settings: AsrSettings
    ) -> AsrSession:
        try:
            ws = await http.ws_connect(
                settings.url,
                heartbeat=20,
                timeout=aiohttp.ClientWSTimeout(ws_close=2),
            )
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            raise AsrError(f"cannot reach the ASR server: {exc}") from exc
        session = cls(ws)
        try:
            await session._expect("session.created")
            await ws.send_json(settings.session_update())
            await session._expect("session.updated")
        except BaseException:
            await ws.close()
            raise
        return session

    async def _expect(self, event_type: str) -> None:
        try:
            event = await self._receive(timeout=_HANDSHAKE_TIMEOUT_S)
        except TimeoutError as exc:
            raise AsrError(f"timed out waiting for {event_type}") from exc
        if event is None:
            raise AsrError(f"connection closed while waiting for {event_type}")
        if event.get("type") == "error":
            raise AsrError(_error_message(event))
        if event.get("type") != event_type:
            raise AsrError(f"expected {event_type}, got {event.get('type')}")

    async def _receive(self, timeout: float | None = None) -> dict | None:
        """Return the next JSON event, or None once the socket is closed."""
        message = await self._ws.receive(timeout=timeout)
        if message.type is not aiohttp.WSMsgType.TEXT:
            return None
        try:
            event = json.loads(message.data)
        except ValueError as exc:
            raise AsrError("the ASR server sent invalid JSON") from exc
        if not isinstance(event, dict):
            raise AsrError("the ASR server sent an unexpected message")
        return event

    async def send(self, pcm: bytes) -> None:
        await self._send(
            {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            }
        )

    async def finish(self) -> None:
        """Flush the open segment and ask the server to complete the stream."""
        await self._send({"type": "input_audio_buffer.commit"})
        await self._send({"type": "transcription.done"})

    async def _send(self, event: dict[str, object]) -> None:
        try:
            await self._ws.send_json(event)
        except (ConnectionError, aiohttp.ClientError) as exc:
            raise AsrError("the ASR connection was lost") from exc

    async def updates(self) -> AsyncIterator[SegmentUpdate]:
        """Yield updates until the stream completes.

        Raises AsrError if the connection ends before the server completes it.
        """
        while True:
            event = await self._receive()
            if event is None:
                raise AsrError("the ASR connection was lost")
            kind = event.get("type")
            if kind == "transcription.segment":
                yield _segment_update(event)
            elif kind == "transcription.completed":
                return
            elif kind == "error":
                # One failed decode does not end the session.
                logger.warning("ASR server error: %s", _error_message(event))

    async def close(self) -> None:
        await self._ws.close()


def _segment_update(event: dict) -> SegmentUpdate:
    try:
        return SegmentUpdate(
            segment_id=event["segment_id"],
            text=event["text"].strip(),
            is_final=event["is_final"],
            start_ms=event["audio_start_ms"],
            end_ms=event["audio_end_ms"],
        )
    except (KeyError, AttributeError) as exc:
        raise AsrError("the ASR server sent an unexpected segment") from exc


def _error_message(event: dict) -> str:
    error = event.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "unknown error")
    return "unknown error"
