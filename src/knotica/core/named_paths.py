"""Reading a path that something else names: the one seam, and the one rule.

A caller's page name, a link in a page, a note's anchor and a golden review's staging
row each *name* a path that knotica did not build. Such a path is read only when it is
not in a dot location (:func:`knotica.core.vault_layout.is_dot_location`): the place it
resolves to, below the vault's root, has a segment beginning with a dot. A path in a dot
location answers exactly as one that is not there: it does not exist, it reads as absent.

The path is tested twice, and the first test settles it when it can: as written, folded
lexically (each ``.`` dropped, each ``..`` folded), and a path already in a dot location
answers as absent with no link resolved, so a link inside a dot folder cannot tell a name
that exists from one that never did. Only then does the store say where the path really
resolves (:meth:`VaultStore.location`: every link followed). At a commit git follows no
link in a tree read, so the lexical fold is the whole test; the blob is then read as
written, and a name that is no path in the tree (``..`` in it included) reads as absent.

A link that loops, or one that leaves the vault, leads nowhere in it, so a path through
either answers as absent; a path that leaves the vault as written is refused, as the
store refuses it.

A path's history (the commits that touched it) is read through here too.

Not applied to knotica's own records (the loop state, the golden set, a page's own path
in a transaction): knotica built those paths from its layout, and a reader of them
calls the store directly. A reader added for a path a *caller* names goes through here.
"""

from __future__ import annotations

import errno
from collections.abc import Callable
from pathlib import PurePath, PurePosixPath

from knotica.core import vault_layout
from knotica.core.vcs import VaultVcs
from knotica.store import PathOutsideVaultError, VaultStore

__all__ = [
    "is_canary_location",
    "is_dot_location",
    "named_commits",
    "named_exists",
    "read_named",
    "read_named_at",
]

_CURRENT = "."
_PARENT = ".."


def named_exists(store: VaultStore, path: str | PurePath) -> bool:
    """Return whether ``path`` exists and is not in a dot location.

    A path that escapes the vault as written raises ``PathOutsideVaultError``, as
    :meth:`VaultStore.exists` does; a link that loops or leaves the vault leads nowhere,
    so it does not exist.
    """
    if _written_location(path) is not None:
        return False
    location = _location(store, path)
    if location is None or _is_dot(location):
        return False
    return store.exists(path)


def read_named(store: VaultStore, path: str | PurePath) -> str | None:
    """Return the text at ``path``, or ``None`` when it does not exist or is in a dot location.

    A folder, or a file that cannot be read, still raises what reading it raises.
    """
    if not named_exists(store, path):
        return None
    return store.read_text(path)


def read_named_at(vcs: VaultVcs, ref: str, path: str) -> str | None:
    """Return the text of ``path`` as it stood at ``ref``, or ``None`` when it is not there.

    ``None`` too when the lexical fold of ``path`` leaves the vault's root or is a dot
    location, though git holds the file. Whatever passes is read as written, as a path in
    the commit's tree: a ``..`` in it names no entry there, so it reads as absent.

    Git follows no link in a tree, so a link committed as the *last* segment is read as
    the link's own text (its target's name), never as the target's content; at the head
    the same name is absent. That difference stands.
    """
    folded = _fold(PurePosixPath(path))
    if folded is None or _is_dot(folded):
        return None
    return vcs.read_file_at(ref, path)


def named_commits(vcs: VaultVcs, path: str, limit: int = 2) -> list[str]:
    """Return the newest ``limit`` commits that touched ``path``, as ``path_commit_shas`` does.

    ``[]`` when the lexical fold of ``path`` leaves the vault's root or is a dot
    location: when and under what subject a file there was last committed is as much
    its content as its text is, and a name that never existed has no history.
    """
    folded = _fold(PurePosixPath(path))
    if folded is None or _is_dot(folded):
        return []
    return vcs.path_commit_shas(path, limit=limit)


def is_canary_location(store: VaultStore, path: str | PurePath) -> bool:
    """Return whether ``path``, as written or as it resolves, is at or under a topic's canary folder.

    Both are asked, because a link can lead there from anywhere, another dot folder
    included: the written name answers alone only when it already names the canary
    folder. A link that loops, and a name or a link that leaves the vault, resolve to no
    location in it, so each is one only by its written name.
    """
    return _written_or_resolved(store, path, _is_canary)


def is_dot_location(store: VaultStore, path: str | PurePath) -> bool:
    """Return whether ``path``, as written or as it resolves, is in a dot location.

    Asked of a name and never of the file behind it: a name in a dot folder that never
    existed is one as a name that exists is. A link that loops, and a name or a link that
    leaves the vault, resolve to no location in it, so each is one only by its written
    name; a path that leaves the vault as written is not one, and does not raise.
    """
    return _written_or_resolved(store, path, _is_dot)


def _written_or_resolved(
    store: VaultStore, path: str | PurePath, holds: Callable[[PurePosixPath], bool]
) -> bool:
    written = _fold(PurePosixPath(path))
    if written is not None and holds(written):
        return True
    try:
        location = _location(store, path)
    except PathOutsideVaultError:
        return False
    return location is not None and holds(location)


def _location(store: VaultStore, path: str | PurePath) -> PurePosixPath | None:
    """Where ``store`` resolves ``path``, or ``None`` when a link on the way loops or leaves the vault.

    A path that leaves the vault as written is no link's doing, and still raises.
    """
    try:
        return store.location(path)
    except PathOutsideVaultError:
        if _fold(PurePosixPath(path)) is None:
            raise
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            return None
        raise


def _written_location(path: str | PurePath) -> PurePosixPath | None:
    """The lexical fold of ``path`` when it is a dot location, else ``None``."""
    folded = _fold(PurePosixPath(path))
    return folded if folded is not None and _is_dot(folded) else None


def _fold(candidate: PurePosixPath) -> PurePosixPath | None:
    """Fold ``candidate`` lexically, or ``None`` when it is absolute or climbs above the root."""
    if candidate.is_absolute():
        return None
    parts: list[str] = []
    for part in candidate.parts:
        if part == _CURRENT:
            continue
        if part != _PARENT:
            parts.append(part)
        elif parts:
            parts.pop()
        else:
            return None
    return PurePosixPath(*parts)


# The root has no segment, so it is neither; the predicates take a location with one.
def _is_dot(location: PurePosixPath) -> bool:
    return bool(location.parts) and vault_layout.is_dot_location(location)


def _is_canary(location: PurePosixPath) -> bool:
    return bool(location.parts) and vault_layout.is_canary_location(location)
