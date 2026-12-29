"""Acceptance: the floors are judged again just before the merge when what decided them changed.

An evaluation takes minutes, and the wiki or the switch may change meanwhile. A candidate that is
not worse than the baseline is then judged again as things stand: the second verdict adds a
record, takes the ending, and with the switch on refuses what it fails. What the loop itself
writes never counts as a change, and a candidate that only waits is not judged again.

Every evaluation here is a stand-in that calls no model and counts how often it is asked.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from drivers import UnboundDriverError
from drivers.entry_points import BASELINE_SCALAR
from drivers.floors_answers import PASSED, STRUCTURE, TRACEABILITY
from drivers.floors_gate import (
    Candidate,
    evaluations,
    gate_only_run,
    is_merged,
    kept_under,
    loop_run,
    source_candidate,
    submit,
    suggestion_as_read,
    work_candidate,
)
from drivers.floors_shown import (
    FLOORS_FAILED,
    MERGED,
    OFF,
    ON,
    REFUSED,
    WAITING,
    records_of,
    shown_by_the_source_units,
    switched,
    the_record_of,
)
from drivers.floors_world import (
    PLAIN,
    SHARED,
    adds_claim,
    adds_passage,
    adds_prose,
    deletes,
    page_path,
    plant,
    sound_vault,
    source_path,
    stored_source,
    writes,
)
from drivers.session_protocol import NOT_WORSE, frozen_baseline
from drivers.session_world import TOPIC
from drivers.unattended import switched as loop_switched

# Part two of the floors is not built yet, so the drivers these scenarios reach are unbound.
# Until the step that binds them, a scenario here may fail for that one cause and no other:
# any other failure is still a failure. The marker is removed by the step that binds the drivers.
pytestmark = pytest.mark.xfail(
    raises=UnboundDriverError,
    strict=False,
    reason="waits for part two of the floors, which binds this scenario's driver",
)

LINKS_A_PAGE = adds_passage(f"See [[{PLAIN}]] too.", SHARED)
UNCITED = adds_claim("Nobody ever measured this at all.")
NEW_SOURCE = writes(source_path("wang2024flow"), stored_source("wang2024flow", "# Flow\n\nA.\n"))


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def work_that_links_a_page(vault: Path) -> Candidate:
    return work_candidate(vault, "the-item", LINKS_A_PAGE)


def a_source_that_links_a_page(vault: Path) -> Candidate:
    return source_candidate(vault, NEW_SOURCE, LINKS_A_PAGE)


BOTH_KINDS = pytest.mark.parametrize(
    ("makes", "judges"),
    [
        pytest.param(work_that_links_a_page, lambda _candidate: loop_run(), id="work"),
        pytest.param(a_source_that_links_a_page, lambda c: submit(c.named), id="source"),
    ],
)


def the_wiki_removes_that_page(vault: Path) -> Callable[[], str]:
    return lambda: plant(vault, deletes(page_path(PLAIN)))


# --- the wiki or the switch changes during the evaluation -----------------------------------------


@BOTH_KINDS
def test_a_wiki_that_changes_during_the_evaluation_is_judged_again_before_the_merge(
    vault: Path,
    makes: Callable[[Path], Candidate],
    judges: Callable[[Candidate], object],
) -> None:
    candidate = makes(vault)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE, meanwhile=the_wiki_removes_that_page(vault)):
        judges(candidate)

    second, first = records_of(candidate)
    assert (first.verdict.outcomes[STRUCTURE], first.fate.state) == (PASSED, WAITING)
    assert second.verdict.failed_floors == {STRUCTURE}
    assert (second.fate.state, second.fate.reason) == (REFUSED, FLOORS_FAILED)
    assert not is_merged(vault, candidate.tip)


def test_a_refusal_after_the_evaluation_keeps_the_reading_and_reads_billed(vault: Path) -> None:
    candidate = work_that_links_a_page(vault)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE, meanwhile=the_wiki_removes_that_page(vault)) as asked:
        answered = loop_run()

    fate = records_of(candidate)[0].fate
    assert (fate.reading, fate.baseline) == (NOT_WORSE, BASELINE_SCALAR)
    assert (asked.times(candidate.tip), answered["billed"]) == (1, True)
    assert kept_under(vault, "work/refused/") == {fate.kept_at: candidate.tip}


def test_the_author_of_a_source_refused_after_its_evaluation_reads_the_reading_and_why(
    vault: Path,
) -> None:
    candidate = a_source_that_links_a_page(vault)
    frozen_baseline()
    switched(ON)

    with evaluations(vault, NOT_WORSE, meanwhile=the_wiki_removes_that_page(vault)):
        shown = shown_by_the_source_units(submit(candidate.named))

    assert (shown.result, shown.reason) == (REFUSED, FLOORS_FAILED)
    assert shown.reading == NOT_WORSE
    assert "wiki" in suggestion_as_read(candidate.named)["gate_outcome"]["reason"]


@BOTH_KINDS
def test_with_the_switch_off_a_second_failed_verdict_still_merges(
    vault: Path,
    makes: Callable[[Path], Candidate],
    judges: Callable[[Candidate], object],
) -> None:
    candidate = makes(vault)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, meanwhile=the_wiki_removes_that_page(vault)):
        judges(candidate)

    second, first = records_of(candidate)
    assert is_merged(vault, candidate.tip)
    assert (second.verdict.failed_floors, second.fate.state) == ({STRUCTURE}, MERGED)
    assert (first.verdict.failed_floors, first.fate.state) == (set(), WAITING)


def test_a_switch_turned_on_during_the_evaluation_refuses_a_failed_candidate(vault: Path) -> None:
    candidate = work_candidate(vault, "the-item", UNCITED)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, meanwhile=lambda: switched(ON)) as asked:
        loop_run()

    second, first = records_of(candidate)
    assert (first.switch, second.switch) == (OFF, ON)
    assert (second.verdict.failed_floors, second.fate.reason) == ({TRACEABILITY}, FLOORS_FAILED)
    assert (asked.times(candidate.tip), second.fate.reading) == (1, NOT_WORSE)
    assert not is_merged(vault, candidate.tip)


# --- what is no change ----------------------------------------------------------------------------


def test_the_loops_own_commits_make_no_second_record(vault: Path) -> None:
    candidate = work_that_links_a_page(vault)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, meanwhile=lambda: loop_switched(TOPIC, "on")):
        loop_run()

    assert the_record_of(candidate).fate.state == MERGED


def test_a_change_of_the_wiki_alone_does_not_judge_a_waiting_candidate_again(vault: Path) -> None:
    candidate = work_that_links_a_page(vault)

    with evaluations(vault, NOT_WORSE) as asked:
        gate_only_run(vault)
        plant(vault, adds_prose(PLAIN))
        gate_only_run(vault)
        while_it_waited = len(records_of(candidate))
        frozen_baseline()
        gate_only_run(vault)

    second, first = records_of(candidate)
    assert while_it_waited == 1
    assert (first.fate.state, second.fate.state) == (WAITING, MERGED)
    assert asked.commits == [candidate.tip]
