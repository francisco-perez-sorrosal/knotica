"""A noise measurement -- one immutable record of K cold repeats of a topic's eval.

The file lives at ``<topic>/.knotica/noise/<measurement_id>.json`` and is written
once, never rewritten. It keeps every question's grades and answer text in every
repeat, so each number it reports (the spread, the per-question rates) can be
recomputed from the kept scores; ``core.noise_stats`` produces those numbers when
the record is built, and this module only holds, validates and (de)serializes them.

Unlike the JSONL families, a record is one JSON object per file and is parsed once,
at the boundary, into a value whose invariants hold from then on. Unknown extra
fields are tolerated and dropped on ingress: a record is never re-serialized by a
rewriter, so there is nothing to carry them back out. Evolution is additive-only.
"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from knotica.core.noise_stats import MIN_REPEATS, IndependenceCheck
from knotica.core.records.fields import (
    RecordParseError,
    _load_json_object,
    _required_field,
    _required_int,
    _required_number,
    _required_str,
    _validate_schema_version,
)
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER

__all__ = [
    "NOISE_SCHEMA_VERSION",
    "NoiseMeasurement",
    "NoiseQuestion",
    "NoiseRun",
    "NoiseScore",
    "new_measurement_id",
]

#: Current schema_version of the noise measurement record.
NOISE_SCHEMA_VERSION = 1

_RECORD = "noise measurement"
_ID_TIME_FORMAT = "%Y%m%dT%H%M%SZ"
_ID_RANDOM_BYTES = 4
_MEASUREMENT_ID_RE = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}")
_RECORDED_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def new_measurement_id(clock: Callable[[], datetime], random_bytes: Callable[[int], bytes]) -> str:
    """``<UTC yyyymmddThhmmssZ>-<8 hex>``, from an injected clock and source of randomness."""
    moment = clock()
    if moment.tzinfo is None:
        raise ValueError("the clock must return a timezone-aware time")
    stamp = moment.astimezone(UTC).strftime(_ID_TIME_FORMAT)
    measurement_id = f"{stamp}-{random_bytes(_ID_RANDOM_BYTES).hex()}"
    _validate_measurement_id(measurement_id)
    return measurement_id


@dataclass(frozen=True, kw_only=True)
class NoiseRun:
    """One repeat of the whole eval: the scalar it produced and what it cost."""

    scalar: float
    cost_usd: float


@dataclass(frozen=True, kw_only=True)
class NoiseScore:
    """One question's grades and answer text in one repeat."""

    qa_accuracy: float
    citation_validity: float
    quality: float
    answer: str


@dataclass(frozen=True, kw_only=True)
class NoiseQuestion:
    """One question: its score in every repeat and how it moved over the pairs of repeats."""

    id: str
    scores: tuple[NoiseScore, ...]
    flip_rate: float
    accuracy_flip_rate: float
    citation_flip_rate: float
    answer_change_rate: float
    regrade_flip_rate: float
    variance_share: float | None


@dataclass(frozen=True, kw_only=True)
class NoiseMeasurement:
    """The record of one measurement.

    Invariants, enforced at construction (so also by every parse): the repeats kept
    number between two and the repeats asked, the runs and every question's scores
    number exactly the repeats kept, the questions counted are the questions kept,
    and ``stopped_reason`` is null exactly when every repeat asked was kept.
    """

    schema_version: int = NOISE_SCHEMA_VERSION
    measurement_id: str
    topic: str
    corpus_ref: str
    harness_version: str
    golden_manifest_sha: str
    questions: int
    repeats_asked: int
    repeats: int
    stopped_reason: str | None
    runs: tuple[NoiseRun, ...]
    per_question: tuple[NoiseQuestion, ...]
    mean_scalar: float
    pooled_spread: float
    spread_of_runs: float
    independence_check: IndependenceCheck
    spread: float
    flip_rate: float
    cost_usd: float

    def __post_init__(self) -> None:
        _validate_schema_version(self.schema_version)
        _validate_measurement_id(self.measurement_id)
        self._validate_counts()
        self._validate_stopped_reason()

    def _validate_counts(self) -> None:
        if not MIN_REPEATS <= self.repeats <= self.repeats_asked:
            raise ValueError(
                f"repeats must be between {MIN_REPEATS} and repeats_asked "
                f"({self.repeats_asked}), got {self.repeats}"
            )
        if len(self.runs) != self.repeats:
            raise ValueError(f"runs must hold {self.repeats} repeats, got {len(self.runs)}")
        if self.questions < 1 or len(self.per_question) != self.questions:
            raise ValueError(
                f"questions must count the {len(self.per_question)} kept, got {self.questions}"
            )
        for question in self.per_question:
            if len(question.scores) != self.repeats:
                raise ValueError(
                    f"question {question.id!r} must hold {self.repeats} scores, "
                    f"got {len(question.scores)}"
                )

    def _validate_stopped_reason(self) -> None:
        completed = self.repeats == self.repeats_asked
        if completed and self.stopped_reason is not None:
            raise ValueError("stopped_reason must be null when every repeat asked was kept")
        if not completed and not self.stopped_reason:
            raise ValueError("stopped_reason must name why the run stopped before repeats_asked")

    @property
    def record_path(self) -> str:
        """Where the record lives, relative to the vault root."""
        return f"{self.topic}/{NOISE_RECORDS_FOLDER}/{self.measurement_id}.json"

    @property
    def recorded_at(self) -> str:
        """The instant the measurement was recorded, as ISO 8601 UTC, read from its id."""
        stamp = self.measurement_id.split("-", 1)[0]
        return datetime.strptime(stamp, _ID_TIME_FORMAT).strftime(_RECORDED_AT_FORMAT)

    def summary(self) -> dict[str, object]:
        """The twelve fields a listing of recorded measurements shows."""
        return {
            "measurement_id": self.measurement_id,
            "recorded_at": self.recorded_at,
            "corpus_ref": self.corpus_ref,
            "harness_version": self.harness_version,
            "golden_manifest_sha": self.golden_manifest_sha,
            "questions": self.questions,
            "repeats_asked": self.repeats_asked,
            "repeats": self.repeats,
            "stopped_reason": self.stopped_reason,
            "spread": self.spread,
            "mean_scalar": self.mean_scalar,
            "cost_usd": self.cost_usd,
        }

    def to_json(self) -> str:
        """Serialize to one JSON object (no trailing newline), fields in schema order."""
        return json.dumps(
            {
                "schema_version": self.schema_version,
                "measurement_id": self.measurement_id,
                "topic": self.topic,
                "corpus_ref": self.corpus_ref,
                "harness_version": self.harness_version,
                "golden_manifest_sha": self.golden_manifest_sha,
                "questions": self.questions,
                "repeats_asked": self.repeats_asked,
                "repeats": self.repeats,
                "stopped_reason": self.stopped_reason,
                "runs": [{"scalar": r.scalar, "cost_usd": r.cost_usd} for r in self.runs],
                "per_question": [_question_to_dict(q) for q in self.per_question],
                "mean_scalar": self.mean_scalar,
                "pooled_spread": self.pooled_spread,
                "spread_of_runs": self.spread_of_runs,
                "independence_check": self.independence_check.value,
                "spread": self.spread,
                "flip_rate": self.flip_rate,
                "cost_usd": self.cost_usd,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "NoiseMeasurement":
        """Parse one record; a violated invariant is a :class:`RecordParseError`."""
        data = _load_json_object(text, record=_RECORD)
        try:
            return cls(
                schema_version=_required_int(data, "schema_version", record=_RECORD),
                measurement_id=_required_str(data, "measurement_id", record=_RECORD),
                topic=_required_str(data, "topic", record=_RECORD),
                corpus_ref=_required_str(data, "corpus_ref", record=_RECORD),
                harness_version=_required_str(data, "harness_version", record=_RECORD),
                golden_manifest_sha=_required_str(data, "golden_manifest_sha", record=_RECORD),
                questions=_required_int(data, "questions", record=_RECORD),
                repeats_asked=_required_int(data, "repeats_asked", record=_RECORD),
                repeats=_required_int(data, "repeats", record=_RECORD),
                stopped_reason=_stopped_reason(data),
                runs=tuple(_parse_run(item) for item in _required_objects(data, "runs")),
                per_question=tuple(
                    _parse_question(item) for item in _required_objects(data, "per_question")
                ),
                mean_scalar=_required_number(data, "mean_scalar", record=_RECORD),
                pooled_spread=_required_number(data, "pooled_spread", record=_RECORD),
                spread_of_runs=_required_number(data, "spread_of_runs", record=_RECORD),
                independence_check=_independence_check(data),
                spread=_required_number(data, "spread", record=_RECORD),
                flip_rate=_required_number(data, "flip_rate", record=_RECORD),
                cost_usd=_required_number(data, "cost_usd", record=_RECORD),
            )
        except RecordParseError:
            raise
        except ValueError as error:
            raise RecordParseError(f"{_RECORD} record is invalid: {error}") from error


def _validate_measurement_id(measurement_id: str) -> None:
    if not _MEASUREMENT_ID_RE.fullmatch(measurement_id):
        raise ValueError(
            f"measurement_id must be '<yyyymmddThhmmssZ>-<8 hex>', got {measurement_id!r}"
        )


def _question_to_dict(question: NoiseQuestion) -> dict[str, object]:
    return {
        "id": question.id,
        "scores": [
            {
                "qa_accuracy": s.qa_accuracy,
                "citation_validity": s.citation_validity,
                "quality": s.quality,
                "answer": s.answer,
            }
            for s in question.scores
        ],
        "flip_rate": question.flip_rate,
        "accuracy_flip_rate": question.accuracy_flip_rate,
        "citation_flip_rate": question.citation_flip_rate,
        "answer_change_rate": question.answer_change_rate,
        "regrade_flip_rate": question.regrade_flip_rate,
        "variance_share": question.variance_share,
    }


# ---------------------------------------------------------------------------
# Boundary parsing of the nested shapes
# ---------------------------------------------------------------------------


def _required_objects(data: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    value = _required_field(data, key, record=_RECORD)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise RecordParseError(
            f"{_RECORD} record field {key!r} must be an array of objects, got {value!r}"
        )
    return value


def _parse_run(data: Mapping[str, object]) -> NoiseRun:
    return NoiseRun(
        scalar=_required_number(data, "scalar", record=_RECORD),
        cost_usd=_required_number(data, "cost_usd", record=_RECORD),
    )


def _parse_score(data: Mapping[str, object]) -> NoiseScore:
    return NoiseScore(
        qa_accuracy=_required_number(data, "qa_accuracy", record=_RECORD),
        citation_validity=_required_number(data, "citation_validity", record=_RECORD),
        quality=_required_number(data, "quality", record=_RECORD),
        answer=_required_str(data, "answer", record=_RECORD),
    )


def _parse_question(data: Mapping[str, object]) -> NoiseQuestion:
    return NoiseQuestion(
        id=_required_str(data, "id", record=_RECORD),
        scores=tuple(_parse_score(item) for item in _required_objects(data, "scores")),
        flip_rate=_required_number(data, "flip_rate", record=_RECORD),
        accuracy_flip_rate=_required_number(data, "accuracy_flip_rate", record=_RECORD),
        citation_flip_rate=_required_number(data, "citation_flip_rate", record=_RECORD),
        answer_change_rate=_required_number(data, "answer_change_rate", record=_RECORD),
        regrade_flip_rate=_required_number(data, "regrade_flip_rate", record=_RECORD),
        variance_share=_nullable_number(data, "variance_share"),
    )


def _nullable_number(data: Mapping[str, object], key: str) -> float | None:
    if _required_field(data, key, record=_RECORD) is None:
        return None
    return _required_number(data, key, record=_RECORD)


def _stopped_reason(data: Mapping[str, object]) -> str | None:
    if _required_field(data, "stopped_reason", record=_RECORD) is None:
        return None
    return _required_str(data, "stopped_reason", record=_RECORD)


def _independence_check(data: Mapping[str, object]) -> IndependenceCheck:
    value = _required_str(data, "independence_check", record=_RECORD)
    try:
        return IndependenceCheck(value)
    except ValueError as error:
        raise RecordParseError(
            f"{_RECORD} record field 'independence_check' must be passed|failed, got {value!r}"
        ) from error
