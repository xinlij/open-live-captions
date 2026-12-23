"""A stand-in for SGLang-Omni's realtime transcription endpoint.

It speaks the same protocol and finds speech by loudness, but the text is
scripted. It does not recognize anything. Run it to work on the web pages
without a GPU:

    python tests/fake_asr.py
"""

from __future__ import annotations

import array
import base64
import json

from aiohttp import WSMsgType, web

SCRIPT = [
    "Good morning everyone, and welcome to today's class.",
    "We are going to talk about how plants turn sunlight into energy.",
    "Please raise your hand if you have a question.",
    "The key word to remember is photosynthesis.",
]
LOUD = 500


class FakeAsr:
    """``drop_after`` closes a connection, once, after that many audio packets."""

    def __init__(self, drop_after: int | None = None) -> None:
        self.drop_after = drop_after
        self.connections = 0
        self.session_updates: list[dict] = []
        self.audio = bytearray()

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/v1/realtime", self.handle)
        return app

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        assert request.query["intent"] == "transcription"
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        await ws.send_json({"type": "session.created", "session": {}})

        interval_ms, silence_ms = 2000, 500
        now_ms = packets = quiet_ms = next_partial_ms = 0
        segment_id, start_ms = -1, None
        finals: list[str] = []

        async def emit(is_final: bool) -> None:
            text = SCRIPT[segment_id % len(SCRIPT)]
            if is_final:
                finals.append(text)
            else:
                spoken = text.split()
                text = " ".join(spoken[: max(1, (now_ms - start_ms) // 300)])
            await ws.send_json(
                {
                    "type": "transcription.segment",
                    "segment_id": segment_id,
                    "audio_start_ms": start_ms,
                    "audio_end_ms": now_ms,
                    "text": text,
                    "is_final": is_final,
                    "language": "English",
                }
            )

        async for message in ws:
            if message.type is not WSMsgType.TEXT:
                break
            event = json.loads(message.data)
            if event["type"] == "session.update":
                self.session_updates.append(event["session"])
                interval_ms = event["session"]["decode_interval_ms"]
                silence_ms = event["session"]["turn_detection"]["silence_duration_ms"]
                await ws.send_json({"type": "session.updated", "session": {}})
            elif event["type"] == "input_audio_buffer.append":
                pcm = base64.b64decode(event["audio"])
                self.audio += pcm
                packets += 1
                if packets == self.drop_after:
                    self.drop_after = None
                    await ws.close()
                    break
                samples = array.array("h", pcm)
                packet_ms = len(samples) // 16
                now_ms += packet_ms
                if max(samples, default=0) > LOUD:
                    quiet_ms = 0
                    if start_ms is None:
                        segment_id += 1
                        start_ms = now_ms - packet_ms
                        next_partial_ms = start_ms + interval_ms
                elif start_ms is not None:
                    quiet_ms += packet_ms
                if start_ms is None:
                    continue
                if quiet_ms >= silence_ms:
                    await emit(is_final=True)
                    start_ms, quiet_ms = None, 0
                elif now_ms >= next_partial_ms:
                    next_partial_ms += interval_ms
                    await emit(is_final=False)
            elif event["type"] == "input_audio_buffer.commit":
                if start_ms is not None:
                    await emit(is_final=True)
                    start_ms = None
            elif event["type"] == "transcription.done":
                await ws.send_json(
                    {"type": "transcription.completed", "text": " ".join(finals)}
                )
                await ws.close()
        return ws


if __name__ == "__main__":
    print("Fake ASR: captions are scripted, not recognized speech.")
    web.run_app(FakeAsr().app(), host="127.0.0.1", port=8000)
