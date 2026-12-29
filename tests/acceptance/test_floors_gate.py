"""Acceptance: the gate judges a content candidate's floors before it asks for an evaluation.

It judges what the merge would leave on the default branch, against that branch as it stands.

Published work and a source candidate each get a verdict record on the default branch before
anything is billed. With the floors' switch off a failed floor only reports, and the candidate is
merged or refused as it always was; with the switch on it refuses the candidate, keeps every
commit of it and asks for no evaluation. A prompt candidate gets no floors at all.

Every evaluation here is a stand-in that calls no model and counts how often it is asked.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

import pytest

from drivers.candidate_endings import a_pass, with_no_shared_history
from drivers.floors_answers import (
    FAILED,
    LOOK,
    NOT_APPLICABLE,
    PASSED,
    PRESERVATION,
    QUOTATIONS,
    STRUCTURE,
    TRACEABILITY,
    Verdict,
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
    EVALUATION_FAILED,
    FLOORS_FAILED,
    MERGE_CONFLICTED,
    MERGE_GUARDED,
    MERGED,
    OFF,
    ON,
    REFUSED,
    WAITING,
    WORSE_THAN_BASELINE,
    a_floor_that_raises,
    changed_candidate,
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
    OKAFOR,
    PLAIN,
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    deletes,
    head,
    page_path,
    page_text,
    plant,
    quotes,
    replaces,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_protocol import NOT_WORSE, WORSE, begin, frozen_baseline, in_flight
from drivers.session_world import TOPIC, signal_kinds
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
IN_THE_WAY = adds_claim(f"The wiki says this of slow writing ({RIVERA}).")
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
    assert (found.verdict.failed_floors, found.fate.reason) == (TWO_FAILED, EVALUATION_FAILED)


def test_the_verdict_of_a_source_is_still_there_when_its_evaluation_fails(vault: Path) -> None:
    candidate = a_source(vault, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, failing_on=candidate.tip) as asked:
        with pytest.raises(AssertionError, match="without producing a verdict"):
            submit(candidate.named)  # answers an error, as it did before the floors

    found = the_record_of(candidate)
    assert asked.times(candidate.tip) == 1
    assert (found.verdict.failed_floors, found.fate.reason) == (TWO_FAILED, EVALUATION_FAILED)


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


def verdict_of(candidate: Candidate, vault: Path) -> Verdict:
    """The verdict of the pass that takes ``candidate`` up, on a topic with no baseline."""
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)
    return the_record_of(candidate).verdict


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
def test_a_candidate_that_cites_what_the_wiki_gained_after_it_forked_passes(
    vault: Path, makes: Makes, judges: Judges
) -> None:
    cites_and_links = together(
        adds_claim("The ebb is steady (ebbe2024tide)."), adds_passage("See [[ebb-notes]].")
    )
    candidate = makes(vault, cites_and_links)
    gained = page_text("ebb-notes", sources=["ebbe2024tide"], summary="Of the ebb alone.")
    plant(
        vault,
        together(
            writes(source_path("ebbe2024tide"), stored_source("ebbe2024tide", "# Ebb\n\nA.\n")),
            writes(page_path("ebb-notes"), gained),
        ),
    )
    frozen_baseline()

    with evaluations(vault, NOT_WORSE):
        judges(candidate)

    outcomes = the_record_of(candidate).verdict.outcomes
    assert (outcomes[TRACEABILITY], outcomes[STRUCTURE]) == (PASSED, PASSED)


def test_a_candidate_is_not_blamed_for_a_fault_the_default_branch_gained(vault: Path) -> None:
    candidate = a_work(vault, SOUND)
    dead_link = adds_passage("See [[no-such-page]].", SHARED)
    plant(vault, together(dead_link, adds_claim("Nobody ever measured this at all.", SHARED)))

    judged = verdict_of(candidate, vault)

    assert (judged.outcome, judged.failed_floors) == (PASSED, set())
    assert "no-such-page" not in judged.floors[STRUCTURE].words
    assert "Nobody ever measured this" not in judged.floors[TRACEABILITY].words


SECOND_CITATION = f"- Auditors asked for the dropped rows ({OKAFOR}).\n"


@pytest.mark.parametrize(
    ("the_candidate", "the_wiki", "floor"),
    [
        pytest.param(
            replaces(page_path(SHARED), SECOND_CITATION, ""),
            DROPS_THE_LAST_CITATION,
            PRESERVATION,
            id="each-drops-one-of-the-last-two-citations",
        ),
        pytest.param(
            adds_passage(f"See [[{PLAIN}]] too.", SHARED),
            deletes(page_path(PLAIN)),
            STRUCTURE,
            id="one-links-the-page-the-other-removes",
        ),
    ],
)
def test_two_changes_that_are_unsound_only_together_fail(
    vault: Path, the_candidate: Edit, the_wiki: Edit, floor: str
) -> None:
    plant(vault, adds_claim(SECOND_CITATION.strip("- \n"), SHARED))
    candidate = a_work(vault, the_candidate)
    plant(vault, the_wiki)

    assert verdict_of(candidate, vault).failed_floors == {floor}


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
def test_a_conflicting_candidate_reads_look_and_is_never_refused_by_a_floor(
    vault: Path, makes: Makes, judges: Judges
) -> None:
    candidate = makes(vault, TWO_FAULTS)
    plant(vault, IN_THE_WAY)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE):
        judges(candidate)

    found = the_record_of(candidate)
    assert (found.verdict.outcome, set(found.verdict.outcomes.values())) == (LOOK, {LOOK})
    assert all(page_path(SLOW) in floor.words for floor in found.verdict.floors.values())
    assert (found.fate.state, found.fate.reason) == (REFUSED, MERGE_CONFLICTED)


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
def test_a_candidate_with_no_shared_history_reads_look_and_ends_as_a_conflict(
    vault: Path, makes: Makes, judges: Judges
) -> None:
    candidate = with_no_shared_history(vault, makes(vault, TWO_FAULTS))
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE):
        judges(candidate)

    found = the_record_of(candidate)
    assert set(found.verdict.outcomes.values()) == {LOOK}
    assert all("history" in floor.words for floor in found.verdict.floors.values())
    assert (found.fate.state, found.fate.reason) == (REFUSED, MERGE_CONFLICTED)


def as_it_is(_vault: Path, candidate: Candidate) -> Candidate:
    return candidate


def in_the_way(vault: Path, candidate: Candidate) -> Candidate:
    plant(vault, IN_THE_WAY)
    return candidate


def changes_the_loops_state(vault: Path, candidate: Candidate) -> Candidate:
    edit = writes(f"{TOPIC}/.knotica/loop-state.json", "{}\n")
    return changed_candidate(vault, candidate, [edit])


@pytest.mark.xfail(
    raises=(AssertionError, UnboundDriverError),
    strict=False,
    reason="today it is evaluated once before it is found not to merge, and no switch exists",
)
@pytest.mark.parametrize("turned", [lambda: None, lambda: switched(ON)], ids=["off", "on"])
@pytest.mark.parametrize(
    ("spoiled", "reason"),
    [
        pytest.param(in_the_way, MERGE_CONFLICTED, id="conflict"),
        pytest.param(with_no_shared_history, MERGE_CONFLICTED, id="no-shared-history"),
        pytest.param(changes_the_loops_state, MERGE_GUARDED, id="guard"),
    ],
)
def test_a_candidate_known_not_to_merge_is_refused_with_no_evaluation(
    vault: Path,
    spoiled: Callable[[Path, Candidate], Candidate],
    reason: str,
    turned: Callable[[], None],
) -> None:
    candidate = spoiled(vault, a_work(vault, SOUND))
    frozen_baseline()
    turned()

    with evaluations(vault, NOT_WORSE) as asked:
        a_pass(vault)

    assert asked.commits == []
    assert list(kept_under(vault, "work/refused/").values()) == [candidate.tip]
    fate = the_record_of(candidate).fate
    assert (fate.state, fate.reason, fate.reading) == (REFUSED, reason, None)


# --- a candidate the default branch already holds -------------------------------------------------


def merged_by_hand(vault: Path, candidate: Candidate) -> None:
    run_git(vault, "merge", "-q", "--no-ff", "-m", "merged by hand", candidate.branch)


def test_a_candidate_the_default_branch_already_holds_is_never_refused_by_a_floor(
    vault: Path,
) -> None:
    candidate = a_work(vault, TWO_FAULTS)
    merged_by_hand(vault, candidate)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)

    found = the_record_of(candidate)
    assert (found.verdict.outcome, found.fate.state) == (NOT_APPLICABLE, MERGED)
    assert kept_under(vault, "work/refused/") == {}


def test_a_verdict_given_before_a_person_merged_the_candidate_stands_and_takes_the_ending(
    vault: Path,
) -> None:
    candidate = a_work(vault, TWO_FAULTS)
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)
        merged_by_hand(vault, candidate)
        frozen_baseline()
        switched(ON)

        gate_only_run(vault)

    found = the_record_of(candidate)
    assert (found.verdict.failed_floors, found.fate.state) == (TWO_FAILED, MERGED)


# --- what judging leaves behind -------------------------------------------------------------------


def traces(vault: Path, scratch: Path) -> tuple[list[str], str, str, list[str]]:
    """The commits that names other than the default branch's hold, what is not committed, the
    vault's work trees, and what stands in the temporary folder."""
    default = run_git(vault, "symbolic-ref", "HEAD").strip()
    refs = run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
    held = sorted(line.split()[1] for line in refs if line.split()[0] != default)
    trees = run_git(vault, "worktree", "list").count("\n")
    unsaved = run_git(vault, "status", "--porcelain")
    return held, unsaved, f"{trees} work trees", sorted(p.name for p in scratch.iterdir())


@pytest.mark.parametrize(
    ("spoiled", "while_judged"),
    [
        pytest.param(as_it_is, nullcontext, id="judged"),
        pytest.param(as_it_is, lambda: a_floor_that_raises(QUOTATIONS), id="a-floor-fails"),
        pytest.param(in_the_way, nullcontext, id="the-trial-merge-fails"),
    ],
)
def test_judging_leaves_the_vault_and_the_temp_folder_as_they_were(
    vault: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    spoiled: Callable[[Path, Candidate], Candidate],
    while_judged: Callable[[], AbstractContextManager[None]],
) -> None:
    spoiled(vault, a_work(vault, SOUND))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    before = traces(vault, scratch)

    with evaluations(vault, NOT_WORSE) as asked, while_judged():
        gate_only_run(vault)

    assert (len(rows()), asked.commits) == (1, []), "one candidate was judged and none evaluated"
    assert traces(vault, scratch) == before


# --- the merge, a prompt candidate, a fault, a scheduled pass -------------------------------------


@pytest.mark.parametrize(("makes", "judges"), BOTH_KINDS)
@pytest.mark.parametrize("edit", [SOUND, TWO_FAULTS, DROPS_THE_LAST_CITATION, IN_ANOTHER_SOURCE])
def test_a_candidate_and_the_merge_that_brought_it_in_get_the_same_outcome_of_each_floor(
    vault: Path, edit: Edit, makes: Makes, judges: Judges
) -> None:
    candidate = makes(vault, edit)
    frozen_baseline()
    with evaluations(vault, NOT_WORSE):
        judges(candidate)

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
    """The gate's own commits, by operation, as the gate made them before any floor stood in
    it and once every evaluation that ended gave its candidate an ending. A commit of an
    operation that did not exist then (a verdict's record) is set aside."""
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


def the_wiki_cites_the_source_again(vault: Path) -> None:
    plant(vault, adds_claim(f"Auditors asked for the dropped rows ({OKAFOR}).", SHARED))


@pytest.mark.parametrize("first", [reopen, lambda _suggestion: None], ids=["reopened", "directly"])
@pytest.mark.parametrize(
    ("changes", "preserved"),
    [
        pytest.param(lambda _vault: switched(OFF), FAILED, id="the-switch-turned-off"),
        pytest.param(lambda vault: trial(vault), PASSED, id="a-trial-that-clears-it"),
        pytest.param(the_wiki_cites_the_source_again, PASSED, id="the-wiki-gained-what-it-lacked"),
    ],
)
def test_a_source_refused_by_a_floor_is_judged_afresh_once_what_decided_it_has_changed(
    vault: Path,
    refused_by_a_floor: Candidate,
    changes: Callable[[Path], object],
    preserved: str,
    first: Callable[[str], object],
) -> None:
    changes(vault)
    first(refused_by_a_floor.named)

    with evaluations(vault, NOT_WORSE) as asked:
        shown = shown_by_the_source_units(submit(refused_by_a_floor.named))

    newest = record(rows()[0].verdict_id)
    assert (shown.result, len(asked.commits)) == (MERGED, 1)
    assert newest.verdict.outcomes[PRESERVATION] == preserved
