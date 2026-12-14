"""Behavior of ``knotica.core.canary_alarm``: the decision taken when a canary look is scored.

The alarm is decided from values the caller read, in one fixed order of reasons: the first
reason that holds says why the look is not armed, and only a look none of them holds for
is decided, by the canary's side and the main side's, into ``fired`` or ``quiet``. Every
expected number below is worked out by hand from the inputs, never by calling the code
under test.

The world every test starts from, in which the look is armed and decided:

* canary band: spread 0.02, upper bound 0.03, 40 questions, alarm multiple 3; canary
  baseline 0.80, the mean of 4 runs. One run against it has a standard error of
  0.02 x sqrt(1 + 1/4) = 0.0223607, so the alarm's threshold is 3 x that, 0.0671.
* main band: spread 0.0085 in scalar units, so 0.01 in answer-quality units; the main
  baseline is one run, of answer quality 0.90. One run against it has a standard error
  of 0.01 x sqrt(1 + 1/1) = 0.0141421: worse beyond 3 of them (0.0424), better beyond 2
  (0.0283).
"""

import ast
import inspect
import math
from datetime import UTC, datetime
from types import MappingProxyType

import pytest

import knotica.core.canary_alarm as canary_alarm
from knotica.core.band import (
    Band,
    BandStatus,
    CanaryBand,
    CanaryBandStatus,
    CanaryBaseline,
    CanaryInUse,
    CanaryNoBand,
    CanaryStale,
    InUse,
    Multiples,
    NoBand,
    Stale,
)
from knotica.core.canary_alarm import (
    REASONS,
    LookInputs,
    PairedMain,
    ReadingFacts,
    StoredFacts,
    decide_at_look,
    loss_figures,
    reasons_independent_of_readings,
)
from knotica.core.canary_comparisons import EvaluationLine
from knotica.core.comparison import Verdict
from knotica.core.loop_state import LoopState
from knotica.core.records.canary import (
    Decided,
    DecidedState,
    LookReason,
    MainWord,
    Unarmed,
)

ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
HARNESS = "harness-1"
JUDGE_SAMPLES = 3
CANARY_SET = "c" * 64
COMMIT = "git:" + "a" * 40
OTHER_COMMIT = "git:" + "b" * 40
GOLDEN = "golden-1"
QUESTIONS = 40

CANARY_SPREAD = 0.02
CANARY_SPREAD_UPPER = 0.03
CANARY_BASELINE = 0.80
CANARY_BASELINE_RUNS = 4
# sqrt(1 + 1/4): a one-run reading against a baseline of four runs.
CANARY_ROOT = math.sqrt(1 + 1 / CANARY_BASELINE_RUNS)

MAIN_BAND_SPREAD = 0.0085
MAIN_SIGMA = 0.01
MAIN_BASELINE_QUALITY = 0.90
# sqrt(1 + 1/1): one run against a baseline of one run.
MAIN_ROOT = math.sqrt(2)
GENERATION = 7

ALARM = 3.0
POWER_Z = 0.8416

# A canary scalar and a paired answer quality for each verdict their side can give.
CANARY_SCALAR = {Verdict.WORSE: 0.70, Verdict.WITHIN_NOISE: 0.80, Verdict.BETTER: 0.90}
MAIN_QUALITY = {Verdict.WORSE: 0.80, Verdict.WITHIN_NOISE: 0.90, Verdict.BETTER: 0.95}

#: The reasons in the order the look walks them.
ORDER = tuple(LookReason)


def _canary_band() -> CanaryBand:
    return CanaryBand(
        spread=CANARY_SPREAD,
        spread_upper=CANARY_SPREAD_UPPER,
        repeats=10,
        questions=QUESTIONS,
        measurement_ids=("20261208T100000Z-bbbbbbbb",),
        harness_version=HARNESS,
        judge_samples=JUDGE_SAMPLES,
        canary_manifest_sha=CANARY_SET,
        adopted_at=ADOPTED_AT,
        multiples=Multiples(better=2.0, worse=2.0, alarm=ALARM),
    )


def _canary_baseline() -> CanaryBaseline:
    return CanaryBaseline(
        scalar=CANARY_BASELINE,
        baseline_runs=CANARY_BASELINE_RUNS,
        harness_version=HARNESS,
        judge_samples=JUDGE_SAMPLES,
        canary_manifest_sha=CANARY_SET,
        baseline_corpus_ref=COMMIT,
        measurement_ids=("20261208T100000Z-bbbbbbbb",),
    )


def _main_band() -> Band:
    return Band(
        spread=MAIN_BAND_SPREAD,
        repeats=10,
        questions=42,
        measurement_ids=("20261208T100000Z-aaaaaaaa",),
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
        adopted_at=ADOPTED_AT,
        multiples=Multiples(better=2.0, worse=2.0, alarm=ALARM),
    )


def _line(quality: float, *, scalar: float = 0.9, ref: str = COMMIT) -> EvaluationLine:
    # Both grades at the quality, so the answer quality is the quality whatever the weights.
    return EvaluationLine(
        scalar=scalar,
        corpus_ref=ref,
        harness_version=HARNESS,
        qa_accuracy=quality,
        citation_validity=quality,
        w_qa=0.7,
        w_cite=0.3,
    )


def _main_state(**changes: object) -> LoopState:
    fields: dict[str, object] = {
        "topic": "memory-core",
        "baseline_scalar": 0.9,
        "baseline_harness_version": HARNESS,
        "baseline_corpus_ref": COMMIT,
        "baseline_golden_manifest_sha": GOLDEN,
        "baseline_runs": 1,
    }
    return LoopState(**{**fields, **changes})  # type: ignore[arg-type]


def _stored(
    *,
    canary_status: CanaryBandStatus | None = None,
    canary_baseline: CanaryBaseline | None = None,
    main_state: LoopState | None = None,
    main_status: BandStatus | None = None,
    lines: tuple[EvaluationLine, ...] | None = None,
) -> StoredFacts:
    return StoredFacts(
        canary_status=CanaryInUse(_canary_band()) if canary_status is None else canary_status,
        canary_baseline=_canary_baseline() if canary_baseline is None else canary_baseline,
        main_state=_main_state() if main_state is None else main_state,
        main_status=InUse(_main_band()) if main_status is None else main_status,
        lines=(_line(MAIN_BASELINE_QUALITY),) if lines is None else lines,
        repeats=MappingProxyType({}),
    )


def _reading(scalar: float = 0.80, **changes: object) -> ReadingFacts:
    fields: dict[str, object] = {
        "scalar": scalar,
        "canary_manifest_sha": CANARY_SET,
        "harness_version": HARNESS,
        "judge_samples": JUDGE_SAMPLES,
    }
    return ReadingFacts(**{**fields, **changes})  # type: ignore[arg-type]


def _paired(quality: float = 0.90, *, golden: str | None = GOLDEN) -> PairedMain:
    return PairedMain(generation=GENERATION, golden_sha=golden, line=_line(quality, scalar=0.5))


def _inputs(
    stored: StoredFacts | None = None,
    reading: ReadingFacts | None = None,
    paired: PairedMain | None = None,
) -> LookInputs:
    return LookInputs(
        stored=_stored() if stored is None else stored,
        reading=_reading() if reading is None else reading,
        paired=_paired() if paired is None else paired,
    )


def _world(failing: set[LookReason]) -> LookInputs:
    """A look for which exactly the named reasons hold, as far as they can hold together.

    A main baseline that is absent has no commit, instrument, golden set or answer quality,
    so the reasons that read them hold as well; that cannot be told apart and is not tried.
    """
    canary_status: CanaryBandStatus = CanaryInUse(_canary_band())
    if LookReason.NO_BAND in failing:
        canary_status = CanaryNoBand()
    elif LookReason.BAND_STALE in failing:
        canary_status = CanaryStale(_canary_band(), "canary-set")
    main_fields: dict[str, object] = {}
    if LookReason.MAIN_BASELINE_MISMATCH in failing:
        main_fields["baseline_harness_version"] = "another-harness"
    if LookReason.MAIN_BASELINE_COMMIT in failing:
        main_fields["baseline_corpus_ref"] = OTHER_COMMIT
    main_state = (
        LoopState(topic="memory-core")
        if LookReason.MAIN_NO_BASELINE in failing
        else _main_state(**main_fields)
    )
    lines = () if LookReason.MAIN_NO_BASELINE_QUALITY in failing else None
    # A commit other than the baseline's leaves no line that is the baseline's reading.
    if LookReason.MAIN_BASELINE_COMMIT in failing and lines is None:
        lines = (_line(MAIN_BASELINE_QUALITY, ref=OTHER_COMMIT),)
    return LookInputs(
        stored=_stored(
            canary_status=canary_status,
            main_state=main_state,
            main_status=NoBand() if LookReason.MAIN_NO_BAND in failing else None,
            lines=lines,
        ),
        reading=_reading(harness_version="another-harness")
        if LookReason.READING_MISMATCH in failing
        else _reading(),
        paired=None if LookReason.UNPAIRED in failing else _paired(),
    )


# ---------------------------------------------------------------------------
# The order of the reasons is data
# ---------------------------------------------------------------------------


def test_the_reasons_are_one_tuple_in_the_order_the_look_walks_them() -> None:
    assert isinstance(REASONS, tuple)
    assert tuple(entry.reason for entry in REASONS) == ORDER
    assert ORDER[0] is LookReason.NO_BAND
    assert ORDER[-1] is LookReason.MAIN_NO_BAND


def test_only_the_two_reasons_about_the_reading_depend_on_it() -> None:
    depends = {entry.reason for entry in REASONS if entry.depends_on_reading}

    assert depends == {LookReason.READING_MISMATCH, LookReason.UNPAIRED}


# ---------------------------------------------------------------------------
# Each reason has its place: an earlier one hides every later one
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("position", range(len(ORDER)), ids=[reason.value for reason in ORDER])
def test_a_reason_is_given_when_it_and_every_later_one_hold(position: int) -> None:
    failing = set(ORDER[position:])
    decision = decide_at_look(_world(failing))

    assert isinstance(decision, Unarmed)
    assert decision.reason is ORDER[position]


@pytest.mark.parametrize(
    "reason",
    [reason for reason in ORDER if reason is not LookReason.MAIN_NO_BASELINE],
    ids=lambda reason: reason.value,
)
def test_a_reason_is_given_when_it_alone_holds(reason: LookReason) -> None:
    decision = decide_at_look(_world({reason}))

    assert isinstance(decision, Unarmed)
    assert decision.reason is reason


def test_a_main_baseline_that_is_absent_is_the_reason_before_the_ones_it_implies() -> None:
    decision = decide_at_look(_world({LookReason.MAIN_NO_BASELINE}))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_NO_BASELINE


def test_a_reading_on_another_instrument_is_a_mismatch_even_when_everything_else_holds() -> None:
    decision = decide_at_look(_inputs(reading=_reading(harness_version="another-harness")))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.READING_MISMATCH


@pytest.mark.parametrize(
    "change",
    [
        {"canary_manifest_sha": "d" * 64},
        {"harness_version": "another-harness"},
        {"judge_samples": JUDGE_SAMPLES + 1},
    ],
    ids=["set", "instrument", "judge-samples"],
)
def test_a_reading_that_differs_from_the_canary_baseline_in_any_of_its_three_is_a_mismatch(
    change: dict[str, object],
) -> None:
    decision = decide_at_look(_inputs(reading=_reading(**change)))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.READING_MISMATCH


def test_a_stale_canary_band_is_stale_and_none_is_none() -> None:
    stale = decide_at_look(_inputs(_stored(canary_status=CanaryStale(_canary_band(), "baseline"))))
    none = decide_at_look(_inputs(_stored(canary_status=CanaryNoBand())))

    assert isinstance(stale, Unarmed)
    assert stale.reason is LookReason.BAND_STALE
    assert isinstance(none, Unarmed)
    assert none.reason is LookReason.NO_BAND


def test_an_unpaired_look_is_unarmed_unpaired() -> None:
    decision = decide_at_look(LookInputs(stored=_stored(), reading=_reading(), paired=None))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.UNPAIRED


@pytest.mark.parametrize(
    "state", [None, LoopState(topic="memory-core")], ids=["no-state", "no-scalar"]
)
def test_a_main_baseline_with_no_scalar_or_no_state_is_no_baseline(state: LoopState | None) -> None:
    stored = StoredFacts(
        canary_status=CanaryInUse(_canary_band()),
        canary_baseline=_canary_baseline(),
        main_state=state,
        main_status=InUse(_main_band()),
        lines=(),
        repeats=MappingProxyType({}),
    )

    decision = decide_at_look(_inputs(stored))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_NO_BASELINE


def test_a_main_baseline_on_another_instrument_than_the_paired_reading_is_a_mismatch() -> None:
    stored = _stored(main_state=_main_state(baseline_harness_version="another-harness"))

    decision = decide_at_look(_inputs(stored))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_BASELINE_MISMATCH


@pytest.mark.parametrize(
    ("stored_golden", "paired_golden"),
    [("golden-2", GOLDEN), (None, GOLDEN), (GOLDEN, None)],
    ids=["another-set", "stored-unknown", "paired-unknown"],
)
def test_a_main_baseline_on_another_golden_set_than_the_paired_reading_is_a_mismatch(
    stored_golden: str | None, paired_golden: str | None
) -> None:
    stored = _stored(main_state=_main_state(baseline_golden_manifest_sha=stored_golden))

    decision = decide_at_look(_inputs(stored, paired=_paired(golden=paired_golden)))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_BASELINE_MISMATCH


@pytest.mark.parametrize("ref", [None, OTHER_COMMIT], ids=["records-none", "another-commit"])
def test_a_main_baseline_that_records_no_commit_or_another_is_the_commit_reason(
    ref: str | None,
) -> None:
    stored = _stored(
        main_state=_main_state(baseline_corpus_ref=ref),
        lines=(_line(MAIN_BASELINE_QUALITY, ref=ref or COMMIT),),
    )

    decision = decide_at_look(_inputs(stored))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_BASELINE_COMMIT


def test_a_one_run_baseline_no_evaluation_line_matches_has_no_answer_quality() -> None:
    decision = decide_at_look(_inputs(_stored(lines=())))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_NO_BASELINE_QUALITY


def test_a_one_run_baseline_whose_matching_lines_differ_in_quality_has_none_either() -> None:
    stored = _stored(lines=(_line(0.90), _line(0.85)))

    decision = decide_at_look(_inputs(stored))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_NO_BASELINE_QUALITY


@pytest.mark.parametrize(
    "main_status",
    [NoBand(), Stale(_main_band(), "golden set"), Stale(_main_band(), "instrument")],
    ids=["none", "stale-golden", "stale-instrument"],
)
def test_a_main_band_not_in_use_is_the_last_reason(main_status: BandStatus) -> None:
    decision = decide_at_look(_inputs(_stored(main_status=main_status)))

    assert isinstance(decision, Unarmed)
    assert decision.reason is LookReason.MAIN_NO_BAND


# ---------------------------------------------------------------------------
# An unarmed look records when the canary's band was adopted, when it was in use
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason", [r for r in ORDER if r not in {LookReason.NO_BAND, LookReason.BAND_STALE}]
)
def test_an_unarmed_look_under_a_band_in_use_records_when_the_band_was_adopted(
    reason: LookReason,
) -> None:
    decision = decide_at_look(_world({reason}))

    assert isinstance(decision, Unarmed)
    assert decision.adopted_at == ADOPTED_AT


@pytest.mark.parametrize(
    "status",
    [CanaryNoBand(), CanaryStale(_canary_band(), "canary-set")],
    ids=["none", "stale"],
)
def test_an_unarmed_look_with_the_band_not_in_use_records_no_adoption(
    status: CanaryBandStatus,
) -> None:
    decision = decide_at_look(_inputs(_stored(canary_status=status)))

    assert isinstance(decision, Unarmed)
    assert decision.adopted_at is None


# ---------------------------------------------------------------------------
# The decision: fired exactly when the canary says worse and the main side does not
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("main", list(Verdict), ids=lambda verdict: verdict.value)
@pytest.mark.parametrize("canary", list(Verdict), ids=lambda verdict: verdict.value)
def test_the_alarm_fires_exactly_when_the_canary_is_worse_and_the_main_side_is_not(
    canary: Verdict, main: Verdict
) -> None:
    look = _inputs(reading=_reading(CANARY_SCALAR[canary]), paired=_paired(MAIN_QUALITY[main]))

    decision = decide_at_look(look)

    assert isinstance(decision, Decided)
    assert decision.verdict is canary
    assert decision.main.verdict is main
    fires = canary is Verdict.WORSE and main is not Verdict.WORSE
    assert decision.state is (DecidedState.FIRED if fires else DecidedState.QUIET)


@pytest.mark.parametrize(
    ("main", "word"),
    [(Verdict.BETTER, MainWord.ROSE), (Verdict.WITHIN_NOISE, MainWord.HELD)],
    ids=["rose", "held"],
)
def test_a_canary_that_is_worse_while_the_main_answers_rose_or_held_fires(
    main: Verdict, word: MainWord
) -> None:
    look = _inputs(
        reading=_reading(CANARY_SCALAR[Verdict.WORSE]), paired=_paired(MAIN_QUALITY[main])
    )

    decision = decide_at_look(look)

    assert isinstance(decision, Decided)
    assert decision.state is DecidedState.FIRED
    assert decision.main.word is word


def test_a_canary_that_is_worse_while_the_main_answers_fell_is_quiet_and_says_fell() -> None:
    look = _inputs(
        reading=_reading(CANARY_SCALAR[Verdict.WORSE]), paired=_paired(MAIN_QUALITY[Verdict.WORSE])
    )

    decision = decide_at_look(look)

    assert isinstance(decision, Decided)
    assert decision.state is DecidedState.QUIET
    assert decision.main.word is MainWord.FELL


def test_a_canary_inside_its_noise_is_within_noise_and_just_beyond_it_is_worse() -> None:
    # The canary's threshold is 3 x 0.0223607 = 0.0670820 below the baseline of 0.80.
    inside = decide_at_look(_inputs(reading=_reading(0.80 - 0.0670)))
    beyond = decide_at_look(_inputs(reading=_reading(0.80 - 0.0672)))

    assert isinstance(inside, Decided)
    assert inside.verdict is Verdict.WITHIN_NOISE
    assert isinstance(beyond, Decided)
    assert beyond.verdict is Verdict.WORSE


# ---------------------------------------------------------------------------
# What a decided look records, and the standard errors
# ---------------------------------------------------------------------------


def test_a_decided_look_records_every_input_it_used() -> None:
    look = _inputs(reading=_reading(0.70), paired=_paired(0.95))

    decision = decide_at_look(look)

    assert isinstance(decision, Decided)
    assert decision.adopted_at == ADOPTED_AT
    assert decision.baseline_corpus_ref == COMMIT
    assert decision.scalar == 0.70
    assert decision.baseline == CANARY_BASELINE
    assert decision.baseline_runs == CANARY_BASELINE_RUNS
    assert decision.spread == CANARY_SPREAD
    assert decision.alarm_multiple == ALARM
    main = decision.main
    assert main.generation == GENERATION
    assert main.answer_quality == pytest.approx(0.95)
    assert main.baseline == pytest.approx(MAIN_BASELINE_QUALITY)
    assert main.baseline_runs == 1
    assert main.spread == pytest.approx(MAIN_SIGMA)
    assert main.multiples == Multiples(better=2.0, worse=2.0, alarm=ALARM)


def test_the_canary_sides_standard_errors_are_negative_for_a_fall() -> None:
    # (0.70 - 0.80) / (0.02 x sqrt(1.25)) = -4.4721
    decision = decide_at_look(_inputs(reading=_reading(0.70)))

    assert isinstance(decision, Decided)
    assert decision.standard_errors == pytest.approx(-0.10 / (CANARY_SPREAD * CANARY_ROOT))
    assert decision.standard_errors == pytest.approx(-4.4721, abs=1e-4)


def test_the_canary_sides_standard_errors_are_positive_for_a_rise() -> None:
    decision = decide_at_look(_inputs(reading=_reading(0.90)))

    assert isinstance(decision, Decided)
    assert decision.standard_errors == pytest.approx(4.4721, abs=1e-4)


def test_the_main_sides_standard_errors_are_its_quality_less_its_baseline_over_its_own() -> None:
    # (0.80 - 0.90) / (0.01 x sqrt(2)) = -7.0711
    decision = decide_at_look(_inputs(paired=_paired(0.80)))

    assert isinstance(decision, Decided)
    assert decision.main.standard_errors == pytest.approx(-0.10 / (MAIN_SIGMA * MAIN_ROOT))
    assert decision.main.standard_errors == pytest.approx(-7.0711, abs=1e-4)


def test_a_main_baseline_of_ten_runs_narrows_the_main_sides_error() -> None:
    # Ten kept repeats of two questions, each repeat's mean quality 0.90 or 0.94, so the
    # baseline's answer quality is the mean of those: 0.92; one run against ten has a
    # standard error of 0.01 x sqrt(1.1).
    first = [0.88, 0.92, 0.88, 0.92, 0.88, 0.92, 0.88, 0.92, 0.88, 0.92]
    second = [0.92, 0.96, 0.92, 0.96, 0.92, 0.96, 0.92, 0.96, 0.92, 0.96]
    stored = StoredFacts(
        canary_status=CanaryInUse(_canary_band()),
        canary_baseline=_canary_baseline(),
        main_state=_main_state(
            baseline_runs=10, baseline_measurements=("20261201T100000Z-dddddddd",)
        ),
        main_status=InUse(_main_band()),
        lines=(),
        repeats=MappingProxyType({"20261201T100000Z-dddddddd": (first, second)}),
    )

    decision = decide_at_look(_inputs(stored, paired=_paired(0.90)))

    assert isinstance(decision, Decided)
    assert decision.main.baseline == pytest.approx(0.92)
    assert decision.main.baseline_runs == 10
    assert decision.main.standard_errors == pytest.approx(
        (0.90 - 0.92) / (MAIN_SIGMA * math.sqrt(1.1))
    )


def test_a_paired_reading_with_unchanged_answers_decides_the_same_whatever_its_lint_or_cost() -> (
    None
):
    # The scalar of the paired line (lint and cost in it) is never read: only its grades.
    look_a = _inputs(
        paired=PairedMain(generation=GENERATION, golden_sha=GOLDEN, line=_line(0.95, scalar=0.40))
    )
    look_b = _inputs(
        paired=PairedMain(generation=GENERATION, golden_sha=GOLDEN, line=_line(0.95, scalar=0.99))
    )

    assert decide_at_look(look_a) == decide_at_look(look_b)


# ---------------------------------------------------------------------------
# The reasons that depend on no reading, the one function a report reads the alarm with
# ---------------------------------------------------------------------------


def test_a_clean_stored_state_has_no_reason_that_depends_on_no_reading() -> None:
    assert reasons_independent_of_readings(_stored()) is None


def test_the_reasons_of_the_stored_state_are_walked_in_the_order_of_the_look() -> None:
    both = _stored(canary_status=CanaryNoBand(), main_status=NoBand())
    only_main = _stored(main_status=NoBand())
    lines_and_band = _stored(lines=(), main_status=NoBand())

    assert reasons_independent_of_readings(both) is LookReason.NO_BAND
    assert reasons_independent_of_readings(only_main) is LookReason.MAIN_NO_BAND
    assert reasons_independent_of_readings(lines_and_band) is LookReason.MAIN_NO_BASELINE_QUALITY


@pytest.mark.parametrize(
    "reason",
    [
        reason
        for reason in ORDER
        if reason not in {LookReason.READING_MISMATCH, LookReason.UNPAIRED}
    ],
    ids=lambda reason: reason.value,
)
def test_each_reason_of_the_stored_state_is_found_without_a_reading(reason: LookReason) -> None:
    stored = _world({reason}).stored

    assert reasons_independent_of_readings(stored) is reason


def test_a_reading_that_would_mismatch_or_be_unpaired_is_no_reason_of_the_stored_state() -> None:
    # They are the two reasons about the reading; the function has no reading to read them in.
    assert reasons_independent_of_readings(_world({LookReason.READING_MISMATCH}).stored) is None
    assert reasons_independent_of_readings(_world({LookReason.UNPAIRED}).stored) is None


def test_without_a_paired_reading_the_main_baseline_is_compared_with_the_canary_baselines_instrument() -> (
    None
):
    stored = _stored(main_state=_main_state(baseline_harness_version="another-harness"))

    assert reasons_independent_of_readings(stored) is LookReason.MAIN_BASELINE_MISMATCH


def test_the_golden_set_is_compared_only_with_a_paired_reading() -> None:
    stored = _stored(main_state=_main_state(baseline_golden_manifest_sha="golden-2"))

    assert reasons_independent_of_readings(stored) is None
    assert reasons_independent_of_readings(stored, _paired()) is LookReason.MAIN_BASELINE_MISMATCH


# ---------------------------------------------------------------------------
# The loss figures
# ---------------------------------------------------------------------------


def test_the_loss_figures_are_the_alarm_plus_the_power_over_the_spread_and_the_root() -> None:
    # (3 + 0.8416) x 0.02 x sqrt(1 + 1/4) = 0.08590, and with the upper bound 0.03: 0.12885.
    figures = loss_figures(CanaryInUse(_canary_band()), _canary_baseline(), size=QUESTIONS)

    assert figures is not None
    assert figures.detectable_loss == pytest.approx((ALARM + POWER_Z) * 0.02 * math.sqrt(1.25))
    assert figures.detectable_loss_upper == pytest.approx(
        (ALARM + POWER_Z) * 0.03 * math.sqrt(1.25)
    )
    assert figures.detectable_loss == pytest.approx(0.0859, abs=1e-4)
    assert figures.detectable_loss_upper == pytest.approx(0.1288, abs=1e-4)


@pytest.mark.parametrize(
    ("spread", "upper"), [(0.02, 0.02), (0.02, 0.03), (0.005, 0.5)], ids=["equal", "near", "far"]
)
def test_the_conservative_loss_figure_is_never_smaller_than_the_central_one(
    spread: float, upper: float
) -> None:
    band = _canary_band().model_copy(update={"spread": spread, "spread_upper": upper})

    figures = loss_figures(CanaryInUse(band), _canary_baseline(), size=QUESTIONS)

    assert figures is not None
    assert figures.detectable_loss_upper >= figures.detectable_loss
    assert figures.detectable_loss_upper_questions >= figures.detectable_loss_questions


def test_the_loss_in_questions_is_the_loss_times_the_canary_size() -> None:
    figures = loss_figures(CanaryInUse(_canary_band()), _canary_baseline(), size=25)

    assert figures is not None
    assert figures.detectable_loss_questions == pytest.approx(figures.detectable_loss * 25)
    assert figures.detectable_loss_upper_questions == pytest.approx(
        figures.detectable_loss_upper * 25
    )


def test_the_loss_figures_use_the_canary_baselines_run_count() -> None:
    one_run = _canary_baseline().model_copy(update={"baseline_runs": 1})

    figures = loss_figures(CanaryInUse(_canary_band()), one_run, size=QUESTIONS)

    assert figures is not None
    assert figures.detectable_loss == pytest.approx((ALARM + POWER_Z) * 0.02 * math.sqrt(2))


def test_a_loss_figure_is_never_recorded_without_a_band_and_baseline_in_use() -> None:
    band = _canary_band()
    baseline = _canary_baseline()

    assert loss_figures(CanaryNoBand(), baseline, size=QUESTIONS) is None
    assert loss_figures(CanaryStale(band, "canary-set"), baseline, size=QUESTIONS) is None
    assert loss_figures(CanaryStale(band, "baseline"), baseline, size=QUESTIONS) is None
    assert loss_figures(CanaryInUse(band), None, size=QUESTIONS) is None


# ---------------------------------------------------------------------------
# What the module may reach: values, and nothing that reads a clock, a store or a file
# ---------------------------------------------------------------------------


def test_the_module_imports_no_clock_store_or_file_reader() -> None:
    tree = ast.parse(inspect.getsource(canary_alarm))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert imported <= {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "math",
        "knotica.core.band",
        "knotica.core.canary_comparisons",
        "knotica.core.comparison",
        "knotica.core.loop_state",
        "knotica.core.records.canary",
        "typing",
    }
    source = inspect.getsource(canary_alarm)
    assert "datetime.now" not in source
    assert "open(" not in source
