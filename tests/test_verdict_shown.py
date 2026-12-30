"""The floors' verdict as an answer shows it, and the source units that show it.

An answer names each failed floor with its first findings and leaves the rest to the record. A
source's outcome is stamped with no verdict, so the one behind it is found among the records; it
only adds to an answer, which is given without it when the records cannot be read.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_source_submission_endings import (
    NOT_WORSE,
    WORSE,
    Evaluate,
    _call,
    _commit,
    _submitted,
    _written_source,
    evaluate_with,
    vault,
)

from knotica.core import verdict_shown
from knotica.core.floors import judge
from knotica.core.floors.recorded import (
    ComparedRefusal,
    Fate,
    MergedFate,
    SourceSubject,
    Subject,
    UncomparedRefusal,
    VerdictRecord,
    WaitingFate,
    WorkSubject,
    new_record,
    read_verdicts,
    verdict_record_path,
)
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome, Sizes, Verdict
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.verdict_shown import outcome_shown, shown, verdict_behind

__all__ = ["evaluate_with", "vault"]

SOURCE = SourceSubject(kind="source", suggestion_id="sug-1")
WORSE_FATE = ComparedRefusal(
    state="refused", refusal_reason="worse", kept_at="loop/x/a", scalar=0.1, baseline_scalar=0.5
)


def _record(
    fate: Fate | None = None, subject: Subject = SOURCE, **results: FloorResult
) -> VerdictRecord:
    floors = {floor.value: results.get(floor.value, FloorResult(0)) for floor in Floor}
    verdict = Verdict(
        topic=TOPIC, commit="1" * 40, base="b" * 40, sizes=Sizes((), None, None), **floors
    )
    record = new_record(
        verdict,
        subject,
        branch=f"loop/c/{TOPIC}/source-1",
        wiki_digest="c" * 64,
        switch="off",
        build="0.8.0",
        judged_at=datetime(2026, 12, 30, tzinfo=UTC),
        judged_by=TEST_PRINCIPAL,
    )
    return record if fate is None else record.model_copy(update={"fate": fate})


def _failed(about: str, page: str | None = None) -> Finding:
    return Finding(Outcome.FAILED, page, about, "No source holds it.")


# --- the shape ------------------------------------------------------------------------------------


def test_a_failed_floor_shows_its_first_five_failures_and_counts_them_all() -> None:
    doubt = Finding(Outcome.DOUBTFUL, None, "a doubt", "Nobody can tell.")
    failures = tuple(_failed(f"claim {n}", f"{TOPIC}/a.md") for n in range(7))
    record = _record(
        quotations=FloorResult(1, (_failed("a quotation"),)),
        traceability=FloorResult(9, (doubt, *failures)),
    )

    answer = shown(record)

    assert answer is not None
    assert (answer["id"], answer["outcome"]) == (record.id, "failed")
    claims, quotations = answer["failures"]
    assert (claims["floor"], claims["total_count"]) == ("traceability", 7)
    assert claims["findings"] == [
        {"page": f"{TOPIC}/a.md", "about": f"claim {n}", "reason": "No source holds it."}
        for n in range(5)
    ]
    assert (quotations["floor"], quotations["total_count"]) == ("quotations", 1)
    assert quotations["findings"][0]["page"] is None


@pytest.mark.parametrize("length", [200, 201])
def test_what_a_finding_is_about_is_cut_to_two_hundred_characters(length: int) -> None:
    answer = shown(_record(structure=FloorResult(1, (_failed("x" * length),))))

    assert answer is not None
    about = answer["failures"][0]["findings"][0]["about"]
    assert about == ("x" * 200 if length == 200 else "x" * 199 + "…")


def test_a_verdict_with_no_failure_shows_none_and_no_verdict_is_nothing() -> None:
    answer = shown(_record(traceability=FloorResult(1)))

    assert answer is not None
    assert (answer["outcome"], answer["failures"]) == ("passed", [])
    assert shown(None) is None


# --- the verdict behind a stamped outcome ---------------------------------------------------------


def _stamped(**changed: Any) -> dict[str, Any]:
    return {"verdict": "refused", "refusal_reason": "worse", "scalar": 0.1, **changed}


def test_the_newest_verdict_that_ended_as_the_stamp_says_is_the_one_behind_it() -> None:
    newest, older = _record(WORSE_FATE), _record(WORSE_FATE, traceability=FloorResult(1))
    waiting = _record(WaitingFate(state="waiting"))

    assert verdict_behind(_stamped(), "sug-1", [waiting, newest, older]) is newest


@pytest.mark.parametrize(
    "other",
    [
        _record(WORSE_FATE, SourceSubject(kind="source", suggestion_id="sug-2")),
        _record(WORSE_FATE, WorkSubject(kind="work", work_item="sug-1")),
        _record(WORSE_FATE.model_copy(update={"scalar": 0.2})),
        _record(WORSE_FATE.model_copy(update={"refusal_reason": "merge_conflicted"})),
        _record(MergedFate(state="merged", scalar=0.1, baseline_scalar=0.1)),
        _record(
            UncomparedRefusal(
                state="refused", refusal_reason="evaluation_failed", kept_at="loop/x/a"
            )
        ),
        _record(WaitingFate(state="waiting")),
    ],
    ids=["source", "work", "reading", "reason", "merged", "not compared", "waiting"],
)
def test_a_verdict_that_ended_otherwise_is_not_behind_the_stamp(other: VerdictRecord) -> None:
    assert verdict_behind(_stamped(), "sug-1", [other]) is None


def test_an_outcome_stamped_before_the_floors_judged_says_so_with_nulls() -> None:
    before = {"verdict": "refused", "scalar": 0.1, "reason": "it read worse"}

    assert outcome_shown(before, "sug-1", []) == {
        **before,
        "refusal_reason": None,
        "floors_verdict": None,
    }
    assert outcome_shown(None, "sug-1", []) is None


# --- the source units -----------------------------------------------------------------------------


@pytest.fixture
def a_failed_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fails(_change: Any) -> FloorResult:
        return FloorResult(1, (_failed("a claim", f"{TOPIC}/a.md"),))

    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.TRACEABILITY, _fails)


def _kept(vault: Path) -> VerdictRecord:
    return read_verdicts(VaultVcs(vault), [TOPIC])[TOPIC].records[0]


def _listed(status: str) -> dict[str, Any]:
    answer = payload_of(
        call_tool(build_verb_server(), "suggestions_read", {"topic": TOPIC, "status": status})
    )
    (suggestion,) = answer["suggestions"]
    outcome: dict[str, Any] = suggestion["gate_outcome"]
    return outcome


@pytest.mark.usefixtures("a_failed_floor")
def test_a_refused_source_shows_its_verdict_wherever_its_outcome_is_answered(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(WORSE))

    submitted = _submitted(suggestion_id)

    expected = shown(_kept(vault))
    assert expected is not None and expected["failures"][0]["floor"] == "traceability"
    replayed = _submitted(suggestion_id)
    assert (submitted.get("cached"), replayed["cached"]) == (None, True)
    reopened = payload_of(_call("source_ingest_open", suggestion_id))["prior_gate_outcome"]
    for outcome in (submitted, replayed, reopened, _listed("approved")):
        assert outcome["floors_verdict"] == expected
        assert outcome["refusal_reason"] == "worse"


@pytest.mark.usefixtures("a_failed_floor")
def test_a_merged_source_shows_its_verdict_and_no_reason(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(NOT_WORSE))

    submitted = _submitted(suggestion_id)

    expected = shown(_kept(vault))
    assert expected is not None and expected["outcome"] == "failed"
    for outcome in (submitted, _listed("ingested")):
        assert (outcome["verdict"], outcome["refusal_reason"]) == ("merged", None)
        assert outcome["floors_verdict"] == expected


def _a_damaged_record(vault: Path, _monkeypatch: pytest.MonkeyPatch) -> None:
    _commit(vault, verdict_record_path(TOPIC, _kept(vault).id), "{ no record")


def _git_cannot_read_them(_vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _fails(*_args: object) -> None:
        raise GitError("git cannot list the tree")

    monkeypatch.setattr(verdict_shown, "read_verdicts", _fails)


@pytest.mark.parametrize("harm", [_a_damaged_record, _git_cannot_read_them])
def test_records_that_cannot_be_read_take_nothing_else_from_the_answer(
    vault: Path,
    evaluate_with: Callable[[Evaluate], None],
    monkeypatch: pytest.MonkeyPatch,
    harm: Callable[[Path, pytest.MonkeyPatch], None],
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(WORSE))
    _submitted(suggestion_id)
    before = _listed("approved")

    harm(vault, monkeypatch)

    assert _listed("approved") == {**before, "floors_verdict": None}
    assert run_git(vault, "status", "--porcelain") == ""
