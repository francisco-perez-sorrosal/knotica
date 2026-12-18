"""The protocol's two git reads: a topic's recent commits, and what a branch holds past the default."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from knotica.core.operation_classes import render_trailer_block
from knotica.core.principal import Principal
from knotica.core.session.work_item import holder_of
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_branches import BranchWork, TopicCommit
from support.principal import TEST_OPERATION
from support.vault import run_git

TOPIC = "agentic-systems"
TOPIC_PATHS = [f"{TOPIC}/", f"sources/{TOPIC}/"]
CLAIM = "work/claim/agentic-systems/g-002"
A_PERSON = Principal("human", "fperez", "cli")
AN_AGENT = Principal("agent", "claude", "mcp")
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
#: A zone other than UTC, so a time read back as UTC proves the conversion happened.
PLUS_TWO = "+0200"
#: The git commands that resolve the default branch's name.
DEFAULT_BRANCH_LOOKUP = ("symbolic-ref", "show-ref")


class World:
    """A template vault whose commits are made at chosen times, under chosen principals."""

    def __init__(self, vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.vault = vault
        self.vcs = VaultVcs(vault)
        self.default = self.vcs.default_branch()
        self._monkeypatch = monkeypatch
        self._clock = START

    def commit(self, path: str, subject: str, principal: Principal | None = None) -> datetime:
        """Commit a change to ``path`` on the checked-out branch, one minute after the last one."""
        self._clock += timedelta(minutes=1)
        # The same instant written in the zone two hours ahead of UTC.
        stamp = f"{(self._clock + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%S')}{PLUS_TWO}"
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            self._monkeypatch.setenv(variable, stamp)
        target = self.vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{subject}\n", encoding="utf-8")
        message = subject
        if principal is not None:
            message = f"{subject}\n\n{render_trailer_block(principal, TEST_OPERATION)}"
        run_git(self.vault, "add", path)
        run_git(self.vault, "commit", "-q", "-m", message)
        return self._clock

    def topic_commit(self, number: int, principal: Principal | None = None) -> datetime:
        return self.commit(f"{TOPIC}/page-{number}.md", f"topic commit {number}", principal)

    def foreign_commit(self, number: int) -> datetime:
        return self.commit(f"elsewhere/page-{number}.md", f"foreign commit {number}")

    def on_branch(self, name: str) -> None:
        """Create ``name`` at the default branch's tip and check it out."""
        run_git(self.vault, "switch", "-q", "-c", name, self.default)

    def on_default(self) -> None:
        run_git(self.vault, "switch", "-q", self.default)


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(template_vault, monkeypatch)


# ---------------------------------------------------------------------------
# topic_log
# ---------------------------------------------------------------------------


def test_the_log_lists_the_newest_commits_of_the_topic_among_foreign_ones_newest_first(
    world: World,
) -> None:
    for number in range(15):
        world.topic_commit(number)
        world.foreign_commit(number)

    log = world.vcs.topic_log(TOPIC_PATHS, 10)

    assert [commit.subject for commit in log] == [f"topic commit {n}" for n in range(14, 4, -1)]


def test_the_log_is_shorter_than_its_limit_when_the_topic_has_fewer_commits(world: World) -> None:
    world.topic_commit(1)
    world.foreign_commit(1)
    in_history = int(run_git(world.vault, "rev-list", "--count", "HEAD", "--", *TOPIC_PATHS))

    log = world.vcs.topic_log(TOPIC_PATHS, 50)

    assert len(log) == in_history


def test_the_log_counts_a_commit_that_changes_a_source_of_the_topic(world: World) -> None:
    world.commit(f"sources/{TOPIC}/new-source.md", "a source of the topic")
    world.commit("sources/other-topic/new-source.md", "a source of another topic")

    log = world.vcs.topic_log(TOPIC_PATHS, 1)

    assert [commit.subject for commit in log] == ["a source of the topic"]


def test_the_log_reads_the_default_branch_and_not_the_checked_out_one(world: World) -> None:
    world.topic_commit(1)
    world.on_branch(CLAIM)
    world.topic_commit(2)

    log = world.vcs.topic_log(TOPIC_PATHS, 10)

    assert "topic commit 2" not in [commit.subject for commit in log]
    assert log[0].subject == "topic commit 1"


def test_a_commit_with_a_trailer_block_names_its_principal_and_one_without_names_none(
    world: World,
) -> None:
    world.topic_commit(1, A_PERSON)
    world.topic_commit(2)

    newest, older = world.vcs.topic_log(TOPIC_PATHS, 2)

    assert (newest.principal, older.principal) == (None, A_PERSON)


def test_a_commits_time_is_read_as_the_instant_it_was_made_in_utc(world: World) -> None:
    made_at = world.topic_commit(1)

    (commit,) = world.vcs.topic_log(TOPIC_PATHS, 1)

    assert commit.committed_at == made_at
    assert commit.committed_at.utcoffset() == timedelta(0)


def test_a_commit_carries_its_full_sha(world: World) -> None:
    world.topic_commit(1)

    (commit,) = world.vcs.topic_log(TOPIC_PATHS, 1)

    assert commit.sha == run_git(world.vault, "rev-parse", world.default).strip()


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_one_is_refused_because_git_would_read_it_as_no_limit(
    world: World, limit: int
) -> None:
    with pytest.raises(ValueError, match="limit"):
        world.vcs.topic_log(TOPIC_PATHS, limit)


def test_a_log_of_no_paths_is_refused_because_it_would_read_the_whole_history(
    world: World,
) -> None:
    with pytest.raises(ValueError, match="paths"):
        world.vcs.topic_log([], 10)


def test_the_log_is_one_git_call_that_stops_at_the_limit(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(5):
        world.topic_commit(number)
    calls = _spy_on_git(world.vcs, monkeypatch)

    world.vcs.topic_log(TOPIC_PATHS, 3)

    logs = [call for call in calls if "log" in call]
    assert len(logs) == 1 and "-n" in logs[0] and "3" in logs[0]


# ---------------------------------------------------------------------------
# branch_work
# ---------------------------------------------------------------------------


def test_a_branch_with_no_commit_past_the_default_holds_nothing(world: World) -> None:
    world.on_branch(CLAIM)

    assert world.vcs.branch_work(CLAIM) == BranchWork(0, None, None)


def test_a_branch_with_one_commit_names_its_principal_and_its_time(world: World) -> None:
    world.on_branch(CLAIM)
    made_at = world.topic_commit(1, AN_AGENT)

    work = world.vcs.branch_work(CLAIM)

    assert work == BranchWork(1, AN_AGENT, made_at)


def test_a_branch_with_three_commits_names_the_first_ones_principal_and_the_newest_ones_time(
    world: World,
) -> None:
    world.on_branch(CLAIM)
    world.topic_commit(1, AN_AGENT)
    world.topic_commit(2, A_PERSON)
    newest = world.topic_commit(3, A_PERSON)

    work = world.vcs.branch_work(CLAIM)

    assert work == BranchWork(3, AN_AGENT, newest)


def test_a_first_commit_without_a_trailer_block_names_no_principal_though_later_ones_do(
    world: World,
) -> None:
    world.on_branch(CLAIM)
    world.topic_commit(1)
    newest = world.topic_commit(2, A_PERSON)

    work = world.vcs.branch_work(CLAIM)

    assert work == BranchWork(2, None, newest)


def test_commits_the_default_branch_gained_after_the_branch_began_are_not_the_branchs(
    world: World,
) -> None:
    world.on_branch(CLAIM)
    made_at = world.topic_commit(1, AN_AGENT)
    world.on_default()
    world.topic_commit(2, A_PERSON)

    assert world.vcs.branch_work(CLAIM) == BranchWork(1, AN_AGENT, made_at)


def test_a_branch_work_read_is_one_log_call_however_many_commits_it_holds(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.on_branch(CLAIM)
    for number in range(12):
        world.topic_commit(number, AN_AGENT)
    calls = _spy_on_git(world.vcs, monkeypatch)

    world.vcs.branch_work(CLAIM)

    # Naming the default branch is its own lookup (a symbolic ref, then a probe per candidate).
    reads = [call for call in calls if call[0] not in DEFAULT_BRANCH_LOOKUP]
    assert len(reads) == 1 and "log" in reads[0], calls


def test_a_branch_that_does_not_exist_raises_the_git_error(world: World) -> None:
    with pytest.raises(GitError):
        world.vcs.branch_work("work/claim/agentic-systems/no-such-item")


def test_the_values_of_a_read_are_what_the_claim_holder_is_built_from(world: World) -> None:
    world.on_branch(CLAIM)
    made_at = world.topic_commit(1, AN_AGENT)

    work = world.vcs.branch_work(CLAIM)
    holder = holder_of(work.first_principal, work.newest_at)

    assert (holder.principal, holder.newest_at) == (AN_AGENT, made_at)


def test_the_result_types_are_frozen_values(world: World) -> None:
    world.topic_commit(1)
    (commit,) = world.vcs.topic_log(TOPIC_PATHS, 1)

    with pytest.raises(AttributeError):
        commit.subject = "changed"  # type: ignore[misc]
    assert isinstance(commit, TopicCommit)


def _spy_on_git(vcs: VaultVcs, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the arguments of every git call ``vcs`` makes, letting each one run for real."""
    calls: list[list[str]] = []
    real_run = vcs._run

    def recording_run(arguments, **options):  # type: ignore[no-untyped-def]
        calls.append(list(arguments))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", recording_run)
    return calls
