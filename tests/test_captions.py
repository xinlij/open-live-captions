from open_live_captions.asr import SegmentUpdate
from open_live_captions.captions import CaptionLog


def update(segment_id, text, *, final=False, start=0, end=1000):
    return SegmentUpdate(segment_id, text, final, start, end)


def texts(log):
    return [(c["text"], c["final"]) for c in log.snapshot()]


def test_partials_replace_each_other_until_final():
    log = CaptionLog()
    [first] = log.apply(update(0, "hello wor"))
    [second] = log.apply(update(0, "hello world", final=True))
    assert first["id"] == second["id"]
    assert (first["final"], second["final"]) == (False, True)
    assert texts(log) == [("hello world", True)]


def test_empty_final_removes_the_partial():
    log = CaptionLog()
    [shown] = log.apply(update(0, "uh"))
    assert log.apply(update(0, "", final=True)) == [{"type": "remove", "id": 0}]
    assert shown["id"] == 0
    assert texts(log) == []


def test_empty_updates_without_a_caption_are_ignored():
    log = CaptionLog()
    assert log.apply(update(0, "")) == []
    assert log.apply(update(0, "", final=True)) == []


def test_a_segment_that_never_got_a_final_keeps_its_last_text():
    log = CaptionLog()
    log.apply(update(0, "first"))
    log.apply(update(1, "second"))
    assert texts(log) == [("first", True), ("second", False)]


def test_a_new_connection_reuses_segment_ids_without_overwriting():
    log = CaptionLog()
    log.apply(update(0, "before", final=True, start=0, end=900))
    log.notice("interrupted", at_ms=1000)
    log.begin_stream(offset_ms=5000)
    log.apply(update(0, "after", final=True, start=100, end=900))
    captions = log.snapshot()
    assert [c["text"] for c in captions] == ["before", "interrupted", "after"]
    assert (captions[2]["start_ms"], captions[2]["end_ms"]) == (5100, 5900)


def test_snapshot_limit_keeps_the_latest():
    log = CaptionLog()
    for i in range(5):
        log.apply(update(i, str(i), final=True))
    assert [c["text"] for c in log.snapshot(limit=2)] == ["3", "4"]
