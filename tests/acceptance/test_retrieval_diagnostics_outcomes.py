"""Acceptance: each question's outcome, the cause of a lost mark, and agreement with the classifier.

A question lost marks when either of its two grades is below 1. It gets exactly one
outcome, the first that applies: ``full_marks`` (full marks, recall 1 or null),
``missed_without_loss`` (full marks, recall below 1), ``unclassified`` (lost marks,
recall null), ``knowledge_absent`` (lost marks, none of its cited pages exists at the
generation's own commit), ``synthesis_wrong`` (lost marks, a cited page is in its
trace), ``not_retrieved`` (otherwise). The loop's fault classifier, read on the same
manifest and the same vault, never disagrees: each class it gives maps to one outcome.

The generated scenarios draw their questions from a seeded generator, so every run
draws the same ones; the expected values are computed by hand from the rules above,
in this file, never from knotica.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from drivers.diagnostics import (
    Delta,
    Question,
    commit_corpus,
    commit_generation,
    commit_page,
    diagnostics,
    fault_classes,
    generation_detail,
    manifest,
    record_generation,
    rows_by_id,
    source,
)

A, B, C = "page-a", "page-b", "page-c"
GONE, GONE_TOO = "page-never-written", "page-not-yet-written"

CAUSES = ("knowledge_absent", "not_retrieved", "synthesis_wrong", "unclassified")

EDGES = [
    pytest.param(
        Question("citations-just-short", cites=(A,), trace=(A,), citation_validity=0.999),
        "synthesis_wrong",
        id="accuracy-1-citations-0.999",
    ),
    pytest.param(
        Question("answer-just-short", cites=(A,), trace=(A,), qa_accuracy=0.999),
        "synthesis_wrong",
        id="accuracy-0.999-citations-1",
    ),
    pytest.param(
        Question("half-found-full-marks", cites=(A, B), trace=(A, C)),
        "missed_without_loss",
        id="full-marks-recall-0.5",
    ),
    pytest.param(Question("all-found", cites=(A,), trace=(C, A)), "full_marks", id="full-marks"),
    pytest.param(Question("cites-none", trace=(A,)), "full_marks", id="full-marks-no-cited-page"),
    pytest.param(
        Question("no-record-full", cites=(A,), trace=(C,), has_golden_record=False),
        "full_marks",
        id="full-marks-no-golden-record",
    ),
    pytest.param(
        Question("lost-cites-none", trace=(A,), qa_accuracy=0.5),
        "unclassified",
        id="lost-no-cited-page",
    ),
    pytest.param(
        Question("lost-no-record", cites=(A,), trace=(A,), has_golden_record=False, qa_accuracy=0),
        "unclassified",
        id="lost-no-golden-record",
    ),
    pytest.param(
        Question("one-absent-one-unretrieved", cites=(GONE, B), trace=(C,), qa_accuracy=0.5),
        "not_retrieved",
        id="one-cited-absent-the-other-present-not-in-trace",
    ),
    pytest.param(
        Question("all-absent-named", cites=(GONE, GONE_TOO), trace=(GONE,), qa_accuracy=0.5),
        "knowledge_absent",
        id="every-cited-absent-trace-holds-a-name",
    ),
    pytest.param(
        Question("present-not-retrieved", cites=(B,), trace=(A, C), qa_accuracy=0.5),
        "not_retrieved",
        id="lost-cited-present-none-retrieved",
    ),
    pytest.param(
        Question("partial-hit", cites=(A, B), trace=(B, C), qa_accuracy=0.5),
        "synthesis_wrong",
        id="lost-one-of-two-retrieved",
    ),
]

EDGE_QUESTIONS = [param.values[0] for param in EDGES]
ABSENT_AT_COMMIT = (GONE, GONE_TOO)


@pytest.fixture
def edges(vault_config: Path, template_vault: Path) -> Path:
    record_generation(template_vault, 1, EDGE_QUESTIONS, absent=ABSENT_AT_COMMIT)
    return template_vault


# ---------------------------------------------------------------------------
# The outcome of each question, at its edges
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("question", "outcome"), EDGES)
def test_each_question_gets_the_first_outcome_its_scores_trace_and_pages_call_for(
    question: Question, outcome: str, edges: Path
) -> None:
    assert rows_by_id(1)[question.id]["outcome"] == outcome


def test_a_question_lists_the_cited_pages_absent_at_its_generations_commit(edges: Path) -> None:
    row = rows_by_id(1)["one-absent-one-unretrieved"]

    assert row["absent_pages"] == [GONE], row


def test_a_question_whose_cited_pages_all_exist_lists_no_absent_page(edges: Path) -> None:
    assert rows_by_id(1)["present-not-retrieved"]["absent_pages"] == []


def test_a_generation_counts_each_cause_and_its_share_of_the_lost_marks(edges: Path) -> None:
    summary = diagnostics()["generations"][0]

    assert (summary["lost_marks"], summary["missed_without_loss"]) == (8, 1), summary
    assert summary["causes"] == {
        "knowledge_absent": 1,
        "not_retrieved": 2,
        "synthesis_wrong": 3,
        "unclassified": 2,
    }
    assert summary["shares"] == pytest.approx(
        {
            "knowledge_absent": 1 / 8,
            "not_retrieved": 2 / 8,
            "synthesis_wrong": 3 / 8,
            "unclassified": 2 / 8,
        }
    )


def test_a_page_ingested_after_an_evaluation_does_not_rewrite_that_evaluations_cause(
    vault_config: Path, template_vault: Path
) -> None:
    question = Question("ingested-later", cites=(GONE,), trace=(A, B), qa_accuracy=0.5)
    record_generation(template_vault, 1, [question], absent=(GONE,))
    commit_page(template_vault, GONE)

    row = rows_by_id(1)["ingested-later"]

    assert (row["outcome"], row["absent_pages"]) == ("knowledge_absent", [GONE]), row


# ---------------------------------------------------------------------------
# Generated questions: exactly one outcome, the first that applies
# ---------------------------------------------------------------------------

UNIVERSE = tuple(f"page-{letter}" for letter in "pqrstu")
SOURCES = (source("gen-one"), source("gen-two"))
GRADES = (1.0, 1.0, 1.0, 0.999, 0.5, 0.0)
SEEDS = range(12)


@dataclass(frozen=True)
class Drawn:
    questions: list[Question]
    present: tuple[str, ...]

    @property
    def absent(self) -> tuple[str, ...]:
        return tuple(page for page in UNIVERSE if page not in self.present)


def draw(seed: int, *, with_deltas: bool = False) -> Drawn:
    """Eight questions over a small universe of pages, some of them absent at the commit."""
    rng = random.Random(seed)
    present = tuple(page for page in UNIVERSE if rng.random() < 0.6)
    questions = [_drawn_question(rng, index, with_deltas) for index in range(8)]
    if with_deltas:
        questions[0] = Question(
            questions[0].id,
            cites=questions[0].cites,
            trace=questions[0].trace,
            qa_accuracy=0.5,
            delta=Delta(1.0, 1.0),
        )
    return Drawn(questions, present)


def _drawn_question(rng: random.Random, index: int, with_deltas: bool) -> Question:
    newly_frozen = with_deltas and rng.random() < 0.15
    delta = (
        Delta(
            rng.choice(GRADES),
            rng.choice(GRADES),
            pages_added=tuple(rng.sample(UNIVERSE, rng.randint(0, 2))),
            pages_removed=tuple(rng.sample(UNIVERSE, rng.randint(0, 2))),
        )
        if with_deltas and not newly_frozen
        else None
    )
    return Question(
        f"drawn-{index}",
        cites=tuple(rng.choices(UNIVERSE, k=rng.randint(0, 2))),
        trace=tuple(rng.sample(UNIVERSE + SOURCES, rng.randint(1, 5))),
        qa_accuracy=rng.choice(GRADES),
        citation_validity=rng.choice(GRADES),
        has_golden_record=rng.random() > 0.1,
        delta=delta,
        newly_frozen=newly_frozen,
    )


def expected_row(question: Question, absent: Sequence[str]) -> dict[str, Any]:
    """A row computed by hand from the rules of recall, rank and outcome."""
    cited = sorted(set(question.cites)) if question.has_golden_record else []
    recall: float | None = None
    rank: int | None = None
    reciprocal_rank: float | None = None
    if cited:
        recall = sum(page in question.trace for page in cited) / len(cited)
        hits = [position for position, entry in enumerate(question.trace, 1) if entry in cited]
        rank = hits[0] if hits else None
        reciprocal_rank = 1 / rank if rank else 0.0
    return {
        "id": question.id,
        "cited_pages": cited,
        "absent_pages": sorted(page for page in cited if page in absent),
        "trace": list(question.trace),
        "recall": _rounded(recall),
        "rank": rank,
        "reciprocal_rank": _rounded(reciprocal_rank),
        "outcome": _expected_outcome(question, cited, recall, absent),
    }


def _expected_outcome(
    question: Question, cited: Sequence[str], recall: float | None, absent: Sequence[str]
) -> str:
    lost = question.qa_accuracy < 1 or question.citation_validity < 1
    if not lost:
        return "full_marks" if recall is None or recall == 1 else "missed_without_loss"
    if recall is None:
        return "unclassified"
    if all(page in absent for page in cited):
        return "knowledge_absent"
    if any(page in question.trace for page in cited):
        return "synthesis_wrong"
    return "not_retrieved"


def expected_summary(drawn: Drawn) -> dict[str, Any]:
    rows = [expected_row(question, drawn.absent) for question in drawn.questions]
    outcomes = [row["outcome"] for row in rows]
    scored = [row for row in rows if row["recall"] is not None]
    lost = sum(outcome in CAUSES for outcome in outcomes)
    causes = {cause: outcomes.count(cause) for cause in CAUSES}
    return {
        "k": max(len(question.trace) for question in drawn.questions),
        "questions": len(rows),
        "recall": _rounded(_mean([row["recall"] for row in scored])),
        "mean_reciprocal_rank": _rounded(_mean([row["reciprocal_rank"] for row in scored])),
        "lost_marks": lost,
        "causes": causes,
        "shares": {cause: _rounded(n / lost) for cause, n in causes.items()} if lost else None,
        "missed_without_loss": outcomes.count("missed_without_loss"),
    }


def reported_rows(generation: int) -> list[dict[str, Any]]:
    """The rows the diagnostic reports, in the comparable form ``expected_row`` writes."""
    return [
        {
            "id": row["id"],
            "cited_pages": sorted(row["cited_pages"]),
            "absent_pages": sorted(row["absent_pages"]),
            "trace": row["trace"],
            "recall": _rounded(row["recall"]),
            "rank": row["rank"],
            "reciprocal_rank": _rounded(row["reciprocal_rank"]),
            "outcome": row["outcome"],
        }
        for row in generation_detail(generation)["per_question"]
    ]


def reported_summary() -> dict[str, Any]:
    summary = diagnostics()["generations"][0]
    shares = summary["shares"]
    return {
        "k": summary["k"],
        "questions": summary["questions"],
        "recall": _rounded(summary["recall"]),
        "mean_reciprocal_rank": _rounded(summary["mean_reciprocal_rank"]),
        "lost_marks": summary["lost_marks"],
        "causes": summary["causes"],
        "shares": {c: _rounded(v) for c, v in shares.items()} if shares is not None else None,
        "missed_without_loss": summary["missed_without_loss"],
    }


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 9)


def record_drawn(vault: Path, drawn: Drawn, generation: int = 1) -> dict[str, Any]:
    corpus = commit_corpus(vault, drawn.questions, absent=drawn.absent, present=drawn.present)
    recorded = manifest(generation, drawn.questions, corpus)
    commit_generation(vault, generation, recorded)
    return recorded


@pytest.mark.parametrize("seed", SEEDS)
def test_every_generated_question_gets_the_rows_a_hand_computation_gives(
    seed: int, vault_config: Path, template_vault: Path
) -> None:
    drawn = draw(seed)
    record_drawn(template_vault, drawn)

    assert reported_rows(1) == [expected_row(q, drawn.absent) for q in drawn.questions]


@pytest.mark.parametrize("seed", SEEDS)
def test_every_generated_generation_summarises_its_rows_as_a_hand_computation_does(
    seed: int, vault_config: Path, template_vault: Path
) -> None:
    drawn = draw(seed)
    record_drawn(template_vault, drawn)

    assert reported_summary() == expected_summary(drawn)


# ---------------------------------------------------------------------------
# Agreement with the loop's fault classifier
# ---------------------------------------------------------------------------

OUTCOME_OF_CLASS = {
    "genuine_gap": "knowledge_absent",
    "retrieval_fault": "not_retrieved",
    "dilution": "not_retrieved",
    "generation_fault": "synthesis_wrong",
    "unclassified": "unclassified",
}

REGRESSED = Delta(1.0, 1.0)
ONE_PER_CLASS = [
    pytest.param(
        Question("gap", cites=(GONE,), trace=(C,), qa_accuracy=0.25, delta=REGRESSED),
        "genuine_gap",
        id="genuine_gap",
    ),
    pytest.param(
        Question("unretrieved", cites=(B,), trace=(C,), qa_accuracy=0.25, delta=REGRESSED),
        "retrieval_fault",
        id="retrieval_fault",
    ),
    pytest.param(
        Question(
            "displaced",
            cites=(A,),
            trace=(C, source("displacing")),
            qa_accuracy=0.25,
            delta=Delta(1.0, 1.0, pages_added=(C,), pages_removed=(A,)),
        ),
        "dilution",
        id="dilution",
    ),
    pytest.param(
        Question("misread", cites=(B,), trace=(B,), qa_accuracy=0.25, delta=REGRESSED),
        "generation_fault",
        id="generation_fault",
    ),
    pytest.param(
        Question("uncited", trace=(C,), qa_accuracy=0.25, delta=REGRESSED),
        "unclassified",
        id="unclassified",
    ),
]

CLASS_QUESTIONS = [param.values[0] for param in ONE_PER_CLASS]


@pytest.fixture
def regressed(vault_config: Path, template_vault: Path) -> dict[str, str]:
    """A regressed generation holding one question of each class; the classes the classifier gave."""
    corpus = commit_corpus(template_vault, CLASS_QUESTIONS, absent=(GONE,))
    recorded = manifest(5, CLASS_QUESTIONS, corpus)
    commit_generation(template_vault, 5, recorded)
    return fault_classes(template_vault, 5, recorded)


@pytest.mark.parametrize(("question", "fault_class"), ONE_PER_CLASS)
def test_a_question_the_classifier_classifies_gets_the_outcome_its_class_maps_to(
    question: Question, fault_class: str, regressed: dict[str, str]
) -> None:
    assert regressed.get(question.id) == fault_class, (
        f"the fixture must make the classifier give {fault_class}: {regressed}"
    )

    assert rows_by_id(5)[question.id]["outcome"] == OUTCOME_OF_CLASS[fault_class]


def disagreements(classes: dict[str, str], rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Each classified question whose outcome is not the one its class maps to."""
    return {
        qa_id: (fault_class, rows[qa_id]["outcome"])
        for qa_id, fault_class in classes.items()
        if rows[qa_id]["outcome"] != OUTCOME_OF_CLASS[fault_class]
    }


@pytest.mark.parametrize("seed", SEEDS)
def test_the_diagnostic_never_contradicts_the_classifier_on_generated_regressions(
    seed: int, vault_config: Path, template_vault: Path
) -> None:
    drawn = draw(seed, with_deltas=True)
    recorded = record_drawn(template_vault, drawn, generation=5)
    classes = fault_classes(template_vault, 5, recorded)
    assert classes, "every drawn regression classifies at least its first question"

    assert disagreements(classes, rows_by_id(5)) == {}
