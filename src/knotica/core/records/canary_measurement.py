"""A canary measurement -- one immutable record of K cold repeats of the frozen canary.

The file lives at ``<topic>/.knotica/canary/measurements/<measurement_id>.json`` and is
written once, never rewritten. It is a type of its own beside :class:`NoiseMeasurement`,
whose format and answer text stay as they are: a canary score keeps the SHA-256 of the
answer, never the answer, and the rates that need the answers (``answer_change_rate``,
``regrade_flip_rate``) are decided by equal digests. A repeat that made a request is listed
in ``runs`` whatever its outcome; only scored repeats are kept, counted in ``repeats`` and
pooled. See :mod:`knotica.core.records.canary` for what the two canary records share.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from knotica.core.noise_stats import IndependenceCheck
from knotica.core.records.canary import (
    CANARY_FOLDER,
    _DIGEST,
    _QUESTION_ID,
    LookModels,
    LookOutcome,
    ModelTokens,
    RecordPrincipal,
    _all_null,
    _check_count,
    _check_form,
    _check_look_fields,
    _check_number,
    _closed,
    _common_wire,
    _guard,
    _nullable_number,
    _objects,
    _parse_common,
    _recorded_at,
    _same_number,
    _wire,
)
from knotica.core.records.fields import (
    _load_json_object,
    _required_field,
    _required_int,
    _required_number,
    _required_str,
)

__all__ = [
    "MEASUREMENTS_FOLDER",
    "MEASUREMENT_SCHEMA_VERSION",
    "CanaryMeasurement",
    "CanaryQuestionScores",
    "CanaryRun",
    "CanaryScore",
    "MeasurementSummary",
    "QuestionRates",
    "StopReason",
]

#: Current schema_version of the canary measurement record.
MEASUREMENT_SCHEMA_VERSION = 1

_RECORD = "canary measurement"
#: Where a topic keeps its measurements, relative to the topic's folder.
MEASUREMENTS_FOLDER = f"{CANARY_FOLDER}/measurements"
#: A pooled spread needs two repeats to exist at all; fewer and every spread and rate is null.
_MIN_KEPT_FOR_SPREAD = 2
_SUMMARY_KEYS = (
    "mean_scalar",
    "pooled_spread",
    "spread_of_runs",
    "independence_check",
    "spread",
    "flip_rate",
)
_RATE_KEYS = (
    "flip_rate",
    "accuracy_flip_rate",
    "citation_flip_rate",
    "answer_change_rate",
    "regrade_flip_rate",
    "variance_share",
)


class StopReason(StrEnum):
    """Why a measurement ended before its last repeat."""

    CONFIRMED_AMOUNT = "confirmed-amount"
    CEILING = "ceiling"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, kw_only=True)
class CanaryRun:
    """One repeat that made a request: its look, how it ended, what it cost, its scalar if scored."""

    look: int
    outcome: LookOutcome
    cost_usd: float
    scalar: float | None

    def __post_init__(self) -> None:
        _check_count("look", self.look, low=1)
        _check_number("runs.cost_usd", self.cost_usd)
        if (self.outcome is LookOutcome.SCORED) != (self.scalar is not None):
            raise ValueError("a run holds a scalar exactly when it was scored")
        if self.scalar is not None:
            _check_number("runs.scalar", self.scalar, high=1.0)


@dataclass(frozen=True, kw_only=True)
class CanaryScore:
    """One question's grades in one kept repeat, with the digest of its answer."""

    qa_accuracy: float
    citation_validity: float
    quality: float
    answer_sha256: str

    def __post_init__(self) -> None:
        for field in ("qa_accuracy", "citation_validity", "quality"):
            _check_number(field, getattr(self, field), high=1.0)
        _check_form("answer_sha256", self.answer_sha256, _DIGEST)


@dataclass(frozen=True, kw_only=True)
class QuestionRates:
    """How one question moved over the pairs of kept repeats."""

    flip_rate: float
    accuracy_flip_rate: float
    citation_flip_rate: float
    answer_change_rate: float
    regrade_flip_rate: float
    variance_share: float | None

    def __post_init__(self) -> None:
        for field in _RATE_KEYS:
            if getattr(self, field) is not None:
                _check_number(field, getattr(self, field), high=1.0)


@dataclass(frozen=True, kw_only=True)
class CanaryQuestionScores:
    """One question: its score in every kept repeat and, from two repeats on, its rates."""

    id: str
    scores: tuple[CanaryScore, ...]
    rates: QuestionRates | None

    def __post_init__(self) -> None:
        _check_form("per_question.id", self.id, _QUESTION_ID)


@dataclass(frozen=True, kw_only=True)
class MeasurementSummary:
    """The numbers pooled over the kept repeats, which exist from two repeats on."""

    mean_scalar: float
    pooled_spread: float
    spread_of_runs: float
    independence_check: IndependenceCheck
    spread: float
    flip_rate: float

    def __post_init__(self) -> None:
        _check_number("mean_scalar", self.mean_scalar, high=1.0)
        _check_number("pooled_spread", self.pooled_spread)
        _check_number("spread_of_runs", self.spread_of_runs)
        _check_number("spread", self.spread)
        _check_number("flip_rate", self.flip_rate, high=1.0)


@dataclass(frozen=True, kw_only=True)
class CanaryMeasurement:
    """The record of one measurement.

    Invariants, enforced at construction (so also by every parse): the repeats kept are the
    scored runs and number at most the repeats asked; the runs are numbered consecutively and
    never outnumber the repeats asked; every question holds one score for each kept repeat,
    and each kept repeat's scalar is the mean quality of those scores; the summary and each
    question's rates exist exactly when two repeats or more were kept; the cost is the sum of
    the runs'; and ``stopped_reason`` is null exactly when every repeat asked was kept.
    """

    schema_version: int = MEASUREMENT_SCHEMA_VERSION
    measurement_id: str
    topic: str
    principal: RecordPrincipal
    corpus_ref: str
    harness_version: str
    judge_samples: int
    models: LookModels
    tokens: tuple[ModelTokens, ...]
    canary_manifest_sha: str
    questions: int
    repeats_asked: int
    repeats: int
    stopped_reason: StopReason | None
    runs: tuple[CanaryRun, ...]
    per_question: tuple[CanaryQuestionScores, ...]
    summary: MeasurementSummary | None
    cost_usd: float

    def __post_init__(self) -> None:
        _check_look_fields(
            schema_version=self.schema_version,
            record_id=self.measurement_id,
            topic=self.topic,
            corpus_ref=self.corpus_ref,
            harness_version=self.harness_version,
            judge_samples=self.judge_samples,
            tokens=self.tokens,
            cost_usd=self.cost_usd,
            canary_manifest_sha=self.canary_manifest_sha,
            questions=self.questions,
        )
        self._check_runs()
        self._check_questions()
        self._check_summary()

    def _check_runs(self) -> None:
        _check_count("repeats_asked", self.repeats_asked, low=1)
        if not 0 <= self.repeats <= self.repeats_asked:
            raise ValueError(f"repeats must be between 0 and repeats_asked ({self.repeats_asked})")
        if not self.runs or len(self.runs) > self.repeats_asked:
            raise ValueError("runs must hold between one run and repeats_asked")
        looks = [run.look for run in self.runs]
        if looks != list(range(looks[0], looks[0] + len(looks))):
            raise ValueError("runs must be numbered by consecutive looks")
        if len(self.scalars) != self.repeats:
            raise ValueError("repeats must be the number of scored runs")
        if not _same_number(sum(run.cost_usd for run in self.runs), self.cost_usd):
            raise ValueError("cost_usd must be the sum of the runs' costs")
        if (self.stopped_reason is None) != (self.repeats == self.repeats_asked):
            raise ValueError("stopped_reason is null exactly when every repeat asked was kept")

    def _check_questions(self) -> None:
        if self.questions < 1 or len(self.per_question) != self.questions:
            raise ValueError(f"questions must count the {len(self.per_question)} kept")
        if len({row.id for row in self.per_question}) != self.questions:
            raise ValueError("per_question must not name a question twice")
        for row in self.per_question:
            if len(row.scores) != self.repeats:
                raise ValueError(f"each question must hold {self.repeats} scores")
            if (row.rates is not None) != (self.repeats >= _MIN_KEPT_FOR_SPREAD):
                raise ValueError("rates exist exactly when two repeats or more were kept")
        for index, scalar in enumerate(self.scalars):
            mean = sum(row.scores[index].quality for row in self.per_question) / self.questions
            if not _same_number(scalar, mean):
                raise ValueError("each kept repeat's scalar must be the mean quality of its scores")

    def _check_summary(self) -> None:
        if (self.summary is not None) != (self.repeats >= _MIN_KEPT_FOR_SPREAD):
            raise ValueError("summary exists exactly when two repeats or more were kept")

    @property
    def scalars(self) -> tuple[float, ...]:
        """The scalar of each kept repeat, in order."""
        return tuple(run.scalar for run in self.runs if run.scalar is not None)

    @property
    def record_path(self) -> str:
        """Where the record lives, relative to the vault root."""
        return f"{self.topic}/{MEASUREMENTS_FOLDER}/{self.measurement_id}.json"

    @property
    def recorded_at(self) -> str:
        """The instant the measurement was recorded, as ISO 8601 UTC, read from its id."""
        return _recorded_at(self.measurement_id)

    def to_json(self) -> str:
        """Serialize to one JSON object (no trailing newline), flat, with nulls below two repeats."""
        summary = _wire(self.summary) if self.summary else dict.fromkeys(_SUMMARY_KEYS)
        return json.dumps(
            {
                **_common_wire(self, "measurement_id"),
                "repeats_asked": self.repeats_asked,
                "repeats": self.repeats,
                "stopped_reason": _wire(self.stopped_reason),
                "runs": [_run_wire(run) for run in self.runs],
                "per_question": [_question_wire(row) for row in self.per_question],
                **summary,  # type: ignore[dict-item]
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "CanaryMeasurement":
        """Parse one record; a violated invariant is a :class:`RecordParseError`."""
        data = _load_json_object(text, record=_RECORD)
        return _guard(_RECORD, lambda: cls._parse(data))

    @classmethod
    def _parse(cls, data: Mapping[str, object]) -> "CanaryMeasurement":
        return cls(
            **_parse_common(data, "measurement_id", record=_RECORD),
            repeats_asked=_required_int(data, "repeats_asked", record=_RECORD),
            repeats=_required_int(data, "repeats", record=_RECORD),
            stopped_reason=_parse_stop_reason(data),
            runs=tuple(_parse_run(row) for row in _objects(data, "runs", record=_RECORD)),
            per_question=tuple(
                _parse_question(row) for row in _objects(data, "per_question", record=_RECORD)
            ),
            summary=_parse_summary(data),
        )


# ---------------------------------------------------------------------------
# Wire form
# ---------------------------------------------------------------------------


def _run_wire(run: CanaryRun) -> dict[str, object]:
    wire: dict[str, object] = {
        "look": run.look,
        "outcome": run.outcome.value,
        "cost_usd": run.cost_usd,
    }
    if run.scalar is not None:
        wire["scalar"] = run.scalar
    return wire


def _question_wire(row: CanaryQuestionScores) -> dict[str, object]:
    rates = _wire(row.rates) if row.rates else dict.fromkeys(_RATE_KEYS)
    return {"id": row.id, "scores": _wire(row.scores), **rates}  # type: ignore[dict-item]


def _parse_stop_reason(data: Mapping[str, object]) -> StopReason | None:
    if _required_field(data, "stopped_reason", record=_RECORD) is None:
        return None
    return _closed(StopReason, data, "stopped_reason", record=_RECORD)


def _parse_run(data: Mapping[str, object]) -> CanaryRun:
    return CanaryRun(
        look=_required_int(data, "look", record=_RECORD),
        outcome=_closed(LookOutcome, data, "outcome", record=_RECORD),
        cost_usd=_required_number(data, "cost_usd", record=_RECORD),
        scalar=_optional_scalar(data),
    )


def _optional_scalar(data: Mapping[str, object]) -> float | None:
    if data.get("scalar") is None:
        return None
    return _required_number(data, "scalar", record=_RECORD)


def _parse_score(data: Mapping[str, object]) -> CanaryScore:
    return CanaryScore(
        qa_accuracy=_required_number(data, "qa_accuracy", record=_RECORD),
        citation_validity=_required_number(data, "citation_validity", record=_RECORD),
        quality=_required_number(data, "quality", record=_RECORD),
        answer_sha256=_required_str(data, "answer_sha256", record=_RECORD),
    )


def _parse_question(data: Mapping[str, object]) -> CanaryQuestionScores:
    return CanaryQuestionScores(
        id=_required_str(data, "id", record=_RECORD),
        scores=tuple(_parse_score(row) for row in _objects(data, "scores", record=_RECORD)),
        rates=_parse_rates(data),
    )


def _parse_rates(data: Mapping[str, object]) -> QuestionRates | None:
    if _all_null(data, _RATE_KEYS, record=_RECORD):
        return None
    return QuestionRates(
        flip_rate=_required_number(data, "flip_rate", record=_RECORD),
        accuracy_flip_rate=_required_number(data, "accuracy_flip_rate", record=_RECORD),
        citation_flip_rate=_required_number(data, "citation_flip_rate", record=_RECORD),
        answer_change_rate=_required_number(data, "answer_change_rate", record=_RECORD),
        regrade_flip_rate=_required_number(data, "regrade_flip_rate", record=_RECORD),
        variance_share=_nullable_number(data, "variance_share", record=_RECORD),
    )


def _parse_summary(data: Mapping[str, object]) -> MeasurementSummary | None:
    if _all_null(data, _SUMMARY_KEYS, record=_RECORD):
        return None
    return MeasurementSummary(
        mean_scalar=_required_number(data, "mean_scalar", record=_RECORD),
        pooled_spread=_required_number(data, "pooled_spread", record=_RECORD),
        spread_of_runs=_required_number(data, "spread_of_runs", record=_RECORD),
        independence_check=_closed(IndependenceCheck, data, "independence_check", record=_RECORD),
        spread=_required_number(data, "spread", record=_RECORD),
        flip_rate=_required_number(data, "flip_rate", record=_RECORD),
    )
