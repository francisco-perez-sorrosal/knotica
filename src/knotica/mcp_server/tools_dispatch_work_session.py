"""The ``session`` verb's handlers: the three acts of a working session, read at the tool edge.

``begin`` reads a topic's bearings and the one recommended work item and writes nothing. This
module is pure routing over :mod:`knotica.core.session`, which decides every bearing and
spells each on the wire; what the edge adds is the call shape, the caller's principal, the
vault's resolution, and the arguments parsed once, so that everything below holds a name or an
outcome that is already valid.

A handler is a plain function of the call's arguments and returns the tool's result: the lane
reaches it through the verb's registration, never through a second copy of its parsing.
"""

from __future__ import annotations

from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.session import bearings
from knotica.core.session.work_item import Outcome
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tool_params
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["begin", "parse_outcome"]

ToolResult = CallToolResult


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
