"""Who acted: the principal value and the one parser that builds it from a raw declaration.

A principal is recorded on every commit knotica makes, so it is a closed value,
never a bare string: the kind and the surface are closed sets, and the id is
checked at construction so it can never carry a newline into a commit message
(a newline is how a forged trailer would get in). Adapters call
``parse_declaration`` once at their edge and pass the result down; nothing here
reads ambient state, and the module imports only the standard library.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, get_args

PrincipalKind = Literal["human", "agent", "gate", "policy"]
Surface = Literal["cli", "mcp", "dashboard", "loop"]

DEFAULT_OWNER_ID = "owner"

_KINDS: tuple[PrincipalKind, ...] = get_args(PrincipalKind)
_SURFACES: tuple[Surface, ...] = get_args(Surface)

# Surfaces where an undeclared call is the owner at the keyboard. The loop has no
# such default: a pass declares its own principal.
_OWNER_DEFAULT_SURFACES: frozenset[Surface] = frozenset({"cli", "mcp", "dashboard"})

# `fullmatch`, not `$`: `$` also matches before a trailing newline.
_ID_PATTERN = re.compile(r"[A-Za-z0-9._@-]{1,64}")


class PrincipalError(ValueError):
    """A declared principal is not well formed; the message names the offending value."""


@dataclass(frozen=True)
class Principal:
    """Who acted, and through which surface."""

    kind: PrincipalKind
    id: str
    surface: Surface

    def __post_init__(self) -> None:
        if _ID_PATTERN.fullmatch(self.id) is None:
            raise PrincipalError(
                f"principal id {self.id!r} is not 1-64 characters of letters, digits, '.', '_', '@' or '-'"
            )


SCHEDULED_LOOP_PRINCIPAL = Principal("policy", "loop", "loop")


def parse_declaration(kind: str, id: str, *, surface: str) -> Principal:
    """Turn a raw declaration into a ``Principal``; an empty string means "not given"."""
    resolved_surface = _parse_surface(surface)
    if not kind:
        return _undeclared(id, resolved_surface)
    resolved_kind = _parse_kind(kind)
    if id:
        return Principal(resolved_kind, id, resolved_surface)
    if resolved_kind == "human":
        return Principal("human", DEFAULT_OWNER_ID, resolved_surface)
    raise PrincipalError(f"principal kind {kind!r} needs an id; only 'human' defaults to the owner")


def _undeclared(id: str, surface: Surface) -> Principal:
    if id:
        raise PrincipalError(f"principal id {id!r} was given without a kind")
    if surface not in _OWNER_DEFAULT_SURFACES:
        raise PrincipalError(f"no default principal for surface {surface!r}; declare one")
    return Principal("human", DEFAULT_OWNER_ID, surface)


def _parse_kind(raw: str) -> PrincipalKind:
    for kind in _KINDS:
        if kind == raw:
            return kind
    raise PrincipalError(f"principal kind {raw!r} is not one of {', '.join(_KINDS)}")


def _parse_surface(raw: str) -> Surface:
    for surface in _SURFACES:
        if surface == raw:
            return surface
    raise PrincipalError(f"surface {raw!r} is not one of {', '.join(_SURFACES)}")
