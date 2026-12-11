"""Operator dispatcher ``branches`` — action-parameterized routing over
``branch_scoreboard``, ``loop_promote``, ``branch_promote``, and
``branch_delete`` in :mod:`knotica.mcp_server.tools_scoreboard`.

Pure routing: every action calls the same payload builder / core function the
replaced thin tool called, with the same arguments and the same
dry-run/apply semantics. Registered on ``server.py``;
the governing two-tier tool-surface ADRs live in ``.ai-state/decisions/``.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.branch_scoreboard import gather_branch_scoreboard
from knotica.core.compile_promote import compile_promote
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_promote import loop_promote
from knotica.core.principal import Principal
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.tools_scoreboard import _delete_payload, _promote_payload
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_dispatch_branches_tools"]

ToolResult = CallToolResult

_DISPATCHER = "branches"
_ACTIONS = ("scoreboard", "promote_loop", "promote", "delete")
_PROMOTE_KINDS = ("compile", "loop")

#: `promote`/`delete`'s two phases.
_BRANCHES_MODES: tuple[str, ...] = ("dry-run", "apply")
_DEFAULT_BRANCHES_MODE = "dry-run"

_BranchesAction = Annotated[
    str,
    tool_params.grounded(
        "Which branch operation to run; see this tool's description for each.",
        _ACTIONS,
    ),
]

_PromoteKind = Annotated[
    str,
    tool_params.grounded(
        "Which family of candidate branch to act on: 'compile' for DSPy compile "
        "branches, 'loop' for gate-loop branches. Empty (the default) lets the "
        "action infer it from the branch name.",
        _PROMOTE_KINDS,
    ),
]

_BranchesMode = Annotated[
    str,
    tool_params.grounded(
        f"'{_DEFAULT_BRANCHES_MODE}' (the default) previews the promote or delete "
        "and writes nothing; 'apply' performs it.",
        _BRANCHES_MODES,
    ),
]

_BRANCHES_DISPATCH_DESCRIPTION = (
    "Score the candidate branches a compile or eval produced, then promote or "
    "delete one. Operator-tier and rarely conversational; on the published "
    "surface this is reached as `improve action=branches` with "
    "`branches_action` selecting the operation. `branches_action=scoreboard` "
    "returns the deterministic per-topic scoreboard (read-only). "
    "`branches_action=promote_loop` merges a loop/r/<shortsha> or loop/c/* "
    "branch after human review. `branches_action=promote` is the unified gate: "
    "pass kind=compile to merge compile/<topic>/… branches or kind=loop to "
    "merge loop/r branches. `branches_action=delete` removes a local "
    "compile/<topic>/… branch. "
    "Does NOT: produce the branches it scores — a compile or an eval cycle "
    "does that (`improve action=compile`). "
    "Requires: an explicit topic, and a branch name from the scoreboard for "
    "every mutating action. mode=dry-run previews, mode=apply commits. Pass "
    "vault to select a configured vault. mode=apply never fires from detection "
    "alone -- only after the user has explicitly confirmed the "
    "promotion/deletion; an unconfirmed detection routes to mode=dry-run or an "
    "offer instead. "
    "Returns: the scoreboard as data, or the transition a mutating action "
    "would make (dry-run) or made (apply)."
)


def register_dispatch_branches_tools(mcp: FastMCP) -> None:
    """Register the ``branches`` operator dispatcher on ``mcp``."""

    @mcp.tool(name="branches", description=_BRANCHES_DISPATCH_DESCRIPTION)
    def branches(
        action: _BranchesAction,
        topic: tool_params.Topic,
        branch: tool_params.Branch = "",
        kind: _PromoteKind = "",
        mode: _BranchesMode = _DEFAULT_BRANCHES_MODE,
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _dispatch_payload(
                store,
                resolved.path,
                action=action,
                topic=topic,
                branch=branch,
                kind=kind,
                mode=mode,
                principal=resolve_principal(principal_kind, principal_id, principal_surface),
            ),
        )


def _dispatch_payload(
    store: VaultStore,
    vault_path: Path,
    *,
    action: str,
    topic: str,
    branch: str,
    kind: str,
    mode: str,
    principal: Principal,
) -> dict[str, Any]:
    cleaned_action = _validate_action(action)
    promote_loop = partial(loop_promote, principal=principal)
    if cleaned_action == "scoreboard":
        return envelope.read_ok(gather_branch_scoreboard(store, vault_path, topic))
    if cleaned_action == "promote_loop":
        return _promote_payload(
            promote_loop, store, vault_path, topic, _require_branch(branch), mode
        )
    if cleaned_action == "delete":
        return _delete_payload(
            store, vault_path, topic, _require_branch(branch), mode, principal=principal
        )
    promote_fn = (
        partial(compile_promote, principal=principal)
        if _validate_kind(kind) == "compile"
        else promote_loop
    )
    return _promote_payload(promote_fn, store, vault_path, topic, _require_branch(branch), mode)


def _validate_action(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _ACTIONS:
        record_rejected_action(_DISPATCHER, action, _ACTIONS)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"branches action must be one of {'|'.join(_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_ACTIONS)}.",
        )
    return cleaned


def _validate_kind(kind: str) -> str:
    cleaned = kind.strip().lower()
    if cleaned not in _PROMOTE_KINDS:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"branches action=promote requires kind to be one of "
            f"{'|'.join(_PROMOTE_KINDS)}, got {kind!r}",
            fix="Pass kind='compile' for compile/<topic>/ branches or kind='loop' for loop/r branches.",
        )
    return cleaned


def _require_branch(branch: str) -> str:
    cleaned = branch.strip()
    if not cleaned:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "this branches action requires `branch`",
            fix="Pass branch=<branch-name> (see action=scoreboard for candidates).",
        )
    return cleaned
