"""Local-filesystem ``VaultStore`` backend.

``LocalFSStore`` implements the :class:`~knotica.store.VaultStore` protocol
structurally (no inheritance -- the protocol is a typing contract, not a base
class) against a vault directory on the local disk. Stdlib only.

Two invariants carry the whole module:

* **Confinement** -- every public method funnels through :meth:`_resolve`,
  which rejects absolute paths outright and resolves the candidate (following
  symlinks) to verify it stays inside the vault root. A write or a delete is
  further refused when its path, or a folder on the way to it below the root, is
  a symbolic link, or when it has a ``..`` segment (:meth:`_resolve_unlinked`):
  through a link a page's name would alias any other file of the vault. Nothing touches the filesystem before these
  checks pass.
* **Atomicity** -- writes land in a ``tempfile.mkstemp`` file created in the
  target's own directory, are flushed and fsynced, then swapped into place
  with ``os.replace``. Same-directory placement guarantees the rename never
  crosses a filesystem boundary (a cross-device rename is a copy, not an
  atomic swap).
"""

import errno
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePath, PurePosixPath
from typing import Literal

from knotica.store import PathOutsideVaultError

_PARENT_SEGMENT = ".."


class LocalFSStore:
    """Vault storage on the local filesystem, confined to one root directory.

    Args:
        root: The vault root directory. Resolved (symlinks followed) at
            construction; must already exist and be a directory -- the store
            never creates the vault itself.

    Raises:
        NotADirectoryError: If ``root`` does not exist or is not a directory.
    """

    def __init__(self, root: str | PurePath) -> None:
        resolved = Path(root).resolve()
        if not resolved.is_dir():
            raise NotADirectoryError(f"Vault root is not an existing directory: {root}")
        self._root = resolved

    @property
    def root(self) -> Path:
        """The resolved vault root this store is confined to (read-only)."""
        return self._root

    def read_text(self, path: str | PurePath) -> str:
        """Return the UTF-8 content of the vault file at ``path``, every line ending as ``\\n``.

        Anything that exists and is neither a regular file nor a folder (a named pipe, a
        socket, a device, or a link to one) raises ``OSError`` without being opened:
        opening a pipe for reading waits for a writer for ever. A missing path and a
        folder raise what reading them raises; a link that loops raises ``OSError``
        (``ELOOP``) naming only ``path``.
        """
        return self._read(path, newline=None)

    def read_text_as_stored(self, path: str | PurePath) -> str:
        """Return the UTF-8 content of the vault file at ``path``, line endings as stored.

        Raises what :meth:`read_text` raises, for the same paths.
        """
        return self._read(path, newline="")

    def _read(self, path: str | PurePath, *, newline: str | None) -> str:
        target = self._resolve(path)
        with _loop_named_by(path):
            try:
                mode = target.stat().st_mode
            except OSError:
                return _decoded(target, newline)  # raises what a missing path raises
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise OSError(f"not a regular file: {PurePath(path).as_posix()}")
            return _decoded(target, newline)

    def write_text_atomic(self, path: str | PurePath, content: str) -> None:
        """Write ``content`` to ``path`` via a same-directory temp file + ``os.replace``.

        Creates missing parent directories inside the vault. On any failure
        the target is left exactly as it was (prior content or prior absence)
        and the temporary file is removed.
        """
        target = self._resolve_unlinked(path, "write")
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.tmp")
        try:
            with os.fdopen(descriptor, "wb") as temp_file:
                temp_file.write(content.encode("utf-8"))
                temp_file.flush()
                os.fsync(temp_file.fileno())
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def exists(self, path: str | PurePath) -> bool:
        """Return whether ``path`` exists in the vault (file or directory); a link that loops does not."""
        try:
            return self._resolve(path).exists()
        except OSError as error:
            if error.errno == errno.ELOOP:
                return False
            raise

    def list_dir(self, path: str | PurePath = "") -> list[str]:
        """Return sorted entry names of the vault directory at ``path`` (default: root).

        A link that loops raises ``OSError`` (``ELOOP``) naming only ``path``.
        """
        target = self._resolve(path)
        with _loop_named_by(path):
            return sorted(entry.name for entry in target.iterdir())

    def is_linked(self, path: str | PurePath) -> bool:
        """Return whether ``path``, or a folder on the way to it below the root, is a symbolic link.

        The check a write makes before it follows anything, asked without writing, so a
        reader can decline to read through a link. A link that points out of the vault
        answers ``True`` like any other; nothing here follows one. A missing path answers
        by what exists on the way to it.
        """
        return self._first_link(path) is not None

    def location(self, path: str | PurePath) -> PurePosixPath:
        """Return where ``path`` resolves, relative to the vault root; nothing is read or written.

        The place :meth:`read_text` would read: each ``.`` segment dropped, each ``..``
        folded into the one before it, every link on the way followed, the last one
        included. A path that does not exist answers by that fold, and the root itself
        answers ``PurePosixPath(".")``, a location with no segment. A path that escapes
        raises ``PathOutsideVaultError`` exactly as :meth:`exists` does; a link that loops
        raises ``OSError`` (``ELOOP``) naming only ``path``, on every Python.
        """
        target = self._resolve(path)
        try:
            target.stat()
        except OSError as error:
            # Python 3.13 resolves a loop without raising; only the stat meets it. Any
            # other failure (a missing path, a file on the way) leaves the fold standing.
            if error.errno == errno.ELOOP:
                raise _loop_error(path) from None
        return PurePosixPath(target.relative_to(self._root).as_posix())

    def delete(self, path: str | PurePath) -> None:
        """Delete the vault file at ``path`` (files only; directories are refused)."""
        target = self._resolve_unlinked(path, "delete")
        if target.is_dir():
            raise IsADirectoryError(f"delete() removes files only, got a directory: {path}")
        target.unlink()

    def _resolve(self, path: str | PurePath) -> Path:
        """Resolve a vault-relative ``path`` and verify it stays inside the root.

        Rejects absolute inputs before touching the filesystem, then resolves
        the joined path (following symlinks and collapsing ``..`` segments)
        and requires the result to be the root itself or a descendant of it.
        """
        candidate = PurePath(path)
        if candidate.is_absolute():
            raise PathOutsideVaultError(
                f"Vault paths must be relative to the vault root, got absolute path: {path}"
            )
        try:
            resolved = (self._root / candidate).resolve()
        except RecursionError:
            raise
        except RuntimeError:
            # Python 3.12 raises this for a link that loops, naming the machine's path;
            # 3.13 resolves nothing and lets the loop surface as ``ELOOP`` when it is used.
            raise _loop_error(path) from None
        if not resolved.is_relative_to(self._root):
            raise PathOutsideVaultError(f"Path escapes the vault root ({self._root}): {path}")
        return resolved

    def _resolve_unlinked(self, path: str | PurePath, verb: Literal["write", "delete"]) -> Path:
        """Resolve ``path`` as :meth:`_resolve` does, refusing one that passes through a link.

        Each segment below the root is checked as written, before anything follows it:
        the path itself and every folder on the way to it. A ``..`` segment is refused
        outright: through a folder that does not exist, ``missing/..`` is no location the
        check can see, while the resolution folds it away and follows the link beyond.
        The root was resolved at construction, so a vault whose root is reached through
        a link is not refused. Reads never come here. A link that loops is a link on the
        path: where the resolution stops at it (Python 3.12), the walk still refuses it.
        """
        if _PARENT_SEGMENT in PurePath(path).parts:
            raise PathOutsideVaultError(
                f"Refusing to {verb} {PurePath(path).as_posix()}: the path has a '..' "
                "segment, and knotica writes and deletes only at a path spelled without "
                "one. Name the file by its own path inside the vault."
            )
        try:
            target = self._resolve(path)
        except OSError as error:
            if error.errno != errno.ELOOP:
                raise
            self._refuse_a_link_on_the_way(path, verb)
            raise
        self._refuse_a_link_on_the_way(path, verb)
        return target

    def _refuse_a_link_on_the_way(
        self, path: str | PurePath, verb: Literal["write", "delete"]
    ) -> None:
        """Raise the link refusal when ``path``, or a folder on the way to it, is a symbolic link."""
        link = self._first_link(path)
        if link is not None:
            raise PathOutsideVaultError(
                f"Refusing to {verb} {PurePath(path).as_posix()}: {link} is a symbolic "
                "link inside the vault, and knotica never writes or deletes through a "
                "link. Replace the link with a real file or folder."
            )

    def _first_link(self, path: str | PurePath) -> str | None:
        """The first prefix of ``path`` below the root that is a symbolic link, or ``None``.

        Walks the segments as written, so a link is seen before it is followed. An
        absolute path or one with a ``..`` segment is refused, as a ``..`` could fold
        a link out of sight. With neither (``PurePath`` drops ``.`` and doubled
        separators) every prefix walked is a real location.
        """
        candidate = PurePath(path)
        if candidate.is_absolute():
            raise PathOutsideVaultError(
                f"Vault paths must be relative to the vault root, got absolute path: {path}"
            )
        if _PARENT_SEGMENT in candidate.parts:
            raise PathOutsideVaultError(
                f"Cannot tell whether {candidate.as_posix()} passes through a link: "
                "the path has a '..' segment."
            )
        walked = self._root
        for part in candidate.parts:
            walked = walked / part
            if walked.is_symlink():
                return walked.relative_to(self._root).as_posix()
        return None


@contextmanager
def _loop_named_by(path: str | PurePath) -> Iterator[None]:
    """Re-raise a link loop met on the way to ``path`` naming ``path``, not the machine's path."""
    try:
        yield
    except OSError as error:
        if error.errno != errno.ELOOP:
            raise
        raise _loop_error(path) from None


def _loop_error(path: str | PurePath) -> OSError:
    return OSError(errno.ELOOP, os.strerror(errno.ELOOP), PurePath(path).as_posix())


def _decoded(target: Path, newline: str | None) -> str:
    """The file's text decoded as UTF-8; ``newline=""`` keeps its line endings as stored."""
    with target.open(encoding="utf-8", newline=newline) as handle:
        return handle.read()
