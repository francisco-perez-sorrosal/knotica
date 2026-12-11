"""Shared per-call vault resolution for MCP tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.types import CallToolResult

from knotica.core.config import ResolvedVault, resolve
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import PageNotFoundError, TopicNotFoundError
from knotica.core.principal import Principal, PrincipalError, parse_declaration
from knotica.mcp_server import envelope
from knotica.search import InvalidCursorError
from knotica.store import LocalFSStore, VaultStore

__all__ = ["resolve_principal", "vault_arg", "with_resolved_vault"]

ToolResult = CallToolResult

# The surfaces an MCP caller may declare; an empty declaration is the server's own.
_DEFAULT_SURFACE = "mcp"
_DECLARABLE_SURFACES = (_DEFAULT_SURFACE, "dashboard")

_MAPPED = (KnoticaError, TopicNotFoundError, PageNotFoundError, InvalidCursorError)


def vault_arg(vault_name: str) -> str | None:
    """Normalize an optional vault tool argument to ``resolve``'s ``vault`` kwarg."""
    cleaned = vault_name.strip()
    return cleaned or None


def with_resolved_vault(
    vault_name: str,
    operation: Callable[[VaultStore, ResolvedVault], dict[str, Any]],
) -> ToolResult:
    """Resolve vault, run ``operation``, map house errors into MCP envelopes."""
    try:
        vault = resolve(vault=vault_arg(vault_name))
    except KnoticaError as error:
        return envelope.error_envelope(error)
    store = LocalFSStore(vault.path)
    try:
        payload = operation(store, vault)
    except _MAPPED as exc:
        return envelope.map_read_exception(exc)
    return envelope.success_result(payload)


def resolve_principal(kind: str, principal_id: str, surface: str) -> Principal:
    """Parse a call's raw declaration into a ``Principal``, once, at the tool's edge.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` naming the offending value, for a malformed
            declaration or a surface other than ``mcp`` (also ``""``) and ``dashboard``.
            Raised inside ``with_resolved_vault``'s operation or a write mapper it is
            rendered as the house envelope, so nothing escapes a tool as an exception.
    """
    resolved_surface = surface or _DEFAULT_SURFACE
    if resolved_surface not in _DECLARABLE_SURFACES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"principal surface {surface!r} is not one of {', '.join(_DECLARABLE_SURFACES)}",
        )
    try:
        return parse_declaration(kind, principal_id, surface=resolved_surface)
    except PrincipalError as error:
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, str(error)) from error
