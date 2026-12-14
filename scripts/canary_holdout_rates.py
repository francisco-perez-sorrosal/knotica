"""How often the canary's alarm fires on a wiki that has not changed, by two methods.

Pure functions over the canary's quality matrix (a row per question, a column per kept
repeat); ``canary_holdout_numbers.py`` imports this module and prints the section it renders.
Offline and read-only: the only randomness is a seeded generator, and what is returned is
aggregates, the seeds and the number of draws.

The alarm fires on a one-run reading that falls below the baseline by more than the alarm
multiple times the band times the square root of ``1 + 1 / baseline_runs``. Each *world* is
one adoption (a band and a baseline, drawn once) followed by up to ``max(LOOK_COUNTS)``
looks that share them; a world's first firing look answers every look count at once.

* Simulation: true spread 1; the band is the square root of a chi-square draw over its
  degrees of freedom; the baseline is the mean of ``baseline_runs`` Gaussian readings; every
  look is a Gaussian reading. The result is independent of the real spread.
* Resampling: each question's recorded scores are resampled into as many repeats as were
  kept, the band and baseline are recomputed from them by the adoption's rules (the spread
  at weight 1, the independence check, the mean), and every look draws each question's score
  from the recorded ones, shifted by a draw of the between-session component. A resample the
  adoption would put no band into use for (too few repeats, a pooled spread of zero) has no
  alarm: it fires at no look, is counted, and stays among the worlds every rate is taken over.

``random()`` is the only generator call promised stable across Python versions: a seed
reproduces a report on the same interpreter, not necessarily on another.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import platform
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import Enum, StrEnum
from statistics import NormalDist
from typing import Any

from knotica.core import noise_stats as stats
from knotica.core.band import MIN_BAND_REPEATS

DEFAULT_DRAWS = 40_000
LOOK_COUNTS = (1, 10, 50)
#: The look count at which the two methods are compared, as the rule for the honest one says.
HONEST_AT_LOOKS = 10
#: Two figures differ when the larger is more than this many times the smaller (zero against a
#: positive figure included).
DISAGREEMENT = 1.5
_Z = NormalDist().inv_cdf(0.975)
_SEED_BYTES = 8
Matrix = tuple[tuple[float, ...], ...]


class NoBand(Enum):
    """The outcome of a world whose measurements the adoption puts no band into use for."""

    WORLD = "no band"


@dataclass(frozen=True)
class Worlds:
    """The first firing look of each world (``None``: none fired), and how many had no band."""

    first_fires: list[int | None]
    no_band: int = 0


WorldMaker = Callable[["World", random.Random, int], Worlds]


class Method(StrEnum):
    SIMULATION = "simulation"
    RESAMPLING = "resampling"


@dataclass(frozen=True)
class World:
    """What both methods need of the adopted band and of the measured repeats."""

    qualities: Matrix
    baseline_runs: int
    band_degrees: float
    between_spread: float
    alarm_multiple: float

    def __post_init__(self) -> None:
        stats.question_variances(self.qualities)
        if self.baseline_runs < 1 or self.band_degrees <= 0.0 or self.between_spread < 0.0:
            raise ValueError("a world needs a baseline, degrees of freedom and a spread >= 0")


@dataclass(frozen=True)
class Rate:
    """``hits`` of ``draws`` worlds fired at least once within ``looks`` looks."""

    looks: int
    hits: int
    draws: int

    def __post_init__(self) -> None:
        if not 0 <= self.hits <= self.draws or self.draws < 1:
            raise ValueError("a rate needs at least one draw and hits between 0 and the draws")

    @property
    def value(self) -> float:
        return self.hits / self.draws

    @property
    def interval(self) -> tuple[float, float]:
        """The 95% Wilson interval of the number of draws (their sampling error alone)."""
        n, p = self.draws, self.value
        centre = (p + _Z**2 / (2 * n)) / (1 + _Z**2 / n)
        half = _Z * math.sqrt(p * (1 - p) / n + _Z**2 / (4 * n**2)) / (1 + _Z**2 / n)
        return max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class MethodRun:
    method: Method
    seed: int
    rates: tuple[Rate, ...]
    no_band: int = 0

    def rate(self, looks: int) -> Rate:
        return next(rate for rate in self.rates if rate.looks == looks)


@dataclass(frozen=True)
class Estimate:
    world: World
    draws: int
    simulation: MethodRun
    resampling: MethodRun


def estimate(world: World, seed: int, draws: int = DEFAULT_DRAWS) -> Estimate:
    """Both methods over ``draws`` worlds each, under seeds derived from ``seed``."""
    seeds = {method: derive_seed(seed, method) for method in Method}
    simulated = _run(world, Method.SIMULATION, seeds, draws, _simulated_world)
    resampled = _run(world, Method.RESAMPLING, seeds, draws, _resampled_worlds)
    return Estimate(world, draws, simulated, resampled)


def derive_seed(seed: int, method: Method) -> int:
    """One seed per method, so the one the report was given reproduces both."""
    digest = hashlib.sha256(f"{seed}\n{method.value}".encode()).digest()
    return int.from_bytes(digest[:_SEED_BYTES], "big")


def _run(
    world: World, method: Method, seeds: dict[Method, int], draws: int, make: WorldMaker
) -> MethodRun:
    worlds = make(world, random.Random(seeds[method]), draws)
    return MethodRun(method, seeds[method], tally(worlds.first_fires), worlds.no_band)


def tally(
    first_fires: Sequence[int | None], looks: Sequence[int] = LOOK_COUNTS
) -> tuple[Rate, ...]:
    """The share of worlds that fired within each look count; a world is its first firing look
    (1 for the first), or ``None`` when no look fired."""
    draws = len(first_fires)
    return tuple(
        Rate(k, sum(fired is not None and fired <= k for fired in first_fires), draws)
        for k in looks
    )


def alarm_threshold(band: float, baseline_runs: int, multiple: float) -> float:
    """How far below the baseline a one-run reading must fall to fire."""
    return multiple * band * math.sqrt(1.0 + 1.0 / baseline_runs)


def first_fire(readings: Iterable[float], baseline: float, threshold: float) -> int | None:
    """The 1-based look whose reading falls below the baseline by more than ``threshold``."""
    return next(
        (n for n, reading in enumerate(readings, 1) if reading < baseline - threshold), None
    )


# ---------------------------------------------------------------------------
# Simulation: everything in units of the true spread
# ---------------------------------------------------------------------------


def _simulated_world(world: World, rng: random.Random, draws: int) -> Worlds:
    return Worlds([_one_simulated_world(world, rng) for _ in range(draws)])


def _one_simulated_world(world: World, rng: random.Random) -> int | None:
    nu, runs = world.band_degrees, world.baseline_runs
    band = math.sqrt(2.0 * rng.gammavariate(nu / 2.0, 1.0) / nu)  # chi-square(nu) / nu
    baseline = rng.gauss(0.0, 1.0 / math.sqrt(runs))
    looks = (rng.gauss(0.0, 1.0) for _ in range(max(LOOK_COUNTS)))
    return first_fire(looks, baseline, alarm_threshold(band, runs, world.alarm_multiple))


# ---------------------------------------------------------------------------
# Resampling: the recorded scores are the truth
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Recorded:
    """The recorded matrix split into the questions that never moved and those that did."""

    constant_total: float
    varying: Matrix
    questions: int
    repeats: int
    independence_limit: float


def _recorded(world: World) -> _Recorded:
    moving = [row for row in world.qualities if len(set(row)) > 1]
    still = [row[0] for row in world.qualities if len(set(row)) == 1]
    repeats = len(world.qualities[0])
    return _Recorded(
        constant_total=math.fsum(still),
        varying=tuple(moving),
        questions=len(world.qualities),
        repeats=repeats,
        independence_limit=stats.independence_limit(repeats),
    )


def _resampled_worlds(world: World, rng: random.Random, draws: int) -> Worlds:
    recorded = _recorded(world)
    drawn = [_one_resampled_world(world, recorded, rng) for _ in range(draws)]
    return Worlds(
        [None if isinstance(world_fire, NoBand) else world_fire for world_fire in drawn],
        no_band=drawn.count(NoBand.WORLD),
    )


def _one_resampled_world(
    world: World, recorded: _Recorded, rng: random.Random
) -> int | None | NoBand:
    rows = [rng.choices(row, k=recorded.repeats) for row in recorded.varying]
    adopted = _adopted(recorded, rows)
    if adopted is None:
        return NoBand.WORLD
    band, baseline = adopted
    looks = _resampled_readings(world, recorded, rng)
    return first_fire(
        looks, baseline, alarm_threshold(band, world.baseline_runs, world.alarm_multiple)
    )


def _adopted(recorded: _Recorded, resampled: list[list[float]]) -> tuple[float, float] | None:
    """The band and the baseline the adoption's rules give a resample: the pooled spread at
    weight 1 unless the spread of the runs shows a shared shock, and the mean of the scalars;
    ``None`` where the adoption puts no band into use.

    The adoption refuses on fewer kept repeats than ``MIN_BAND_REPEATS`` and on a pooled
    spread of zero (every other refusal is about the records, not the resample). It decides
    both inline, so no function of its own can be called: this restates them, and a test
    holds the restatement to the adoption's behaviour.

    Only the questions that move contribute to the pooled spread, and the variances are
    plain floating-point ones: `summarize` computes them in exact rationals, which at this
    many worlds is minutes (a test holds the two equal)."""
    scalars = _scalars(recorded, resampled, recorded.repeats)
    pooled = math.sqrt(math.fsum(_variance(row) for row in resampled)) / recorded.questions
    if recorded.repeats < MIN_BAND_REPEATS or pooled <= 0.0:
        return None
    direct = math.sqrt(_variance(scalars))
    failed = direct > pooled * recorded.independence_limit
    return (direct if failed else pooled), math.fsum(scalars) / len(scalars)


def _resampled_readings(world: World, recorded: _Recorded, rng: random.Random) -> list[float]:
    """Every look's one-run reading: one recorded score per question, and the session's shift."""
    looks = max(LOOK_COUNTS)
    picks = [rng.choices(row, k=looks) for row in recorded.varying]
    shifts = (
        rng.gauss(0.0, world.between_spread) if world.between_spread else 0.0 for _ in range(looks)
    )
    return [scalar + shift for scalar, shift in zip(_scalars(recorded, picks, looks), shifts)]


def _scalars(recorded: _Recorded, rows: list[list[float]], width: int) -> list[float]:
    """The mean quality of each of ``width`` columns: the still questions and the moving ones."""
    totals = [math.fsum(column) for column in zip(*rows)] if rows else [0.0] * width
    return [(recorded.constant_total + total) / recorded.questions for total in totals]


def _variance(values: Sequence[float]) -> float:
    if values.count(values[0]) == len(values):
        return 0.0
    mean = math.fsum(values) / len(values)
    return math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)


# ---------------------------------------------------------------------------
# Which figure to believe, and what a canary question reaches
# ---------------------------------------------------------------------------


def disagree(first: Rate, second: Rate) -> bool:
    """The larger is more than ``DISAGREEMENT`` times the smaller (a zero against a figure
    above zero included; two zeros agree)."""
    low, high = sorted((first.value, second.value))
    return high > DISAGREEMENT * low


def honest(simulated: MethodRun, resampled: MethodRun) -> tuple[MethodRun, MethodRun, bool]:
    """The method whose figure at ``HONEST_AT_LOOKS`` looks stands, the other, and whether
    they disagreed: the larger when they do, the simulated one otherwise."""
    sim, res = simulated.rate(HONEST_AT_LOOKS), resampled.rate(HONEST_AT_LOOKS)
    if disagree(sim, res) and res.value > sim.value:
        return resampled, simulated, True
    return simulated, resampled, disagree(sim, res)


def damage_reach(size: int, eligible: int) -> float:
    """The share of damage confined to one record that a canary question reaches."""
    return min(1.0, size / eligible)


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be a whole number of at least 1")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--draws",
        type=positive_int,
        default=DEFAULT_DRAWS,
        help=f"worlds per false-alarm method (default {DEFAULT_DRAWS})",
    )
    parser.add_argument(
        "--eligible-records",
        type=positive_int,
        default=None,
        help="records a canary question may rest on, for the share of damage it reaches",
    )


def section(analysis: Any, args: argparse.Namespace) -> str:
    """The section for the script's ``Analysis`` (read by attribute, so this module imports
    nothing of the script): the rates of the band its adoption would put into use, or why not."""
    adoption = analysis.adoption
    if isinstance(adoption, str):  # why the adoption would not stand
        return f"false-alarm rates: not made ({adoption})"
    world = World(
        qualities=analysis.scores.qualities,
        baseline_runs=analysis.repeats,
        band_degrees=analysis.band_degrees,
        between_spread=analysis.contrast.between_spread,
        alarm_multiple=adoption.band.multiples.alarm,
    )
    result = estimate(world, analysis.seed, args.draws)
    return render(
        result,
        size=analysis.questions,
        eligible=args.eligible_records,
        interpreter=interpreter_name(),
    )


def interpreter_name() -> str:
    """The interpreter the draws were made on, as the report names it."""
    return f"{platform.python_implementation()} {platform.python_version()}"


# ---------------------------------------------------------------------------
# The section of the report
# ---------------------------------------------------------------------------


def render(result: Estimate, *, size: int, eligible: int | None, interpreter: str) -> str:
    """The section: each figure with its seed, draws and interval, the rule, the limits, and
    the interpreter the draws were made on (an input, so the text is a function of its
    arguments)."""
    world, multiple = result.world, result.world.alarm_multiple
    stood, other, differ = honest(result.simulation, result.resampling)
    verdict = (
        f"the two differ by more than {DISAGREEMENT:g} times, so the larger stands"
        if differ
        else f"the two agree within {DISAGREEMENT:g} times, so the simulated one stands"
    )
    return "\n".join(
        [
            f"false alarms on an unchanged wiki: {result.draws} worlds per method, "
            f"{' / '.join(str(k) for k in LOOK_COUNTS)} looks",
            f"alarm: a one-run reading falls below the baseline by more than {multiple:g} x the "
            f"band x sqrt(1 + 1/{world.baseline_runs}); the band has {world.band_degrees:.2f} "
            f"degrees of freedom",
            _method_line(result.simulation, result.draws),
            _method_line(result.resampling, result.draws),
            f"resampling: {result.resampling.no_band} of {result.draws} worlds had no band (the "
            "adoption refuses a spread of zero and fewer repeats than a band rests on); they "
            "fire at no look and count in every rate above",
            f"drawn on {interpreter}, under the seeds above: the draws use gauss, gammavariate "
            "and choices, which the standard library does not promise equal across versions, "
            "so a figure is reproducible on the interpreter named",
            f"exact band, Gaussian readings, one look: {_pct(NormalDist().cdf(-multiple))} "
            "(no draws, no seed; the band is taken as known)",
            f"honest figure at {HONEST_AT_LOOKS} looks: {_pct(stood.rate(HONEST_AT_LOOKS).value)} "
            f"({stood.method.value}, seed {stood.seed}); {verdict}; "
            f"{other.method.value}: {_pct(other.rate(HONEST_AT_LOOKS).value)}",
            f"the intervals are 95% (Wilson) for {result.draws} draws; they carry the draws' "
            "sampling error and none from the records, which are taken as given",
            "simulation assumes Gaussian readings of one spread, a band measured with the "
            "degrees of freedom above and no shift between sessions",
            f"resampling assumes the recorded repeats are the truth, questions independent "
            f"of each other, and a shift between sessions of {world.between_spread:.6f} "
            "(the measured component) at every look; the two disagree where the recorded "
            "scores are lumpy or shifted between sessions",
            "resampling cannot produce a flip never seen in the recorded repeats",
            _damage_line(size, eligible),
        ]
    )


def _method_line(run: MethodRun, draws: int) -> str:
    figures = "; ".join(_rate_text(rate) for rate in run.rates)
    return f"{run.method.value} (seed {run.seed}, {draws} draws): {figures}"


def _rate_text(rate: Rate) -> str:
    low, high = rate.interval
    noun = "look" if rate.looks == 1 else "looks"
    return f"{rate.looks} {noun} {_pct(rate.value)} ({_pct(low)} to {_pct(high)})"


def _damage_line(size: int, eligible: int | None) -> str:
    if eligible is None:
        return "damage confined to one record: not computed (give --eligible-records)"
    return (
        f"damage confined to one record: a canary question reaches it in "
        f"{_pct(damage_reach(size, eligible))} of cases ({size} questions / {eligible} "
        "eligible records, as given)"
    )


def _pct(value: float) -> str:
    return f"{100.0 * value:.2f}%"
