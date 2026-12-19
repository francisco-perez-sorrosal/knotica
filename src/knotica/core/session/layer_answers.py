"""The answers of the session layer's two reads: a topic's hot layer and its progress journal.

Both are public because two surfaces print the same text, the tool and the command line. Each
answers a plain mapping and raises :class:`KnoticaError` for a refusal; neither writes, and
neither reads the clock.
"""

from __future__ import annotations

from typing import Any, assert_never

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.hot_layer import (
    HARD_LIMIT_BYTES,
    SOFT_LIMIT_BYTES,
    STAMP_AT_FORMAT,
    Absent,
    HotStamp,
    Present,
    Unreadable,
    read_hot,
)
from knotica.core.operations.hot_write import held_topic
from knotica.core.progress_journal import (
    ENTRY_AT_FORMAT,
    PAGE_MAX,
    PAGE_MIN,
    InvalidCursorError,
    ProgressEntry,
    journal_path,
    page,
    parse_journal,
)
from knotica.store import VaultStore

__all__ = ["hot_read_answer", "progress_read_answer"]


def hot_read_answer(store: VaultStore, topic: str) -> dict[str, Any]:
    """A topic's hot layer as ``hot_action=read`` answers it.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold.
    """
    name = held_topic(store, topic)
    layer = read_hot(store, name)
    match layer:
        case Absent():
            return {"topic": name, "state": "absent"}
        case Unreadable(reason):
            return {"topic": name, "state": "unreadable", "reason": reason}
        case Present():
            return {
                "topic": name,
                "state": "present",
                "hot_text": layer.body,
                "bytes": layer.size,
                "limit_bytes": HARD_LIMIT_BYTES,
                "soft_limit_bytes": SOFT_LIMIT_BYTES,
                "over_soft_limit": layer.over_soft_limit,
                "over_limit": layer.over_limit,
                "truncated": layer.truncated,
                "written": None if layer.written is None else _stamp(layer.written),
            }
        case _:
            assert_never(layer)


def progress_read_answer(store: VaultStore, topic: str, limit: int, cursor: str) -> dict[str, Any]:
    """One page of a topic's progress entries, newest first, as ``progress_action=read`` answers it.

    An entry read back names its principal's kind and id: the stored heading holds no surface.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND``; ``INVALID_ARGUMENT`` for a ``limit`` outside its
            range; ``INVALID_CURSOR`` for a cursor that names no entry of the journal.
    """
    name = held_topic(store, topic)
    if not PAGE_MIN <= limit <= PAGE_MAX:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"limit must be {PAGE_MIN} to {PAGE_MAX}, got {limit}.",
            fix=f"Pass limit as a whole number from {PAGE_MIN} to {PAGE_MAX}.",
        )
    try:
        text = store.read_text(journal_path(name))
    except FileNotFoundError:
        return {"topic": name, "state": "absent"}
    except UnicodeDecodeError:
        return {"topic": name, "state": "unreadable", "reason": "not_utf8"}
    except OSError:
        return {"topic": name, "state": "unreadable", "reason": "read_failed"}
    entries, skipped = parse_journal(text)
    try:
        shown = page(entries, limit, cursor or None)
    except InvalidCursorError as stale:
        raise KnoticaError(
            ErrorCode.INVALID_CURSOR, str(stale), fix="Read again without a cursor."
        ) from stale
    return {
        "topic": name,
        "state": "present",
        "entries": [_entry(entry) for entry in shown.entries],
        "total_count": shown.total_count,
        "has_more": shown.has_more,
        "next_cursor": shown.next_cursor,
        "skipped": skipped,
    }


def _entry(entry: ProgressEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "at": entry.at.strftime(ENTRY_AT_FORMAT),
        "principal": {"kind": entry.kind, "id": entry.principal_id},
        "title": entry.title,
        "work_item": entry.work_item,
        "body": entry.body,
    }


def _stamp(stamp: HotStamp) -> dict[str, Any]:
    return {
        "at": stamp.at.strftime(STAMP_AT_FORMAT),
        "principal": {
            "kind": stamp.principal.kind,
            "id": stamp.principal.id,
            "surface": stamp.principal.surface,
        },
    }
