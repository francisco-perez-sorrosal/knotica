"""The statistics of a repeat measurement, in the standard library alone.

A measurement evaluates one topic K times cold. Its raw material is the matrix
``qualities[question][repeat]`` of each answer's quality and the K scalars those
repeats produced. Everything here is a pure function of that material, so a record
can be recomputed from its kept scores to the last digit.

Two estimators of the run-to-run spread of one run's scalar compete. The pooled one
reads the questions' own variances (precise, but blind to a shock every question
shares); the direct one is the standard deviation of the K scalars (unbiased by such
a shock, but noisy). The independence check chooses between them: the direct spread
may exceed the pooled one only by what chance allows at K - 1 degrees of freedom.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import combinations
from statistics import fmean, variance

#: The weight answer quality carries in the scalar, ``1 - W_LINT`` in
#: ``evals.scalar``. Held here so the server's import path never loads the evals
#: package; a test pins the two together.
QUALITY_WEIGHT = 0.85

#: A grade or a quality "differs" between two repeats when it moves by more than this.
FLIP_TOLERANCE = 1e-6

#: The independence check fails by chance this often when the repeats are independent.
CHI_SQUARE_LEVEL = 0.95

MIN_REPEATS = 2
DEFAULT_RESAMPLES = 2000

_GAMMA_MAX_TERMS = 10_000
_GAMMA_EPSILON = 1e-15
_GAMMA_TINY = 1e-300
_QUANTILE_RELATIVE_WIDTH = 1e-13
_QUANTILE_MAX_BISECTIONS = 300


class IndependenceCheck(StrEnum):
    """Whether the repeats show a shock shared by every question."""

    PASSED = "passed"
    FAILED = "failed"


@dataclass(frozen=True)
class RepeatScores:
    """The kept material of one or more measurements: K scalars and the quality of
    every question in each of the K repeats."""

    scalars: tuple[float, ...]
    qualities: tuple[tuple[float, ...], ...]

    def __post_init__(self) -> None:
        _require_matrix(self.qualities, len(self.scalars))


@dataclass(frozen=True)
class SpreadSummary:
    """The five numbers a measurement reports about its spread."""

    mean_scalar: float
    pooled_spread: float
    spread_of_runs: float
    independence_check: IndependenceCheck
    spread: float


def summarize(scores: RepeatScores, *, weight: float = QUALITY_WEIGHT) -> SpreadSummary:
    """Report the spread of ``scores``: both estimators, the check, and the one it picks.

    ``weight`` is the share of the scalar that answer quality carries, for the pooled
    estimator only; the direct one reads the scalars as they are."""
    pooled = pooled_spread(scores.qualities, weight=weight)
    direct = spread_of_runs(scores.scalars)
    check = independence_check(pooled, direct, len(scores.scalars))
    return SpreadSummary(
        mean_scalar=mean_scalar(scores.scalars),
        pooled_spread=pooled,
        spread_of_runs=direct,
        independence_check=check,
        spread=select_spread(check, pooled, direct),
    )


def pool_repeats(parts: Sequence[RepeatScores]) -> RepeatScores:
    """Treat several measurements as one: their repeats concatenated, question by question.

    The questions must be the same, in the same order; the caller (the adoption)
    refuses measurements of different golden sets before it gets here.
    """
    if not parts:
        raise ValueError("nothing to pool")
    questions = len(parts[0].qualities)
    if any(len(part.qualities) != questions for part in parts):
        raise ValueError("measurements to pool must cover the same questions")
    scalars = tuple(s for part in parts for s in part.scalars)
    qualities = tuple(
        tuple(q for part in parts for q in part.qualities[i]) for i in range(questions)
    )
    return RepeatScores(scalars=scalars, qualities=qualities)


# ---------------------------------------------------------------------------
# The two estimators and the check between them
# ---------------------------------------------------------------------------


def mean_scalar(scalars: Sequence[float]) -> float:
    """The mean of the repeats' scalars."""
    if not scalars:
        raise ValueError("no scalars to average")
    return fmean(scalars)


def pooled_spread(qualities: Sequence[Sequence[float]], *, weight: float = QUALITY_WEIGHT) -> float:
    """Spread of one run's scalar, estimated from the questions' own variances.

    ``weight × √(Σ per-question sample variance) ÷ n``: exact when lint and the cost
    factor are fixed and questions vary independently within a run. The main
    evaluation's scalar carries quality at ``QUALITY_WEIGHT``; a scalar that is the mean
    quality alone (the canary's) is at weight 1.
    """
    variances = question_variances(qualities)
    return weight * math.sqrt(math.fsum(variances)) / len(variances)


def spread_of_runs(scalars: Sequence[float]) -> float:
    """The sample standard deviation of the repeats' scalars (divisor K - 1)."""
    _require_repeats(len(scalars))
    return math.sqrt(_sample_variance(scalars))


def independence_check(pooled: float, direct: float, repeats: int) -> IndependenceCheck:
    """``FAILED`` when the direct spread exceeds the pooled one by more than chance allows."""
    if direct > pooled * independence_limit(repeats):
        return IndependenceCheck.FAILED
    return IndependenceCheck.PASSED


def independence_limit(repeats: int) -> float:
    """``√(q ÷ (K - 1))``, q the 95th percentile of chi-square at K - 1 degrees of
    freedom: 1.540 at K = 5 and 1.371 at K = 10."""
    _require_repeats(repeats)
    degrees = repeats - 1
    return math.sqrt(chi_square_quantile(CHI_SQUARE_LEVEL, degrees) / degrees)


def select_spread(check: IndependenceCheck, pooled: float, direct: float) -> float:
    """The pooled spread when the check passed, the direct one when it failed."""
    return pooled if check is IndependenceCheck.PASSED else direct


def question_variances(qualities: Sequence[Sequence[float]]) -> list[float]:
    """Each question's sample variance of quality across the repeats."""
    _require_matrix(qualities)
    return [_sample_variance(row) for row in qualities]


def effective_degrees_of_freedom(qualities: Sequence[Sequence[float]]) -> float:
    """Welch–Satterthwaite: ``(Σ s²)² ÷ Σ (s⁴ ÷ (K - 1))``; 0 when no question moved.

    Reads about n × (K - 1) when the noise is spread over many questions and about
    K - 1 when a few questions carry it.
    """
    variances = question_variances(qualities)
    repeats = len(qualities[0])
    denominator = math.fsum(v * v for v in variances) / (repeats - 1)
    if denominator == 0.0:
        return 0.0
    return math.fsum(variances) ** 2 / denominator


# ---------------------------------------------------------------------------
# How each question moved: shares of the K(K - 1) / 2 pairs of its repeats
# ---------------------------------------------------------------------------


def flip_rate(qualities: Sequence[float]) -> float:
    """Share of pairs whose quality differs by more than one millionth."""
    return _pair_share(qualities, _moved)


def accuracy_flip_rate(grades: Sequence[float]) -> float:
    """Share of pairs whose accuracy grade differs by more than one millionth."""
    return _pair_share(grades, _moved)


def citation_flip_rate(validities: Sequence[float]) -> float:
    """Share of pairs whose citation validity differs by more than one millionth."""
    return _pair_share(validities, _moved)


def answer_change_rate(answers: Sequence[str]) -> float:
    """Share of pairs whose answer texts differ."""
    return _pair_share(answers, lambda a, b: a != b)


def regrade_flip_rate(answers: Sequence[str], grades: Sequence[float]) -> float:
    """Share of pairs with identical answer texts and differing accuracy grades:
    the judge moved while the answer stood still."""
    if len(answers) != len(grades):
        raise ValueError("one grade per answer")
    pairs = list(combinations(zip(answers, grades, strict=True), 2))
    _require_repeats(len(answers))
    regraded = sum(a1 == a2 and _moved(g1, g2) for (a1, g1), (a2, g2) in pairs)
    return regraded / len(pairs)


def variance_shares(qualities: Sequence[Sequence[float]]) -> list[float | None]:
    """Each question's variance of quality as a share of the sum over all questions;
    ``None`` throughout when no question moved."""
    variances = question_variances(qualities)
    total = math.fsum(variances)
    if total == 0.0:
        return [None] * len(variances)
    return [v / total for v in variances]


def topic_flip_rate(flip_rates: Sequence[float]) -> float:
    """The mean of the questions' flip rates."""
    if not flip_rates:
        raise ValueError("no flip rates to average")
    return fmean(flip_rates)


# ---------------------------------------------------------------------------
# The question-cluster bootstrap
# ---------------------------------------------------------------------------


def bootstrap_pooled_spreads(
    qualities: Sequence[Sequence[float]],
    rng: random.Random,
    *,
    resamples: int = DEFAULT_RESAMPLES,
    sample_size: int | None = None,
    weight: float = QUALITY_WEIGHT,
) -> list[float]:
    """Pooled spread of ``resamples`` draws of questions, with replacement, each
    carrying all its repeats; ``sample_size`` questions per draw (all, by default).

    Drawing fewer questions than were measured estimates the spread of a smaller
    golden set. The randomness is the caller's ``rng``, so a seed reproduces every number.
    """
    variances = question_variances(qualities)
    size = len(variances) if sample_size is None else sample_size
    if size < 1 or resamples < 1:
        raise ValueError("a bootstrap needs at least one question and one resample")
    return [
        weight * math.sqrt(math.fsum(rng.choices(variances, k=size))) / size
        for _ in range(resamples)
    ]


# ---------------------------------------------------------------------------
# The exact 95th percentile of chi-square: regularized incomplete gamma, then bisection
# ---------------------------------------------------------------------------


def chi_square_quantile(probability: float, degrees: int) -> float:
    """The ``probability`` quantile of chi-square at ``degrees`` degrees of freedom."""
    if not 0.0 < probability < 1.0:
        raise ValueError("probability must lie strictly between 0 and 1")
    if degrees < 1:
        raise ValueError("degrees of freedom must be at least 1")
    shape = degrees / 2.0
    low, high = 0.0, float(degrees)
    while _lower_gamma(shape, high / 2.0) < probability:
        low, high = high, high * 2.0
    for _ in range(_QUANTILE_MAX_BISECTIONS):
        if high - low <= _QUANTILE_RELATIVE_WIDTH * high:
            break
        middle = (low + high) / 2.0
        if _lower_gamma(shape, middle / 2.0) < probability:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def _lower_gamma(shape: float, x: float) -> float:
    """The regularized lower incomplete gamma ``P(shape, x)``."""
    if x <= 0.0:
        return 0.0
    if x < shape + 1.0:
        return _gamma_series(shape, x)
    return 1.0 - _gamma_continued_fraction(shape, x)


def _gamma_prefactor(shape: float, x: float) -> float:
    return math.exp(-x + shape * math.log(x) - math.lgamma(shape))


def _gamma_series(shape: float, x: float) -> float:
    """``P(shape, x)`` by its power series, which converges fast for x < shape + 1."""
    term = 1.0 / shape
    total = term
    denominator = shape
    for _ in range(_GAMMA_MAX_TERMS):
        denominator += 1.0
        term *= x / denominator
        total += term
        if abs(term) < abs(total) * _GAMMA_EPSILON:
            return total * _gamma_prefactor(shape, x)
    raise ArithmeticError("incomplete gamma series did not converge")


def _gamma_continued_fraction(shape: float, x: float) -> float:
    """``Q(shape, x) = 1 - P`` by Lentz's continued fraction, for x >= shape + 1."""
    b = x + 1.0 - shape
    c = 1.0 / _GAMMA_TINY
    d = 1.0 / b
    fraction = d
    for i in range(1, _GAMMA_MAX_TERMS):
        a = -i * (i - shape)
        b += 2.0
        d = _nonzero(a * d + b)
        c = _nonzero(b + a / c)
        d = 1.0 / d
        delta = d * c
        fraction *= delta
        if abs(delta - 1.0) < _GAMMA_EPSILON:
            return fraction * _gamma_prefactor(shape, x)
    raise ArithmeticError("incomplete gamma continued fraction did not converge")


def _nonzero(value: float) -> float:
    return value if abs(value) >= _GAMMA_TINY else _GAMMA_TINY


# ---------------------------------------------------------------------------
# Shared small pieces
# ---------------------------------------------------------------------------


def _sample_variance(values: Sequence[float]) -> float:
    """Exact in the standard library's rational arithmetic: identical values give 0.0,
    where centring on the floating-point mean can leave a spread of one unit in the last place."""
    return float(variance(values))


def _moved(first: float, second: float) -> bool:
    return abs(first - second) > FLIP_TOLERANCE


def _pair_share[T](values: Sequence[T], differs: Callable[[T, T], bool]) -> float:
    _require_repeats(len(values))
    pairs = list(combinations(values, 2))
    return sum(differs(a, b) for a, b in pairs) / len(pairs)


def _require_repeats(repeats: int) -> None:
    if repeats < MIN_REPEATS:
        raise ValueError(f"a spread needs at least {MIN_REPEATS} repeats, got {repeats}")


def _require_matrix(qualities: Sequence[Sequence[float]], repeats: int | None = None) -> None:
    if not qualities:
        raise ValueError("a measurement needs at least one question")
    width = len(qualities[0]) if repeats is None else repeats
    _require_repeats(width)
    if any(len(row) != width for row in qualities):
        raise ValueError("every question needs one quality per repeat")
