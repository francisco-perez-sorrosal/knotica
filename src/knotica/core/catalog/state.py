"""How each knowledge vault stands with the catalog, and how the catalog stands with them all.

``connection_of`` is one pure decision over what the caller has already read: the vault's charter,
what the catalog is, the vault's name and its default tip. It touches no git and no store, so the
overview and the check read the same facts once and ask it for every vault. A vault that cannot
be read is a hole, which the overview owns; it is never asked about here.

``read_catalog`` is the one read of the catalog itself, once per call: the stamp at its default
tip, its history for the newest commit's operation and the newest build, what differs between that
build and the tip when a person committed since, and each configured knowledge vault's tip. Its
state is derived from those facts and never stored; a catalog that cannot be relied on answers
why, in a value, and never raises.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from knotica.core.catalog.render import EXEMPT_PATHS
from knotica.core.catalog.stamp import (
    STAMP_PATH,
    HoleEntry,
    MalformedStamp,
    NewerStamp,
    ReadEntry,
    Stamp,
    StampEntry,
    parse_stamp,
)
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.vault_charter import CharterSet, VaultCharterRead
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_content import TextAbsent, TextUnreadable
from knotica.core.vcs_history import HistoryRow

#: What a read of git or the filesystem can raise; none of it reaches a caller of the catalog.
_READ_FAILURES = (GitError, OSError, ValueError, subprocess.TimeoutExpired)
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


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


class CatalogProblem(StrEnum):
    """Why a catalog whose folder reads cannot be relied on: its history or its stamp."""

    NO_COMMIT = "no_commit"
    NO_STAMP = "no_stamp"
    NEWER_STAMP = "newer_stamp"
    STAMP_UNREADABLE = "stamp_unreadable"


@dataclass(frozen=True)
class CatalogUnreadable:
    """A catalog is registered and nothing may rely on it, for ``reason``: its folder is not a
    readable vault, it has no commit or no stamp, or its stamp is newer or unreadable.

    With no reason given it is unreadable for a cause not told, as a folder that could not be read.
    """

    reason: VaultProblem | CatalogProblem = VaultProblem.UNREADABLE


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


# --- the catalog itself ---------------------------------------------------------------------


class CatalogState(StrEnum):
    """How the catalog stands, in the order the states are tried: the first that holds wins."""

    CHANGED_BY_HAND = "changed_by_hand"
    STALE = "stale"
    CURRENT = "current"


@dataclass(frozen=True)
class Freshness:
    """The knowledge vaults the stamp no longer matches, each list in name order."""

    listed_older: tuple[str, ...]
    not_listed: tuple[str, ...]
    no_longer_configured: tuple[str, ...]

    @property
    def differs(self) -> bool:
        return bool(self.listed_older or self.not_listed or self.no_longer_configured)


@dataclass(frozen=True)
class CatalogRead:
    """A catalog that reads: its stamp, whether a person changed what a build writes since its
    newest build, how current it is, and when and at which commit it was last built (``None`` when
    its history holds no build).

    ``built_at`` is the build commit's time as UTC text, ``YYYY-MM-DDTHH:MM:SSZ``.
    """

    stamp: Stamp
    changed_by_hand: bool
    freshness: Freshness
    built_at: str | None
    built_commit: str | None

    @property
    def state(self) -> CatalogState:
        if self.changed_by_hand:
            return CatalogState.CHANGED_BY_HAND
        return CatalogState.STALE if self.freshness.differs else CatalogState.CURRENT

    @property
    def vaults_listed(self) -> int:
        return len(self.stamp.vaults)


def read_catalog(configured: ConfiguredVaults) -> CatalogRead | NoCatalog | CatalogUnreadable:
    """The registered catalog as it stands, read once; never raises for what a repository holds.

    The catalog is read at its default branch's tip, never from its working tree. Each knowledge
    vault costs one read of its tip and nothing more; its content is never read.
    """
    entry = configured.catalog
    if entry is None:
        return NoCatalog()
    if entry.root is None or entry.problem is not None:
        return CatalogUnreadable(entry.problem or VaultProblem.NO_PATH)
    try:
        vcs = VaultVcs(entry.root)
        tip = vcs.default_tip()
        if tip is None:
            return CatalogUnreadable(CatalogProblem.NO_COMMIT)
        stamp = _stamp_at(vcs, tip)
        if isinstance(stamp, CatalogUnreadable):
            return stamp
        return _read_with(stamp, vcs, vcs.history_rows(tip), configured.knowledge)
    except _READ_FAILURES:
        return CatalogUnreadable()


def _stamp_at(vcs: VaultVcs, tip: str) -> Stamp | CatalogUnreadable:
    text = vcs.text_at(tip, STAMP_PATH)
    if isinstance(text, TextAbsent):
        return CatalogUnreadable(CatalogProblem.NO_STAMP)
    if isinstance(text, TextUnreadable):
        return CatalogUnreadable(CatalogProblem.STAMP_UNREADABLE)
    match parse_stamp(text):
        case Stamp() as stamp:
            return stamp
        case NewerStamp():
            return CatalogUnreadable(CatalogProblem.NEWER_STAMP)
        case MalformedStamp():
            return CatalogUnreadable(CatalogProblem.STAMP_UNREADABLE)


def _read_with(
    stamp: Stamp,
    vcs: VaultVcs,
    history: list[HistoryRow],
    knowledge: tuple[ConfiguredVault, ...],
) -> CatalogRead:
    builds = [row for row in history if _is_build(row)]
    built = max(builds, key=lambda row: row.committed_at, default=None)
    return CatalogRead(
        stamp=stamp,
        changed_by_hand=_changed_by_hand(vcs, history[0], built),
        freshness=_freshness(stamp, knowledge),
        built_at=None if built is None else _utc_text(built.committed_at),
        built_commit=None if built is None else built.sha,
    )


def _changed_by_hand(vcs: VaultVcs, newest: HistoryRow, built: HistoryRow | None) -> bool:
    """Whether a tracked file but the two a build never writes differs from the newest build's.

    Only what differs counts, never that a person committed: a commit that touches only the log or
    the format record, changes nothing, or changes a file and puts it back leaves the catalog as
    its build made it, and the next build, having nothing to write, makes no commit to settle it.
    A tip that is a build's costs no read beyond the history; a history with no build is all hand.
    """
    if built is None:
        return True
    if _is_build(newest):
        return False
    return any(path not in EXEMPT_PATHS for path in vcs.changed_paths(built.sha, newest.sha))


def _is_build(row: HistoryRow) -> bool:
    recorded = read_trailer_block(row.trailers)
    return recorded is not None and recorded.operation is TransactionOperation.CATALOG_BUILD


def _utc_text(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, tz=UTC).strftime(_TIME_FORMAT)


def _freshness(stamp: Stamp, knowledge: tuple[ConfiguredVault, ...]) -> Freshness:
    listed = {entry.name: entry for entry in stamp.vaults}
    older: list[str] = []
    not_listed: list[str] = []
    for vault in knowledge:
        entry = listed.get(vault.name)
        if entry is None:
            not_listed.append(vault.name)
        elif not _lists_at(entry, _tip_of(vault)):
            older.append(vault.name)
    configured_names = {vault.name for vault in knowledge}
    gone = [name for name in listed if name not in configured_names]
    return Freshness(tuple(sorted(older)), tuple(sorted(not_listed)), tuple(sorted(gone)))


def _lists_at(entry: StampEntry, tip: str | None) -> bool:
    """Whether a build run now would list the vault as the stamp does."""
    if isinstance(entry, HoleEntry):
        return tip is None
    return isinstance(entry, ReadEntry) and entry.commit == tip


def _tip_of(vault: ConfiguredVault) -> str | None:
    """The vault's default tip, or ``None`` for a vault that cannot be read: a hole in a build."""
    if vault.root is None or vault.problem is not None:
        return None
    try:
        return VaultVcs(vault.root).default_tip()
    except _READ_FAILURES:
        return None
