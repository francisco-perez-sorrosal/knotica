"""Behavior of ``knotica.core.canary_alarm.alarm_on_read``: the topic's alarm, read again.

A look's recorded decision is never rewritten. A report reads the topic's alarm from the
looks recorded under the canary band now in use and, for the reasons that depend on no
reading, from what is stored now: when one of those holds the alarm reads ``unarmed`` with
the first that does, unless a look recorded ``fired``, which stands until a look decided
``quiet`` or ``fired`` is paired with a higher main generation, a new freeze replaces the
canary set, or the band is taken out of use or put into use again.

Every case is built by hand from the records' own types and every expected value is worked
out from the inputs, never by calling the code under test. The world every test starts
from: the canary band in use (adopted on ``ADOPTED_AT`` on ``CANARY_SET``), both baselines
at one commit, the main band in use, and a one-run main baseline whose answer quality is
derivable from one evaluation line.
"""

import ast
import dataclasses
import inspect
import subprocess
import sys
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
)
from knotica.core.canary_alarm import (
    REASONS,
    AlarmFired,
    AlarmNone,
    AlarmQuiet,
    AlarmUnarmed,
    FrozenCanary,
    NoCanary,
    OnReadReason,
    StoredFacts,
    TopicAlarm,
    TopicInputs,
    UnloadableCanary,
    alarm_on_read,
)
from knotica.core.canary_comparisons import EvaluationLine
from knotica.core.comparison import Verdict
from knotica.core.loop_state import LoopState
from knotica.core.records.canary import (
    CanaryReading,
    Decided,
    DecidedState,
    LookModels,
    LookOutcome,
    LookReason,
    LossFigures,
    MainSide,
    MainWord,
    QuestionScore,
    RecordPrincipal,
    ScoredReading,
    Unarmed,
    UnscoredReading,
)

ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
RE_ADOPTED_AT = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
HARNESS = "harness-1"
JUDGE_SAMPLES = 3
CANARY_SET = "c" * 64
NEW_SET = "d" * 64
COMMIT = "git:" + "a" * 40
OTHER_COMMIT = "git:" + "b" * 40
GOLDEN = "golden-1"
QUESTION = "canary-" + "0" * 15 + "1"
LOW, HIGH = 5, 7

#: The unarmed reasons that depend on no reading, in the order a look walks them.
STANDING = (
    LookReason.MAIN_NO_BASELINE,
    LookReason.MAIN_BASELINE_MISMATCH,
    LookReason.MAIN_BASELINE_COMMIT,
    LookReason.MAIN_NO_BASELINE_QUALITY,
    LookReason.MAIN_NO_BAND,
)

_WORD_VERDICT = {
    MainWord.ROSE: Verdict.BETTER,
    MainWord.HELD: Verdict.WITHIN_NOISE,
    MainWord.FELL: Verdict.WORSE,
}


# ---------------------------------------------------------------------------
# Hand-built records and facts
# ---------------------------------------------------------------------------


def _canary_band(**changes: object) -> CanaryBand:
    fields: dict[str, object] = {
        "spread": 0.02,
        "spread_upper": 0.03,
        "repeats": 10,
        "questions": 1,
        "measurement_ids": ("20261208T100000Z-bbbbbbbb",),
        "harness_version": HARNESS,
        "judge_samples": JUDGE_SAMPLES,
        "canary_manifest_sha": CANARY_SET,
        "adopted_at": ADOPTED_AT,
        "multiples": Multiples(better=2.0, worse=2.0, alarm=3.0),
    }
    return CanaryBand(**{**fields, **changes})  # type: ignore[arg-type]


def _canary_baseline() -> CanaryBaseline:
    return CanaryBaseline(
        scalar=0.80,
        baseline_runs=4,
        harness_version=HARNESS,
        judge_samples=JUDGE_SAMPLES,
        canary_manifest_sha=CANARY_SET,
        baseline_corpus_ref=COMMIT,
        measurement_ids=("20261208T100000Z-bbbbbbbb",),
    )


def _main_band() -> Band:
    return Band(
        spread=0.0085,
        repeats=10,
        questions=42,
        measurement_ids=("20261208T100000Z-aaaaaaaa",),
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
        adopted_at=ADOPTED_AT,
        multiples=Multiples(better=2.0, worse=2.0, alarm=3.0),
    )


def _line(ref: str = COMMIT) -> EvaluationLine:
    return EvaluationLine(
        scalar=0.9,
        corpus_ref=ref,
        harness_version=HARNESS,
        qa_accuracy=0.9,
        citation_validity=0.9,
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
    main_state: LoopState | None = None,
    main_status: BandStatus | None = None,
    lines: tuple[EvaluationLine, ...] | None = None,
) -> StoredFacts:
    return StoredFacts(
        canary_status=CanaryInUse(_canary_band()) if canary_status is None else canary_status,
        canary_baseline=_canary_baseline(),
        main_state=_main_state() if main_state is None else main_state,
        main_status=InUse(_main_band()) if main_status is None else main_status,
        lines=(_line(),) if lines is None else lines,
        repeats=MappingProxyType({}),
    )


def _with(*reasons: LookReason) -> StoredFacts:
    """Stored facts for which the named reasons that depend on no reading hold (and, as a
    main baseline that is absent has no instrument, commit or quality, whatever that implies)."""
    status: CanaryBandStatus = CanaryInUse(_canary_band())
    if LookReason.NO_BAND in reasons:
        status = CanaryNoBand()
    elif LookReason.BAND_STALE in reasons:
        status = CanaryStale(_canary_band(), "baseline")
    state_fields: dict[str, object] = {}
    if LookReason.MAIN_BASELINE_MISMATCH in reasons:
        state_fields["baseline_harness_version"] = "another-harness"
    if LookReason.MAIN_BASELINE_COMMIT in reasons:
        state_fields["baseline_corpus_ref"] = OTHER_COMMIT
    state = (
        LoopState(topic="memory-core")
        if LookReason.MAIN_NO_BASELINE in reasons
        else _main_state(**state_fields)
    )
    return _stored(
        canary_status=status,
        main_state=state,
        main_status=NoBand() if LookReason.MAIN_NO_BAND in reasons else None,
        lines=() if LookReason.MAIN_NO_BASELINE_QUALITY in reasons else None,
    )


def _id(number: int) -> str:
    return f"20261213T10{number:02d}00Z-{number:08x}"


def _decided(state: DecidedState, generation: int, **changes: object) -> Decided:
    word = changes.pop("word", MainWord.HELD)
    assert isinstance(word, MainWord)
    fields: dict[str, object] = {
        "state": state,
        "adopted_at": ADOPTED_AT,
        "baseline_corpus_ref": COMMIT,
        "scalar": 0.7,
        "baseline": 0.8,
        "baseline_runs": 4,
        "spread": 0.02,
        "alarm_multiple": 3.0,
        "verdict": Verdict.WORSE if state is DecidedState.FIRED else Verdict.WITHIN_NOISE,
        "standard_errors": -4.5 if state is DecidedState.FIRED else -0.5,
        "main": MainSide(
            generation=generation,
            answer_quality=0.9,
            baseline=0.9,
            baseline_runs=1,
            spread=0.01,
            multiples=Multiples(),
            verdict=_WORD_VERDICT[word],
            standard_errors=0.1,
            word=word,
        ),
    }
    return Decided(**{**fields, **changes})  # type: ignore[arg-type]


def _scored(number: int, alarm: Decided | Unarmed, generation: int | None, **changes: object):  # type: ignore[no-untyped-def]
    loss = LossFigures(
        detectable_loss=0.05,
        detectable_loss_questions=0.05,
        detectable_loss_upper=0.07,
        detectable_loss_upper_questions=0.07,
    )
    return _reading(
        number,
        ScoredReading(
            scalar=0.7,
            per_question=(
                QuestionScore(id=QUESTION, qa_accuracy=0.7, citation_validity=0.7, quality=0.7),
            ),
            paired_generation=generation,
            alarm=alarm,
            loss=loss if isinstance(alarm, Decided) else None,
        ),
        **changes,
    )


def _reading(number: int, result: ScoredReading | UnscoredReading, **changes: object):  # type: ignore[no-untyped-def]
    fields: dict[str, object] = {
        "reading_id": _id(number),
        "topic": "memory-core",
        "principal": RecordPrincipal(kind="human", id="owner"),
        "corpus_ref": COMMIT,
        "harness_version": HARNESS,
        "judge_samples": JUDGE_SAMPLES,
        "models": LookModels(judge="judge-1", worker="worker-1"),
        "tokens": (),
        "cost_usd": 0.1,
        "canary_manifest_sha": CANARY_SET,
        "questions": 1,
        "look": number,
        "result": result,
    }
    return CanaryReading(**{**fields, **changes})  # type: ignore[arg-type]


def quiet(number: int, generation: int, **changes: object) -> CanaryReading:
    return _scored(number, _decided(DecidedState.QUIET, generation), generation, **changes)


def fired(number: int, generation: int, **changes: object) -> CanaryReading:
    word = changes.pop("word", MainWord.HELD)
    stderrs = changes.pop("standard_errors", -4.5)
    alarm = _decided(DecidedState.FIRED, generation, word=word, standard_errors=stderrs)
    return _scored(number, alarm, generation, **changes)


def unarmed(number: int, reason: LookReason, generation: int | None = None) -> CanaryReading:
    return _scored(number, Unarmed(reason=reason, adopted_at=ADOPTED_AT), generation)


def unscored(number: int, outcome: LookOutcome = LookOutcome.FAILED) -> CanaryReading:
    return _reading(number, UnscoredReading(outcome=outcome))


def _read(*readings: CanaryReading, stored: StoredFacts | None = None) -> TopicAlarm:
    return alarm_on_read(
        FrozenCanary(stored=_stored() if stored is None else stored, readings=readings)
    )


def _quiet_alarm(*numbers: int, generation: int) -> AlarmQuiet:
    return AlarmQuiet(rests_on=tuple(_id(number) for number in numbers), generation=generation)


def _fired_alarm(
    *numbers: int,
    generation: int,
    word: MainWord = MainWord.HELD,
    standard_errors: float = -4.5,
) -> AlarmFired:
    return AlarmFired(
        rests_on=tuple(_id(number) for number in numbers),
        generation=generation,
        word=word,  # type: ignore[arg-type]
        standard_errors=standard_errors,
    )


# ---------------------------------------------------------------------------
# The states, one row each: what the canary is, what was recorded, what the alarm reads
# ---------------------------------------------------------------------------


def test_a_topic_with_no_canary_has_no_alarm() -> None:
    assert alarm_on_read(NoCanary()) == AlarmNone()


def test_an_unloadable_canary_is_unarmed_for_that_reason_whatever_was_recorded() -> None:
    assert alarm_on_read(UnloadableCanary()) == AlarmUnarmed(OnReadReason.CANARY_UNLOADABLE)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (CanaryNoBand(), LookReason.NO_BAND),
        (CanaryStale(_canary_band(), "canary-set"), LookReason.BAND_STALE),
        (CanaryStale(_canary_band(), "baseline"), LookReason.BAND_STALE),
    ],
    ids=["no-band", "stale-set", "stale-baseline"],
)
def test_a_band_not_in_use_is_unarmed_before_a_firing_is_looked_for(
    status: CanaryBandStatus, reason: LookReason
) -> None:
    assert _read(fired(1, HIGH), stored=_stored(canary_status=status)) == AlarmUnarmed(reason)


def test_a_canary_with_no_look_is_unarmed_no_reading() -> None:
    assert _read() == AlarmUnarmed(OnReadReason.NO_READING)


@pytest.mark.parametrize(
    "outcome", [LookOutcome.CEILING, LookOutcome.FAILED, LookOutcome.INTERRUPTED]
)
def test_an_unscored_look_is_no_reading(outcome: LookOutcome) -> None:
    assert _read(unscored(1, outcome)) == AlarmUnarmed(OnReadReason.NO_READING)


def test_a_quiet_look_makes_the_alarm_quiet_resting_on_it() -> None:
    assert _read(quiet(1, HIGH)) == _quiet_alarm(1, generation=HIGH)


def test_a_fired_look_makes_the_alarm_fired_with_its_word_and_its_fall() -> None:
    alarm = _read(fired(1, HIGH, word=MainWord.ROSE, standard_errors=-6.25))

    assert alarm == _fired_alarm(1, generation=HIGH, word=MainWord.ROSE, standard_errors=-6.25)


@pytest.mark.parametrize(
    "reason",
    [reason for reason in LookReason if reason not in (LookReason.NO_BAND, LookReason.BAND_STALE)],
    ids=lambda reason: reason.value,
)
def test_a_newest_look_that_recorded_a_reason_gives_that_reason(reason: LookReason) -> None:
    assert _read(quiet(1, HIGH), unarmed(2, reason, HIGH)) == AlarmUnarmed(reason)


def test_two_readings_at_the_highest_generation_both_count_for_a_quiet_alarm() -> None:
    alarm = _read(quiet(1, LOW), quiet(2, HIGH), quiet(3, HIGH))

    assert alarm == _quiet_alarm(2, 3, generation=HIGH)


def test_two_readings_at_the_highest_generation_both_count_for_a_firing() -> None:
    alarm = _read(
        fired(1, HIGH, word=MainWord.ROSE, standard_errors=-5.0),
        quiet(2, HIGH),
        fired(3, HIGH, word=MainWord.HELD, standard_errors=-4.0),
    )

    # The firing rests on every fired one; word and fall are the newest firing's.
    assert alarm == _fired_alarm(1, 3, generation=HIGH, standard_errors=-4.0)


def test_a_firing_rests_on_no_quiet_reading_beside_it() -> None:
    assert _read(quiet(1, HIGH), fired(2, HIGH)) == _fired_alarm(2, generation=HIGH)


def test_the_newest_look_is_the_one_with_the_greatest_id_wherever_it_stands_in_the_list() -> None:
    first, second = unarmed(1, LookReason.UNPAIRED), unarmed(2, LookReason.MAIN_NO_BAND)

    assert _read(second, first) == AlarmUnarmed(LookReason.MAIN_NO_BAND)
    assert _read(first, second) == AlarmUnarmed(LookReason.MAIN_NO_BAND)


# ---------------------------------------------------------------------------
# A firing stands (fired stays fired) until the three things that end it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "later",
    [
        pytest.param((quiet(2, HIGH),), id="quiet-at-the-same-generation"),
        pytest.param((quiet(2, LOW),), id="quiet-at-a-lower-generation"),
        pytest.param((fired(2, LOW),), id="fired-at-a-lower-generation"),
        pytest.param((unarmed(2, LookReason.MAIN_NO_BAND, HIGH),), id="unarmed"),
        pytest.param((unarmed(2, LookReason.UNPAIRED),), id="unpaired"),
        pytest.param((unscored(2),), id="unscored"),
        # A repeat of a measurement is no reading: it is not an input, so nothing changes.
        pytest.param((), id="repeat"),
    ],
)
def test_a_firing_stands_after_a_look_that_does_not_replace_it(
    later: tuple[CanaryReading, ...],
) -> None:
    assert _read(fired(1, HIGH), *later) == _fired_alarm(1, generation=HIGH)


def test_a_quiet_look_at_a_higher_generation_replaces_a_firing() -> None:
    assert _read(fired(1, LOW), quiet(2, HIGH)) == _quiet_alarm(2, generation=HIGH)


def test_a_fired_look_at_a_higher_generation_replaces_a_firing_and_rests_only_on_itself() -> None:
    alarm = _read(fired(1, LOW, word=MainWord.ROSE), fired(2, HIGH, standard_errors=-7.0))

    assert alarm == _fired_alarm(2, generation=HIGH, standard_errors=-7.0)


def test_a_quiet_look_followed_by_an_unarmed_one_reads_unarmed_with_its_reason() -> None:
    alarm = _read(quiet(1, HIGH), unarmed(2, LookReason.READING_MISMATCH))

    assert alarm == AlarmUnarmed(LookReason.READING_MISMATCH)


def test_a_look_recorded_with_no_pairing_never_hides_an_earlier_quiet_one_that_is_newest() -> None:
    # The newest look is quiet; an older unarmed look at a higher generation does not matter.
    alarm = _read(unarmed(1, LookReason.MAIN_NO_BASELINE, HIGH), quiet(2, LOW))

    assert alarm == _quiet_alarm(2, generation=LOW)


# ---------------------------------------------------------------------------
# What ends a firing: a new freeze, the band out of use, a new adoption
# ---------------------------------------------------------------------------


def test_a_new_freeze_makes_the_old_band_stale_and_the_firing_is_over() -> None:
    stored = _stored(canary_status=CanaryStale(_canary_band(), "canary-set"))

    assert _read(fired(1, HIGH), stored=stored) == AlarmUnarmed(LookReason.BAND_STALE)


def test_a_new_freeze_then_a_new_band_on_the_new_set_counts_no_look_of_the_old_one() -> None:
    new_band = _canary_band(canary_manifest_sha=NEW_SET, adopted_at=RE_ADOPTED_AT)
    stored = _stored(canary_status=CanaryInUse(new_band))

    assert _read(fired(1, HIGH), stored=stored) == AlarmUnarmed(OnReadReason.NO_READING)


def test_a_band_taken_out_of_use_ends_the_firing() -> None:
    assert _read(fired(1, HIGH), stored=_stored(canary_status=CanaryNoBand())) == AlarmUnarmed(
        LookReason.NO_BAND
    )


def test_a_new_adoption_counts_no_look_decided_under_the_earlier_band() -> None:
    stored = _stored(canary_status=CanaryInUse(_canary_band(adopted_at=RE_ADOPTED_AT)))

    assert _read(fired(1, HIGH), quiet(2, HIGH), stored=stored) == AlarmUnarmed(
        OnReadReason.NO_READING
    )


def test_a_look_after_a_new_adoption_counts_and_the_ones_before_do_not() -> None:
    stored = _stored(canary_status=CanaryInUse(_canary_band(adopted_at=RE_ADOPTED_AT)))
    later = _scored(3, _decided(DecidedState.QUIET, LOW, adopted_at=RE_ADOPTED_AT), LOW)

    assert _read(fired(1, HIGH), later, stored=stored) == _quiet_alarm(3, generation=LOW)


def test_a_look_recorded_with_no_band_in_use_is_under_no_band() -> None:
    no_band = _scored(1, Unarmed(reason=LookReason.NO_BAND, adopted_at=None), None)

    assert _read(no_band) == AlarmUnarmed(OnReadReason.NO_READING)


def test_a_look_of_another_canary_set_is_not_of_the_set_in_force() -> None:
    other_set = fired(1, HIGH, canary_manifest_sha=NEW_SET)

    assert _read(other_set) == AlarmUnarmed(OnReadReason.NO_READING)


# ---------------------------------------------------------------------------
# The reasons that depend on no reading, decided again on read
# ---------------------------------------------------------------------------

#: What can move after a look, and the reason a look taken now would give.
MOVES = [
    pytest.param(_with(LookReason.MAIN_NO_BASELINE), LookReason.MAIN_NO_BASELINE, id="removed"),
    pytest.param(
        _with(LookReason.MAIN_BASELINE_MISMATCH),
        LookReason.MAIN_BASELINE_MISMATCH,
        id="re-frozen-on-another-instrument",
    ),
    pytest.param(
        _with(LookReason.MAIN_BASELINE_COMMIT),
        LookReason.MAIN_BASELINE_COMMIT,
        id="moved-to-another-commit",
    ),
    pytest.param(
        _with(LookReason.MAIN_NO_BASELINE_QUALITY),
        LookReason.MAIN_NO_BASELINE_QUALITY,
        id="answer-quality-underivable",
    ),
    pytest.param(
        _with(LookReason.MAIN_NO_BAND), LookReason.MAIN_NO_BAND, id="main-band-out-of-use"
    ),
]


@pytest.mark.parametrize(("stored", "_reason"), MOVES)
def test_a_firing_stands_whatever_moved_in_the_main_side_after_it(
    stored: StoredFacts, _reason: LookReason
) -> None:
    assert _read(fired(1, HIGH), stored=stored) == _fired_alarm(1, generation=HIGH)


@pytest.mark.parametrize(("stored", "reason"), MOVES)
def test_a_quiet_alarm_reads_unarmed_with_the_reason_that_holds_now(
    stored: StoredFacts, reason: LookReason
) -> None:
    assert _read(quiet(1, HIGH), stored=stored) == AlarmUnarmed(reason)


@pytest.mark.parametrize(("stored", "reason"), MOVES)
def test_an_unarmed_alarm_reads_the_reason_that_holds_now_over_the_one_recorded(
    stored: StoredFacts, reason: LookReason
) -> None:
    recorded = unarmed(2, LookReason.UNPAIRED)

    assert _read(quiet(1, HIGH), recorded, stored=stored) == AlarmUnarmed(reason)


@pytest.mark.parametrize(("stored", "_reason"), MOVES)
def test_a_main_side_that_moved_hides_the_absence_of_a_look_too(
    stored: StoredFacts, _reason: LookReason
) -> None:
    # No look yet and a main baseline that moved: the reason that depends on no reading is
    # the first that holds, `no-reading` is only the last resort.
    assert _read(stored=stored) == AlarmUnarmed(_reason)


def test_a_moved_main_baseline_leaves_every_recorded_look_as_it_was() -> None:
    look = fired(1, HIGH)
    before = look.to_json()

    _read(look, stored=_with(LookReason.MAIN_NO_BASELINE))

    assert look.to_json() == before
    assert CanaryReading.from_json(before) == look


def test_the_main_baseline_back_where_it_was_reads_the_looks_as_recorded() -> None:
    quiet_look = quiet(1, HIGH)

    moved = _read(quiet_look, stored=_with(LookReason.MAIN_BASELINE_COMMIT))
    back = _read(quiet_look, stored=_stored())

    assert moved == AlarmUnarmed(LookReason.MAIN_BASELINE_COMMIT)
    assert back == _quiet_alarm(1, generation=HIGH)


def test_the_instrument_of_the_main_baseline_is_compared_with_the_canary_baselines() -> None:
    # On read there is no paired reading: the stored main baseline's instrument is compared
    # with the canary baseline's, and an equal one is no mismatch.
    assert _read(quiet(1, HIGH)) == _quiet_alarm(1, generation=HIGH)


# ---------------------------------------------------------------------------
# The order of the reasons is data, and read-time uses the look's own
# ---------------------------------------------------------------------------

#: Every pair of standing reasons, the earlier first, but for the two band ones, of which
#: only one can hold at a time.
PAIRS = [
    (earlier, later)
    for index, earlier in enumerate((LookReason.NO_BAND, LookReason.BAND_STALE, *STANDING))
    for later in (LookReason.NO_BAND, LookReason.BAND_STALE, *STANDING)[index + 1 :]
    if (earlier, later) != (LookReason.NO_BAND, LookReason.BAND_STALE)
]


@pytest.mark.parametrize(("earlier", "later"), PAIRS, ids=lambda reason: reason.value)
def test_when_two_standing_reasons_hold_the_earlier_one_is_given(
    earlier: LookReason, later: LookReason
) -> None:
    assert _read(quiet(1, HIGH), stored=_with(earlier, later)) == AlarmUnarmed(earlier)


@pytest.mark.parametrize(("earlier", "later"), PAIRS, ids=lambda reason: reason.value)
def test_a_copy_of_the_tuple_with_two_entries_exchanged_gives_the_other_reason(
    monkeypatch: pytest.MonkeyPatch, earlier: LookReason, later: LookReason
) -> None:
    entries = list(REASONS)
    first = next(i for i, entry in enumerate(entries) if entry.reason is earlier)
    second = next(i for i, entry in enumerate(entries) if entry.reason is later)
    entries[first], entries[second] = entries[second], entries[first]
    monkeypatch.setattr(canary_alarm, "REASONS", tuple(entries))

    alarm = _read(quiet(1, HIGH), stored=_with(earlier, later))

    assert alarm == AlarmUnarmed(later)


def test_a_reading_that_is_stale_for_the_look_adds_no_reason_of_its_own_on_read() -> None:
    # `reading-mismatch` and `unpaired` depend on the reading: a topic's alarm never
    # decides them again, it only reports the one the newest look recorded.
    standing = {entry.reason for entry in REASONS if not entry.depends_on_reading}

    assert standing == {LookReason.NO_BAND, LookReason.BAND_STALE, *STANDING}


# ---------------------------------------------------------------------------
# The closed values
# ---------------------------------------------------------------------------


def test_the_reasons_of_a_topics_alarm_are_the_looks_and_the_two_of_a_read() -> None:
    assert {reason.value for reason in OnReadReason} == {"canary-unloadable", "no-reading"}
    assert not {reason.value for reason in OnReadReason} & {reason.value for reason in LookReason}


def test_every_inputs_arm_is_a_closed_value() -> None:
    assert set(TopicInputs.__args__) == {NoCanary, UnloadableCanary, FrozenCanary}  # type: ignore[attr-defined]
    assert set(TopicAlarm.__args__) == {  # type: ignore[attr-defined]
        AlarmNone,
        AlarmUnarmed,
        AlarmQuiet,
        AlarmFired,
    }


def test_an_alarm_that_rests_on_looks_names_at_least_one() -> None:
    with pytest.raises(ValueError, match="rests_on"):
        AlarmQuiet(rests_on=(), generation=1)
    with pytest.raises(ValueError, match="rests_on"):
        AlarmFired(rests_on=(), generation=1, word=MainWord.HELD, standard_errors=-4.0)  # type: ignore[arg-type]


def test_a_firing_never_speaks_of_answers_that_fell() -> None:
    with pytest.raises(ValueError, match="word"):
        AlarmFired(
            rests_on=(_id(1),),
            generation=1,
            word=MainWord.FELL,  # type: ignore[arg-type]
            standard_errors=-4.0,
        )


def test_a_firing_recorded_with_answers_that_fell_is_a_record_that_cannot_be_read() -> None:
    word = MainWord.FELL
    with pytest.raises(ValueError, match="rose or held"):
        _decided(DecidedState.FIRED, HIGH, word=word)


def test_an_alarm_is_frozen() -> None:
    alarm = _quiet_alarm(1, generation=1)

    with pytest.raises(dataclasses.FrozenInstanceError):
        alarm.generation = 2  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Pure over what the caller read
# ---------------------------------------------------------------------------


def test_the_same_inputs_give_the_same_alarm_and_are_left_as_they_were() -> None:
    inputs = FrozenCanary(stored=_stored(), readings=(fired(1, HIGH), quiet(2, LOW)))
    before = repr(inputs)

    assert alarm_on_read(inputs) == alarm_on_read(inputs)
    assert repr(inputs) == before


def test_the_function_takes_the_values_its_caller_read_and_nothing_else() -> None:
    assert list(inspect.signature(alarm_on_read).parameters) == ["inputs"]
    assert {field.name for field in dataclasses.fields(FrozenCanary)} == {"stored", "readings"}


def test_the_module_reads_no_store_clock_or_canary_file() -> None:
    tree = ast.parse(inspect.getsource(canary_alarm))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    clock_calls = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"now", "today", "utcnow", "time", "read_text", "write_text", "open"}
    }

    assert not {name for name in imported if name.startswith(("knotica.store", "knotica.evals"))}
    assert not imported & {"time", "random", "os", "pathlib"}
    assert not clock_calls


def test_importing_the_module_in_a_fresh_process_loads_no_module_of_the_evals_extra() -> None:
    probe = (
        "import sys\n"
        "import knotica.core.canary_alarm\n"
        "heavy = {'anthropic', 'dspy', 'litellm', 'httpx'}\n"
        "sys.exit(1 if any(name.split('.')[0] in heavy for name in sys.modules) else 0)\n"
    )

    assert subprocess.run([sys.executable, "-I", "-c", probe], check=False).returncode == 0
