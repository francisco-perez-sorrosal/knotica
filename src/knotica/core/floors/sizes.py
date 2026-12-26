"""How much text a change leaves: the bytes of each touched page, and of the topic, on both sides.

A size is the length of a file's body in bytes, so a change of frontmatter alone moves none.
Only the numbers are taken here. Whether a page lost enough to be marked is the verdict's to
answer, from these bytes and the threshold it states. A file whose text cannot be had gives no
number, and no total either: unknown, never zero.
"""

from __future__ import annotations

from collections.abc import Iterable

from knotica.core.floors.change import Change, NotText, Snapshot, Text
from knotica.core.floors.verdict import PageSize, Sizes, TopicSize

__all__ = ["measure"]


def measure(change: Change) -> Sizes:
    """The size of every page the change touches, and of the change's topic, before and after."""
    pages = {*change.base.pages(change.topic), *change.after.pages(change.topic)}
    rows = (_page_size(change, path) for path in change.touched_paths if path in pages)
    return Sizes(
        pages=tuple(row for row in rows if row is not None),
        before=_topic_size(change.base, change.topic),
        after=_topic_size(change.after, change.topic),
    )


def _page_size(change: Change, path: str) -> PageSize | None:
    """The page's row, or ``None`` when it stands on a side and cannot be measured there."""
    before, after = change.base.read(path), change.after.read(path)
    if isinstance(before, NotText) or isinstance(after, NotText):
        return None
    return PageSize(
        path,
        before=None if before is None else _body_bytes(before),
        after=None if after is None else _body_bytes(after),
    )


def _topic_size(snapshot: Snapshot, topic: str) -> TopicSize | None:
    pages = _total_bytes(snapshot, snapshot.pages(topic))
    sources = _total_bytes(snapshot, snapshot.sources(topic))
    if pages is None or sources is None:
        return None
    return TopicSize(pages_bytes=pages, sources_bytes=sources)


def _total_bytes(snapshot: Snapshot, paths: Iterable[str]) -> int | None:
    total = 0
    for path in paths:
        blob = snapshot.read(path)
        if not isinstance(blob, Text):
            return None
        total += _body_bytes(blob)
    return total


def _body_bytes(text: Text) -> int:
    return len(text.body.encode())
