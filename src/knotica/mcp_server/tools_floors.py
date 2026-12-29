"""The ``floors`` verb, reached as an action of the ``improve`` lane.

``switch`` turns, for one topic, whether a floor that fails refuses a candidate or only reports
it. ``read`` answers what the floors recorded of a topic's candidates. What the switch decides,
shows and commits is :func:`~knotica.core.operations.switch_floors.switch_floors`'s, and what the
read answers :func:`~knotica.core.floors.recorded.read_answer`'s; this edge adds the call shape
and the caller. The call's own arguments are checked before any vault is looked for, so a wrong
one is refused the same whether or not a vault is configured.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import LIMIT_DEFAULT, read_answer, read_request
from knotica.core.operations.switch_floors import MODES, switch_floors, switch_request
from knotica.core.vcs import GitError
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_floors_tools"]

ToolResult = CallToolResult

_FLOORS = "floors"
_FLOORS_ACTIONS = ("switch", "read")

_FloorsAction = Annotated[
    str,
    tool_params.grounded(
        "'switch' turns the topic's floors' switch to state: previews by default, commits with "
        "mode=apply. 'read' lists the verdicts recorded of the topic's candidates, or gives one "
        "by verdict_id, or an audit list by seed; it writes nothing.",
        _FLOORS_ACTIONS,
    ),
]

_SwitchMode = Annotated[
    str,
    tool_params.grounded(
        "For switch: 'dry-run' (the default) shows the state now, the topic's recorded verdicts "
        "and each condition for turning the switch on, and writes nothing; 'apply' makes the "
        "change in one commit, or none when the topic already reads as asked.",
        MODES,
    ),
]

_FLOORS_DESCRIPTION = (
    "Turn one topic's floors' switch, or read the floors' recorded verdicts. The floors are four "
    "checks of a candidate that call no model: traceability, quotations, structure and source "
    "preservation. Off, which every topic is until a person says otherwise, a failed floor only "
    "reports; on, it refuses the candidate. On the published surface this is reached as `improve "
    "action=floors` with `floors_action=switch|read`. switch: mode=dry-run (the default) answers "
    "the state now and the state asked for, how many of the topic's recorded verdicts failed, "
    "and each condition of the written rule for turning the switch on, met, not met, not stated "
    "or not checked; mode=apply commits the change. No condition blocks an apply: the person "
    "decides, so show the preview first and never apply on the person's behalf. read: the "
    "verdicts newest first with the switch and the counts by outcome, kept to one outcome or "
    "paged by limit and cursor; with verdict_id one verdict in full; with seed an audit list. "
    "Does NOT: judge anything, call a model, or change the topic's autonomy switch. "
    "Requires: an explicit topic; for switch also a state, and a person as the caller. "
    "Returns: for switch the state before and asked for, the verdicts' counts, the conditions "
    "and the commit an apply made; for read the list, the one verdict or the audit list."
)


def register_floors_tools(mcp: FastMCP) -> None:
    """Register the ``floors`` verb on ``mcp``."""

    @mcp.tool(name=_FLOORS, description=_FLOORS_DESCRIPTION)
    def floors(  # noqa: PLR0913 -- the lane's flat call shape
        action: _FloorsAction,
        topic: tool_params.Topic,
        state: tool_params.SwitchedState = "",
        mode: _SwitchMode = "dry-run",
        audited: tool_params.AuditedFailures = None,
        wrong: tool_params.WrongFailures = None,
        outcome: tool_params.VerdictOutcome = "",
        verdict_id: tool_params.VerdictId = "",
        seed: tool_params.AuditSeed = "",
        limit: tool_params.Limit = LIMIT_DEFAULT,
        cursor: tool_params.Cursor = "",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        try:
            if _known(action) == "read":
                asked = read_request(
                    outcome=outcome, verdict_id=verdict_id, seed=seed, limit=limit, cursor=cursor
                )
                return _on_the_vault(
                    vault,
                    lambda store, resolved: read_answer(
                        store, resolved.path, topic=topic, request=asked
                    ),
                )
            request = switch_request(state=state, mode=mode, audited=audited, wrong=wrong)
            principal = resolve_principal(principal_kind, principal_id, principal_surface)
        except KnoticaError as error:
            return envelope.error_envelope(error)
        return _on_the_vault(
            vault,
            lambda store, resolved: switch_floors(
                store, resolved.path, topic=topic, request=request, principal=principal
            ),
        )


def _on_the_vault(
    vault: str, act: Callable[[VaultStore, ResolvedVault], dict[str, Any]]
) -> ToolResult:
    """``act`` on the resolved vault, git's own failure told without its words."""

    def run(store: VaultStore, resolved: ResolvedVault) -> dict[str, Any]:
        try:
            return act(store, resolved)
        except GitError as unreadable:
            raise KnoticaError(
                ErrorCode.GIT_ERROR, "git cannot read the vault's default branch."
            ) from unreadable

    return with_resolved_vault(vault, run)


def _known(action: str) -> str:
    """The action as it is compared, or ``INVALID_ARGUMENT`` for one the verb does not take."""
    named = action.strip().lower()
    if named in _FLOORS_ACTIONS:
        return named
    record_rejected_action(_FLOORS, action, _FLOORS_ACTIONS)
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{_FLOORS} action must be one of {'|'.join(_FLOORS_ACTIONS)}, got {action!r}",
        fix=f"Pass action as one of: {', '.join(_FLOORS_ACTIONS)}.",
    )
