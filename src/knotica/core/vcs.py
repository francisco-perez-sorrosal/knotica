"""Path-scoped git operations for the vault (subprocess-based, stdlib only).

``VaultVcs`` is the core's only git surface. Its API is deliberately incapable
of touching files it was not told about: every mutating operation takes an
explicit list of vault-relative paths, and there is **no** add-all, no
``reset --hard``, and no history-destroying primitive. This is structural
protection for the vault's foreign content -- a concurrent Obsidian edit to an
unrelated file can never be swept into a knotica commit or destroyed by a
knotica rollback.

Consumers of the **mutating** surface (``commit_paths``/``rollback_paths``):
``core.transaction`` only (the single mutation path). The read/checkout
``clone_to`` is additionally called by the eval harness to build an immutable
frozen-corpus clone -- it creates a fresh tree elsewhere and never touches the
live vault, so it stays outside the single-mutation-path invariant. Commit
messages are composed by the caller (the frozen grammar lives in the vault
constitution and ``core.records``); this module treats them as opaque strings.

Failures surface as :class:`GitError`, which the transaction layer maps to the
user-facing git-failure contract. Transient contention from another git
process racing this one -- an ``index.lock`` collision, or a scoped commit
landing in the narrow window while a concurrent merge holds ``MERGE_HEAD`` --
is retried a few times before giving up.
"""

import os
import shutil
import subprocess
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePath

from knotica.core.operation_classes import (
    MergeOperation,
    TransactionOperation,
    render_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.vault_layout import merge_refusal
from knotica.core.vcs_branches import VaultBranchOps
from knotica.core.vcs_content import VaultContentReads
from knotica.core.vcs_history import IncomingEntry, VaultHistoryQueries
from knotica.core.vcs_refs import LOCAL_BRANCHES, VaultRefMoves
from knotica.core.vcs_trees import VaultTreeReads

#: Seconds to wait before retrying a git command that lost a transient race
#: against another concurrent git process on the same working tree.
INDEX_LOCK_RETRY_WAIT_SECONDS = 2.0
#: Number of retries (beyond the first attempt) on transient git contention.
INDEX_LOCK_RETRIES = 3

#: Error substrings that mark a *transient* collision with another git
#: process on the same working tree -- self-clearing once that process's own
#: command finishes, so a short retry (not a real failure) is the correct
#: response. Beyond the literal ``index.lock`` file, two ``LoopRunner``
#: passes can genuinely overlap: one's scoped ``git commit`` can land in the
#: narrow window while another's ``git merge`` still holds ``MERGE_HEAD``, or
#: while its own ref update is in flight. A *real*, non-transient conflict
#: (actual overlapping content) still surfaces as a ``GitError`` once retries
#: are exhausted -- this only smooths the timing race, never masks a genuine
#: failure.
_TRANSIENT_GIT_RACE_SIGNATURES = (
    "index.lock",
    "unable to write index",
    "cannot do a partial commit during a merge",
    "cannot lock ref",
)

#: Committer identity stamped locally on an eval clone. A fresh ``git clone``
#: inherits no committer identity from the source's *local* config, so on a
#: machine with no global git identity a later commit would fail with
#: "Author identity unknown". Stamping a fixed local identity makes eval commits
#: deterministic and independent of ambient global git config. The ``.invalid``
#: TLD (RFC 2606) guarantees the address never resolves to a real mailbox.
_CLONE_COMMITTER_NAME = "knotica eval harness"
_CLONE_COMMITTER_EMAIL = "eval@knotica.invalid"

_GIT_COMMAND_TIMEOUT_SECONDS = 60.0

#: How git's raw comparison spells a path that is not there, and a plain file.
_NO_FILE_MODE = "000000"
_PLAIN_FILE_MODE = "100644"


class GitError(Exception):
    """A git command failed; carries the command and its combined output.

    The mutation transaction maps this to the user-facing git-failure result.
    """

    def __init__(self, message: str, *, command: Sequence[str] = (), output: str = "") -> None:
        super().__init__(message)
        self.command = tuple(command)
        self.output = output


class MachineRecordMergeError(GitError):
    """A merge was refused, and no merge is left in progress: it would change a protected path.

    ``paths`` names each record the merge would have changed, and each link or file it
    would have stood in for a folder they are read through; ``refused`` says what each is.
    """

    def __init__(self, branch: str, refused: Sequence[tuple[str, str]]) -> None:
        self.branch = branch
        self.refused = tuple(refused)
        self.paths = tuple(path for path, _ in self.refused)
        named = "; ".join(f"{path} ({what})" for path, what in self.refused)
        super().__init__(
            f"refusing to merge {branch!r}: it brings in {named}. A topic's loop state, "
            "measurement records and frozen golden set are written on the default branch "
            "by knotica's own writers (the golden set by a person's freeze); git's control "
            "files are written there directly (a person's commit, the vault template's "
            "install, the loop's repair of the log's merge rule), never by a merge; no "
            "link may stand in for a folder they are read through. Rebuild the branch "
            "without them"
        )


class VaultVcs(
    VaultHistoryQueries, VaultRefMoves, VaultBranchOps, VaultContentReads, VaultTreeReads
):
    """Path-scoped git wrapper bound to one vault repository.

    Args:
        root: The vault root (must be an existing directory; expected to be a
            git work tree -- commands raise :class:`GitError` otherwise).
    """

    def __init__(self, root: str | PurePath) -> None:
        resolved = Path(root).resolve()
        if not resolved.is_dir():
            raise NotADirectoryError(f"Vault root is not an existing directory: {root}")
        self._root = resolved

    @property
    def root(self) -> Path:
        """The resolved vault root this wrapper operates on (read-only)."""
        return self._root

    def head_sha(self) -> str:
        """Return the full SHA of the current ``HEAD`` commit."""
        result = self._run(["rev-parse", "HEAD"])
        return result.stdout.strip()

    def current_branch(self) -> str | None:
        """Return the current branch name, or ``None`` when ``HEAD`` is detached.

        Read-only inspection for ``knotica doctor``/``status`` -- never mutates.
        """
        result = self._run(["rev-parse", "--abbrev-ref", "HEAD"], optional_locks=False)
        branch = result.stdout.strip()
        return None if branch == "HEAD" else branch

    def unpushed_count(self) -> int | None:
        """Return commits on ``HEAD`` not yet on its upstream.

        ``None`` when the branch tracks no upstream (no remote configured) --
        there is nothing to be behind. Read-only; never mutates.
        """
        upstream = self._run(
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
            check=False,
            optional_locks=False,
        )
        if upstream.returncode != 0 or not upstream.stdout.strip():
            return None
        result = self._run(["rev-list", "--count", "@{upstream}..HEAD"], optional_locks=False)
        return int(result.stdout.strip() or "0")

    def changed_paths(
        self, base: str, head: str = "HEAD", *, triple_dot: bool = False
    ) -> list[str]:
        """Repo-relative paths that differ between ``base`` and ``head`` (read-only).

        ``triple_dot=True`` reads only what ``head`` changed since it forked from ``base``.
        """
        sep = "..." if triple_dot else ".."
        result = self._run(["diff", "--name-only", f"{base}{sep}{head}"], optional_locks=False)
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def commit_timestamp(self, commit: str) -> int:
        """The commit's committer timestamp (unix seconds; read-only)."""
        result = self._run(["log", "-1", "--format=%ct", commit], optional_locks=False)
        return int(result.stdout.strip() or "0")

    def commit_subject(self, commit: str) -> str:
        """The commit's subject line -- the first line of its message (read-only)."""
        result = self._run(["log", "-1", "--format=%s", commit], optional_locks=False)
        return result.stdout.strip()

    def is_dirty(self, paths: Sequence[str | PurePath] | None = None) -> bool:
        """Return whether the work tree has uncommitted changes.

        Args:
            paths: Optional vault-relative paths to restrict the check to.
                ``None`` checks the whole tree (untracked files included).
        """
        command = ["status", "--porcelain"]
        if paths is not None:
            command += ["--", *_normalize_paths(paths)]
        result = self._run(command, optional_locks=False)
        return bool(result.stdout.strip())

    def list_dirty_entries(self) -> list[dict[str, str | bool]]:
        """Return porcelain dirty entries as path-scoped repair candidates.

        Read-only. Each entry is ``{path, code, tracked, untracked}`` where
        ``code`` is the two-letter porcelain status (e.g. `` M``, ``??``).
        Rename lines use the destination path. Never mutates.
        """
        result = self._run(["status", "--porcelain"], optional_locks=False)
        entries: list[dict[str, str | bool]] = []
        for line in result.stdout.splitlines():
            if len(line) < 4:
                continue
            code = line[:2]
            rest = line[3:]
            path = rest.split(" -> ", 1)[1] if " -> " in rest else rest
            path = path.strip().strip('"')
            if not path:
                continue
            untracked = code == "??"
            entries.append(
                {
                    "path": PurePath(path).as_posix(),
                    "code": code,
                    "tracked": not untracked,
                    "untracked": untracked,
                }
            )
        return entries

    def clone_to(self, dest_root: str | PurePath, ref: str | None = None) -> "VaultVcs":
        """Clone this vault to ``dest_root`` and return a ``VaultVcs`` on the clone.

        Runs ``git clone <this-root> <dest_root>`` and, when ``ref`` is given,
        checks that commit-ish out on the clone. The returned wrapper is bound to
        the clone, which is the same shape as any vault root -- so
        :class:`~knotica.store.LocalFSStore`, the search backend, and
        ``VaultTransaction`` all work against it unchanged.

        This is the frozen-corpus mechanism: an eval loop clones the live vault
        to a throwaway tree, works there, and leaves the source byte-identical.
        ``clone_to`` is a read/checkout operation -- it only reads the source and
        writes a fresh tree elsewhere, never mutating the live vault -- which is
        why it lives here (keeping all git subprocess in one module) rather than
        in a separate clone module, and why it is absent from the mutating
        surface the single-mutation-path fitness test guards.

        A fresh clone inherits no committer identity from the source's local git
        config, so a fixed local identity is stamped on the clone (and gpg
        signing disabled) -- see :func:`_stamp_committer_identity` -- so a later
        eval ``VaultTransaction`` commit succeeds regardless of the machine's
        ambient global git config, and ``head_sha()`` on the returned wrapper
        yields the pinned corpus SHA.

        Args:
            dest_root: Where to create the clone. ``git clone`` creates this
                directory; it must not already exist.
            ref: Optional commit-ish to check out after cloning. ``None`` leaves
                the clone on the source's default ``HEAD``.

        Returns:
            A :class:`VaultVcs` bound to the freshly created clone.

        Raises:
            GitError: If the clone or the optional checkout fails.
        """
        destination = Path(dest_root)
        self._run(["clone", str(self._root), str(destination)])
        clone = VaultVcs(destination)
        clone._stamp_committer_identity()
        if ref is not None:
            clone._run(["checkout", ref], retry_index_lock=True)
        return clone

    def _stamp_committer_identity(self) -> None:
        """Set a fixed local committer identity and disable gpg signing here.

        Local git config overrides global, so this makes the eval committer
        identity deterministic on every machine and lets a commit succeed even
        where no global identity is configured (a fresh clone inherits none).
        """
        self._run(["config", "user.name", _CLONE_COMMITTER_NAME])
        self._run(["config", "user.email", _CLONE_COMMITTER_EMAIL])
        self._run(["config", "commit.gpgsign", "false"])

    def commit_paths(
        self,
        paths: Sequence[str | PurePath],
        message: str,
        *,
        principal: Principal,
        operation: TransactionOperation,
    ) -> str:
        """Stage and commit exactly the given paths; return the new commit SHA.

        Both the ``add`` and the ``commit`` are scoped to ``paths`` -- content
        staged by anyone else stays staged and uncommitted. Deletions of the
        named paths are recorded too (``git add`` stages a named deletion).

        A trailer block naming ``principal`` and ``operation`` follows the
        subject as the message's last paragraph.

        Raises:
            ValueError: If ``paths`` is empty (an unscoped commit is exactly
                the operation this API exists to forbid).
            GitError: If the commit fails -- including "nothing to commit"
                for the given paths (callers detect no-ops beforehand).
        """
        normalized = _normalize_paths(paths)
        if not normalized:
            raise ValueError(
                "commit_paths() requires at least one path; refusing an unscoped commit"
            )
        block = render_trailer_block(principal, operation)
        self._run(["add", "--", *normalized], retry_index_lock=True)
        self._run(["commit", "-m", message, "-m", block, "--", *normalized], retry_index_lock=True)
        return self.head_sha()

    def rollback_paths(self, paths: Sequence[str | PurePath], ref: str) -> None:
        """Restore exactly the given paths to their state at ``ref``.

        Paths that existed at ``ref`` are checked out from it (index and work
        tree); paths that did not exist there are unstaged and deleted. All
        other files -- tracked, staged, or untracked -- are left untouched:
        this is the path-scoped replacement for ``reset --hard``.

        Raises:
            ValueError: If ``paths`` is empty.
            GitError: If any restore command fails.
        """
        normalized = _normalize_paths(paths)
        if not normalized:
            raise ValueError("rollback_paths() requires at least one path")
        existing_at_ref = [path for path in normalized if self._exists_at_ref(ref, path)]
        created_since_ref = [path for path in normalized if path not in existing_at_ref]
        if existing_at_ref:
            self._run(["checkout", ref, "--", *existing_at_ref], retry_index_lock=True)
        if created_since_ref:
            self._remove_created_paths(created_since_ref)

    def default_branch(self) -> str:
        """Best-effort default branch name (``main`` / ``master`` / current)."""
        symbolic = self._run(
            ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
            check=False,
            optional_locks=False,
        )
        if symbolic.returncode == 0:
            remote_head = symbolic.stdout.strip()  # e.g. origin/main
            if "/" in remote_head:
                return remote_head.split("/", 1)[1]
        for candidate in ("main", "master"):
            probe = self._run(
                ["show-ref", "--verify", "--quiet", f"refs/heads/{candidate}"],
                check=False,
                optional_locks=False,
            )
            if probe.returncode == 0:
                return candidate
        current = self.current_branch()
        if current is not None:
            return current
        raise GitError("could not determine the vault's default branch")

    def default_ref(self) -> str:
        """The default branch as git's full ref, for every read of its commits.

        :meth:`default_branch` is the name, to show, compare or check out. Git looks a bare name
        up among the tags first, so a tag named like the branch would be read in its place.
        """
        name = self.default_branch()
        # Git itself names a checked-out branch ``heads/<name>`` when a tag shadows it.
        if name.startswith("heads/") and not self.branch_exists(name):
            return f"refs/{name}"
        return f"{LOCAL_BRANCHES}{name}"

    def merge_branch(
        self,
        branch: str,
        *,
        principal: Principal,
        operation: MergeOperation,
        ff_only: bool = False,
        no_ff: bool = False,
    ) -> str:
        """Merge ``branch`` into ``HEAD``; return the new tip SHA.

        ``ff_only=True`` refuses non-fast-forward merges. ``no_ff=True`` forces a
        merge commit (used by compile promote for a clear audit trail). The loop
        runner uses a regular merge by default because mid-cycle ``loop-state.json``
        commits on the default branch can diverge from a candidate that branched earlier.

        A merge commit carries git's own message followed by the trailer block
        naming ``principal`` and ``operation``; a fast-forward or an up-to-date
        merge makes no commit and needs none. A conflict raises :class:`GitError`
        and leaves the merge in progress for :meth:`continue_merge`.

        No merge may change a topic's loop state, a measurement record, the record of a
        candidate's verdict, its frozen golden set or any other record only knotica writes,
        nor one of git's control files, nor leave a link at the vault's top level or at
        or under a machine folder, or a file where one of a topic's folders belongs
        (``vault_layout.merge_refusal``). The complete check judges the merge's own result:
        what is staged for the merge commit, conflicted entries included, against ``HEAD``;
        a refusal aborts the merge. A cheap check first refuses the common case before git
        touches the working tree (:meth:`_refuse_predicted`); for a fast-forward, which
        makes no commit, it is the comparison of the branch's tree with ``HEAD``. What the
        default branch wrote after the fork never counts against the branch.

        Raises:
            MachineRecordMergeError: If the merge would change a protected location; no
                merge is then in progress.
            GitError: If the merge fails or conflicts.
        """
        self._refuse_predicted(branch)
        args = ["merge", "--no-commit"]
        if ff_only:
            args.append("--ff-only")
        elif no_ff:
            args.append("--no-ff")
        args.append(branch)
        try:
            self._run(args, retry_index_lock=True)
        except GitError:
            self._refuse_staged_merge(branch)
            raise
        if self.is_merge_in_progress():
            self._refuse_staged_merge(branch)
            self._commit_prepared_merge(render_trailer_block(principal, operation))
        return self.head_sha()

    def predicted_merge_refusals(self, branch: str, into: str = "HEAD") -> list[tuple[str, str]]:
        """Each file ``branch`` changed since its fork from ``into`` that no merge may leave, with why.

        Read-only. Exact when the branch and ``into`` share one merge base, and so for a
        fast-forward, whose one base is ``into``. With several bases (each side merged the
        other) git diffs against one of them while the merge starts from all of them, so the
        prediction both misses and over-counts: it stands aside and answers nothing.
        """
        if len(self.merge_bases(into, branch)) != 1:
            return []
        return _refusals(self.incoming_entries(into, branch))

    def _refuse_predicted(self, branch: str) -> None:
        """Refuse, before git merges anything, a branch whose change since its fork is refused."""
        refused = self.predicted_merge_refusals(branch)
        if refused:
            raise MachineRecordMergeError(branch, refused)

    def _refuse_staged_merge(self, branch: str | None = None) -> None:
        """Abort the merge in progress and raise when what it would commit is refused."""
        if not self.is_merge_in_progress():
            return
        refused = _refusals(self.staged_entries())
        if refused:
            merging = branch or self.ref_sha("MERGE_HEAD")
            self.abort_merge()
            raise MachineRecordMergeError(merging, refused)

    def is_merge_in_progress(self) -> bool:
        """Return whether a merge is in progress (``MERGE_HEAD`` exists)."""
        result = self._run(
            ["rev-parse", "-q", "--verify", "MERGE_HEAD"],
            check=False,
            optional_locks=False,
        )
        return result.returncode == 0

    def unmerged_paths(self) -> list[str]:
        """Return vault-relative paths with unresolved merge conflicts.

        Read with ``diff-files``: the porcelain ``git diff`` refreshes a stale index file even
        when told to take no optional lock, and a read must leave the index as it was. Every
        path is as git stored it, never quoted for a non-ASCII byte (``-z``); bytes that are not
        UTF-8 are written as escapes. Raises :class:`GitError` when git cannot answer.
        """
        listed = self._run_bytes(["diff-files", "--name-only", "--diff-filter=U", "-z"])
        names = listed.decode("utf-8", errors="backslashreplace").split("\0")
        return list(dict.fromkeys(filter(None, names)))

    def checkout_merge_side(self, path: str, side: str) -> None:
        """Check out ``ours`` or ``theirs`` for one conflicted path during a merge."""
        if side not in {"ours", "theirs"}:
            raise ValueError("side must be 'ours' or 'theirs'")
        self._run(["checkout", f"--{side}", "--", path], retry_index_lock=True)
        self._run(["add", "--", path], retry_index_lock=True)

    def continue_merge(
        self,
        *,
        principal: Principal,
        operation: MergeOperation,
    ) -> str:
        """Complete an in-progress merge with git's prepared merge message.

        The trailer block naming ``principal`` and ``operation`` follows that message.
        What the caller's resolution staged is judged as :meth:`merge_branch` judges a merge.

        Raises:
            MachineRecordMergeError: If the merge would change a protected location; the
                merge is then aborted.
        """
        self._refuse_staged_merge()
        self._commit_prepared_merge(render_trailer_block(principal, operation))
        return self.head_sha()

    def _commit_prepared_merge(self, block: str) -> None:
        """Commit the merge in progress: git's prepared message, then the block.

        ``-F -`` applies the same ``whitespace`` cleanup ``--no-edit`` does, so git's
        message stays byte for byte above the block.
        """
        path = self._run(["rev-parse", "--git-path", "MERGE_MSG"], optional_locks=False)
        prepared = (self._root / path.stdout.strip()).read_text(encoding="utf-8")
        message = f"{prepared.rstrip()}\n\n{block}\n"
        self._run(["commit", "-F", "-"], retry_index_lock=True, input_text=message)

    def abort_merge(self) -> None:
        """Abort an in-progress merge and restore ``HEAD``."""
        self._run(["merge", "--abort"], retry_index_lock=True)

    def heal_git_mutation_state(self) -> None:
        """Clear crash-left mutation state so a fresh span starts git-clean.

        A pass that crashed mid-span auto-releases its vault flock (the OS drops
        it on process death) but can leave a dangling ``MERGE_HEAD`` or a stale
        ``.git/index.lock`` behind, either of which would break the next pass's
        commit. Called at span entry *while the vault flock is held* -- so no live
        knotica git process owns that index lock and any leftover is a crash
        remnant, safe to clear. The stale index lock is removed before aborting
        the merge because ``git merge --abort`` itself needs the index.
        Idempotent: a no-op on an already-clean tree.
        """
        self.clear_stale_index_lock()
        if self.is_merge_in_progress():
            self.abort_merge()

    def clear_stale_index_lock(self) -> None:
        """Remove a leftover ``.git/index.lock`` (safe only under the vault flock).

        The whole heal of a caller that refuses a merge in progress: it aborts none, so a
        person's merge that appears after the caller looked is left to its owner.
        """
        git_dir = self._root / ".git"
        if not git_dir.is_dir():
            return
        (git_dir / "index.lock").unlink(missing_ok=True)

    def push(self, remote: str, refspec: str) -> None:
        """Push ``refspec`` to ``remote`` (e.g. ``main`` or ``loop/result/abc``)."""
        self._run(["push", remote, refspec], retry_index_lock=True)

    def _remove_created_paths(self, paths: list[str]) -> None:
        """Unstage and delete paths that did not exist at the rollback ref."""
        self._run(
            ["rm", "--cached", "--ignore-unmatch", "--quiet", "--", *paths],
            retry_index_lock=True,
        )
        for path in paths:
            (self._root / path).unlink(missing_ok=True)

    def _run(
        self,
        arguments: Sequence[str],
        *,
        check: bool = True,
        retry_index_lock: bool = False,
        optional_locks: bool = True,
        input_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run git in the vault root; retry on transient concurrent-git contention.

        ``--literal-pathspecs`` disables glob magic so vault paths are always
        taken verbatim -- a page named ``*.md`` must never widen a pathspec.
        """
        command = ["git", "--literal-pathspecs", *arguments]
        env = dict(os.environ)
        if not optional_locks:
            env["GIT_OPTIONAL_LOCKS"] = "0"
        attempts = 1 + (INDEX_LOCK_RETRIES if retry_index_lock else 0)
        for attempt in range(attempts):
            result = subprocess.run(
                command,
                cwd=self._root,
                env=env,
                input=input_text,
                capture_output=True,
                encoding="utf-8",
                timeout=_GIT_COMMAND_TIMEOUT_SECONDS,
            )
            if result.returncode == 0 or not check:
                return result
            transient_race = any(
                signature in result.stderr.lower() for signature in _TRANSIENT_GIT_RACE_SIGNATURES
            )
            if transient_race and attempt < attempts - 1:
                time.sleep(INDEX_LOCK_RETRY_WAIT_SECONDS)
                continue
            raise GitError(
                f"git {arguments[0]} failed in {self._root} (exit {result.returncode}): "
                f"{result.stderr.strip() or result.stdout.strip()}",
                command=command,
                output=result.stderr + result.stdout,
            )
        raise AssertionError("unreachable: retry loop always returns or raises")

    def _run_bytes(self, arguments: Sequence[str], input_bytes: bytes = b"") -> bytes:
        """Run one git read in the vault root and return its output exactly as git wrote it.

        For reads alone: git takes no optional lock, and in a partial clone it fetches no
        object the clone left out, which would write to the repository and ask the network.
        Every failure is a :class:`GitError`, a read that outlasts the timeout included.
        """
        command = ["git", "--literal-pathspecs", *arguments]
        try:
            result = subprocess.run(
                command,
                cwd=self._root,
                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"},
                input=input_bytes,
                capture_output=True,
                timeout=_GIT_COMMAND_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as error:
            raise GitError(
                f"git {arguments[0]} did not finish in {self._root}", command=command
            ) from error
        if result.returncode != 0:
            complaint = result.stderr.decode("utf-8", errors="replace").strip()
            raise GitError(
                f"git {arguments[0]} failed in {self._root} (exit {result.returncode}): "
                f"{complaint}",
                command=command,
                output=complaint,
            )
        return result.stdout


@dataclass(frozen=True)
class StagedFile:
    """A plain file staged otherwise than ``HEAD`` holds it, by the ids of the two contents.

    ``held_id`` is ``None`` where ``HEAD`` holds nothing at the path.
    """

    path: str
    object_id: str
    held_id: str | None


def staged_files(vcs: VaultVcs) -> list[StagedFile]:
    """Return each plain file added or changed in the index of ``vcs``, in one git call (read-only).

    A removal, a link, a change of mode and a path in conflict are left out. A name that is not
    UTF-8 is written with escapes. Raises :class:`GitError` when git cannot compare the two.
    """
    compared = ["diff-index", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev", "HEAD"]
    fields = vcs._run_bytes(compared).split(b"\0")[:-1]
    found = []
    for told, name in zip(fields[::2], fields[1::2], strict=True):
        held_mode, mode, held_id, object_id, _ = told.decode().removeprefix(":").split()
        if mode == _PLAIN_FILE_MODE and held_mode in (_NO_FILE_MODE, _PLAIN_FILE_MODE):
            path = name.decode("utf-8", errors="backslashreplace")
            held = None if held_mode == _NO_FILE_MODE else held_id
            found.append(StagedFile(path, object_id, held))
    return found


@contextmanager
def discarded_clone(clone_root: Path) -> Iterator[None]:
    """Run a block against a throwaway clone, then delete the clone directory.

    The disposal counterpart to :meth:`VaultVcs.clone_to`. A consumer that reads
    a clone well past the operation that made it -- the loop fetches the eval
    commit home as a result branch, then reads the regression manifest out of
    the clone -- cannot release the directory at its last read, and a cycle with
    several exits must release on every one of them. Hence a context manager.

    Takes the path, not the eval outcome that carries it: disposal needs only
    the directory, and the narrower parameter keeps this module free of any
    dependency on the loop's ``EvalOutcome``.

    Not every clone consumer wants this. ``evals.harness.run_eval`` hands its
    clone to its caller: the ordinary evaluation command keeps it, so a person
    can review the eval commit there, while the arena and a measurement's
    repeats release theirs once the number is read.
    """
    try:
        yield
    finally:
        shutil.rmtree(clone_root, ignore_errors=True)


def _refusals(entries: Sequence[IncomingEntry]) -> list[tuple[str, str]]:
    """Each entry no merge may leave, with what it is (``vault_layout.merge_refusal``)."""
    return [
        (entry.path, what)
        for entry in entries
        if (what := merge_refusal(entry.path, entry.landing)) is not None
    ]


def _normalize_paths(paths: Sequence[str | PurePath]) -> list[str]:
    """Normalize vault-relative paths to POSIX strings, rejecting absolutes."""
    normalized: list[str] = []
    for path in paths:
        pure = PurePath(path)
        if pure.is_absolute():
            raise ValueError(f"Vault paths must be relative to the vault root: {path}")
        normalized.append(pure.as_posix())
    return normalized
