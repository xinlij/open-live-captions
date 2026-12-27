import asyncio

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer
from fake_asr import SCRIPT, FakeAsr

from open_live_captions import qr, server
from open_live_captions.asr import AsrSettings
from open_live_captions.server import AudioFeed, ServerSettings, create_app

LOUD = b"\x00\x20" * 1600  # 100 ms
QUIET = b"\x00\x00" * 1600


@pytest.fixture
async def start():
    """Start the app against a fake ASR server."""
    running = []

    async def _start(asr=None):
        asr_server = TestServer((asr or FakeAsr()).app())
        await asr_server.start_server()
        running.append(asr_server)
        settings = ServerSettings(
            asr=AsrSettings(
                url=str(asr_server.make_url("/v1/realtime?intent=transcription")),
                language="English",
                decode_interval_ms=200,
            ),
            host_key="host",
            view_key="view",
            retry_delay_s=0.01,
        )
        client = TestClient(TestServer(create_app(settings)))
        await client.start_server()
        running.insert(0, client)
        return client

    yield _start
    for item in running:
        await item.close()


async def read_until(ws, condition):
    events = []
    async with asyncio.timeout(5):
        while not events or not condition(events[-1]):
            events.append(await ws.receive_json())
    return events


def state(name):
    return lambda event: event["type"] == "status" and event["state"] == name


def final_caption(event):
    return event["type"] == "caption" and event["final"]


async def test_audio_becomes_captions_for_every_viewer(start):
    asr = FakeAsr()
    client = await start(asr)
    viewers = [await client.ws_connect("/ws/view?key=view") for _ in range(2)]
    host = await client.ws_connect("/ws/host?key=host")
    for chunk in [LOUD] * 10 + [QUIET] * 6:
        await host.send_bytes(chunk)
    for viewer in viewers:
        events = await read_until(viewer, final_caption)
        captions = [e for e in events if e["type"] == "caption"]
        assert captions[-1]["text"] == SCRIPT[0]
        assert len(captions) > 1 and not captions[0]["final"]
    assert asr.audio == LOUD * 10 + QUIET * 6
    assert asr.session_updates == [
        {
            "language": "English",
            "decode_interval_ms": 200,
            "turn_detection": {
                "type": "server_vad",
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
        }
    ]


async def test_stop_captions_the_last_words(start):
    client = await start()
    viewer = await client.ws_connect("/ws/view?key=view")
    host = await client.ws_connect("/ws/host?key=host")
    for _ in range(5):
        await host.send_bytes(LOUD)
    await host.send_json({"type": "stop"})
    assert (await host.receive()).type is aiohttp.WSMsgType.CLOSE
    events = await read_until(viewer, state("live"))
    events += await read_until(viewer, state("idle"))
    assert [e["text"] for e in events if final_caption(e)] == [SCRIPT[0]]


async def test_lost_asr_connection_is_reported_and_recovers(start):
    asr = FakeAsr(drop_after=5)
    client = await start(asr)
    viewer = await client.ws_connect("/ws/view?key=view")
    host = await client.ws_connect("/ws/host?key=host")
    for _ in range(5):
        await host.send_bytes(LOUD)
    events = await read_until(viewer, state("reconnecting"))
    # The partial that was on screen stays, followed by a notice.
    captions = {e["id"]: e for e in events if e["type"] == "caption"}
    assert [c["kind"] for c in captions.values()] == ["speech", "notice"]
    assert all(c["final"] for c in captions.values())

    await read_until(viewer, state("live"))
    for chunk in [LOUD] * 5 + [QUIET] * 6:
        await host.send_bytes(chunk)
    events = await read_until(viewer, final_caption)
    assert events[-1]["id"] == 2
    assert asr.connections == 2


async def test_late_viewer_gets_earlier_captions(start):
    client = await start()
    early = await client.ws_connect("/ws/view?key=view")
    host = await client.ws_connect("/ws/host?key=host")
    for chunk in [LOUD] * 5 + [QUIET] * 6:
        await host.send_bytes(chunk)
    await read_until(early, final_caption)
    late = await client.ws_connect("/ws/view?key=view")
    snapshot = await late.receive_json()
    assert snapshot["type"] == "snapshot"
    assert [c["text"] for c in snapshot["captions"]] == [SCRIPT[0]]
    assert snapshot["status"]["state"] == "live"


async def test_only_one_host_at_a_time(start):
    client = await start()
    first = await client.ws_connect("/ws/host?key=host")
    assert (await client.get("/ws/host?key=host")).status == 409
    await first.close()
    async with asyncio.timeout(5):
        while client.app[server.ROOM].host_connected:
            await asyncio.sleep(0.01)
    await client.ws_connect("/ws/host?key=host")


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/ws/host", 403),
        ("/ws/host?key=view", 403),
        ("/ws/view?key=wrong", 403),
        ("/api/host-config?key=view", 403),
        ("/api/host-config?key=%C3%A9", 403),
        ("/api/host-config?key=host", 200),
        ("/api/qr/view.svg?key=view", 403),
        ("/api/qr/view.svg?key=host", 404),
        ("/api/qr/other.svg?key=host", 404),
        ("/", 200),
        ("/view", 200),
        ("/static/captions.js", 200),
    ],
)
async def test_access(start, path, status):
    client = await start()
    response = await client.get(path)
    assert response.status == status
    if status == 200:
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]


async def test_links_and_qr_codes_use_the_public_address():
    settings = ServerSettings(
        host_key="host", view_key="view", public_url="https://captions.example"
    )
    async with TestClient(TestServer(create_app(settings))) as client:
        config = await (await client.get("/api/host-config?key=host")).json()
        assert config["view_link"] == "https://captions.example/view?key=view"
        assert config["host_link"] == "https://captions.example/?key=host"
        for page in ("view", "host"):
            response = await client.get(f"/api/qr/{page}.svg?key=host")
            assert response.content_type == "image/svg+xml"
            assert await response.text() == qr.svg(config[f"{page}_link"])


async def test_odd_length_audio_is_rejected(start):
    client = await start()
    host = await client.ws_connect("/ws/host?key=host")
    await host.send_bytes(b"\x00")
    message = await host.receive()
    assert message.type is aiohttp.WSMsgType.CLOSE and message.data == 1003


async def test_slow_viewer_is_dropped_without_blocking_others():
    room = server.CaptionRoom(ServerSettings())
    slow, fast = server.Viewer(), server.Viewer()
    room.viewers |= {slow, fast}
    for i in range(server._MAX_QUEUED_EVENTS + 1):
        room.publish([{"n": i}])
        assert fast.events.get_nowait() == {"n": i}
    assert room.viewers == {fast}


async def test_audio_feed_drops_the_oldest_audio(monkeypatch):
    monkeypatch.setattr(server, "_MAX_QUEUED_AUDIO_BYTES", 4)
    feed = AudioFeed()
    for chunk in (b"aa", b"bb", b"cc"):
        feed.put(chunk)
    feed.close()
    assert [await feed.get() for _ in range(3)] == [b"bb", b"cc", None]
