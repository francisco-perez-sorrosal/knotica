"""Behavior of ``knotica.core.comparison``: the one decision and its closed set of members.

The thresholds are checked on differences that land on them exactly in binary floating
point, so "on the threshold" means on it, not near it. The replay at the end runs the
loop's recorded history of one vault through the decision.
"""

import ast
import math
import sys
from pathlib import Path

import pytest

import knotica.core.comparison as comparison
from knotica.core.comparison import (
    MEMBER_RULES,
    Comparison,
    Member,
    MemberRule,
    Verdict,
    decide,
    passes,
)

BETTER = Verdict.BETTER
WORSE = Verdict.WORSE
WITHIN_NOISE = Verdict.WITHIN_NOISE

# With sigma 0.5 and two runs on each side the standard error is 0.5 * sqrt(1/2 + 1/2),
# exactly 0.5; a better multiple of 2 puts the threshold at 1.0 and a worse multiple
# of 3 at 1.5, all exact in binary.
SIGMA = 0.5
RUNS = 2
BETTER_MULTIPLE = 2.0
WORSE_MULTIPLE = 3.0
REFERENCE = 2.5
BETTER_THRESHOLD = 1.0
WORSE_THRESHOLD = 1.5
JUST_PAST = 1e-9


def _compare(
    reading: float,
    reference: float = REFERENCE,
    *,
    sigma: float | None = SIGMA,
    reading_runs: int = RUNS,
    reference_runs: int = RUNS,
    worse_multiple: float = WORSE_MULTIPLE,
    better_multiple: float = BETTER_MULTIPLE,
) -> Comparison:
    return Comparison(
        reading=reading,
        reference=reference,
        reading_runs=reading_runs,
        reference_runs=reference_runs,
        sigma=sigma,
        worse_multiple=worse_multiple,
        better_multiple=better_multiple,
    )


# --- the thresholds ---------------------------------------------------------------


def test_a_difference_exactly_on_the_better_threshold_is_within_noise() -> None:
    assert decide(_compare(REFERENCE + BETTER_THRESHOLD)) is WITHIN_NOISE


def test_a_difference_exactly_on_the_worse_threshold_is_within_noise() -> None:
    assert decide(_compare(REFERENCE - WORSE_THRESHOLD)) is WITHIN_NOISE


def test_a_difference_just_beyond_the_better_threshold_is_better() -> None:
    assert decide(_compare(REFERENCE + BETTER_THRESHOLD + JUST_PAST)) is BETTER


def test_a_difference_just_beyond_the_worse_threshold_is_worse() -> None:
    assert decide(_compare(REFERENCE - WORSE_THRESHOLD - JUST_PAST)) is WORSE


def test_a_drop_past_the_better_margin_but_inside_the_worse_one_is_within_noise() -> None:
    assert decide(_compare(REFERENCE - (BETTER_THRESHOLD + WORSE_THRESHOLD) / 2)) is WITHIN_NOISE


# --- no band: today's sign rule ---------------------------------------------------


@pytest.mark.parametrize(
    ("reading", "expected"),
    [(0.9001, BETTER), (0.8999, WORSE), (0.9, WITHIN_NOISE)],
    ids=["greater", "smaller", "equal"],
)
def test_with_no_band_the_decision_is_the_sign_of_the_difference(
    reading: float, expected: Verdict
) -> None:
    assert decide(_compare(reading, 0.9, sigma=None)) is expected


def test_with_no_band_the_multiples_do_not_matter() -> None:
    no_band = _compare(0.8999, 0.9, sigma=None, worse_multiple=10.0)

    assert decide(no_band) is WORSE


def test_with_a_band_and_zero_multiples_the_decision_is_the_sign_rule() -> None:
    zero_margin = _compare(0.8999, 0.9, worse_multiple=0.0, better_multiple=0.0)

    assert decide(zero_margin) is WORSE


# --- the standard error of the comparison -----------------------------------------


@pytest.mark.parametrize(
    ("reading_runs", "reference_runs", "factor"),
    [
        (1, 1, math.sqrt(2.0)),
        (1, 5, math.sqrt(1.2)),
        (5, 1, math.sqrt(1.2)),
        (5, 5, math.sqrt(0.4)),
    ],
    ids=["one-each", "baseline-of-five", "reading-of-five", "five-each"],
)
def test_the_standard_error_is_sigma_times_the_root_of_the_inverse_run_counts(
    reading_runs: int, reference_runs: int, factor: float
) -> None:
    compared = _compare(1.0, sigma=0.0041, reading_runs=reading_runs, reference_runs=reference_runs)

    assert compared.standard_error == pytest.approx(0.0041 * factor)


def test_with_no_band_the_standard_error_is_zero() -> None:
    assert _compare(1.0, sigma=None).standard_error == 0.0


def test_the_standard_error_shrinks_as_either_side_averages_more_runs() -> None:
    one_each = _compare(1.0, reading_runs=1, reference_runs=1).standard_error
    baseline_of_five = _compare(1.0, reading_runs=1, reference_runs=5).standard_error
    five_each = _compare(1.0, reading_runs=5, reference_runs=5).standard_error

    assert one_each > baseline_of_five > five_each


# Sigma 1 and a worse multiple of 2: the margin is 2.83 against a one-run baseline and
# 2.19 against a mean of five, so a drop of 2.5 is noise against the one and not the other.
@pytest.mark.parametrize(
    ("baseline_runs", "expected"),
    [(1, WITHIN_NOISE), (5, WORSE)],
    ids=["one-run-baseline", "mean-of-five"],
)
def test_the_same_drop_is_decided_against_how_many_runs_the_baseline_averages(
    baseline_runs: int, expected: Verdict
) -> None:
    drop = _compare(
        0.0, 2.5, sigma=1.0, reading_runs=1, reference_runs=baseline_runs, worse_multiple=2.0
    )

    assert decide(drop) is expected


# --- the decision reads its inputs alone ------------------------------------------


def test_the_same_inputs_give_the_same_answer() -> None:
    first = _compare(REFERENCE - 1.25)
    second = _compare(REFERENCE - 1.25)

    assert first == second
    assert decide(first) is decide(second) is decide(first)


def test_a_comparison_cannot_be_changed_once_built() -> None:
    compared = _compare(1.0)

    with pytest.raises(AttributeError):
        compared.sigma = None  # type: ignore[misc]


# --- invalid comparisons ----------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reading_runs", 0),
        ("reference_runs", 0),
        ("sigma", 0.0),
        ("sigma", -0.001),
        ("sigma", math.nan),
        ("sigma", math.inf),
        ("worse_multiple", -0.1),
        ("worse_multiple", 10.1),
        ("worse_multiple", math.nan),
        ("worse_multiple", math.inf),
        ("better_multiple", -0.1),
        ("better_multiple", 10.1),
        ("better_multiple", math.nan),
    ],
)
def test_an_invalid_comparison_is_refused_naming_the_field(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field):
        _compare(1.0, **{field: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("multiple", [0.0, 10.0])
def test_each_end_of_the_multiples_range_is_accepted(multiple: float) -> None:
    compared = _compare(1.0, worse_multiple=multiple, better_multiple=multiple)

    assert compared.worse_multiple == compared.better_multiple == multiple


# --- the closed set of fifteen members -------------------------------------------

_NOT_WORSE = frozenset({BETTER, WITHIN_NOISE})
_ONLY_BETTER = frozenset({BETTER})
_ONLY_WORSE = frozenset({WORSE})
_ONLY_NOISE = frozenset({WITHIN_NOISE})

TWELVE_ROWS = {
    Member.LOOP_VERDICT: MemberRule(
        _NOT_WORSE, worse_multiple="alarm", better_multiple=None, band="applies"
    ),
    Member.HIGH_WATER_RAISE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="alarm", band="applies"
    ),
    Member.STATUS_GATE: MemberRule(
        _NOT_WORSE, worse_multiple="alarm", better_multiple="better", band="applies"
    ),
    Member.UNREACHABLE_BASELINE_FINDING: MemberRule(
        _ONLY_WORSE, worse_multiple="worse", better_multiple=None, band="applies"
    ),
    Member.UNREACHABLE_BASELINE_REFUSAL: MemberRule(
        _ONLY_WORSE, worse_multiple="worse", better_multiple=None, band="applies"
    ),
    Member.SOURCE_CANDIDATE_GATE: MemberRule(
        _NOT_WORSE, worse_multiple="worse", better_multiple=None, band="applies"
    ),
    Member.PROMPT_CANDIDATE_GATE: MemberRule(
        _NOT_WORSE, worse_multiple="worse", better_multiple=None, band="applies"
    ),
    Member.COMPILE_ACCEPTANCE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="better", band="never"
    ),
    Member.ARENA_CLEARANCE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="better", band="applies"
    ),
    Member.SCOREBOARD_BEATS_BASELINE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="better", band="except_compile_row"
    ),
    Member.SCOREBOARD_COMPILE_AGAINST_BASELINE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="better", band="never"
    ),
    Member.SCOREBOARD_COMPILE_AGAINST_BEFORE: MemberRule(
        _ONLY_BETTER, worse_multiple=None, better_multiple="better", band="never"
    ),
}


# The canary's side of the alarm fires on `worse` at the alarm multiple, takes no better
# multiple and reads the canary's own band; the main side holds on `better` or
# `within_noise` (the alarm multiple for worse, the better one for better) and reads the
# main band in answer-quality units.
CANARY_ROWS = {
    Member.CANARY_ALARM_CANARY: MemberRule(
        _ONLY_WORSE, worse_multiple="alarm", better_multiple=None, band="applies", reads="canary"
    ),
    Member.CANARY_ALARM_MAIN: MemberRule(
        _NOT_WORSE,
        worse_multiple="alarm",
        better_multiple="better",
        band="applies",
        reads="main-answers",
    ),
}

# The trend passes only within noise, and both of its thresholds turn the outcome, so both
# name the alarm multiple.
TREND_ROWS = {
    Member.TOPIC_TREND: MemberRule(
        _ONLY_NOISE, worse_multiple="alarm", better_multiple="alarm", band="applies"
    ),
}
FIFTEEN_ROWS = {**TWELVE_ROWS, **CANARY_ROWS, **TREND_ROWS}


def test_the_member_rules_are_exactly_the_fifteen_rows() -> None:
    assert dict(MEMBER_RULES) == FIFTEEN_ROWS


def test_the_twelve_existing_rows_are_as_they_were_and_read_the_main_scalar() -> None:
    assert {member: MEMBER_RULES[member] for member in TWELVE_ROWS} == TWELVE_ROWS
    assert {MEMBER_RULES[member].reads for member in TWELVE_ROWS} == {"main-scalar"}


def test_a_row_reads_the_main_scalar_unless_it_says_otherwise() -> None:
    row = MemberRule(_NOT_WORSE, worse_multiple="alarm", better_multiple=None, band="applies")

    assert row.reads == "main-scalar"


def test_only_the_two_alarm_members_read_something_other_than_the_main_scalar() -> None:
    assert {
        member: rule.reads for member, rule in MEMBER_RULES.items() if rule.reads != "main-scalar"
    } == {Member.CANARY_ALARM_CANARY: "canary", Member.CANARY_ALARM_MAIN: "main-answers"}


def test_every_member_has_exactly_one_rule() -> None:
    assert len(Member) == 15
    assert set(MEMBER_RULES) == set(Member)


def test_the_canarys_side_fires_on_worse_alone_and_the_mains_holds_on_the_rest() -> None:
    assert {verdict for verdict in Verdict if passes(Member.CANARY_ALARM_CANARY, verdict)} == {
        WORSE
    }
    assert {verdict for verdict in Verdict if passes(Member.CANARY_ALARM_MAIN, verdict)} == {
        BETTER,
        WITHIN_NOISE,
    }


def test_the_member_rules_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        MEMBER_RULES[Member.ARENA_CLEARANCE] = TWELVE_ROWS[Member.LOOP_VERDICT]  # type: ignore[index]


def test_a_compiles_scores_never_take_a_band() -> None:
    compile_members = {
        Member.COMPILE_ACCEPTANCE,
        Member.SCOREBOARD_COMPILE_AGAINST_BASELINE,
        Member.SCOREBOARD_COMPILE_AGAINST_BEFORE,
    }

    assert {
        member for member, rule in MEMBER_RULES.items() if rule.band == "never"
    } == compile_members


@pytest.mark.parametrize(
    ("rule_arguments", "missing"),
    [
        (
            {"passes": _ONLY_BETTER, "worse_multiple": "worse", "better_multiple": None},
            "better_multiple",
        ),
        (
            {"passes": _NOT_WORSE, "worse_multiple": None, "better_multiple": "better"},
            "worse_multiple",
        ),
        (
            {"passes": _ONLY_WORSE, "worse_multiple": None, "better_multiple": None},
            "worse_multiple",
        ),
    ],
    ids=["needs-better-names-none", "not-worse-names-no-worse", "fires-on-worse-names-none"],
)
def test_a_rule_must_name_the_multiple_of_each_threshold_its_verdicts_turn_on(
    rule_arguments: dict[str, object], missing: str
) -> None:
    with pytest.raises(ValueError, match=missing):
        MemberRule(band="applies", **rule_arguments)  # type: ignore[arg-type]


def test_a_rule_that_passes_on_no_verdict_is_refused() -> None:
    with pytest.raises(ValueError, match="passes"):
        MemberRule(frozenset(), worse_multiple="worse", better_multiple="better", band="applies")


# With no band and a reading equal to its reference, a member that passes on not worse
# passes, one that needs better does not, and one that fires on worse stays silent.
@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (Member.LOOP_VERDICT, True),
        (Member.HIGH_WATER_RAISE, False),
        (Member.STATUS_GATE, True),
        (Member.UNREACHABLE_BASELINE_FINDING, False),
        (Member.UNREACHABLE_BASELINE_REFUSAL, False),
        (Member.SOURCE_CANDIDATE_GATE, True),
        (Member.PROMPT_CANDIDATE_GATE, True),
        (Member.COMPILE_ACCEPTANCE, False),
        (Member.ARENA_CLEARANCE, False),
        (Member.SCOREBOARD_BEATS_BASELINE, False),
        (Member.SCOREBOARD_COMPILE_AGAINST_BASELINE, False),
        (Member.SCOREBOARD_COMPILE_AGAINST_BEFORE, False),
    ],
)
def test_with_no_band_a_reading_equal_to_its_reference_meets_each_member_as_today(
    member: Member, expected: bool
) -> None:
    equal = decide(_compare(0.9, 0.9, sigma=None))

    assert passes(member, equal) is expected


def test_a_member_that_passes_on_not_worse_refuses_a_worse_reading() -> None:
    assert passes(Member.SOURCE_CANDIDATE_GATE, WORSE) is False


# --- a number that is not a finite number -----------------------------------------

NOT_FINITE = pytest.mark.parametrize(
    "not_finite", [math.nan, math.inf, -math.inf], ids=["nan", "plus-infinity", "minus-infinity"]
)
WITH_AND_WITHOUT_A_BAND = pytest.mark.parametrize(
    "sigma", [SIGMA, None], ids=["with-a-band", "no-band"]
)


@NOT_FINITE
@WITH_AND_WITHOUT_A_BAND
def test_a_reading_that_is_not_a_finite_number_is_worse(
    not_finite: float, sigma: float | None
) -> None:
    assert decide(_compare(not_finite, REFERENCE, sigma=sigma)) is WORSE


@NOT_FINITE
@WITH_AND_WITHOUT_A_BAND
def test_a_reference_that_is_not_a_finite_number_is_worse(
    not_finite: float, sigma: float | None
) -> None:
    assert decide(_compare(REFERENCE, not_finite, sigma=sigma)) is WORSE


@NOT_FINITE
def test_both_sides_not_finite_is_worse(not_finite: float) -> None:
    assert decide(_compare(not_finite, not_finite)) is WORSE


def test_a_not_finite_number_is_worse_whatever_the_multiples() -> None:
    widest = _compare(math.inf, REFERENCE, worse_multiple=10.0, better_multiple=10.0)

    assert decide(widest) is WORSE


def test_a_comparison_holding_a_not_finite_number_can_be_built() -> None:
    compared = _compare(math.nan, math.inf)

    assert math.isnan(compared.reading) and math.isinf(compared.reference)


@pytest.mark.parametrize("member", list(Member))
def test_every_member_takes_on_a_not_finite_reading_the_outcome_its_row_gives_worse(
    member: Member,
) -> None:
    on_nan = decide(_compare(math.nan, REFERENCE, sigma=None))

    assert passes(member, on_nan) is passes(member, WORSE)


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (Member.SOURCE_CANDIDATE_GATE, False),
        (Member.ARENA_CLEARANCE, False),
        (Member.UNREACHABLE_BASELINE_FINDING, True),
    ],
    ids=["not-worse-row-refuses", "only-better-row-refuses", "only-worse-row-fires"],
)
def test_an_infinite_reading_above_its_reference_meets_each_kind_of_row_as_worse(
    member: Member, expected: bool
) -> None:
    above = decide(_compare(math.inf, REFERENCE, sigma=None))

    assert passes(member, above) is expected


# --- the replay of a vault's recorded history -------------------------------------

# The fifteen verdicts the loop recorded for the vault ``decision-making``, as pairs of
# reading and the baseline it was compared with, one run on each side. Today's zero
# margin called eleven of them regressions.
RECORDED_PAIRS = (
    (0.656226, 0.954806),
    (0.957500, 0.656226),
    (0.956083, 0.958067),
    (0.957500, 0.958067),
    (0.934024, 0.958067),
    (0.946936, 0.958067),
    (0.941876, 0.958067),
    (0.951833, 0.958067),
    (0.892322, 0.958067),
    (0.960333, 0.959119),
    (0.949202, 0.959119),
    (0.952036, 0.959119),
    (0.961750, 0.959119),
    (0.958917, 0.959119),
    (0.963167, 0.959119),
)

# Chosen for the fixture, not estimated from that vault: over the plausible spread of
# its scalar (0.00263 to 0.0090) the count at the alarm multiple ranges from 2 to 4.
FIXTURE_SIGMA = 0.0041


def _worse_readings(sigma: float | None, worse_multiple: float) -> tuple[float, ...]:
    return tuple(
        reading
        for reading, baseline in RECORDED_PAIRS
        if decide(
            _compare(
                reading,
                baseline,
                sigma=sigma,
                reading_runs=1,
                reference_runs=1,
                worse_multiple=worse_multiple,
                better_multiple=BETTER_MULTIPLE,
            )
        )
        is WORSE
    )


def test_the_replay_at_the_alarm_multiple_finds_three_regressions() -> None:
    assert _worse_readings(FIXTURE_SIGMA, worse_multiple=3.0) == (0.656226, 0.934024, 0.892322)


def test_the_replay_at_a_multiple_of_two_finds_four_regressions() -> None:
    assert _worse_readings(FIXTURE_SIGMA, worse_multiple=2.0) == (
        0.656226,
        0.934024,
        0.941876,
        0.892322,
    )


def test_the_replay_with_no_band_finds_todays_eleven_regressions() -> None:
    assert len(_worse_readings(None, worse_multiple=3.0)) == 11


# --- the module's reach -----------------------------------------------------------


def test_the_module_imports_nothing_outside_the_standard_library() -> None:
    tree = ast.parse(Path(comparison.__file__).read_text())
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }

    assert imported <= set(sys.stdlib_module_names) | {"__future__"}
