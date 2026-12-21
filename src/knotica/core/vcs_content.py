"""A vault's content at a commit: the reads ``VaultVcs`` lacks for a vault it does not work in.

A mixin ``VaultVcs`` inherits. ``is_link_at`` says whether a path is a link at a commit, since
``read_file_at`` answers a link's target text as if it were the file; ``text_at`` reads after
that test and answers bytes that are not UTF-8 as a value. ``origin_address`` and
``default_tip`` read the remote's address and the default branch's newest commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Sequence

#: A symbolic link and a gitlink: the two modes ``vcs_history`` reads a path's landing by.
_LINK_MODES = frozenset({"120000", "160000"})
#: A regular file, executable or not: the only modes a batched read of blobs may trust.
_FILE_MODES = frozenset({"100644", "100755"})
#: ``git config --get`` exits 1 for a key that is not set.
_KEY_NOT_SET = 1


@dataclass(frozen=True)
class TextAbsent:
    """There is no file at the path at that commit: it is missing, or it is a folder."""


@dataclass(frozen=True)
class TextUnreadable:
    """There is something at the path that is not text to rely on: a link, or bytes not UTF-8."""

    reason: Literal["read_failed"] = "read_failed"


TextRead = str | TextAbsent | TextUnreadable


class VaultContentReads:
    """Reads of a commit's content that follow no link; the host class supplies the rest."""

    if TYPE_CHECKING:
        # The members the mixin depends on, declared for the type checker only.
        def default_branch(self) -> str: ...

        def ref_sha(self, ref: str) -> str: ...

        def read_file_at(
            self, ref: str, path: str, *, exact_unicode: bool = False
        ) -> str | None: ...

        def _run(
            self,
            arguments: Sequence[str],
            *,
            check: bool = True,
            retry_index_lock: bool = False,
            optional_locks: bool = True,
            input_text: str | None = None,
        ) -> subprocess.CompletedProcess[str]: ...

    def is_link_at(self, ref: str, path: str) -> bool:
        """Return whether ``path`` is a symbolic link or a gitlink at ``ref`` (read-only).

        A missing path, one below a linked folder and a ref naming no commit are ``False``.
        """
        result = self._run(["ls-tree", ref, "--", path], check=False, optional_locks=False)
        if result.returncode != 0:
            return False
        mode = result.stdout.split(maxsplit=1)
        return bool(mode) and mode[0] in _LINK_MODES

    def regular_files_at(self, ref: str, paths: Sequence[str]) -> frozenset[str]:
        """Return which of ``paths`` are regular files at ``ref``, from one listing (read-only).

        A link, a folder and a path git does not list are left out, so a batched read of what
        remains never takes a link's target text for a file's content.
        """
        if not paths:
            return frozenset()
        listing = self._run(["ls-tree", "-z", ref, "--", *paths], optional_locks=False)
        records = (record.partition("\t") for record in listing.stdout.split("\0") if record)
        return frozenset(path for meta, _, path in records if meta.split(" ", 1)[0] in _FILE_MODES)

    def text_at(self, ref: str, path: str) -> TextRead:
        """Return the text at ``ref:path``, never following a link (read-only).

        A link and bytes that are not UTF-8 are ``TextUnreadable``; a missing path and a
        folder are ``TextAbsent``. Nothing about the content raises.
        """
        if self.is_link_at(ref, path):
            return TextUnreadable()
        try:
            text = self.read_file_at(ref, path)
        except UnicodeDecodeError:
            return TextUnreadable()
        return TextAbsent() if text is None else text

    def origin_address(self) -> str | None:
        """Return ``remote.origin.url`` exactly as git holds it, or ``None`` when it is not set.

        The value is raw and may carry credentials; removing them is the caller's. Raises
        ``GitError`` when git cannot read its configuration for any other reason.
        """
        command = ["config", "--get", "remote.origin.url"]
        result = self._run(command, check=False, optional_locks=False)
        if result.returncode == 0:
            return result.stdout.strip() or None
        if result.returncode != _KEY_NOT_SET:
            from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

            raise GitError(
                f"git config failed (exit {result.returncode}): {result.stderr.strip()}",
                command=command,
                output=result.stderr,
            )
        return None

    def default_tip(self) -> str | None:
        """Return the newest commit of the default branch, or ``None`` when git cannot say.

        ``None`` covers no commit yet, a detached head with no ``main``, ``master`` or
        ``origin/HEAD`` to name the branch, and a named branch with no local ref (a clone
        that deleted it); the remote-tracking branch is not read.
        """
        from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

        try:
            return self.ref_sha(self.default_branch())
        except GitError:
            return None
