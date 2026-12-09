"""Every number of the noise-floor report, computed from two sessions' measurement records.

Usage: ``python scripts/noise_floor_analysis.py [--seed N] RECORD_OR_TOPIC_FOLDER ...``

Each argument is a measurement record (a ``.json`` file under a topic's ``.knotica/noise/``)
or a topic folder, which stands for every record in its noise folder, oldest first. Exactly
two sessions are read, and they must be of one instrument and one set of questions. The
script reads files and prints; it writes nothing, calls no model, and loads nothing of the
``evals`` extra. Every random draw comes from one ``random.Random(seed)``, consumed in the
order the report prints, so the same records and the same seed print the same numbers.

The two rules it applies (the pooled spread's bootstrap, the falsifier's verdict) are fixed
in ``.ai-state/measurements/NOISE_FLOOR.md``; this file computes, it does not choose them.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from collections.abc import Sequence
from dataclasses import astuple, dataclass
from enum import StrEnum
from pathlib import Path
from statistics import fmean, variance

from knotica.core.noise_stats import (
    DEFAULT_RESAMPLES,
    QUALITY_WEIGHT,
    IndependenceCheck,
    RepeatScores,
    SpreadSummary,
    accuracy_flip_rate,
    answer_change_rate,
    bootstrap_pooled_spreads,
    chi_square_quantile,
    citation_flip_rate,
    effective_degrees_of_freedom,
    flip_rate,
    independence_limit,
    pool_repeats,
    question_variances,
    regrade_flip_rate,
    summarize,
    variance_shares,
)
from knotica.core.records import NoiseMeasurement, NoiseScore, RecordParseError
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER

DEFAULT_SEED = 20261208
DEFAULT_DRAWS = 10_000
SESSIONS = 2

#: The golden set the falsifier's estimand is about, and the lines it is read against.
FALSIFIER_QUESTIONS = 20
ROADMAP_LINE = 0.005
MARGIN_LINE = 0.00354

#: The comparison the exact null replays: one run on each side, a multiple of its
#: standard error (sigma x sqrt(2)), and the fixed margin the multiple replaces.
NULL_MULTIPLE = 2.0
FIXED_MARGIN = 0.01
FALSE_ALARM_RANGE = (0.01, 0.05)

#: The independent check: `decision-making`'s six pairs of unchanged evaluations (six
#: degrees of freedom) at 21 questions, spread 0.00409.
INDEPENDENT_SPREAD = 0.00409
INDEPENDENT_DEGREES = 6
INDEPENDENT_QUESTIONS = 21

_TWO_SIDED_TAIL = 0.025
_ONE_SIDED_TAIL = 0.05
_SHARED_FIELDS = ("corpus_ref", "harness_version", "golden_manifest_sha")


class UsageError(Exception):
    """The records given cannot be analysed as two sessions of one measurement."""


class Against(StrEnum):
    """Where a spread's bounds put it against a line."""

    BELOW = "below"
    ABOVE = "above"
    CANNOT_TELL = "cannot tell"


@dataclass(frozen=True)
class Bounds:
    """A reading with its two-sided 95% interval and its one-sided 95% bounds."""

    point: float
    lower: float
    upper: float
    lower_one_sided: float
    upper_one_sided: float

    def scaled(self, factor: float) -> Bounds:
        return Bounds(*(value * factor for value in astuple(self)))

    def against(self, line: float) -> Against:
        if self.upper_one_sided < line:
            return Against.BELOW
        if self.lower_one_sided >= line:
            return Against.ABOVE
        return Against.CANNOT_TELL


@dataclass(frozen=True)
class Session:
    record_id: str
    recorded_at: str
    corpus_ref: str
    repeats: int
    cost_usd: float
    mean: float


@dataclass(frozen=True)
class SessionContrast:
    """The two sessions' means against what the spread within a session allows."""

    difference: float
    bound: float
    between_variance: float

    @property
    def within_bound(self) -> bool:
        return abs(self.difference) <= self.bound

    @property
    def between_spread(self) -> float:
        return math.sqrt(max(0.0, self.between_variance))


@dataclass(frozen=True)
class QuestionReading:
    question_id: str
    flip: float
    accuracy_flip: float
    citation_flip: float
    answer_change: float
    regrade_flip: float
    variance_share: float | None


@dataclass(frozen=True)
class Moves:
    """Over every question's pairs of repeats: how many changed the answer's text, and how
    many left the text alone and moved only its grade."""

    pairs: int
    answer_changed: int
    grade_only: int


@dataclass(frozen=True)
class NullTest:
    """The difference of two unchanged readings, one repeat per question for each side."""

    draws: int
    threshold: float
    worse_rate: float
    better_rate: float
    fixed_margin_rate: float

    @property
    def inside_range(self) -> bool:
        low, high = FALSE_ALARM_RANGE
        return low <= self.worse_rate <= high and low <= self.better_rate <= high


@dataclass(frozen=True)
class Falsifier:
    basis: str
    estimand: Bounds
    roadmap: Against
    margin: Against
    independent: Bounds
    independent_roadmap: Against
    verdict: Against

    @property
    def knowledge_bases_disagree(self) -> bool:
        return self.verdict is not self.roadmap


@dataclass(frozen=True)
class Analysis:
    seed: int
    resamples: int
    sessions: tuple[Session, ...]
    questions: int
    summary: SpreadSummary
    pooled: Bounds
    direct: Bounds
    effective_degrees: float
    scaled_to_20: Bounds
    resampled_to_20: Bounds
    subsets_of_20: Bounds
    readings: tuple[QuestionReading, ...]
    moves: Moves
    contrast: SessionContrast
    null: NullTest
    falsifier: Falsifier

    @property
    def repeats(self) -> int:
        return sum(session.repeats for session in self.sessions)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        records = load_records([Path(given) for given in args.paths])
        analysis = analyze(records, args.seed, resamples=args.resamples, draws=args.draws)
    except (UsageError, RecordParseError, OSError) as failure:
        print(f"noise_floor_analysis: {failure}", file=sys.stderr)
        return 2
    print(render(analysis))
    return 0


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", help="a measurement record, or a topic folder")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="printed with the numbers")
    parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    return parser.parse_args(argv)


def load_records(paths: Sequence[Path]) -> list[NoiseMeasurement]:
    """Parse each record at ``paths``; a topic folder stands for the records in its noise folder."""
    records = []
    for file in (found for path in paths for found in _record_files(path)):
        try:
            records.append(NoiseMeasurement.from_json(file.read_text(encoding="utf-8")))
        except RecordParseError as invalid:
            raise UsageError(f"{file}: {invalid}") from invalid
    return records


def _record_files(path: Path) -> list[Path]:
    if not path.is_dir():
        return [path]
    files = sorted((path / NOISE_RECORDS_FOLDER).glob("*.json"))
    if not files:
        raise UsageError(f"no measurement record under {path / NOISE_RECORDS_FOLDER}")
    return files


# ---------------------------------------------------------------------------
# The analysis: one pure function of the records and the seed
# ---------------------------------------------------------------------------


def analyze(
    records: Sequence[NoiseMeasurement],
    seed: int,
    *,
    resamples: int = DEFAULT_RESAMPLES,
    draws: int = DEFAULT_DRAWS,
) -> Analysis:
    """Every number of the report. The draws are consumed in the order the report prints."""
    _require_comparable(records)
    pooled_scores = pool_repeats([_scores_of(record) for record in records])
    qualities = pooled_scores.qualities
    questions = len(qualities)
    summary = summarize(pooled_scores)
    rng = random.Random(seed)
    readings = _question_readings(records)

    scale = math.sqrt(questions / FALSIFIER_QUESTIONS)
    full = bootstrap_pooled_spreads(qualities, rng, resamples=resamples)
    pooled = _bootstrap_bounds(summary.pooled_spread, full)
    small = bootstrap_pooled_spreads(
        qualities, rng, resamples=resamples, sample_size=FALSIFIER_QUESTIONS
    )
    subsets = _subset_spreads(qualities, rng, resamples)
    direct = _chi_square_bounds(summary.spread_of_runs, len(pooled_scores.scalars) - 1)
    return Analysis(
        seed=seed,
        resamples=resamples,
        sessions=tuple(_session_of(record) for record in records),
        questions=questions,
        summary=summary,
        pooled=pooled,
        direct=direct,
        effective_degrees=effective_degrees_of_freedom(qualities),
        scaled_to_20=pooled.scaled(scale),
        resampled_to_20=_bootstrap_bounds(summary.pooled_spread * scale, small),
        subsets_of_20=_bootstrap_bounds(fmean(subsets), subsets),
        readings=readings,
        moves=_moves(readings, pooled_scores),
        contrast=_session_contrast(records, summary.spread),
        null=_null_of_the_difference(qualities, summary.spread, rng, draws),
        falsifier=_falsifier(summary, pooled, direct, questions),
    )


def _require_comparable(records: Sequence[NoiseMeasurement]) -> None:
    if len(records) != SESSIONS:
        raise UsageError(f"two sessions are analysed, {len(records)} records were given")
    first, second = records
    for field in _SHARED_FIELDS:
        if getattr(first, field) != getattr(second, field):
            raise UsageError(f"the sessions differ in {field}: they are not one measurement")
    if _question_ids(first) != _question_ids(second):
        raise UsageError("the sessions did not measure the same questions in the same order")
    if first.questions < FALSIFIER_QUESTIONS:
        raise UsageError(
            f"{first.questions} questions are fewer than the {FALSIFIER_QUESTIONS} of the estimand"
        )


def _question_ids(record: NoiseMeasurement) -> list[str]:
    return [question.id for question in record.per_question]


def _scores_of(record: NoiseMeasurement) -> RepeatScores:
    return RepeatScores(
        scalars=tuple(run.scalar for run in record.runs),
        qualities=tuple(
            tuple(score.quality for score in question.scores) for question in record.per_question
        ),
    )


def _session_of(record: NoiseMeasurement) -> Session:
    return Session(
        record_id=record.measurement_id,
        recorded_at=record.recorded_at,
        corpus_ref=record.corpus_ref,
        repeats=record.repeats,
        cost_usd=record.cost_usd,
        mean=fmean(run.scalar for run in record.runs),
    )


# ---------------------------------------------------------------------------
# Intervals
# ---------------------------------------------------------------------------


def _bootstrap_bounds(point: float, draws: Sequence[float]) -> Bounds:
    ordered = sorted(draws)
    return Bounds(
        point=point,
        lower=_percentile(ordered, _TWO_SIDED_TAIL),
        upper=_percentile(ordered, 1.0 - _TWO_SIDED_TAIL),
        lower_one_sided=_percentile(ordered, _ONE_SIDED_TAIL),
        upper_one_sided=_percentile(ordered, 1.0 - _ONE_SIDED_TAIL),
    )


def _percentile(ordered: Sequence[float], fraction: float) -> float:
    """Linear interpolation between the two nearest ranks."""
    position = fraction * (len(ordered) - 1)
    below, above = math.floor(position), math.ceil(position)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


def _chi_square_bounds(spread: float, degrees: int) -> Bounds:
    """The chi-square interval of a standard deviation estimated with ``degrees`` degrees."""

    def ratio(tail: float) -> float:
        return math.sqrt(degrees / chi_square_quantile(tail, degrees))

    return Bounds(
        point=spread,
        lower=spread * ratio(1.0 - _TWO_SIDED_TAIL),
        upper=spread * ratio(_TWO_SIDED_TAIL),
        lower_one_sided=spread * ratio(1.0 - _ONE_SIDED_TAIL),
        upper_one_sided=spread * ratio(_ONE_SIDED_TAIL),
    )


def _subset_spreads(
    qualities: Sequence[Sequence[float]], rng: random.Random, resamples: int
) -> list[float]:
    """The pooled spread of ``resamples`` golden sets of 20, drawn without replacement."""
    variances = question_variances(qualities)
    return [
        QUALITY_WEIGHT
        * math.sqrt(math.fsum(rng.sample(variances, FALSIFIER_QUESTIONS)))
        / FALSIFIER_QUESTIONS
        for _ in range(resamples)
    ]


# ---------------------------------------------------------------------------
# Each question, and how the repeats moved
# ---------------------------------------------------------------------------


def _pooled_columns(records: Sequence[NoiseMeasurement]) -> list[tuple[str, list[NoiseScore]]]:
    """Each question's scores in every repeat of every session, sessions in the order given."""
    return [
        (first.id, [score for record in records for score in record.per_question[i].scores])
        for i, first in enumerate(records[0].per_question)
    ]


def _question_readings(records: Sequence[NoiseMeasurement]) -> tuple[QuestionReading, ...]:
    columns = _pooled_columns(records)
    shares = variance_shares([[s.quality for s in scores] for _, scores in columns])
    return tuple(
        QuestionReading(
            question_id=question_id,
            flip=flip_rate([s.quality for s in scores]),
            accuracy_flip=accuracy_flip_rate([s.qa_accuracy for s in scores]),
            citation_flip=citation_flip_rate([s.citation_validity for s in scores]),
            answer_change=answer_change_rate([s.answer for s in scores]),
            regrade_flip=regrade_flip_rate(
                [s.answer for s in scores], [s.qa_accuracy for s in scores]
            ),
            variance_share=share,
        )
        for (question_id, scores), share in zip(columns, shares, strict=True)
    )


def _moves(readings: Sequence[QuestionReading], pooled: RepeatScores) -> Moves:
    repeats = len(pooled.scalars)
    pairs = repeats * (repeats - 1) // 2
    return Moves(
        pairs=pairs * len(readings),
        answer_changed=sum(round(r.answer_change * pairs) for r in readings),
        grade_only=sum(round(r.regrade_flip * pairs) for r in readings),
    )


# ---------------------------------------------------------------------------
# The two sessions, and the exact null of their difference
# ---------------------------------------------------------------------------


def _session_contrast(records: Sequence[NoiseMeasurement], spread: float) -> SessionContrast:
    """The difference of the session means against ``2 x spread x sqrt(1/a + 1/b)``, and the
    variance of the session means beyond what ``spread`` explains of a mean of that many repeats."""
    first, second = records
    means = [fmean(run.scalar for run in record.runs) for record in records]
    explained = spread**2 * fmean(1.0 / record.repeats for record in records)
    return SessionContrast(
        difference=means[0] - means[1],
        bound=2.0 * spread * math.sqrt(1.0 / first.repeats + 1.0 / second.repeats),
        between_variance=variance(means) - explained,
    )


def _null_of_the_difference(
    qualities: Sequence[Sequence[float]], spread: float, rng: random.Random, draws: int
) -> NullTest:
    """Replay a comparison of two unchanged readings from the record: each side takes one
    randomly chosen repeat of every question. Only quality varies, so a reading's scalar
    differs from another's by ``QUALITY_WEIGHT x`` the difference of mean qualities."""
    threshold = NULL_MULTIPLE * spread * math.sqrt(2.0)
    worse = better = refused = 0
    for _ in range(draws):
        gap = QUALITY_WEIGHT * (_one_run(qualities, rng) - _one_run(qualities, rng))
        gap /= len(qualities)
        worse += gap > threshold
        better += -gap > threshold
        refused += gap > FIXED_MARGIN
    return NullTest(draws, threshold, worse / draws, better / draws, refused / draws)


def _one_run(qualities: Sequence[Sequence[float]], rng: random.Random) -> float:
    return math.fsum(rng.choice(repeats) for repeats in qualities)


# ---------------------------------------------------------------------------
# The falsifier's verdict, by the rule fixed in NOISE_FLOOR.md
# ---------------------------------------------------------------------------


def _falsifier(summary: SpreadSummary, pooled: Bounds, direct: Bounds, questions: int) -> Falsifier:
    failed = summary.independence_check is IndependenceCheck.FAILED
    estimand = (direct if failed else pooled).scaled(math.sqrt(questions / FALSIFIER_QUESTIONS))
    independent = _chi_square_bounds(INDEPENDENT_SPREAD, INDEPENDENT_DEGREES).scaled(
        math.sqrt(INDEPENDENT_QUESTIONS / FALSIFIER_QUESTIONS)
    )
    roadmap, other = estimand.against(ROADMAP_LINE), independent.against(ROADMAP_LINE)
    return Falsifier(
        basis="spread of runs, chi-square" if failed else "pooled spread, bootstrap",
        estimand=estimand,
        roadmap=roadmap,
        margin=estimand.against(MARGIN_LINE),
        independent=independent,
        independent_roadmap=other,
        verdict=combined_verdict(roadmap, other),
    )


def combined_verdict(evidence_base: Against, independent: Against) -> Against:
    """The evidence base's reading, unless the independent check reads conclusively the
    other way, when the knowledge bases disagree and the verdict is that nothing can be told."""
    if {evidence_base, independent} == {Against.BELOW, Against.ABOVE}:
        return Against.CANNOT_TELL
    return evidence_base


# ---------------------------------------------------------------------------
# What is printed
# ---------------------------------------------------------------------------

_VERDICT_WORDS = {
    Against.BELOW: "fired",
    Against.ABOVE: "not fired",
    Against.CANNOT_TELL: "cannot tell",
}


def render(analysis: Analysis) -> str:
    sections = (
        _render_header(analysis),
        _render_spreads(analysis),
        _render_questions(analysis),
        _render_sessions(analysis),
        _render_falsifier(analysis.falsifier),
    )
    return "\n\n".join(sections)


def _render_header(a: Analysis) -> str:
    lines = [
        f"seed: {a.seed}",
        f"bootstrap resamples: {a.resamples}",
        f"questions: {a.questions}",
        f"repeats: {a.repeats} in {len(a.sessions)} sessions",
    ]
    for number, session in enumerate(a.sessions, start=1):
        lines.append(
            f"session {number}: {session.recorded_at} {session.record_id} at {session.corpus_ref}, "
            f"{session.repeats} repeats, ${session.cost_usd:.2f}"
        )
    lines.append(f"cost at list prices: ${sum(s.cost_usd for s in a.sessions):.2f}")
    return "\n".join(lines)


def _render_spreads(a: Analysis) -> str:
    return "\n".join(
        [
            _bounds_line(f"pooled spread at {a.questions} questions", a.pooled),
            _bounds_line("spread of runs (chi-square)", a.direct),
            _independence_line(a.summary, a.repeats),
            f"spread in use: {a.summary.spread:.6f}",
            f"effective degrees of freedom: {a.effective_degrees:.2f}",
            _bounds_line(f"spread scaled to {FALSIFIER_QUESTIONS} questions", a.scaled_to_20),
            _bounds_line(f"resampled to {FALSIFIER_QUESTIONS} questions", a.resampled_to_20),
            _bounds_line(
                f"subsets of {FALSIFIER_QUESTIONS} of {a.questions} (mean)", a.subsets_of_20
            ),
        ]
    )


def _independence_line(summary: SpreadSummary, repeats: int) -> str:
    verdict = f"independence check: {summary.independence_check.value}"
    if summary.pooled_spread == 0.0:
        return f"{verdict} (pooled spread is 0)"
    ratio = summary.spread_of_runs / summary.pooled_spread
    return (
        f"{verdict} (spread of runs {ratio:.3f} x pooled, limit {independence_limit(repeats):.3f})"
    )


def _bounds_line(label: str, b: Bounds) -> str:
    return (
        f"{label}: {b.point:.6f}, 95% interval {b.lower:.6f} to {b.upper:.6f}, "
        f"one-sided 95% bounds L {b.lower_one_sided:.6f} U {b.upper_one_sided:.6f}"
    )


def _render_questions(a: Analysis) -> str:
    m = a.moves
    lines = [
        "question | flip | accuracy flip | citation flip | answer change | regrade flip | variance share"
    ]
    for r in a.readings:
        share = "-" if r.variance_share is None else f"{r.variance_share:.4f}"
        lines.append(
            f"{r.question_id} | {r.flip:.4f} | {r.accuracy_flip:.4f} | {r.citation_flip:.4f} | "
            f"{r.answer_change:.4f} | {r.regrade_flip:.4f} | {share}"
        )
    lines.append(
        f"over {m.pairs} pairs of repeats: {m.answer_changed} changed the answer, "
        f"{m.grade_only} changed only its grade"
    )
    return "\n".join(lines)


def _render_sessions(a: Analysis) -> str:
    c, n = a.contrast, a.null
    lines = [f"session {i} mean: {s.mean:.6f}" for i, s in enumerate(a.sessions, start=1)]
    lines += [
        f"difference of the means: {c.difference:+.6f} against the bound {c.bound:.6f}: "
        f"{'within' if c.within_bound else 'beyond'}",
        f"between-session variance beyond the within-session spread: {c.between_variance:+.3e} "
        f"(spread {c.between_spread:.6f})",
        f"exact null of the difference, {n.draws} draws, one repeat per question each side: "
        f"false alarm at multiple {NULL_MULTIPLE:g} (threshold {n.threshold:.6f}) "
        f"worse {n.worse_rate:.4f}, better {n.better_rate:.4f}, "
        f"{'inside' if n.inside_range else 'outside'} {FALSE_ALARM_RANGE[0]:.0%} to "
        f"{FALSE_ALARM_RANGE[1]:.0%}; a fixed margin of {FIXED_MARGIN:g} refuses "
        f"{n.fixed_margin_rate:.4f}",
    ]
    return "\n".join(lines)


def _render_falsifier(f: Falsifier) -> str:
    lines = [
        _bounds_line(
            f"falsifier's estimand ({f.basis}, at {FALSIFIER_QUESTIONS} questions)", f.estimand
        ),
        f"against {ROADMAP_LINE:g}: {f.roadmap.value}",
        f"against {MARGIN_LINE:g}: {f.margin.value}",
        _bounds_line("independent check (decision-making, scaled)", f.independent),
        f"independent check against {ROADMAP_LINE:g}: {f.independent_roadmap.value}",
        f"falsifier's verdict: {_VERDICT_WORDS[f.verdict]}",
    ]
    if f.knowledge_bases_disagree:
        lines.append("the knowledge bases disagree")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
