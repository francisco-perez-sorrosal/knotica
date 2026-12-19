"""A bundle of commits, its check and the one guarded move of a branch, as a mixin for ``VaultVcs``.

These are the git primitives a person's undo is made of. They live apart from ``core.vcs``
because they share no reason to change with its commit and merge surface, and because the
branch move is the one act of knotica that changes a branch without making a commit: it takes
a person's principal, the vault's mutation span and the head the caller saw, so nothing moves
that the caller did not read first. Git runs through the host's ``_run``; nothing here
starts a process, pushes, or writes under the work tree.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import span_is_active
from knotica.core.principal import Principal

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Sequence

_LOCAL_BRANCHES = "refs/heads/"


class VaultRefMoves:
    """Bundle, bundle check and guarded branch move; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The members the mixin depends on, declared for the type checker only.
        _root: Path

        def _run(
            self,
            arguments: "Sequence[str]",
            *,
            check: bool = True,
            retry_index_lock: bool = False,
            optional_locks: bool = True,
            input_text: str | None = None,
        ) -> "subprocess.CompletedProcess[str]": ...

    def git_dir(self) -> Path:
        """The vault's absolute git directory (read-only)."""
        result = self._run(["rev-parse", "--absolute-git-dir"], optional_locks=False)
        return Path(result.stdout.strip())

    def create_bundle(self, dest: Path, branch: str, base: str) -> None:
        """Write a git bundle holding every commit of ``branch`` since ``base`` into ``dest``.

        ``dest`` must lie inside the vault's git directory -- never its work tree, which a
        bundle would show as an untracked file -- and its folder is created when absent.
        Fetching the bundle's ref ``refs/heads/<branch>`` restores the branch's head as it
        is now. Raises ``GitError`` when the range holds no commit.
        """
        git_dir = self.git_dir()
        if git_dir not in Path(dest).resolve().parents:
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"A bundle was refused because {dest} is not inside the vault's git directory.",
                fix=f"Write the bundle into a folder of {git_dir}.",
            )
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        self._run(["bundle", "create", str(dest), f"{base}..{_LOCAL_BRANCHES}{branch}"])

    def verify_bundle(self, path: Path) -> None:
        """Read the whole bundle with git and raise ``GitError`` unless it can be fetched here.

        ``git bundle verify`` reads only the header and the prerequisites, so a bundle cut
        short inside its pack still passes it; ``unbundle`` checks both and then reads every
        object. On success it stores the bundle's objects, which the vault already holds, as
        a pack of their own inside the git directory; no ref changes.
        """
        self._run(["bundle", "unbundle", str(path)])

    def move_branch(
        self, branch: str, *, expected_head: str, to: str, principal: Principal
    ) -> None:
        """Move the checked-out local ``branch`` from ``expected_head`` to ``to``; no commit is made.

        Refused, before anything moves: a principal that is not a person (``ACCESS_DENIED``,
        read first), a call outside the vault's mutation span (``ACCESS_DENIED``), and, as
        ``INVALID_ARGUMENT``, a ``branch`` that is not a local branch (a remote ref is not),
        a head other than ``expected_head``, a ``branch`` the work tree is not on, a tracked
        file with an uncommitted change and a ``to`` that is not a commit. The move is
        ``reset --keep``, so the tracked files and the index equal ``to``'s tree and untracked
        files stay. Nothing is pushed and no other ref changes.
        """
        _require_a_person(principal)
        self._require_span()
        head = self._local_head(branch)
        if head != expected_head:
            raise _refused(f"{branch} is at {head or 'no commit'}, not at {expected_head}")
        self._require_checked_out_and_tracked_clean(branch)
        target = self._run(
            ["rev-parse", "--verify", "-q", f"{to}^{{commit}}"], check=False, optional_locks=False
        )
        if target.returncode != 0:
            raise _refused(f"{to} is not a commit of this vault")
        self._run(["reset", "--keep", target.stdout.strip()], retry_index_lock=True)

    def _require_span(self) -> None:
        if not span_is_active(self._root):
            raise KnoticaError(
                ErrorCode.ACCESS_DENIED,
                "A branch move was refused because the vault's mutation span is not held.",
                fix="Make the move inside the vault's mutation span, which holds its lock.",
            )

    def _local_head(self, branch: str) -> str | None:
        found = self._run(
            ["rev-parse", "--verify", "-q", f"{_LOCAL_BRANCHES}{branch}"],
            check=False,
            optional_locks=False,
        )
        return found.stdout.strip() if found.returncode == 0 else None

    def _require_checked_out_and_tracked_clean(self, branch: str) -> None:
        checked_out = self._run(["symbolic-ref", "-q", "HEAD"], check=False, optional_locks=False)
        if checked_out.stdout.strip() != f"{_LOCAL_BRANCHES}{branch}":
            raise _refused(f"the work tree is not on {branch}")
        changes = self._run(["status", "--porcelain", "--untracked-files=no"], optional_locks=False)
        if changes.stdout.strip():
            raise _refused("a tracked file has an uncommitted change")


def _require_a_person(principal: Principal) -> None:
    if principal.kind != "human":
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            f"A branch move was refused because a principal of kind {principal.kind} may not"
            " make it.",
            fix="Moving a branch is a person's act: ask the person who owns this vault.",
        )


def _refused(reason: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"A branch move was refused because {reason}; nothing moved.",
        fix="Read the vault again and make the move from what it holds now.",
    )
