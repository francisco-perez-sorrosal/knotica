"""Acceptance: what the floors found is read by the author, the operator and any tool.

``begin`` and the source units show an author why work was refused and which floors failed; the
verdicts' read lists and opens every record on both surfaces; the status and the overview give
the switch and the counts, and say unknown when the records cannot be read.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from drivers.census import census_entries
from drivers.control_center import footprint
from drivers.entry_points import Declaration
from drivers.floors_answers import FAILED, FLOORS, LOOK, PASSED, QUOTATIONS, TRACEABILITY
from drivers.floors_gate import (
    Candidate,
    evaluations,
    gate_only_run,
    is_merged,
    reopen,
    source_candidate,
    submit,
    suggestion_as_read,
    work_candidate,
)
from drivers.floors_shown import (
    FLOORS_FAILED,
    OFF,
    ON,
    MERGED,
    REFUSED,
    WAITING,
    WORSE_THAN_BASELINE,
    FloorsState,
    floors_on_overview,
    floors_on_status,
    part_two_units,
    read_record,
    read_rows,
    read_verdicts_audit,
    record,
    rows,
    shown_by_begin,
    shown_by_the_source_units,
    switch,
    switched,
    the_record_of,
    topic_status,
    verdict_record_path,
    verdicts_read,
)
from drivers.floors_world import (
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_claim,
    adds_passage,
    large_topic,
    page_path,
    plant,
    quotes,
    replaces,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_protocol import CLI, MCP, NOT_WORSE, WORSE, begin, frozen_baseline
from drivers.session_world import signal_kinds, written_state
from drivers import UnboundDriverError

# Part two of the floors is not built yet, so the drivers these scenarios reach are unbound.
# Until the step that binds them, a scenario here may fail for that one cause and no other:
# any other failure is still a failure, and the guards that pass today keep running. The
# marker is removed by the step that binds the drivers.
pytestmark = pytest.mark.xfail(
    raises=UnboundDriverError,
    strict=False,
    reason="waits for part two of the floors, which binds this scenario's driver",
)

SOUND = adds_claim(f"Notes were read again before each new one ({RIVERA}).")
UNCITED = adds_claim("Nobody ever measured this at all.")
TWO_FAULTS = together(UNCITED, quotes('"The agent kept 24 notes in its store"'))
IN_ANOTHER_SOURCE = quotes('"A memory that never answers is indistinguishable"')
SEVEN_FAULTS = together(*(adds_claim(f"Row {n} was never measured.") for n in range(7)))
NEW_SOURCE = writes(source_path("wang2024flow"), stored_source("wang2024flow", "# Flow\n\nA.\n"))
BOUND_SECONDS = 60.0


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def gated(vault: Path, scalar: float = NOT_WORSE) -> None:
    with evaluations(vault, scalar):
        gate_only_run(vault)


# --- the author of work ---------------------------------------------------------------------------


def test_begin_shows_refused_work_its_failed_floors_with_five_findings_and_their_total(
    vault: Path,
) -> None:
    candidate = work_candidate(vault, "the-item", SEVEN_FAULTS)
    switched(ON)
    gated(vault)

    shown = shown_by_begin("awaiting_rework", "the-item")

    failed = shown.failed[TRACEABILITY]
    assert (shown.reason, set(shown.failed)) == (FLOORS_FAILED, {TRACEABILITY})
    assert shown.verdict_id == the_record_of(candidate).verdict.verdict_id
    assert (failed.total, len(failed.findings)) == (7, 5)
    assert all("was never measured" in words for words in failed.findings)


def test_begin_shows_the_failed_floors_of_work_that_the_evaluation_refused(vault: Path) -> None:
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)
    frozen_baseline()
    gated(vault, WORSE)

    shown = shown_by_begin("awaiting_rework", "the-item")

    assert (shown.reason, set(shown.failed)) == (WORSE_THAN_BASELINE, {TRACEABILITY, QUOTATIONS})
    assert shown.verdict_id == the_record_of(candidate).verdict.verdict_id


def test_begin_shows_the_verdict_of_work_that_still_awaits_the_gate(vault: Path) -> None:
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)
    gated(vault)

    shown = shown_by_begin("awaiting_gate", "the-item")

    judged = the_record_of(candidate).verdict
    assert (shown.verdict_id, shown.outcome) == (judged.verdict_id, FAILED)


# --- the author of a source -----------------------------------------------------------------------


@pytest.mark.parametrize("asked", ["the submission", "the re-opening", "the suggestions' read"])
def test_a_sources_author_reads_the_same_verdict_and_failed_floors_wherever_they_ask(
    vault: Path, asked: str
) -> None:
    candidate = source_candidate(vault, NEW_SOURCE, TWO_FAULTS)
    frozen_baseline()
    switched(ON)
    with evaluations(vault, NOT_WORSE):
        submitted = submit(candidate.named)

    answers: dict[str, Callable[[], dict]] = {
        "the submission": lambda: submitted,
        "the re-opening": lambda: reopen(candidate.named),
        "the suggestions' read": lambda: suggestion_as_read(candidate.named),
    }
    shown = shown_by_the_source_units(answers[asked]())

    assert (shown.reason, set(shown.failed)) == (FLOORS_FAILED, {TRACEABILITY, QUOTATIONS})
    assert shown.verdict_id == the_record_of(candidate).verdict.verdict_id
    assert "Nobody ever measured this" in " ".join(shown.failed[TRACEABILITY].findings)
    assert (shown.reading, shown.regressed_questions) == (None, ())


# --- the verdicts' read ---------------------------------------------------------------------------


@pytest.fixture
def three_judged(vault: Path) -> list[Candidate]:
    """Three published works judged one after the other: one fails, one passes, one is a look."""
    judged = []
    edits: dict[str, Edit] = {"faulty": TWO_FAULTS, "sound": SOUND, "doubtful": IN_ANOTHER_SOURCE}
    for item, edit in edits.items():
        judged.append(work_candidate(vault, item, edit))
        gated(vault)
    return judged


def test_the_verdicts_are_listed_newest_first_with_what_each_is(
    three_judged: list[Candidate],
) -> None:
    listed = rows()

    assert [(row.named, row.outcome) for row in listed] == [
        ("doubtful", LOOK),
        ("sound", PASSED),
        ("faulty", FAILED),
    ]
    faulty = listed[-1]
    assert (faulty.kind, faulty.switch, faulty.fate) == ("work", OFF, WAITING)
    assert faulty.failed_floors == {TRACEABILITY, QUOTATIONS}
    assert [row.at for row in listed] == sorted((row.at for row in listed), reverse=True)


def test_the_failing_verdicts_are_listed_alone_when_asked(three_judged: list[Candidate]) -> None:
    assert [row.named for row in rows(failing=True)] == ["faulty"]


def test_the_verdicts_read_gives_one_verdict_in_full_by_its_id(
    three_judged: list[Candidate],
) -> None:
    faulty = rows()[-1]

    found = record(faulty.verdict_id)

    assert (found.verdict.verdict_id, found.verdict.commit) == (
        faulty.verdict_id,
        three_judged[0].tip,
    )
    assert set(found.verdict.floors) == set(FLOORS)


def test_the_tool_and_the_command_line_answer_the_same_verdicts(
    three_judged: list[Candidate],
) -> None:
    faulty = rows()[-1].verdict_id

    listed = [read_rows(verdicts_read(surface=surface)) for surface in (MCP, CLI)]
    in_full = [
        read_record(verdicts_read(verdict_id=faulty, surface=surface)) for surface in (MCP, CLI)
    ]

    assert listed[0] == listed[1]
    assert in_full[0] == in_full[1]


def test_a_seed_draws_the_same_audit_list_again_from_the_recorded_verdicts(
    three_judged: list[Candidate],
) -> None:
    drawn, again = (read_verdicts_audit(verdicts_read(seed="7")) for _ in range(2))

    by_outcome = {row.outcome: row.verdict_id for row in rows()}
    assert drawn == again
    assert (drawn.failing, drawn.passing) == ((by_outcome[FAILED],), (by_outcome[PASSED],))


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_any_principal_may_read_the_verdicts_and_the_read_writes_nothing(
    vault: Path, three_judged: list[Candidate], kind: str
) -> None:
    before = (written_state(vault), footprint(vault))

    reply = verdicts_read(declaration=Declaration(kind, "someone"))

    assert len(read_rows(reply)) == 3, reply.text
    assert (written_state(vault), footprint(vault)) == before


# --- the status and the overview ------------------------------------------------------------------


def test_the_status_and_the_overview_give_the_switch_and_the_counts_by_outcome(
    three_judged: list[Candidate],
) -> None:
    switched(ON)

    states = (floors_on_status(), floors_on_overview())

    counted = [Counter(state.by_outcome) for state in states]
    assert counted == [Counter({FAILED: 1, PASSED: 1, LOOK: 1})] * 2
    assert [state.switch for state in states] == [ON, ON]
    assert states[0].newest == rows()[0].verdict_id


def test_a_topic_never_judged_reads_off_with_no_verdict_counted(vault: Path) -> None:
    state = floors_on_status()

    assert state.by_outcome is not None, "nothing was recorded, which is known"
    assert (state.switch, sum(state.by_outcome.values())) == (OFF, 0)


def _state_and_pages() -> tuple[FloorsState, int]:
    (row,) = topic_status()["topics"]
    return floors_on_status(), row["pages"]


def test_records_that_cannot_be_read_give_unknown_and_every_other_field_is_answered(
    vault: Path, three_judged: list[Candidate]
) -> None:
    before, pages = _state_and_pages()
    damaged = verdict_record_path(rows()[0].verdict_id)

    plant(vault, writes(damaged, b"\xff\xfe { no record"))

    after, pages_after = _state_and_pages()
    assert (after.by_outcome, floors_on_overview().by_outcome) == (None, None)
    assert (after.switch, pages_after) == (before.switch, pages)


def test_a_look_and_a_failed_floor_raise_no_attention_signal(
    vault: Path, three_judged: list[Candidate]
) -> None:
    assert len(rows()) == 3
    assert signal_kinds() == []


# --- the units, and how long they take ------------------------------------------------------------


def test_the_switch_is_of_class_instrument_and_the_read_of_class_read_on_both_surfaces() -> None:
    units = part_two_units()

    listed = dict(census_entries())

    assert {unit: listed.get(unit) for unit in units} == units
    on_the_line = {cls for unit, cls in units.items() if unit.startswith("cli: ")}
    on_the_tool = {cls for unit, cls in units.items() if not unit.startswith("cli: ")}
    assert on_the_line == on_the_tool == {"instrument", "read"}


def _seconds(act: Callable[[], object]) -> float:
    start = time.monotonic()
    act()
    return time.monotonic() - start


@pytest.mark.slow
def test_the_floors_and_each_read_answer_within_a_minute_on_a_thousand_pages_and_sources(
    vault: Path,
) -> None:
    large_topic(vault, pages=1000, sources=1000)
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)

    took = {
        "the floors": _seconds(lambda: gated(vault)),
        "the list": _seconds(rows),
        "the status": _seconds(floors_on_status),
        "the overview": _seconds(floors_on_overview),
        "the switch's preview": _seconds(lambda: switch(ON)),
    }

    assert the_record_of(candidate).verdict.failed_floors == {TRACEABILITY, QUOTATIONS}
    assert {name: seconds for name, seconds in took.items() if seconds >= BOUND_SECONDS} == {}


# --- one item's whole way -------------------------------------------------------------------------


def test_refused_work_is_mended_from_what_begin_shows_and_then_merged(vault: Path) -> None:
    """A session's work is refused by a floor; the next session claims the item again, mends the
    fault begin named, and the gate evaluates and merges it."""
    frozen_baseline()
    switched(ON)
    refused = work_candidate(vault, "the-item", UNCITED)
    gated(vault)
    shown = shown_by_begin("awaiting_rework", "the-item")
    assert "Nobody ever measured this" in " ".join(shown.failed[TRACEABILITY].findings)

    cited = replaces(
        page_path(SLOW), "Nobody ever measured this at all.", f"It was measured once ({RIVERA})."
    )
    mended = work_candidate(vault, "the-item", cited)
    gated(vault)

    assert set(refused.commits) < set(mended.commits), "the rework starts from the refused work"
    assert is_merged(vault, mended.tip)
    assert [(row.outcome, row.fate) for row in rows()] == [
        (PASSED, MERGED),
        (FAILED, REFUSED),
    ]


def test_every_field_begin_answered_for_refused_work_before_the_floors_is_still_there(
    vault: Path,
) -> None:
    work_candidate(vault, "the-item", adds_passage("One more plain remark.", SHARED))
    frozen_baseline()
    gated(vault, WORSE)

    (item,) = begin().answer["bearings"]["work_in_flight"]["awaiting_rework"]["items"]

    assert {"work_item", "branch", "last_commit_at", "reason"} <= set(item)
    assert (item["work_item"], item["reason"]) == ("the-item", "refused")
