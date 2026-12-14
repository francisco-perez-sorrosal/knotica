"""The alarm decided when a canary look is scored, and the loss that look could have seen.

A look is decided from values its caller read; nothing here reads a clock, a store or a
canary file. The reasons a look may be unarmed form one ordered tuple (``REASONS``), walked
first to last: the first that holds is the look's reason, so each earlier one hides every
later one, and the order is the data, never an ``if`` chain. A look none of them holds for
is decided by the canary's side and the main side's (``canary_comparisons``): it fires
when the canary fell beyond its noise while the main set's answers rose or held, and is
quiet otherwise.

Seven of the reasons read only what is stored (the canary's band, the main baseline and
the main band) and so can be decided again whenever a report reads the topic's alarm
(``reasons_independent_of_readings``); two read the reading itself.

The topic's alarm (``alarm_on_read``) is read from the decisions recorded at each look and
from those seven reasons decided again on what is stored now. A recorded decision is never
rewritten, and a firing stands through any move of the main side: it ends only with a look
decided at a higher main generation, a new freeze, or a person's act on the canary's band.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar, Literal, assert_never

from knotica.core.band import (
    BandStatus,
    CanaryBandStatus,
    CanaryBaseline,
    CanaryInUse,
    CanaryNoBand,
    CanaryStale,
    InUse,
)
from knotica.core.canary_comparisons import (
    BaselineSource,
    EvaluationLine,
    QualityMatrix,
    baseline_answer_quality,
    canary_side,
    main_side,
    standard_errors,
)
from knotica.core.canary_looks import in_look_order
from knotica.core.comparison import Comparison, Verdict
from knotica.core.loop_state import LoopState
from knotica.core.records.canary import (
    AlarmDecision,
    CanaryReading,
    Decided,
    DecidedState,
    LookReason,
    LossFigures,
    MainSide,
    MainWord,
    OnReadReason,
    ScoredReading,
    Unarmed,
    word_of,
)

__all__ = [
    "REASONS",
    "AlarmFired",
    "AlarmNone",
    "AlarmQuiet",
    "AlarmReason",
    "AlarmUnarmed",
    "FiredWord",
    "FrozenCanary",
    "LookInputs",
    "NoCanary",
    "OnReadReason",
    "PairedMain",
    "ReadingFacts",
    "StoredFacts",
    "TopicAlarm",
    "TopicInputs",
    "UnloadableCanary",
    "alarm_on_read",
    "decide_at_look",
    "loss_figures",
    "reasons_independent_of_readings",
]

#: The standard-normal quantile of the power the alarm's detectable loss is stated at: the
#: real fall of the canary scalar its alarm catches with probability 0.8 under a Gaussian band.
_POWER_Z = 0.8416


@dataclass(frozen=True, kw_only=True)
class ReadingFacts:
    """What the look scored, and the instrument and set it was scored on."""

    scalar: float
    canary_manifest_sha: str
    harness_version: str
    judge_samples: int


@dataclass(frozen=True, kw_only=True)
class PairedMain:
    """The main evaluation line paired with the look, with the generation it stands for and
    the golden set its generation's manifest records (None when the manifest says none)."""

    generation: int
    golden_sha: str | None
    line: EvaluationLine


@dataclass(frozen=True, kw_only=True)
class StoredFacts:
    """Everything the alarm reads that is stored: the canary's band and baseline, the loop's
    main baseline and the main band's status, and the records the main baseline's answer
    quality derives from (the topic's evaluation lines, and the kept repeats of each
    measurement a mean baseline names, ``repeats[measurement][question][repeat]``)."""

    canary_status: CanaryBandStatus
    canary_baseline: CanaryBaseline | None
    main_state: LoopState | None
    main_status: BandStatus
    lines: tuple[EvaluationLine, ...]
    repeats: Mapping[str, QualityMatrix]


@dataclass(frozen=True, kw_only=True)
class LookInputs:
    """A look to decide: what is stored, what was scored, and what it is paired with."""

    stored: StoredFacts
    reading: ReadingFacts
    paired: PairedMain | None


# ---------------------------------------------------------------------------
# The reasons, in the order the look walks them
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Standing:
    """A reason decided from what is stored, with the paired reading when there is one."""

    reason: LookReason
    holds: Callable[[StoredFacts, PairedMain | None], bool]
    depends_on_reading: ClassVar[bool] = False


@dataclass(frozen=True)
class _OfTheLook:
    """A reason that reads the reading the look scored."""

    reason: LookReason
    holds: Callable[[LookInputs], bool]
    depends_on_reading: ClassVar[bool] = True


def _differs(stored: str | None, other: str | None) -> bool:
    """Whether two values differ; an unknown one counts as different, never as the same."""
    return stored is None or other is None or stored != other


def _canary_band_is_none(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    return isinstance(stored.canary_status, CanaryNoBand)


def _canary_band_is_stale(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    return isinstance(stored.canary_status, CanaryStale)


def _reading_is_not_the_baselines(inputs: LookInputs) -> bool:
    baseline, reading = inputs.stored.canary_baseline, inputs.reading
    if baseline is None:
        return True
    return (
        reading.canary_manifest_sha != baseline.canary_manifest_sha
        or reading.harness_version != baseline.harness_version
        or reading.judge_samples != baseline.judge_samples
    )


def _look_is_unpaired(inputs: LookInputs) -> bool:
    return inputs.paired is None


def _main_baseline_is_absent(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    return stored.main_state is None or stored.main_state.baseline_scalar is None


def _main_baseline_is_elsewhere(stored: StoredFacts, paired: PairedMain | None) -> bool:
    """Taken on another instrument than the paired reading's (than the canary baseline's
    when there is no paired reading to read), or on another golden set than the one the
    paired reading's manifest records, which only a paired reading can be compared with."""
    state = stored.main_state
    if state is None:
        return True
    canary_baseline = stored.canary_baseline
    instrument = (
        paired.line.harness_version
        if paired is not None
        else canary_baseline.harness_version
        if canary_baseline is not None
        else None
    )
    if _differs(state.baseline_harness_version, instrument):
        return True
    return paired is not None and _differs(state.baseline_golden_manifest_sha, paired.golden_sha)


def _main_baseline_is_at_another_commit(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    state, baseline = stored.main_state, stored.canary_baseline
    return (
        state is None
        or baseline is None
        or _differs(state.baseline_corpus_ref, baseline.baseline_corpus_ref)
    )


def _main_baseline_has_no_quality(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    return _main_baseline_quality(stored) is None


def _main_band_is_not_in_use(stored: StoredFacts, _paired: PairedMain | None) -> bool:
    return not isinstance(stored.main_status, InUse)


#: The order is the contract: each reason hides every one after it, and the order in which
#: a report meets the ones that depend on no reading is this one with the others left out.
REASONS: tuple[_Standing | _OfTheLook, ...] = (
    _Standing(LookReason.NO_BAND, _canary_band_is_none),
    _Standing(LookReason.BAND_STALE, _canary_band_is_stale),
    _OfTheLook(LookReason.READING_MISMATCH, _reading_is_not_the_baselines),
    _OfTheLook(LookReason.UNPAIRED, _look_is_unpaired),
    _Standing(LookReason.MAIN_NO_BASELINE, _main_baseline_is_absent),
    _Standing(LookReason.MAIN_BASELINE_MISMATCH, _main_baseline_is_elsewhere),
    _Standing(LookReason.MAIN_BASELINE_COMMIT, _main_baseline_is_at_another_commit),
    _Standing(LookReason.MAIN_NO_BASELINE_QUALITY, _main_baseline_has_no_quality),
    _Standing(LookReason.MAIN_NO_BAND, _main_band_is_not_in_use),
)


def reasons_independent_of_readings(
    stored: StoredFacts, paired: PairedMain | None = None
) -> LookReason | None:
    """The first reason that holds among those that depend on no reading, or None.

    The one function a look and a report both decide these with. Without a paired reading
    the main baseline's instrument is compared with the canary baseline's, and its golden
    set is not compared at all.
    """
    return next(
        (
            entry.reason
            for entry in REASONS
            if isinstance(entry, _Standing) and entry.holds(stored, paired)
        ),
        None,
    )


def _first_reason(inputs: LookInputs) -> LookReason | None:
    return next((entry.reason for entry in REASONS if _holds(entry, inputs)), None)


def _holds(entry: _Standing | _OfTheLook, inputs: LookInputs) -> bool:
    if isinstance(entry, _Standing):
        return entry.holds(inputs.stored, inputs.paired)
    return entry.holds(inputs)


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------


def decide_at_look(inputs: LookInputs) -> AlarmDecision:
    """Unarmed for the first reason that holds, else decided with every input it used."""
    reason = _first_reason(inputs)
    if reason is not None:
        return Unarmed(reason=reason, adopted_at=_adopted_at(inputs.stored.canary_status))
    return _decide(_Armed.of(inputs))


def _adopted_at(status: CanaryBandStatus) -> datetime | None:
    """When the canary's band was adopted, recorded whenever it was in use."""
    return status.band.adopted_at if isinstance(status, CanaryInUse) else None


@dataclass(frozen=True)
class _Armed:
    """A look no reason holds for, with what the walk has ruled out narrowed away."""

    reading: ReadingFacts
    canary_status: CanaryInUse
    canary_baseline: CanaryBaseline
    paired: PairedMain
    main_status: InUse
    main_runs: int
    main_baseline_quality: float

    @classmethod
    def of(cls, inputs: LookInputs) -> _Armed:
        stored, paired = inputs.stored, inputs.paired
        quality = _main_baseline_quality(stored)
        if not (
            isinstance(stored.canary_status, CanaryInUse)
            and stored.canary_baseline is not None
            and paired is not None
            and isinstance(stored.main_status, InUse)
            and stored.main_state is not None
            and quality is not None
        ):
            raise ValueError("a look is decided only when no reason holds for it")
        return cls(
            reading=inputs.reading,
            canary_status=stored.canary_status,
            canary_baseline=stored.canary_baseline,
            paired=paired,
            main_status=stored.main_status,
            main_runs=stored.main_state.baseline_runs,
            main_baseline_quality=quality,
        )


def _decide(armed: _Armed) -> Decided:
    canary = canary_side(
        scalar=armed.reading.scalar, baseline=armed.canary_baseline, status=armed.canary_status
    )
    main = main_side(
        answer_quality=armed.paired.line.answer_quality,
        baseline_quality=armed.main_baseline_quality,
        baseline_runs=armed.main_runs,
        status=armed.main_status,
    )
    band, baseline = armed.canary_status.band, armed.canary_baseline
    fires = canary.verdict is Verdict.WORSE and main.verdict is not Verdict.WORSE
    return Decided(
        state=DecidedState.FIRED if fires else DecidedState.QUIET,
        adopted_at=band.adopted_at,
        baseline_corpus_ref=baseline.baseline_corpus_ref,
        scalar=armed.reading.scalar,
        baseline=baseline.scalar,
        baseline_runs=baseline.baseline_runs,
        spread=band.spread,
        alarm_multiple=band.multiples.alarm,
        verdict=canary.verdict,
        standard_errors=standard_errors(canary.comparison),
        main=MainSide(
            generation=armed.paired.generation,
            answer_quality=armed.paired.line.answer_quality,
            baseline=armed.main_baseline_quality,
            baseline_runs=armed.main_runs,
            spread=_spread_of(main.comparison),
            multiples=armed.main_status.band.multiples,
            verdict=main.verdict,
            standard_errors=standard_errors(main.comparison),
            word=word_of(main.verdict),
        ),
    )


def _spread_of(comparison: Comparison) -> float:
    """The band's spread as the comparison used it, in the units of what it compared."""
    if comparison.sigma is None:
        raise ValueError("the comparison of a look decided under a band has a spread")
    return comparison.sigma


def _main_baseline_quality(stored: StoredFacts) -> float | None:
    """The main baseline's answer quality derived from stored records, or None."""
    state = stored.main_state
    if state is None:
        return None
    source = BaselineSource(
        scalar=state.baseline_scalar,
        corpus_ref=state.baseline_corpus_ref,
        harness_version=state.baseline_harness_version,
        measurements=state.baseline_measurements,
    )
    return baseline_answer_quality(source, lines=stored.lines, repeats=stored.repeats)


# ---------------------------------------------------------------------------
# The loss a look could have seen
# ---------------------------------------------------------------------------


def loss_figures(
    status: CanaryBandStatus, baseline: CanaryBaseline | None, *, size: int
) -> LossFigures | None:
    """The fall the alarm detects with probability 0.8, from the band's spread and from its
    upper bound, in score and in questions (times the canary's ``size``); None unless the
    canary's band and baseline are in use.

    (alarm multiple + 0.8416) x spread x sqrt(1 + 1 / baseline runs): the margin of the
    alarm's comparison plus the quantile of the power, in standard errors.
    """
    if not isinstance(status, CanaryInUse) or baseline is None:
        return None
    band = status.band
    reach = (band.multiples.alarm + _POWER_Z) * math.sqrt(1 + 1 / baseline.baseline_runs)
    central, upper = reach * band.spread, reach * band.spread_upper
    return LossFigures(
        detectable_loss=central,
        detectable_loss_questions=central * size,
        detectable_loss_upper=upper,
        detectable_loss_upper_questions=upper * size,
    )


# ---------------------------------------------------------------------------
# The topic's alarm on read
# ---------------------------------------------------------------------------


AlarmReason = LookReason | OnReadReason

#: What the main set's answers did when the canary fell: a fall of both never fires.
FiredWord = Literal[MainWord.ROSE, MainWord.HELD]


def _require_looks(rests_on: tuple[str, ...]) -> None:
    if not rests_on:
        raise ValueError("rests_on must name at least one reading")


@dataclass(frozen=True)
class AlarmNone:
    """The topic has no canary."""


@dataclass(frozen=True)
class AlarmUnarmed:
    """The alarm cannot be decided, for the first reason that holds."""

    reason: AlarmReason


@dataclass(frozen=True, kw_only=True)
class AlarmQuiet:
    """The looks decided under the band in use, at the highest main generation, found no fall."""

    rests_on: tuple[str, ...]
    generation: int

    def __post_init__(self) -> None:
        _require_looks(self.rests_on)


@dataclass(frozen=True, kw_only=True)
class AlarmFired:
    """The canary fell beyond its noise while the main set's answers rose or held.

    ``word`` and ``standard_errors`` are those of the newest fired look it rests on.
    """

    rests_on: tuple[str, ...]
    generation: int
    word: FiredWord
    standard_errors: float

    def __post_init__(self) -> None:
        _require_looks(self.rests_on)
        if self.word not in (MainWord.ROSE, MainWord.HELD):
            raise ValueError("a firing's word must be rose or held")


TopicAlarm = AlarmNone | AlarmUnarmed | AlarmQuiet | AlarmFired


@dataclass(frozen=True)
class NoCanary:
    """The topic's canary folder holds neither frozen file."""


@dataclass(frozen=True)
class UnloadableCanary:
    """The canary's files are there and cannot be loaded."""


@dataclass(frozen=True, kw_only=True)
class FrozenCanary:
    """A loadable canary: what is stored, and every reading its topic holds.

    ``readings`` is whatever the caller read, of any set and band: this module keeps the
    scored ones of the set in force decided under the band now in use.
    """

    stored: StoredFacts
    readings: tuple[CanaryReading, ...]


TopicInputs = NoCanary | UnloadableCanary | FrozenCanary


def alarm_on_read(inputs: TopicInputs) -> TopicAlarm:
    """The topic's alarm from values the caller read, in the order the look walks its reasons, with the two a read adds.

    None; unarmed when the canary cannot be loaded; unarmed when the band is not in use;
    fired when a look decided at the highest generation recorded it; else unarmed for the
    first reason that depends on no reading and holds now; else unarmed for the reason the
    newest look recorded; else quiet; else unarmed for want of a reading.
    """
    match inputs:
        case NoCanary():
            return AlarmNone()
        case UnloadableCanary():
            return AlarmUnarmed(OnReadReason.CANARY_UNLOADABLE)
        case FrozenCanary():
            return _frozen_alarm(inputs)
        case _:
            assert_never(inputs)


def _frozen_alarm(frozen: FrozenCanary) -> TopicAlarm:
    looks = _looks_under_the_band(frozen)
    firing = _firing(looks)
    if firing is not None:
        return firing
    standing = reasons_independent_of_readings(frozen.stored)
    if standing is not None:
        return AlarmUnarmed(standing)
    return _from_the_looks(looks)


@dataclass(frozen=True)
class _Look:
    """One scored reading's id and the decision it recorded."""

    reading_id: str
    alarm: AlarmDecision


def _looks_under_the_band(frozen: FrozenCanary) -> tuple[_Look, ...]:
    """The scored readings of the set in force decided under the band now in use, in the order
    of their look numbers, oldest first; none when the band is not in use (a stale one is not applied)."""
    status = frozen.stored.canary_status
    if not isinstance(status, CanaryInUse):
        return ()
    band = status.band
    looks = [
        _Look(reading.reading_id, result.alarm)
        for reading in in_look_order(frozen.readings)
        if reading.canary_manifest_sha == band.canary_manifest_sha
        and isinstance(result := reading.result, ScoredReading)
        and result.alarm.adopted_at == band.adopted_at
    ]
    return tuple(looks)


def _at_the_highest_generation(looks: tuple[_Look, ...]) -> list[tuple[str, Decided]]:
    """The looks decided ``quiet`` or ``fired`` that are paired with the highest generation
    among them, oldest first; empty when none was decided."""
    decided = [(look.reading_id, look.alarm) for look in looks if isinstance(look.alarm, Decided)]
    top = max((alarm.main.generation for _, alarm in decided), default=None)
    return [(reading_id, alarm) for reading_id, alarm in decided if alarm.main.generation == top]


def _firing(looks: tuple[_Look, ...]) -> AlarmFired | None:
    fired = [
        (reading_id, alarm)
        for reading_id, alarm in _at_the_highest_generation(looks)
        if alarm.state is DecidedState.FIRED
    ]
    if not fired:
        return None
    newest = fired[-1][1]
    return AlarmFired(
        rests_on=tuple(reading_id for reading_id, _ in fired),
        generation=newest.main.generation,
        word=_fired_word(newest.main.word),
        standard_errors=newest.standard_errors,
    )


def _fired_word(word: MainWord) -> FiredWord:
    match word:
        case MainWord.ROSE | MainWord.HELD:
            return word
        case MainWord.FELL:
            raise ValueError("a fired look records a main word of rose or held")
        case _:
            assert_never(word)


def _from_the_looks(looks: tuple[_Look, ...]) -> AlarmUnarmed | AlarmQuiet:
    """What the looks say when none fired and no reason that depends on no reading holds."""
    if not looks:
        return AlarmUnarmed(OnReadReason.NO_READING)
    newest = looks[-1].alarm
    if isinstance(newest, Unarmed):
        return AlarmUnarmed(newest.reason)
    decided = _at_the_highest_generation(looks)
    return AlarmQuiet(
        rests_on=tuple(reading_id for reading_id, _ in decided),
        generation=decided[0][1].main.generation,
    )
