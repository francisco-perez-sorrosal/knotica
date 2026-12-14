"""The upper bound of the canary's band: seeded, reproducible, never below the spread.

A canary band stores two numbers: its ``spread`` and a ``spread_upper`` that says how
wrong that spread may be. This module computes the second from material the caller
has already gathered. It is pure: no store, no clock, no global generator, and it
draws nothing itself. The adoption hands it the draws of the question-cluster
bootstrap, made with a generator it seeded from :func:`bootstrap_seed`.

What makes the bound the same on every adoption, on Python 3.12 and on 3.13:

- The seed comes from the measurement ids and from nothing else, whatever order the
  ids are named in, so the same measurements always start the same generator.
- It relies on ``random.Random(seed)`` for an integer seed and on ``random()``, the
  one method the standard library documents as giving the same sequence across
  versions. The bootstrap in ``noise_stats`` draws with ``choices``, which is built on
  ``random()`` but whose mapping the library does not promise; the tests pin the first
  values of both, as literals, so a generator that draws differently fails by value.

The 95th percentile is linear interpolation between the two nearest ranks, defined
once here (:func:`percentile`) for the adoption and for the record's script alike, so
the stored bound and the figure the record reports cannot differ by rule.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Sequence
from typing import assert_never

from knotica.core.noise_stats import (
    MIN_REPEATS,
    IndependenceCheck,
    chi_square_quantile,
)

BOUND_FRACTION = 0.95
# One-sided: the 5th percentile of chi-square puts 95% of the probability above it, so
# dividing by it gives the upper limit of a standard deviation at 95% confidence.
_CHI_SQUARE_LOWER_TAIL = 1.0 - BOUND_FRACTION
_SEED_BASE = 16
_ID_SEPARATOR = "\n"


def bootstrap_seed(measurement_ids: Iterable[str]) -> int:
    """The seed of the bootstrap's generator: the SHA-256 of the ids, sorted and joined
    by newlines, read as one integer in base 16."""
    ids = sorted(measurement_ids)
    if not ids:
        raise ValueError("a seed needs at least one measurement id")
    digest = hashlib.sha256(_ID_SEPARATOR.join(ids).encode()).hexdigest()
    return int(digest, _SEED_BASE)


def percentile(draws: Sequence[float], fraction: float) -> float:
    """Linear interpolation between the two nearest ranks of the sorted draws, at
    position ``fraction × (n - 1)``."""
    if not draws:
        raise ValueError("a percentile needs at least one draw")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f"a percentile fraction lies between 0 and 1, got {fraction}")
    ordered = sorted(draws)
    position = fraction * (len(ordered) - 1)
    below, above = math.floor(position), math.ceil(position)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


def chi_square_bound(spread_of_runs: float, repeats: int) -> float:
    """The spread of runs × ``√((K - 1) ÷ q)``, q the 5th percentile of chi-square at
    K - 1 degrees of freedom: 1.6452 at K = 10 and 2.3724 at K = 5."""
    if repeats < MIN_REPEATS:
        raise ValueError(f"a chi-square bound needs at least {MIN_REPEATS} repeats, got {repeats}")
    degrees = repeats - 1
    return spread_of_runs * math.sqrt(
        degrees / chi_square_quantile(_CHI_SQUARE_LOWER_TAIL, degrees)
    )


def spread_upper(
    spread: float,
    *,
    check: IndependenceCheck,
    spread_of_runs: float,
    repeats: int,
    draws: Sequence[float],
) -> float:
    """The band's upper bound: the 95th percentile of the bootstrap's ``draws`` when
    the independence check passed, the chi-square bound on the spread of runs when it
    failed, and never below ``spread``."""
    match check:
        case IndependenceCheck.PASSED:
            bound = percentile(draws, BOUND_FRACTION)
        case IndependenceCheck.FAILED:
            bound = chi_square_bound(spread_of_runs, repeats)
        case _:
            assert_never(check)
    return max(bound, spread)
