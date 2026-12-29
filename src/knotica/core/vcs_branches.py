"""Branch, ref and worktree operations, as a mixin for ``VaultVcs``.

They moved here from ``core.vcs`` unchanged but for one import inside ``add_worktree``, so that
module keeps its commit and merge surface and this one the branch lifecycle the loop and the
ingest session drive. ``VaultVcs`` inherits the mixin, so callers see one class. Git runs
through the host's ``_run``.

It also holds the reads the session protocol makes of the repository: a topic's recent
commits on the default branch, what a branch holds past it, and, one git process each however
many branches there are, every head under some prefixes with its tip time and which of them the
default branch already holds.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from knotica.core.operation_classes import MergeOperation, read_trailer_block
from knotica.core.principal import Principal

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Iterable, Sequence

    from knotica.core.vcs import VaultVcs


# ``%x1e`` opens each record and ``%x1f`` separates its fields; neither occurs in a hash, a time
# or a one-line subject, and the trailer paragraph is last, so it may hold anything else.
_FIELD_SEPARATOR = "\x1f"
_RECORD_SEPARATOR = "\x1e"
_COMMIT_FORMAT = "%x1e%H%x1f%ct%x1f%s%x1f%(trailers:only,unfold)"
_COMMIT_FIELD_COUNT = 4
# ``lstrip=2`` drops ``refs/heads/`` exactly, where ``refname:short`` may keep ``heads/`` when a
# tag has the same short name.
_HEAD_NAME = "%(refname:lstrip=2)"
_TIMED_TIP_FORMAT = f"{_HEAD_NAME}\t%(objectname)\t%(committerdate:unix)"
# What opens the list of what conflicted in a merge's message, one path a line after a tab.
_CONFLICTS_HEADING = "Conflicts:"
# The stages of a path in conflict: what both sides started from, ours and theirs.
_BASE_STAGE, _OUR_STAGE, _THEIR_STAGE = "1", "2", "3"
# Pinned so the trailer paragraph never depends on the user's git configuration.
_TRAILER_SEPARATORS = ("-c", "trailer.separators=:")


@dataclass(frozen=True)
class TopicCommit:
    """One commit of a topic's history: who made it, when (UTC) and its title."""

    sha: str
    committed_at: datetime
    subject: str
    principal: Principal | None


@dataclass(frozen=True)
class BranchTip:
    """A local head: its name, the commit it points at and that commit's committer time (UTC)."""

    name: str
    sha: str
    committed_at: datetime


@dataclass(frozen=True)
class BranchWork:
    """What a branch holds past the default branch.

    ``first_principal`` and ``newest_at`` are the two values a claim's holder is built from:
    ``None`` and ``None`` when the branch holds no commit, and ``first_principal`` alone
    ``None`` when its first commit carries no trailer block.
    """

    commits: int
    first_principal: Principal | None
    newest_at: datetime | None


@dataclass(frozen=True)
class OwnMerge:
    """A merge a branch holds, and the paths it met a conflict in, as its message lists them."""

    sha: str
    conflicted: tuple[str, ...]


class VaultBranchOps:
    """Branch, ref and worktree lifecycle; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The members the mixin depends on, declared for the type checker only.
        @property
        def root(self) -> Path: ...

        def default_ref(self) -> str: ...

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

    def point_branch_here(self, name: str) -> None:
        """Move local branch ``name`` to the checked-out commit and check it out, in one step.

        What ``name`` alone held is lost unless the checked-out commit contains it.
        """
        self._run(["checkout", "-B", name], retry_index_lock=True)

    def take_our_side(self) -> None:
        """Settle each conflict of the merge in progress as the checked-out side has the path.

        A path that side does not have is removed, and the merge's message names each path
        settled, for :meth:`own_merges` to read back. ``rerere`` has no part in it, whatever
        the user's setting: a conflict git settled from a resolution it had recorded is opened
        again, and git is told to forget the conflicts, or it would give this settlement to a
        later merge that must report the same one.

        Raises:
            GitError: git moved a file of that side to another name to make room for the
                other side's; nothing is settled.
        """
        self._run(["rerere", "clear"])
        settled_by_git = self._stages_by_path("--resolve-undo")
        if settled_by_git:
            self._run(["update-index", "--unresolve", "--", *settled_by_git], retry_index_lock=True)
        stages = self._stages_by_path("--unmerged")
        self._refuse_a_file_moved_aside(stages)
        held = [path for path, present in stages.items() if _OUR_STAGE in present]
        gone = [path for path, present in stages.items() if _OUR_STAGE not in present]
        if held:
            self._run(["checkout", "--ours", "--", *held], retry_index_lock=True)
            self._run(["add", "--", *held], retry_index_lock=True)
        if gone:
            self._run(["rm", "--quiet", "--", *gone], retry_index_lock=True)
        # The old name of a page both sides renamed is on neither: nothing was settled there.
        self._list_conflicts(path for path in stages if stages[path] != {_BASE_STAGE})

    def _stages_by_path(self, which: str) -> dict[str, set[str]]:
        """The stages the index holds of each path in conflict, or held before it was settled."""
        result = self._run(["ls-files", which, "-z"], optional_locks=False)
        stages: dict[str, set[str]] = {}
        for entry in filter(None, result.stdout.split("\0")):
            meta, _, path = entry.partition("\t")
            stages.setdefault(path, set()).add(meta.split()[-1])
        return stages

    def _refuse_a_file_moved_aside(self, stages: dict[str, set[str]]) -> None:
        """Raise when a path only our side has in the conflict is no path of our commit."""
        ours_alone = [
            path
            for path, present in stages.items()
            if _OUR_STAGE in present and _THEIR_STAGE not in present
        ]
        if not ours_alone:
            return
        listed = self._run(
            ["ls-tree", "-z", "--name-only", "HEAD", "--", *ours_alone], optional_locks=False
        )
        moved = set(ours_alone) - set(listed.stdout.split("\0"))
        if moved:
            from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

            raise GitError(
                "the merge moves a file aside, to a name it did not have, to make room for "
                f"what is merged in: {', '.join(sorted(moved))}"
            )

    def _list_conflicts(self, paths: "Iterable[str]") -> None:
        """Name ``paths`` in the prepared message of the merge in progress, under its subject.

        Git's own list is dropped: its lines are comments, which the user's ``commit.cleanup``
        may remove, with all that follows them.
        """
        location = self._run(["rev-parse", "--git-path", "MERGE_MSG"], optional_locks=False)
        message = self.root / location.stdout.strip()
        subject = message.read_text(encoding="utf-8").partition("\n")[0]
        listed = "".join(f"\t{path}\n" for path in paths)
        message.write_text(f"{subject}\n\n{_CONFLICTS_HEADING}\n{listed}", encoding="utf-8")

    # ------------------------------------------------------------------
    # The session protocol's reads. None writes; the first two read the default branch by its
    # name, never the checked-out one.
    # ------------------------------------------------------------------

    def topic_log(self, paths: "Sequence[str]", limit: int) -> list[TopicCommit]:
        """The ``limit`` newest commits on the default branch's tip that change one of ``paths``.

        Newest first; fewer when fewer exist. A merge commit is shown only when it changes
        a path itself, so a ``--no-ff`` merge shows its work's own commits instead.

        Raises:
            ValueError: ``limit`` is below one (git reads a negative one as "no limit") or
                ``paths`` is empty (the log would then span the whole history).
            GitError: git cannot read the default branch.
        """
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        if not paths:
            raise ValueError("paths must name at least one path to scope the log to")
        return self._commits(["-n", str(limit), self.default_ref(), "--", *paths])

    def branch_work(self, branch: str) -> BranchWork:
        """What ``branch`` holds past the default branch: its commit count, first principal, newest time.

        One ``git log`` over the commits the branch alone holds (the default branch's own
        history is never walked) after the default branch is named.

        Raises:
            GitError: ``branch`` does not exist.
        """
        commits = self._commits(["--topo-order", branch, f"^{self.default_ref()}", "--"])
        if not commits:
            return BranchWork(0, None, None)
        newest, first = commits[0], commits[-1]
        return BranchWork(len(commits), first.principal, newest.committed_at)

    def timed_branch_tips(self, prefixes: "Sequence[str]") -> list[BranchTip]:
        """Every local head under any of ``prefixes``, with its tip and its committer time.

        One git process whatever the number of heads or prefixes, so a whole vault's work can
        be read at a cost that does not grow with it. Nested names match, as in
        :meth:`list_branch_tips`. Empty when ``prefixes`` is.

        Raises:
            GitError: git cannot list the heads.
        """
        if not prefixes:
            return []
        result = self._run(
            ["for-each-ref", f"--format={_TIMED_TIP_FORMAT}", *_head_patterns(prefixes)],
            optional_locks=False,
        )
        tips: list[BranchTip] = []
        for line in result.stdout.splitlines():
            name, sha, seconds = line.split("\t")
            tips.append(BranchTip(name, sha, datetime.fromtimestamp(int(seconds), UTC)))
        return tips

    def merged_branches(self, prefixes: "Sequence[str]", into: str) -> frozenset[str]:
        """The local heads under any of ``prefixes`` whose tip ``into`` already holds.

        What :meth:`is_ancestor` answers for one head, answered for all of them by one git
        process. ``into`` is a branch name or any commit-ish.

        Raises:
            GitError: git cannot list the heads or ``into`` does not exist.
        """
        if not prefixes:
            return frozenset()
        result = self._run(
            ["for-each-ref", f"--format={_HEAD_NAME}", "--merged", into, *_head_patterns(prefixes)],
            optional_locks=False,
        )
        return frozenset(result.stdout.splitlines())

    def own_merges(self, branch: str, operation: MergeOperation) -> list[OwnMerge]:
        """Every merge recorded as ``operation`` that ``branch`` holds past the default branch.

        Those that came in with what a later one merged are among them.

        Raises:
            GitError: ``branch`` does not exist.
        """
        past_the_default = [branch, f"^{self.default_ref()}", "--"]
        result = self._run(
            ["log", "--merges", "--format=%x1e%H%n%B", *past_the_default],
            optional_locks=False,
        )
        merges: list[OwnMerge] = []
        for record in result.stdout.split(_RECORD_SEPARATOR)[1:]:
            sha, _, message = record.partition("\n")
            recorded = read_trailer_block(message)
            if recorded is not None and recorded.operation is operation:
                merges.append(OwnMerge(sha, _conflicts_listed(message)))
        return merges

    def paths_written_since(self, commit: str, branch: str) -> frozenset[str]:
        """Each path a commit ``branch`` alone holds changed after ``commit``.

        The default branch's own commits do not count, nor does what a merge took from one of
        its sides: a merge counts for the paths it leaves unlike all of them.

        Raises:
            GitError: ``commit`` or ``branch`` does not exist.
        """
        past_both = [branch, f"^{commit}", f"^{self.default_ref()}", "--"]
        result = self._run(
            ["log", "-c", "--no-renames", "--name-only", "--format=", "-z", *past_both],
            optional_locks=False,
        )
        return frozenset(filter(None, result.stdout.split("\0")))

    def _commits(self, selection: "Sequence[str]") -> list[TopicCommit]:
        """Run ``git log`` over ``selection`` and read each commit it lists."""
        result = self._run(
            [*_TRAILER_SEPARATORS, "log", f"--format={_COMMIT_FORMAT}", *selection],
            optional_locks=False,
        )
        return [_parse_commit(record) for record in result.stdout.split(_RECORD_SEPARATOR)[1:]]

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

    def has_worktree_at(self, path: str | PurePath) -> bool:
        """Whether ``path`` is the top folder of a working tree registered here (read-only).

        Git run in any other folder inside the vault answers for the vault itself.
        """
        place = Path(path)
        if not any(_same_folder(place, entry["path"]) for entry in self.list_worktrees()):
            return False
        from knotica.core.vcs import VaultVcs  # here: ``core.vcs`` imports this module

        top = VaultVcs(place)._run(
            ["rev-parse", "--show-toplevel"], check=False, optional_locks=False
        )
        return top.returncode == 0 and _same_folder(place, top.stdout.removesuffix("\n"))

    def discard_merge(self) -> None:
        """End the merge in progress here and every change of a tracked file with it.

        For a working tree whose only changes are the merge's own: ``git merge --abort`` refuses
        when a hook changed a file the merge had staged.
        """
        self._run(["reset", "--hard"], retry_index_lock=True)

    def publish_branch(self, src_ref: str, dest_name: str, *, force: bool = False) -> None:
        """Atomically rename branch ``src_ref`` to ``dest_name``.

        ``force`` renames over a branch that already has ``dest_name``; what that branch alone
        held is lost unless the caller has seen to it first.

        A single ``git branch -m`` -- the branch keeps its history and tip
        SHA; only the ref name changes. Used both to finalize an ingest
        session (``loop/wip/<topic>/source-<id8> -> loop/c/<topic>/source-<id8>``)
        and to quarantine a refused source candidate
        (``loop/c/<topic>/source-<id8> -> loop/x/<topic>/source-<id8>``) --
        in both cases the candidate becomes invisible to a scan for the old
        prefix without ever being deleted.

        Whether git renames a branch that is checked out in another worktree depends on its
        version (git 2.56 does, and that worktree's ``HEAD`` follows it). A caller that must
        work on every git removes the copy first, as ``end`` does.

        Raises:
            GitError: If ``src_ref`` does not exist, ``dest_name`` already exists
                and ``force`` is not set, or git refuses to rename a branch checked
                out elsewhere.
        """
        rename = "-M" if force else "-m"
        self._run(["branch", rename, src_ref, dest_name], retry_index_lock=True)


def _head_patterns(prefixes: "Sequence[str]") -> list[str]:
    return [f"refs/heads/{prefix}**" for prefix in prefixes]


def _same_folder(one: Path, other: str) -> bool:
    """Whether both name one folder on disk, however each is spelled.

    Git and the caller may spell one path in two letter cases or two Unicode forms.
    """
    try:
        return one.is_dir() and one.samefile(other)
    except OSError:  # ``other`` is a working tree whose folder is gone
        return False


def _conflicts_listed(message: str) -> tuple[str, ...]:
    """The paths :meth:`VaultBranchOps.take_our_side` listed in a merge's message."""
    # At line feeds alone: a page's name may hold any other line break Unicode has.
    lines = iter(message.split("\n"))
    if _CONFLICTS_HEADING not in lines:  # when it is there, the first path is read next
        return ()
    return tuple(line[1:] for line in takewhile(lambda line: line.startswith("\t"), lines))


def _parse_commit(record: str) -> TopicCommit:
    fields = record.split(_FIELD_SEPARATOR, _COMMIT_FIELD_COUNT - 1)
    if len(fields) != _COMMIT_FIELD_COUNT:
        raise ValueError(f"malformed commit record: {record[:80]!r}")
    sha, seconds, subject, trailers = fields
    recorded = read_trailer_block(trailers)
    return TopicCommit(
        sha=sha,
        committed_at=datetime.fromtimestamp(int(seconds), UTC),
        subject=subject,
        principal=None if recorded is None else recorded.principal,
    )
