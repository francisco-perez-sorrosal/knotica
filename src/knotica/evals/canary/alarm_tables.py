"""The canary's adoption as a person reads it: the closed values it ends in, and their lines.

What putting the canary's band into use (or taking it out) prints, on standard error alone:
the band and the baseline put into use, the conservative loss with what it is computed from,
and where the alarm stands now. :func:`adoption_result` builds the value from the state the
act stored and the topic's alarm on read; :func:`adoption_printed` lays it out, and
:mod:`knotica.evals.canary.output` calls that and nothing else here.

Every field is a number, a closed word, a commit or a :data:`Sentence`: the one kind of text
a value may hold, built only by :mod:`knotica.core.canary_words` from closed values (the
alarm's) or by the adoption's own refusals, which name counts, field names, commits and the
ids the person typed. An error that is not the adoption's own has no way in: it is not kept.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, NewType, Self, assert_never, get_args

from knotica.core.band import CanaryState, canary_band_status
from knotica.core.canary_alarm import loss_figures
from knotica.core.canary_words import (
    COMMIT_DIGITS,
    UNARMED_REASONS,
    UnarmedReason,
    fired_standing,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.adopt_band import BaselineFrom
from knotica.core.operations.adopt_canary_band import AdoptionRefused
from knotica.evals.canary.refusals import LocalPath, TopicName, VaultName
from knotica.evals.canary.seal import CommitSha

#: A sentence of the alarm's, or one of the adoption's refusals: text built from closed values.
Sentence = NewType("Sentence", str)

#: The id of a reading a firing rests on: a time and eight hex digits, checked by the words module.
ReadingId = NewType("ReadingId", str)

#: Where the alarm stands: no canary, or one of its three states.
AlarmState = Literal["none", "unarmed", "quiet", "fired"]
_STATES: tuple[AlarmState, ...] = get_args(AlarmState)

#: The canary object of ``metrics_read`` (without its readings), carried as the one report
#: builder made it: numbers, closed words and the words module's sentences.
CanaryObject = NewType("CanaryObject", dict[str, object])

#: How the writer's refusal of a principal that is not a person begins: what tells it from an
#: error that carries text of something else (a store's, a record's).
_WRITERS_REFUSAL = "band-adopt is an instrument commit"

_LABEL_WIDTH = 11
_NO_CANARY = "none: the topic has no frozen canary"
_ENDS = (
    "the alarm for this band: it reads unarmed, a firing that stood ends with it, and the "
    "looks taken under the band no longer decide the alarm (they stay counted among this "
    "set's looks)"
)
#: The alarm's words start with the state's own name, which the line has said already.
_STATE_PREFIX = "{}: "


# --- Values ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class AlarmNow:
    """Where the topic's alarm stands on read, parsed once from the report's object."""

    state: AlarmState
    reason: UnarmedReason | None
    message: Sentence | None
    rests_on: tuple[ReadingId, ...] = ()
    generation: int | None = None
    fix: Sentence | None = None

    def __post_init__(self) -> None:
        if (self.reason is not None) != (self.state == "unarmed"):
            raise ValueError("an unarmed alarm names its reason, and no other state does")
        if (self.message is None) != (self.state == "none"):
            raise ValueError("every state of the alarm but none carries its sentence")
        if self.state != "fired":
            if self.rests_on or self.generation is not None or self.fix is not None:
                raise ValueError("only a fired alarm names the readings it rests on and its fix")
            return
        if self.generation is None or self.fix is None:
            raise ValueError("a fired alarm names the generation it rests on and its fix")
        fired_standing(self.rests_on, self.generation)

    @property
    def standing(self) -> Sentence:
        """What a look that leaves this fired alarm says of it: where it rests, and that it stands."""
        if self.generation is None:
            raise ValueError("only a fired alarm stands on readings")
        return Sentence(fired_standing(self.rests_on, self.generation))

    @classmethod
    def of(cls, report: Mapping[str, object]) -> Self:
        """The alarm a report's object states; an object that is not one of its shapes is refused."""
        state, reason, message = report.get("state"), report.get("reason"), report.get("message")
        if state not in _STATES:
            raise ValueError("the alarm's state is not one of the closed set")
        if reason is not None and reason not in UNARMED_REASONS:
            raise ValueError("the alarm's reason is not one of the closed set")
        if message is not None and not isinstance(message, str):
            raise ValueError("the alarm's sentence is text")
        fix, rests_on = report.get("fix"), report.get("rests_on")
        if state == "fired":
            return cls(
                state=state,
                reason=reason,
                message=None if message is None else Sentence(message),
                rests_on=_reading_ids(rests_on),
                generation=_whole_number(report.get("generation")),
                fix=None if not isinstance(fix, str) else Sentence(fix),
            )
        return cls(
            state=state,
            reason=reason,
            message=None if message is None else Sentence(message),
        )


def _reading_ids(value: object) -> tuple[ReadingId, ...]:
    if not isinstance(value, list) or not all(isinstance(each, str) for each in value):
        raise ValueError("a fired alarm rests on a list of readings")
    return tuple(ReadingId(each) for each in value)


def _whole_number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("a fired alarm rests at a whole main generation")
    return value


@dataclass(frozen=True, kw_only=True)
class LookStanding:
    """Where the topic's alarm and canary stand after a look's record, as the report builder says."""

    alarm_now: AlarmNow
    canary: CanaryObject

    @classmethod
    def of(cls, report: Mapping[str, object]) -> Self:
        """The standing a ``metrics_read`` canary object states, its readings left out."""
        alarm = report.get("alarm")
        if not isinstance(alarm, Mapping):
            raise ValueError("a canary object carries its alarm")
        kept = {key: value for key, value in report.items() if key != "readings"}
        return cls(alarm_now=AlarmNow.of(alarm), canary=CanaryObject(kept))


#: How the vault was chosen: ``--vault`` named it, or the configuration's default stood.
VaultChoice = Literal["default", "flag"]


@dataclass(frozen=True, kw_only=True)
class VaultRef:
    """The vault an act reads and writes, and how it was chosen, so a person is told which."""

    name: VaultName
    path: LocalPath
    chosen_by: VaultChoice

    @property
    def chosen_words(self) -> str:
        """How the vault was chosen, in the words every line that names it ends in."""
        if self.chosen_by == "flag":
            return "named by --vault"
        return "the configuration's default; --vault names another"


@dataclass(frozen=True, kw_only=True)
class AdoptedBand:
    """The band put into use: its spread and upper bound in scalar, and what they rest on."""

    spread: float
    spread_upper: float
    repeats: int
    questions: int


@dataclass(frozen=True, kw_only=True)
class AdoptedBaseline:
    """The baseline an adoption set: the mean of its repeats, at the commit they were taken at."""

    scalar: float
    repeats: int
    commit: CommitSha


@dataclass(frozen=True, kw_only=True)
class AdoptedMultiples:
    better: float
    worse: float
    alarm: float


@dataclass(frozen=True, kw_only=True)
class AdoptedLoss:
    """The conservative detectable loss, at the band's upper bound, in scalar and in questions."""

    upper: float
    upper_questions: float
    baseline_runs: int


@dataclass(frozen=True, kw_only=True)
class AdoptionDone:
    """A band put into use; ``baseline`` is there only when the act set it."""

    topic: TopicName
    band: AdoptedBand
    baseline: AdoptedBaseline | None
    multiples: AdoptedMultiples
    loss: AdoptedLoss | None
    alarm: AlarmNow
    vault: LocalPath | None = None


@dataclass(frozen=True, kw_only=True)
class AdoptionOff:
    """A band taken out of use; its baseline is kept."""

    topic: TopicName
    alarm: AlarmNow
    vault: LocalPath | None = None


@dataclass(frozen=True, kw_only=True)
class AdoptionRefusal:
    """A refusal of the adoption's own, in the main adoption's grammar; ``denied`` is the writer's."""

    message: Sentence
    fix: Sentence
    denied: bool


AdoptionOutput = AdoptionDone | AdoptionOff | AdoptionRefusal
ADOPTION_VALUES = (AdoptionDone, AdoptionOff, AdoptionRefusal)


# --- Building them -------------------------------------------------------------------------


def adoption_result(
    state: CanaryState,
    baseline_from: BaselineFrom,
    alarm: AlarmNow,
    vault: LocalPath | None = None,
) -> AdoptionDone | AdoptionOff:
    """What the act stored, as a person is told: a band in use, or none (taken out of use)."""
    topic, band = TopicName(state.topic), state.band
    if band is None:
        return AdoptionOff(topic=topic, alarm=alarm, vault=vault)
    multiples = band.multiples
    return AdoptionDone(
        topic=topic,
        band=AdoptedBand(
            spread=band.spread,
            spread_upper=band.spread_upper,
            repeats=band.repeats,
            questions=band.questions,
        ),
        baseline=_set_baseline(state) if baseline_from == "mean" else None,
        multiples=AdoptedMultiples(
            better=multiples.better, worse=multiples.worse, alarm=multiples.alarm
        ),
        loss=_loss(state),
        alarm=alarm,
        vault=vault,
    )


def _set_baseline(state: CanaryState) -> AdoptedBaseline | None:
    baseline = state.baseline
    if baseline is None:
        return None
    return AdoptedBaseline(
        scalar=baseline.scalar,
        repeats=baseline.baseline_runs,
        commit=CommitSha(baseline.baseline_corpus_ref.removeprefix("git:")),
    )


def _loss(state: CanaryState) -> AdoptedLoss | None:
    band, baseline = state.band, state.baseline
    if band is None or baseline is None:
        return None
    status = canary_band_status(state, canary_manifest_sha=band.canary_manifest_sha)
    figures = loss_figures(status, baseline, size=band.questions)
    if figures is None:
        return None
    return AdoptedLoss(
        upper=figures.detectable_loss_upper,
        upper_questions=figures.detectable_loss_upper_questions,
        baseline_runs=baseline.baseline_runs,
    )


def adoption_refusal(error: KnoticaError) -> AdoptionRefusal | None:
    """The adoption's own refusal as a value, or ``None`` for an error that is anything else.

    Only the adoption's own refusal and the writer's refusal of a principal that is not a person
    are kept; any other error may hold text of a store or a record, which no output may.
    """
    own = isinstance(error, AdoptionRefused)
    denied = error.code is ErrorCode.ACCESS_DENIED and error.message.startswith(_WRITERS_REFUSAL)
    if not (own or denied):
        return None
    return AdoptionRefusal(message=Sentence(error.message), fix=Sentence(error.fix), denied=denied)


# --- Their lines ---------------------------------------------------------------------------


def adoption_printed(value: AdoptionOutput) -> str:
    """Everything an adoption prints, as the interface design lays it out; all of it for standard error."""
    match value:
        case AdoptionDone():
            lines = _done_lines(value)
        case AdoptionOff():
            lines = [
                f"knotica loop: canary band for topic={value.topic} taken out of use; "
                f"its baseline is kept{_in_vault(value.vault)}",
                _row("ends", _ENDS),
                _alarm_row(value.alarm),
            ]
        case AdoptionRefusal():
            return f"knotica loop: {value.message} {value.fix}"
        case _:
            assert_never(value)
    return "\n".join(lines)


def _done_lines(done: AdoptionDone) -> list[str]:
    band, multiples = done.band, done.multiples
    lines = [
        f"knotica loop: canary band for topic={done.topic} put into use{_in_vault(done.vault)}",
        _row(
            "band",
            f"± {band.spread:.4f}  over {band.repeats} kept repeats of "
            f"{_questions(band.questions)} (upper bound {band.spread_upper:.4f})",
        ),
    ]
    if done.baseline is not None:
        baseline = done.baseline
        commit = f"git:{baseline.commit[:COMMIT_DIGITS]}"
        lines.append(
            _row(
                "baseline",
                f"{baseline.scalar:.4f}, mean of {baseline.repeats} repeats, at {commit}",
            )
        )
    lines.append(
        _row(
            "multiples",
            f"better {multiples.better:g} · worse {multiples.worse:g} · alarm {multiples.alarm:g}",
        )
    )
    if done.loss is not None:
        loss = done.loss
        lines.append(
            _row(
                "loss",
                f"{loss.upper:.4f}, about {loss.upper_questions:.1f} questions: the fall the "
                f"alarm catches 4 times in 5 (alarm multiple {multiples.alarm:g}, band upper "
                f"bound {band.spread_upper:.4f}, one look against a baseline of "
                f"{loss.baseline_runs} runs)",
            )
        )
    return [*lines, _alarm_row(done.alarm)]


def alarm_words(alarm: AlarmNow) -> str:
    """Where the alarm stands, as the value of an ``alarm`` row: its state, its reason, its sentence."""
    if alarm.message is None:
        return _NO_CANARY
    if alarm.state == "fired":
        return alarm.standing
    head = alarm.state if alarm.reason is None else f"{alarm.state} ({alarm.reason})"
    sentence = alarm.message.removeprefix(_STATE_PREFIX.format(alarm.state.capitalize()))
    return f"{head}: {sentence}"


def _in_vault(vault: LocalPath | None) -> str:
    """Which vault the act changed: its command takes ``--vault``, and the default is the configuration's."""
    return "" if vault is None else f"  (vault {vault})"


def _alarm_row(alarm: AlarmNow) -> str:
    return _row("alarm", alarm_words(alarm))


def _row(label: str, value: str) -> str:
    return f"  {label:<{_LABEL_WIDTH}}{value}"


def _questions(count: int) -> str:
    return f"{count} question" if count == 1 else f"{count} questions"
