"""Acceptance: recall at k and reciprocal rank of each question, and a generation's means.

A question's cited pages are the distinct names its golden record's ``pages_used``
lists, in the golden set its generation was scored on; its trace is the manifest's
``pages`` for it, in order. Recall is the share of its cited pages found anywhere in
the trace; its rank is the 1-based position of the first trace entry equal to a cited
page, and only that first hit counts. These scenarios record evaluations by hand and
compare what ``improve action=diagnostics_read`` reports with a computation done by
hand from those records.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.diagnostics import (
    Question,
    commit_corpus,
    commit_generation,
    diagnostics,
    generation_detail,
    manifest,
    record_generation,
    rows_by_id,
    source,
)

A, B, C, D, E = "page-a", "page-b", "page-c", "page-d", "page-e"
S1, S2 = source("first-source"), source("second-source")

#: Every question scores full marks, so nothing here depends on how losses are told apart.
HAND_COMPUTED = [
    pytest.param(Question("one-at-1", cites=(A,), trace=(A, B, C, S1, S2)), 1.0, 1, 1.0, id="1st"),
    pytest.param(Question("one-at-2", cites=(A,), trace=(B, A, C, S1, S2)), 1.0, 2, 0.5, id="2nd"),
    pytest.param(
        Question("one-at-3", cites=(A,), trace=(B, C, A, S1, S2)), 1.0, 3, 1 / 3, id="3rd"
    ),
    pytest.param(
        Question("two-cited-one-found", cites=(A, D), trace=(B, D, C, S1)),
        0.5,
        2,
        0.5,
        id="two-cited-one-found",
    ),
    pytest.param(
        Question("found-twice", cites=(A, E), trace=(A, C, A)),
        0.5,
        1,
        1.0,
        id="a-cited-page-twice-in-the-trace",
    ),
    pytest.param(
        Question("cited-twice", cites=(A, A), trace=(B, A)),
        1.0,
        2,
        0.5,
        id="a-page-cited-twice",
    ),
    pytest.param(
        Question("sources-only", cites=(A,), trace=(S1, S2)),
        0.0,
        None,
        0.0,
        id="a-trace-of-sources-only",
    ),
    pytest.param(
        Question("case-differs", cites=(A,), trace=("Page-A", B)),
        0.0,
        None,
        0.0,
        id="names-compared-exactly",
    ),
    pytest.param(Question("cites-nothing", trace=(A, B)), None, None, None, id="cites-no-page"),
    pytest.param(
        Question("no-record", cites=(A,), trace=(A,), has_golden_record=False),
        None,
        None,
        None,
        id="no-golden-record",
    ),
]

QUESTIONS = [param.values[0] for param in HAND_COMPUTED]

#: Over the eight questions whose recall is not null.
GENERATION_RECALL = (1 + 1 + 1 + 0.5 + 0.5 + 1 + 0 + 0) / 8
GENERATION_MRR = (1 + 0.5 + 1 / 3 + 0.5 + 1 + 0.5 + 0 + 0) / 8
LONGEST_TRACE = 5


@pytest.fixture
def measured(vault_config: Path, template_vault: Path) -> Path:
    """A topic with one recorded generation holding every hand-computed case."""
    record_generation(template_vault, 1, QUESTIONS)
    return template_vault


# ---------------------------------------------------------------------------
# Each question
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("question", "recall", "rank", "reciprocal_rank"), HAND_COMPUTED)
def test_each_question_reports_the_recall_rank_and_reciprocal_rank_a_hand_computation_gives(
    question: Question,
    recall: float | None,
    rank: int | None,
    reciprocal_rank: float | None,
    measured: Path,
) -> None:
    row = rows_by_id(1)[question.id]

    assert (row["recall"], row["rank"], row["reciprocal_rank"]) == (
        pytest.approx(recall),
        rank,
        pytest.approx(reciprocal_rank),
    ), row


def test_a_page_the_golden_record_cites_twice_is_one_cited_page(measured: Path) -> None:
    assert rows_by_id(1)["cited-twice"]["cited_pages"] == [A]


def test_a_questions_trace_is_the_manifests_pages_in_their_recorded_order(measured: Path) -> None:
    assert rows_by_id(1)["one-at-3"]["trace"] == [B, C, A, S1, S2]


# ---------------------------------------------------------------------------
# The generation
# ---------------------------------------------------------------------------


def test_a_generations_k_is_the_length_of_the_longest_trace_it_holds(measured: Path) -> None:
    assert generation_detail(1)["k"] == LONGEST_TRACE


def test_a_generations_recall_and_mean_reciprocal_rank_average_the_questions_that_cite_a_page(
    measured: Path,
) -> None:
    summary = diagnostics()["generations"][0]

    assert (summary["recall"], summary["mean_reciprocal_rank"]) == (
        pytest.approx(GENERATION_RECALL),
        pytest.approx(GENERATION_MRR),
    ), summary


def test_a_generation_summary_counts_its_questions_and_its_costless_misses(
    measured: Path,
) -> None:
    summary = diagnostics()["generations"][0]

    assert (summary["status"], summary["questions"], summary["missed_without_loss"]) == (
        "diagnosed",
        len(QUESTIONS),
        4,
    ), summary


def test_a_generation_with_no_lost_marks_counts_every_cause_at_zero_and_has_no_shares(
    measured: Path,
) -> None:
    summary = diagnostics()["generations"][0]

    assert summary["lost_marks"] == 0
    assert summary["causes"] == {
        "knowledge_absent": 0,
        "not_retrieved": 0,
        "synthesis_wrong": 0,
        "unclassified": 0,
    }
    assert summary["shares"] is None


def test_a_generation_in_which_no_question_cites_a_page_has_null_means(
    vault_config: Path, template_vault: Path
) -> None:
    record_generation(
        template_vault,
        1,
        [
            Question("cites-nothing", trace=(A, B)),
            Question("no-record", cites=(A,), trace=(A,), has_golden_record=False),
        ],
    )

    summary = diagnostics()["generations"][0]

    assert (summary["recall"], summary["mean_reciprocal_rank"]) == (None, None), summary


def test_a_generation_reports_the_commit_and_the_golden_digest_its_manifest_records(
    vault_config: Path, template_vault: Path
) -> None:
    corpus = record_generation(template_vault, 1, QUESTIONS)

    summary = diagnostics()["generations"][0]

    assert (summary["corpus_ref"], summary["dataset_sha256"]) == (
        corpus.corpus_ref,
        corpus.golden_sha256,
    )


# ---------------------------------------------------------------------------
# The golden set a generation was scored on
# ---------------------------------------------------------------------------

FIRST_FREEZE = [Question("refrozen", cites=(A,), trace=(B, C))]
SECOND_FREEZE = [Question("refrozen", cites=(B,), trace=(B, C))]


@pytest.fixture
def refrozen(vault_config: Path, template_vault: Path) -> Path:
    """Generation 1 scored on a golden set that a later freeze changed before generation 2."""
    record_generation(template_vault, 1, FIRST_FREEZE)
    second = commit_corpus(template_vault, SECOND_FREEZE)
    commit_generation(template_vault, 2, manifest(2, SECOND_FREEZE, second))
    return template_vault


def test_a_generation_reads_the_cited_pages_of_the_golden_set_it_was_scored_on(
    refrozen: Path,
) -> None:
    row = rows_by_id(1)["refrozen"]

    assert (row["cited_pages"], row["recall"]) == ([A], 0.0), row


def test_a_later_generation_reads_the_cited_pages_of_its_own_golden_set(refrozen: Path) -> None:
    row = rows_by_id(2)["refrozen"]

    assert (row["cited_pages"], row["recall"]) == ([B], 1.0), row


def test_two_generations_scored_on_different_golden_sets_carry_different_digests(
    refrozen: Path,
) -> None:
    first, second = diagnostics()["generations"]

    assert first["dataset_sha256"] != second["dataset_sha256"], (first, second)
