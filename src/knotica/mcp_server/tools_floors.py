"""The ``floors`` verb, reached as an action of the ``improve`` lane.

``switch`` turns, for one topic, whether a floor that fails refuses a candidate or only reports
it. What the switch decides, shows and commits is
:func:`~knotica.core.operations.switch_floors.switch_floors`'s; this edge adds the call shape and
the caller. The call's own arguments are checked before any vault is looked for, so a wrong one
is refused the same whether or not a vault is configured.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.switch_floors import MODES, switch_floors, switch_request
from knotica.core.vcs import GitError
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_floors_tools"]

ToolResult = CallToolResult

_FLOORS = "floors"
_FLOORS_ACTIONS = ("switch",)

_FloorsAction = Annotated[
    str,
    tool_params.grounded(
        "'switch' turns the topic's floors' switch to state: previews by default, commits with "
        "mode=apply.",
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
    "Turn one topic's floors' switch. The floors are four checks of a candidate that call no "
    "model: traceability, quotations, structure and source preservation. Off, which every topic "
    "is until a person says otherwise, a failed floor only reports; on, it refuses the "
    "candidate. On the published surface this is reached as `improve action=floors` with "
    "`floors_action=switch`. mode=dry-run (the default) answers the state now and the state asked "
    "for, how many of the topic's recorded verdicts failed, and each condition of the written "
    "rule for turning the switch on, met, not met, not stated or not checked; mode=apply commits "
    "the change. No condition blocks an apply: the person decides, so show the preview first and "
    "never apply on the person's behalf. "
    "Does NOT: judge anything, call a model, or change the topic's autonomy switch. "
    "Requires: an explicit topic, a state, and a person as the caller. "
    "Returns: the state before, the state asked for, the verdicts' counts, the conditions, and "
    "the commit an apply made."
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
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        try:
            _require_known(action)
            request = switch_request(state=state, mode=mode, audited=audited, wrong=wrong)
            principal = resolve_principal(principal_kind, principal_id, principal_surface)
        except KnoticaError as error:
            return envelope.error_envelope(error)

        def run(store: VaultStore, resolved: ResolvedVault) -> dict[str, Any]:
            try:
                return switch_floors(
                    store, resolved.path, topic=topic, request=request, principal=principal
                )
            except GitError as unreadable:
                raise KnoticaError(
                    ErrorCode.GIT_ERROR, "git cannot read the vault's default branch."
                ) from unreadable

        return with_resolved_vault(vault, run)


def _require_known(action: str) -> None:
    if action.strip().lower() in _FLOORS_ACTIONS:
        return
    record_rejected_action(_FLOORS, action, _FLOORS_ACTIONS)
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{_FLOORS} action must be one of {'|'.join(_FLOORS_ACTIONS)}, got {action!r}",
        fix=f"Pass action as one of: {', '.join(_FLOORS_ACTIONS)}.",
    )
