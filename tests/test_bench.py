import pytest
from aiohttp.test_utils import TestServer
from fake_asr import SCRIPT, FakeAsr

from open_live_captions.asr import AsrError, AsrSettings
from open_live_captions.bench import measure, word_error_rate


@pytest.mark.parametrize(
    ("hypothesis", "expected"),
    [
        ("The cat, sat down.", 0),
        ("the cat sat", 0.25),
        ("the dog sat down", 0.25),
        ("the cat sat right down", 0.25),
        ("", 1),
    ],
)
def test_word_error_rate(hypothesis, expected):
    assert word_error_rate("the cat sat down", hypothesis) == expected


async def test_measure_reports_lag_and_transcript():
    async with TestServer(FakeAsr().app()) as asr:
        settings = AsrSettings(
            url=str(asr.make_url("/v1/realtime?intent=transcription")),
            decode_interval_ms=200,
        )
        report = await measure(b"\x00\x20" * 8000, settings)
    assert report["transcript"] == SCRIPT[0]
    assert report["audio_s"] == 0.5
    # The fake server answers at once, so any real lag would be a clock error.
    assert -5 <= report["partial_lag"]["p50_ms"] < 80


async def test_measure_fails_when_the_server_is_unreachable():
    with pytest.raises(AsrError):
        await measure(b"", AsrSettings(url="ws://127.0.0.1:9/v1/realtime"))
