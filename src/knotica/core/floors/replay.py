"""The replay: each commit of the default branch's own line judged by the floors, as a value.

A commit is judged, for a topic, when it has a parent and adds, changes or removes a page of
that topic; it is read against its first parent, so a merge is one change. Asked to, the replay
joins the judged commits of a topic that follow one another closely into a run, and reads the run
as one change: from the first parent of its first commit to its last.

Everything comes from commits: nothing is checked out, written or locked, and what stands
uncommitted is never seen. Two replays of one history are therefore equal, wherever and whenever
they run.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from knotica.core.floors.change import Entry, EntryKind, Snapshot
from knotica.core.floors.judge import judge, unreadable_verdict
from knotica.core.floors.read import ChangeReader, UnreadableChangeError
from knotica.core.floors.verdict import Floor, Outcome, Verdict
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.vault_layout import RESERVED_TOP_LEVEL_NAMES
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_trees import LineCommit

__all__ = [
    "JudgedRun",
    "Progress",
    "Replay",
    "TopicReplay",
    "UnreadableHistoryError",
    "replay",
]

#: Told before each commit of a topic's walk: the topic, how many commits of the line are done,
#: and how many the line holds.
Progress = Callable[[str, int, int], None]

_UNDATED = "the commit holds no committer date git can read"
_SECONDS_PER_MINUTE = 60


class UnreadableHistoryError(Exception):
    """The replay cannot begin. The message says why, and never names the vault's place on disk."""


@dataclass(frozen=True)
class JudgedRun:
    """Commits of the line read as one change, and the verdict of what it did to one topic.

    ``commit`` is the run's last, as git tells it, and ``earlier`` those joined before it, oldest
    first: none, unless the replay was asked to join commits.
    """

    commit: LineCommit
    verdict: Verdict
    earlier: tuple[LineCommit, ...] = ()

    @property
    def commits(self) -> tuple[LineCommit, ...]:
        return (*self.earlier, self.commit)

    @property
    def principal(self) -> Principal | None:
        """The one that every commit of the run names, by whatever surface it acted."""
        last = self.commit.principal
        named = {
            None if one.principal is None else (one.principal.kind, one.principal.id)
            for one in self.commits
        }
        return last if len(named) == 1 else None


@dataclass(frozen=True)
class TopicReplay:
    """One topic's walk of the line: what was judged, oldest first, and the counts over it."""

    topic: str
    commits_on_the_line: int
    judged: tuple[JudgedRun, ...]

    @property
    def commits_judged(self) -> int:
        """Those a verdict covers: more than there are verdicts when some were joined."""
        return sum(len(run.commits) for run in self.judged)

    @property
    def commits_not_judged(self) -> int:
        """Those that change no page of the topic, and the first."""
        return self.commits_on_the_line - self.commits_judged

    @property
    def verdicts_by_outcome(self) -> dict[Outcome, int]:
        return _by_outcome(one.verdict.outcome for one in self.judged)

    @property
    def floors_by_outcome(self) -> dict[Floor, dict[Outcome, int]]:
        return {
            floor: _by_outcome(one.verdict.floors[floor].outcome for one in self.judged)
            for floor in Floor
        }


@dataclass(frozen=True)
class Replay:
    """The replay of one vault: the tip it was read at, and each topic replayed."""

    tip: str
    topics: tuple[TopicReplay, ...]


def replay(
    vcs: VaultVcs,
    topic: str | None,
    *,
    within_minutes: int = 0,
    progress: Progress | None = None,
) -> Replay:
    """Judge the history of ``topic``, or of every topic of the tip's tree when it is ``None``.

    A judged commit dated at most ``within_minutes`` from the topic's judged commit before it is
    read with it as one change; with 0 each commit is read alone, those of one second too.
    Raises :class:`~knotica.core.page.TopicNotFoundError` for a topic the tip does not hold and
    :class:`UnreadableHistoryError` when there is no default branch whose history git can read.
    A commit that cannot be judged raises nothing: its verdict is doubtful and says why.
    """
    tip = vcs.default_tip()
    if tip is None:
        raise UnreadableHistoryError("the vault has no commit on a default branch")
    try:
        topics = _topics_at(vcs, tip)
        line = tuple(reversed(vcs.line_commits(tip)))
    except (GitError, ValueError) as error:
        raise UnreadableHistoryError("git cannot read the default branch's history") from error
    if topic is not None:
        name = topic.strip().strip("/")
        if name not in topics:
            raise TopicNotFoundError(name)
        topics = (name,)
    reader = ChangeReader(vcs)
    return Replay(
        tip, tuple(_replayed(reader, line, name, within_minutes, progress) for name in topics)
    )


def _topics_at(vcs: VaultVcs, commit: str) -> tuple[str, ...]:
    """The topics of ``commit``'s tree: its top-level folders that are no machine or family
    folder, sorted."""
    folders = {path.partition("/")[0] for path in vcs.tree_entries(commit) if "/" in path}
    return tuple(
        sorted(
            name
            for name in folders
            if not name.startswith(".") and name not in RESERVED_TOP_LEVEL_NAMES
        )
    )


@dataclass(frozen=True)
class _Run:
    """Commits to read as one change against ``base``, oldest first."""

    base: str
    commits: tuple[LineCommit, ...]


def _replayed(
    reader: ChangeReader,
    line: Sequence[LineCommit],
    topic: str,
    within_minutes: int,
    progress: Progress | None,
) -> TopicReplay:
    judged: list[JudgedRun] = []
    run: _Run | None = None
    for done, commit in enumerate(line):
        if progress is not None:
            progress(topic, done, len(line))
        if commit.first_parent is None or not _may_change_a_page(commit, topic):
            continue
        if run is not None and _joins(reader, run.commits[-1], commit, within_minutes):
            run = replace(run, commits=(*run.commits, commit))
            continue
        if run is not None:
            judged.append(_judged(reader, topic, run))
        run = _Run(commit.first_parent, (commit,))
    if run is not None:
        judged.append(_judged(reader, topic, run))
    return TopicReplay(topic, len(line), tuple(judged))


def _joins(
    reader: ChangeReader, before: LineCommit, commit: LineCommit, within_minutes: int
) -> bool:
    """Whether ``commit`` continues the run that ends at ``before``.

    A clock may go backwards along the line, so the gap is a distance: a date a little earlier
    joins, and one far earlier tells of other work. A commit that cannot be judged alone is
    joined to none, or the run would pass over it.
    """
    if not within_minutes or before.committed_at is None or commit.committed_at is None:
        return False
    if abs(commit.committed_at - before.committed_at) > within_minutes * _SECONDS_PER_MINUTE:
        return False
    if before.paths is None or commit.paths is None:
        return False
    sides = (before.first_parent, before.sha, commit.first_parent, commit.sha)
    return all(side is None or reader.can_list(side) for side in sides)


def _judged(reader: ChangeReader, topic: str, run: _Run) -> JudgedRun:
    *earlier, last = run.commits
    verdict = _verdict_of(reader, topic, last, run.base)
    if earlier:
        # Commits between those of the run may have done other topics' work: it is not the run's.
        own = {path for commit in run.commits for path in commit.paths or ()}
        theirs = tuple(path for path in verdict.not_judged if path in own)
        verdict = replace(verdict, not_judged=theirs)
    return JudgedRun(last, verdict, tuple(earlier))


def _may_change_a_page(commit: LineCommit, topic: str) -> bool:
    """Whether the commit changes a page, or git cannot say what it changes: the reader is then
    asked for the change, and says why there is none."""
    if commit.paths is None:
        return True
    # Which paths are pages is the snapshot's to say. It asks for no text of an entry that is no
    # file, so the changed names alone are put to it as links, and nothing is read from git.
    named = {path: Entry(EntryKind.LINK, "") for path in commit.paths}
    return bool(Snapshot(commit.sha, named, {}).pages(topic))


def _verdict_of(reader: ChangeReader, topic: str, commit: LineCommit, parent: str) -> Verdict:
    if commit.committed_at is None:
        return unreadable_verdict(topic, commit=commit.sha, base=parent, reason=_UNDATED)
    try:
        return judge(reader.commit(topic, commit.sha, parent))
    except UnreadableChangeError as error:
        reason = str(error)
    except Exception as error:  # one commit must not end the walk, whatever it holds
        # By its type alone: a message may hold the vault's place on disk.
        reason = f"judging the change raised {type(error).__name__}"
    return unreadable_verdict(topic, commit=commit.sha, base=parent, reason=reason)


def _by_outcome(outcomes: Iterable[Outcome]) -> dict[Outcome, int]:
    """A count for every outcome, the zeros included."""
    counted = Counter(outcomes)
    return {outcome: counted[outcome] for outcome in Outcome}
