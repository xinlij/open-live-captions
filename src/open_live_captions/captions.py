"""The caption log: turns ASR segment updates into viewer events."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass

from .asr import SegmentUpdate


@dataclass(slots=True)
class Caption:
    id: int
    kind: str  # "speech", or "notice" for messages about the captions themselves
    text: str
    final: bool
    start_ms: int
    end_ms: int


class CaptionLog:
    """Captions of one event, across any number of ASR connections.

    Segment ids restart with each connection, so the log assigns its own.
    """

    def __init__(self, max_captions: int = 5000) -> None:
        self._captions: deque[Caption] = deque(maxlen=max_captions)
        self._open: dict[int, Caption] = {}
        self._next_id = 0
        self._offset_ms = 0

    def begin_stream(self, offset_ms: int) -> list[dict]:
        """Start a new ASR connection whose audio begins at ``offset_ms``."""
        events = self.close_open()
        self._offset_ms = offset_ms
        return events

    def apply(self, update: SegmentUpdate) -> list[dict]:
        # The server decodes segments in order. An older segment that is still
        # open failed to decode, so its last partial is the best text there is.
        events = []
        for segment_id in [s for s in self._open if s < update.segment_id]:
            events += self._close(segment_id)

        caption = self._open.get(update.segment_id)
        if not update.text:
            if caption is not None and update.is_final:
                del self._open[update.segment_id]
                self._captions.remove(caption)
                events.append({"type": "remove", "id": caption.id})
            return events

        if caption is None:
            caption = self._append("speech", update.text, final=False)
            self._open[update.segment_id] = caption
        caption.text = update.text
        caption.start_ms = self._offset_ms + update.start_ms
        caption.end_ms = self._offset_ms + update.end_ms
        if update.is_final:
            events += self._close(update.segment_id)
        else:
            events.append(_event(caption))
        return events

    def notice(self, text: str, at_ms: int) -> list[dict]:
        events = self.close_open()
        caption = self._append("notice", text, final=True)
        caption.start_ms = caption.end_ms = at_ms
        return [*events, _event(caption)]

    def close_open(self) -> list[dict]:
        return [event for s in list(self._open) for event in self._close(s)]

    def snapshot(self, limit: int | None = None) -> list[dict]:
        captions = list(self._captions)
        if limit is not None:
            captions = captions[-limit:]
        return [asdict(caption) for caption in captions]

    def _append(self, kind: str, text: str, *, final: bool) -> Caption:
        caption = Caption(self._next_id, kind, text, final, 0, 0)
        self._next_id += 1
        self._captions.append(caption)
        return caption

    def _close(self, segment_id: int) -> list[dict]:
        caption = self._open.pop(segment_id)
        caption.final = True
        return [_event(caption)]


def _event(caption: Caption) -> dict:
    return {"type": "caption", **asdict(caption)}
