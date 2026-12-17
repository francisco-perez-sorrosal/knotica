"""The charter step's pure rules: parsing a request, drafting an approval, the problems it raises."""

from __future__ import annotations

import ast
import random
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals import approval
from knotica.core.goals.approval import (
    MAX_CURRENT_GOALS,
    PROBLEM_KINDS,
    RULES,
    Draft,
    Keep,
    New,
    approve,
    parse_request,
)
from knotica.core.goals.project import Counted, NoneApproved
from knotica.core.goals.record import (
    Absent,
    Answered,
    Charter,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    NeverClosed,
    Retired,
    goal_number,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    parse_goals,
    render_goals,
)
from knotica.core.principal import Principal

NOW = "2026-12-17T10:00:00Z"
LATER = "2026-12-18T09:30:00Z"
OWNER = Principal("human", "owner", "mcp")
AGENT = Principal("agent", "night-run", "mcp")
NAMES = frozenset({"wang2024awm", "wang2024awm-s02-method", "smith2025case"})
ASTRAL = "\U0001f600"  # one code point outside the Basic Multilingual Plane


def charter_raw(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "summary": "What agents keep between sessions, and how they find it again.",
        "covers": ["workflow memory", "retrieval of past sessions"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }
    raw.update(overrides)
    return raw


def goal_raw(number: int, **overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "question": f"What does the stored source say about workflow item {number}?",
        "must_cite": ["wang2024awm"],
        "sibling": f"Which method does workflow item {number} rely on, per its source?",
    }
    raw.update(overrides)
    return raw


def kept_raw(goal: Goal) -> dict[str, Any]:
    return {
        "id": goal.id,
        "question": goal.question,
        "must_cite": list(goal.must_cite),
        "sibling": goal.sibling,
    }


def stored_goal(
    number: int, check: CheckState | None = None, life: Current | Retired = Current()
) -> Goal:  # noqa: B008
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the stored source say about workflow item {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(
            f"Which method does workflow item {number} rely on, per its source?"
        ),
        life=life,
        check=check or CheckState(0, 0, None, NeverClosed()),
    )


def evidence() -> Evidence:
    return Evidence(
        at="2026-12-16T21:03:55Z",
        asked_at_commit="9f2b11e",
        requested_by=Principal("human", "owner", "cli"),
        model="claude-test-model",
        runner="compiled",
        answer="It keeps the step's state.",
        answer_truncated=False,
        cited=("wang2024awm",),
        pages_used=("memory-core/awm.md",),
        unresolved=(),
        matched=("wang2024awm",),
        verdict="pass",
        reasons=(),
    )


def closed_check() -> CheckState:
    return CheckState(2, 1, evidence(), Closed("2026-12-16T21:03:55Z", Answered(evidence())))


def stored_record(*goals: Goal, next_id: int | None = None, **extra: Any) -> GoalsRecord:
    top = max((goal_number(goal.id) for goal in goals), default=0) + 1
    return GoalsRecord(1, next_id or top, goals, extra)


def stored_charter(**overrides: Any) -> Charter:
    fields: dict[str, Any] = {
        "schema_version": 1,
        "summary": "Agent memory, for questions on how agents remember.",
        "covers": ("workflow memory",),
        "leaves_out": (),
        "owner_words": "I want this topic to answer how agents keep memory.",
        "approved_at": "2026-12-16T20:11:04Z",
        "approved_by": OWNER,
    }
    fields.update(overrides)
    return Charter(**fields)


def draft_of(
    raw: dict[str, Any],
    stored: GoalsRecord | None = None,
    charter: Charter | None = None,
    names: frozenset[str] = NAMES,
    principal: Principal = OWNER,
    now: str = NOW,
) -> Draft:
    return approve(stored, charter, parse_request(raw), names, now, principal)  # type: ignore[arg-type]


def kinds(draft: Draft) -> list[str]:
    return [problem.kind for problem in draft.problems]


def current_ids(record: GoalsRecord) -> list[str]:
    return [goal.id for goal in record.goals if isinstance(goal.life, Current)]


# --- parsing a request ---------------------------------------------------------------------


def test_an_empty_request_is_a_dry_run_that_keeps_everything_stored() -> None:
    request = parse_request({})

    assert request.mode == "dry-run"
    assert request.charter is None and request.goal_list is None and request.retire == ()


def test_a_request_carries_the_drafted_charter_goals_and_retired_ids() -> None:
    request = parse_request(
        {
            "mode": "apply",
            "charter": charter_raw(),
            "goal_list": [{"id": "g-002", **goal_raw(2)}, goal_raw(3)],
            "retire": ["g-001"],
        }
    )

    assert request.mode == "apply" and request.retire == ("g-001",)
    assert request.charter is not None and request.charter.covers == (
        "workflow memory",
        "retrieval of past sessions",
    )
    assert request.goal_list is not None
    assert isinstance(request.goal_list[0], Keep) and request.goal_list[0].id == "g-002"
    assert isinstance(request.goal_list[1], New)


def test_a_null_id_marks_a_new_goal() -> None:
    request = parse_request({"goal_list": [{"id": None, **goal_raw(1)}]})

    assert request.goal_list is not None and isinstance(request.goal_list[0], New)


def test_a_charter_missing_fields_parses_and_is_left_to_the_problems() -> None:
    request = parse_request({"charter": {}})

    assert request.charter is not None and request.charter.summary == ""
    assert request.charter.covers == () and request.charter.owner_words == ""


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("not a mapping", id="request-not-an-object"),
        pytest.param({"mode": "plan"}, id="unknown-mode"),
        pytest.param({"mode": None}, id="null-mode"),
        pytest.param({"colour": "blue"}, id="unknown-argument"),
        pytest.param({"charter": "text"}, id="charter-not-an-object"),
        pytest.param({"charter": {"summary": 3}}, id="summary-not-text"),
        pytest.param({"charter": {"covers": "a"}}, id="covers-not-a-list"),
        pytest.param({"charter": {"covers": [1]}}, id="covers-entry-not-text"),
        pytest.param({"charter": {"owner_word": "typo"}}, id="charter-unknown-field"),
        pytest.param({"goal_list": "x"}, id="goal-list-not-a-list"),
        pytest.param({"goal_list": [1]}, id="goal-not-an-object"),
        pytest.param({"goal_list": [{"colour": "blue"}]}, id="goal-unknown-field"),
        pytest.param({"goal_list": [{"must_cite": "a"}]}, id="must-cite-not-a-list"),
        pytest.param({"goal_list": [{"question": 7}]}, id="question-not-text"),
        pytest.param({"goal_list": [{"id": 7}]}, id="id-not-text"),
        pytest.param({"retire": "g-001"}, id="retire-not-a-list"),
        pytest.param({"retire": [1]}, id="retire-entry-not-text"),
    ],
)
def test_a_request_of_the_wrong_shape_is_refused_as_an_invalid_argument(raw: Any) -> None:
    with pytest.raises(KnoticaError) as refused:
        parse_request(raw)

    assert refused.value.code == ErrorCode.INVALID_ARGUMENT
    assert refused.value.message and refused.value.fix


# --- the words ------------------------------------------------------------------------------


def test_the_rules_hold_one_sentence_for_each_of_the_seven_fields() -> None:
    assert list(RULES) == [
        "summary",
        "covers",
        "leaves_out",
        "owner_words",
        "goal_list",
        "retire",
        "closing",
    ]
    assert RULES["summary"] == (
        "One paragraph of at most 1,024 characters: what the topic is for and when to ask it."
    )
    assert RULES["owner_words"] == (
        "The owner's own sentences, verbatim; never the client's paraphrase."
    )
    assert RULES["retire"] == (
        "Ids of current goals to retire. Every current goal appears in `goal_list` or in `retire`."
    )
    assert MAX_CURRENT_GOALS == 30 and "at most 30" in RULES["goal_list"]
    assert "10 to 300 characters" in RULES["goal_list"]
    assert "1 to 8 keys" in RULES["goal_list"]
    assert RULES["closing"].startswith("Every goal starts failing.")


def test_the_problem_kinds_are_the_closed_set_of_eleven() -> None:
    assert set(PROBLEM_KINDS) == {
        "charter_required",
        "field_empty",
        "field_too_long",
        "too_many_items",
        "too_many_goals",
        "duplicate_question",
        "must_cite_unknown",
        "goal_id_unknown",
        "goal_text_changed",
        "goal_unaccounted",
        "retired_id_reused",
    }
    assert len(PROBLEM_KINDS) == 11


# --- drafting from nothing ------------------------------------------------------------------


def test_an_empty_draft_asks_for_a_charter_and_would_write_nothing() -> None:
    draft = draft_of({})

    assert kinds(draft) == ["charter_required"]
    assert draft.charter is None and draft.record is None
    assert draft.would_change is False
    assert draft.goals_after == Absent()


def test_a_first_approval_mints_ids_from_one_stamps_the_charter_and_counts_the_goals() -> None:
    draft = draft_of(
        {"charter": charter_raw(), "goal_list": [goal_raw(1), goal_raw(2)]}, principal=AGENT
    )

    assert draft.problems == ()
    assert draft.record is not None and draft.charter is not None
    assert current_ids(draft.record) == ["g-001", "g-002"] and draft.record.next_id == 3
    assert (draft.charter.approved_at, draft.charter.approved_by) == (NOW, AGENT)
    assert draft.goals_after == Counted(0, 2)
    assert draft.changes.added == (goal_raw(1)["question"], goal_raw(2)["question"])
    assert draft.changes.kept == () and draft.changes.retired == ()
    assert draft.would_change is True


def test_a_charter_without_goals_is_approved_with_an_empty_goal_list() -> None:
    draft = draft_of({"charter": charter_raw()})

    assert draft.problems == ()
    assert draft.record == GoalsRecord(1, 1, (), {})
    assert draft.goals_after == NoneApproved()


def test_a_drafted_record_survives_its_own_rendering() -> None:
    draft = draft_of({"charter": charter_raw(), "goal_list": [goal_raw(1), goal_raw(2)]})

    assert draft.record is not None
    assert parse_goals(render_goals(draft.record)) == draft.record


# --- the limits, each at its edges ----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "kind"),
    [
        pytest.param({"charter": charter_raw(summary="s" * 1024)}, None, id="summary-1024"),
        pytest.param({"charter": charter_raw(summary="s" * 1025)}, "field_too_long", id="summary-1025"),
        pytest.param({"charter": charter_raw(summary=ASTRAL * 1024)}, None, id="summary-astral-1024"),
        pytest.param({"charter": charter_raw(summary=ASTRAL * 1025)}, "field_too_long", id="summary-astral-1025"),
        pytest.param({"charter": charter_raw(summary="")}, "field_empty", id="summary-empty"),
        pytest.param({"charter": charter_raw(summary="  \n ")}, "field_empty", id="summary-blank"),
        pytest.param({"charter": charter_raw(owner_words="w" * 2000)}, None, id="words-2000"),
        pytest.param({"charter": charter_raw(owner_words="w" * 2001)}, "field_too_long", id="words-2001"),
        pytest.param({"charter": charter_raw(owner_words="")}, "field_empty", id="words-empty"),
        pytest.param({"charter": charter_raw(covers=[f"c{n}" for n in range(12)])}, None, id="covers-12"),
        pytest.param({"charter": charter_raw(covers=[f"c{n}" for n in range(13)])}, "too_many_items", id="covers-13"),
        pytest.param({"charter": charter_raw(covers=[])}, "field_empty", id="covers-none"),
        pytest.param({"charter": charter_raw(covers=["same", "same"])}, "too_many_items", id="covers-twice"),
        pytest.param({"charter": charter_raw(covers=["a" * 120])}, None, id="area-120"),
        pytest.param({"charter": charter_raw(covers=["a" * 121])}, "field_too_long", id="area-121"),
        pytest.param({"charter": charter_raw(covers=[""])}, "field_empty", id="area-empty"),
        pytest.param({"charter": charter_raw(covers=["two\nlines"])}, "field_too_long", id="area-two-lines"),
        pytest.param({"charter": charter_raw(leaves_out=[])}, None, id="leaves-none"),
        pytest.param({"charter": charter_raw(leaves_out=[f"l{n}" for n in range(12)])}, None, id="leaves-12"),
        pytest.param({"charter": charter_raw(leaves_out=[f"l{n}" for n in range(13)])}, "too_many_items", id="leaves-13"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(n) for n in range(30)]}, None, id="goals-30"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(n) for n in range(31)]}, "too_many_goals", id="goals-31"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question="q" * 9)]}, "field_empty", id="question-9"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question="q" * 10)]}, None, id="question-10"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question="q" * 300)]}, None, id="question-300"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question="q" * 301)]}, "field_too_long", id="question-301"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question=ASTRAL * 300)]}, None, id="question-astral-300"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question=ASTRAL * 301)]}, "field_too_long", id="question-astral-301"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, question="a long\nquestion here")]}, "field_too_long", id="question-two-lines"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, sibling="s" * 9)]}, "field_empty", id="sibling-9"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, sibling="s" * 300)]}, None, id="sibling-300"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, sibling="s" * 301)]}, "field_too_long", id="sibling-301"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, must_cite=["wang2024awm"])]}, None, id="cite-1"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, must_cite=[])]}, "field_empty", id="cite-none"),
        pytest.param({"charter": charter_raw(), "goal_list": [goal_raw(1, must_cite=["wang2024awm", "wang2024awm"])]}, "too_many_items", id="cite-twice"),
    ],
)  # fmt: skip
def test_each_limit_is_checked_at_its_edges(raw: dict[str, Any], kind: str | None) -> None:
    draft = draft_of(raw, names=NAMES | {"wang2024awm"})

    assert (kinds(draft) == []) if kind is None else (kind in kinds(draft)), draft.problems


@pytest.mark.parametrize("count", [8, 9])
def test_must_cite_holds_at_most_eight_keys(count: int) -> None:
    keys = [f"key{n}2020src" for n in range(count)]

    draft = draft_of(
        {"charter": charter_raw(), "goal_list": [goal_raw(1, must_cite=keys)]},
        names=frozenset(keys),
    )

    assert (draft.problems == ()) is (count <= 8), draft.problems


# --- sources are exact stored names ---------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "cited"),
    [
        pytest.param("smith2025case", "SMITH2025CASE", id="letter-case"),
        pytest.param(
            unicodedata.normalize("NFC", "café2024notes"),
            unicodedata.normalize("NFD", "café2024notes"),
            id="unicode-form",
        ),
        pytest.param("smith2025case", "smith2025case.md", id="with-extension"),
        pytest.param("smith2025case", "nowhere2099", id="not-stored"),
        pytest.param(".hidden2025", ".hidden2025", id="leading-dot-is-no-key"),
        pytest.param("smith2025case", "sources/smith2025case", id="a-path"),
    ],
)
def test_a_key_that_is_not_exactly_a_stored_name_is_unknown(stored: str, cited: str) -> None:
    draft = draft_of(
        {"charter": charter_raw(), "goal_list": [goal_raw(1), goal_raw(2, must_cite=[cited])]},
        names=frozenset({stored, "wang2024awm"}),
    )

    assert kinds(draft) == ["must_cite_unknown"]
    assert draft.problems[0].where == "goal_list[1].must_cite[0]"


def test_a_stored_key_is_known_exactly() -> None:
    draft = draft_of(
        {"charter": charter_raw(), "goal_list": [goal_raw(1, must_cite=["wang2024awm-s02-method"])]}
    )

    assert draft.problems == ()


# --- duplicates ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "goals",
    [
        pytest.param(
            [goal_raw(1, sibling="WHAT does the stored   source say about workflow item 1?")],
            id="sibling-equals-its-question",
        ),
        pytest.param(
            [
                goal_raw(1),
                goal_raw(2, sibling="what does the stored source say about workflow item 1?"),
            ],
            id="sibling-equals-another-question",
        ),
        pytest.param(
            [goal_raw(1), goal_raw(2, question=goal_raw(1)["sibling"].upper())],
            id="question-equals-another-sibling",
        ),
        pytest.param([goal_raw(1), goal_raw(1)], id="the-same-goal-twice"),
    ],
)
def test_a_text_equal_to_another_once_case_and_spaces_are_folded_is_a_duplicate(
    goals: list[Any],
) -> None:
    draft = draft_of({"charter": charter_raw(), "goal_list": goals})

    assert "duplicate_question" in kinds(draft)


def test_a_new_goal_repeating_a_kept_goals_text_is_the_new_goals_problem() -> None:
    stored = stored_record(stored_goal(1))

    draft = draft_of(
        {
            "charter": charter_raw(),
            "goal_list": [
                goal_raw(2, question=stored.goals[0].question),
                kept_raw(stored.goals[0]),
            ],
        },
        stored,
    )

    assert kinds(draft) == ["duplicate_question"]
    assert draft.problems[0].where == "goal_list[0].question"


def test_a_retired_goals_text_may_be_asked_again() -> None:
    old = stored_goal(1, life=Retired("2026-12-10T00:00:00Z"))

    draft = draft_of({"goal_list": [goal_raw(1)]}, stored_record(old), stored_charter())

    assert draft.problems == ()


# --- a goal's identity across revisions -----------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "build"),
    [
        pytest.param("goal_text_changed", lambda a, b: [{**kept_raw(a), "question": "A different question about workflows?"}, kept_raw(b)], id="question"),
        pytest.param("goal_text_changed", lambda a, b: [{**kept_raw(a), "sibling": "A different sibling about the workflow?"}, kept_raw(b)], id="sibling"),
        pytest.param("goal_text_changed", lambda a, b: [{**kept_raw(a), "must_cite": ["smith2025case"]}, kept_raw(b)], id="sources"),
        pytest.param("goal_text_changed", lambda a, b: [{**kept_raw(a), "must_cite": ["wang2024awm", "smith2025case"]}, kept_raw(b)], id="more-sources"),
        pytest.param("goal_unaccounted", lambda a, b: [kept_raw(a)], id="unaccounted"),
        pytest.param("goal_id_unknown", lambda a, b: [kept_raw(a), kept_raw(b), {**goal_raw(7), "id": "g-999"}], id="unknown"),
        pytest.param("goal_id_unknown", lambda a, b: [kept_raw(a), kept_raw(b), {**goal_raw(7), "id": "g-7"}], id="not-an-id"),
        pytest.param("retired_id_reused", lambda a, b: [kept_raw(a), kept_raw(b), kept_raw(stored_goal(3))], id="retired-reused"),
        pytest.param("duplicate_question", lambda a, b: [kept_raw(a), kept_raw(a), kept_raw(b)], id="listed-twice"),
    ],
)  # fmt: skip
def test_a_revision_that_breaks_a_goals_identity_raises_its_problem(kind: str, build: Any) -> None:
    first, second = stored_goal(1), stored_goal(2)
    stored = stored_record(first, second, stored_goal(3, life=Retired("2026-12-10T00:00:00Z")))

    draft = draft_of({"goal_list": build(first, second)}, stored, stored_charter())

    assert kind in kinds(draft), draft.problems


def test_a_goal_kept_and_retired_in_one_call_is_a_reuse_of_a_retired_id() -> None:
    first, second = stored_goal(1), stored_goal(2)

    draft = draft_of(
        {"goal_list": [kept_raw(first), kept_raw(second)], "retire": [first.id]},
        stored_record(first, second),
        stored_charter(),
    )

    assert kinds(draft) == ["retired_id_reused"]


@pytest.mark.parametrize(
    ("retire", "kind"),
    [(["g-009"], "goal_id_unknown"), (["g-003"], "retired_id_reused")],
)
def test_retiring_an_unknown_or_an_already_retired_id_is_a_problem(
    retire: list[str], kind: str
) -> None:
    stored = stored_record(stored_goal(1), stored_goal(3, life=Retired("2026-12-10T00:00:00Z")))

    draft = draft_of({"retire": retire}, stored, stored_charter())

    assert kinds(draft) == [kind]
    assert draft.problems[0].where == "retire[0]"


def test_a_kept_goal_is_not_validated_against_the_stored_names_again() -> None:
    first = stored_goal(1)

    draft = draft_of(
        {"goal_list": [kept_raw(first)]}, stored_record(first), stored_charter(), names=frozenset()
    )

    assert draft.problems == ()


# --- what a revision writes -----------------------------------------------------------------


def test_an_omitted_charter_keeps_the_stored_one_unchanged() -> None:
    kept_charter = stored_charter(extra={"kind": "subject"})

    draft = draft_of({"goal_list": [goal_raw(1)]}, None, kept_charter)

    assert draft.charter is kept_charter


def test_a_first_approval_without_a_charter_is_charter_required_even_with_goals() -> None:
    assert kinds(draft_of({"goal_list": [goal_raw(1)]})) == ["charter_required"]


def test_a_redrafted_charter_with_the_same_words_keeps_its_stamp_and_changes_nothing() -> None:
    stored = stored_charter()
    same = charter_raw(
        summary=stored.summary,
        covers=list(stored.covers),
        leaves_out=[],
        owner_words=stored.owner_words,
    )

    draft = draft_of({"charter": same}, stored_record(), stored, principal=AGENT, now=LATER)

    assert draft.charter == stored and draft.would_change is False


def test_a_changed_charter_is_stamped_anew_and_keeps_unknown_fields() -> None:
    stored = stored_charter(extra={"kind": "subject"})

    draft = draft_of(
        {"charter": charter_raw()}, stored_record(), stored, principal=AGENT, now=LATER
    )

    assert draft.charter is not None
    assert (draft.charter.approved_at, draft.charter.approved_by) == (LATER, AGENT)
    assert draft.charter.extra == {"kind": "subject"} and draft.would_change is True


def test_an_omitted_goal_list_keeps_the_stored_goals_and_an_unchanged_call_commits_nothing() -> (
    None
):
    stored = stored_record(stored_goal(1), stored_goal(2, check=closed_check()))

    draft = draft_of({}, stored, stored_charter())

    assert draft.problems == () and draft.record == stored and draft.would_change is False
    assert draft.changes.kept == ("g-001", "g-002") and draft.changes.reordered is False


def test_an_omitted_goal_list_with_retire_retires_those_and_keeps_the_rest() -> None:
    stored = stored_record(stored_goal(1), stored_goal(2))

    draft = draft_of({"retire": ["g-001"]}, stored, stored_charter())

    assert draft.problems == () and draft.record is not None
    assert current_ids(draft.record) == ["g-002"]
    assert draft.changes.retired == ("g-001",) and draft.goals_after == Counted(0, 1)


def test_kept_goals_keep_their_checks_and_follow_the_lists_order() -> None:
    closed = stored_goal(2, check=closed_check())
    stored = stored_record(stored_goal(1), closed, stored_goal(3))

    draft = draft_of(
        {
            "goal_list": [
                kept_raw(stored.goals[2]),
                kept_raw(closed),
                goal_raw(9),
                kept_raw(stored.goals[0]),
            ]
        },
        stored,
        stored_charter(),
    )

    assert draft.record is not None
    assert current_ids(draft.record) == ["g-003", "g-002", "g-004", "g-001"]
    assert draft.record.goals[1] is closed
    assert draft.changes.kept == ("g-003", "g-002", "g-001") and draft.changes.reordered is True
    assert draft.goals_after == Counted(1, 4)


def test_retirement_is_one_way_and_keeps_every_field_of_the_goal() -> None:
    closed = stored_goal(2, check=closed_check())
    older = stored_goal(1, life=Retired("2026-12-10T00:00:00Z"))
    stored = stored_record(closed, stored_goal(3), older, next_id=6)

    draft = draft_of(
        {"goal_list": [kept_raw(stored.goals[1])], "retire": ["g-002"]}, stored, stored_charter()
    )

    assert draft.record is not None
    assert current_ids(draft.record) == ["g-003"]
    retired = draft.record.goals[1:]
    assert [goal.id for goal in retired] == ["g-001", "g-002"]
    assert retired[1] == replace(closed, life=Retired(NOW)) and retired[0] is older


def test_an_id_is_minted_from_next_id_and_never_reused_after_a_retirement() -> None:
    stored = stored_record(
        stored_goal(1), stored_goal(4, life=Retired("2026-12-10T00:00:00Z")), next_id=7
    )

    draft = draft_of(
        {"goal_list": [kept_raw(stored.goals[0]), goal_raw(8), goal_raw(9)]},
        stored,
        stored_charter(),
    )

    assert draft.record is not None
    assert current_ids(draft.record) == ["g-001", "g-007", "g-008"] and draft.record.next_id == 9


def test_a_record_carries_its_unknown_fields_through_a_revision() -> None:
    stored = stored_record(stored_goal(1), tags=["a"])

    draft = draft_of(
        {"goal_list": [kept_raw(stored.goals[0]), goal_raw(2)]}, stored, stored_charter()
    )

    assert draft.record is not None and draft.record.extra == {"tags": ["a"]}


def test_a_record_of_a_newer_schema_is_never_drafted_over() -> None:
    newer = replace(stored_record(stored_goal(1)), schema_version=2)

    with pytest.raises(ValueError, match="newer"):
        draft_of({}, newer, stored_charter())
    with pytest.raises(ValueError, match="newer"):
        draft_of({}, stored_record(stored_goal(1)), stored_charter(schema_version=2))


# --- problems ---------------------------------------------------------------------------------


def test_every_problem_is_reported_at_once_each_saying_where_what_and_how_to_fix() -> None:
    stored = stored_record(stored_goal(1))
    draft = draft_of(
        {
            "charter": charter_raw(summary="", covers=[f"c{n}" for n in range(13)]),
            "goal_list": [goal_raw(2, must_cite=["nowhere2099"], question="short")],
        },
        stored,
        stored_charter(),
    )

    assert set(kinds(draft)) == {
        "field_empty",
        "too_many_items",
        "must_cite_unknown",
        "goal_unaccounted",
    }
    assert all(p.kind in PROBLEM_KINDS and p.where and p.message and p.fix for p in draft.problems)
    assert draft.charter is None and draft.record is None and draft.would_change is False
    assert draft.goals_after == Counted(0, 1), "while problems stand the pass rate reads as stored"


def test_a_stored_charter_without_goals_reads_as_none_approved_while_problems_stand() -> None:
    draft = draft_of(
        {"goal_list": [goal_raw(1, must_cite=["nowhere2099"])]}, None, stored_charter()
    )

    assert kinds(draft) == ["must_cite_unknown"]
    assert draft.goals_after == NoneApproved()


# --- sequences ------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(8))
def test_over_any_sequence_of_approvals_ids_are_never_reused_and_kept_goals_never_change(
    seed: int,
) -> None:
    rng = random.Random(seed)
    record: GoalsRecord | None = None
    charter = None
    ever: set[str] = set()
    retired: set[str] = set()
    counter = 100
    for _ in range(6):
        current = [] if record is None else [g for g in record.goals if isinstance(g.life, Current)]
        rng.shuffle(current)
        keep_count = rng.randint(0, len(current))
        kept_goals, dropped = current[:keep_count], current[keep_count:]
        fresh = [goal_raw(counter + n) for n in range(rng.randint(0, 3))]
        counter += 10
        entries = [kept_raw(g) for g in kept_goals] + fresh
        rng.shuffle(entries)

        draft = draft_of(
            {"charter": charter_raw(), "goal_list": entries, "retire": [g.id for g in dropped]},
            record,
            charter,
        )

        assert draft.problems == (), draft.problems
        assert draft.record is not None and draft.charter is not None
        after = draft.record
        assert [g.id for g in after.goals if isinstance(g.life, Current)] == [
            e["id"] if "id" in e else mint_goal_id(goal_number(after.goals[i].id))
            for i, e in enumerate(entries)
        ]
        by_id = {g.id: g for g in kept_goals}
        assert all(
            g == by_id[g.id] for g in after.goals if g.id in by_id and isinstance(g.life, Current)
        )
        new_ids = {g.id for g in after.goals} - ever
        assert len(new_ids) == len(fresh) and all(goal_number(i) < after.next_id for i in new_ids)
        assert not retired & set(current_ids(after))
        assert {g.id for g in after.goals if isinstance(g.life, Retired)} >= retired | {
            g.id for g in dropped
        }
        assert after.next_id >= (record.next_id if record else 1)
        ever |= {g.id for g in after.goals}
        retired |= {g.id for g in dropped}
        record, charter = after, draft.charter


# --- the module's place ---------------------------------------------------------------------


def test_the_module_imports_only_the_standard_library_and_the_records_beneath_it() -> None:
    source = Path(approval.__file__).read_text(encoding="utf-8")
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert {name for name in imported if name.startswith("knotica")} <= {
        "knotica.core.errors",
        "knotica.core.goals.project",
        "knotica.core.goals.record",
        "knotica.core.principal",
    }
