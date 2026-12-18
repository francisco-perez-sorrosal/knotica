"""Branch, ref and worktree operations, as a mixin for ``VaultVcs``.

They moved here from ``core.vcs`` unchanged, so that module keeps its commit and merge surface
and this one the branch lifecycle the loop and the ingest session drive. ``VaultVcs`` inherits
the mixin, so callers see one class. Git runs through the host's ``_run``.
"""

from pathlib import Path, PurePath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Sequence

    from knotica.core.vcs import VaultVcs


class VaultBranchOps:
    """Branch, ref and worktree lifecycle; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The member the mixin depends on, declared for the type checker only.
        def _run(
            self,
            arguments: "Sequence[str]",
            *,
            check: bool = True,
            retry_index_lock: bool = False,
            optional_locks: bool = True,
            input_text: str | None = None,
        ) -> "subprocess.CompletedProcess[str]": ...

    # ------------------------------------------------------------------
    # Branch lifecycle (loop runner). Not part of the path-scoped write
    # surface — adapters must still never call these; the loop orchestrator
    # and tests are the intended callers.
    # ------------------------------------------------------------------

    def list_branch_tips(self, prefix: str = "loop/") -> list[tuple[str, str]]:
        """Return ``(branch_name, tip_sha)`` for local heads under ``prefix``.

        Read-only. Empty when no matching branches exist. ``prefix`` may be empty
        to list every local head. The glob is ``**`` so nested branch names
        (``loop/c/<topic>/source-<id8>``) match — a single ``*`` stops at ``/``.
        """
        pattern = f"refs/heads/{prefix}**" if prefix else "refs/heads/**"
        result = self._run(
            ["for-each-ref", "--format=%(refname:short)\t%(objectname)", pattern],
            check=False,
            optional_locks=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        tips: list[tuple[str, str]] = []
        for line in result.stdout.splitlines():
            name, _, sha = line.partition("\t")
            if name and sha:
                tips.append((name.strip(), sha.strip()))
        return tips

    def tip_committer_iso(self, ref: str) -> str | None:
        """Return the tip committer timestamp (ISO-8601) for ``ref``, or ``None``."""
        result = self._run(
            ["log", "-1", "--format=%cI", ref],
            check=False,
            optional_locks=False,
        )
        if result.returncode != 0:
            return None
        text = result.stdout.strip()
        return text or None

    def branch_exists(self, name: str) -> bool:
        """Return whether local branch ``name`` exists."""
        result = self._run(
            ["show-ref", "--verify", "--quiet", f"refs/heads/{name}"],
            check=False,
            optional_locks=False,
        )
        return result.returncode == 0

    def ref_sha(self, ref: str) -> str:
        """Return the full object name for ``ref`` (branch, tag, or SHA)."""
        result = self._run(["rev-parse", ref], optional_locks=False)
        return result.stdout.strip()

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        """Return whether ``ancestor`` is an ancestor of ``descendant`` (inclusive)."""
        result = self._run(
            ["merge-base", "--is-ancestor", ancestor, descendant],
            check=False,
            optional_locks=False,
        )
        return result.returncode == 0

    def create_branch(self, name: str, start_ref: str = "HEAD") -> None:
        """Create local branch ``name`` at ``start_ref`` (does not switch)."""
        self._run(["branch", name, start_ref], retry_index_lock=True)

    def checkout_branch(self, name: str) -> None:
        """Switch the work tree to local branch ``name``."""
        self._run(["checkout", name], retry_index_lock=True)

    def delete_branch(self, name: str, *, force: bool = True) -> None:
        """Delete local branch ``name`` (force by default — discard a failed candidate)."""
        flag = "-D" if force else "-d"
        self._run(["branch", flag, name], retry_index_lock=True)

    def fetch_ref_from(self, other_root: str | Path, source_ref: str, dest_ref: str) -> None:
        """Fetch ``source_ref`` from another local repo into ``dest_ref`` here.

        Used to pull an eval clone's tip back onto the source as a result branch
        without a network remote.
        """
        self._run(
            ["fetch", str(Path(other_root)), f"{source_ref}:{dest_ref}"],
            retry_index_lock=True,
        )

    # ------------------------------------------------------------------
    # Worktree lifecycle. A worktree lets a multi-step operation (e.g. a
    # source-candidate ingest session) commit to a branch other than the
    # canonical repo's checked-out branch, without switching that checkout
    # or disturbing its working tree. Mirrors the branch-lifecycle group
    # above: the loop/ingest orchestration layer is the intended caller.
    # ------------------------------------------------------------------

    def add_worktree(
        self, path: str | PurePath, *, branch: str, start_ref: str = "HEAD"
    ) -> "VaultVcs":
        """Create a worktree at ``path`` checked out on a new ``branch``.

        Runs ``git worktree add -b <branch> <path> <start_ref>``, which both
        creates ``branch`` at ``start_ref`` and registers a working tree for
        it at ``path`` -- distinct from :meth:`create_branch`, which creates
        a branch without checking it out anywhere. The canonical repo's own
        checkout is untouched.

        Args:
            path: Where to create the worktree. Must not already exist.
            branch: Name of the new branch to create and check out there.
            start_ref: Commit-ish the new branch starts from.

        Returns:
            A :class:`VaultVcs` bound to the newly created worktree.

        Raises:
            GitError: If ``branch`` already exists, or the worktree cannot
                be created (e.g. ``path`` already exists).
        """
        # Imported here: ``core.vcs`` imports this module to build ``VaultVcs`` from it.
        from knotica.core.vcs import VaultVcs

        destination = Path(path)
        self._run(
            ["worktree", "add", "-b", branch, str(destination), start_ref],
            retry_index_lock=True,
        )
        return VaultVcs(destination)

    def remove_worktree(self, path: str | PurePath) -> None:
        """Remove the worktree registered at ``path``, leaving its branch intact.

        Refuses (raises :class:`GitError`) when the worktree has uncommitted
        changes -- callers must commit or discard first. The branch itself is
        never deleted; use :meth:`delete_branch` for that separately.
        """
        self._run(["worktree", "remove", str(Path(path))], retry_index_lock=True)

    def list_worktrees(self) -> list[dict[str, str]]:
        """Return registered worktrees as ``{path, sha, branch}`` (read-only).

        ``branch`` is the short ref name (e.g. ``loop/wip/<topic>/source-abc``)
        or an empty string for a detached-HEAD worktree. The canonical repo's
        own checkout is included as the first entry. Never mutates.
        """
        result = self._run(["worktree", "list", "--porcelain"], optional_locks=False)
        worktrees: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in result.stdout.splitlines():
            if not line.strip():
                if current:
                    worktrees.append(current)
                    current = {}
                continue
            key, _, value = line.partition(" ")
            if key == "worktree":
                current["path"] = value
            elif key == "HEAD":
                current["sha"] = value
            elif key == "branch":
                current["branch"] = value.removeprefix("refs/heads/")
        if current:
            worktrees.append(current)
        for entry in worktrees:
            entry.setdefault("branch", "")
        return worktrees

    def publish_branch(self, src_ref: str, dest_name: str) -> None:
        """Atomically rename branch ``src_ref`` to ``dest_name``.

        A single ``git branch -m`` -- the branch keeps its history and tip
        SHA; only the ref name changes. Used both to finalize an ingest
        session (``loop/wip/<topic>/source-<id8> -> loop/c/<topic>/source-<id8>``)
        and to quarantine a refused source candidate
        (``loop/c/<topic>/source-<id8> -> loop/x/<topic>/source-<id8>``) --
        in both cases the candidate becomes invisible to a scan for the old
        prefix without ever being deleted.

        Raises:
            GitError: If ``src_ref`` does not exist, is checked out in
                another worktree, or ``dest_name`` already exists.
        """
        self._run(["branch", "-m", src_ref, dest_name], retry_index_lock=True)
