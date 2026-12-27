"""Read-only ``VaultStore`` over a tree held in memory: every path of a vault, and its texts.

A commit has no folder on disk to read. This store answers the same contract from plain data, so
what reads a vault through :class:`~knotica.store.VaultStore` reads a commit unchanged. Two
things set it apart from the store on disk, both because a tree cannot say more:

* **Nothing is followed.** A link stands where it stands, and what lies behind it is not there.
* **What has no text is no file.** Reading a link, another repository or a file whose bytes are
  not text raises the contract's ``IsADirectoryError``, which every walk over pages already
  passes over as no page.

Names are compared as they are written, so a tree reads the same on every machine: a disk that
folds case would find ``topic/Page.md`` under ``topic/page.md``, and this store does not.
"""

import errno
from collections.abc import Mapping
from enum import Enum
from pathlib import PurePath, PurePosixPath

from knotica.store import PathOutsideVaultError

__all__ = ["Opaque", "TreeStore"]

_PARENT_SEGMENT = ".."


class Opaque(Enum):
    """What stands at a path that has no text to give. No member equals any text."""

    FILE = "a file with no text to give"
    LINK = "a link"
    REPOSITORY = "another repository"


class TreeStore:
    """A vault as its file paths, each with its text as stored or what stands there instead.

    ``files`` names files alone, by vault-relative path; the folders follow from them.
    """

    def __init__(self, files: Mapping[str, str | Opaque]) -> None:
        self._files = dict(files)
        self._folders = _folders(self._files)

    def read_text(self, path: str | PurePath) -> str:
        """The text at ``path``, every line ending as ``\\n``."""
        return self.read_text_as_stored(path).replace("\r\n", "\n").replace("\r", "\n")

    def read_text_as_stored(self, path: str | PurePath) -> str:
        """The text at ``path``, line endings as stored."""
        place = _place(path)
        if place in self._folders:
            raise IsADirectoryError(f"{place or 'the vault root'} is a folder")
        held = self._files.get(place)
        if held is None:
            raise self._absent(place)
        if isinstance(held, Opaque):
            raise IsADirectoryError(f"{place} cannot be read as text: it is {held.value}")
        return held

    def exists(self, path: str | PurePath) -> bool:
        """Whether anything stands at ``path``: a folder, a file, or an entry with no text."""
        place = _place(path)
        return place in self._files or place in self._folders

    def list_dir(self, path: str | PurePath = "") -> list[str]:
        """The sorted names in the folder at ``path``. A link to a folder is no folder here."""
        place = _place(path)
        if place in self._folders:
            return sorted(self._folders[place])
        if place in self._files:
            raise NotADirectoryError(f"{place} is no folder")
        raise self._absent(place)

    def is_linked(self, path: str | PurePath) -> bool:
        """Whether ``path``, or a folder on the way to it, is a link."""
        if _PARENT_SEGMENT in PurePath(path).parts:
            raise PathOutsideVaultError(
                f"Cannot tell whether {path} passes through a link: it has a '..' segment."
            )
        return self._link_on_the_way(_place(path)) is not None

    def location(self, path: str | PurePath) -> PurePosixPath:
        """Where ``path`` stands once ``.`` and ``..`` are folded away.

        A path through a link raises ``OSError``: where the link leads is not known.
        """
        place = _place(path)
        link = self._link_on_the_way(place)
        if link is not None:
            raise OSError(f"where {place} leads is not known: {link} is a link")
        return PurePosixPath(place)

    def write_text_atomic(self, path: str | PurePath, content: str) -> None:
        """Refused: a tree is never written."""
        raise _read_only(path)

    def delete(self, path: str | PurePath) -> None:
        """Refused: a tree is never written."""
        raise _read_only(path)

    def _absent(self, place: str) -> OSError:
        """The error for a place where nothing stands: a file on the way to it is a mismatch."""
        if any(prefix in self._files for prefix in _prefixes(place)):
            return NotADirectoryError(f"a file stands on the way to {place}")
        return FileNotFoundError(f"nothing stands at {place}")

    def _link_on_the_way(self, place: str) -> str | None:
        return next((p for p in _prefixes(place) if self._files.get(p) is Opaque.LINK), None)


def _folders(files: Mapping[str, object]) -> dict[str, set[str]]:
    """The names in each folder, by the folder's path; the root is ``""`` and always there."""
    folders: dict[str, set[str]] = {"": set()}
    for path in files:
        child = path
        while child:
            parent, _, name = child.rpartition("/")
            names = folders.setdefault(parent, set())
            if name in names:
                break
            names.add(name)
            child = parent
    return folders


def _place(path: str | PurePath) -> str:
    """The vault-relative place ``path`` names, ``""`` for the root; one outside is refused."""
    given = PurePath(path)
    if given.is_absolute():
        raise PathOutsideVaultError(
            f"Vault paths must be relative to the vault root, got absolute path: {path}"
        )
    walked: list[str] = []
    for part in given.parts:
        if part != _PARENT_SEGMENT:
            walked.append(part)
        elif walked:
            walked.pop()
        else:
            raise PathOutsideVaultError(f"Path escapes the vault root: {path}")
    return "/".join(walked)


def _prefixes(place: str) -> list[str]:
    """Each folder on the way to ``place``, outermost first, and ``place`` itself."""
    parts = place.split("/")
    return ["/".join(parts[: length + 1]) for length in range(len(parts))]


def _read_only(path: str | PurePath) -> OSError:
    return OSError(errno.EROFS, "a tree in memory is read-only", _place(path))
