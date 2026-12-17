"""The ``goals`` verb, reached as an action of the ``improve`` lane.

A topic's goals are the questions its wiki should answer, approved by its owner, each checked
against the wiki's own citations. This module is pure routing over what ``core.goals`` already
decides. ``read`` answers a topic's pass rate, charter and a page of its current goals through
:func:`~knotica.core.goals.read.read_goals`, which is also the only place a goal is rendered for
a client. ``charter`` is the owner's act: it drafts, and with ``mode=apply`` commits, the charter
and the goal list through :func:`~knotica.core.operations.goals_record.approve_goals`. ``check``
is the billed one: it asks the wiki a goal's question and records the verdict, in two phases
(:mod:`knotica.mcp_server.tools_goal_check`). What the edge adds is the call shape and the caller.

The three structured parameters of an approval (a charter object, a goal list and a list of ids
to retire) are forwarded as the caller sent them and parsed once, by the writer; a field the
writer does not name is refused there, so no parameter reaches a goal's check state, which only
the gate that checks a goal moves.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, cast, get_args

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.approval import Mode
from knotica.core.goals.read import LIMIT_MAX, read_goals
from knotica.core.operations.goals_record import approve_goals
from knotica.core.principal import Principal
from knotica.mcp_server import tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.tools_goal_check import check_goal
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_dispatch_goals_tools"]

ToolResult = CallToolResult

_GOALS = "goals"
_GOALS_ACTIONS = ("read", "charter", "check")
_LIMIT_DEFAULT = 20
_MODES: tuple[str, ...] = get_args(Mode)

_GoalsAction = Annotated[
    str,
    tool_params.grounded(
        "'read' answers the topic's pass rate, its charter and a page of its current goals; "
        "'charter' drafts the owner's approval of the charter and goal list, and with "
        "mode=apply commits it; 'check' asks the wiki one goal's question, records the verdict "
        "and BILLS, in two phases: call it without confirm for a preview and a confirm_nonce, "
        "then again with that nonce as confirm.",
        _GOALS_ACTIONS,
    ),
]

_ApprovalMode = Annotated[
    str,
    tool_params.grounded(
        "For charter: 'dry-run' (the default) answers the draft, its problems and the drafting "
        "rules and writes nothing; 'apply' commits the draft once, or is refused while any "
        "problem stands.",
        _MODES,
    ),
]

_GOALS_DESCRIPTION = (
    "Read one topic's goals: the questions its owner approved for the wiki to answer, each "
    "failing until a check shows the wiki answering it with the sources it must cite. On the "
    "published surface this is reached as `improve action=goals` with `goals_action` "
    "selecting `read`, `charter` or `check`. A read answers the pass rate, the charter and one page of "
    "the current goals in priority order, filtered by `which`. A charter call is the owner's "
    "act: it takes the topic's charter, the full ordered goal list and the ids to retire; "
    "mode=dry-run (the default) answers the draft, what is wrong with it and the drafting "
    "rules and writes nothing, and mode=apply commits it once. A check SPENDS MONEY and is "
    "two-phase: a bare call with a goal_id answers the goal, the model that would answer and "
    "its estimated price and spends nothing, with a short-lived confirm_nonce; only a second "
    "call passing that nonce as confirm asks the model (twice, at a goal's first close) and "
    "records the verdict in one commit. Never pass confirm on the user's behalf. "
    "Does NOT: set a goal's state (only a check does), change a goal's question once approved, "
    "or show a goal's sibling question before the goal first closes. "
    "Requires: an explicit topic; for charter, a person as the caller; for check, a goal_id. "
    f"Returns: the pass rate, the charter and up to {LIMIT_MAX} goals a page, the draft, or a "
    "check's preview or verdict."
)


def register_dispatch_goals_tools(mcp: FastMCP) -> None:
    """Register the ``goals`` verb on ``mcp``."""

    @mcp.tool(name=_GOALS, description=_GOALS_DESCRIPTION)
    def goals(
        action: _GoalsAction,
        topic: tool_params.Topic,
        which: tool_params.GoalsWhich = "all",
        limit: tool_params.Limit = _LIMIT_DEFAULT,
        cursor: tool_params.Cursor = "",
        mode: _ApprovalMode = "dry-run",
        goal_id: tool_params.GoalId = "",
        confirm: tool_params.Confirm = "",
        # None is "not passed": the lane forwards only what is set, and an empty list is a
        # statement ("keep no goal"), not an omission.
        charter: tool_params.CharterDraft = None,  # type: ignore[assignment]
        goal_list: tool_params.GoalList = None,  # type: ignore[assignment]
        retire: tool_params.RetireIds = None,  # type: ignore[assignment]
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        def run(store: VaultStore, resolved: ResolvedVault) -> dict[str, Any]:
            chosen = _validated(action)
            if chosen == "read":
                return read_goals(store, topic, which=which, limit=limit, cursor=cursor)
            principal = resolve_principal(principal_kind, principal_id, principal_surface)
            if chosen == "charter":
                request = _request(charter, goal_list, retire)
                return _approve(store, resolved.path, topic, mode, request, principal)
            return check_goal(
                store,
                resolved.path,
                topic,
                goal_id,
                confirm=confirm,
                principal=principal,
                clock=_clock,
            )

        return with_resolved_vault(vault, run)


def _request(
    charter: dict[str, Any] | None, goal_list: list[dict[str, Any]] | None, retire: list[str] | None
) -> dict[str, object]:
    """What the caller drafted, leaving out what it did not pass (the writer keeps the stored)."""
    drafted: dict[str, object] = {"charter": charter, "goal_list": goal_list, "retire": retire}
    return {name: value for name, value in drafted.items() if value is not None}


def _approve(  # noqa: PLR0913 -- the writer's input as the edge holds it
    store: VaultStore,
    vault_root: Path,
    topic: str,
    mode: str,
    request: Mapping[str, object],
    principal: Principal,
) -> dict[str, Any]:
    return approve_goals(
        store,
        vault_root,
        topic,
        request,
        # The writer's one parse refuses any value outside the two modes before anything is read.
        mode=cast(Mode, mode),
        clock=_clock,
        principal=principal,
    )


def _clock() -> datetime:
    """The time of the call; a seam the tests replace, the one clock this edge reads."""
    return datetime.now(UTC)


def _validated(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _GOALS_ACTIONS:
        record_rejected_action(_GOALS, action, _GOALS_ACTIONS)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"{_GOALS} action must be one of {'|'.join(_GOALS_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_GOALS_ACTIONS)}.",
        )
    return cleaned
