"""The one decision every comparison of a scalar with its reference goes through.

A reading is ``better`` than its reference, ``worse``, or ``within_noise`` of it. The
margin is a multiple of the standard error of that comparison,
``sigma * sqrt(1/a + 1/b)``, where sigma is the topic's band (the run-to-run spread of
one evaluation's scalar) and a and b are the runs the reading and the reference each
average; it shrinks as either side averages more. A difference exactly on a threshold
is not beyond it, so it is ``within_noise``. With no band the standard error is zero
and the decision is the sign of the difference, which is how every member compared
before a band existed. A reading or a reference that is not a finite number (a NaN or
an infinity of either sign) is ``worse``, whatever the other side, the band and the
multiples: such a number never passes a gate, raises a baseline or clears a variant.
A comparison may still hold one, so a stored NaN is decided rather than crashing a read.

The places that compare are a closed set of members, held here as data: which
verdicts each passes (or fires, or flags) on, which named multiple sets each threshold
its outcome turns on, whether a band may apply to it at all, and what its reading is
(the main scalar, the main set's answer quality, or a canary reading). Choosing a
member's actual band, multiples and run counts is the caller's assembly, not this
module's.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

#: Multiples are counted in standard errors of the comparison, and bounded so a
#: mistyped value cannot switch a gate off.
MIN_MULTIPLE = 0.0
MAX_MULTIPLE = 10.0
MIN_RUNS = 1


class Verdict(StrEnum):
    """How a reading stands against its reference, in units of the comparison's noise."""

    BETTER = "better"
    WORSE = "worse"
    WITHIN_NOISE = "within_noise"


@dataclass(frozen=True, kw_only=True)
class Comparison:
    """Everything the decision reads, and nothing else.

    ``sigma`` is the band in use, or None when no band is (or the member never takes
    one); each run count is at least one.
    """

    reading: float
    reference: float
    reading_runs: int
    reference_runs: int
    sigma: float | None
    worse_multiple: float
    better_multiple: float

    def __post_init__(self) -> None:
        for name, runs in (
            ("reading_runs", self.reading_runs),
            ("reference_runs", self.reference_runs),
        ):
            if runs < MIN_RUNS:
                raise ValueError(f"{name} must be at least {MIN_RUNS}, got {runs}")
        if self.sigma is not None and not (math.isfinite(self.sigma) and self.sigma > 0):
            raise ValueError(f"sigma must be None or a finite number above zero, got {self.sigma}")
        for name, multiple in (
            ("worse_multiple", self.worse_multiple),
            ("better_multiple", self.better_multiple),
        ):
            # A NaN fails both bounds, so it is refused here too.
            if not MIN_MULTIPLE <= multiple <= MAX_MULTIPLE:
                raise ValueError(
                    f"{name} must be a number from {MIN_MULTIPLE} to {MAX_MULTIPLE}, got {multiple}"
                )

    @property
    def standard_error(self) -> float:
        """The standard error of the difference, zero when no band is in use."""
        if self.sigma is None:
            return 0.0
        return self.sigma * math.sqrt(1 / self.reading_runs + 1 / self.reference_runs)


def decide(comparison: Comparison) -> Verdict:
    """``better`` beyond the better margin, ``worse`` beyond the worse one, else noise;
    ``worse`` whenever either side is not a finite number."""
    if not (math.isfinite(comparison.reading) and math.isfinite(comparison.reference)):
        return Verdict.WORSE
    difference = comparison.reading - comparison.reference
    error = comparison.standard_error
    if difference > comparison.better_multiple * error:
        return Verdict.BETTER
    if difference < -(comparison.worse_multiple * error):
        return Verdict.WORSE
    return Verdict.WITHIN_NOISE


class Member(StrEnum):
    """The closed set of places that compare a scalar with its reference, each named
    by what it decides. A new member is a change to the specification."""

    LOOP_VERDICT = "loop_verdict"
    HIGH_WATER_RAISE = "high_water_raise"
    STATUS_GATE = "status_gate"
    UNREACHABLE_BASELINE_FINDING = "unreachable_baseline_finding"
    UNREACHABLE_BASELINE_REFUSAL = "unreachable_baseline_refusal"
    SOURCE_CANDIDATE_GATE = "source_candidate_gate"
    PROMPT_CANDIDATE_GATE = "prompt_candidate_gate"
    COMPILE_ACCEPTANCE = "compile_acceptance"
    ARENA_CLEARANCE = "arena_clearance"
    SCOREBOARD_BEATS_BASELINE = "scoreboard_beats_baseline"
    SCOREBOARD_COMPILE_AGAINST_BASELINE = "scoreboard_compile_against_baseline"
    SCOREBOARD_COMPILE_AGAINST_BEFORE = "scoreboard_compile_against_before"
    CANARY_ALARM_CANARY = "canary_alarm_canary"
    CANARY_ALARM_MAIN = "canary_alarm_main"
    TOPIC_TREND = "topic_trend"


#: The topic's stored multiple a threshold takes: the one-time gates' ``worse``, the
#: ``better`` margin, or the ``alarm`` of the comparisons made on every pass.
WorseMultiple = Literal["worse", "alarm"]
BetterMultiple = Literal["better", "alarm"]

#: ``never`` for a compile's scores, a word-overlap score on another instrument than
#: the scalar the band was measured on; ``except_compile_row`` for a scoreboard flag
#: whose row may hold either.
BandUse = Literal["applies", "never", "except_compile_row"]

#: What a member's reading is, and so which band it is decided under: the main scalar
#: under the main band; the main set's answer quality under the main band's spread in
#: answer-quality units; a canary reading under the canary's band.
Reads = Literal["main-scalar", "main-answers", "canary"]


@dataclass(frozen=True)
class MemberRule:
    """One member's row: the verdicts it passes, fires or flags on, the multiple of
    each threshold that outcome turns on (None for a threshold it does not), whether a
    band may apply, and what it reads."""

    passes: frozenset[Verdict]
    worse_multiple: WorseMultiple | None
    better_multiple: BetterMultiple | None
    band: BandUse
    reads: Reads = "main-scalar"

    def __post_init__(self) -> None:
        if not self.passes:
            raise ValueError("passes must name at least one verdict")
        # An outcome turns on a threshold when the verdicts either side of it differ.
        noise_passes = Verdict.WITHIN_NOISE in self.passes
        if (Verdict.BETTER in self.passes) != noise_passes and self.better_multiple is None:
            raise ValueError(
                "better_multiple must be named: the outcome turns on the better threshold"
            )
        if (Verdict.WORSE in self.passes) != noise_passes and self.worse_multiple is None:
            raise ValueError(
                "worse_multiple must be named: the outcome turns on the worse threshold"
            )


_NOT_WORSE = frozenset({Verdict.BETTER, Verdict.WITHIN_NOISE})
_ONLY_BETTER = frozenset({Verdict.BETTER})
_ONLY_WORSE = frozenset({Verdict.WORSE})
_ONLY_NOISE = frozenset({Verdict.WITHIN_NOISE})

#: The closed set as data. The comparisons made on every pass (the loop's verdict,
#: the raise, the status gate) use the alarm multiple; the unreachable finding and
#: its refusal use the worse multiple, because they say what the candidate gates
#: would refuse. The status gate names a better multiple only for the verdict it reports.
#: The alarm's two sides, decided once when a canary reading is scored: the canary's
#: fires on a fall at the alarm multiple (it names no better one); the main set's holds
#: unless its answers fell at the alarm multiple, and says ``better`` at the better one.
#: The topic's trend passes only within noise: a move either way at the alarm multiple is
#: what it reports.
MEMBER_RULES: Mapping[Member, MemberRule] = MappingProxyType(
    {
        Member.LOOP_VERDICT: MemberRule(_NOT_WORSE, "alarm", None, "applies"),
        Member.HIGH_WATER_RAISE: MemberRule(_ONLY_BETTER, None, "alarm", "applies"),
        Member.STATUS_GATE: MemberRule(_NOT_WORSE, "alarm", "better", "applies"),
        Member.UNREACHABLE_BASELINE_FINDING: MemberRule(_ONLY_WORSE, "worse", None, "applies"),
        Member.UNREACHABLE_BASELINE_REFUSAL: MemberRule(_ONLY_WORSE, "worse", None, "applies"),
        Member.SOURCE_CANDIDATE_GATE: MemberRule(_NOT_WORSE, "worse", None, "applies"),
        Member.PROMPT_CANDIDATE_GATE: MemberRule(_NOT_WORSE, "worse", None, "applies"),
        Member.COMPILE_ACCEPTANCE: MemberRule(_ONLY_BETTER, None, "better", "never"),
        Member.ARENA_CLEARANCE: MemberRule(_ONLY_BETTER, None, "better", "applies"),
        Member.SCOREBOARD_BEATS_BASELINE: MemberRule(
            _ONLY_BETTER, None, "better", "except_compile_row"
        ),
        Member.SCOREBOARD_COMPILE_AGAINST_BASELINE: MemberRule(
            _ONLY_BETTER, None, "better", "never"
        ),
        Member.SCOREBOARD_COMPILE_AGAINST_BEFORE: MemberRule(_ONLY_BETTER, None, "better", "never"),
        Member.CANARY_ALARM_CANARY: MemberRule(_ONLY_WORSE, "alarm", None, "applies", "canary"),
        Member.CANARY_ALARM_MAIN: MemberRule(
            _NOT_WORSE, "alarm", "better", "applies", "main-answers"
        ),
        Member.TOPIC_TREND: MemberRule(_ONLY_NOISE, "alarm", "alarm", "applies"),
    }
)


def passes(member: Member, verdict: Verdict) -> bool:
    """Whether ``verdict`` is one the member passes, fires or flags on."""
    return verdict in MEMBER_RULES[member].passes
