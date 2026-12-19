"""The verdict rule and the moves of a goal's check state."""

from __future__ import annotations

import ast
import random
import unicodedata
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest

from knotica.core.goals import verdict as goals_verdict
from knotica.core.goals.record import (
    Answered,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    NeverClosed,
    NotAnswered,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    parse_goals,
    render_goals,
)
from knotica.core.goals.verdict import (
    ANSWER_CAP,
    Decision,
    Effect,
    advance,
    cap_answer,
    decide,
)
from knotica.core.principal import Principal

OWNER = Principal("human", "owner", "cli")
STORED = ("wang2024awm", "other2023notes", "third2021study")
MUST_CITE = ("wang2024awm", "third2021study")


def evidence_of(decision: Decision, at: str = "2026-12-16T21:03:55Z", **changes: Any) -> Evidence:
    fields: dict[str, Any] = {
        "at": at,
        "asked_at_commit": "9f2b11e",
        "requested_by": OWNER,
        "model": "claude-test-model",
        "runner": "compiled",
        "answer": "An answer.",
        "answer_truncated": False,
        "cited": (),
        "pages_used": (),
        "unresolved": decision.unresolved,
        "matched": decision.matched,
        "verdict": decision.verdict,
        "reasons": decision.reasons,
    }
    fields.update(changes)
    return Evidence(**fields)


def passing(at: str = "2026-12-16T21:03:55Z") -> Evidence:
    cited = ("wang2024awm",)
    return evidence_of(decide(cited, MUST_CITE, STORED), at, cited=cited)


def failing(at: str = "2026-12-16T21:03:55Z") -> Evidence:
    return evidence_of(decide((), MUST_CITE, STORED), at)


def fresh() -> CheckState:
    return CheckState(0, 0, None, NeverClosed())


def sibling_answer() -> Answered:
    return Answered(passing("2026-12-16T21:03:57Z"))


# --- the verdict rule, at its edges ------------------------------------------------------


@pytest.mark.parametrize(
    ("cited", "verdict", "reasons", "unresolved", "matched"),
    [
        pytest.param((), "fail", ("no_citations",), (), (), id="no-citation"),
        pytest.param(
            ("invented2099key", "wang2024awm"),
            "fail",
            ("unresolved_citation",),
            ("invented2099key",),
            ("wang2024awm",),
            id="unresolved-key-beside-a-valid-one-of-must-cite",
        ),
        pytest.param(
            ("WANG2024AWM",),
            "fail",
            ("unresolved_citation", "must_cite_not_cited"),
            ("WANG2024AWM",),
            (),
            id="a-stored-name-in-another-letter-case",
        ),
        pytest.param(
            ("other2023notes",),
            "fail",
            ("must_cite_not_cited",),
            (),
            (),
            id="a-stored-source-that-is-not-in-must-cite",
        ),
        pytest.param(
            ("wang2024awm", "wang2024awm"),
            "pass",
            (),
            (),
            ("wang2024awm",),
            id="a-key-cited-twice-counts-once",
        ),
        pytest.param(
            ("other2023notes", "third2021study"),
            "pass",
            (),
            (),
            ("third2021study",),
            id="one-must-cite-key-among-other-stored-ones",
        ),
        pytest.param(
            ("third2021study", "wang2024awm"),
            "pass",
            (),
            (),
            ("wang2024awm", "third2021study"),
            id="matched-follows-the-order-of-must-cite",
        ),
        pytest.param(
            ("ghost1", "ghost2", "ghost1"),
            "fail",
            ("unresolved_citation", "must_cite_not_cited"),
            ("ghost1", "ghost2"),
            (),
            id="each-unresolved-key-once-in-the-order-first-cited",
        ),
    ],
)
def test_the_verdict_and_its_reasons_at_their_edges(
    cited: tuple[str, ...],
    verdict: str,
    reasons: tuple[str, ...],
    unresolved: tuple[str, ...],
    matched: tuple[str, ...],
) -> None:
    decision = decide(cited, MUST_CITE, STORED)

    assert (decision.verdict, decision.reasons, decision.unresolved, decision.matched) == (
        verdict,
        reasons,
        unresolved,
        matched,
    )


def test_a_name_that_differs_only_in_unicode_form_is_not_the_stored_name() -> None:
    composed = unicodedata.normalize("NFC", "cafénotes")
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed

    decision = decide((decomposed,), (composed,), (composed,))

    assert decision.verdict == "fail"
    assert decision.unresolved == (decomposed,)


def test_no_citation_reports_no_other_reason_even_when_nothing_could_match() -> None:
    decision = decide((), MUST_CITE, ())

    assert decision.reasons == ("no_citations",)
    assert decision.unresolved == () and decision.matched == ()


def test_a_must_cite_key_that_is_no_longer_stored_does_not_count_as_valid() -> None:
    decision = decide(("wang2024awm",), MUST_CITE, ("other2023notes",))

    assert decision.reasons == ("unresolved_citation", "must_cite_not_cited")
    assert decision.verdict == "fail"


def test_the_stored_names_may_be_given_as_any_collection_and_are_not_consumed() -> None:
    names = list(STORED)

    assert decide(("wang2024awm",), MUST_CITE, names).verdict == "pass"
    assert decide(("wang2024awm",), MUST_CITE, tuple(names)).verdict == "pass"
    assert decide(("wang2024awm",), MUST_CITE, frozenset(names)).verdict == "pass"
    assert names == list(STORED)


def expected_reasons(cited: Sequence[str], must_cite: Sequence[str], stored: set[str]) -> list[str]:
    """The rule restated from its words: the conditions that fail, in their order."""
    if not cited:
        return ["no_citations"]
    reasons = []
    if any(key not in stored for key in cited):
        reasons.append("unresolved_citation")
    if not any(key in must_cite and key in stored for key in cited):
        reasons.append("must_cite_not_cited")
    return reasons


@pytest.mark.parametrize("seed", range(40))
def test_the_verdict_follows_from_the_citations_must_cite_and_stored_names_alone(seed: int) -> None:
    rng = random.Random(seed)
    pool = [*STORED, "ghost2099none", "WANG2024AWM", "Wang2024awm", "café", "café"]
    stored = set(rng.sample(pool, rng.randint(0, 5)))
    must_cite = tuple(rng.sample(pool, rng.randint(1, 4)))
    cited = tuple(rng.choices(pool, k=rng.randint(0, 5)))

    decision = decide(cited, must_cite, stored)

    assert list(decision.reasons) == expected_reasons(cited, must_cite, stored), (cited, must_cite)
    assert (decision.verdict == "pass") is (decision.reasons == ())
    if cited:
        assert set(decision.unresolved) == {key for key in cited if key not in stored}
        assert set(decision.matched) == {key for key in must_cite if key in cited}
        assert len(set(decision.unresolved)) == len(decision.unresolved)


@pytest.mark.parametrize("seed", range(10))
def test_every_evidence_a_decision_yields_passes_the_records_own_consistency_check(
    seed: int,
) -> None:
    rng = random.Random(seed)
    pool = [*STORED, "ghost2099none"]
    cited = tuple(rng.choices(pool, k=rng.randint(0, 4)))
    decision = decide(cited, MUST_CITE, STORED)
    state = CheckState(
        1,
        1 if decision.verdict == "pass" else 0,
        evidence_of(decision, cited=cited),
        Closed("2026-12-16T21:03:55Z", NotAnswered())
        if decision.verdict == "pass"
        else NeverClosed(),
    )
    goal = Goal(
        id=mint_goal_id(1),
        question=parse_goal_text("What does the workflow memory store for each step?"),
        must_cite=tuple(parse_citation_key(key) for key in MUST_CITE),
        sibling=parse_goal_text("Which per-step fields does the workflow memory keep?"),
        life=Current(),
        check=state,
    )
    record = GoalsRecord(1, 2, (goal,))

    assert parse_goals(render_goals(record)) == record


# --- the moves of a goal's check state ---------------------------------------------------


def test_a_first_pass_closes_the_goal_and_stores_the_sibling_beside_it() -> None:
    sibling = sibling_answer()
    first = passing("2026-12-16T21:03:55Z")

    state, effect = advance(fresh(), first, sibling)

    assert effect == "closed"
    assert state == CheckState(1, 1, first, Closed("2026-12-16T21:03:55Z", sibling))
    assert state.passes


def test_a_first_pass_whose_sibling_was_not_answered_still_closes_the_goal() -> None:
    state, effect = advance(fresh(), passing(), NotAnswered())

    assert effect == "closed"
    assert state.closure == Closed("2026-12-16T21:03:55Z", NotAnswered())


def test_a_failing_first_check_leaves_the_goal_open_and_counts_the_check() -> None:
    state, effect = advance(fresh(), failing(), None)

    assert effect == "stayed_open"
    assert state == CheckState(1, 0, failing(), NeverClosed())
    assert not state.passes


def test_a_failure_after_a_failure_stays_open_and_a_late_first_pass_closes_at_that_time() -> None:
    state, _ = advance(fresh(), failing("2026-12-16T21:00:00Z"), None)
    state, effect = advance(state, failing("2026-12-16T21:10:00Z"), None)
    assert effect == "stayed_open" and state.checks_run == 2

    state, effect = advance(state, passing("2026-12-16T21:20:00Z"), sibling_answer())

    assert effect == "closed"
    assert state.closure == Closed("2026-12-16T21:20:00Z", sibling_answer())
    assert (state.checks_run, state.checks_passed) == (3, 1)


def test_a_failure_reopens_a_closed_goal_and_keeps_its_first_close_and_sibling() -> None:
    closed, _ = advance(fresh(), passing("2026-12-16T21:00:00Z"), sibling_answer())

    state, effect = advance(closed, failing("2026-12-16T22:00:00Z"), None)

    assert effect == "reopened"
    assert not state.passes
    assert state.closure == closed.closure
    assert (state.checks_run, state.checks_passed) == (2, 1)
    assert state.last_check == failing("2026-12-16T22:00:00Z")


def test_a_pass_after_a_reopening_closes_again_without_touching_the_first_close() -> None:
    closed, _ = advance(fresh(), passing("2026-12-16T21:00:00Z"), sibling_answer())
    reopened, _ = advance(closed, failing("2026-12-16T22:00:00Z"), None)

    state, effect = advance(reopened, passing("2026-12-16T23:00:00Z"), None)

    assert effect == "closed"
    assert state.passes
    assert state.closure == closed.closure
    assert (state.checks_run, state.checks_passed) == (3, 2)


def test_a_pass_of_a_goal_that_already_passes_stays_closed() -> None:
    closed, _ = advance(fresh(), passing("2026-12-16T21:00:00Z"), sibling_answer())

    state, effect = advance(closed, passing("2026-12-16T22:00:00Z"), None)

    assert effect == "stayed_closed"
    assert state.closure == closed.closure
    assert state.last_check == passing("2026-12-16T22:00:00Z")


def test_a_sibling_that_fails_its_own_verdict_does_not_change_whether_the_goal_passes() -> None:
    failed_sibling = Answered(failing("2026-12-16T21:03:57Z"))

    state, effect = advance(fresh(), passing(), failed_sibling)

    assert effect == "closed" and state.passes
    assert state.closure == Closed("2026-12-16T21:03:55Z", failed_sibling)


@pytest.mark.parametrize(
    ("state_name", "verdict", "sibling"),
    [
        pytest.param("never-closed", "pass", None, id="a-first-pass-without-a-sibling"),
        pytest.param("never-closed", "fail", NotAnswered(), id="a-failure-with-a-sibling"),
        pytest.param("closed", "pass", NotAnswered(), id="a-later-pass-with-a-sibling"),
        pytest.param("closed", "fail", NotAnswered(), id="a-later-failure-with-a-sibling"),
    ],
)
def test_a_sibling_is_required_at_a_first_pass_and_refused_at_every_other_check(
    state_name: str, verdict: str, sibling: NotAnswered | None
) -> None:
    state = fresh()
    if state_name == "closed":
        state, _ = advance(state, passing(), NotAnswered())

    with pytest.raises(ValueError, match="sibling"):
        advance(state, passing() if verdict == "pass" else failing(), sibling)


def test_the_state_given_is_never_changed_by_a_move() -> None:
    before = fresh()

    advance(before, passing(), sibling_answer())

    assert before == fresh()


def test_the_moves_keep_the_records_own_consistency_checks_satisfied() -> None:
    state = fresh()
    for check in (failing(), passing(), failing(), passing()):
        sibling = (
            sibling_answer() if state.closure == NeverClosed() and check.verdict == "pass" else None
        )
        state, _ = advance(state, check, sibling)
        goal = Goal(
            id=mint_goal_id(1),
            question=parse_goal_text("What does the workflow memory store for each step?"),
            must_cite=(parse_citation_key("wang2024awm"),),
            sibling=parse_goal_text("Which per-step fields does the workflow memory keep?"),
            life=Current(),
            check=state,
        )
        record = GoalsRecord(1, 2, (goal,))
        assert parse_goals(render_goals(record)) == record


@pytest.mark.parametrize("seed", range(30))
def test_over_any_run_of_checks_the_first_close_never_changes_and_the_counters_count(
    seed: int,
) -> None:
    rng = random.Random(seed)
    state = fresh()
    first_close: Closed | None = None
    ran = passed = 0

    for index in range(rng.randint(1, 12)):
        at = f"2026-12-16T21:{index:02d}:00Z"
        check = passing(at) if rng.random() < 0.5 else failing(at)
        was_passing = state.passes
        needs_sibling = state.closure == NeverClosed() and check.verdict == "pass"
        sibling = (
            (sibling_answer() if rng.random() < 0.5 else NotAnswered()) if needs_sibling else None
        )

        state, effect = advance(state, check, sibling)

        ran += 1
        passed += check.verdict == "pass"
        assert (state.checks_run, state.checks_passed) == (ran, passed)
        assert state.passes is (check.verdict == "pass")
        assert state.last_check is check
        assert (
            effect
            == {
                (False, True): "closed",
                (True, False): "reopened",
                (False, False): "stayed_open",
                (True, True): "stayed_closed",
            }[(was_passing, state.passes)]
        )
        if first_close is None and isinstance(state.closure, Closed):
            first_close = state.closure
            assert first_close.closed_at == at
        if first_close is not None:
            assert state.closure is first_close


# --- the stored answer -------------------------------------------------------------------


def test_an_answer_within_the_cap_is_stored_whole_and_unmarked() -> None:
    assert cap_answer("A short answer.") == ("A short answer.", False)
    assert cap_answer("") == ("", False)
    exact = "word " * 399 + "words"
    assert len(exact) == ANSWER_CAP
    assert cap_answer(exact) == (exact, False)


def test_a_longer_answer_is_cut_at_the_last_whitespace_within_the_cap_and_marked() -> None:
    text = "xx" + "word " * 500

    stored, truncated = cap_answer(text)

    assert truncated
    assert len(stored) <= ANSWER_CAP
    assert text.startswith(stored)
    assert stored == "xx" + "word " * 398 + "word"


def test_an_answer_with_no_whitespace_within_the_cap_is_cut_at_the_cap() -> None:
    stored, truncated = cap_answer("x" * (ANSWER_CAP + 50))

    assert (stored, truncated) == ("x" * ANSWER_CAP, True)


def test_a_word_that_ends_exactly_at_the_cap_is_kept_whole() -> None:
    text = "y" * (ANSWER_CAP - 4) + "word" + " tail of the answer"

    stored, truncated = cap_answer(text)

    assert truncated
    assert stored == "y" * (ANSWER_CAP - 4) + "word"


def test_the_cap_counts_code_points_not_bytes_or_utf16_units() -> None:
    astral = "\U0001f600" * ANSWER_CAP

    assert cap_answer(astral) == (astral, False)
    stored, truncated = cap_answer(astral + "\U0001f600")
    assert truncated and stored == astral


def test_a_cut_never_leaves_trailing_whitespace_or_an_empty_answer() -> None:
    stored, _ = cap_answer("word" + " " * (ANSWER_CAP + 10) + "tail")
    assert stored == "word"

    stored, truncated = cap_answer(" " * (ANSWER_CAP + 10))
    assert truncated and stored == " " * ANSWER_CAP


@pytest.mark.parametrize("seed", range(30))
def test_a_stored_answer_is_a_prefix_within_the_cap_and_is_marked_exactly_when_cut(
    seed: int,
) -> None:
    rng = random.Random(seed)
    alphabet = "ab cd\n\té\U0001f600"
    text = "".join(rng.choices(alphabet, k=rng.randint(0, ANSWER_CAP * 2)))

    stored, truncated = cap_answer(text)

    assert text.startswith(stored)
    assert len(stored) <= ANSWER_CAP
    assert truncated is (len(text) > ANSWER_CAP)
    if not truncated:
        assert stored == text
    elif len(text) > ANSWER_CAP:
        assert stored


# --- the closed sets and the module's place ----------------------------------------------


def test_the_effects_are_the_four_moves_a_recorded_check_can_make() -> None:
    assert set(get_args(Effect)) == {"closed", "reopened", "stayed_open", "stayed_closed"}


def test_the_decision_is_an_immutable_value() -> None:
    decision = decide((), MUST_CITE, STORED)

    with pytest.raises(AttributeError):
        decision.verdict = "pass"  # type: ignore[misc]
    assert replace(decision, verdict="fail") == decision


def test_the_verdict_module_imports_only_the_standard_library_and_the_record() -> None:
    tree = ast.parse(Path(goals_verdict.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("knotica")
    }

    assert imported == {"knotica.core.goals.record"}
