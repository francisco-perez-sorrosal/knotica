"""The session layer's two verbs -- ``hot`` and ``progress`` -- reached as ``improve`` actions.

``hot`` reads or rewrites a topic's hot layer, the short note every session reads; ``progress``
reads a topic's progress journal or appends one entry to it. Each verb takes its own action as
``<verb>_action`` on the lane, and each is pure routing over what ``core`` already decides: the
cap and the stamp (:mod:`knotica.core.hot_layer`), the entry grammar and the paging
(:mod:`knotica.core.progress_journal`), the two writers (:mod:`knotica.core.operations`). What
this module adds is the call shape, the answers of the two reads, and the edge's time and
principal.

The reads' answers are public functions because the command line prints the same text.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, assert_never

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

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
from knotica.core.operations.hot_write import MODES, held_topic, write_hot
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import Principal
from knotica.core.progress_journal import (
    ENTRY_AT_FORMAT,
    PAGE_DEFAULT,
    PAGE_MAX,
    PAGE_MIN,
    InvalidCursorError,
    ProgressEntry,
    journal_path,
    page,
    parse_journal,
)
from knotica.mcp_server import tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = [
    "hot_read_answer",
    "progress_read_answer",
    "register_dispatch_hot_tools",
    "register_dispatch_progress_tools",
]

ToolResult = CallToolResult

_HOT = "hot"
_PROGRESS = "progress"
_HOT_ACTIONS = ("read", "write")
_PROGRESS_ACTIONS = ("read", "append")

_HotAction = Annotated[
    str,
    tool_params.grounded(
        "'read' answers the topic's hot layer; 'write' replaces it, or removes it with an "
        "empty hot_text.",
        _HOT_ACTIONS,
    ),
]

_ProgressAction = Annotated[
    str,
    tool_params.grounded(
        "'read' answers the topic's progress entries, newest first; 'append' adds one entry.",
        _PROGRESS_ACTIONS,
    ),
]

_WriteMode = Annotated[
    str,
    tool_params.grounded(
        "'dry-run' (the default) answers what the write would do and writes nothing; 'apply' "
        "commits it.",
        MODES,
    ),
]

_HOT_DESCRIPTION = (
    "Read or rewrite one topic's hot layer: the short note, capped at "
    f"{HARD_LIMIT_BYTES:,} bytes, that every session reads. On the published surface this is "
    "reached as `improve action=hot` with `hot_action` selecting `read` or `write`. A write "
    "replaces the layer whole, stamped with the time and the caller; an empty hot_text removes "
    "it; mode=dry-run (the default) measures and writes nothing, mode=apply commits once. "
    "Does NOT: score the layer or gate its edits, and does NOT keep history of its own "
    "(the vault's commits do). "
    "Requires: an explicit topic. "
    "Returns: the layer and its size against the cap, or the write's measure and commit."
)

_PROGRESS_DESCRIPTION = (
    "Read or extend one topic's progress journal: one entry per session, appended and never "
    "rewritten. On the published surface this is reached as `improve action=progress` with "
    "`progress_action` selecting `read` or `append`. An append stamps the entry with the time "
    "and the caller; mode=dry-run (the default) answers the entry and writes nothing, "
    "mode=apply commits once. "
    "Does NOT: edit or remove an entry, and does NOT print the journal at session start. "
    "Requires: an explicit topic. "
    f"Returns: the entries newest first, {PAGE_MIN} to {PAGE_MAX} a page, or the appended entry."
)


def register_dispatch_hot_tools(mcp: FastMCP) -> None:
    """Register the ``hot`` verb on ``mcp``."""

    @mcp.tool(name=_HOT, description=_HOT_DESCRIPTION)
    def hot(  # noqa: PLR0913 -- the verb's call shape: its action, topic, text, mode, vault, caller
        action: _HotAction,
        topic: tool_params.Topic,
        # None is "not passed": an empty text is a removal, so a default of "" would let a
        # write that forgot its text remove the layer. The lane forwards only what is set.
        hot_text: tool_params.HotText = None,  # type: ignore[assignment]
        mode: _WriteMode = "dry-run",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        chosen = _validated(action, _HOT, _HOT_ACTIONS)
        return with_resolved_vault(
            vault,
            lambda store, resolved: (
                hot_read_answer(store, topic)
                if chosen == "read"
                else _hot_write_answer(
                    store,
                    resolved.path,
                    topic,
                    hot_text,
                    mode,
                    resolve_principal(principal_kind, principal_id, principal_surface),
                )
            ),
        )


def register_dispatch_progress_tools(mcp: FastMCP) -> None:
    """Register the ``progress`` verb on ``mcp``."""

    @mcp.tool(name=_PROGRESS, description=_PROGRESS_DESCRIPTION)
    def progress(  # noqa: PLR0913 -- the verb's call shape: its action, topic, entry, page, mode, vault, caller
        action: _ProgressAction,
        topic: tool_params.Topic,
        entry_title: tool_params.EntryTitle = "",
        entry_body: tool_params.EntryBody = "",
        work_item: tool_params.WorkItem = "",
        limit: tool_params.Limit = PAGE_DEFAULT,
        cursor: tool_params.Cursor = "",
        mode: _WriteMode = "dry-run",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        chosen = _validated(action, _PROGRESS, _PROGRESS_ACTIONS)
        return with_resolved_vault(
            vault,
            lambda store, resolved: (
                progress_read_answer(store, topic, limit, cursor)
                if chosen == "read"
                else append_progress(
                    store,
                    resolved.path,
                    topic,
                    entry_title,
                    entry_body,
                    work_item,
                    mode=mode,
                    clock=_clock,
                    principal=resolve_principal(principal_kind, principal_id, principal_surface),
                )
            ),
        )


# ---------------------------------------------------------------------------
# The reads' answers.
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# The edge.
# ---------------------------------------------------------------------------


def _hot_write_answer(  # noqa: PLR0913 -- the writer's input as the edge holds it
    store: VaultStore,
    vault_root: Any,
    topic: str,
    hot_text: str | None,
    mode: str,
    principal: Principal,
) -> dict[str, Any]:
    if hot_text is None:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "hot action=write is missing required argument: hot_text",
            fix="Pass hot_text with the call; an empty text removes the layer.",
        )
    return write_hot(
        store, vault_root, topic, hot_text, mode=mode, clock=_clock, principal=principal
    )


def _clock() -> datetime:
    """The time of the call; a seam the tests replace, the one clock this edge reads."""
    return datetime.now(UTC)


def _validated(action: str, dispatcher: str, actions: tuple[str, ...]) -> str:
    cleaned = action.strip().lower()
    if cleaned not in actions:
        record_rejected_action(dispatcher, action, actions)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"{dispatcher} action must be one of {'|'.join(actions)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(actions)}.",
        )
    return cleaned
