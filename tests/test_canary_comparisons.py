"""Behavior of ``knotica.core.canary_comparisons``: the alarm's two comparisons.

The canary's side compares a canary reading with the canary's baseline; the main side
compares the answer quality of the paired main reading with the answer quality of the
main baseline stored at that moment. Both go through the one decision. Every expected
verdict and number below is worked out by hand from the inputs: the difference, the
band's width (``alarm x spread x sqrt(1 + 1/b)`` for a one-run reading against a
baseline of ``b`` runs) and the multiple, never by calling the code under test.
"""

import inspect
import math
from datetime import UTC, datetime

import pytest

import knotica.core.canary_comparisons as canary_comparisons
from knotica.core.band import CanaryBand, CanaryBaseline, CanaryInUse, InUse, Band, Multiples
from knotica.core.canary_comparisons import (
    BaselineSource,
    EvaluationLine,
    SideDecision,
    baseline_answer_quality,
    canary_side,
    main_side,
    paired_answer_quality,
    standard_errors,
    word_of,
)
from knotica.core.comparison import Comparison, Member, Verdict, passes

BETTER = Verdict.BETTER
WORSE = Verdict.WORSE
WITHIN_NOISE = Verdict.WITHIN_NOISE

ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
CANARY_SPREAD = 0.02
BASELINE_RUNS = 4
# better 1, worse 2, alarm 3: three different multiples, so a test can tell which one a
# side took.
MULTIPLES = Multiples(better=1.0, worse=2.0, alarm=3.0)
ALARM = 3.0
BETTER_MULTIPLE = 1.0
WORSE_MULTIPLE = 2.0
# sqrt(1 + 1/4): a one-run reading against a baseline of four runs.
ROOT = math.sqrt(1 + 1 / BASELINE_RUNS)
JUST_INSIDE = 0.999
JUST_BEYOND = 1.001


def _canary_baseline(scalar: float = 0.8, runs: int = BASELINE_RUNS) -> CanaryBaseline:
    return CanaryBaseline(
        scalar=scalar,
        baseline_runs=runs,
        harness_version="canary-harness-1",
        judge_samples=3,
        canary_manifest_sha="canary-set-1",
        baseline_corpus_ref="git:" + "a" * 40,
        measurement_ids=("20261208T100000Z-bbbbbbbb",),
    )


def _canary_status() -> CanaryInUse:
    return CanaryInUse(
        CanaryBand(
            spread=CANARY_SPREAD,
            spread_upper=0.03,
            repeats=5,
            questions=20,
            measurement_ids=("20261208T100000Z-bbbbbbbb",),
            harness_version="canary-harness-1",
            judge_samples=3,
            canary_manifest_sha="canary-set-1",
            adopted_at=ADOPTED_AT,
            multiples=MULTIPLES,
        )
    )


# The main band's spread is in scalar units: 0.0085 / 0.85 is 0.01 in answer-quality units.
MAIN_SPREAD = 0.0085
MAIN_SIGMA = 0.01


def _main_status() -> InUse:
    return InUse(
        Band(
            spread=MAIN_SPREAD,
            repeats=5,
            questions=20,
            measurement_ids=("20261208T100000Z-aaaaaaaa",),
            harness_version="harness-1",
            golden_manifest_sha="golden-1",
            adopted_at=ADOPTED_AT,
            multiples=MULTIPLES,
        )
    )


def _canary_decision(
    scalar: float, *, baseline: float = 0.8, runs: int = BASELINE_RUNS
) -> SideDecision:
    return canary_side(
        scalar=scalar, baseline=_canary_baseline(baseline, runs), status=_canary_status()
    )


def _main_decision(
    quality: float, *, baseline: float = 0.8, runs: int = BASELINE_RUNS
) -> SideDecision:
    return main_side(
        answer_quality=quality, baseline_quality=baseline, baseline_runs=runs, status=_main_status()
    )


# --- the canary's side: fires on a fall beyond alarm x spread x sqrt(1 + 1/b) --------

CANARY_MARGIN = ALARM * (CANARY_SPREAD * ROOT)  # 3 x 0.02 x 1.118034 = 0.0670820


def test_the_canary_at_its_baseline_is_within_noise_and_does_not_fire() -> None:
    decided = _canary_decision(0.8)

    assert decided.verdict is WITHIN_NOISE
    assert not passes(Member.CANARY_ALARM_CANARY, decided.verdict)


def test_a_fall_just_beyond_the_alarm_margin_is_worse_and_fires() -> None:
    decided = _canary_decision(0.8 - CANARY_MARGIN * JUST_BEYOND)

    assert decided.verdict is WORSE
    assert passes(Member.CANARY_ALARM_CANARY, decided.verdict)


def test_a_fall_just_inside_the_alarm_margin_is_within_noise() -> None:
    decided = _canary_decision(0.8 - CANARY_MARGIN * JUST_INSIDE)

    assert decided.verdict is WITHIN_NOISE
    assert not passes(Member.CANARY_ALARM_CANARY, decided.verdict)


def test_a_fall_exactly_on_the_alarm_margin_is_within_noise_and_just_beyond_it_is_worse() -> None:
    # A baseline of zero makes the difference exactly the reading, so the margin is met to
    # the last digit and not within a rounding of the subtraction.
    on_the_edge = _canary_decision(-CANARY_MARGIN, baseline=0.0)
    past_the_edge = _canary_decision(-CANARY_MARGIN * JUST_BEYOND, baseline=0.0)

    assert (on_the_edge.verdict, past_the_edge.verdict) == (WITHIN_NOISE, WORSE)


def test_the_canarys_side_uses_the_alarm_multiple_and_not_the_worse_one() -> None:
    # 2.5 standard errors: beyond the worse multiple (2) and inside the alarm's (3).
    standard_error = CANARY_SPREAD * ROOT
    decided = _canary_decision(0.8 - 2.5 * standard_error)

    assert decided.verdict is WITHIN_NOISE


@pytest.mark.parametrize(
    "rise", [0.0001, CANARY_MARGIN * JUST_INSIDE, CANARY_MARGIN * JUST_BEYOND, 0.2]
)
def test_a_rise_is_never_worse_and_never_fires_however_far(rise: float) -> None:
    decided = _canary_decision(0.8 + rise)

    assert decided.verdict is BETTER
    assert not passes(Member.CANARY_ALARM_CANARY, decided.verdict)


def test_a_rise_exactly_the_size_of_the_alarm_margin_does_not_fire() -> None:
    decided = _canary_decision(CANARY_MARGIN, baseline=0.0)

    assert not passes(Member.CANARY_ALARM_CANARY, decided.verdict)


def test_the_margin_shrinks_as_the_baseline_averages_more_runs() -> None:
    fall = 0.07
    # One run: 3 x 0.02 x sqrt(2) = 0.0848528 holds a fall of 0.07; five runs:
    # 3 x 0.02 x sqrt(1.2) = 0.0657267 does not.
    assert _canary_decision(0.8 - fall, runs=1).verdict is WITHIN_NOISE
    assert _canary_decision(0.8 - fall, runs=5).verdict is WORSE


def test_the_canarys_comparison_is_the_reading_against_the_baseline_under_the_bands_spread() -> (
    None
):
    decided = _canary_decision(0.7)

    assert decided.comparison == Comparison(
        reading=0.7,
        reference=0.8,
        reading_runs=1,
        reference_runs=BASELINE_RUNS,
        sigma=CANARY_SPREAD,
        worse_multiple=ALARM,
        better_multiple=0.0,
    )


def test_a_canary_reading_that_is_not_a_number_is_worse() -> None:
    assert _canary_decision(math.nan).verdict is WORSE


# --- the main side: holds on better or within noise, on answer quality ----------------

MAIN_STANDARD_ERROR = MAIN_SIGMA * ROOT  # 0.01 x 1.118034 = 0.01118034
MAIN_WORSE_MARGIN = ALARM * MAIN_STANDARD_ERROR  # 0.0335410
MAIN_BETTER_MARGIN = BETTER_MULTIPLE * MAIN_STANDARD_ERROR  # 0.0111803


def test_answer_quality_at_its_baseline_is_within_noise_and_holds() -> None:
    decided = _main_decision(0.8)

    assert decided.verdict is WITHIN_NOISE
    assert passes(Member.CANARY_ALARM_MAIN, decided.verdict)


def test_a_fall_just_beyond_the_alarm_margin_is_worse_and_does_not_hold() -> None:
    decided = _main_decision(0.8 - MAIN_WORSE_MARGIN * JUST_BEYOND)

    assert decided.verdict is WORSE
    assert not passes(Member.CANARY_ALARM_MAIN, decided.verdict)


def test_a_fall_just_inside_the_alarm_margin_holds() -> None:
    decided = _main_decision(0.8 - MAIN_WORSE_MARGIN * JUST_INSIDE)

    assert decided.verdict is WITHIN_NOISE
    assert passes(Member.CANARY_ALARM_MAIN, decided.verdict)


def test_answers_falling_exactly_on_the_alarm_margin_are_within_noise_and_just_beyond_it_worse() -> (
    None
):
    on_the_edge = _main_decision(-MAIN_WORSE_MARGIN, baseline=0.0)
    past_the_edge = _main_decision(-MAIN_WORSE_MARGIN * JUST_BEYOND, baseline=0.0)

    assert (on_the_edge.verdict, past_the_edge.verdict) == (WITHIN_NOISE, WORSE)


def test_a_rise_just_beyond_the_better_margin_is_better_and_holds() -> None:
    decided = _main_decision(0.8 + MAIN_BETTER_MARGIN * JUST_BEYOND)

    assert decided.verdict is BETTER
    assert passes(Member.CANARY_ALARM_MAIN, decided.verdict)


def test_a_rise_just_inside_the_better_margin_is_within_noise() -> None:
    assert _main_decision(0.8 + MAIN_BETTER_MARGIN * JUST_INSIDE).verdict is WITHIN_NOISE


def test_a_rise_exactly_on_the_better_margin_is_within_noise_and_just_beyond_it_is_better() -> None:
    on_the_edge = _main_decision(MAIN_BETTER_MARGIN, baseline=0.0)
    past_the_edge = _main_decision(MAIN_BETTER_MARGIN * JUST_BEYOND, baseline=0.0)

    assert (on_the_edge.verdict, past_the_edge.verdict) == (WITHIN_NOISE, BETTER)


def test_the_mains_side_takes_the_alarm_multiple_for_worse_and_the_better_one_for_better() -> None:
    # 2.5 standard errors down is inside the alarm multiple (3) though beyond the worse
    # one (2); 1.5 up is beyond the better multiple (1) though inside the alarm's.
    assert _main_decision(0.8 - 2.5 * MAIN_STANDARD_ERROR).verdict is WITHIN_NOISE
    assert _main_decision(0.8 + 1.5 * MAIN_STANDARD_ERROR).verdict is BETTER


def test_the_mains_spread_is_the_bands_divided_by_the_weight_answer_quality_has_in_the_scalar() -> (
    None
):
    # A fall of 3.2 x (0.0085 x sqrt(1.25)) = 0.0304 is beyond the alarm margin at the
    # stored spread (3 x 0.0085 x sqrt(1.25) = 0.0285) and inside it in answer-quality
    # units (0.0335): the division is what holds it.
    fall = 3.2 * MAIN_SPREAD * ROOT
    decided = _main_decision(0.8 - fall)

    assert decided.verdict is WITHIN_NOISE
    assert decided.comparison.sigma == pytest.approx(MAIN_SIGMA)


def test_the_mains_comparison_is_the_answer_quality_against_the_baselines_under_the_main_band() -> (
    None
):
    decided = _main_decision(0.75)

    assert decided.comparison.reading == 0.75
    assert decided.comparison.reference == 0.8
    assert (decided.comparison.reading_runs, decided.comparison.reference_runs) == (1, 4)
    assert (decided.comparison.worse_multiple, decided.comparison.better_multiple) == (3.0, 1.0)


def test_the_mains_side_reads_answer_quality_alone_and_no_lint_or_token_figure() -> None:
    assert set(inspect.signature(main_side).parameters) == {
        "answer_quality",
        "baseline_quality",
        "baseline_runs",
        "status",
    }
    assert set(inspect.signature(paired_answer_quality).parameters) == {
        "qa_accuracy",
        "citation_validity",
        "w_qa",
        "w_cite",
    }


def test_a_main_reading_that_differs_only_in_lint_and_token_cost_decides_as_it_did() -> None:
    # The decision's inputs are the two grades and their weights; the lint count and the
    # token-cost factor that also move the scalar have no way in.
    first = paired_answer_quality(0.8, 0.9, w_qa=0.7, w_cite=0.3)
    again = paired_answer_quality(0.8, 0.9, w_qa=0.7, w_cite=0.3)

    assert _main_decision(first) == _main_decision(again)
    assert first == pytest.approx(0.83)


# --- the paired reading's answer quality ----------------------------------------------


def test_the_paired_answer_quality_blends_the_two_grades_by_their_weights() -> None:
    # 0.7 x 0.8 + 0.3 x 0.5 = 0.56 + 0.15
    assert paired_answer_quality(0.8, 0.5, w_qa=0.7, w_cite=0.3) == pytest.approx(0.71)


def test_the_weights_are_the_callers_and_not_fixed() -> None:
    # 0.6 x 0.5 + 0.4 x 1.0 = 0.3 + 0.4
    assert paired_answer_quality(0.5, 1.0, w_qa=0.6, w_cite=0.4) == pytest.approx(0.7)


# --- the main baseline's answer quality -----------------------------------------------

COMMIT = "git:" + "a" * 40
INSTRUMENT = "harness-1"
BASELINE_SCALAR = 0.9


def _source(**overrides: object) -> BaselineSource:
    fields: dict[str, object] = {
        "scalar": BASELINE_SCALAR,
        "corpus_ref": COMMIT,
        "harness_version": INSTRUMENT,
        "measurements": (),
        **overrides,
    }
    return BaselineSource(**fields)  # type: ignore[arg-type]


def _line(**overrides: object) -> EvaluationLine:
    fields: dict[str, object] = {
        "scalar": BASELINE_SCALAR,
        "corpus_ref": COMMIT,
        "harness_version": INSTRUMENT,
        "qa_accuracy": 0.8,
        "citation_validity": 0.5,
        "w_qa": 0.7,
        "w_cite": 0.3,
        **overrides,
    }
    return EvaluationLine(**fields)  # type: ignore[arg-type]


def test_a_one_run_baselines_answer_quality_is_that_of_the_evaluation_line_it_was_taken_from() -> (
    None
):
    quality = baseline_answer_quality(_source(), lines=[_line()], repeats={})

    assert quality == pytest.approx(0.71)  # 0.7 x 0.8 + 0.3 x 0.5


def test_several_lines_that_agree_give_that_answer_quality() -> None:
    lines = [_line(), _line(), _line()]

    assert baseline_answer_quality(_source(), lines=lines, repeats={}) == pytest.approx(0.71)


def test_lines_that_differ_in_answer_quality_give_none() -> None:
    lines = [_line(), _line(qa_accuracy=0.9)]

    assert baseline_answer_quality(_source(), lines=lines, repeats={}) is None


def test_no_matching_line_gives_none() -> None:
    assert baseline_answer_quality(_source(), lines=[], repeats={}) is None


def test_a_baseline_set_by_hand_to_a_value_no_line_recorded_gives_none() -> None:
    lines = [_line(scalar=0.89)]

    assert baseline_answer_quality(_source(), lines=lines, repeats={}) is None


@pytest.mark.parametrize(
    "other",
    [
        {"scalar": 0.89},
        {"corpus_ref": "git:" + "b" * 40},
        {"harness_version": "harness-2"},
    ],
    ids=["scalar", "commit", "instrument"],
)
def test_a_line_that_differs_in_scalar_commit_or_instrument_is_not_the_baselines_and_is_ignored(
    other: dict[str, object],
) -> None:
    lines = [_line(), _line(qa_accuracy=0.1, **other)]

    assert baseline_answer_quality(_source(), lines=lines, repeats={}) == pytest.approx(0.71)


def test_a_baseline_with_no_scalar_commit_or_instrument_matches_no_line() -> None:
    lines = [_line()]

    for missing in ("scalar", "corpus_ref", "harness_version"):
        source = _source(**{missing: None})
        assert baseline_answer_quality(source, lines=lines, repeats={}) is None


def test_each_line_is_weighed_by_its_own_weights() -> None:
    # 0.5 x 0.8 + 0.5 x 0.5 = 0.65, not the 0.71 the default weights give.
    lines = [_line(w_qa=0.5, w_cite=0.5)]

    assert baseline_answer_quality(_source(), lines=lines, repeats={}) == pytest.approx(0.65)


MEASUREMENT_A = "20261208T100000Z-aaaaaaaa"
MEASUREMENT_B = "20261208T110000Z-bbbbbbbb"
# qualities[question][repeat]. A: repeat means (0.8 + 0.6) / 2 = 0.7 and (0.6 + 1.0) / 2 = 0.8.
# B: one repeat, (0.8 + 1.0) / 2 = 0.9.
REPEATS = {
    MEASUREMENT_A: [[0.8, 0.6], [0.6, 1.0]],
    MEASUREMENT_B: [[0.8], [1.0]],
}


def test_a_mean_baselines_answer_quality_is_the_mean_over_every_kept_repeat_of_its_mean_quality() -> (
    None
):
    source = _source(measurements=(MEASUREMENT_A, MEASUREMENT_B))

    # (0.7 + 0.8 + 0.9) / 3 = 0.8, each repeat counting once.
    assert baseline_answer_quality(source, lines=[], repeats=REPEATS) == pytest.approx(0.8)


def test_a_mean_baseline_takes_no_evaluation_line_into_account() -> None:
    source = _source(measurements=(MEASUREMENT_B,))

    assert baseline_answer_quality(source, lines=[_line()], repeats=REPEATS) == pytest.approx(0.9)


def test_a_measurement_the_baseline_names_and_cannot_be_read_gives_none() -> None:
    source = _source(measurements=(MEASUREMENT_A, MEASUREMENT_B))

    assert (
        baseline_answer_quality(source, lines=[], repeats={MEASUREMENT_A: REPEATS[MEASUREMENT_A]})
        is None
    )


@pytest.mark.parametrize(
    "unreadable",
    [[], [[]], [[0.8, 0.6], [0.6]]],
    ids=["no-questions", "no-repeats", "ragged"],
)
def test_a_measurement_without_a_rectangle_of_qualities_gives_none(
    unreadable: list[list[float]],
) -> None:
    source = _source(measurements=(MEASUREMENT_A,))

    assert baseline_answer_quality(source, lines=[], repeats={MEASUREMENT_A: unreadable}) is None


# --- the standard errors a decision records -------------------------------------------


def test_a_fall_is_negative_standard_errors_of_its_own_comparison() -> None:
    decided = _canary_decision(0.7)

    # (0.7 - 0.8) over 0.02 x sqrt(1.25) = -0.1 / 0.0223607
    assert standard_errors(decided.comparison) == pytest.approx(-0.1 / (0.02 * math.sqrt(1.25)))
    assert standard_errors(decided.comparison) == pytest.approx(-4.472136)


def test_a_rise_is_positive_and_no_change_is_zero() -> None:
    assert standard_errors(_canary_decision(0.9).comparison) == pytest.approx(4.472136)
    assert standard_errors(_canary_decision(0.8).comparison) == 0.0


def test_the_mains_standard_errors_are_in_answer_quality_units() -> None:
    # (0.75 - 0.8) over 0.01 x sqrt(1.25) = -0.05 / 0.0111803
    decided = _main_decision(0.75)

    assert standard_errors(decided.comparison) == pytest.approx(-4.472136)


def test_standard_errors_of_a_comparison_with_no_band_are_refused() -> None:
    unbanded = Comparison(
        reading=0.7,
        reference=0.8,
        reading_runs=1,
        reference_runs=4,
        sigma=None,
        worse_multiple=3.0,
        better_multiple=0.0,
    )

    with pytest.raises(ValueError, match="band"):
        standard_errors(unbanded)


# --- the word that speaks of the main side's answers ----------------------------------


@pytest.mark.parametrize(
    ("verdict", "word"), [(BETTER, "rose"), (WITHIN_NOISE, "held"), (WORSE, "fell")]
)
def test_each_verdict_has_its_word(verdict: Verdict, word: str) -> None:
    assert word_of(verdict).value == word


# --- the module's place ---------------------------------------------------------------


def test_the_module_spells_both_members_it_decides() -> None:
    source = inspect.getsource(canary_comparisons)

    assert "Member.CANARY_ALARM_CANARY" in source
    assert "Member.CANARY_ALARM_MAIN" in source
