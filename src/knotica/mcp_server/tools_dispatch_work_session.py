"""The ``session`` verb's handlers: the three acts of a working session, read at the tool edge.

``begin`` reads a topic's bearings and the one recommended work item and writes nothing; ``claim``
takes a work item as a branch, with a copy of the vault to write on; ``end`` appends the
session's one journal entry and publishes the claim or keeps it open. This module is pure
routing over :mod:`knotica.core.session`, which decides every bearing, every refusal and every
answer; what the edge adds is the call shape, the caller's principal, the vault's resolution,
the time of the call, and the arguments parsed once, so that everything below holds a name or an
outcome that is already valid.

A handler is a plain function of the call's arguments and returns the tool's result: the verb's
registration is one tool, ``session``, that routes its ``action`` to them, so the lane reaches
the same function and never a second copy of its parsing. Which class of work a call is, and
whether its principal may do it, is decided once at the lane's edge on the unit the call routes
to, never here.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.hot_write import MODES
from knotica.core.session import bearings
from knotica.core.session import claim as session_claim
from knotica.core.session import end as session_end
from knotica.core.session.work_item import Outcome
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import envelope, tool_params, tools_dispatch_session
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["begin", "claim", "end", "parse_outcome", "register_dispatch_work_session_tools"]

ToolResult = CallToolResult

_SESSION = "session"
_ACTIONS = ("begin", "claim", "end")

_SessionAction = Annotated[
    str,
    tool_params.grounded(
        "'begin' reads the topic's bearings and recommends exactly one work item, writing "
        "nothing; 'claim' creates the branch of the named work_item and answers its name as "
        "candidate, which write_page takes; 'end' appends this session's one journal entry in "
        "one commit and, when work_item has an open claim, publishes it to the gate or keeps it "
        "open as claim_outcome says. claim and end take mode: 'dry-run' (the default) answers "
        "what would happen and writes nothing.",
        _ACTIONS,
    ),
]

_SessionMode = Annotated[
    str,
    tool_params.grounded(
        "For claim and end: 'dry-run' (the default) answers what would happen and writes "
        "nothing; 'apply' does it.",
        MODES,
    ),
]

_DESCRIPTION = (
    "Work a topic in a session: begin it, claim a work item to write on, end it. On the "
    "published surface this is reached as `improve action=session` with `session_action` "
    "selecting `begin`, `claim` or `end`. begin answers the topic's bearings and the one work "
    "item to take next, and writes nothing. claim makes a branch of the item with its own copy "
    "of the vault, and answers its name as candidate; mode=dry-run (the default) answers it "
    "and writes nothing. end appends one journal entry in one commit and publishes the item's "
    "claim to the gate or keeps it open as claim_outcome says; mode=dry-run (the default) "
    "answers the entry, the conditions that would refuse it and the claim's fate, and writes "
    "nothing. "
    "Does NOT: ask a model, spend anything, merge or judge the work (the gate does, at its "
    "next run). "
    "Requires: an explicit topic. "
    "Returns: the bearings; the claim's candidate and base commit; or the entry, its commit "
    "and what became of the claim."
)


def begin(  # noqa: PLR0913 -- the verb's call shape: its topic, vault and caller
    topic: tool_params.Topic,
    vault: tool_params.Vault = "",
    principal_kind: tool_params.PrincipalKind = "",
    principal_id: tool_params.PrincipalId = "",
    principal_surface: tool_params.PrincipalSurface = "",
) -> ToolResult:
    """The topic's recommendation and eight bearings, with no ``next_stage`` and nothing written."""

    def read(store: VaultStore, resolved: ResolvedVault) -> dict[str, object]:
        principal = resolve_principal(principal_kind, principal_id, principal_surface)
        return bearings.assemble(store, VaultVcs(resolved.path), topic, principal)

    return with_resolved_vault(vault, read)


def claim(
    topic: tool_params.Topic,
    work_item: tool_params.WorkItem = "",
    mode: _SessionMode = "dry-run",
    vault: tool_params.Vault = "",
) -> ToolResult:
    """The claim of ``work_item``: its branch and copy, or what they would be; no clock is read."""
    return with_resolved_vault(
        vault,
        lambda store, resolved: session_claim.claim(
            store, resolved.path, topic, work_item, mode=mode
        ),
    )


def end(  # noqa: PLR0913 -- the verb's call shape: the entry, the claim's fate, mode, vault and caller
    topic: tool_params.Topic,
    entry_title: tool_params.EntryTitle = "",
    entry_body: tool_params.EntryBody = "",
    work_item: tool_params.WorkItem = "",
    claim_outcome: tool_params.ClaimOutcome = "",
    mode: _SessionMode = "dry-run",
    vault: tool_params.Vault = "",
    principal_kind: tool_params.PrincipalKind = "",
    principal_id: tool_params.PrincipalId = "",
    principal_surface: tool_params.PrincipalSurface = "",
) -> ToolResult:
    """End the session: its one entry and the claim's fate; the entry's time is the call's own."""

    def finish(store: VaultStore, resolved: ResolvedVault) -> dict[str, Any]:
        return session_end.end(
            store,
            resolved.path,
            topic,
            entry_title,
            entry_body,
            work_item,
            parse_outcome(claim_outcome),
            mode=mode,
            # Read at the call, so the one clock the session layer's edge reads stays one seam.
            clock=tools_dispatch_session._clock,  # noqa: SLF001
            principal=resolve_principal(principal_kind, principal_id, principal_surface),
        )

    return with_resolved_vault(vault, finish)


def register_dispatch_work_session_tools(mcp: FastMCP) -> None:
    """Register the ``session`` verb on ``mcp``: one tool whose ``action`` is an act of a session."""

    @mcp.tool(name=_SESSION, description=_DESCRIPTION)
    def session(  # noqa: PLR0913 -- the verb's call shape: its action, topic, entry, claim, mode, vault, caller
        action: _SessionAction,
        topic: tool_params.Topic,
        work_item: tool_params.WorkItem = "",
        entry_title: tool_params.EntryTitle = "",
        entry_body: tool_params.EntryBody = "",
        claim_outcome: tool_params.ClaimOutcome = "",
        mode: _SessionMode = "dry-run",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        try:
            chosen = _validated(action)
        except KnoticaError as error:
            return envelope.error_envelope(error)
        if chosen == "begin":
            return begin(topic, vault, principal_kind, principal_id, principal_surface)
        if chosen == "claim":
            return claim(topic, work_item, mode, vault)
        return end(
            topic,
            entry_title,
            entry_body,
            work_item,
            claim_outcome,
            mode,
            vault,
            principal_kind,
            principal_id,
            principal_surface,
        )


def _validated(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _ACTIONS:
        record_rejected_action(_SESSION, action, _ACTIONS)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"{_SESSION} action must be one of {'|'.join(_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_ACTIONS)}.",
        )
    return cleaned


def parse_outcome(raw: str) -> Outcome | None:
    """``end``'s ``claim_outcome`` as an ``Outcome``; empty gives ``None``, since no outcome is chosen for it.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for any spelling the wire does not have, so a typo is
            never read as one of the two.
    """
    if not raw:
        return None
    try:
        return Outcome(raw)
    except ValueError:
        wanted = ", ".join(outcome.value for outcome in Outcome)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"claim_outcome {raw!r} is not one of {wanted}.",
            fix=f"Pass claim_outcome as one of: {wanted}; or leave it empty to choose none.",
        ) from None
