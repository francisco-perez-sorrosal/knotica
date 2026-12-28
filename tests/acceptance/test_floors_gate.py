"""Acceptance: the gate judges a content candidate's floors before it asks for an evaluation.

Published work and a source candidate each get a verdict record on the default branch before
anything is billed. With the floors' switch off a failed floor only reports, and the candidate is
merged or refused as it always was; with the switch on it refuses the candidate, keeps every
commit of it and asks for no evaluation. A prompt candidate gets no floors at all.

Every evaluation here is a stand-in that calls no model and counts how often it is asked.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from drivers.control_center import Configured, write_config
from drivers.floors_answers import (
    FAILED,
    LOOK,
    NOT_APPLICABLE,
    PASSED,
    PRESERVATION,
    QUOTATIONS,
    TRACEABILITY,
)
from drivers.floors_gate import (
    Candidate,
    arena_state,
    candidate_of_the_third_kind,
    evaluations,
    gate_only_run,
    is_merged,
    kept_under,
    loop_run,
    merge_that_brought,
    reopen,
    source_candidate,
    submit,
    suggestion_as_read,
    work_candidate,
)
from drivers.floors_replay import replayed
from drivers.floors_shown import (
    FLOORS_FAILED,
    MERGED,
    OFF,
    ON,
    REFUSED,
    WAITING,
    WORSE_THAN_BASELINE,
    a_floor_that_raises,
    configured_as_of,
    record,
    records_of,
    rows,
    shown_by_the_pass,
    shown_by_the_source_units,
    switched,
    the_record_of,
)
from drivers.floors_trials import trial
from drivers.floors_world import (
    DROPS_THE_LAST_CITATION,
    PLAIN,
    PRUNING,
    RIVERA,
    SHARED,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    deletes,
    head,
    page_path,
    plant,
    quotes,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_protocol import NOT_WORSE, WORSE, begin, frozen_baseline, in_flight
from drivers.session_world import TOPIC, VAULT, signal_kinds
from drivers.unattended import daemon_cycles, switched as loop_switched
from drivers.vault_history import principal_trailers
from support.vault import run_git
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
TWO_FAILED = {TRACEABILITY, QUOTATIONS}
IN_ANOTHER_SOURCE = quotes('"A memory that never answers is indistinguishable"')
NEW_SOURCE = writes(source_path("wang2024flow"), stored_source("wang2024flow", "# Flow\n\nA.\n"))


def nothing(_root: Path) -> None:
    """An edit that touches no file."""


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def a_work(vault: Path, edit: Edit) -> Candidate:
    return work_candidate(vault, "the-item", edit)


def a_source(vault: Path, edit: Edit) -> Candidate:
    return source_candidate(vault, NEW_SOURCE, edit)


def judge_work(_candidate: Candidate) -> object:
    return loop_run()


def judge_source(candidate: Candidate) -> object:
    return submit(candidate.named)


Makes = Callable[[Path, Edit], Candidate]
Judges = Callable[[Candidate], object]
BOTH_KINDS = [
    pytest.param(a_work, judge_work, id="work"),
    pytest.param(a_source, judge_source, id="source"),
]


# --- the verdict comes before the evaluation ------------------------------------------------------


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
def test_the_verdict_is_on_the_default_branch_before_the_evaluation_is_asked(
    vault: Path, vault_config: Path, tmp_path: Path, makes: Makes, judges: Judges
) -> None:
    candidate = makes(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE) as asked:
        judges(candidate)

    stood_at = asked.default_tip_then[candidate.tip]
    then = configured_as_of(vault_config, vault, stood_at, tmp_path)
    assert the_record_of(candidate, vault=then).verdict.failed_floors == TWO_FAILED


def test_the_verdict_of_work_is_still_there_when_its_evaluation_fails(vault: Path) -> None:
    candidate = a_work(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, failing_on=candidate.tip) as asked:
        loop_run()

    found = the_record_of(candidate)
    assert asked.times(candidate.tip) == 1
    assert (found.verdict.failed_floors, found.fate.reason) == (TWO_FAILED, "evaluation_failed")


def test_the_verdict_of_a_source_is_still_there_when_its_evaluation_fails(vault: Path) -> None:
    candidate = a_source(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, failing_on=candidate.tip) as asked:
        with pytest.raises(AssertionError, match="without producing a verdict"):
            submit(candidate.named)  # answers an error, as it did before the floors

    assert asked.times(candidate.tip) == 1
    assert the_record_of(candidate).verdict.failed_floors == TWO_FAILED


# --- with no frozen baseline ----------------------------------------------------------------------


def test_with_no_baseline_a_pass_records_the_verdict_asks_nothing_and_the_candidate_waits(
    vault: Path,
) -> None:
    candidate = a_work(vault, TWO_FAULTS)

    with evaluations(vault, NOT_WORSE) as asked:
        gate_only_run(vault)

    found = the_record_of(candidate)
    assert (found.verdict.failed_floors, found.fate.state) == (TWO_FAILED, WAITING)
    assert asked.commits == []
    assert kept_under(vault, "loop/c/") == {candidate.branch: candidate.tip}


def test_with_no_baseline_each_pass_judges_the_next_candidate_and_none_twice(vault: Path) -> None:
    waiting = {
        work_candidate(vault, item, edit).tip
        for item, edit in {"item-a": UNCITED, "item-b": adds_prose(SHARED)}.items()
    }
    counted = []

    with evaluations(vault, NOT_WORSE):
        for _ in range(3):
            gate_only_run(vault)
            counted.append(len(rows()))

    assert counted == [1, 2, 2]
    assert len({row.verdict_id for row in rows()}) == len(waiting) == 2


def test_with_no_baseline_a_candidate_is_judged_again_and_refused_once_the_switch_is_on(
    vault: Path,
) -> None:
    candidate = a_work(vault, TWO_FAULTS)
    with evaluations(vault, NOT_WORSE) as asked:
        gate_only_run(vault)
        switched(ON)

        gate_only_run(vault)

    newest, first = records_of(candidate)
    assert (first.switch, first.fate.state) == (OFF, WAITING)
    assert (newest.switch, newest.fate.state, newest.fate.reason) == (ON, REFUSED, FLOORS_FAILED)
    assert newest.verdict.verdict_id != first.verdict.verdict_id
    assert asked.commits == []


def test_a_waiting_candidate_is_evaluated_once_a_baseline_is_frozen(vault: Path) -> None:
    candidate = a_work(vault, SOUND)
    with evaluations(vault, NOT_WORSE) as asked:
        gate_only_run(vault)
        frozen_baseline()

        gate_only_run(vault)

    assert asked.commits == [candidate.tip]
    assert is_merged(vault, candidate.tip)
    assert the_record_of(candidate).fate.state == MERGED


def test_a_sources_submission_with_no_baseline_is_blocked_before_it_is_published(
    vault: Path,
) -> None:
    candidate = a_source(vault, TWO_FAULTS)

    answered = submit(candidate.named)

    assert answered["verdict"] == "blocked"
    assert kept_under(vault, "loop/c/") == {}
    assert kept_under(vault, "loop/wip/") == {candidate.branch: candidate.tip}


# --- what the verdict is judged against -----------------------------------------------------------


def test_what_the_default_branch_gains_after_the_fork_leaves_the_floors_unchanged(
    vault: Path, vault_config: Path, tmp_path: Path
) -> None:
    candidate = a_work(vault, TWO_FAULTS)
    moved = tmp_path / "moved"
    shutil.copytree(vault, moved, symlinks=True)
    plant(
        moved,
        together(
            adds_passage("See [[no-such-page]].", SHARED),
            deletes(page_path(PLAIN)),
            NEW_SOURCE,
            adds_claim("The flow is steady (wang2024flow).", PRUNING),
        ),
    )

    floors = {}
    for place in (vault, moved):
        write_config(vault_config, [Configured(VAULT, place)], VAULT)
        with evaluations(place, NOT_WORSE):
            gate_only_run(place)
        floors[place] = the_record_of(candidate).verdict.floors

    assert floors[moved] == floors[vault]


@pytest.mark.parametrize("edit", [SOUND, TWO_FAULTS, DROPS_THE_LAST_CITATION, IN_ANOTHER_SOURCE])
def test_a_candidate_and_the_merge_that_brought_it_in_get_the_same_outcome_of_each_floor(
    vault: Path, edit: Edit
) -> None:
    candidate = a_work(vault, edit)
    frozen_baseline()
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)

    merge = merge_that_brought(vault, candidate.tip)

    assert replayed().of(merge).outcomes == the_record_of(candidate).verdict.outcomes


def test_a_prompt_candidate_gets_no_floors_and_no_record_and_is_merged_as_before(
    vault: Path,
) -> None:
    candidate = candidate_of_the_third_kind(vault, UNCITED)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)

    assert is_merged(vault, candidate.tip)
    assert rows() == []


def test_a_fault_inside_a_floor_asks_for_a_look_and_never_stops_the_pass(vault: Path) -> None:
    candidate = a_work(vault, SOUND)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE) as asked, a_floor_that_raises(QUOTATIONS):
        loop_run()

    found = the_record_of(candidate).verdict
    assert (found.outcome, found.outcomes[QUOTATIONS]) == (LOOK, LOOK)
    assert found.outcomes[TRACEABILITY] == PASSED
    assert asked.times(candidate.tip) == 1


@pytest.mark.parametrize(("state", "recorded"), [("off", 0), ("on", 1)])
def test_a_scheduled_pass_judges_the_floors_only_on_a_topic_whose_loop_is_on(
    vault: Path, state: str, recorded: int
) -> None:
    a_work(vault, SOUND)
    frozen_baseline()
    loop_switched(TOPIC, state)

    daemon_cycles(1, fake_tick=False)

    assert len(rows()) == recorded


# --- the switch off: a failed floor only reports --------------------------------------------------

_LOOP_STATE, _MERGE, _OUTCOME = "loop-state", "gate-merge", "gate-outcome"


@pytest.mark.parametrize(
    ("makes", "judges", "scalar", "operations"),
    [
        pytest.param(a_work, "pass", NOT_WORSE, [_LOOP_STATE, _MERGE, _LOOP_STATE], id="work-kept"),
        pytest.param(a_work, "pass", WORSE, [_LOOP_STATE, _LOOP_STATE], id="work-refused"),
        pytest.param(
            a_source,
            "submit",
            NOT_WORSE,
            [_LOOP_STATE, _LOOP_STATE, _MERGE, _LOOP_STATE, _OUTCOME],
            id="source-kept",
        ),
        pytest.param(
            a_source, "submit", WORSE, [_LOOP_STATE, _OUTCOME, _LOOP_STATE], id="source-refused"
        ),
    ],
)
def test_a_candidate_with_failed_floors_ends_as_before_commit_for_commit_while_the_switch_is_off(
    vault: Path, makes: Makes, judges: str, scalar: float, operations: list[str]
) -> None:
    """The gate's own commits, by operation, as they were before the floors existed. A commit
    of an operation that did not exist then (a verdict's record) is set aside."""
    candidate = makes(vault, TWO_FAULTS)
    frozen_baseline()
    before = head(vault)

    with evaluations(vault, scalar) as asked:
        gate_only_run(vault) if judges == "pass" else submit(candidate.named)

    made = operations_since(vault, before)
    assert [op for op in made if op in {_LOOP_STATE, _MERGE, _OUTCOME}] == operations
    assert asked.commits == [candidate.tip]
    assert is_merged(vault, candidate.tip) == (scalar == NOT_WORSE)


def operations_since(vault: Path, before: str) -> list[str | None]:
    line = run_git(vault, "rev-list", "--reverse", "--first-parent", f"{before}..HEAD").split()
    return [dict(principal_trailers(vault, sha)).get("Knotica-Operation") for sha in line]


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
@pytest.mark.parametrize(
    ("scalar", "state", "reason"),
    [
        pytest.param(NOT_WORSE, MERGED, None, id="merged"),
        pytest.param(WORSE, REFUSED, WORSE_THAN_BASELINE, id="refused"),
    ],
)
def test_with_the_switch_off_the_record_says_what_failed_and_what_became_of_the_candidate(
    vault: Path, makes: Makes, judges: Judges, scalar: float, state: str, reason: str | None
) -> None:
    candidate = makes(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, scalar) as asked:
        judges(candidate)

    found = the_record_of(candidate)
    assert (found.verdict.failed_floors, found.switch) == (TWO_FAILED, OFF)
    assert (found.fate.state, found.fate.reason) == (state, reason)
    assert asked.times(candidate.tip) == 1


def test_with_the_switch_off_the_pass_names_the_failed_floors_beside_its_result(
    vault: Path,
) -> None:
    a_work(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE):
        shown = shown_by_the_pass(loop_run())

    assert (shown.result, set(shown.failed)) == (MERGED, TWO_FAILED)


# --- the switch on: a failed floor refuses --------------------------------------------------------


def test_with_the_switch_on_work_that_fails_a_floor_is_refused_with_no_evaluation_and_kept(
    vault: Path,
) -> None:
    candidate = work_candidate(vault, "the-item", adds_prose(SHARED), TWO_FAULTS)
    frozen_baseline()
    switched(ON)
    arena = arena_state(vault)

    with evaluations(vault, NOT_WORSE) as asked:
        shown = shown_by_the_pass(loop_run())

    assert asked.times(candidate.tip) == 0
    assert (shown.result, shown.reason, set(shown.failed)) == (REFUSED, FLOORS_FAILED, TWO_FAILED)
    assert len(candidate.commits) == 2
    assert list(kept_under(vault, "work/refused/").values()) == [candidate.tip]
    assert [line.work_item for line in in_flight(begin()).refused] == ["the-item"]
    assert arena_state(vault) == arena


def test_with_the_switch_on_a_source_that_fails_a_floor_is_refused_with_no_evaluation_and_kept(
    vault: Path,
) -> None:
    candidate = a_source(vault, TWO_FAULTS)
    frozen_baseline()
    switched(ON)
    arena = arena_state(vault)

    with evaluations(vault, NOT_WORSE) as asked:
        shown = shown_by_the_source_units(submit(candidate.named))

    assert asked.commits == []
    assert (shown.result, shown.reason, set(shown.failed)) == (REFUSED, FLOORS_FAILED, TWO_FAILED)
    (kept,) = kept_under(vault, "loop/x/")
    assert set(candidate.commits) <= set(run_git(vault, "rev-list", kept).split())
    assert suggestion_as_read(candidate.named)["status"] == "approved"
    assert "refused_rework" in signal_kinds()
    assert arena_state(vault) == arena


@pytest.mark.parametrize(
    ("edit", "outcome"),
    [
        pytest.param(IN_ANOTHER_SOURCE, LOOK, id="look"),
        pytest.param(SOUND, PASSED, id="passed"),
        pytest.param(nothing, NOT_APPLICABLE, id="not-applicable"),
    ],
)
def test_with_the_switch_on_every_verdict_but_failed_goes_on_to_the_evaluation(
    vault: Path, edit: Edit, outcome: str
) -> None:
    candidate = a_work(vault, edit)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE) as asked:
        loop_run()

    found = the_record_of(candidate)
    assert (found.verdict.outcome, found.fate.state) == (outcome, MERGED)
    assert asked.times(candidate.tip) == 1


# --- a stored refusal of a source -----------------------------------------------------------------


@pytest.fixture
def refused_by_a_floor(vault: Path) -> Candidate:
    """A source candidate that drops the last citation of a stored source, refused for it."""
    candidate = a_source(vault, DROPS_THE_LAST_CITATION)
    frozen_baseline()
    switched(ON)
    with evaluations(vault, NOT_WORSE):
        submit(candidate.named)
    return candidate


def test_a_source_refused_by_a_floor_and_submitted_again_unchanged_gets_the_stored_refusal(
    vault: Path, refused_by_a_floor: Candidate
) -> None:
    (first,) = rows()

    with evaluations(vault, NOT_WORSE) as asked:
        shown = shown_by_the_source_units(submit(refused_by_a_floor.named))

    assert (shown.result, shown.verdict_id) == (REFUSED, first.verdict_id)
    assert (asked.commits, len(rows())) == ([], 1)


@pytest.mark.parametrize(
    ("changes", "preserved"),
    [
        pytest.param(lambda _vault: switched(OFF), FAILED, id="the-switch-turned-off"),
        pytest.param(lambda vault: trial(vault), PASSED, id="a-trial-that-clears-it"),
    ],
)
def test_a_source_refused_by_a_floor_is_judged_afresh_once_what_decided_it_has_changed(
    vault: Path,
    refused_by_a_floor: Candidate,
    changes: Callable[[Path], object],
    preserved: str,
) -> None:
    changes(vault)
    reopen(refused_by_a_floor.named)

    with evaluations(vault, NOT_WORSE) as asked:
        shown = shown_by_the_source_units(submit(refused_by_a_floor.named))

    newest = record(rows()[0].verdict_id)
    assert (shown.result, len(asked.commits)) == (MERGED, 1)
    assert newest.verdict.outcomes[PRESERVATION] == preserved
