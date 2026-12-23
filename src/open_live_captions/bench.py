"""Measure caption lag, and word error rate, by streaming a WAV file live."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import time
import wave
from pathlib import Path

import aiohttp

from .__main__ import add_asr_arguments, asr_settings
from .asr import BYTES_PER_SECOND, SAMPLE_RATE, AsrError, AsrSession, AsrSettings

_CHUNK_S = 0.1


def read_pcm16(path: Path) -> bytes:
    with wave.open(str(path), "rb") as audio:
        shape = (audio.getnchannels(), audio.getsampwidth(), audio.getframerate())
        if shape != (1, 2, SAMPLE_RATE):
            raise ValueError(f"{path} must be mono 16-bit 16 kHz WAV")
        return audio.readframes(audio.getnframes())


def words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        raise ValueError("the reference transcript has no words")
    row = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, 1):
        previous, row[0] = row[0], i
        for j, hyp_word in enumerate(hyp, 1):
            previous, row[j] = (
                row[j],
                min(row[j] + 1, row[j - 1] + 1, previous + (ref_word != hyp_word)),
            )
    return row[-1] / len(ref)


def percentiles(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    return {"p50_ms": round(statistics.median(ordered)), "p95_ms": round(p95)}


async def measure(pcm: bytes, settings: AsrSettings) -> dict[str, object]:
    """Stream ``pcm`` at speaking speed.

    Lag is the time from when the last audio a caption covers was spoken to
    when the caption arrived.
    """
    chunk_bytes = int(_CHUNK_S * BYTES_PER_SECOND)
    partial_lags: list[float] = []
    final_lags: list[float] = []
    finals: list[str] = []
    async with aiohttp.ClientSession() as http:
        session = await AsrSession.connect(http, settings)
        started = time.monotonic()

        async def speak() -> None:
            for index, start in enumerate(range(0, len(pcm), chunk_bytes)):
                chunk = pcm[start : start + chunk_bytes]
                # A chunk can only be sent once all of it has been spoken.
                spoken_at = index * _CHUNK_S + len(chunk) / BYTES_PER_SECOND
                await asyncio.sleep(max(0, started + spoken_at - time.monotonic()))
                await session.send(chunk)
            await session.finish()

        speaker = asyncio.create_task(speak())
        try:
            async for update in session.updates():
                lag = (time.monotonic() - started) * 1000 - update.end_ms
                (final_lags if update.is_final else partial_lags).append(lag)
                if update.is_final and update.text:
                    finals.append(update.text)
            await speaker
        finally:
            speaker.cancel()
            await asyncio.gather(speaker, return_exceptions=True)
            await session.close()
    return {
        "audio_s": round(len(pcm) / BYTES_PER_SECOND, 2),
        "decode_interval_ms": settings.decode_interval_ms,
        "silence_ms": settings.silence_ms,
        "partial_lag": percentiles(partial_lags),
        "final_lag": percentiles(final_lags),
        "transcript": " ".join(finals),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="open-live-captions-bench", description=__doc__
    )
    parser.add_argument("audio", type=Path, help="mono 16-bit 16 kHz WAV file")
    parser.add_argument(
        "--reference", type=Path, help="text file with the correct transcript"
    )
    add_asr_arguments(parser)
    args = parser.parse_args()
    try:
        report = asyncio.run(measure(read_pcm16(args.audio), asr_settings(args)))
        if args.reference:
            reference = args.reference.read_text(encoding="utf-8")
            wer = word_error_rate(reference, str(report["transcript"]))
            report["word_error_rate"] = round(wer, 4)
    except (AsrError, OSError, ValueError, wave.Error) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
