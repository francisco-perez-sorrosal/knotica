"""Acceptance: a verdict's record is kept for good, and no candidate can write its own.

The gate keeps one record of each verdict on the default branch, which says what was judged,
against what, by which rules, under which switch, what each floor found and what became of the
candidate. No merge may bring in, change or remove a record or a switch, and no read of the
wiki's knowledge ever sees one.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from drivers.entry_points import BASELINE_SCALAR, McpClient, _data
from drivers.floors_answers import FLOORS, QUOTATIONS, TRACEABILITY
from drivers.floors_gate import (
    Candidate,
    evaluations,
    gate_only_run,
    is_merged,
    kept_under,
    loop_run,
    source_candidate,
    submit,
    work_candidate,
)
from drivers.floors_shown import (
    MERGE_GUARDED,
    OFF,
    ON,
    REFUSED,
    WORSE_THAN_BASELINE,
    a_state_no_build_knows,
    changed_candidate,
    record,
    rows,
    switch_path,
    switched,
    the_record_of,
    topic_status,
    verdict_record_path,
)
from drivers.floors_world import (
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_claim,
    adds_prose,
    deletes,
    lint_pages,
    page_path,
    quotes,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_protocol import NOT_WORSE, WORSE, frozen_baseline
from drivers.session_world import TOPIC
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

TWO_FAULTS = together(
    adds_claim("Nobody ever measured the quagga herd."),
    quotes('"The agent kept 24 notes in its store"'),
)
NEW_SOURCE = writes(source_path("wang2024flow"), stored_source("wang2024flow", "# Flow\n\nA.\n"))


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


# --- what a record holds --------------------------------------------------------------------------


def test_a_record_holds_what_was_judged_against_what_and_by_whom(vault: Path) -> None:
    fork = run_git(vault, "rev-parse", "HEAD").strip()
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)
    frozen_baseline()
    tip_then = run_git(vault, "rev-parse", "HEAD").strip()

    with evaluations(vault, WORSE):
        gate_only_run(vault)

    found = the_record_of(candidate)
    verdict = found.verdict
    assert (verdict.commit, verdict.base) == (candidate.tip, fork)
    assert (found.kind, found.branch, found.named) == ("work", candidate.branch, "the-item")
    assert tip_then in run_git(vault, "rev-list", found.default_tip).split()
    assert TOPIC in verdict.verdict_id and candidate.tip[:7] in verdict.verdict_id
    assert (verdict.rules_version != "", verdict.threshold) == (True, pytest.approx(0.2))
    assert (found.switch, found.principal[0]) == (OFF, "human")
    assert datetime.fromisoformat(found.at).tzinfo is not None


def test_a_record_holds_every_finding_the_sizes_and_what_became_of_the_candidate(
    vault: Path,
) -> None:
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, WORSE):
        gate_only_run(vault)

    found = the_record_of(candidate)
    assert set(found.verdict.floors) == set(FLOORS)
    assert "quagga herd" in found.verdict.floors[TRACEABILITY].words
    assert "24 notes" in found.verdict.floors[QUOTATIONS].words
    assert set(found.verdict.page_sizes) == {page_path(SLOW)}
    fate = found.fate
    assert (fate.state, fate.reason) == (REFUSED, WORSE_THAN_BASELINE)
    assert (fate.reading, fate.baseline) == (WORSE, BASELINE_SCALAR)
    assert kept_under(vault, "work/refused/") == {fate.kept_at: candidate.tip}


def test_a_record_of_a_source_names_its_suggestion(vault: Path) -> None:
    candidate = source_candidate(vault, NEW_SOURCE, TWO_FAULTS)
    frozen_baseline()

    with evaluations(vault, WORSE):
        submit(candidate.named)

    found = the_record_of(candidate)
    assert (found.kind, found.named) == ("source", candidate.named)


# --- how long a record is kept --------------------------------------------------------------------


@pytest.mark.slow
def test_a_record_is_still_readable_after_its_branch_is_gone_and_after_six_later_refusals(
    vault: Path,
) -> None:
    source = source_candidate(vault, NEW_SOURCE, TWO_FAULTS)
    frozen_baseline()
    switched(ON)
    with evaluations(vault, NOT_WORSE):
        submit(source.named)
        first = the_record_of(source)
        (kept,) = kept_under(vault, "loop/x/")
        run_git(vault, "branch", "-q", "-D", kept)
        for n in range(6):
            work_candidate(vault, f"later-{n}", adds_claim(f"Row {n} was never measured."))
            gate_only_run(vault)

    assert len(rows()) == 7
    assert record(first.verdict.verdict_id) == first


# --- no merge brings one in -----------------------------------------------------------------------


def _forged_record(_judged: str) -> Edit:
    return writes(verdict_record_path(f"{TOPIC}.forged"), "{}\n")


def _changed_record(judged: str) -> Edit:
    return writes(verdict_record_path(judged), "{}\n")


def _removed_record(judged: str) -> Edit:
    return deletes(verdict_record_path(judged))


def _forged_switch(_judged: str) -> Edit:
    return writes(switch_path(), a_state_no_build_knows())


@pytest.mark.parametrize(
    "brings", [_forged_record, _changed_record, _removed_record, _forged_switch]
)
def test_no_merge_adds_changes_or_removes_a_verdict_record_or_a_switch(
    vault: Path, brings: object
) -> None:
    earlier = work_candidate(vault, "earlier", adds_prose(SHARED))
    frozen_baseline()
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)
        judged = the_record_of(earlier)
        published = work_candidate(vault, "the-item", adds_claim(f"Read again ({RIVERA})."))
        edit = brings(judged.verdict.verdict_id)  # type: ignore[operator]
        candidate = changed_candidate(vault, published, [edit])
        gate_only_run(vault)

    found = the_record_of(candidate)
    assert (found.fate.state, found.fate.reason) == (REFUSED, MERGE_GUARDED)
    assert not is_merged(vault, candidate.tip)
    assert record(judged.verdict.verdict_id) == judged


# --- bookkeeping, not knowledge -------------------------------------------------------------------


@pytest.fixture
def refused_with_the_switch_on(vault: Path) -> Candidate:
    """Work a floor refused, on a topic whose default branch was observed before."""
    frozen_baseline()
    switched(ON)
    with evaluations(vault, NOT_WORSE):
        loop_run()
        candidate = work_candidate(vault, "the-item", TWO_FAULTS)
        gate_only_run(vault)
    assert len(rows()) == 1
    return candidate


def test_writing_a_verdict_starts_no_observation_of_the_default_branch(
    vault: Path, refused_with_the_switch_on: Candidate
) -> None:
    with evaluations(vault, NOT_WORSE) as asked:
        loop_run()

    assert asked.commits == []


def test_no_search_and_no_lint_count_sees_a_record(
    vault: Path, refused_with_the_switch_on: Candidate
) -> None:
    found = McpClient().call("search", {"query": "quagga herd"})

    assert not found.is_error, found.payload
    assert (_data(found.payload)["results"], lint_pages()) == ([], [])


def pages_counted() -> int:
    (row,) = topic_status()["topics"]
    return int(row["pages"])


def test_no_page_count_sees_a_record(vault: Path) -> None:
    frozen_baseline()
    before = pages_counted()
    work_candidate(vault, "the-item", TWO_FAULTS)
    switched(ON)

    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)

    assert (len(rows()), pages_counted()) == (1, before)
