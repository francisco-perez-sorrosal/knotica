"""The retrieval diagnostic's measures, outcomes, summaries and its one renderer.

Every case hands the pure module plain values: a parsed entry, the golden set's
cited pages and the pages that existed at the evaluated commit. No vault, clock
or mock is involved.
"""

import random
from collections import Counter
from collections.abc import Callable
from typing import Any

import pytest

from knotica.core.retrieval_diagnostics import (
    CAUSES,
    Detail,
    Diagnosed,
    Measured,
    Outcome,
    ParsedEntry,
    ParsedManifest,
    QuestionRow,
    Skipped,
    Unmeasured,
    Window,
    diagnose_question,
    render,
)

QUESTION_ID = "q-1"
SOURCE_PAGES = ("sources/one.md", "sources/two.md")


def _entry(
    trace: tuple[str, ...] = (),
    *,
    entry_id: str = QUESTION_ID,
    qa_accuracy: float = 1.0,
    citation_validity: float = 1.0,
) -> ParsedEntry:
    return ParsedEntry(
        id=entry_id,
        question=f"question {entry_id}",
        qa_accuracy=qa_accuracy,
        citation_validity=citation_validity,
        trace=trace,
    )


def _row(
    cited: tuple[str, ...] | None,
    trace: tuple[str, ...],
    *,
    present: tuple[str, ...] | None = None,
    qa_accuracy: float = 1.0,
    citation_validity: float = 1.0,
) -> QuestionRow:
    """One question; ``cited=None`` means its id has no golden record at all."""
    golden = {} if cited is None else {QUESTION_ID: cited}
    existing = frozenset(cited or () if present is None else present)
    entry = _entry(trace, qa_accuracy=qa_accuracy, citation_validity=citation_validity)
    return diagnose_question(entry, golden, existing)


def _diagnosed(rows: tuple[QuestionRow, ...], generation: int = 1) -> Diagnosed:
    manifest = ParsedManifest(
        corpus_ref="git:" + "a" * 40,
        commit="a" * 40,
        dataset_sha256="d" * 64,
        entries=tuple(row.entry for row in rows),
    )
    return Diagnosed(generation=generation, manifest=manifest, rows=rows)


def _measures(row: QuestionRow) -> tuple[Any, Any, Any]:
    (rendered,) = render(Detail(topic="t", entry=_diagnosed((row,))))["generations"]
    (fields,) = rendered["per_question"]
    return fields["recall"], fields["rank"], fields["reciprocal_rank"]


class TestMeasuresOfAQuestion:
    @pytest.mark.parametrize(
        ("cited", "trace", "expected"),
        [
            pytest.param(("a",), ("a", "x", "y"), (1.0, 1, 1.0), id="found-at-1"),
            pytest.param(("a",), ("x", "a", "y"), (1.0, 2, 0.5), id="found-at-2"),
            pytest.param(("a",), ("x", "y", "a"), (1.0, 3, 1 / 3), id="found-at-3"),
            pytest.param(("a", "b"), ("x", "b", "y"), (0.5, 2, 0.5), id="two-cited-one-found"),
            pytest.param(("a", "b"), ("x", "a", "a"), (0.5, 2, 0.5), id="a-page-twice"),
            pytest.param(("a",), SOURCE_PAGES, (0.0, None, 0.0), id="sources-only"),
        ],
    )
    def test_recall_and_rank_equal_the_hand_computation(
        self, cited: tuple[str, ...], trace: tuple[str, ...], expected: tuple[Any, ...]
    ) -> None:
        assert _measures(_row(cited, trace)) == pytest.approx(expected)

    def test_a_question_citing_no_page_has_null_measures_and_empty_page_lists(self) -> None:
        row = _row((), ("a", "b"))

        assert (row.measures, _measures(row), row.cited_pages, row.absent_pages) == (
            Unmeasured(),
            (None, None, None),
            (),
            (),
        )

    def test_an_id_with_no_golden_record_has_null_measures_and_empty_page_lists(self) -> None:
        row = _row(None, ("a", "b"))

        assert (row.measures, row.cited_pages, row.absent_pages) == (Unmeasured(), (), ())

    def test_pages_are_compared_exactly_as_written(self) -> None:
        assert _row(("Topic/A.md",), ("topic/a.md", "Topic/A.md ")).measures == Measured(
            found=0, cited=1, rank=None
        )

    def test_absent_pages_keep_the_order_of_the_cited_pages(self) -> None:
        row = _row(("c", "a", "b"), (), present=("a",))

        assert row.absent_pages == ("c", "b")


class TestMeasuredRefusesImpossibleRows:
    @pytest.mark.parametrize(
        ("found", "cited", "rank"),
        [
            pytest.param(0, 0, None, id="no-cited-page"),
            pytest.param(2, 1, 1, id="more-found-than-cited"),
            pytest.param(-1, 1, None, id="negative-found"),
            pytest.param(0, 1, 2, id="a-rank-with-nothing-found"),
            pytest.param(1, 1, None, id="found-with-no-rank"),
            pytest.param(1, 1, 0, id="a-rank-below-one"),
        ],
    )
    def test_an_impossible_measure_is_refused(
        self, found: int, cited: int, rank: int | None
    ) -> None:
        with pytest.raises(ValueError, match="measure"):
            Measured(found=found, cited=cited, rank=rank)

    def test_the_reciprocal_rank_is_derived_from_the_rank(self) -> None:
        assert Measured(found=1, cited=2, rank=4).reciprocal_rank == 0.25


class TestQuestionRowRefusesPagesThatDisagree:
    @pytest.mark.parametrize(
        ("cited", "absent"),
        [
            pytest.param(("a",), ("b",), id="absent-not-cited"),
            pytest.param(("a", "b"), ("b", "a"), id="absent-out-of-order"),
            pytest.param(("a", "a"), (), id="a-cited-page-repeated"),
        ],
    )
    def test_a_row_whose_pages_disagree_is_refused(
        self, cited: tuple[str, ...], absent: tuple[str, ...]
    ) -> None:
        with pytest.raises(ValueError, match="pages"):
            QuestionRow(entry=_entry(), cited_pages=cited, absent_pages=absent)


class TestOutcomeAtItsEdges:
    @pytest.mark.parametrize(
        ("row", "expected"),
        [
            pytest.param(_row(("a",), ("a",)), "full_marks", id="full-marks-recall-1"),
            pytest.param(_row((), ("a",)), "full_marks", id="full-marks-recall-null"),
            pytest.param(_row(("a", "b"), ("a",)), "missed_without_loss", id="recall-half"),
            pytest.param(_row(("a",), ("a",), qa_accuracy=0.999), "synthesis_wrong", id="qa-0.999"),
            pytest.param(
                _row(("a",), ("a",), citation_validity=0.999),
                "synthesis_wrong",
                id="citations-0.999",
            ),
            pytest.param(_row(None, ("a",), qa_accuracy=0.0), "unclassified", id="no-record"),
            pytest.param(_row((), ("a",), qa_accuracy=0.0), "unclassified", id="no-cited-page"),
            pytest.param(
                _row(("a", "b"), ("x",), present=("b",), qa_accuracy=0.5),
                "not_retrieved",
                id="one-absent-other-present-not-retrieved",
            ),
            pytest.param(
                _row(("a", "b"), ("a",), present=(), qa_accuracy=0.5),
                "knowledge_absent",
                id="all-absent-though-a-name-is-in-the-trace",
            ),
        ],
    )
    def test_the_outcome_is_the_first_rule_that_applies(
        self, row: QuestionRow, expected: Outcome
    ) -> None:
        assert row.outcome == expected


# --- the property: one outcome, the first that applies ----------------------

_PAGES = ("a", "b", "c", "d")


def _lost(entry: ParsedEntry) -> bool:
    return entry.qa_accuracy < 1 or entry.citation_validity < 1


def _recall(row: QuestionRow) -> float | None:
    cited = row.cited_pages
    return sum(page in row.entry.trace for page in cited) / len(cited) if cited else None


#: The specification's ordered rule, written independently of the module.
_RULES: tuple[tuple[Outcome, Callable[[QuestionRow], bool]], ...] = (
    ("full_marks", lambda r: not _lost(r.entry) and _recall(r) in (1.0, None)),
    ("missed_without_loss", lambda r: not _lost(r.entry)),
    ("unclassified", lambda r: _recall(r) is None),
    ("knowledge_absent", lambda r: r.absent_pages == r.cited_pages),
    ("synthesis_wrong", lambda r: any(page in r.entry.trace for page in r.cited_pages)),
    ("not_retrieved", lambda r: True),
)


def _random_rows(seed: int, count: int) -> tuple[QuestionRow, ...]:
    rng = random.Random(seed)
    grades = (0.0, 0.5, 0.999, 1.0, 1.0)
    golden = {f"q-{n}": tuple(rng.sample(_PAGES, rng.randint(0, 3))) for n in range(count)}
    entries = [
        _entry(
            tuple(rng.choice(_PAGES + SOURCE_PAGES) for _ in range(rng.randint(0, 5))),
            entry_id=f"q-{n}" if rng.random() < 0.9 else f"orphan-{n}",
            qa_accuracy=rng.choice(grades),
            citation_validity=rng.choice(grades),
        )
        for n in range(count)
    ]
    present = frozenset(page for page in _PAGES if rng.random() < 0.6)
    return tuple(diagnose_question(entry, golden, present) for entry in entries)


def _first_applicable(row: QuestionRow) -> Outcome:
    return next(outcome for outcome, applies in _RULES if applies(row))


@pytest.mark.parametrize("seed", range(20))
def test_every_question_gets_the_first_outcome_that_applies(seed: int) -> None:
    rows = _random_rows(seed, 60)

    assert [row.outcome for row in rows] == [_first_applicable(row) for row in rows]


@pytest.mark.parametrize("seed", range(20))
def test_causes_and_shares_equal_the_counts_of_the_outcomes(seed: int) -> None:
    diagnosed = _diagnosed(_random_rows(seed, 60))
    counts = Counter(row.outcome for row in diagnosed.rows)
    lost = sum(counts[cause] for cause in CAUSES)

    assert (diagnosed.causes, diagnosed.lost_marks, diagnosed.shares) == (
        {cause: counts[cause] for cause in CAUSES},
        lost,
        {cause: counts[cause] / lost for cause in CAUSES} if lost else None,
    )


# --- a generation's summary -------------------------------------------------


class TestGenerationSummary:
    def test_the_summary_is_derived_from_its_rows(self) -> None:
        diagnosed = _diagnosed(
            (
                _row(("a",), ("x", "a", "y", "z")),
                _row(("a", "b"), ("b",), qa_accuracy=0.5),
                _row((), ("a", "b"), qa_accuracy=0.0),
            )
        )

        assert (
            diagnosed.k,
            diagnosed.questions,
            diagnosed.recall,
            diagnosed.mean_reciprocal_rank,
            diagnosed.lost_marks,
            diagnosed.missed_without_loss,
        ) == pytest.approx((4, 3, 0.75, 0.75, 2, 0))

    def test_every_cause_is_counted_zero_included(self) -> None:
        diagnosed = _diagnosed((_row(("a", "b"), ("a",)), _row(None, (), qa_accuracy=0.0)))

        assert (diagnosed.causes, diagnosed.shares, diagnosed.missed_without_loss) == (
            {"knowledge_absent": 0, "not_retrieved": 0, "synthesis_wrong": 0, "unclassified": 1},
            {
                "knowledge_absent": 0.0,
                "not_retrieved": 0.0,
                "synthesis_wrong": 0.0,
                "unclassified": 1.0,
            },
            1,
        )

    def test_shares_are_null_when_no_question_lost_marks(self) -> None:
        diagnosed = _diagnosed((_row(("a",), ("a",)),))

        assert (diagnosed.lost_marks, diagnosed.shares) == (0, None)

    def test_a_generation_in_which_no_question_cites_a_page_has_null_means(self) -> None:
        diagnosed = _diagnosed((_row((), ("a",)), _row(None, ("b", "c"))))

        assert (diagnosed.recall, diagnosed.mean_reciprocal_rank, diagnosed.k) == (None, None, 2)

    def test_rows_that_are_not_the_manifests_entries_are_refused(self) -> None:
        manifest = _diagnosed((_row(("a",), ("a",)),)).manifest

        with pytest.raises(ValueError, match="entries"):
            Diagnosed(generation=1, manifest=manifest, rows=())


# --- the answer and its renderer --------------------------------------------


class TestAnswer:
    def test_a_window_refuses_entries_out_of_ascending_order(self) -> None:
        entries = (
            Skipped(generation=2, reason="no_trace"),
            Skipped(generation=1, reason="no_trace"),
        )

        with pytest.raises(ValueError, match="ascending"):
            Window(topic="t", entries=entries, has_more=False)

    def test_a_window_refuses_a_generation_listed_twice(self) -> None:
        entries = (
            Skipped(generation=1, reason="no_trace"),
            Skipped(generation=1, reason="no_trace"),
        )

        with pytest.raises(ValueError, match="ascending"):
            Window(topic="t", entries=entries, has_more=False)

    def test_a_window_renders_summaries_without_rows_in_emission_order(self) -> None:
        window = Window(
            topic="t",
            entries=(_diagnosed((_row(("a",), ("a",)),)), Skipped(generation=2, reason="no_trace")),
            has_more=True,
        )
        rendered = render(window)
        diagnosed, skipped = rendered["generations"]

        assert (list(rendered), list(diagnosed), skipped, rendered["has_more"]) == (
            ["topic", "has_more", "generations"],
            [
                "generation",
                "status",
                "questions",
                "lost_marks",
                "causes",
                "shares",
                "missed_without_loss",
                "recall",
                "mean_reciprocal_rank",
                "k",
                "corpus_ref",
                "dataset_sha256",
            ],
            {"generation": 2, "status": "skipped", "reason": "no_trace"},
            True,
        )

    def test_rendered_causes_and_shares_come_in_the_specifications_order_of_causes(self) -> None:
        lost_one = _diagnosed((_row(("a",), ("a",), qa_accuracy=0.5),))
        (summary,) = render(Window(topic="t", entries=(lost_one,), has_more=False))["generations"]
        order = ["knowledge_absent", "not_retrieved", "synthesis_wrong", "unclassified"]

        assert (list(summary["causes"]), list(summary["shares"])) == (order, order)

    def test_a_detail_of_a_diagnosed_generation_carries_its_rows_in_emission_order(self) -> None:
        rendered = render(Detail(topic="t", entry=_diagnosed((_row(("a",), ("x", "a")),))))
        (entry,) = rendered["generations"]
        (row,) = entry["per_question"]

        assert (rendered["has_more"], list(entry)[-1], list(row)) == (
            False,
            "per_question",
            [
                "id",
                "outcome",
                "qa_accuracy",
                "citation_validity",
                "recall",
                "rank",
                "reciprocal_rank",
                "cited_pages",
                "absent_pages",
                "trace",
                "question",
            ],
        )

    def test_a_detail_of_a_skipped_generation_carries_only_its_reason(self) -> None:
        rendered = render(
            Detail(topic="t", entry=Skipped(generation=3, reason="commit_unavailable"))
        )

        assert rendered == {
            "topic": "t",
            "has_more": False,
            "generations": [{"generation": 3, "status": "skipped", "reason": "commit_unavailable"}],
        }

    def test_a_row_renders_pages_as_lists_and_unmeasured_numbers_as_null(self) -> None:
        rendered = render(Detail(topic="t", entry=_diagnosed((_row(None, ("a",)),))))
        (row,) = rendered["generations"][0]["per_question"]

        assert {name: row[name] for name in ("recall", "rank", "reciprocal_rank")} | {
            name: row[name] for name in ("cited_pages", "absent_pages", "trace")
        } == {
            "recall": None,
            "rank": None,
            "reciprocal_rank": None,
            "cited_pages": [],
            "absent_pages": [],
            "trace": ["a"],
        }

    def test_floats_are_rendered_unrounded(self) -> None:
        rendered = render(
            Window(
                topic="t", entries=(_diagnosed((_row(("a",), ("x", "y", "a")),)),), has_more=False
            )
        )

        assert rendered["generations"][0]["mean_reciprocal_rank"] == 1 / 3
