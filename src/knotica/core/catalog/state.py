"""How each knowledge vault stands with the catalog: connected, stale, or on its own, and why.

``connection_of`` is one pure decision over what the caller has already read: the vault's charter,
what the catalog is, the vault's name and its default tip. It touches no git and no store, so the
overview and the check read the same facts once and ask it for every vault. A vault that cannot
be read is a hole, which the overview owns; it is never asked about here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from knotica.core.catalog.stamp import ReadEntry, Stamp
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.vault_charter import CharterSet, VaultCharterRead


class StandaloneReason(StrEnum):
    """Why a vault is on its own, in the order the reasons are tried: the first that holds wins."""

    NO_CHARTER = "no_charter"
    CHARTER_UNREADABLE = "charter_unreadable"
    NO_CATALOG = "no_catalog"
    CATALOG_UNREADABLE = "catalog_unreadable"
    NOT_LISTED = "not_listed"


STANDALONE_REASONS = tuple(StandaloneReason)


@dataclass(frozen=True)
class NoCatalog:
    """No catalog is registered on this machine."""


@dataclass(frozen=True)
class CatalogUnreadable:
    """A catalog is registered and nothing may rely on it: no folder, no commit, no stamp, or one
    that is newer or malformed."""


@dataclass(frozen=True)
class Connected:
    """The charter reads and the catalog lists the vault at its present commit."""


@dataclass(frozen=True)
class Stale:
    """The charter reads and the catalog lists the vault at an older state; a build refreshes it."""


@dataclass(frozen=True)
class Standalone:
    """The vault is on its own, for the first of the reasons that holds."""

    reason: StandaloneReason


Connection = Connected | Stale | Standalone


def connection_of(
    charter: VaultCharterRead,
    catalog: Stamp | NoCatalog | CatalogUnreadable,
    vault_name: str,
    tip: str | None,
) -> Connection:
    """The vault's connection to the catalog.

    ``tip`` is the default branch's newest commit, or ``None`` when it cannot be resolved; a vault
    whose tip is unknown cannot be compared with the stamp, so it reads as not listed.
    """
    match charter:
        case Absent():
            return Standalone(StandaloneReason.NO_CHARTER)
        case Unreadable():
            return Standalone(StandaloneReason.CHARTER_UNREADABLE)
        case CharterSet():
            pass
    match catalog:
        case NoCatalog():
            return Standalone(StandaloneReason.NO_CATALOG)
        case CatalogUnreadable():
            return Standalone(StandaloneReason.CATALOG_UNREADABLE)
        case Stamp():
            return _against_stamp(catalog, vault_name, tip)


def _against_stamp(stamp: Stamp, vault_name: str, tip: str | None) -> Connection:
    listed = stamp.entry(vault_name)
    if tip is None or listed is None:
        return Standalone(StandaloneReason.NOT_LISTED)
    listed_at_tip = isinstance(listed, ReadEntry) and listed.commit == tip
    return Connected() if listed_at_tip else Stale()
