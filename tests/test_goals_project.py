"""The one projection from a goal and the charter to every shape that answers a caller."""

from __future__ import annotations

import ast
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import pytest

from knotica.core.goals import project
from knotica.core.goals.project import (
    Counted,
    NoneApproved,
    charter_dict,
    evidence_dict,
    goal_item,
    golden_candidate,
    summary_dict,
)
from knotica.core.goals.record import (
    Absent,
    Answered,
    Charter,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    NeverClosed,
    NotAnswered,
    Unreadable,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
)
from knotica.core.principal import Principal

OWNER = Principal("human", "owner", "mcp")
CLOSED_AT = "2026-12-16T21:03:55Z"


def evidence(**changes: Any) -> Evidence:
    fields: dict[str, Any] = {
        "at": "2026-12-16T21:03:55Z",
        "asked_at_commit": "9f2b11e",
        "requested_by": Principal("human", "owner", "cli"),
        "model": "claude-test-model",
        "runner": "compiled",
        "answer": "It keeps the step's state.",
        "answer_truncated": False,
        "cited": ("wang2024awm",),
        "pages_used": ("memory-core/awm.md",),
        "unresolved": (),
        "matched": ("wang2024awm",),
        "verdict": "pass",
        "reasons": (),
    }
    fields.update(changes)
    return Evidence(**fields)


def failing() -> Evidence:
    return evidence(verdict="fail", reasons=("must_cite_not_cited",), matched=())


def goal(number: int = 1, sibling: str | None = None, check: CheckState | None = None) -> Goal:
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the workflow memory store, case {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(sibling or f"Which fields does the paper keep, case {number}?"),
        life=Current(),
        check=check or CheckState(0, 0, None, NeverClosed()),
    )


def closed_check(outcome: Answered | NotAnswered) -> CheckState:
    return CheckState(2, 1, evidence(), Closed(CLOSED_AT, outcome))


def charter() -> Charter:
    return Charter(
        schema_version=1,
        summary="Agent memory, for questions on how agents remember.",
        covers=("workflow memory", "retrieval"),
        leaves_out=("training",),
        owner_words="I want this topic to answer how agents keep memory.",
        approved_at="2026-12-16T20:11:04Z",
        approved_by=OWNER,
    )


# --- the pass rate -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("summary", "wire"),
    [
        (Absent(), {"state": "absent"}),
        (NoneApproved(), {"state": "none_approved"}),
        (Counted(1, 6), {"state": "counted", "passing": 1, "total": 6}),
        (Counted(0, 0), {"state": "counted", "passing": 0, "total": 0}),
        (
            Unreadable("malformed", "goals[0]: not an object"),
            {"state": "unreadable", "reason": "malformed"},
        ),
        (Unreadable("read_failed"), {"state": "unreadable", "reason": "read_failed"}),
    ],
)
def test_the_pass_rate_has_one_wire_shape_for_each_state(
    summary: Any, wire: dict[str, Any]
) -> None:
    assert summary_dict(summary) == wire


def test_an_unreadable_pass_rate_never_carries_the_detail_of_the_damage() -> None:
    wire = summary_dict(Unreadable("malformed", "secret detail of the damage"))

    assert "secret" not in json.dumps(wire)


# --- the charter ---------------------------------------------------------------------------


def test_a_set_charter_answers_its_fields_and_the_approving_principal() -> None:
    wire = charter_dict(charter())

    assert wire == {
        "state": "set",
        "summary": "Agent memory, for questions on how agents remember.",
        "covers": ["workflow memory", "retrieval"],
        "leaves_out": ["training"],
        "owner_words": "I want this topic to answer how agents keep memory.",
        "approved_at": "2026-12-16T20:11:04Z",
        "approved_by": {"kind": "human", "id": "owner", "surface": "mcp"},
    }


def test_an_absent_or_unreadable_charter_answers_only_its_state() -> None:
    assert charter_dict(Absent()) == {"state": "absent"}
    assert charter_dict(Unreadable("read_failed", "disk")) == {
        "state": "unreadable",
        "reason": "read_failed",
    }


# --- the evidence --------------------------------------------------------------------------


def test_the_evidence_answers_every_stored_field_and_whether_the_answer_was_cut() -> None:
    wire = evidence_dict(failing())

    assert wire == {
        "at": "2026-12-16T21:03:55Z",
        "asked_at_commit": "9f2b11e",
        "requested_by": {"kind": "human", "id": "owner", "surface": "cli"},
        "model": "claude-test-model",
        "runner": "compiled",
        "verdict": "fail",
        "reasons": ["must_cite_not_cited"],
        "cited": ["wang2024awm"],
        "matched": [],
        "unresolved": [],
        "pages_used": ["memory-core/awm.md"],
        "answer": "It keeps the step's state.",
        "answer_truncated": False,
    }


def test_the_evidence_does_not_answer_the_fields_a_newer_build_added() -> None:
    wire = evidence_dict(evidence(extra={"newer_field": 1}))

    assert "newer_field" not in wire


# --- a goal --------------------------------------------------------------------------------


def test_a_goal_never_checked_answers_its_counters_and_no_last_check() -> None:
    item = goal_item(goal(3), 2)

    assert item == {
        "id": "g-003",
        "rank": 2,
        "question": "What does the workflow memory store, case 3?",
        "must_cite": ["wang2024awm"],
        "passes": False,
        "closed_at": None,
        "checks_run": 0,
        "checks_passed": 0,
        "last_check": None,
    }


def test_a_goal_checked_but_never_closed_answers_its_last_check_and_no_sibling() -> None:
    open_goal = goal(1, check=CheckState(1, 0, failing(), NeverClosed()))

    item = goal_item(open_goal, 1)

    assert item["last_check"] == evidence_dict(failing())
    assert item["passes"] is False
    assert "sibling" not in item and "sibling_check" not in item


def test_a_closed_goal_answers_its_sibling_and_the_sibling_check() -> None:
    sibling_evidence = evidence(answer="The paper keeps the state and the action.")
    closed = goal(1, check=closed_check(Answered(sibling_evidence)))

    item = goal_item(closed, 1)

    assert item["closed_at"] == CLOSED_AT
    assert item["sibling"] == "Which fields does the paper keep, case 1?"
    assert item["sibling_check"] == evidence_dict(sibling_evidence)


def test_a_closed_goal_whose_sibling_was_not_answered_says_so() -> None:
    closed = goal(1, check=closed_check(NotAnswered()))

    item = goal_item(closed, 1)

    assert item["sibling_check"] == "not_answered"
    assert item["sibling"] == "Which fields does the paper keep, case 1?"


def test_a_closed_goal_that_was_reopened_still_answers_the_first_close() -> None:
    reopened = goal(
        1,
        check=CheckState(3, 1, failing(), Closed(CLOSED_AT, NotAnswered())),
    )

    item = goal_item(reopened, 1)

    assert item["passes"] is False
    assert item["closed_at"] == CLOSED_AT
    assert item["sibling_check"] == "not_answered"


# --- the sealed sibling --------------------------------------------------------------------

MARKER = "ZXQJ sealed sibling marker, kept unseen until the goal first closes?"


def sealed_goals(seed: int, count: int = 8) -> list[Goal]:
    """Never-closed goals in every checked state, each holding the marker as its sibling."""
    rng = random.Random(seed)
    goals = []
    for number in range(1, count + 1):
        runs = rng.randint(0, 4)
        if runs == 0:
            check = CheckState(0, 0, None, NeverClosed())
        else:
            last = failing() if rng.random() < 0.8 else evidence()
            check = CheckState(runs, 0, last, NeverClosed())
        goals.append(goal(number, sibling=MARKER, check=check))
    return goals


OPEN_ITEM_KEYS = {
    "id",
    "rank",
    "question",
    "must_cite",
    "passes",
    "closed_at",
    "checks_run",
    "checks_passed",
    "last_check",
}
EVIDENCE_KEYS = {
    "at",
    "asked_at_commit",
    "requested_by",
    "model",
    "runner",
    "verdict",
    "reasons",
    "cited",
    "matched",
    "unresolved",
    "pages_used",
    "answer",
    "answer_truncated",
}


def integers_in(wire: object) -> list[int]:
    """Every integer a wire value holds at any depth, a boolean not being one."""
    if isinstance(wire, bool):
        return []
    if isinstance(wire, int):
        return [wire]
    if isinstance(wire, dict):
        return [number for value in wire.values() for number in integers_in(value)]
    if isinstance(wire, list):
        return [number for value in wire for number in integers_in(value)]
    return []


def digests(text: str) -> list[str]:
    raw = text.encode()
    return [hashlib.new(name, raw).hexdigest() for name in ("md5", "sha1", "sha256")]


@pytest.mark.parametrize("seed", range(12))
def test_no_projection_of_an_open_goal_holds_its_sibling_its_length_or_a_digest(seed: int) -> None:
    for rank, open_goal in enumerate(sealed_goals(seed), 1):
        wire = json.dumps(goal_item(open_goal, rank))

        assert MARKER not in wire
        assert "sibling" not in wire
        assert not any(digest in wire for digest in digests(MARKER))
        assert golden_candidate(open_goal) is None


@pytest.mark.parametrize("seed", range(12))
def test_an_open_goal_answers_exactly_the_open_fields_and_no_number_that_measures_its_sibling(
    seed: int,
) -> None:
    for rank, open_goal in enumerate(sealed_goals(seed), 1):
        item = goal_item(open_goal, rank)

        assert set(item) == OPEN_ITEM_KEYS
        assert len(MARKER) not in integers_in(item)


def test_the_last_check_of_an_open_goal_answers_exactly_the_evidence_fields() -> None:
    checked = goal(1, sibling=MARKER, check=CheckState(2, 0, failing(), NeverClosed()))

    last_check: Any = goal_item(checked, 1)["last_check"]

    assert set(last_check) == EVIDENCE_KEYS


def test_once_the_goal_closes_the_marker_appears_in_its_projection() -> None:
    closed = goal(1, sibling=MARKER, check=closed_check(Answered(evidence())))

    assert MARKER in json.dumps(goal_item(closed, 1))


def test_only_the_closed_goal_fields_and_the_golden_candidate_ever_reach_for_the_sibling() -> None:
    tree = ast.parse(Path(project.__file__).read_text())
    reaching = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute) and node.attr in {"sibling", "sibling_check"}
    }

    assert reaching == {"golden_candidate", "_closed_fields"}


# --- the golden candidate ------------------------------------------------------------------


def test_a_closed_goal_whose_sibling_answered_is_offered_as_a_golden_candidate() -> None:
    sibling_evidence = evidence(
        answer="The paper keeps the state and the action.",
        answer_truncated=True,
        cited=("wang2024awm", "wang2024awm-s02"),
        pages_used=("memory-core/awm.md", "memory-core/steps.md"),
    )
    closed = goal(4, check=closed_check(Answered(sibling_evidence)))

    candidate = golden_candidate(closed)

    assert candidate == {
        "question": "Which fields does the paper keep, case 4?",
        "reference_answer": "The paper keeps the state and the action.",
        "citations": ["wang2024awm", "wang2024awm-s02"],
        "pages_used": ["memory-core/awm.md", "memory-core/steps.md"],
        "goal_sibling_of": "g-004",
        "answer_truncated": True,
    }


def test_a_sibling_not_answered_is_not_offered() -> None:
    assert golden_candidate(goal(1, check=closed_check(NotAnswered()))) is None


def test_a_goal_never_closed_offers_no_candidate_even_after_a_passing_check() -> None:
    passing = goal(1, check=CheckState(1, 1, evidence(), NeverClosed()))

    assert golden_candidate(passing) is None
