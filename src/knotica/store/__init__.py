"""Storage boundary -- ``VaultStore`` protocol and the local filesystem backend.

Pure storage primitives: atomic temp+rename writes, reads, existence checks,
listing, a read-only symbolic-link query, a read-only location query, deletion. Knows nothing about git, logs, schemas, or records; stdlib
only. Innermost layer: anything may depend on ``store``; ``store`` depends on
nothing else in knotica. Writing the vault through this package from outside
``knotica.core.transaction`` is forbidden (enforced by the import-boundary
fitness test).

Contract summary
----------------
Every method takes a **vault-relative** path. Implementations must resolve the
path against the vault root and reject any path that is absolute or that
escapes the root (via ``..`` segments or symlinks) by raising
:class:`PathOutsideVaultError` -- uniformly, on every method, including pure
reads. A write or a delete is also refused, with the same error, when its path or a
folder on the way to it below the root is a symbolic link; reads follow links. Atomic writes go through a same-directory temporary file finalized with
``os.replace`` so that a reader never observes a partially written file and an
interrupted write leaves any prior content intact.
"""

from pathlib import PurePath, PurePosixPath
from typing import Protocol, runtime_checkable

__all__ = ["LocalFSStore", "PathOutsideVaultError", "VaultStore"]


class PathOutsideVaultError(ValueError):
    """A vault-relative path the store refuses: it escapes the root, or a mutation would follow a link.

    Raised by every :class:`VaultStore` method before any filesystem side
    effect. Covers three escape shapes: absolute input paths, ``..`` traversal
    that resolves above the root, and symlinks inside the vault whose targets
    resolve outside it. A write or a delete is also refused when its path, or a
    folder on the way to it below the root, is a symbolic link wherever it points:
    through a link a page's name would alias any other file of the vault. Subclasses :class:`ValueError` because the offending
    path is invalid input at the storage boundary, not a transient condition.
    """


@runtime_checkable
class VaultStore(Protocol):
    """Structural protocol for vault storage backends.

    Implementations provide raw file mechanics for a single vault rooted at a
    fixed directory. All paths are vault-relative; path-safety (see
    :class:`PathOutsideVaultError`) is enforced on every call. The protocol is
    deliberately minimal -- no git, no locking, no schema or record knowledge;
    those concerns live in ``knotica.core`` behind the single mutation path.

    Error contract (beyond path safety): missing files raise
    ``FileNotFoundError``; type mismatches raise ``IsADirectoryError`` /
    ``NotADirectoryError``. Implementations must not swallow these -- callers
    in ``core`` translate them into the user-facing error envelope.
    """

    def read_text(self, path: str | PurePath) -> str:
        """Return the full content of the file at ``path``, decoded as UTF-8.

        Line endings are read as Python's text mode reads them: ``\\r\\n`` and
        ``\\r`` come back as ``\\n``. Raises ``FileNotFoundError`` if the file does
        not exist and ``IsADirectoryError`` if ``path`` names a directory.
        """
        ...

    def read_text_as_stored(self, path: str | PurePath) -> str:
        """Return the content of the file at ``path``, decoded as UTF-8, line endings as stored.

        A writer that reads a file and writes it back whole reads it this way, so the
        part it keeps is the bytes that were stored. Raises what ``read_text`` raises.
        """
        ...

    def write_text_atomic(self, path: str | PurePath, content: str) -> None:
        """Write ``content`` (UTF-8) to ``path`` atomically.

        The content is written to a temporary file **in the same directory**
        as the target and moved into place with ``os.replace`` -- the rename
        never crosses a filesystem boundary, so the swap is atomic: a
        concurrent reader sees either the prior content or the new content,
        never a partial file, and an interrupted write leaves the prior
        content (or prior absence) untouched. Missing parent directories
        *inside the vault* are created; the vault root itself must already
        exist. No temporary file survives a failed write.
        """
        ...

    def exists(self, path: str | PurePath) -> bool:
        """Return whether a file or directory exists at ``path``.

        Path safety is enforced even here: an escaping path raises
        :class:`PathOutsideVaultError` rather than returning ``False``, so a
        caller bug never masquerades as absence.
        """
        ...

    def list_dir(self, path: str | PurePath = "") -> list[str]:
        """Return the sorted entry names of the directory at ``path``.

        Defaults to the vault root. Names are bare entry names (not paths),
        sorted lexicographically for deterministic output. Raises
        ``FileNotFoundError`` if the directory does not exist and
        ``NotADirectoryError`` if ``path`` names a file.
        """
        ...

    def is_linked(self, path: str | PurePath) -> bool:
        """Return whether ``path``, or a folder on the way to it below the root, is a symbolic link.

        The read-only form of the check a write or a delete makes before it refuses to
        go through a link: nothing is followed, so a link pointing out of the vault
        answers ``True`` and raises nothing. An absolute path or one with a ``..``
        segment raises :class:`PathOutsideVaultError`.
        """
        ...

    def location(self, path: str | PurePath) -> PurePosixPath:
        """Return where ``path`` resolves, relative to the vault root.

        The place :meth:`read_text` would read, asked without reading or writing: each
        ``.`` segment dropped, each ``..`` folded into the one before it, every link on
        the way followed, the last one included. A path that does not exist answers by
        that fold; the root answers ``PurePosixPath(".")``. An escaping path raises
        :class:`PathOutsideVaultError`, as :meth:`exists` does; a link that loops
        raises ``OSError`` (``ELOOP``) naming only ``path``, on every Python.
        """
        ...

    def delete(self, path: str | PurePath) -> None:
        """Delete the file at ``path``.

        Files only -- directories raise ``IsADirectoryError`` (deleting a
        tree is never a single-file storage primitive). A missing file raises
        ``FileNotFoundError``; callers wanting idempotent deletion check
        :meth:`exists` first.
        """
        ...


from knotica.store.local import LocalFSStore  # noqa: E402  (re-export; needs the names above)
