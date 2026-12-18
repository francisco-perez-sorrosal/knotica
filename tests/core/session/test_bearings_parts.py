"""The sum types of the bearings, and the commits, goals, gaps and budget bearings read on their own."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from knotica.core.gap_classifier import gaps_path
from knotica.core.goals.read import read_goals
from knotica.core.goals.record import (
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    NeverClosed,
    NotAnswered,
    charter_path,
    goals_path,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    render_charter,
    render_goals,
)
from knotica.core.goals.record import Charter
from knotica.core.operation_classes import render_trailer_block
from knotica.core.principal import Principal
from knotica.core.records import GapEvidence, GapRecord
from knotica.core.session import bearings_parts
from knotica.core.session.bearings_parts import (
    BudgetNotTracked,
    CommitsPresent,
    CommitsUnreadable,
    FlightPresent,
    FlightUnreadable,
    GapsAbsent,
    GapsPresent,
    GapsUnreadable,
    GoalsAbsent,
    GoalsCounted,
    GoalsNoneApproved,
    GoalsUnreadable,
    budget_bearing,
    project_goals,
    read_commits,
    read_gaps,
)
from knotica.core.session.flight import Flight, Listed
from knotica.core.status_counts import gap_block
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore
from support.principal import TEST_OPERATION
from support.vault import run_git

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
SIBLING_MARKER = "Zephyrine marker sentence about quokka lattices"
AMOUNT_WORDS = ("remaining", "left", "spent", "balance")


# --- commits --------------------------------------------------------------------------------


class History:
    """A template vault whose commits are made one minute apart, under a chosen principal."""

    def __init__(self, vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.vault = vault
        self._monkeypatch = monkeypatch
        self._clock = START

    def commit(self, path: str, subject: str, principal: Principal | None = None) -> str:
        self._clock += timedelta(minutes=1)
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            self._monkeypatch.setenv(variable, self._clock.strftime("%Y-%m-%dT%H:%M:%SZ"))
        target = self.vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{subject}\n", encoding="utf-8")
        message = subject
        if principal is not None:
            message = f"{subject}\n\n{render_trailer_block(principal, TEST_OPERATION)}"
        run_git(self.vault, "add", path)
        run_git(self.vault, "commit", "-q", "-m", message)
        return run_git(self.vault, "rev-parse", "HEAD").strip()


@pytest.fixture
def history(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> History:
    return History(template_vault, monkeypatch)


def commits_of(vault: Path) -> CommitsPresent:
    answer = read_commits(VaultVcs(vault), TOPIC)
    assert isinstance(answer, CommitsPresent), answer
    return answer


def test_the_recent_commits_are_the_ten_newest_of_the_topic_among_foreign_ones(
    history: History,
) -> None:
    shas = [history.commit(f"{TOPIC}/p{n}.md", f"topic {n}") for n in range(15)]
    for number in range(5):
        history.commit(f"elsewhere/p{number}.md", f"foreign {number}")
    history.commit("index.md", "the vault's own file")

    answer = commits_of(history.vault)

    assert [commit.sha for commit in answer.items] == shas[:4:-1]
    assert answer.has_more is True


def test_a_commit_shows_its_principal_only_when_it_carries_a_principal_block(
    history: History,
) -> None:
    history.commit(f"{TOPIC}/a.md", "with a block", OWNER)
    history.commit(f"{TOPIC}/b.md", "without a block")

    answer = commits_of(history.vault)

    assert [(commit.subject, commit.principal) for commit in answer.items[:2]] == [
        ("without a block", None),
        ("with a block", OWNER),
    ]


def test_a_source_of_the_topic_counts_and_a_source_of_another_topic_does_not(
    history: History,
) -> None:
    mine = history.commit(f"sources/{TOPIC}/s.md", "a source of the topic")
    history.commit("sources/other-topic/s.md", "a source of another topic")

    assert commits_of(history.vault).items[0].sha == mine


def test_a_topic_with_fewer_than_ten_commits_lists_them_all_and_has_no_more(
    history: History,
) -> None:
    history.commit(f"{TOPIC}/only.md", "the newest")
    in_history = int(run_git(history.vault, "rev-list", "--count", "HEAD", "--", f"{TOPIC}/"))

    answer = commits_of(history.vault)

    assert (len(answer.items), answer.has_more) == (in_history, False)


def test_a_history_that_cannot_be_read_makes_the_commits_unreadable(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: VaultVcs, paths: object, limit: int) -> list[object]:
        raise GitError("the default branch cannot be read")

    monkeypatch.setattr(VaultVcs, "topic_log", refuse)

    assert read_commits(VaultVcs(template_vault), TOPIC) == CommitsUnreadable("read_failed")


# --- goals ----------------------------------------------------------------------------------


def evidence(verdict: str, at: str) -> Evidence:
    failed = verdict == "fail"
    return Evidence(
        at=at,
        asked_at_commit="9f2b11e",
        requested_by=OWNER,
        model="test-model",
        runner="compiled",
        answer="An answer.",
        answer_truncated=False,
        cited=("wang2024awm",),
        pages_used=(f"{TOPIC}/awm.md",),
        unresolved=(),
        matched=() if failed else ("wang2024awm",),
        verdict=verdict,
        reasons=("must_cite_not_cited",) if failed else (),
    )


def goal(
    number: int, *, passing: bool = False, last_check: Evidence | None = None, closed: bool = False
) -> Goal:
    run = 0 if last_check is None else 1 + int(closed)
    closure = Closed("2026-12-16T21:03:55Z", NotAnswered()) if closed else NeverClosed()
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the workflow memory store, case {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(f"{SIBLING_MARKER} {number}"),
        life=Current(),
        check=CheckState(run, int(passing or closed), last_check, closure),
    )


def put_goals(vault: Path, *goals: Goal) -> None:
    record = GoalsRecord(schema_version=1, next_id=100, goals=goals)
    target = vault / goals_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_goals(record), encoding="utf-8")


def goals_of(
    vault: Path, *, which: str = "failing", limit: int = 50
) -> bearings_parts.GoalsBearing:
    answer = read_goals(LocalFSStore(vault), TOPIC, which=which, limit=limit, cursor="")
    return project_goals(answer)


def test_twelve_goals_with_one_passing_are_counted_with_eleven_failing_and_ten_listed(
    template_vault: Path,
) -> None:
    passing = evidence("pass", "2026-12-10T10:00:00Z")
    failed = evidence("fail", "2026-12-11T10:00:00Z")
    goals = [goal(1, passing=True, last_check=passing)]
    goals += [goal(number, last_check=failed) for number in (2, 3, 4)]
    goals += [goal(number) for number in range(5, 13)]
    put_goals(template_vault, *goals)

    answer = goals_of(template_vault)

    assert isinstance(answer, GoalsCounted)
    assert (answer.passing, answer.total, answer.failing, answer.has_more) == (1, 12, 11, True)
    assert [item.id for item in answer.items] == [f"g-{n:03d}" for n in range(2, 12)]
    assert len(answer.ranked) == 11


def test_a_listed_goal_shows_its_rank_its_question_its_checks_and_its_last_verdict(
    template_vault: Path,
) -> None:
    failed = evidence("fail", "2026-12-11T10:00:00Z")
    passed = evidence("pass", "2026-12-10T10:00:00Z")
    put_goals(
        template_vault,
        goal(1, passing=True, last_check=passed),
        goal(2, last_check=failed),
        goal(3),
    )

    answer = goals_of(template_vault)

    assert isinstance(answer, GoalsCounted)
    checked, never_checked = answer.items
    assert (checked.id, checked.rank, checked.checks_run) == ("g-002", 2, 1)
    assert checked.question == "What does the workflow memory store, case 2?"
    assert checked.must_cite == ("wang2024awm",)
    assert checked.last_check == bearings_parts.LastCheck("fail", "2026-12-11T10:00:00Z")
    assert (never_checked.id, never_checked.checks_run, never_checked.last_check) == (
        "g-003",
        0,
        None,
    )


def test_a_topic_with_no_goal_list_reads_absent_and_says_approval_is_a_persons_act(
    template_vault: Path,
) -> None:
    answer = goals_of(template_vault)

    assert isinstance(answer, GoalsAbsent)
    assert "person's act" in answer.note and "/knotica:charter" in answer.note


def test_a_charter_with_no_approved_goal_reads_none_approved_and_says_so(
    template_vault: Path,
) -> None:
    charter = Charter(
        schema_version=1,
        summary="Agent memory.",
        covers=("workflow memory",),
        leaves_out=("training",),
        owner_words="I want this topic to answer how agents keep memory.",
        approved_at="2026-12-16T20:11:04Z",
        approved_by=OWNER,
    )
    target = template_vault / charter_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_charter(charter), encoding="utf-8")

    answer = goals_of(template_vault)

    assert isinstance(answer, GoalsNoneApproved)
    assert "person's act" in answer.note and "/knotica:charter" in answer.note


def test_a_goal_list_that_is_not_valid_reads_unreadable_with_its_reason(
    template_vault: Path,
) -> None:
    target = template_vault / goals_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{ this is not a goal list", encoding="utf-8")

    assert goals_of(template_vault) == GoalsUnreadable("malformed")


def test_a_closed_goal_whose_sibling_holds_a_marker_gives_no_projection_a_place_to_hold_it(
    template_vault: Path,
) -> None:
    put_goals(
        template_vault, goal(1, last_check=evidence("fail", "2026-12-11T10:00:00Z"), closed=True)
    )
    read = read_goals(LocalFSStore(template_vault), TOPIC, which="failing", limit=50, cursor="")
    assert SIBLING_MARKER in json.dumps(read), (
        "the read must carry the sibling for this test to bite"
    )

    answer = goals_of(template_vault)

    assert isinstance(answer, GoalsCounted)
    assert SIBLING_MARKER not in repr(answer)
    assert "sibling" not in _field_names(answer)


def _field_names(value: object) -> set[str]:
    """Every dataclass field name reachable from a value, whatever its depth."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            name
            for field in dataclasses.fields(value)
            for name in {field.name, *_field_names(getattr(value, field.name))}
        }
    if isinstance(value, tuple):
        return {name for item in value for name in _field_names(item)}
    return set()


@pytest.mark.parametrize(
    "bearing_type",
    [
        bearings_parts.GoalItem,
        bearings_parts.GoalsCounted,
        bearings_parts.GoalsAbsent,
        bearings_parts.GoalsNoneApproved,
        bearings_parts.GoalsUnreadable,
    ],
)
def test_no_goals_type_names_a_field_for_a_sibling(bearing_type: type) -> None:
    assert [
        field.name for field in dataclasses.fields(bearing_type) if "sibling" in field.name
    ] == []


# --- gaps -----------------------------------------------------------------------------------


def gap(
    gap_id: str,
    *,
    origin: str = "measured",
    status: str = "open",
    quality_delta: float = 0.0,
    detected_at: str = "2026-11-01T00:00:00Z",
    question: str | None = None,
    answered: bool = False,
) -> GapRecord:
    return GapRecord(
        gap_id=gap_id,
        topic=TOPIC,
        qa_id=f"qa-{gap_id}",
        fault_class="genuine_gap",
        status=status,
        classifier_version=1,
        detected_generation=1,
        detected_at=detected_at,
        scalar_at_detection=0.5,
        baseline_scalar=0.6,
        question=question or f"What does {gap_id} lack?",
        reference_pages=(),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=quality_delta,
            qa_accuracy_delta=0.0,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=0,
        ),
        manifest_ref="manifest",
        origin=origin,
        answered_in_vault_at="2026-11-02T00:00:00Z" if answered else None,
    )


def put_gaps(vault: Path, *gaps: GapRecord, extra_lines: tuple[str, ...] = ()) -> None:
    target = vault / gaps_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [record.to_json_line() for record in gaps] + list(extra_lines)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def gaps_of(vault: Path) -> GapsPresent:
    answer = read_gaps(LocalFSStore(vault), TOPIC)
    assert isinstance(answer, GapsPresent), answer
    return answer


MIXED_GAPS = (
    gap("gap-m1", quality_delta=-0.3),
    gap("gap-m2", quality_delta=-0.1),
    gap("gap-m0", quality_delta=-0.3),
    gap("gap-rep", origin="reported", detected_at="2026-11-10T00:00:00Z"),
    gap("gap-ret", origin="retracted", detected_at="2026-11-12T00:00:00Z"),
    gap("gap-done", status="resolved"),
    gap("gap-no", status="dismissed"),
)


def test_open_gaps_are_counted_by_origin_leaving_out_resolved_and_dismissed_ones(
    template_vault: Path,
) -> None:
    put_gaps(template_vault, *MIXED_GAPS, extra_lines=("not a gap line",))

    answer = gaps_of(template_vault)

    assert (answer.measured, answer.reported, answer.retracted, answer.open_total) == (3, 1, 1, 5)


def test_the_counts_equal_those_of_the_status_blocks_gap_count(template_vault: Path) -> None:
    put_gaps(
        template_vault, *MIXED_GAPS, gap("gap-a", answered=True), extra_lines=("not a gap line",)
    )
    block = gap_block(LocalFSStore(template_vault), TOPIC)

    answer = gaps_of(template_vault)

    assert (
        answer.measured,
        answer.reported,
        answer.retracted,
        answer.open_total,
        answer.answered_in_vault,
    ) == (
        block["measured"],
        block["reported"],
        block["retracted"],
        block["open_total"],
        block["answered_in_vault"],
    )


def test_measured_gaps_are_listed_by_size_then_unmeasured_ones_newest_first_ties_by_id(
    template_vault: Path,
) -> None:
    put_gaps(template_vault, *MIXED_GAPS, extra_lines=("not a gap line",))

    answer = gaps_of(template_vault)

    assert [item.gap_id for item in answer.items] == [
        "gap-m0",
        "gap-m1",
        "gap-m2",
        "gap-ret",
        "gap-rep",
    ]


def test_unmeasured_gaps_detected_at_one_time_are_ordered_by_id(template_vault: Path) -> None:
    same_time = "2026-11-10T00:00:00Z"
    put_gaps(
        template_vault,
        gap("gap-b", origin="reported", detected_at=same_time),
        gap("gap-a", origin="retracted", detected_at=same_time),
    )

    assert [item.gap_id for item in gaps_of(template_vault).items] == ["gap-a", "gap-b"]


def test_a_listed_gap_shows_its_id_its_origin_its_question_and_its_detection_time(
    template_vault: Path,
) -> None:
    put_gaps(template_vault, gap("gap-rep", origin="reported", detected_at="2026-11-10T00:00:00Z"))

    (item,) = gaps_of(template_vault).items

    assert item == bearings_parts.GapItem(
        "gap-rep", "reported", "What does gap-rep lack?", "2026-11-10T00:00:00Z"
    )


def test_twelve_open_gaps_list_ten_and_the_ranking_holds_all_twelve(template_vault: Path) -> None:
    put_gaps(template_vault, *(gap(f"gap-{n:02d}", quality_delta=-0.01 * n) for n in range(12)))

    answer = gaps_of(template_vault)

    assert (len(answer.items), len(answer.ranked), answer.has_more) == (10, 12, True)
    assert answer.ranked[-1].gap_id == "gap-00"


def test_a_gap_question_is_listed_whole(template_vault: Path) -> None:
    long_question = "Why " + "does it hold " * 400 + "?"
    put_gaps(template_vault, gap("gap-long", question=long_question))

    assert gaps_of(template_vault).items[0].question == long_question


def test_a_topic_with_no_gap_record_reads_absent(template_vault: Path) -> None:
    assert read_gaps(LocalFSStore(template_vault), TOPIC) == GapsAbsent()


def test_a_gap_record_that_is_not_utf8_reads_unreadable(template_vault: Path) -> None:
    target = template_vault / gaps_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"\xff\xfe not text\n")

    assert read_gaps(LocalFSStore(template_vault), TOPIC) == GapsUnreadable("malformed")


# --- budget ---------------------------------------------------------------------------------


def test_the_budget_is_not_tracked_and_gives_one_evaluation_runs_ceilings() -> None:
    answer = budget_bearing()

    assert answer == BudgetNotTracked(5_000_000, 10.0)
    assert "evaluation run" in answer.note and "No budget" in answer.note


def test_no_field_of_the_budget_is_named_as_an_amount_remaining_left_spent_or_a_balance() -> None:
    names = [field.name for field in dataclasses.fields(BudgetNotTracked)]

    assert [name for name in names if any(word in name for word in AMOUNT_WORDS)] == []


# --- the work in flight -----------------------------------------------------------------------


def test_an_unreadable_flight_states_its_reason() -> None:
    with pytest.raises(ValueError):
        FlightUnreadable("")


def test_a_present_flight_holds_the_flight_it_was_read_as() -> None:
    nothing = Flight(Listed((), 0), Listed((), 0), Listed((), 0))

    assert FlightPresent(nothing).flight is nothing
