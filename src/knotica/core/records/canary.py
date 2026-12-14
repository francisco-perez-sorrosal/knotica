"""A canary reading -- one immutable record of one look at the frozen canary.

The file lives at ``<topic>/.knotica/canary/readings/<reading_id>.json`` and is written
once, never rewritten: the alarm's decision taken at the look is part of the record, and
no type here offers a way to change it. Nothing in a reading or in a measurement
(:mod:`knotica.core.records.canary_measurement`) can hold a question, an answer, a quote
or a page's text: every field is a number, a closed word, or a short word of a closed
grammar (a digest, an id, a commit reference, a model name) that a sentence cannot satisfy,
and no refusal echoes the value it refused.

A record is parsed once, at the boundary, into a value whose invariants hold from then
on. Unknown extra fields are tolerated and dropped on ingress; evolution is additive-only.
The wire form is flat, with nulls where a look was not scored; the interior form is a sum,
so "scored exactly when the scalar is there" is a type and not a check.
"""

import dataclasses
import json
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from statistics import fmean
from typing import Any, assert_never, get_args

from knotica.core.band import Multiples
from knotica.core.comparison import Verdict
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.records.fields import (
    RecordParseError,
    _load_json_object,
    _required_field,
    _required_int,
    _required_number,
    _required_object,
    _required_str,
    _validate_schema_version,
)
from knotica.core.records.noise import (
    _ID_TIME_FORMAT,
    _RECORDED_AT_FORMAT,
    _validate_measurement_id,
    new_measurement_id,
)
from knotica.core.vault_layout import CANARY_DIR

__all__ = [
    "CANARY_FOLDER",
    "READINGS_FOLDER",
    "READING_SCHEMA_VERSION",
    "AlarmDecision",
    "CanaryReading",
    "Decided",
    "DecidedState",
    "LookModels",
    "LookOutcome",
    "LookReason",
    "LossFigures",
    "MainSide",
    "MainWord",
    "ModelTokens",
    "OnReadReason",
    "QuestionScore",
    "RecordPrincipal",
    "ScoredReading",
    "Unarmed",
    "UnscoredReading",
    "in_look_order",
    "new_measurement_id",
    "word_of",
]

#: Current schema_version of the reading record.
READING_SCHEMA_VERSION = 1

_RECORD = "canary reading"
#: What ``datetime.isoformat`` writes for UTC, which every written moment spells as ``Z`` instead.
_UTC_OFFSET = "+00:00"
_MACHINE_DIR = ".knotica"
CANARY_FOLDER = f"{_MACHINE_DIR}/{CANARY_DIR}"
#: Where a topic keeps its readings, relative to the topic's folder.
READINGS_FOLDER = f"{CANARY_FOLDER}/readings"
_UNARMED = "unarmed"
#: Two figures that are the same number computed twice may differ by this much, relatively.
_SAME_NUMBER = 1e-6
_MAX_WORD = 128
_WORD = re.compile(rf"\S{{1,{_MAX_WORD}}}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_CORPUS_REF = re.compile(r"git:(?:[0-9a-f]{40}|[0-9a-f]{64})")
_QUESTION_ID = re.compile(r"canary-[0-9a-f]{16}")
_RESULT_KEYS = ("scalar", "per_question", "paired_generation", "alarm")
_LOSS_KEYS = (
    "detectable_loss",
    "detectable_loss_questions",
    "detectable_loss_upper",
    "detectable_loss_upper_questions",
)


class LookOutcome(StrEnum):
    """How a look ended; only a scored one holds a score."""

    SCORED = "scored"
    CEILING = "ceiling"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class LookReason(StrEnum):
    """Why a look's alarm was not armed, in the order the decision walks them."""

    NO_BAND = "no-band"
    BAND_STALE = "band-stale"
    READING_MISMATCH = "reading-mismatch"
    UNPAIRED = "unpaired"
    MAIN_NO_BASELINE = "main-no-baseline"
    MAIN_BASELINE_MISMATCH = "main-baseline-mismatch"
    MAIN_BASELINE_COMMIT = "main-baseline-commit"
    MAIN_NO_BASELINE_QUALITY = "main-no-baseline-quality"
    MAIN_NO_BAND = "main-no-band"


class OnReadReason(StrEnum):
    """The two reasons only a read of the topic's alarm can give, beside a look's."""

    CANARY_UNLOADABLE = "canary-unloadable"
    NO_READING = "no-reading"


class DecidedState(StrEnum):
    """What a decided look says: the canary fell with the main set's answers up or held, or not."""

    QUIET = "quiet"
    FIRED = "fired"


class MainWord(StrEnum):
    """What the main set's answers did against their baseline, in the alarm's own words."""

    ROSE = "rose"
    HELD = "held"
    FELL = "fell"


def word_of(verdict: Verdict) -> MainWord:
    """The word that speaks of a verdict on the main set's answers (a total map)."""
    match verdict:
        case Verdict.BETTER:
            return MainWord.ROSE
        case Verdict.WITHIN_NOISE:
            return MainWord.HELD
        case Verdict.WORSE:
            return MainWord.FELL
        case _ as unreachable:
            assert_never(unreachable)


# ---------------------------------------------------------------------------
# Validation shared by both canary records: every refusal names the field, never the value
# ---------------------------------------------------------------------------


def _check_form(field: str, value: object, pattern: re.Pattern[str]) -> None:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{field} is not of the form {pattern.pattern}")


def _check_finite(field: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _check_number(
    field: str, value: object, *, high: float | None = None, positive: bool = False
) -> None:
    number = _check_finite(field, value)
    if number < 0 or (positive and number == 0):
        raise ValueError(f"{field} must be {'positive' if positive else 'non-negative'}")
    if high is not None and number > high:
        raise ValueError(f"{field} must not exceed {high}")


def _check_count(field: str, value: object, *, low: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise ValueError(f"{field} must be an integer >= {low}")


def _check_in_utc_zone(field: str, moment: datetime) -> None:
    if moment.utcoffset() is None:
        raise ValueError(f"{field} must carry its time zone")


def _same_number(first: float, second: float) -> bool:
    return math.isclose(first, second, rel_tol=_SAME_NUMBER, abs_tol=_SAME_NUMBER)


# ---------------------------------------------------------------------------
# The values a look is made of
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RecordPrincipal:
    """Who took the look: the kind and the id of the principal, as the trailers name them."""

    kind: PrincipalKind
    id: str

    def __post_init__(self) -> None:
        if self.kind not in get_args(PrincipalKind):
            raise ValueError(f"principal kind must be one of {'|'.join(get_args(PrincipalKind))}")
        try:
            Principal(self.kind, self.id, "cli")
        except ValueError:
            raise ValueError("principal id must be 1-64 letters, digits or . _ @ -") from None

    @classmethod
    def of(cls, principal: Principal) -> "RecordPrincipal":
        return cls(kind=principal.kind, id=principal.id)


@dataclass(frozen=True, kw_only=True)
class LookModels:
    """The two models a look ran on."""

    judge: str
    worker: str

    def __post_init__(self) -> None:
        _check_form("models.judge", self.judge, _WORD)
        _check_form("models.worker", self.worker, _WORD)


@dataclass(frozen=True, kw_only=True)
class ModelTokens:
    """The tokens one model was billed for."""

    model: str
    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        _check_form("tokens.model", self.model, _WORD)
        _check_count("tokens.input_tokens", self.input_tokens, low=0)
        _check_count("tokens.output_tokens", self.output_tokens, low=0)


@dataclass(frozen=True, kw_only=True)
class QuestionScore:
    """One question's id and its three scores -- nothing else of it is ever kept."""

    id: str
    qa_accuracy: float
    citation_validity: float
    quality: float

    def __post_init__(self) -> None:
        _check_form("per_question.id", self.id, _QUESTION_ID)
        for field in ("qa_accuracy", "citation_validity", "quality"):
            _check_number(field, getattr(self, field), high=1.0)


@dataclass(frozen=True, kw_only=True)
class LossFigures:
    """The loss the look could have seen, central and conservative, in score and in questions."""

    detectable_loss: float
    detectable_loss_questions: float
    detectable_loss_upper: float
    detectable_loss_upper_questions: float

    def __post_init__(self) -> None:
        for field in _LOSS_KEYS:
            _check_number(field, getattr(self, field))
        if self.detectable_loss_upper < self.detectable_loss:
            raise ValueError("detectable_loss_upper must not be below detectable_loss")


@dataclass(frozen=True, kw_only=True)
class MainSide:
    """What the main set's answers did, against the stored baseline, at the look."""

    generation: int
    answer_quality: float
    baseline: float
    baseline_runs: int
    spread: float
    multiples: Multiples
    verdict: Verdict
    standard_errors: float
    word: MainWord

    def __post_init__(self) -> None:
        _check_count("main.generation", self.generation, low=0)
        _check_number("main.answer_quality", self.answer_quality, high=1.0)
        _check_number("main.baseline", self.baseline, high=1.0)
        _check_count("main.baseline_runs", self.baseline_runs, low=1)
        _check_number("main.spread", self.spread, positive=True)
        _check_finite("main.standard_errors", self.standard_errors)
        if self.word is not word_of(self.verdict):
            raise ValueError("main.word must be the word of main.verdict")


@dataclass(frozen=True, kw_only=True)
class Unarmed:
    """The alarm could not be decided at this look, for the first reason that held."""

    reason: LookReason
    adopted_at: datetime | None

    def __post_init__(self) -> None:
        if self.adopted_at is not None:
            _check_in_utc_zone("alarm.adopted_at", self.adopted_at)


@dataclass(frozen=True, kw_only=True)
class Decided:
    """The alarm decided at this look, with every input it used."""

    state: DecidedState
    adopted_at: datetime
    baseline_corpus_ref: str
    scalar: float
    baseline: float
    baseline_runs: int
    spread: float
    alarm_multiple: float
    verdict: Verdict
    standard_errors: float
    main: MainSide

    def __post_init__(self) -> None:
        _check_in_utc_zone("alarm.adopted_at", self.adopted_at)
        _check_form("alarm.baseline_corpus_ref", self.baseline_corpus_ref, _CORPUS_REF)
        _check_number("alarm.scalar", self.scalar, high=1.0)
        _check_number("alarm.baseline", self.baseline, high=1.0)
        _check_count("alarm.baseline_runs", self.baseline_runs, low=1)
        _check_number("alarm.spread", self.spread, positive=True)
        _check_number("alarm.alarm_multiple", self.alarm_multiple, positive=True)
        _check_finite("alarm.standard_errors", self.standard_errors)
        if self.state is DecidedState.FIRED and self.main.word is MainWord.FELL:
            raise ValueError("a fired alarm's main.word must be rose or held")


AlarmDecision = Unarmed | Decided


@dataclass(frozen=True, kw_only=True)
class ScoredReading:
    """A look that scored: the scalar, each question's scores, the pairing, the decision, the loss."""

    scalar: float
    per_question: tuple[QuestionScore, ...]
    paired_generation: int | None
    alarm: AlarmDecision
    loss: LossFigures | None

    def __post_init__(self) -> None:
        _check_number("scalar", self.scalar, high=1.0)
        if not self.per_question:
            raise ValueError("per_question must hold at least one question")
        ids = [row.id for row in self.per_question]
        if len(set(ids)) != len(ids):
            raise ValueError("per_question must not name a question twice")
        if not _same_number(self.scalar, fmean(row.quality for row in self.per_question)):
            raise ValueError("scalar must be the mean quality of per_question")
        if self.paired_generation is not None:
            _check_count("paired_generation", self.paired_generation, low=0)
        if isinstance(self.alarm, Decided) and self.loss is None:
            raise ValueError("a decided alarm needs the loss figures")


@dataclass(frozen=True, kw_only=True)
class UnscoredReading:
    """A look that did not score: it holds its outcome and no score of any kind."""

    outcome: LookOutcome

    def __post_init__(self) -> None:
        if self.outcome is LookOutcome.SCORED:
            raise ValueError("an unscored reading cannot have the outcome scored")


def _check_tokens(tokens: tuple[ModelTokens, ...]) -> None:
    models = [entry.model for entry in tokens]
    if models != sorted(set(models)):
        raise ValueError("tokens must name each model once, in order")


def _check_look_fields(  # noqa: PLR0913 -- the fields both canary records hold
    *,
    schema_version: int,
    record_id: str,
    topic: str,
    corpus_ref: str,
    harness_version: str,
    judge_samples: int,
    tokens: tuple[ModelTokens, ...],
    cost_usd: float,
    canary_manifest_sha: str,
    questions: int,
) -> None:
    _validate_schema_version(schema_version)
    try:
        _validate_measurement_id(record_id)
    except ValueError:
        raise ValueError(
            "the record id must follow the measurement_id grammar '<yyyymmddThhmmssZ>-<8 hex>'"
        ) from None
    _check_form("topic", topic, _WORD)
    _check_form("corpus_ref", corpus_ref, _CORPUS_REF)
    _check_form("harness_version", harness_version, _WORD)
    _check_count("judge_samples", judge_samples, low=1)
    _check_tokens(tokens)
    _check_number("cost_usd", cost_usd)
    _check_form("canary_manifest_sha", canary_manifest_sha, _DIGEST)
    _check_count("questions", questions, low=1)


def _recorded_at(record_id: str) -> str:
    stamp = record_id.split("-", 1)[0]
    return datetime.strptime(stamp, _ID_TIME_FORMAT).strftime(_RECORDED_AT_FORMAT)


@dataclass(frozen=True, kw_only=True)
class CanaryReading:
    """The record of one canary evaluation that made at least one request.

    Invariants, enforced at construction (so also by every parse): a scored look holds one
    row for each of the canary's questions and a scalar that is their mean quality, the loss
    figures in questions are the figures in score times the canary's size, and a look that
    did not score holds no score.
    """

    schema_version: int = READING_SCHEMA_VERSION
    reading_id: str
    topic: str
    principal: RecordPrincipal
    corpus_ref: str
    harness_version: str
    judge_samples: int
    models: LookModels
    tokens: tuple[ModelTokens, ...]
    cost_usd: float
    canary_manifest_sha: str
    questions: int
    look: int
    result: ScoredReading | UnscoredReading

    def __post_init__(self) -> None:
        _check_look_fields(
            schema_version=self.schema_version,
            record_id=self.reading_id,
            topic=self.topic,
            corpus_ref=self.corpus_ref,
            harness_version=self.harness_version,
            judge_samples=self.judge_samples,
            tokens=self.tokens,
            cost_usd=self.cost_usd,
            canary_manifest_sha=self.canary_manifest_sha,
            questions=self.questions,
        )
        _check_count("look", self.look, low=1)
        if isinstance(self.result, ScoredReading):
            self._check_scored(self.result)

    def _check_scored(self, result: ScoredReading) -> None:
        if len(result.per_question) != self.questions:
            raise ValueError(f"questions must count the {len(result.per_question)} scored")
        loss = result.loss
        if loss is None:
            return
        for central, in_questions in (
            (loss.detectable_loss, loss.detectable_loss_questions),
            (loss.detectable_loss_upper, loss.detectable_loss_upper_questions),
        ):
            if not _same_number(central * self.questions, in_questions):
                raise ValueError("a loss in questions must be the loss times questions")

    @property
    def outcome(self) -> LookOutcome:
        return LookOutcome.SCORED if isinstance(self.result, ScoredReading) else self.result.outcome

    @property
    def record_path(self) -> str:
        """Where the record lives, relative to the vault root."""
        return f"{self.topic}/{READINGS_FOLDER}/{self.reading_id}.json"

    @property
    def recorded_at(self) -> str:
        """The instant the look was recorded, as ISO 8601 UTC, read from its id."""
        return _recorded_at(self.reading_id)

    def to_json(self) -> str:
        """Serialize to one JSON object (no trailing newline), flat, with nulls where unscored."""
        return json.dumps(
            {
                **_common_wire(self, "reading_id"),
                "recorded_at": self.recorded_at,
                "outcome": self.outcome.value,
                "look": self.look,
                **_result_wire(self.result),
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "CanaryReading":
        """Parse one record; a violated invariant is a :class:`RecordParseError`."""
        data = _load_json_object(text, record=_RECORD)
        return _guard(_RECORD, lambda: cls._parse(data))

    @classmethod
    def _parse(cls, data: Mapping[str, object]) -> "CanaryReading":
        recorded_at = _required_str(data, "recorded_at", record=_RECORD)
        outcome = _closed(LookOutcome, data, "outcome", record=_RECORD)
        record = cls(
            **_parse_common(data, "reading_id", record=_RECORD),
            look=_required_int(data, "look", record=_RECORD),
            result=_parse_result(data, outcome),
        )
        if recorded_at != record.recorded_at:
            raise RecordParseError(f"{_RECORD} record field 'recorded_at' disagrees with its id")
        return record


def in_look_order(readings: Iterable[CanaryReading]) -> tuple[CanaryReading, ...]:
    """The readings of one canary set, oldest first: by look number, which the writer assigns
    inside the vault's lock, and never by the id or the time (two looks recorded in one second
    are ordered by a random suffix there, and an id is drawn before the lock is held)."""
    return tuple(sorted(readings, key=lambda reading: reading.look))


# ---------------------------------------------------------------------------
# Wire form: one place that turns the values into JSON, and one that turns JSON into values
# ---------------------------------------------------------------------------


def _written_moment(moment: datetime) -> str:
    """A moment in its one written form, the band's and every report's: UTC with a ``Z``."""
    return moment.astimezone(UTC).isoformat().replace(_UTC_OFFSET, "Z")


def _wire(value: object) -> object:
    match value:
        case StrEnum():
            return value.value
        case datetime():
            return _written_moment(value)
        case Multiples():
            return value.model_dump()
        case tuple():
            return [_wire(item) for item in value]
        case _ if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {f.name: _wire(getattr(value, f.name)) for f in dataclasses.fields(value)}
        case _:
            return value


def _tokens_wire(tokens: tuple[ModelTokens, ...]) -> dict[str, dict[str, int]]:
    return {
        entry.model: {"input_tokens": entry.input_tokens, "output_tokens": entry.output_tokens}
        for entry in tokens
    }


def _common_wire(record: Any, id_key: str) -> dict[str, object]:
    """The fields a reading and a measurement share, in the order a reader looks for them."""
    return {
        "schema_version": record.schema_version,
        id_key: getattr(record, id_key),
        "topic": record.topic,
        "principal": _wire(record.principal),
        "corpus_ref": record.corpus_ref,
        "harness_version": record.harness_version,
        "judge_samples": record.judge_samples,
        "models": _wire(record.models),
        "tokens": _tokens_wire(record.tokens),
        "cost_usd": record.cost_usd,
        "canary_manifest_sha": record.canary_manifest_sha,
        "questions": record.questions,
    }


def alarm_wire(alarm: AlarmDecision) -> object:
    if isinstance(alarm, Unarmed):
        return {"state": _UNARMED, **_wire(alarm)}  # type: ignore[dict-item]
    return _wire(alarm)


def _result_wire(result: ScoredReading | UnscoredReading) -> dict[str, object]:
    if isinstance(result, UnscoredReading):
        return dict.fromkeys((*_RESULT_KEYS, *_LOSS_KEYS))
    loss = _wire(result.loss) if result.loss is not None else dict.fromkeys(_LOSS_KEYS)
    return {
        "scalar": result.scalar,
        "per_question": _wire(result.per_question),
        "paired_generation": result.paired_generation,
        "alarm": alarm_wire(result.alarm),
        **loss,  # type: ignore[dict-item]
    }


def _guard[T](record: str, build: Callable[[], T]) -> T:
    try:
        return build()
    except RecordParseError:
        raise
    except ValueError as error:
        raise RecordParseError(f"{record} record is invalid: {error}") from error


def _closed[E: StrEnum](kind: type[E], data: Mapping[str, object], key: str, *, record: str) -> E:
    value = _required_str(data, key, record=record)
    try:
        return kind(value)
    except ValueError:
        allowed = "|".join(member.value for member in kind)
        raise RecordParseError(f"{record} record field {key!r} must be {allowed}") from None


def _objects(data: Mapping[str, object], key: str, *, record: str) -> list[Mapping[str, object]]:
    value = _required_field(data, key, record=record)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise RecordParseError(f"{record} record field {key!r} must be an array of objects")
    return value


def _nullable_int(data: Mapping[str, object], key: str, *, record: str) -> int | None:
    if _required_field(data, key, record=record) is None:
        return None
    return _required_int(data, key, record=record)


def _nullable_number(data: Mapping[str, object], key: str, *, record: str) -> float | None:
    if _required_field(data, key, record=record) is None:
        return None
    return _required_number(data, key, record=record)


def _time(data: Mapping[str, object], key: str, *, record: str) -> datetime:
    try:
        return datetime.fromisoformat(_required_str(data, key, record=record))
    except ValueError:
        raise RecordParseError(f"{record} record field {key!r} must be an ISO 8601 time") from None


def _nullable_time(data: Mapping[str, object], key: str, *, record: str) -> datetime | None:
    if _required_field(data, key, record=record) is None:
        return None
    return _time(data, key, record=record)


def _parse_principal(data: Mapping[str, object], *, record: str) -> RecordPrincipal:
    return RecordPrincipal(
        kind=_required_str(data, "kind", record=record),  # type: ignore[arg-type]
        id=_required_str(data, "id", record=record),
    )


def _parse_tokens(data: Mapping[str, object], *, record: str) -> tuple[ModelTokens, ...]:
    return tuple(
        ModelTokens(
            model=model,
            input_tokens=_required_int(counts, "input_tokens", record=record),
            output_tokens=_required_int(counts, "output_tokens", record=record),
        )
        for model, counts in (
            (model, _required_object(data, model, record=record)) for model in data
        )
    )


def _parse_common(data: Mapping[str, object], id_key: str, *, record: str) -> dict[str, Any]:
    models = _required_object(data, "models", record=record)
    return {
        "schema_version": _required_int(data, "schema_version", record=record),
        id_key: _required_str(data, id_key, record=record),
        "topic": _required_str(data, "topic", record=record),
        "principal": _parse_principal(
            _required_object(data, "principal", record=record), record=record
        ),
        "corpus_ref": _required_str(data, "corpus_ref", record=record),
        "harness_version": _required_str(data, "harness_version", record=record),
        "judge_samples": _required_int(data, "judge_samples", record=record),
        "models": LookModels(
            judge=_required_str(models, "judge", record=record),
            worker=_required_str(models, "worker", record=record),
        ),
        "tokens": _parse_tokens(_required_object(data, "tokens", record=record), record=record),
        "cost_usd": _required_number(data, "cost_usd", record=record),
        "canary_manifest_sha": _required_str(data, "canary_manifest_sha", record=record),
        "questions": _required_int(data, "questions", record=record),
    }


def _parse_result(
    data: Mapping[str, object], outcome: LookOutcome
) -> ScoredReading | UnscoredReading:
    if outcome is not LookOutcome.SCORED:
        for key in (*_RESULT_KEYS, *_LOSS_KEYS):
            if _required_field(data, key, record=_RECORD) is not None:
                raise RecordParseError(f"{_RECORD} record field {key!r} must be null unless scored")
        return UnscoredReading(outcome=outcome)
    return ScoredReading(
        scalar=_required_number(data, "scalar", record=_RECORD),
        per_question=tuple(
            _parse_question(row) for row in _objects(data, "per_question", record=_RECORD)
        ),
        paired_generation=_nullable_int(data, "paired_generation", record=_RECORD),
        alarm=_parse_alarm(_required_object(data, "alarm", record=_RECORD)),
        loss=_parse_loss(data),
    )


def _parse_question(data: Mapping[str, object]) -> QuestionScore:
    return QuestionScore(
        id=_required_str(data, "id", record=_RECORD),
        qa_accuracy=_required_number(data, "qa_accuracy", record=_RECORD),
        citation_validity=_required_number(data, "citation_validity", record=_RECORD),
        quality=_required_number(data, "quality", record=_RECORD),
    )


def _all_null(data: Mapping[str, object], keys: tuple[str, ...], *, record: str) -> bool:
    return all(_required_field(data, key, record=record) is None for key in keys)


def _parse_loss(data: Mapping[str, object]) -> LossFigures | None:
    if _all_null(data, _LOSS_KEYS, record=_RECORD):
        return None
    return LossFigures(**{key: _required_number(data, key, record=_RECORD) for key in _LOSS_KEYS})


def _parse_alarm(data: Mapping[str, object]) -> AlarmDecision:
    adopted_at = _nullable_time(data, "adopted_at", record=_RECORD)
    if _required_str(data, "state", record=_RECORD) == _UNARMED:
        return Unarmed(
            reason=_closed(LookReason, data, "reason", record=_RECORD), adopted_at=adopted_at
        )
    if adopted_at is None:
        raise RecordParseError(
            f"{_RECORD} record field 'adopted_at' must be given by a decided alarm"
        )
    return Decided(
        state=_closed(DecidedState, data, "state", record=_RECORD),
        adopted_at=adopted_at,
        baseline_corpus_ref=_required_str(data, "baseline_corpus_ref", record=_RECORD),
        scalar=_required_number(data, "scalar", record=_RECORD),
        baseline=_required_number(data, "baseline", record=_RECORD),
        baseline_runs=_required_int(data, "baseline_runs", record=_RECORD),
        spread=_required_number(data, "spread", record=_RECORD),
        alarm_multiple=_required_number(data, "alarm_multiple", record=_RECORD),
        verdict=_closed(Verdict, data, "verdict", record=_RECORD),
        standard_errors=_required_number(data, "standard_errors", record=_RECORD),
        main=_parse_main(_required_object(data, "main", record=_RECORD)),
    )


def _parse_main(data: Mapping[str, object]) -> MainSide:
    return MainSide(
        generation=_required_int(data, "generation", record=_RECORD),
        answer_quality=_required_number(data, "answer_quality", record=_RECORD),
        baseline=_required_number(data, "baseline", record=_RECORD),
        baseline_runs=_required_int(data, "baseline_runs", record=_RECORD),
        spread=_required_number(data, "spread", record=_RECORD),
        multiples=Multiples.model_validate(_required_object(data, "multiples", record=_RECORD)),
        verdict=_closed(Verdict, data, "verdict", record=_RECORD),
        standard_errors=_required_number(data, "standard_errors", record=_RECORD),
        word=_closed(MainWord, data, "word", record=_RECORD),
    )
