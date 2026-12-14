"""Reading a path that something else names: the one seam, and the one rule.

A caller's page name, a link in a page, a note's anchor and a golden review's staging
row each *name* a path that knotica did not build. Such a path is read only when it is
not in a dot location (:func:`knotica.core.vault_layout.is_dot_location`): the place it
resolves to, below the vault's root, has a segment beginning with a dot. A path in a dot
location answers exactly as one that is not there: it does not exist, it reads as absent.

*Where* a path resolves is the store's to say (:meth:`VaultStore.location`: each ``.``
dropped, each ``..`` folded, every link followed). At a commit git follows no link in a
tree read, so the same fold is lexical.

Not applied to knotica's own records (the loop state, the golden set, a page's own path
in a transaction): knotica built those paths from its layout, and a reader of them
calls the store directly. A reader added for a path a *caller* names goes through here;
``tests/test_named_path_readers.py`` holds the list of the ones that do.
"""

from __future__ import annotations

import errno
from pathlib import PurePath, PurePosixPath

from knotica.core import vault_layout
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = ["is_canary_location", "named_exists", "read_named", "read_named_at"]

_CURRENT = "."
_PARENT = ".."


def named_exists(store: VaultStore, path: str | PurePath) -> bool:
    """Return whether ``path`` exists and is not in a dot location.

    A path that escapes the vault raises ``PathOutsideVaultError``, as
    :meth:`VaultStore.exists` does; a link that loops leads nowhere, so it does not exist.
    """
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
    location, though git holds the file. Whatever passes is read as written: git folds
    no ``..`` and follows no link in a tree.
    """
    folded = _fold(path)
    if folded is None or _is_dot(folded):
        return None
    return vcs.read_file_at(ref, path)


def is_canary_location(store: VaultStore, path: str | PurePath) -> bool:
    """Return whether ``path`` resolves to a topic's canary folder or to anything under it.

    A link that loops resolves nowhere, so it is not one.
    """
    location = _location(store, path)
    return location is not None and _is_canary(location)


def _location(store: VaultStore, path: str | PurePath) -> PurePosixPath | None:
    """Where ``store`` resolves ``path``, or ``None`` for a link that loops."""
    try:
        return store.location(path)
    except OSError as error:
        if error.errno == errno.ELOOP:
            return None
        raise


def _fold(path: str) -> PurePosixPath | None:
    """Fold ``path`` lexically, or ``None`` when it is absolute or climbs above the root."""
    candidate = PurePosixPath(path)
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
