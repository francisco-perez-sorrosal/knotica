"""A topic's work in flight, read from the three namespaces that hold it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from knotica.core import branch_namespaces as names
from knotica.core.operation_classes import render_trailer_block
from knotica.core.principal import Principal
from knotica.core.session.flight import (
    LISTED_PER_KIND,
    Flight,
    FlightCounts,
    Listed,
    OpenClaim,
    PublishedWork,
    RefusedWork,
    counts,
    in_flight_items,
    read_flight,
)
from knotica.core.session.work_item import holder_of
from knotica.core.vcs import VaultVcs
from support.principal import TEST_OPERATION
from support.vault import run_git

TOPIC = "agentic-systems"
ANOTHER_TOPIC = "agentic"
AN_AGENT = Principal("agent", "claude", "mcp")
A_PERSON = Principal("human", "fperez", "cli")
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
#: A zone other than UTC, so a time read back as UTC proves the conversion happened.
PLUS_TWO = "+0200"
SCRATCH = "scratch-work"


class World:
    """A template vault whose work branches are made by plain git, at chosen times."""

    def __init__(self, vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.vault = vault
        self.vcs = VaultVcs(vault)
        self.default = self.vcs.default_branch()
        self._monkeypatch = monkeypatch
        self._clock = START
        self._commits_made = 0

    def _commit(self, principal: Principal | None) -> datetime:
        self._commits_made += 1
        number = self._commits_made
        self._clock += timedelta(minutes=1)
        stamp = f"{(self._clock + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%S')}{PLUS_TWO}"
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            self._monkeypatch.setenv(variable, stamp)
        page = self.vault / TOPIC / f"flight-{number}.md"
        page.write_text(f"commit {number}\n", encoding="utf-8")
        message = f"work {number}"
        if principal is not None:
            message = f"{message}\n\n{render_trailer_block(principal, TEST_OPERATION)}"
        run_git(self.vault, "add", str(page.relative_to(self.vault)))
        run_git(self.vault, "commit", "-q", "-m", message)
        return self._clock

    def _branch_holding(self, name: str, commits: int, principal: Principal | None) -> datetime:
        """Create ``name`` at the default tip with ``commits`` commits on it; the newest's time."""
        run_git(self.vault, "switch", "-q", "-c", name, self.default)
        newest = START
        for _ in range(commits):
            newest = self._commit(principal)
        run_git(self.vault, "switch", "-q", self.default)
        return newest

    def claim(
        self, item: str, commits: int = 0, principal: Principal | None = AN_AGENT
    ) -> datetime:
        return self._branch_holding(names.claim_branch(TOPIC, item), commits, principal)

    def _work_at_a_tip(self, name_of_tip: Callable[[str], str]) -> tuple[str, datetime]:
        """Make a branch of one commit, then rename it for the tip it holds."""
        newest = self._branch_holding(SCRATCH, 1, AN_AGENT)
        tip = run_git(self.vault, "rev-parse", SCRATCH).strip()
        final = name_of_tip(tip)
        run_git(self.vault, "branch", "-m", SCRATCH, final)
        return final, newest

    def published(self, item: str, topic: str = TOPIC) -> tuple[str, datetime]:
        return self._work_at_a_tip(lambda tip: names.published_branch(topic, item, tip))

    def refused(self, item: str) -> tuple[str, datetime]:
        return self._work_at_a_tip(lambda tip: names.refused_branch(TOPIC, item, tip))

    def failed(self, item: str) -> tuple[str, datetime]:
        return self._work_at_a_tip(lambda tip: names.failed_branch(TOPIC, item, tip))

    def bare_branch(self, name: str) -> None:
        run_git(self.vault, "branch", name, self.default)

    def merge(self, branch: str) -> None:
        """Merge ``branch`` into the default branch with a merge commit, as the gate does."""
        run_git(self.vault, "merge", "-q", "--no-ff", "-m", f"merge {branch}", branch)

    def flight(self) -> Flight:
        return read_flight(self.vcs, TOPIC)

    def awaiting_rework(self) -> list[tuple[str, str]]:
        """The ``(item, reason)`` of every refused work awaiting rework, in the read's order."""
        return [(work.item, work.reason) for work in self.flight().awaiting_rework.items]


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(template_vault, monkeypatch)


# ---------------------------------------------------------------------------
# The three kinds
# ---------------------------------------------------------------------------


def test_two_open_claims_one_published_and_one_refused_item_list_under_their_kinds(
    world: World,
) -> None:
    world.claim("g-001", commits=2)
    world.claim("g-002")
    published, _ = world.published("g-003")
    refused, _ = world.refused("g-004")

    flight = world.flight()

    assert sorted(claim.item for claim in flight.open_claims.items) == ["g-001", "g-002"]
    assert [work.branch for work in flight.awaiting_gate.items] == [published]
    assert [work.branch for work in flight.awaiting_rework.items] == [refused]
    assert (
        flight.open_claims.total,
        flight.awaiting_gate.total,
        flight.awaiting_rework.total,
    ) == (2, 1, 1)


def test_a_claim_holding_commits_shows_their_count_the_first_principal_and_the_newest_time(
    world: World,
) -> None:
    made_at = world.claim("g-001", commits=3, principal=A_PERSON)

    (claim,) = world.flight().open_claims.items

    assert claim == OpenClaim(
        item="g-001",
        branch="work/claim/agentic-systems/g-001",
        commits=3,
        holder=holder_of(A_PERSON, made_at),
    )


def test_a_claim_holding_no_commit_has_no_holder_and_no_newest_time(world: World) -> None:
    world.claim("g-001")

    (claim,) = world.flight().open_claims.items

    assert (claim.commits, claim.holder.principal, claim.newest_at) == (0, None, None)


def test_a_claim_whose_first_commit_carries_no_principal_holds_commits_and_no_principal(
    world: World,
) -> None:
    made_at = world.claim("g-001", commits=1, principal=None)

    (claim,) = world.flight().open_claims.items

    assert (claim.commits, claim.holder.principal, claim.newest_at) == (1, None, made_at)


def test_published_and_refused_work_show_the_time_of_their_newest_commit_in_utc(
    world: World,
) -> None:
    published, published_at = world.published("g-003")
    refused, refused_at = world.refused("g-004")

    flight = world.flight()

    assert flight.awaiting_gate.items == (PublishedWork("g-003", published, published_at),)
    assert flight.awaiting_rework.items == (RefusedWork("g-004", refused, refused_at, "refused"),)


def test_work_whose_evaluation_failed_is_listed_with_its_own_reason(world: World) -> None:
    failed, failed_at = world.failed("g-005")

    assert world.flight().awaiting_rework.items == (
        RefusedWork("g-005", failed, failed_at, "evaluation_failed"),
    )


# ---------------------------------------------------------------------------
# Item names that hold '/' and '.'
# ---------------------------------------------------------------------------


def test_items_holding_slashes_and_dots_read_back_to_their_names_in_every_kind(
    world: World,
) -> None:
    world.claim("area/sub", commits=1)
    world.published("v1.2.3")
    world.refused("x/y.z")
    world.failed("a.0123456789ab")

    flight = world.flight()

    assert [claim.item for claim in flight.open_claims.items] == ["area/sub"]
    assert [work.item for work in flight.awaiting_gate.items] == ["v1.2.3"]
    assert sorted(work.item for work in flight.awaiting_rework.items) == ["a.0123456789ab", "x/y.z"]


# ---------------------------------------------------------------------------
# What is not in flight, and what does not parse
# ---------------------------------------------------------------------------


def test_a_branch_whose_name_does_not_parse_is_skipped_not_an_error(world: World) -> None:
    # Git accepts '@' in a ref name; a work item's alphabet does not.
    world.bare_branch("work/claim/agentic-systems/has@sign")
    world.bare_branch("loop/c/agentic-systems/work-without-a-sha")
    world.bare_branch("work/refused/agentic-systems/without-a-sha")
    world.bare_branch("work/failed/agentic-systems/has@sign.0123456789ab")
    world.claim("g-001")

    flight = world.flight()

    assert [claim.item for claim in flight.open_claims.items] == ["g-001"]
    assert (flight.awaiting_gate.total, flight.awaiting_rework.total) == (0, 0)


def test_the_other_branches_of_the_loop_and_of_other_topics_are_not_in_flight(
    world: World,
) -> None:
    world.bare_branch("loop/c/agentic-systems/source-0123abcd")
    world.bare_branch("loop/c/agentic-systems/a-prompt-candidate")
    world.bare_branch("loop/x/agentic-systems/work-g-009.0123456789ab")
    world.bare_branch("loop/r/0123456789ab")
    world.bare_branch("work/claim/agentic/g-010")
    world.published("g-011", topic=ANOTHER_TOPIC)

    flight = world.flight()

    assert (
        flight.open_claims.total,
        flight.awaiting_gate.total,
        flight.awaiting_rework.total,
    ) == (0, 0, 0)


def test_a_topic_with_no_work_in_flight_lists_nothing_and_has_no_more(world: World) -> None:
    flight = world.flight()

    for kind in (flight.open_claims, flight.awaiting_gate, flight.awaiting_rework):
        assert (kind.items, kind.total, kind.has_more) == ((), 0, False)


# ---------------------------------------------------------------------------
# Order and the bound
# ---------------------------------------------------------------------------


def test_open_claims_come_oldest_newest_commit_first_ties_by_name_and_empty_claims_first(
    world: World,
) -> None:
    world.claim("z-early", commits=1)
    world.claim("b-empty")
    world.claim("a-empty")
    world.claim("a-late", commits=1)

    order = [claim.item for claim in world.flight().open_claims.items]

    assert order == ["a-empty", "b-empty", "z-early", "a-late"]


def test_published_work_comes_oldest_newest_commit_first(world: World) -> None:
    world.published("z-early")
    world.published("m-middle")
    world.published("a-late")

    order = [work.item for work in world.flight().awaiting_gate.items]

    assert order == ["z-early", "m-middle", "a-late"]


def test_at_most_twenty_of_a_kind_are_listed_and_the_total_counts_them_all(
    world: World,
) -> None:
    for number in range(LISTED_PER_KIND + 2):
        world.bare_branch(names.claim_branch(TOPIC, f"g-{number:03}"))

    claims = world.flight().open_claims

    assert (len(claims.items), claims.total, claims.has_more) == (LISTED_PER_KIND, 22, True)
    assert claims.items[0].item == "g-000"


# ---------------------------------------------------------------------------
# The values
# ---------------------------------------------------------------------------


def test_an_open_claim_cannot_be_built_with_commits_and_no_newest_time_or_the_reverse() -> None:
    with pytest.raises(ValueError):
        OpenClaim("g-001", "work/claim/t/g-001", 0, holder_of(None, START))
    with pytest.raises(ValueError):
        OpenClaim("g-001", "work/claim/t/g-001", 2, holder_of(None, None))


def test_the_values_of_a_read_are_frozen(world: World) -> None:
    world.claim("g-001", commits=1)

    flight = world.flight()

    with pytest.raises(AttributeError):
        flight.open_claims = Listed((), 0)  # type: ignore[misc]
    with pytest.raises(AttributeError):
        flight.open_claims.items[0].commits = 9  # type: ignore[misc]


def test_the_read_makes_no_commit_and_moves_no_ref(world: World) -> None:
    world.claim("g-001", commits=1)
    world.published("g-002")
    before = run_git(world.vault, "for-each-ref")

    world.flight()

    assert run_git(world.vault, "for-each-ref") == before


# ---------------------------------------------------------------------------
# Refused work that awaits rework
# ---------------------------------------------------------------------------


def test_refused_work_whose_item_is_claimed_again_stops_awaiting_rework(world: World) -> None:
    world.refused("g-001")
    assert world.awaiting_rework() == [("g-001", "refused")]

    world.claim("g-001")

    assert world.awaiting_rework() == []
    assert [claim.item for claim in world.flight().open_claims.items] == ["g-001"]


def test_refused_work_stays_kept_after_its_item_is_claimed_again(world: World) -> None:
    branch, _ = world.refused("g-001")
    world.claim("g-001")

    assert run_git(world.vault, "rev-parse", "--verify", "-q", branch).strip()


def test_refused_work_whose_rework_was_merged_no_longer_awaits(world: World) -> None:
    branch, _ = world.refused("g-001")
    world.refused("g-002")

    world.merge(branch)

    assert world.awaiting_rework() == [("g-002", "refused")]


def test_work_refused_again_leaves_only_the_newer_refusal_awaiting_rework(world: World) -> None:
    older, _ = world.refused("g-001")
    newer, newer_at = world.refused("g-001")

    flight = world.flight()

    assert flight.awaiting_rework.items == (RefusedWork("g-001", newer, newer_at, "refused"),)
    assert flight.awaiting_rework.total == 1
    assert run_git(world.vault, "rev-parse", "--verify", "-q", older).strip()


def test_the_newest_kept_work_of_an_item_gives_the_reason_whichever_root_holds_it(
    world: World,
) -> None:
    world.refused("g-001")
    world.failed("g-001")
    world.failed("g-002")
    world.refused("g-002")

    assert sorted(world.awaiting_rework()) == [
        ("g-001", "evaluation_failed"),
        ("g-002", "refused"),
    ]


def test_an_item_in_two_cases_of_letter_is_one_item_for_every_rule(world: World) -> None:
    world.refused("Item-A")
    world.claim("item-a")
    world.refused("item-b")
    world.published("ITEM-B")
    world.refused("Item-C")
    newest, newest_at = world.refused("item-c")

    flight = world.flight()

    assert flight.awaiting_rework.items == (RefusedWork("item-c", newest, newest_at, "refused"),)


def test_refused_work_whose_item_has_published_work_awaiting_the_gate_does_not_await_rework(
    world: World,
) -> None:
    world.refused("g-001")
    world.published("g-001")

    flight = world.flight()

    assert flight.awaiting_rework.total == 0
    assert flight.awaiting_gate.total == 1


def test_awaiting_rework_is_listed_oldest_first_and_bounded_with_its_whole_total(
    world: World,
) -> None:
    for number in range(LISTED_PER_KIND + 2):
        world.refused(f"g-{number:03}")

    awaiting = world.flight().awaiting_rework

    assert (len(awaiting.items), awaiting.total, awaiting.has_more) == (LISTED_PER_KIND, 22, True)
    assert awaiting.items[0].item == "g-000"


# ---------------------------------------------------------------------------
# The counts, and the items the recommendation passes over
# ---------------------------------------------------------------------------


def _totals(flight: Flight) -> tuple[int, int, int]:
    return (flight.open_claims.total, flight.awaiting_gate.total, flight.awaiting_rework.total)


def test_the_counts_of_a_topic_with_nothing_in_flight_are_zero(world: World) -> None:
    assert counts(world.vcs, TOPIC) == FlightCounts(0, 0, 0)


def test_the_counts_agree_with_the_totals_of_the_lists_in_every_state(world: World) -> None:
    states: list[Callable[[], object]] = [
        lambda: world.claim("g-001", commits=2),
        lambda: world.published("g-002"),
        lambda: world.refused("g-003"),
        lambda: world.failed("g-004"),
        lambda: world.refused("g-003"),
        lambda: world.claim("G-004"),
        lambda: world.merge(world.refused("g-005")[0]),
        lambda: world.published("g-003"),
        lambda: world.refused("area/sub"),
        lambda: world.bare_branch("work/claim/agentic-systems/has@sign"),
    ]
    for make_state in states:
        make_state()
        found = counts(world.vcs, TOPIC)
        assert (found.open_claims, found.awaiting_gate, found.awaiting_rework) == _totals(
            world.flight()
        )


def test_the_counts_count_every_item_not_only_the_listed_ones(world: World) -> None:
    for number in range(LISTED_PER_KIND + 2):
        world.bare_branch(names.claim_branch(TOPIC, f"g-{number:03}"))

    assert counts(world.vcs, TOPIC).open_claims == LISTED_PER_KIND + 2


def test_the_counts_read_no_claims_commits(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.claim("g-001", commits=2)
    world.refused("g-002")

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the counts walked a claim's commits")

    monkeypatch.setattr(VaultVcs, "branch_work", refuse)

    assert counts(world.vcs, TOPIC).open_claims == 1


def test_the_items_in_flight_are_the_claimed_published_and_awaiting_rework_ones_case_folded(
    world: World,
) -> None:
    world.claim("G-001")
    world.published("g-002")
    world.refused("Area/Sub")
    merged, _ = world.refused("g-004")
    world.merge(merged)
    world.refused("g-005")
    world.claim("g-005")

    assert in_flight_items(world.vcs, TOPIC) == {"g-001", "g-002", "area/sub", "g-005"}


def test_the_items_in_flight_include_items_beyond_the_twenty_listed(world: World) -> None:
    for number in range(LISTED_PER_KIND + 2):
        world.bare_branch(names.claim_branch(TOPIC, f"g-{number:03}"))

    assert len(in_flight_items(world.vcs, TOPIC)) == LISTED_PER_KIND + 2
