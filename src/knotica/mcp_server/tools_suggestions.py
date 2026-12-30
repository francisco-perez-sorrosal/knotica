"""Suggestion-queue MCP tools -- ``suggestions_read`` + ``suggestions_review``.

Two deterministic tools over the committed human-approval queue at
``<topic>/.knotica/suggestions/suggestions.jsonl``: one **read** tool that pages
it for the dashboard/interactive client, and one **action-parameterized
mutating** tool that flips one suggestion's lifecycle status after a human
decision. Both are stateless, topic-explicit, and honor the ``NOT_CONFIGURED``
contract via :func:`with_resolved_vault`.

The queue *upstream* of this one -- ``gaps.jsonl``, plus the discovery drain
between them -- lives in ``tools_gaps``. One module per queue.

This module is on the MCP cold-start import path, so it imports **nothing** from
``discovery/`` -- reads parse ``suggestions.jsonl`` line-by-line (tolerating and
counting malformed lines) and writes delegate to
:func:`knotica.core.gapfill.apply_decision`, which does not pull the heavy search
chain. The read tool re-uses the opaque search cursor (base64 offset token) so a
stale/malformed cursor fails closed as ``INVALID_CURSOR`` exactly like the search
surface (dec-002).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, cast

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.gapfill import (
    apply_decision,
    plan_decision,
    suggestions_path,
)
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.records import RecordParseError, SuggestionRecord
from knotica.core.verdict_shown import outcome_shown, verdicts_of
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.search.cursor import Cursor, InvalidCursorError, decode_cursor, encode_cursor
from knotica.store import VaultStore

__all__ = ["register_suggestions_tools"]

ToolResult = CallToolResult

#: The five lifecycle statuses, in a fixed order so ``status_counts`` is stable.
_STATUS_VALUES: tuple[str, ...] = ("pending", "approved", "rejected", "deferred", "ingested")
#: The synthetic filter value returning every non-terminal-hidden record.
_ALL_FILTER = "all"
#: Statuses visible under ``status="all"`` -- terminal rejected/ingested are hidden.
_ALL_VISIBLE: frozenset[str] = frozenset({"pending", "approved", "deferred"})
#: Recognized ``status`` argument values (the five statuses plus the ``all`` view).
_STATUS_FILTERS: frozenset[str] = frozenset(_STATUS_VALUES) | {_ALL_FILTER}

#: The registered name of the action-taking tool. Named once so the telemetry
#: label cannot drift from the name the client actually routes on.
_REVIEW_TOOL = "suggestions_review"

#: The decisions a review may apply, listed for the bad-action error text and
#: recorded as the valid set when one is refused.
_ACTIONS: tuple[str, ...] = ("approve", "reject", "defer", "mark_ingested", "withdraw")
_MODES: frozenset[str] = frozenset({"dry-run", "apply"})

_DEFAULT_LIMIT = 20
_MAX_LIMIT = 50

#: The suggestions cursor's sort contract: newest gap first, best candidate first
#: within a gap. A token minted under any other sort id is stale (dec-002).
_SUGGESTIONS_SORT = "generation-desc,rank-asc"

_StatusFilter = Annotated[
    str,
    tool_params.grounded(
        "Which suggestions to return; 'pending' is the default and "
        f"'{_ALL_FILTER}' returns every non-terminal record.",
        sorted(_STATUS_FILTERS),
    ),
]

_ReviewAction = Annotated[
    str,
    tool_params.grounded(
        "The lifecycle transition to apply to this suggestion.",
        _ACTIONS,
    ),
]

_ReviewMode = Annotated[
    str,
    tool_params.grounded(
        "'dry-run' (the default) previews the transition and writes nothing; 'apply' commits it.",
        sorted(_MODES),
    ),
]


_READ_DESCRIPTION = (
    "List gap-fill suggestions for one topic: human-approval cards joining a "
    "diagnosed genuine_gap to a ranked, reputability-scored source. Filter by "
    "status (pending|approved|rejected|deferred|ingested, or 'all' for the "
    "non-terminal pending+approved+deferred view; default pending). Sorted "
    "newest-gap-first. Paginate with the opaque cursor from a prior next_cursor "
    "(default 20, max 50 per page). Returns status_counts (full breakdown) for "
    "the dashboard badge. Read-only -- no commits, no lock."
)

_REVIEW_DESCRIPTION = (
    "Record a human decision on one gap-fill suggestion. action=approve queues "
    "the source for the next interactive ingest; action=reject discards it (a "
    "non-empty reason is required); action=defer hides it as 'not now' "
    "(reversible); action=mark_ingested closes an approved suggestion after "
    "ingest; action=withdraw returns an approved suggestion to pending WITHOUT "
    "claiming it was ingested (use this to release one you decided against, or "
    "one whose candidate the gate refused). mode=dry-run previews the "
    "transition without writing; mode=apply performs exactly one commit. Only "
    "pending or deferred suggestions can be approved/rejected; only pending can "
    "be deferred; only approved can be marked ingested or withdrawn. "
    "mode=apply never fires from detection alone -- only after "
    "the user has explicitly confirmed the decision; an unconfirmed detection "
    "routes to `fill action=suggestions_read` or an offer instead."
)


def register_suggestions_tools(mcp: FastMCP) -> None:
    """Register ``suggestions_read`` and ``suggestions_review`` on ``mcp``."""

    @mcp.tool(name="suggestions_read", description=_READ_DESCRIPTION)
    def suggestions_read(
        topic: tool_params.Topic,
        status: _StatusFilter = "pending",
        cursor: tool_params.Cursor = "",
        limit: tool_params.Limit = _DEFAULT_LIMIT,
        vault: tool_params.Vault = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: envelope.read_ok(
                _read_payload(
                    store, resolved.path, topic, status=status, cursor=cursor, limit=limit
                )
            ),
        )

    @mcp.tool(name=_REVIEW_TOOL, description=_REVIEW_DESCRIPTION)
    def suggestions_review(
        topic: tool_params.Topic,
        suggestion_id: tool_params.SuggestionId,
        action: _ReviewAction,
        mode: _ReviewMode = "dry-run",
        reason: tool_params.Reason = "",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _review_payload(
                store,
                resolved.path,
                topic,
                suggestion_id,
                action=action,
                mode=mode,
                reason=reason,
                principal=resolve_principal(principal_kind, principal_id, principal_surface),
            ),
        )


# ---------------------------------------------------------------------------
# suggestions_read -- filter, sort, paginate, count
# ---------------------------------------------------------------------------


def _read_payload(
    store: VaultStore, vault_path: Path, topic: str, *, status: str, cursor: str, limit: int
) -> dict[str, Any]:
    """Build the paginated read envelope for one status filter."""
    cleaned_topic = _validate_topic(topic)
    status_filter = _validate_status_filter(status)
    page_size = _validate_limit(limit)
    records, skipped = _read_records(store, cleaned_topic)

    counts = _status_counts(records)
    matching = _sorted(_filter_by_status(records, status_filter))
    offset = _resolve_offset(cursor, status_filter)
    page = matching[offset : offset + page_size]
    has_more = offset + page_size < len(matching)
    next_cursor = (
        encode_cursor(
            Cursor(query=status_filter, sort=_SUGGESTIONS_SORT, offset=offset + page_size)
        )
        if has_more
        else ""
    )
    # Asked once for the page, and not at all where no source of it has been through the gate.
    gated = any(record.gate_outcome is not None for record in page)
    judged = verdicts_of(vault_path, cleaned_topic) if gated else ()
    return {
        "topic": cleaned_topic,
        "status_filter": status_filter,
        "suggestions": [_with_its_verdict(_record_dict(record), judged) for record in page],
        "status_counts": counts,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "total_count": len(matching),
        "skipped_malformed": skipped,
    }


def _filter_by_status(
    records: list[SuggestionRecord], status_filter: str
) -> list[SuggestionRecord]:
    """The records matching a filter: one status, or the ``all`` non-terminal view."""
    if status_filter == _ALL_FILTER:
        return [record for record in records if record.status in _ALL_VISIBLE]
    return [record for record in records if record.status == status_filter]


def _sorted(records: list[SuggestionRecord]) -> list[SuggestionRecord]:
    """Deterministic order: newest proposal first, best rank first, id as final tiebreak.

    Keys on ``proposed_at`` -- a real timestamp present on every suggestion
    regardless of origin -- rather than ``detected_generation``, which reads a
    constant zero for ``reported``/``retracted`` suggestions (no eval
    generation backs them) and buried them at the bottom of every page.
    """
    by_tiebreak = sorted(records, key=lambda record: (record.rank, record.suggestion_id))
    return sorted(by_tiebreak, key=lambda record: record.proposed_at, reverse=True)


def _status_counts(records: list[SuggestionRecord]) -> dict[str, int]:
    """The full per-status breakdown (every status present, zero when absent)."""
    counter = Counter(record.status for record in records)
    return {status: counter.get(status, 0) for status in _STATUS_VALUES}


def _resolve_offset(cursor: str, status_filter: str) -> int:
    """Decode an opaque page cursor, failing closed on a stale/malformed token."""
    if not cursor:
        return 0
    decoded = decode_cursor(cursor)
    if decoded.sort != _SUGGESTIONS_SORT:
        raise InvalidCursorError(
            f"Cursor was minted under sort {decoded.sort!r}, "
            f"but the current sort contract is {_SUGGESTIONS_SORT!r}."
        )
    if decoded.query != status_filter:
        raise InvalidCursorError(
            "Cursor was minted for a different status filter and cannot continue this read."
        )
    return decoded.offset


# ---------------------------------------------------------------------------
# suggestions_review -- validate, preview (dry-run) or commit (apply)
# ---------------------------------------------------------------------------


def _review_payload(
    store: VaultStore,
    root: str | Path,
    topic: str,
    suggestion_id: str,
    *,
    action: str,
    mode: str,
    reason: str,
    principal: Principal,
) -> dict[str, Any]:
    """Validate the request, then preview (dry-run) or commit (apply) one decision."""
    cleaned_topic = _validate_topic(topic)
    cleaned_mode = _validate_mode(mode)
    cleaned_action = _validate_action(action)
    if cleaned_mode == "dry-run":
        return _dry_run(store, cleaned_topic, suggestion_id, action=cleaned_action, reason=reason)
    return _apply(
        store,
        root,
        cleaned_topic,
        suggestion_id,
        action=cleaned_action,
        reason=reason,
        principal=principal,
    )


def _dry_run(
    store: VaultStore, topic: str, suggestion_id: str, *, action: str, reason: str
) -> dict[str, Any]:
    """Preview the transition without writing (reuses the pure lifecycle validator)."""
    record = _require_record(store, topic, suggestion_id)
    plan = plan_decision(record, decision=action, reason=reason or None)
    preview = _preview_text(action)
    return {
        "mode": "dry-run",
        "topic": topic,
        "suggestion_id": suggestion_id,
        "action": action,
        "from_status": plan.from_status,
        "to_status": plan.to_status,
        "would_commit": True,
        "reason_required": action == "reject",
        "candidate_title": _candidate_title(record),
        "preview": preview,
        # Decision-envelope (additive): uniform shape so every gate's dry-run
        # renders the same conversational decision card -- refines this
        # existing preview, no new mutation semantics.
        "decision_id": suggestion_id,
        "summary": f"{action} suggested source for: {record.question}",
        "context": _decision_context(record, topic),
        "options": [{"action": action, "preview": preview, "reversible": action == "defer"}],
        "provenance": _decision_provenance(record),
    }


def _apply(
    store: VaultStore,
    root: str | Path,
    topic: str,
    suggestion_id: str,
    *,
    action: str,
    reason: str,
    principal: Principal,
) -> dict[str, Any]:
    """Commit one decision in a single transaction; map a missing id to a typed error."""
    _require_record(store, topic, suggestion_id)  # SUGGESTION_NOT_FOUND before the write attempt
    result = apply_decision(
        store,
        root,
        topic,
        suggestion_id,
        decision=action,
        reason=reason or None,
        principal=principal,
    )
    return {
        "mode": "apply",
        "topic": topic,
        "suggestion_id": suggestion_id,
        "action": action,
        "from_status": result.from_status,
        "to_status": result.to_status,
        "committed": True,
        "commit": result.commit_sha,
        "decided_at": result.decided_at,
        "ingested_at": result.ingested_at,
    }


def _require_record(store: VaultStore, topic: str, suggestion_id: str) -> SuggestionRecord:
    """Find one suggestion by id, or raise the typed ``SUGGESTION_NOT_FOUND`` error."""
    records, _skipped = _read_records(store, topic)
    for record in records:
        if record.suggestion_id == suggestion_id:
            return record
    raise KnoticaError(
        ErrorCode.SUGGESTION_NOT_FOUND,
        f"no suggestion {suggestion_id!r} in topic {topic!r}",
    )


def _preview_text(action: str) -> str:
    """The one-line human preview of what an applied decision would do."""
    previews = {
        "approve": "Approve -> queues 1 ingest instruction for the next interactive session.",
        "reject": "Reject -> discards this source from the queue (reason recorded).",
        "defer": "Defer -> hides this suggestion as 'not now' (reversible).",
        "mark_ingested": "Mark ingested -> closes this approved suggestion after ingest.",
        "withdraw": "Withdraw -> returns this approved suggestion to pending, asserting no ingest.",
    }
    return previews[action]


# ---------------------------------------------------------------------------
# Shared reading + validation helpers
# ---------------------------------------------------------------------------


def _read_records(store: VaultStore, topic: str) -> tuple[list[SuggestionRecord], int]:
    """Parse the queue tolerantly: valid records plus a malformed-line count.

    Unlike :func:`parse_suggestions_jsonl` (which raises on the first bad line),
    the read surface honesty-counts malformed lines so a single corrupt record
    never hides the rest of the queue (mirrors ``metrics_read``).
    """
    path = suggestions_path(topic)
    if not store.exists(path):
        return [], 0
    records: list[SuggestionRecord] = []
    skipped = 0
    for line in store.read_text(path).splitlines():
        if not line.strip():
            continue
        try:
            records.append(SuggestionRecord.from_json_line(line))
        except (RecordParseError, ValueError):
            skipped += 1
    return records, skipped


def _record_dict(record: SuggestionRecord) -> dict[str, Any]:
    """Render one record as its wire dict (candidate denormalized), via the JSON line."""
    # `to_json_line` always emits a JSON object, so the decode is a dict -- but
    # `json.loads` is typed to return `Any`, and this is a wire-contract boundary
    # where the declared shape is the point.
    return cast("dict[str, Any]", json.loads(record.to_json_line()))


def _with_its_verdict(
    suggestion: dict[str, Any], judged: Sequence[VerdictRecord]
) -> dict[str, Any]:
    outcome = suggestion.get("gate_outcome")
    if outcome is None:
        return suggestion
    return {
        **suggestion,
        "gate_outcome": outcome_shown(outcome, suggestion["suggestion_id"], judged),
    }


def _candidate_title(record: SuggestionRecord) -> str:
    title = record.candidate.get("title")
    return title if isinstance(title, str) else ""


def _decision_context(record: SuggestionRecord, topic: str) -> dict[str, Any]:
    """Decision-envelope ``context``: the gap question joined to why the wiki fell short."""
    return {
        "gap_question": record.question,
        "why_wiki_fell_short": record.fault_class,
        "topic": topic,
    }


def _decision_provenance(record: SuggestionRecord) -> dict[str, Any]:
    """Decision-envelope ``provenance``: source url, reputability, and gap origin."""
    reputability = record.candidate.get("reputability")
    score = reputability.get("score") if isinstance(reputability, dict) else None
    return {
        "source_url": record.candidate.get("url"),
        "reputability": score,
        "origin": record.gap_origin,
        "citation_hint": record.candidate.get("doi"),
    }


def _validate_topic(topic: str) -> str:
    """Normalize a topic to a single path segment or raise ``TOPIC_NOT_FOUND``."""
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned:
        raise TopicNotFoundError(topic or "(empty)")
    return cleaned


def _validate_status_filter(status: str) -> str:
    cleaned = status.strip().lower()
    if cleaned not in _STATUS_FILTERS:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"status must be one of {'|'.join(_STATUS_VALUES)}|{_ALL_FILTER}, got {status!r}",
            fix=f"Pass status as one of: {', '.join(sorted(_STATUS_FILTERS))}.",
        )
    return cleaned


def _validate_limit(limit: int) -> int:
    if limit < 1 or limit > _MAX_LIMIT:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"limit must be in 1..{_MAX_LIMIT}, got {limit}",
            fix=f"Pass limit between 1 and {_MAX_LIMIT}.",
        )
    return limit


def _validate_mode(mode: str) -> str:
    cleaned = mode.strip().lower().replace("_", "-")
    if cleaned not in _MODES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"mode must be 'dry-run' or 'apply', got {mode!r}",
            fix="Pass mode='dry-run' to preview or mode='apply' to record the decision.",
        )
    return cleaned


def _validate_action(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _ACTIONS:
        # Dispatcher-shaped though it is flat: it declares its own `_ACTIONS` and
        # refuses anything else, so an unknown value here is the same in-domain
        # mis-selection signal a dispatcher's rejection is, and is recorded the
        # same way. The `dispatch` record for this call comes from the server.
        record_rejected_action(_REVIEW_TOOL, action, _ACTIONS)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"action must be one of {'|'.join(_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_ACTIONS)}.",
        )
    return cleaned
