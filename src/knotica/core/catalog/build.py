"""The build: look first, compare the listing with the stamp, and apply the changes in one transaction.

``plan_build`` is the look and the dry run. With no catalog registered it answers the offer to
create one and reads nothing more. With one registered it refuses, before it gathers anything, a
folder that is no catalog it may rewrite: one that cannot be read, holds no commit, holds no stamp
at its tip (a folder named as the catalog by hand: the build deletes every file it does not
generate, so a knowledge vault named so would lose its pages), holds a stamp of a newer knotica,
or is in the middle of a merge. It refuses two configured names that differ only in letter case,
a machine with no knowledge vault, and a listing whose pages could not be files. Files changed and
not committed are reported, and refuse an apply. Then it renders the listing and compares it with
the tracked files at the catalog's tip. It opens no file for writing and takes no lock.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from knotica.core.catalog.listing import FolderCollision, Listing, ReadVault
from knotica.core.catalog.offer import CatalogOffer, propose_offer
from knotica.core.catalog.render import ABOUT_FOLDER, EXEMPT_PATHS, SCORED_FOLDER, render
from knotica.core.catalog.stamp import STAMP_PATH, Stamp
from knotica.core.catalog.state import (
    CatalogProblem,
    CatalogRead,
    CatalogState,
    CatalogUnreadable,
    read_catalog,
)
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem
from knotica.core.errors import DEFAULT_FIX, ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.lock import LOCK_RELATIVE_PATH
from knotica.core.vcs import GitError, VaultVcs

if TYPE_CHECKING:
    from collections.abc import Iterator

BuildMode = Literal["dry-run", "apply"]
Gather = Callable[[ConfiguredVaults], Listing | FolderCollision]

_DOING = "Building the catalog"
#: The longest file name a file system takes, in bytes; a page's name is its folder and ``.md``.
_FILE_NAME_MAX_BYTES = 255
_PAGE_SUFFIX = ".md"
_UNCOMMITTED_SHOWN = 10
#: The lock's folder is the transaction's, made by every build; it is never the catalog's content.
_LOCKS = LOCK_RELATIVE_PATH.parent.as_posix()
_READ_FAILURES = (GitError, OSError, ValueError, subprocess.TimeoutExpired)


@dataclass(frozen=True)
class NoCatalog:
    """No catalog is registered: the build lists nothing and answers the offer to create one."""

    offer: CatalogOffer


@dataclass(frozen=True)
class Changes:
    """The vaults a build would add, change and remove, each in name order."""

    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]


@dataclass(frozen=True)
class BuildPlan:
    """What a build would do: write ``writes``, delete ``deletes``, for the vaults ``listing`` lists.

    ``catalog_state`` is the catalog's state before the call; ``uncommitted`` the first files,
    sorted, that hold changes not committed (an apply with any is refused).
    """

    catalog: str
    mode: BuildMode
    catalog_state: CatalogState
    uncommitted: tuple[str, ...]
    changes: Changes
    listing: Listing
    writes: Mapping[str, str]
    deletes: tuple[str, ...]

    @property
    def would_commit(self) -> bool:
        return bool(self.writes or self.deletes)


def plan_build(
    configured: ConfiguredVaults, gather: Gather, mode: BuildMode
) -> NoCatalog | BuildPlan:
    """The build's look and its dry run; writes nothing in either mode.

    The order is the look's: nothing is gathered until the catalog is known to be one this build
    may rewrite, and a refusal names the first condition that holds.
    """
    catalog = configured.catalog
    if catalog is None:
        return _offered(configured)
    read = read_catalog(configured)
    if not isinstance(read, CatalogRead) or catalog.root is None:
        raise _unbuildable(catalog, read.reason if isinstance(read, CatalogUnreadable) else None)
    vcs = VaultVcs(catalog.root)
    with _read_or_refuse(catalog):
        _refuse_a_merge(vcs, catalog.name)
    _refuse_a_case_collision(configured.entries)
    if not configured.knowledge:
        raise _no_vault()
    with _read_or_refuse(catalog):
        uncommitted = _uncommitted(vcs)
    if mode == "apply" and uncommitted:
        raise _refuse_uncommitted(uncommitted)
    listing = _buildable(gather(configured))
    files = render(listing)
    with _read_or_refuse(catalog):
        writes, deletes = _differences(vcs, files, catalog)
    return BuildPlan(
        catalog=catalog.name,
        mode=mode,
        catalog_state=read.state,
        uncommitted=tuple(uncommitted[:_UNCOMMITTED_SHOWN]),
        changes=_changes(read.stamp, listing, [*writes, *deletes]),
        listing=listing,
        writes=writes,
        deletes=deletes,
    )


def _offered(configured: ConfiguredVaults) -> NoCatalog:
    offer = propose_offer(configured)
    if offer is None:
        raise _no_vault()
    return NoCatalog(offer)


@contextmanager
def _read_or_refuse(catalog: ConfiguredVault) -> Iterator[None]:
    """Any failure of a read of the catalog is the catalog that cannot be read, never a raw error."""
    try:
        yield
    except _READ_FAILURES as failed:
        raise _unbuildable(catalog, VaultProblem.UNREADABLE) from failed


# --- the look -------------------------------------------------------------------------------


def _unbuildable(
    catalog: ConfiguredVault, reason: VaultProblem | CatalogProblem | None
) -> KnoticaError:
    """The refusal of a registered folder this build may not rewrite, by why it may not."""
    folder = str(catalog.root) if catalog.root is not None else catalog.name
    not_a_catalog_fix = (
        f"A person removes catalog_vault from the configuration, or restores {STAMP_PATH}"
        f" from {folder}'s history."
    )
    match reason:
        case CatalogProblem.NO_COMMIT:
            return KnoticaError(
                ErrorCode.GIT_ERROR,
                f"{_DOING} failed because the catalog has no commit: {folder}.",
                fix="A person removes the folder and its registration (catalog_vault in the"
                " configuration), then creates the catalog again.",
            )
        case CatalogProblem.NO_STAMP:
            return KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"{_DOING} failed because {folder} is not a catalog: its newest commit holds"
                f" no {STAMP_PATH}.",
                fix=not_a_catalog_fix,
            )
        case CatalogProblem.NEWER_STAMP:
            return KnoticaError(
                ErrorCode.INVALID_FRONTMATTER,
                f"{_DOING} failed because {folder}'s {STAMP_PATH} was written by a newer knotica.",
                fix="Build it with that newer knotica.",
            )
        case CatalogProblem.STAMP_UNREADABLE:
            return KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"{_DOING} failed because {folder} cannot be read ({reason}).",
                fix=not_a_catalog_fix,
            )
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{_DOING} failed because {folder} cannot be read ({reason or VaultProblem.UNREADABLE}).",
        fix=f"A person removes catalog_vault from the configuration, or restores {folder}.",
    )


def _refuse_a_merge(vcs: VaultVcs, catalog: str) -> None:
    """The look a dry run reports; an apply's transaction looks again under the lock."""
    if vcs.is_merge_in_progress():
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"{_DOING} failed because a merge is in progress in {catalog}.",
            fix="Finish or abort the merge (a person's act), then run it again.",
        )


def _refuse_a_case_collision(entries: Iterable[ConfiguredVault]) -> None:
    """Two configured names equal once case is folded would share a folder on many file systems."""
    first_of: dict[str, str] = {}
    for entry in entries:
        folded = entry.name.casefold()
        if folded in first_of:
            raise _case_collision(first_of[folded], entry.name)
        first_of[folded] = entry.name


def _case_collision(first: str, second: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{_DOING} failed because two configured vault names, {first} and {second}, differ only"
        " in letter case.",
        fix="Rename one of them in the configuration.",
    )


def _no_vault() -> KnoticaError:
    return KnoticaError(
        ErrorCode.NOT_CONFIGURED,
        f"{_DOING} failed because no knowledge vault is configured.",
        fix=DEFAULT_FIX[ErrorCode.NOT_CONFIGURED],
        cause=NotConfiguredCause.NO_VAULT,
    )


def _uncommitted(vcs: VaultVcs) -> list[str]:
    """Every path ``git status`` names, sorted, but the lock's folder."""
    paths = (str(entry["path"]) for entry in vcs.list_dirty_entries())
    return sorted(path for path in paths if path != _LOCKS and not path.startswith(f"{_LOCKS}/"))


def _refuse_uncommitted(uncommitted: Sequence[str]) -> KnoticaError:
    shown = ", ".join(uncommitted[:_UNCOMMITTED_SHOWN])
    more = len(uncommitted) - _UNCOMMITTED_SHOWN
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"{_DOING} failed because {len(uncommitted)} of its files hold changes not committed:"
        f" {shown}{f', and {more} more' if more > 0 else ''}.",
        fix="The catalog is generated: discard those changes by hand (a person's act), then build"
        " again. A dry run lists them.",
    )


def _buildable(gathered: Listing | FolderCollision) -> Listing:
    """The listing, once every page it renders can be a file of its own."""
    if isinstance(gathered, FolderCollision):
        raise _case_collision(gathered.first, gathered.second)
    for vault in gathered.vaults:
        _refuse_a_long_name(vault.name, vault.folder, "the vault")
        if isinstance(vault, ReadVault):
            _refuse_topics_that_collide(vault)
            for topic in vault.topics:
                _refuse_a_long_name(topic.name, topic.folder, f"{vault.name}'s topic")
    return gathered


def _refuse_topics_that_collide(vault: ReadVault) -> None:
    first_of: dict[str, str] = {}
    for topic in vault.topics:
        folded = topic.folder.casefold()
        if folded in first_of:
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"{_DOING} failed because {vault.name}'s topics {first_of[folded]} and"
                f" {topic.name} differ only in letter case, so their pages would share one file.",
                fix=f"A person renames one of the two topics in {vault.name}.",
            )
        first_of[folded] = topic.name


def _refuse_a_long_name(name: str, folder: str, what: str) -> None:
    size = len(f"{folder}{_PAGE_SUFFIX}".encode())
    if size > _FILE_NAME_MAX_BYTES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"{_DOING} failed because {what} {name} is too long: its page's file name would be"
            f" {size} bytes, at most {_FILE_NAME_MAX_BYTES}.",
            fix="A person renames it to a shorter name; each character other than an ASCII letter,"
            " a digit, '-' or '_' takes three to twelve bytes.",
        )


# --- the comparison -------------------------------------------------------------------------


def _differences(
    vcs: VaultVcs, files: Mapping[str, str], catalog: ConfiguredVault
) -> tuple[dict[str, str], tuple[str, ...]]:
    """The generated files the tip does not hold as rendered, and the tracked files not generated.

    ``log.md`` and the format record are neither: the transaction appends the log's entry and
    raises the format record, and a build that wrote or deleted either would never settle.
    """
    tip = vcs.default_tip()
    if tip is None:
        raise _unbuildable(catalog, CatalogProblem.NO_COMMIT)
    tracked = _tracked_files(vcs, tip) - set(EXEMPT_PATHS)
    held = _texts_at(vcs, tip, sorted(tracked & files.keys()))
    writes = {path: text for path, text in files.items() if held.get(path) != text}
    return writes, tuple(sorted(tracked - files.keys()))


def _tracked_files(vcs: VaultVcs, tip: str) -> set[str]:
    """Every file and link at ``tip``: each listed name that is no other name's folder."""
    names = vcs.entry_names_under(tip, "")
    folders = {name.rpartition("/")[0] for name in names}
    return set(names) - folders


def _texts_at(vcs: VaultVcs, tip: str, paths: list[str]) -> dict[str, str | None]:
    try:
        texts = vcs.read_blobs_at([(tip, path) for path in paths])
    except ValueError:
        # One of them is not text, which fails the whole batch: read each alone, so only that
        # one reads as differing.
        texts = [_text_or_none(vcs, tip, path) for path in paths]
    return dict(zip(paths, texts, strict=True))


def _text_or_none(vcs: VaultVcs, tip: str, path: str) -> str | None:
    text = vcs.text_at(tip, path)
    return text if isinstance(text, str) else None


def _changes(before: Stamp, listing: Listing, moved: Iterable[str]) -> Changes:
    """Added and removed against the stamp; changed when any page of a vault listed before moves.

    A vault's pages hold its newest commit, so a commit in it moves them too.
    """
    stamped = {entry.name for entry in before.vaults}
    listed = {vault.folder: vault.name for vault in listing.vaults}
    touched = {listed[folder] for folder in map(_folder_of_page, moved) if folder in listed}
    return Changes(
        added=tuple(sorted(set(listed.values()) - stamped)),
        changed=tuple(sorted(touched & stamped)),
        removed=tuple(sorted(stamped - set(listed.values()))),
    )


def _folder_of_page(path: str) -> str | None:
    """The vault folder a page of the catalog belongs to, or ``None`` for a file of no vault."""
    top, _, rest = path.partition("/")
    if top == SCORED_FOLDER:
        return rest.partition("/")[0]
    if top == ABOUT_FOLDER and "/" not in rest and rest.endswith(_PAGE_SUFFIX):
        return rest.removesuffix(_PAGE_SUFFIX)
    return None
