"""Every number of the canary's record, computed from a vault's canary records.

Usage: ``python scripts/canary_holdout_numbers.py [options] TOPIC_FOLDER_OR_RECORD ...``

Read-only and offline: it resolves no configuration and no vault (a folder or a record file is
what it is given), writes nothing, calls no model, loads nothing of the ``evals`` extra and
opens no file of the canary's set. It prints aggregates, the seeds and the commits taken at,
never a question, an answer, an id, a digest or a per-question result; a record it cannot
parse is skipped and counted. The bootstrap is seeded as the adoption seeds it unless
``--seed`` says otherwise; the false-alarm rates take their seeds from it.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from statistics import fmean, variance
from typing import Any

from knotica.core import (
    band as bands,
    canary_alarm,
    canary_band_stats as band_stats,
    noise_stats as stats,
)
from knotica.core.records import RecordParseError
from knotica.core.records.canary import READINGS_FOLDER, CanaryReading, LookOutcome, LossFigures
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER, CanaryMeasurement

sys.path.insert(0, str(Path(__file__).resolve().parent))  # a script's folder is no package
import canary_holdout_rates as rates  # noqa: E402

#: The canary's scalar is the mean quality, so its pooled spread carries no weight below 1.
CANARY_WEIGHT = 1.0
_TWO_SIDED_TAIL = 0.025
_ONE_SIDED_TAIL = 1.0 - band_stats.BOUND_FRACTION
#: A band is stored with an adoption time; the script reads no clock and never prints this.
_NOT_STORED_AT = datetime(1970, 1, 1, tzinfo=UTC)


class UsageError(Exception):
    """The records given cannot be analysed as two sessions of one measurement."""


class NotAdopted(StrEnum):
    """Why the adoption would not put these repeats into use."""

    TOO_FEW_REPEATS = f"fewer than {bands.MIN_BAND_REPEATS} kept repeats"
    NO_SPREAD = "the spread is zero"


class SizeVerdict(StrEnum):
    """Whether one lost question shows, by the bounds of the spread."""

    SHOWS = "shows"
    DOES_NOT_SHOW = "does not show"
    CANNOT_TELL = "cannot tell"


@dataclass(frozen=True)
class Records:
    measurements: tuple[CanaryMeasurement, ...]
    readings: tuple[CanaryReading, ...]
    skipped: int


@dataclass(frozen=True)
class Bounds:
    """A figure with its two-sided 95% interval and its one-sided 95% bounds."""

    point: float
    lower: float
    upper: float
    lower_one_sided: float
    upper_one_sided: float


@dataclass(frozen=True)
class Contrast:
    """The sessions' means against what the spread within a session allows."""

    difference: float
    bound: float
    between_spread: float


@dataclass(frozen=True)
class Adoption:
    """The band and baseline as the adoption would store them, and the loss they detect."""

    band: bands.CanaryBand
    baseline: bands.CanaryBaseline
    loss: LossFigures


@dataclass(frozen=True)
class SizeCheck:
    upper: float
    lower: float
    threshold: float
    verdict: SizeVerdict


@dataclass(frozen=True)
class Analysis:
    seed: int
    seed_given: bool
    records: Records
    sessions: tuple[CanaryMeasurement, ...]
    repeats: int
    questions: int
    scores: stats.RepeatScores
    summary: stats.SpreadSummary
    pooled: Bounds
    direct: Bounds
    effective_degrees: float
    band_degrees: float
    contrast: Contrast
    adoption: Adoption | NotAdopted
    size: SizeCheck | None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", help="a topic folder, or a canary record")
    parser.add_argument("--seed", type=int, default=None, help="default: the adoption's own")
    rates.add_arguments(parser)
    args = parser.parse_args(argv)
    try:
        analysis = analyze(load_records([Path(given) for given in args.paths]), args.seed)
    except UsageError as failure:
        print(f"canary_holdout_numbers: {failure}", file=sys.stderr)
        return 2
    print(render(analysis), rates.section(analysis, args), sep="\n")
    return 0


def load_records(paths: Sequence[Path]) -> Records:
    """Parse each record at ``paths``; what cannot be read or parsed is counted, never shown."""
    parsed = [_parse(file) for path in paths for file in _record_files(path)]
    return Records(
        tuple(r for r in parsed if isinstance(r, CanaryMeasurement)),
        tuple(r for r in parsed if isinstance(r, CanaryReading)),
        skipped=parsed.count(None),
    )


def _record_files(path: Path) -> list[Path]:
    if not path.is_dir():
        return [path]
    folders = (MEASUREMENTS_FOLDER, READINGS_FOLDER)
    files = [file for folder in folders for file in sorted((path / folder).glob("*.json"))]
    if not files:
        raise UsageError("no canary record under a folder given")
    return files


def _parse(file: Path) -> CanaryMeasurement | CanaryReading | None:
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for kind in (CanaryMeasurement, CanaryReading):
        try:
            return kind.from_json(text)
        except RecordParseError:
            continue
    return None


def analyze(records: Records, seed: int | None = None) -> Analysis:
    """Every number of the report. The bootstrap's draws are the only random ones."""
    sessions = _two_sessions(records.measurements)
    scores = stats.pool_repeats([_scores_of(record) for record in sessions])
    repeats, questions = len(scores.scalars), len(scores.qualities)
    summary = stats.summarize(scores, weight=CANARY_WEIGHT)
    used = band_stats.bootstrap_seed(r.measurement_id for r in sessions) if seed is None else seed
    draws = stats.bootstrap_pooled_spreads(
        scores.qualities, random.Random(used), weight=CANARY_WEIGHT
    )
    pooled = _bootstrap_bounds(summary.pooled_spread, draws)
    direct = _chi_square_bounds(summary.spread_of_runs, repeats)
    adoption = _adoption(sessions, summary, draws)
    failed = summary.independence_check is stats.IndependenceCheck.FAILED
    degrees = stats.effective_degrees_of_freedom(scores.qualities)
    return Analysis(
        seed=used,
        seed_given=seed is not None,
        records=records,
        sessions=tuple(sessions),
        repeats=repeats,
        questions=questions,
        scores=scores,
        summary=summary,
        pooled=pooled,
        direct=direct,
        effective_degrees=degrees,
        band_degrees=repeats - 1 if failed else degrees,
        contrast=_contrast(sessions, summary.spread),
        adoption=adoption,
        size=_size_check(adoption, questions, (direct if failed else pooled).lower_one_sided),
    )


def _two_sessions(measurements: Sequence[CanaryMeasurement]) -> list[CanaryMeasurement]:
    kept = sorted((m for m in measurements if m.repeats > 0), key=lambda m: m.measurement_id)
    if len(kept) != 2:
        raise UsageError(f"two sessions with kept repeats are needed, {len(kept)} found")
    first, second = kept
    for field in ("canary_manifest_sha", "harness_version", "judge_samples"):
        if getattr(first, field) != getattr(second, field):
            raise UsageError(f"the sessions differ in {field}: they are not one measurement")
    if {row.id for row in first.per_question} != {row.id for row in second.per_question}:
        raise UsageError("the sessions did not measure the same questions")
    return kept


def _scores_of(record: CanaryMeasurement) -> stats.RepeatScores:
    rows = sorted(record.per_question, key=lambda row: row.id)
    return stats.RepeatScores(
        scalars=record.scalars,
        qualities=tuple(tuple(score.quality for score in row.scores) for row in rows),
    )


def _bootstrap_bounds(point: float, draws: Sequence[float]) -> Bounds:
    percentile = band_stats.percentile
    return Bounds(
        point=point,
        lower=percentile(draws, _TWO_SIDED_TAIL),
        upper=percentile(draws, 1.0 - _TWO_SIDED_TAIL),
        lower_one_sided=percentile(draws, _ONE_SIDED_TAIL),
        upper_one_sided=percentile(draws, band_stats.BOUND_FRACTION),
    )


def _chi_square_bounds(spread: float, repeats: int) -> Bounds:
    degrees = repeats - 1

    def two_sided(tail: float) -> float:
        return spread * math.sqrt(degrees / stats.chi_square_quantile(tail, degrees))

    return Bounds(
        point=spread,
        lower=two_sided(1.0 - _TWO_SIDED_TAIL),
        upper=two_sided(_TWO_SIDED_TAIL),
        lower_one_sided=spread / stats.independence_limit(repeats),
        upper_one_sided=band_stats.chi_square_bound(spread, repeats),
    )


def _contrast(sessions: Sequence[CanaryMeasurement], spread: float) -> Contrast:
    """The difference of the means against ``2 x spread x sqrt(1/a + 1/b)``, and the standard
    deviation of the means beyond what ``spread`` explains of a mean of that many repeats."""
    means = [fmean(record.scalars) for record in sessions]
    explained = spread**2 * fmean(1.0 / record.repeats for record in sessions)
    return Contrast(
        difference=means[0] - means[1],
        bound=2.0 * spread * math.sqrt(sum(1.0 / record.repeats for record in sessions)),
        between_spread=math.sqrt(max(0.0, variance(means) - explained)),
    )


def _adoption(
    sessions: Sequence[CanaryMeasurement], summary: stats.SpreadSummary, draws: Sequence[float]
) -> Adoption | NotAdopted:
    repeats = sum(record.repeats for record in sessions)
    if repeats < bands.MIN_BAND_REPEATS:
        return NotAdopted.TOO_FEW_REPEATS
    if summary.spread == 0.0:
        return NotAdopted.NO_SPREAD
    last = sessions[-1]
    shared: dict[str, Any] = {
        "harness_version": last.harness_version,
        "judge_samples": last.judge_samples,
        "canary_manifest_sha": last.canary_manifest_sha,
        "measurement_ids": tuple(record.measurement_id for record in sessions),
    }
    upper = band_stats.spread_upper(
        summary.spread,
        check=summary.independence_check,
        spread_of_runs=summary.spread_of_runs,
        repeats=repeats,
        draws=draws,
    )
    stored = bands.CanaryBand(
        spread=summary.spread,
        spread_upper=upper,
        repeats=repeats,
        questions=last.questions,
        adopted_at=_NOT_STORED_AT,
        multiples=bands.Multiples(),
        **shared,
    )
    baseline = bands.CanaryBaseline(
        scalar=summary.mean_scalar,
        baseline_runs=repeats,
        baseline_corpus_ref=last.corpus_ref,
        **shared,
    )
    loss = canary_alarm.loss_figures(bands.CanaryInUse(stored), baseline, size=last.questions)
    if loss is None:
        raise AssertionError("a band in use always has its loss figures")
    return Adoption(stored, baseline, loss)


def _size_check(adoption: Adoption | NotAdopted, questions: int, lower: float) -> SizeCheck | None:
    """One lost question moves the scalar by 1 / questions; it shows when the spread is under
    that over the reach of a one-run reading against the baseline (the loss per unit of spread)."""
    if isinstance(adoption, NotAdopted):
        return None
    threshold = 1.0 / questions / (adoption.loss.detectable_loss / adoption.band.spread)
    upper = adoption.band.spread_upper
    return SizeCheck(upper, lower, threshold, size_verdict(upper, lower, threshold))


def size_verdict(upper: float, lower: float, threshold: float) -> SizeVerdict:
    """Shows: U below the line. Does not show: L at or above it. Cannot tell: otherwise."""
    if upper < threshold:
        return SizeVerdict.SHOWS
    if lower >= threshold:
        return SizeVerdict.DOES_NOT_SHOW
    return SizeVerdict.CANNOT_TELL


def render(a: Analysis) -> str:
    """The report: numbers, the seed and the commits, nothing of a question."""
    scored = sum(reading.outcome is LookOutcome.SCORED for reading in a.records.readings)
    ratio = a.summary.spread_of_runs / a.summary.pooled_spread if a.summary.pooled_spread else 0.0
    return "\n".join(
        [
            "canary holdout numbers",
            f"records read: {len(a.records.measurements)} measurements, {len(a.records.readings)} readings "
            f"({scored} scored); skipped {a.records.skipped}",
            f"repeats kept: {' + '.join(str(s.repeats) for s in a.sessions)}, K = {a.repeats}; "
            f"questions: {a.questions}",
            f"bootstrap seed: {a.seed} ({'given' if a.seed_given else "the adoption's"})",
            _bounds_line("pooled spread (weight 1)", a.pooled)
            + f" ({stats.DEFAULT_RESAMPLES} resamples)",
            _bounds_line("spread of runs", a.direct) + " (chi-square)",
            f"independence check: {a.summary.independence_check.value} (spread of runs "
            f"{ratio:.3f} x pooled, limit {stats.independence_limit(a.repeats):.3f})",
            f"effective degrees of freedom: {a.effective_degrees:.2f} "
            f"(the band's: {a.band_degrees:.2f})",
            *_sessions_lines(a),
            *_band_lines(a),
        ]
    )


def _bounds_line(label: str, b: Bounds) -> str:
    return (
        f"{label}: {b.point:.6f}, 95% interval {b.lower:.6f} to {b.upper:.6f}, "
        f"one-sided 95% bounds L {b.lower_one_sided:.6f} U {b.upper_one_sided:.6f}"
    )


def _sessions_lines(a: Analysis) -> list[str]:
    c = a.contrast
    means = [f"session {i} mean: {fmean(s.scalars):.6f}" for i, s in enumerate(a.sessions, 1)]
    return [
        *means,
        f"difference of the means: {c.difference:+.6f} against 2 x spread x sqrt(1/a + 1/b) = "
        f"{c.bound:.6f}: {'within' if abs(c.difference) <= c.bound else 'beyond'}",
        f"between-session component: {c.between_spread:.6f}",
    ]


def _band_lines(a: Analysis) -> list[str]:
    if isinstance(a.adoption, NotAdopted):
        return [f"band: not put into use ({a.adoption.value}); size check: not made"]
    stored, baseline, loss, size = a.adoption.band, a.adoption.baseline, a.adoption.loss, a.size
    commits = sorted({session.corpus_ref for session in a.sessions})
    split = " (the sessions differ)" if len(commits) > 1 else ""
    lines = [
        f"band: spread {stored.spread:.6f}, spread_upper {stored.spread_upper:.6f}",
        f"baseline: {baseline.scalar:.6f} over {baseline.baseline_runs} runs at "
        f"{', '.join(commits)}{split}",
        f"detectable loss of a one-run reading: {loss.detectable_loss:.6f} "
        f"({loss.detectable_loss_questions:.3f} questions); upper "
        f"{loss.detectable_loss_upper:.6f} ({loss.detectable_loss_upper_questions:.3f} questions)",
    ]
    if size is not None:
        lines.append(
            f"size check: U {size.upper:.6f}, L {size.lower:.6f}, line {size.threshold:.6f}: "
            f"one lost question {size.verdict.value}"
        )
    return lines


if __name__ == "__main__":
    sys.exit(main())
