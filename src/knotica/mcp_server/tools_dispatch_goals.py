"""The ``goals`` verb, reached as an action of the ``improve`` lane.

A topic's goals are the questions its wiki should answer, approved by its owner, each checked
against the wiki's own citations. This module is pure routing over what ``core.goals`` already
decides: its one action, ``read``, answers a topic's pass rate, charter and a page of its current
goals through :func:`~knotica.core.goals.read.read_goals`, which is also the only place a goal is
rendered for a client. What the edge adds is the call shape.

The call shape already carries the three structured parameters the owner's approval takes (a
charter object, a goal list and a list of ids to retire), though ``read`` takes none of them: the
lane generates its parameters from the handler's signature, and an object and two arrays must be
seen to arrive as such before any action relies on them. No parameter sets a goal's check state;
only the gate that checks a goal does.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.read import LIMIT_MAX, read_goals
from knotica.mcp_server import tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_dispatch_goals_tools"]

ToolResult = CallToolResult

_GOALS = "goals"
_GOALS_ACTIONS = ("read",)
_LIMIT_DEFAULT = 20

_GoalsAction = Annotated[
    str,
    tool_params.grounded(
        "'read' answers the topic's pass rate, its charter and a page of its current goals.",
        _GOALS_ACTIONS,
    ),
]

_GOALS_DESCRIPTION = (
    "Read one topic's goals: the questions its owner approved for the wiki to answer, each "
    "failing until a check shows the wiki answering it with the sources it must cite. On the "
    "published surface this is reached as `improve action=goals` with `goals_action` "
    "selecting `read`. A read answers the pass rate, the charter and one page of the current "
    "goals in priority order, filtered by `which`. "
    "Does NOT: set a goal's state (only a check does) or show a goal's sibling question "
    "before the goal first closes. "
    "Requires: an explicit topic. "
    f"Returns: the pass rate, the charter and up to {LIMIT_MAX} goals a page."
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
        return with_resolved_vault(
            vault,
            lambda store, _resolved: _answer(store, action, topic, which, limit, cursor),
        )


def _answer(
    store: VaultStore, action: str, topic: str, which: str, limit: int, cursor: str
) -> dict[str, Any]:
    _validated(action)
    return read_goals(store, topic, which=which, limit=limit, cursor=cursor)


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
