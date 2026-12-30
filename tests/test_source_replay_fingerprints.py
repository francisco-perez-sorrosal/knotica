"""A source a floor refused: the stored refusal, and which kept sources the prune counts.

A refusal by the floors follows from the source and from what its verdict was decided from: the
wiki, the rules and the switch. It is stamped with those two values, and a submission gets it back
only while both are what they were. The other endings are stamped with neither, so a new submission
runs the gate.

A source whose evaluation failed says nothing about the source, so its kept name does not count
towards the newest ones kept and is never pruned while that is its reason.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import VaultVcs, gapfill
from support.dispatch import payload_of
from support.source_candidate import (
    candidate_source,
    gap_record,
    publish_source_candidate,
    seed_suggestions,
)
from support.vault import run_git
from test_content_gate_floors import _records, _turn
from test_source_endings import (
    BASELINE,
    WORSE,
    _counted,
    _failing,
    _gate_outcome,
    _runner,
    _suggestion,
)
from test_source_submission_endings import (
    NOT_WORSE,
    PAGE,
    SOURCE,
    Evaluate,
    _call,
    _commit,
    _copy_of,
    _refused_to_answer,
    _submitted,
    _written_source,
    approved_suggestion,
    evaluate_with,
    vault,
)
from test_source_submission_preview import (
    _as_it_is_kept,
    _its_record_is_damaged,
    _opened_again,
    _reworked,
    _switched_off,
    _the_wiki_gained_a_page,
    refused,
)

from knotica.core import gate_inputs
from knotica.core.source_quarantine import KeptSource, prune_quarantine_branches
from knotica.core.trial_merge import wiki_digest
from knotica.store import LocalFSStore

__all__ = ["evaluate_with", "refused", "vault"]


def _kept_name(suggestion_id: str) -> str:
    return f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"


def _kept_names(vault: Path) -> set[str]:
    return set(dict(VaultVcs(vault).list_branch_tips("loop/x/")))


def _not_to_be_asked(evaluate_with: Callable[[Evaluate], None]) -> list[str | None]:
    asked: list[str | None] = []
    evaluate_with(_counted(evaluating(NOT_WORSE), asked))
    return asked


# --- the stamp ------------------------------------------------------------------------------------


def test_a_refusal_by_a_floor_is_stamped_with_the_source_and_with_what_decided_it(
    vault: Path, refused: str
) -> None:
    stamped = _gate_outcome(vault, refused)["inputs"]

    assert set(stamped) == {"candidate_tree_sha", "floors_sha"}
    assert stamped["candidate_tree_sha"] == VaultVcs(vault).ref_sha(
        f"{_kept_name(refused)}^{{tree}}"
    )
    now = gate_inputs.capture_floor_inputs(VaultVcs(vault), TOPIC, _kept_name(refused))
    assert now is not None
    assert now.to_dict() == stamped


@pytest.mark.parametrize(
    "stamped",
    [None, {}, {"inputs": None}, {"inputs": {"candidate_tree_sha": "a"}}],
    ids=["no outcome", "unstamped", "null", "half"],
)
def test_a_stamp_that_does_not_hold_both_values_is_never_given_again(stamped: object) -> None:
    assert gate_inputs.floor_inputs_from_record(stamped) is None


def test_a_source_that_cannot_be_read_gives_no_values_to_compare(vault: Path) -> None:
    assert gate_inputs.capture_floor_inputs(VaultVcs(vault), TOPIC, "no-such-branch") is None


def test_an_ending_that_neither_a_floor_nor_a_reading_decided_is_stamped_with_nothing(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(_failing)

    _refused_to_answer(suggestion_id)

    assert "inputs" not in _gate_outcome(vault, suggestion_id)


# --- the replay -----------------------------------------------------------------------------------


@pytest.mark.parametrize("meanwhile", [_as_it_is_kept, _opened_again])
def test_the_same_source_on_the_same_wiki_gets_the_stored_refusal_and_nothing_is_written(
    vault: Path,
    refused: str,
    evaluate_with: Callable[[Evaluate], None],
    meanwhile: Callable[[Path, str], None],
) -> None:
    meanwhile(vault, refused)
    asked = _not_to_be_asked(evaluate_with)
    head = VaultVcs(vault).head_sha()

    answered = _submitted(refused)

    assert (answered["cached"], answered["verdict"]) == (True, "refused")
    assert answered["refusal_reason"] == "floors_failed"
    assert answered["cache_key"] == _gate_outcome(vault, refused)["inputs"]
    assert answered["floors_verdict"]["id"] == _records(vault)[0].id
    assert (asked, VaultVcs(vault).head_sha()) == ([], head)


def test_a_stored_refusal_is_given_again_without_a_record_that_cannot_be_read(
    vault: Path, refused: str
) -> None:
    _its_record_is_damaged(vault, refused)

    answered = _submitted(refused)

    assert (answered["cached"], answered["floors_verdict"]) == (True, None)


@pytest.mark.parametrize("meanwhile", [_reworked, _switched_off, _the_wiki_gained_a_page])
def test_the_gate_runs_again_once_the_source_or_what_decided_has_changed(
    vault: Path, refused: str, meanwhile: Callable[[Path, str], None]
) -> None:
    meanwhile(vault, refused)

    answered = _submitted(refused)

    assert "cached" not in answered


def test_the_gate_runs_again_once_the_rules_have_changed(
    vault: Path, refused: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("knotica.core.floors.verdict.RULES_VERSION", 99)

    answered = _submitted(refused)

    assert "cached" not in answered


def test_the_gate_runs_again_once_a_part_of_the_source_was_merged_and_taken_back(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    """The wiki reads as before, but another merge would land: only what is left of the source."""
    evaluate_with(evaluating(NOT_WORSE))
    _turn(vault, "on")
    suggestion_id = approved_suggestion(
        vault, LocalFSStore(vault), qa_id="golden-part", gap_id="gap-part"
    )
    _call("source_ingest_open", suggestion_id)
    session = _copy_of(vault, suggestion_id)
    _commit(session, PAGE, "# A submitted page\n\nthe source's words\n")
    part = run_git(session, "rev-parse", "HEAD").strip()
    _commit(session, SOURCE, "the source's full text\n")
    assert _submitted(suggestion_id)["refusal_reason"] == "floors_failed"
    vcs = VaultVcs(vault)
    before = wiki_digest(vcs, vcs.head_sha())
    run_git(vault, "merge", "-q", "--no-ff", "-m", "by hand", part)
    run_git(vault, "revert", "--no-edit", "-m", "1", "HEAD")
    assert wiki_digest(vcs, vcs.head_sha()) == before

    answered = _submitted(suggestion_id)

    assert "cached" not in answered


def test_a_refusal_after_the_evaluation_is_given_again_with_its_reading(
    vault: Path,
    evaluate_with: Callable[[Evaluate], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from knotica.core.floors import judge
    from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome

    failed = Finding(Outcome.FAILED, None, "a claim", "It is not sound.")
    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, lambda _: FloorResult(1))
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, lambda _: FloorResult(1, (failed,)))
    evaluate_with(evaluating(NOT_WORSE, during=lambda: _turn(vault, "on")))
    suggestion_id = _written_source(vault)
    first = _submitted(suggestion_id)
    asked = _not_to_be_asked(evaluate_with)

    again = _submitted(suggestion_id)

    assert (first["refusal_reason"], first["scalar"]) == ("floors_failed", NOT_WORSE)
    assert (again["cached"], again["scalar"], asked) == (True, NOT_WORSE, [])


def test_the_suggestions_read_shows_the_failed_floors_of_a_source_a_floor_refused(
    vault: Path, refused: str
) -> None:
    result = _call("suggestions_read", refused, status="approved")
    body: dict[str, Any] = payload_of(result)

    (suggestion,) = body["suggestions"]
    outcome = suggestion["gate_outcome"]
    assert outcome["refusal_reason"] == "floors_failed"
    assert outcome["floors_verdict"]["outcome"] == "failed"
    (failure,) = outcome["floors_verdict"]["failures"]
    assert (failure["floor"], failure["total_count"], len(failure["findings"])) == (
        "structure",
        1,
        1,
    )


# --- what the prune counts ------------------------------------------------------------------------


def _approved(vault: Path, count: int) -> list[str]:
    """``count`` approved suggestions of the topic, in one queue."""
    records = [
        record
        for number in range(count)
        for record in gapfill.build_suggestion_records(
            gap_record(gap_id=f"gap-{number}", qa_id=f"golden-{number}"),
            [candidate_source()],
            proposer_version=1,
            clock=lambda: "2026-07-19T00:00:00Z",
        )
    ]
    store = LocalFSStore(vault)
    seed_suggestions(store, vault, records)
    for record in records:
        gapfill.apply_decision(store, vault, TOPIC, record.suggestion_id, decision="approve")
    set_by_hand(vault, BASELINE)
    return [record.suggestion_id for record in records]


def _refuse(
    vault: Path, suggestion_id: str, evaluate: Callable[..., object], *, page: str = "page"
) -> None:
    """One source with a page of its own, published and ended by the gate."""
    of_its_own = f"{TOPIC}/{page}-{suggestion_id[:8]}.md"
    publish_source_candidate(vault, LocalFSStore(vault), suggestion_id, page=of_its_own)
    assert _runner(vault, evaluate).poll_once().acted is True


def _reads_worse(vault: Path, *suggestion_ids: str) -> None:
    for suggestion_id in suggestion_ids:
        _refuse(vault, suggestion_id, evaluating(WORSE))


def _start_over(vault: Path, suggestion_id: str) -> None:
    """Publish the source again from the wiki as it is, holding nothing of what was refused."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", f"loop/c/{TOPIC}/source-{suggestion_id[:8]}")
    _commit(vault, f"{TOPIC}/started-over.md", "# Started over\n")
    run_git(vault, "checkout", "-q", default)


def test_a_source_whose_evaluation_failed_is_not_counted_and_is_never_pruned(vault: Path) -> None:
    failed, *others = _approved(vault, 7)
    _refuse(vault, failed, _failing)
    _reads_worse(vault, *others[:5])
    assert _kept_names(vault) == {_kept_name(one) for one in (failed, *others[:5])}

    _reads_worse(vault, others[5])

    assert _kept_names(vault) == {_kept_name(one) for one in (failed, *others[1:])}


def test_beside_a_source_just_refused_for_a_failed_evaluation_five_others_are_kept(
    vault: Path,
) -> None:
    failed, *others = _approved(vault, 6)
    _reads_worse(vault, *others)

    _refuse(vault, failed, _failing)

    assert _kept_names(vault) == {_kept_name(one) for one in (failed, *others)}


def test_a_name_set_aside_counts_whatever_its_sources_reason_is_now(vault: Path) -> None:
    failed, *others = _approved(vault, 6)
    _refuse(vault, failed, _failing)
    older = VaultVcs(vault).ref_sha(_kept_name(failed))
    _start_over(vault, failed)
    assert _runner(vault, _failing).poll_once().acted is True
    set_aside = f"{_kept_name(failed)}.{older[:12]}"
    assert _kept_names(vault) == {_kept_name(failed), set_aside}

    _reads_worse(vault, *others)

    assert _kept_names(vault) == {_kept_name(one) for one in (failed, *others)}


def test_a_source_counts_again_once_it_is_refused_for_something_else(vault: Path) -> None:
    once_failed, *others = _approved(vault, 6)
    _refuse(vault, once_failed, _failing)
    _refuse(vault, once_failed, evaluating(WORSE), page="reworked")
    assert _suggestion(vault, once_failed).gate_outcome is not None

    _reads_worse(vault, *others)

    assert _kept_names(vault) == {_kept_name(one) for one in others}


@pytest.mark.parametrize("queue", ["not a record\n", "\xff"], ids=["bad line", "bad bytes"])
def test_nothing_is_pruned_while_the_suggestions_cannot_be_read(vault: Path, queue: str) -> None:
    names = [f"loop/x/{TOPIC}/source-{number:08x}" for number in range(7)]
    for name in names:
        run_git(vault, "branch", name, "HEAD")
    path = vault / gapfill.suggestions_path(TOPIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(queue.encode("latin-1"))

    prune_quarantine_branches(_runner(vault), KeptSource(names[0]))

    assert _kept_names(vault) == set(names)
