"""The work in flight of every topic of a vault, read at a git cost that does not grow with them."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from knotica.core import branch_namespaces as names
from knotica.core.session.flight import FlightCounts, counts, counts_by_topic, read_flight
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_branches import BranchTip
from support.vault import run_git

TOPIC = "agentic-systems"
ANOTHER = "agentic"
A_THIRD = "wikis"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
#: A zone other than UTC, so a time read back as UTC proves the conversion happened.
PLUS_TWO = "+0200"
SCRATCH = "scratch-work"
ROOTS = (
    names.WORK_CLAIM_PREFIX,
    names.CANDIDATE_BRANCH_PREFIX,
    names.WORK_REFUSED_PREFIX,
    names.WORK_FAILED_PREFIX,
)


class World:
    """A template vault whose work branches are made by plain git, one commit each, in order."""

    def __init__(self, vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.vault = vault
        self.vcs = VaultVcs(vault)
        self.default = self.vcs.default_branch()
        self._monkeypatch = monkeypatch
        self._made = 0

    def at(self, number: int) -> datetime:
        """The committer time of the ``number``-th commit this world makes."""
        return START + timedelta(minutes=number)

    def _branch_of_one_commit(self, name: str, topic: str) -> datetime:
        self._made += 1
        clock = self.at(self._made)
        stamp = f"{(clock + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%S')}{PLUS_TWO}"
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            self._monkeypatch.setenv(variable, stamp)
        run_git(self.vault, "switch", "-q", "-c", name, self.default)
        page = self.vault / topic / f"flight-{self._made}.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f"commit {self._made}\n", encoding="utf-8")
        run_git(self.vault, "add", str(page.relative_to(self.vault)))
        run_git(self.vault, "commit", "-q", "-m", f"work {self._made}")
        run_git(self.vault, "switch", "-q", self.default)
        return clock

    def claim(self, item: str, topic: str = TOPIC) -> None:
        self._branch_of_one_commit(names.claim_branch(topic, item), topic)

    def _kept_at_a_tip(
        self, topic: str, name_of_tip: Callable[[str, str, str], str], item: str
    ) -> str:
        self._branch_of_one_commit(SCRATCH, topic)
        final = name_of_tip(topic, item, run_git(self.vault, "rev-parse", SCRATCH).strip())
        run_git(self.vault, "branch", "-m", SCRATCH, final)
        return final

    def published(self, item: str, topic: str = TOPIC) -> str:
        return self._kept_at_a_tip(topic, names.published_branch, item)

    def refused(self, item: str, topic: str = TOPIC) -> str:
        return self._kept_at_a_tip(topic, names.refused_branch, item)

    def failed(self, item: str, topic: str = TOPIC) -> str:
        return self._kept_at_a_tip(topic, names.failed_branch, item)

    def bare_branch(self, name: str) -> None:
        run_git(self.vault, "branch", name, self.default)

    def merge(self, branch: str) -> None:
        run_git(self.vault, "merge", "-q", "--no-ff", "-m", f"merge {branch}", branch)


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(template_vault, monkeypatch)


@contextmanager
def _git_processes() -> Iterator[list[str]]:
    started: list[str] = []
    original = VaultVcs._run

    def counted(self: VaultVcs, arguments: Any, **kwargs: Any) -> Any:
        started.append(arguments[0])
        return original(self, arguments, **kwargs)

    VaultVcs._run = counted  # type: ignore[method-assign]
    try:
        yield started
    finally:
        VaultVcs._run = original  # type: ignore[method-assign]


def _totals(vcs: VaultVcs, topic: str) -> FlightCounts:
    flight = read_flight(vcs, topic)
    return FlightCounts(
        flight.open_claims.total, flight.awaiting_gate.total, flight.awaiting_rework.total
    )


# ---------------------------------------------------------------------------
# The two reads of the vault's branches
# ---------------------------------------------------------------------------


def test_the_timed_tips_name_every_head_under_the_prefixes_with_its_tip_and_its_time_in_utc(
    world: World,
) -> None:
    claim_branch = names.claim_branch(TOPIC, "g-001")
    world.claim("g-001")
    published = world.published("g-002", topic=ANOTHER)
    world.bare_branch("elsewhere/unlisted")

    found = {tip.name: tip for tip in world.vcs.timed_branch_tips([ROOTS[0], ROOTS[1]])}

    assert set(found) == {claim_branch, published}
    assert found[claim_branch] == BranchTip(
        claim_branch, run_git(world.vault, "rev-parse", claim_branch).strip(), world.at(1)
    )
    assert found[published].committed_at == world.at(2)
    assert found[published].committed_at.utcoffset() == timedelta(0)


def test_the_timed_tips_of_no_prefix_or_of_prefixes_matching_nothing_are_empty(
    world: World,
) -> None:
    assert world.vcs.timed_branch_tips([]) == []
    assert world.vcs.timed_branch_tips([names.WORK_FAILED_PREFIX]) == []


def test_the_merged_branches_are_the_heads_under_the_prefixes_the_given_branch_holds(
    world: World,
) -> None:
    merged = world.refused("g-001")
    unmerged = world.refused("g-002")
    elsewhere = world.failed("g-003")
    world.merge(merged)
    world.merge(elsewhere)

    found = world.vcs.merged_branches([names.WORK_REFUSED_PREFIX], world.default)

    assert found == frozenset({merged})
    assert unmerged not in found


def test_each_read_of_the_vault_starts_one_git_process_whatever_the_branches(
    world: World,
) -> None:
    for number in range(6):
        world.refused(f"g-{number}")

    with _git_processes() as started:
        world.vcs.timed_branch_tips(ROOTS)
        world.vcs.merged_branches(ROOTS, world.default)

    assert started == ["for-each-ref", "for-each-ref"]


# ---------------------------------------------------------------------------
# The counts of every topic
# ---------------------------------------------------------------------------


def test_every_topic_asked_for_is_a_key_with_three_zeros_when_it_has_nothing(
    world: World,
) -> None:
    world.claim("g-001")

    found = counts_by_topic(world.vcs, [TOPIC, ANOTHER, A_THIRD])

    assert found == {
        TOPIC: FlightCounts(1, 0, 0),
        ANOTHER: FlightCounts(0, 0, 0),
        A_THIRD: FlightCounts(0, 0, 0),
    }


def test_no_topic_asked_for_gives_no_key_and_a_branch_of_another_topic_is_not_counted(
    world: World,
) -> None:
    world.claim("g-001", topic=ANOTHER)
    world.refused("g-002", topic=A_THIRD)

    assert counts_by_topic(world.vcs, []) == {}
    assert counts_by_topic(world.vcs, [TOPIC]) == {TOPIC: FlightCounts(0, 0, 0)}


def test_a_topic_named_twice_is_one_key(world: World) -> None:
    world.claim("g-001")

    assert counts_by_topic(world.vcs, [TOPIC, TOPIC]) == {TOPIC: FlightCounts(1, 0, 0)}


def test_a_topic_that_is_the_start_of_another_topics_name_does_not_take_its_branches(
    world: World,
) -> None:
    world.claim("g-001", topic=TOPIC)
    world.published("g-002", topic=TOPIC)

    assert counts_by_topic(world.vcs, [ANOTHER])[ANOTHER] == FlightCounts(0, 0, 0)


def test_the_counts_of_every_topic_equal_the_one_topic_counts_and_the_lists_totals_in_every_state(
    world: World,
) -> None:
    topics = [TOPIC, ANOTHER, A_THIRD]
    states: list[Callable[[], object]] = [
        lambda: world.claim("g-001"),
        lambda: world.published("g-002"),
        lambda: world.refused("g-003"),
        lambda: world.failed("g-004"),
        lambda: world.refused("g-003"),
        lambda: world.claim("G-004"),
        lambda: world.merge(world.refused("g-005")),
        lambda: world.published("g-003"),
        lambda: world.refused("area/sub", topic=ANOTHER),
        lambda: world.bare_branch("work/claim/agentic-systems/has@sign"),
        lambda: world.failed("g-006", topic=A_THIRD),
        lambda: world.merge(world.failed("g-007", topic=ANOTHER)),
    ]
    for make_state in states:
        make_state()
        found = counts_by_topic(world.vcs, topics)
        for topic in topics:
            assert found[topic] == counts(world.vcs, topic) == _totals(world.vcs, topic)


def test_the_newest_kept_work_of_an_item_decides_whether_it_awaits_rework(
    world: World,
) -> None:
    older = world.refused("g-001")
    world.merge(older)
    newer = world.failed("g-001")

    assert newer != older
    assert counts_by_topic(world.vcs, [TOPIC])[TOPIC].awaiting_rework == 1

    world.merge(newer)

    assert counts_by_topic(world.vcs, [TOPIC])[TOPIC].awaiting_rework == 0


def test_an_item_with_an_open_claim_or_published_work_has_no_work_awaiting_rework(
    world: World,
) -> None:
    world.refused("g-001")
    world.refused("g-002")
    world.claim("G-001")
    world.published("g-002")

    assert counts_by_topic(world.vcs, [TOPIC])[TOPIC] == FlightCounts(1, 1, 0)


# ---------------------------------------------------------------------------
# The cost
# ---------------------------------------------------------------------------


def _git_processes_of_counts(world: World, topics: list[str]) -> list[str]:
    with _git_processes() as started:
        counts_by_topic(world.vcs, topics)
    return started


def test_one_call_starts_the_same_git_processes_for_two_topics_as_for_twenty(
    world: World,
) -> None:
    world.refused("g-001")
    world.claim("g-002", topic=ANOTHER)
    two = [TOPIC, ANOTHER]
    twenty = two + [f"topic-{number:02}" for number in range(18)]

    assert _git_processes_of_counts(world, two) == _git_processes_of_counts(world, twenty)
    assert len(_git_processes_of_counts(world, twenty)) > 0


def test_one_call_starts_the_same_git_processes_for_one_kept_branch_as_for_ten(
    world: World,
) -> None:
    world.refused("g-000")
    one = _git_processes_of_counts(world, [TOPIC])
    for number in range(1, 10):
        world.refused(f"g-{number:03}")
        world.failed(f"h-{number:03}", topic=ANOTHER)

    assert _git_processes_of_counts(world, [TOPIC, ANOTHER]) == one


def test_a_call_with_nothing_kept_never_resolves_the_default_branch(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.claim("g-001")
    world.published("g-002")
    resolved: list[str] = []
    original = VaultVcs.default_branch

    def counted(self: VaultVcs) -> str:
        resolved.append("called")
        return original(self)

    monkeypatch.setattr(VaultVcs, "default_branch", counted)

    counts_by_topic(world.vcs, [TOPIC])

    assert resolved == []


def test_a_call_with_kept_work_in_several_topics_resolves_the_default_branch_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.refused("g-001")
    world.failed("g-002", topic=ANOTHER)
    world.refused("g-003", topic=A_THIRD)
    resolved: list[str] = []
    original = VaultVcs.default_branch

    def counted(self: VaultVcs) -> str:
        resolved.append("called")
        return original(self)

    monkeypatch.setattr(VaultVcs, "default_branch", counted)

    counts_by_topic(world.vcs, [TOPIC, ANOTHER, A_THIRD])

    assert resolved == ["called"]


def test_the_vault_read_walks_no_claims_commits_and_no_branch_alone(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.claim("g-001")
    world.refused("g-002")

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the vault's counts read one branch alone")

    for method in ("branch_work", "tip_committer_iso", "is_ancestor", "list_branch_tips"):
        monkeypatch.setattr(VaultVcs, method, refuse)

    assert counts_by_topic(world.vcs, [TOPIC])[TOPIC] == FlightCounts(1, 0, 1)


def test_a_directory_that_is_no_repository_is_an_error_not_three_zeros(tmp_path: Path) -> None:
    with pytest.raises(GitError):
        counts_by_topic(VaultVcs(tmp_path), [TOPIC])
