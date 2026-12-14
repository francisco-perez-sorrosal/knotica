"""Behavior of the canary reading record (``knotica.core.records.canary``).

A reading is parsed once at the boundary into closed types and written once. The tests
pin each refusal at construction and on parse, the round trip, the flat wire form, that
the decision taken at the look cannot be rewritten, and -- as a census over every field
of both canary record types -- that no field can hold a question, an answer or a quote.
"""

import dataclasses
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from knotica.core.band import Multiples
from knotica.core.comparison import Verdict
from knotica.core.records import RecordParseError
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
    ModelTokens,
    QuestionScore,
    RecordPrincipal,
    ScoredReading,
    Unarmed,
    UnscoredReading,
    word_of,
)

READING_ID = "20261213T101500Z-1a2b3c4d"
COMMIT = "a" * 40
MANIFEST_SHA = "f" * 64
FIRST = "canary-" + "0" * 15 + "1"
SECOND = "canary-" + "0" * 15 + "2"
ADOPTED = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
A_SENTENCE = "What does the third paragraph of the page say about retries?"

REQUIRED_KEYS = {
    "schema_version", "reading_id", "topic", "principal", "recorded_at", "corpus_ref",
    "harness_version", "judge_samples", "models", "tokens", "cost_usd", "canary_manifest_sha",
    "questions", "outcome", "look", "scalar", "per_question", "paired_generation", "alarm",
    "detectable_loss", "detectable_loss_questions", "detectable_loss_upper",
    "detectable_loss_upper_questions",
}  # fmt: skip
UNSCORED_NULLS = REQUIRED_KEYS & {
    "scalar", "per_question", "paired_generation", "alarm", "detectable_loss",
    "detectable_loss_questions", "detectable_loss_upper", "detectable_loss_upper_questions",
}  # fmt: skip


def main_side(**changes: Any) -> MainSide:
    base: dict[str, Any] = {
        "generation": 4,
        "answer_quality": 0.9,
        "baseline": 0.88,
        "baseline_runs": 1,
        "spread": 0.02,
        "multiples": Multiples(),
        "verdict": Verdict.WITHIN_NOISE,
        "standard_errors": 0.4,
        "word": MainWord.HELD,
    }
    return MainSide(**{**base, **changes})


def decided(**changes: Any) -> Decided:
    base: dict[str, Any] = {
        "state": DecidedState.QUIET,
        "adopted_at": ADOPTED,
        "baseline_corpus_ref": f"git:{COMMIT}",
        "scalar": 0.8,
        "baseline": 0.82,
        "baseline_runs": 5,
        "spread": 0.01,
        "alarm_multiple": 3.0,
        "verdict": Verdict.WITHIN_NOISE,
        "standard_errors": -1.2,
        "main": main_side(),
    }
    return Decided(**{**base, **changes})


def loss(**changes: Any) -> LossFigures:
    base = {
        "detectable_loss": 0.04,
        "detectable_loss_questions": 0.08,
        "detectable_loss_upper": 0.05,
        "detectable_loss_upper_questions": 0.1,
    }
    return LossFigures(**{**base, **changes})


def scored_result(**changes: Any) -> ScoredReading:
    base: dict[str, Any] = {
        "scalar": 0.8,
        "per_question": (
            QuestionScore(id=FIRST, qa_accuracy=1.0, citation_validity=1.0, quality=0.9),
            QuestionScore(id=SECOND, qa_accuracy=0.0, citation_validity=1.0, quality=0.7),
        ),
        "paired_generation": 4,
        "alarm": decided(),
        "loss": loss(),
    }
    return ScoredReading(**{**base, **changes})


def reading(result: ScoredReading | UnscoredReading | None = None, **changes: Any) -> CanaryReading:
    base: dict[str, Any] = {
        "reading_id": READING_ID,
        "topic": "agentic-systems",
        "principal": RecordPrincipal(kind="human", id="owner"),
        "corpus_ref": f"git:{COMMIT}",
        "harness_version": "h-1",
        "judge_samples": 3,
        "models": LookModels(judge="claude-judge-1", worker="claude-worker-1"),
        "tokens": (
            ModelTokens(model="claude-judge-1", input_tokens=900, output_tokens=100),
            ModelTokens(model="claude-worker-1", input_tokens=4000, output_tokens=800),
        ),
        "cost_usd": 0.42,
        "canary_manifest_sha": MANIFEST_SHA,
        "questions": 2,
        "look": 1,
        "result": scored_result() if result is None else result,
    }
    return CanaryReading(**{**base, **changes})


def wire(record: CanaryReading) -> dict[str, Any]:
    parsed: dict[str, Any] = json.loads(record.to_json())
    return parsed


def refused_on_parse(data: dict[str, Any]) -> RecordParseError:
    with pytest.raises(RecordParseError) as raised:
        CanaryReading.from_json(json.dumps(data))
    return raised.value


# ---------------------------------------------------------------------------
# The flat wire form and the round trip
# ---------------------------------------------------------------------------


def test_a_scored_reading_round_trips_to_the_same_text() -> None:
    record = reading()

    assert CanaryReading.from_json(record.to_json()) == record
    assert CanaryReading.from_json(record.to_json()).to_json() == record.to_json()


@pytest.mark.parametrize("outcome", ["ceiling", "failed", "interrupted"])
def test_an_unscored_reading_round_trips_and_holds_nothing_of_a_score(outcome: str) -> None:
    record = reading(UnscoredReading(outcome=LookOutcome(outcome)))

    data = wire(record)

    assert CanaryReading.from_json(record.to_json()) == record
    assert set(data) == REQUIRED_KEYS
    assert data["outcome"] == outcome
    assert {key: data[key] for key in UNSCORED_NULLS} == dict.fromkeys(UNSCORED_NULLS)


def test_a_scored_readings_keys_are_exactly_the_documented_list() -> None:
    data = wire(reading())

    assert set(data) == REQUIRED_KEYS
    assert data["outcome"] == "scored"
    assert data["recorded_at"] == "2026-12-13T10:15:00Z"
    assert data["principal"] == {"kind": "human", "id": "owner"}
    assert data["models"] == {"judge": "claude-judge-1", "worker": "claude-worker-1"}
    assert data["tokens"]["claude-judge-1"] == {"input_tokens": 900, "output_tokens": 100}


def test_each_per_question_row_holds_an_id_and_three_scores_and_nothing_else() -> None:
    rows = wire(reading())["per_question"]

    assert [set(row) for row in rows] == [{"id", "qa_accuracy", "citation_validity", "quality"}] * 2


def test_the_loss_figures_are_null_together_when_the_band_was_not_in_use() -> None:
    record = reading(
        scored_result(alarm=Unarmed(reason=LookReason.NO_BAND, adopted_at=None), loss=None)
    )

    data = wire(record)

    assert CanaryReading.from_json(record.to_json()) == record
    assert data["detectable_loss"] is data["detectable_loss_upper_questions"] is None
    assert data["alarm"] == {"state": "unarmed", "reason": "no-band", "adopted_at": None}


def test_an_unpaired_scored_reading_records_no_paired_generation() -> None:
    record = reading(scored_result(paired_generation=None))

    assert wire(record)["paired_generation"] is None
    assert CanaryReading.from_json(record.to_json()) == record


def test_a_decided_alarm_records_each_side_and_the_word_of_the_main_verdict() -> None:
    alarm = wire(reading())["alarm"]

    assert set(alarm) == {
        "state", "adopted_at", "baseline_corpus_ref", "scalar", "baseline", "baseline_runs",
        "spread", "alarm_multiple", "verdict", "standard_errors", "main",
    }  # fmt: skip
    assert alarm["state"] == "quiet"
    assert alarm["verdict"] == "within_noise"
    assert alarm["main"]["word"] == "held"
    assert alarm["main"]["multiples"] == {"better": 2.0, "worse": 2.0, "alarm": 3.0}


def test_the_word_of_a_verdict_is_total() -> None:
    assert {verdict: word_of(verdict) for verdict in Verdict} == {
        Verdict.BETTER: MainWord.ROSE,
        Verdict.WITHIN_NOISE: MainWord.HELD,
        Verdict.WORSE: MainWord.FELL,
    }


def test_the_nine_reasons_are_in_the_order_the_decision_walks_them() -> None:
    assert [reason.value for reason in LookReason] == [
        "no-band", "band-stale", "reading-mismatch", "unpaired", "main-no-baseline",
        "main-baseline-mismatch", "main-baseline-commit", "main-no-baseline-quality",
        "main-no-band",
    ]  # fmt: skip


def test_a_reading_knows_where_it_lives_and_when_it_was_taken() -> None:
    record = reading()

    assert record.record_path == f"agentic-systems/.knotica/canary/readings/{READING_ID}.json"
    assert record.recorded_at == "2026-12-13T10:15:00Z"
    assert record.outcome is LookOutcome.SCORED


def test_an_unknown_field_is_dropped_on_ingress() -> None:
    data = wire(reading())

    parsed = CanaryReading.from_json(json.dumps({**data, "added_later": "x"}))

    assert "added_later" not in parsed.to_json()
    assert parsed == reading()


# ---------------------------------------------------------------------------
# Refusals at construction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "mentions"),
    [
        ({"reading_id": "not-an-id"}, "measurement_id"),
        ({"schema_version": 0}, "schema_version"),
        ({"look": 0}, "look"),
        ({"judge_samples": 0}, "judge_samples"),
        ({"questions": 0}, "questions"),
        ({"cost_usd": -0.01}, "cost_usd"),
        ({"cost_usd": float("nan")}, "cost_usd"),
        ({"corpus_ref": COMMIT}, "corpus_ref"),
        ({"canary_manifest_sha": "abc"}, "canary_manifest_sha"),
        ({"questions": 3}, "questions"),
    ],
)
def test_a_reading_refuses_an_invalid_common_field_at_construction(
    changes: dict[str, Any], mentions: str
) -> None:
    with pytest.raises(ValueError, match=mentions):
        reading(**changes)


def test_a_reading_refuses_tokens_that_name_a_model_twice() -> None:
    twice = (
        ModelTokens(model="m", input_tokens=1, output_tokens=1),
        ModelTokens(model="m", input_tokens=2, output_tokens=2),
    )

    with pytest.raises(ValueError, match="tokens"):
        reading(tokens=twice)


@pytest.mark.parametrize(
    ("changes", "mentions"),
    [
        ({"scalar": 0.5}, "scalar"),
        ({"per_question": ()}, "per_question"),
        (
            {
                "per_question": (
                    QuestionScore(id=FIRST, qa_accuracy=1.0, citation_validity=1.0, quality=0.9),
                    QuestionScore(id=FIRST, qa_accuracy=1.0, citation_validity=1.0, quality=0.7),
                )
            },
            "twice",
        ),
        ({"paired_generation": -1}, "paired_generation"),
        ({"loss": None}, "loss"),
    ],
)
def test_a_scored_result_refuses_an_inconsistent_set_of_fields(
    changes: dict[str, Any], mentions: str
) -> None:
    with pytest.raises(ValueError, match=mentions):
        scored_result(**changes)


def test_a_reading_refuses_loss_in_questions_that_is_not_the_loss_times_questions() -> None:
    with pytest.raises(ValueError, match="questions"):
        reading(scored_result(loss=loss(detectable_loss_questions=0.5)))


def test_an_unscored_result_cannot_claim_to_be_scored() -> None:
    with pytest.raises(ValueError, match="outcome"):
        UnscoredReading(outcome=LookOutcome.SCORED)


@pytest.mark.parametrize(
    "build",
    [
        lambda: QuestionScore(id="what is it", qa_accuracy=1.0, citation_validity=1.0, quality=1.0),
        lambda: QuestionScore(id=FIRST, qa_accuracy=1.5, citation_validity=1.0, quality=1.0),
        lambda: QuestionScore(id=FIRST, qa_accuracy=1.0, citation_validity=-0.1, quality=1.0),
        lambda: QuestionScore(
            id=FIRST, qa_accuracy=1.0, citation_validity=1.0, quality=float("inf")
        ),
        lambda: loss(detectable_loss_upper=0.01),
        lambda: loss(detectable_loss=-0.01),
        lambda: main_side(word=MainWord.ROSE),
        lambda: main_side(baseline_runs=0),
        lambda: main_side(generation=-1),
        lambda: decided(adopted_at=datetime(2026, 12, 1)),
        lambda: decided(baseline_corpus_ref="main"),
        lambda: decided(baseline_runs=0),
        lambda: decided(spread=0.0),
        lambda: RecordPrincipal(kind="robot", id="x"),  # type: ignore[arg-type]
        lambda: RecordPrincipal(kind="human", id="two words"),
        lambda: ModelTokens(model="m", input_tokens=-1, output_tokens=0),
    ],
)
def test_every_closed_value_refuses_what_it_cannot_hold(build: Any) -> None:
    with pytest.raises(ValueError):
        build()


def test_an_alarm_that_is_not_armed_may_name_no_band_and_no_adoption() -> None:
    alarm = Unarmed(reason=LookReason.BAND_STALE, adopted_at=None)

    assert alarm.reason is LookReason.BAND_STALE


# ---------------------------------------------------------------------------
# Refusals on parse
# ---------------------------------------------------------------------------


def test_a_text_that_is_not_a_json_object_is_refused() -> None:
    for text in ("{", "[]", '"x"'):
        with pytest.raises(RecordParseError):
            CanaryReading.from_json(text)


@pytest.mark.parametrize("missing", sorted(REQUIRED_KEYS))
def test_a_reading_missing_any_field_is_refused_naming_it(missing: str) -> None:
    data = wire(reading())
    del data[missing]

    assert missing in str(refused_on_parse(data))


def test_a_wrong_schema_version_is_refused_naming_the_field() -> None:
    data = {**wire(reading()), "schema_version": "1"}

    assert "schema_version" in str(refused_on_parse(data))


def test_an_outcome_outside_the_four_words_is_refused() -> None:
    data = {**wire(reading()), "outcome": "stopped"}

    assert "outcome" in str(refused_on_parse(data))


@pytest.mark.parametrize("field", sorted(UNSCORED_NULLS))
def test_an_unscored_reading_that_holds_a_score_field_is_refused(field: str) -> None:
    data = wire(reading(UnscoredReading(outcome=LookOutcome.FAILED)))
    data[field] = 0.5

    assert field in str(refused_on_parse(data))


def test_a_scored_reading_with_no_scalar_is_refused() -> None:
    data = {**wire(reading()), "scalar": None}

    assert "scalar" in str(refused_on_parse(data))


def test_loss_figures_that_are_not_all_there_are_refused() -> None:
    data = {**wire(reading()), "detectable_loss_upper": None}

    assert "detectable_loss" in str(refused_on_parse(data))


def test_a_per_question_row_with_a_field_beyond_the_four_is_dropped_not_kept() -> None:
    data = wire(reading())
    data["per_question"][0]["answer"] = A_SENTENCE

    parsed = CanaryReading.from_json(json.dumps(data))

    assert A_SENTENCE not in parsed.to_json()


def test_a_recorded_at_that_disagrees_with_the_id_is_refused() -> None:
    data = {**wire(reading()), "recorded_at": "2026-12-14T10:15:00Z"}

    assert "recorded_at" in str(refused_on_parse(data))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("alarm", "state"), "armed"),
        (("alarm", "verdict"), "tied"),
        (("alarm", "main", "word"), "rose"),
        (("alarm", "adopted_at"), "yesterday"),
        (("alarm", "main", "multiples", "alarm"), 11.0),
        (("principal", "kind"), "robot"),
        (("tokens", "claude-judge-1", "input_tokens"), "many"),
    ],
)
def test_a_nested_value_outside_its_closed_set_is_refused(
    path: tuple[str, ...], value: Any
) -> None:
    data = wire(reading())
    cursor = data
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value

    refused_on_parse(data)


def test_an_unarmed_alarm_with_a_reason_outside_the_nine_is_refused() -> None:
    data = wire(
        reading(
            scored_result(alarm=Unarmed(reason=LookReason.UNPAIRED, adopted_at=ADOPTED), loss=None)
        )
    )
    data["alarm"]["reason"] = "whatever"

    assert "reason" in str(refused_on_parse(data))


# ---------------------------------------------------------------------------
# A look's decision is written once
# ---------------------------------------------------------------------------


def test_the_decision_taken_at_the_look_cannot_be_rewritten() -> None:
    record = reading()

    with pytest.raises(dataclasses.FrozenInstanceError):
        record.result = UnscoredReading(outcome=LookOutcome.FAILED)  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.result.alarm = Unarmed(reason=LookReason.UNPAIRED, adopted_at=None)  # type: ignore[union-attr,misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.result.alarm.state = DecidedState.FIRED  # type: ignore[union-attr,misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.result.alarm.main.word = MainWord.FELL  # type: ignore[union-attr,misc]
