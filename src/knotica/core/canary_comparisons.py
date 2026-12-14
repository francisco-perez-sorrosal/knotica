"""The alarm's two comparisons, assembled and decided through the one decision.

The canary's side (member ``CANARY_ALARM_CANARY``) compares a canary reading with the
canary's baseline under the canary's band: it fires on ``worse``. The main side
(``CANARY_ALARM_MAIN``) compares the answer quality of the main reading paired with it
with the answer quality of the main baseline stored at that moment, under the main band's
spread in answer-quality units: it holds on ``better`` or ``within_noise``. Answer
quality, not the scalar, so that a lint count or a token-cost factor alone neither fires
the alarm nor silences it.

Everything here is pure over values the caller read. The main side's three numbers come
from stored records only: the paired reading's grades, and the baseline's answer quality
derived from the evaluation lines or the measurements it was taken from.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean

from knotica.core.band import CanaryBaseline, CanaryInUse, InUse, comparison_for
from knotica.core.comparison import Comparison, Member, Verdict, decide
from knotica.core.records.canary import MainWord, word_of

__all__ = [
    "BaselineSource",
    "EvaluationLine",
    "MainWord",
    "SideDecision",
    "baseline_answer_quality",
    "canary_side",
    "main_side",
    "paired_answer_quality",
    "standard_errors",
    "word_of",
]

#: ``qualities[question][repeat]``, the layout of a measurement's grades.
QualityMatrix = Sequence[Sequence[float]]


@dataclass(frozen=True)
class SideDecision:
    """One side's comparison and the verdict the decision gave it."""

    comparison: Comparison
    verdict: Verdict


def canary_side(*, scalar: float, baseline: CanaryBaseline, status: CanaryInUse) -> SideDecision:
    """Member ``CANARY_ALARM_CANARY``: a one-run canary reading against the canary's
    baseline, which averages its ``baseline_runs``, under the canary band in use."""
    comparison = comparison_for(
        Member.CANARY_ALARM_CANARY,
        reading=scalar,
        reference=baseline.scalar,
        reference_runs=baseline.baseline_runs,
        status=status,
    )
    return SideDecision(comparison, decide(comparison))


def main_side(
    *, answer_quality: float, baseline_quality: float, baseline_runs: int, status: InUse
) -> SideDecision:
    """Member ``CANARY_ALARM_MAIN``: the paired reading's answer quality (one run)
    against the main baseline's, which averages ``baseline_runs``, under the main band in
    use, its spread taken in answer-quality units."""
    comparison = comparison_for(
        Member.CANARY_ALARM_MAIN,
        reading=answer_quality,
        reference=baseline_quality,
        reference_runs=baseline_runs,
        status=status,
    )
    return SideDecision(comparison, decide(comparison))


def standard_errors(comparison: Comparison) -> float:
    """The reading less the reference, in standard errors of that comparison: negative for
    a fall. A comparison with no band has no standard error to count in."""
    if comparison.sigma is None:
        raise ValueError("standard errors need a band in use: the comparison has no spread")
    return (comparison.reading - comparison.reference) / comparison.standard_error


def paired_answer_quality(
    qa_accuracy: float, citation_validity: float, *, w_qa: float, w_cite: float
) -> float:
    """A reading's answer quality from its two grades, weighed as the evaluation weighs
    each question's. The weights are the caller's: ``core`` cannot read the evals'
    configuration, and each evaluation's manifest records the ones it used."""
    return w_qa * qa_accuracy + w_cite * citation_validity


@dataclass(frozen=True, kw_only=True)
class EvaluationLine:
    """One evaluation line of the topic's metrics, with the weights its generation's
    manifest records."""

    scalar: float
    corpus_ref: str
    harness_version: str
    qa_accuracy: float
    citation_validity: float
    w_qa: float
    w_cite: float

    @property
    def answer_quality(self) -> float:
        return paired_answer_quality(
            self.qa_accuracy, self.citation_validity, w_qa=self.w_qa, w_cite=self.w_cite
        )


@dataclass(frozen=True, kw_only=True)
class BaselineSource:
    """What the stored main baseline was taken from: the reading it is one run of (its
    scalar, commit and instrument; any may be missing) or, for a mean, the measurements
    it pools (none for one run)."""

    scalar: float | None
    corpus_ref: str | None
    harness_version: str | None
    measurements: tuple[str, ...]


def baseline_answer_quality(
    source: BaselineSource,
    *,
    lines: Sequence[EvaluationLine],
    repeats: Mapping[str, QualityMatrix],
) -> float | None:
    """The main baseline's answer quality, or None when it cannot be derived.

    A mean baseline: the mean, over every kept repeat of the measurements it names, of
    that repeat's mean quality; None when a measurement is missing or holds no
    rectangle of grades. One run: the answer quality of the evaluation lines that are the
    reading it was taken from (same commit, instrument and scalar), when there is at least
    one and every one gives the same value; None for none, or for two that differ.
    """
    if source.measurements:
        return _mean_of_repeats(source.measurements, repeats)
    return _agreed_quality(_lines_of_the_reading(source, lines))


def _mean_of_repeats(
    measurements: tuple[str, ...], repeats: Mapping[str, QualityMatrix]
) -> float | None:
    means: list[float] = []
    for measurement in measurements:
        matrix = repeats.get(measurement)
        if matrix is None or not _is_a_rectangle(matrix):
            return None
        means.extend(
            fmean(question[repeat] for question in matrix) for repeat in range(len(matrix[0]))
        )
    return fmean(means)


def _is_a_rectangle(matrix: QualityMatrix) -> bool:
    return bool(matrix) and bool(matrix[0]) and len({len(question) for question in matrix}) == 1


def _lines_of_the_reading(
    source: BaselineSource, lines: Sequence[EvaluationLine]
) -> list[EvaluationLine]:
    return [
        line
        for line in lines
        if (line.corpus_ref, line.harness_version, line.scalar)
        == (source.corpus_ref, source.harness_version, source.scalar)
    ]


def _agreed_quality(lines: Sequence[EvaluationLine]) -> float | None:
    qualities = {line.answer_quality for line in lines}
    if len(qualities) != 1:
        return None
    (quality,) = qualities
    return quality if math.isfinite(quality) else None
