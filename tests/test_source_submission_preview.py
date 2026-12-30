"""What a dry run of ``source_ingest_submit`` says of a source the gate has refused.

A refused source has no session until it is opened again, but it is not empty: its work stands at
the name it is kept under. So the preview reads the work there, and it announces no evaluation
that the same source, submitted as it is, would not be given.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC
from support.dispatch import payload_of
from support.vault import run_git
from test_content_gate_floors import _records, _turn
from test_source_submission_endings import (
    NOT_WORSE,
    PAGE,
    Evaluate,
    _call,
    _commit,
    _copy_of,
    _submitted,
    _written_source,
    evaluate_with,
    vault,
)

from knotica.core.floors import judge
from knotica.core.floors.recorded import verdict_record_path
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome

__all__ = ["evaluate_with", "vault"]


@pytest.fixture
def refused(
    vault: Path, evaluate_with: Callable[[Evaluate], None], monkeypatch: pytest.MonkeyPatch
) -> str:
    """The suggestion of a source that a floor refused, on a topic whose switch is on."""
    failed = Finding(Outcome.FAILED, PAGE, "a claim", "It is not sound.")
    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, lambda _: FloorResult(1))
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, lambda _: FloorResult(1, (failed,)))
    _turn(vault, "on")
    evaluate_with(evaluating(NOT_WORSE))
    suggestion_id = _written_source(vault)
    assert _submitted(suggestion_id)["refusal_reason"] == "floors_failed"
    return suggestion_id


def _preview(suggestion_id: str) -> dict[str, Any]:
    result = _call("source_ingest_submit", suggestion_id, mode="dry-run")
    body: dict[str, Any] = payload_of(result)
    assert not getattr(result, "isError", False), body
    return body


def test_the_preview_of_a_refused_source_lints_its_own_pages_and_writes_nothing(
    vault: Path, refused: str
) -> None:
    """Its page has no frontmatter, and nothing of the wiki's own says so."""
    before = run_git(vault, "for-each-ref"), run_git(vault, "worktree", "list")

    preview = _preview(refused)

    assert preview["pages_present"] == [Path(PAGE).stem]
    assert preview["lint_clean"] is False
    assert (run_git(vault, "for-each-ref"), run_git(vault, "worktree", "list")) == before
    assert run_git(vault, "status", "--porcelain") == ""


def _as_it_is_kept(_vault: Path, _suggestion_id: str) -> None:
    pass


def _opened_again(_vault: Path, suggestion_id: str) -> None:
    _call("source_ingest_open", suggestion_id)


def _its_record_is_damaged(vault: Path, _suggestion_id: str) -> None:
    _commit(vault, verdict_record_path(TOPIC, _records(vault)[0].id), "{ no record")


@pytest.mark.parametrize("meanwhile", [_as_it_is_kept, _opened_again, _its_record_is_damaged])
def test_no_evaluation_is_announced_for_a_source_the_gate_would_stop_before_one(
    vault: Path, refused: str, meanwhile: Callable[[Path, str], None]
) -> None:
    meanwhile(vault, refused)

    preview = _preview(refused)

    assert (preview["gate_eligible"], preview["would_evaluate"]) == (True, False)


def _reworked(vault: Path, suggestion_id: str) -> None:
    _opened_again(vault, suggestion_id)
    _commit(_copy_of(vault, suggestion_id), PAGE, "# A submitted page\n\nother words\n")


def _switched_off(vault: Path, _suggestion_id: str) -> None:
    _turn(vault, "off")


def _the_wiki_gained_a_page(vault: Path, _suggestion_id: str) -> None:
    _commit(vault, f"{TOPIC}/the-wikis-own.md", "# the wiki's own\n")


@pytest.mark.parametrize("meanwhile", [_reworked, _switched_off, _the_wiki_gained_a_page])
def test_an_evaluation_is_announced_once_what_decided_the_refusal_has_changed(
    vault: Path, refused: str, meanwhile: Callable[[Path, str], None]
) -> None:
    meanwhile(vault, refused)

    assert _preview(refused)["would_evaluate"] is True
