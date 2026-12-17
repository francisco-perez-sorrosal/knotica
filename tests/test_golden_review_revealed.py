"""The golden review offers a closed goal's answered sibling beside the staging candidates."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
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
    goals_path,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    render_goals,
)
from knotica.core.golden_review import (
    REVIEWED_NAME,
    STAGING_NAME,
    load_golden_review,
)
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

TOPIC = "memory-core"
DATASETS = f"{TOPIC}/.knotica/datasets"
SIBLING = "Which fields does the paper keep for a stored workflow?"
STAGED = "What does the wiki say about retrieval?"


def evidence(*, answer: str = "It keeps the step's state.", truncated: bool = False) -> Evidence:
    return Evidence(
        at="2026-12-16T21:03:55Z",
        asked_at_commit="9f2b11e",
        requested_by=Principal("human", "owner", "cli"),
        model="claude-test-model",
        runner="compiled",
        answer=answer,
        answer_truncated=truncated,
        cited=("wang2024awm",),
        pages_used=("memory-core/awm.md",),
        unresolved=(),
        matched=("wang2024awm",),
        verdict="pass",
        reasons=(),
    )


def goal(number: int, check: CheckState, sibling: str) -> Goal:
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the workflow memory store, case {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(sibling),
        life=Current(),
        check=check,
    )


def revealed(answer: str = "It keeps the step's state.", truncated: bool = False) -> CheckState:
    sibling = Answered(evidence(answer=answer, truncated=truncated))
    return CheckState(2, 1, evidence(), Closed("2026-12-16T21:03:55Z", sibling))


def sealed() -> CheckState:
    return CheckState(0, 0, None, NeverClosed())


def unanswered() -> CheckState:
    return CheckState(2, 1, evidence(), Closed("2026-12-16T21:03:55Z", NotAnswered()))


def put(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def candidate(question: str) -> dict[str, object]:
    return {
        "question": question,
        "reference_answer": "Defined in the wiki.",
        "citations": [],
        "pages_used": [],
    }


def put_jsonl(vault: Path, name: str, *rows: dict[str, object]) -> None:
    put(vault, f"{DATASETS}/{name}", "".join(json.dumps(row) + "\n" for row in rows))


def put_goals(vault: Path, *goals: Goal) -> None:
    put(vault, goals_path(TOPIC), render_goals(GoalsRecord(1, 100, tuple(goals))))


def load(vault: Path) -> dict[str, object]:
    return load_golden_review(LocalFSStore(vault), vault, TOPIC)


def questions(loaded: dict[str, object]) -> list[str]:
    candidates = loaded["candidates"]
    assert isinstance(candidates, list)
    return [row["question"] for row in candidates]


def tree_digest(vault: Path) -> dict[str, str]:
    return {
        str(path.relative_to(vault)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    (tmp_path / TOPIC / ".knotica").mkdir(parents=True)
    put_jsonl(tmp_path, STAGING_NAME, candidate(STAGED))
    return tmp_path


def test_only_the_revealed_sibling_is_offered_after_the_staging_candidates(vault: Path) -> None:
    put_goals(
        vault,
        goal(1, revealed(), SIBLING),
        goal(2, sealed(), "A sealed sibling that nobody has seen yet?"),
        goal(3, unanswered(), "A sibling whose request failed at the close?"),
    )

    loaded = load(vault)

    assert questions(loaded) == [STAGED, SIBLING]
    offered = loaded["candidates"][1]
    assert offered == {
        "question": SIBLING,
        "reference_answer": "It keeps the step's state.",
        "citations": ["wang2024awm"],
        "pages_used": ["memory-core/awm.md"],
        "goal_sibling_of": "g-001",
        "answer_truncated": False,
    }


def test_a_sealed_or_unanswered_sibling_text_appears_nowhere_in_the_answer(vault: Path) -> None:
    put_goals(
        vault,
        goal(2, sealed(), "A sealed sibling that nobody has seen yet?"),
        goal(3, unanswered(), "A sibling whose request failed at the close?"),
    )

    serialized = json.dumps(load(vault))

    assert "sealed sibling" not in serialized
    assert "request failed" not in serialized


def test_a_truncated_sibling_answer_keeps_its_mark(vault: Path) -> None:
    put_goals(vault, goal(1, revealed(answer="Cut short", truncated=True), SIBLING))

    assert load(vault)["candidates"][1]["answer_truncated"] is True


def test_a_sibling_already_among_the_candidates_is_not_offered_twice(vault: Path) -> None:
    put_jsonl(vault, STAGING_NAME, candidate(STAGED), candidate(SIBLING))
    put_goals(vault, goal(1, revealed(), SIBLING))

    loaded = load(vault)

    assert questions(loaded) == [STAGED, SIBLING]
    assert "goal_sibling_of" not in loaded["candidates"][1]


def test_a_sibling_the_person_already_reviewed_is_not_offered_again(vault: Path) -> None:
    put_jsonl(vault, REVIEWED_NAME, candidate(f"  {SIBLING} "))
    put_goals(vault, goal(1, revealed(), SIBLING))

    loaded = load(vault)

    assert loaded["resumed"] is True
    assert questions(loaded) == [f"  {SIBLING} "]


def test_a_sibling_is_offered_into_a_resumed_review(vault: Path) -> None:
    put_jsonl(vault, REVIEWED_NAME, candidate(STAGED))
    put_goals(vault, goal(1, revealed(), SIBLING))

    loaded = load(vault)

    assert loaded["resumed"] is True
    assert questions(loaded) == [STAGED, SIBLING]


def test_a_topic_whose_review_cannot_load_keeps_the_missing_staging_refusal(vault: Path) -> None:
    (vault / DATASETS / STAGING_NAME).unlink()
    put_goals(vault, goal(1, revealed(), SIBLING))

    with pytest.raises(KnoticaError) as raised:
        load(vault)

    assert raised.value.code is ErrorCode.PAGE_NOT_FOUND


@pytest.mark.parametrize("stored", [None, "{not json"])
def test_a_topic_without_a_readable_goals_file_loads_as_at_the_base(
    vault: Path, stored: str | None
) -> None:
    if stored is not None:
        put(vault, goals_path(TOPIC), stored)

    loaded = load(vault)

    assert questions(loaded) == [STAGED]


def test_the_offered_sibling_gets_its_pages_resolved_like_any_candidate(vault: Path) -> None:
    put(vault, f"{TOPIC}/awm.md", "# Agent workflow memory\n")
    put_goals(vault, goal(1, revealed(), SIBLING))

    pages = load(vault)["pages"]

    assert pages["memory-core/awm.md"]["exists"] is True


def test_the_added_and_displaced_summary_ignores_the_offered_sibling(vault: Path) -> None:
    put_goals(vault, goal(1, revealed(), SIBLING))

    diff = load(vault)["diff"]

    assert diff["added"] == [STAGED]


def test_loading_the_review_writes_nothing(vault: Path) -> None:
    put_jsonl(vault, "qa.jsonl", {"query": "anything", "answer": "x"})
    put_goals(vault, goal(1, revealed(), SIBLING))
    before = tree_digest(vault)

    load(vault)

    assert tree_digest(vault) == before
