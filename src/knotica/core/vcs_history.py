"""Read-only history queries over the vault repository, as a mixin for ``VaultVcs``.

Everything here reads git history or a blob at a ref and never mutates the
repository -- a different reason to change from the write surface in
``core.vcs``. ``VaultVcs`` inherits the mixin, so callers see one class.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Sequence


class VaultHistoryQueries:
    """Read-only history queries; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The one member the mixin depends on, declared for the type checker
        # only: the real ``_run`` lives on the host (``VaultVcs``).
        def _run(
            self,
            arguments: "Sequence[str]",
            *,
            check: bool = True,
            retry_index_lock: bool = False,
            optional_locks: bool = True,
        ) -> "subprocess.CompletedProcess[str]": ...

    def file_exists_at(self, ref: str, path: str) -> bool:
        """Return whether ``path`` exists as a blob at ``ref`` (read-only)."""
        return self._exists_at_ref(ref, path)

    def read_file_at(self, ref: str, path: str) -> str | None:
        """Return file contents at ``ref:path``, or ``None`` when absent.

        One subprocess, not two. ``git show`` already fails on a missing path,
        so probing with ``cat-file -e`` first doubled the process count of the
        hottest read in the notes layer -- anchor resolution calls this once per
        anchor, and process spawn dominates that path's wall-clock.

        Collapsing any non-zero exit to ``None`` matches the previous behaviour
        exactly: the probe ran with ``check=False``, so a bad ref or a broken
        repository already produced ``None`` here rather than raising.
        """
        result = self._run(["show", f"{ref}:{path}"], check=False, optional_locks=False)
        return result.stdout if result.returncode == 0 else None

    def diff_between(
        self,
        base: str,
        head: str,
        path: str,
        *,
        triple_dot: bool = False,
    ) -> str:
        """Return unified diff for ``path`` between ``base`` and ``head`` (read-only)."""
        sep = "..." if triple_dot else ".."
        result = self._run(
            ["diff", f"{base}{sep}{head}", "--", path],
            check=False,
            optional_locks=False,
        )
        return result.stdout

    def path_commit_shas(self, path: str, limit: int = 2) -> list[str]:
        """Return up to ``limit`` newest commit SHAs that touched ``path``."""
        if limit < 1:
            return []
        result = self._run(
            ["log", f"-{limit}", "--format=%H", "--", path],
            check=False,
            optional_locks=False,
        )
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def merge_parents(self, commit: str) -> tuple[str, str] | None:
        """Return ``(first_parent, second_parent)`` for a merge commit, else ``None``."""
        result = self._run(
            ["rev-list", "--parents", "-n", "1", commit],
            check=False,
            optional_locks=False,
        )
        parts = result.stdout.strip().split()
        if len(parts) >= 3:
            return parts[1], parts[2]
        return None

    def find_merge_commit_for_branch(self, branch_name: str) -> str | None:
        """Best-effort: newest merge commit whose message mentions ``branch_name``."""
        needle = f"Merge branch '{branch_name}'"
        result = self._run(
            [
                "log",
                "--merges",
                f"--grep={needle}",
                "-1",
                "--format=%H",
            ],
            check=False,
            optional_locks=False,
        )
        sha = result.stdout.strip()
        return sha or None

    def list_compile_merge_commits(
        self,
        topic: str,
        *,
        limit: int = 20,
    ) -> list[tuple[str, str]]:
        """Return ``(branch_name, merge_sha)`` pairs from ``--no-ff`` compile promotes."""
        prefix = f"compile/{topic.strip().strip('/')}/"
        needle = f"Merge branch '{prefix}"
        result = self._run(
            ["log", f"-{limit}", "--merges", "--format=%H %s"],
            check=False,
            optional_locks=False,
        )
        rows: list[tuple[str, str]] = []
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            merge_sha, _, subject = line.partition(" ")
            if needle not in subject:
                continue
            start = subject.find("'") + 1
            end = subject.find("'", start)
            if start <= 0 or end <= start:
                continue
            branch = subject[start:end]
            if branch.startswith(prefix):
                rows.append((branch, merge_sha))
        return rows

    def _exists_at_ref(self, ref: str, path: str) -> bool:
        """Return whether ``path`` exists as a blob at ``ref``."""
        result = self._run(["cat-file", "-e", f"{ref}:{path}"], check=False)
        return result.returncode == 0
