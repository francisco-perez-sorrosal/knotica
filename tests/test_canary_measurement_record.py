"""Behavior of the canary measurement record (``knotica.core.records.canary_measurement``).

A measurement is the canary's K cold repeats in one immutable record, kept apart from the
main noise record: it holds the digest of every answer and never the answer. The tests pin
each invariant at construction and on parse, the round trip, the flat wire form, and --
as a census over every field of both canary records -- that no field can hold a question,
an answer, a quote or a page's text.
"""

import dataclasses
import json
import typing
from typing import Any

import pytest

from knotica.core.noise_stats import IndependenceCheck
from knotica.core.records import RecordParseError
from knotica.core.records.canary import CanaryReading, LookOutcome
from knotica.core.records.canary_measurement import (
    CanaryMeasurement,
    CanaryQuestionScores,
    CanaryRun,
    CanaryScore,
    MeasurementSummary,
    QuestionRates,
    StopReason,
)
from test_canary_records import (
    A_SENTENCE,
    COMMIT,
    FIRST,
    MANIFEST_SHA,
    SECOND,
    reading,
)

MEASUREMENT_ID = "20261213T120000Z-5e6f7a8b"
DIGEST = "d" * 64
OTHER_DIGEST = "e" * 64

REQUIRED_KEYS = {
    "schema_version", "measurement_id", "topic", "principal", "corpus_ref", "harness_version",
    "judge_samples", "models", "tokens", "canary_manifest_sha", "questions", "repeats_asked",
    "repeats", "stopped_reason", "runs", "per_question", "mean_scalar", "pooled_spread",
    "spread_of_runs", "independence_check", "spread", "flip_rate", "cost_usd",
}  # fmt: skip
SUMMARY_KEYS = {
    "mean_scalar", "pooled_spread", "spread_of_runs", "independence_check", "spread", "flip_rate",
}  # fmt: skip
RATE_KEYS = {
    "flip_rate", "accuracy_flip_rate", "citation_flip_rate", "answer_change_rate",
    "regrade_flip_rate", "variance_share",
}  # fmt: skip


def score(quality: float, digest: str = DIGEST) -> CanaryScore:
    return CanaryScore(
        qa_accuracy=1.0, citation_validity=1.0, quality=quality, answer_sha256=digest
    )


def rates() -> QuestionRates:
    return QuestionRates(
        flip_rate=0.5,
        accuracy_flip_rate=0.0,
        citation_flip_rate=0.0,
        answer_change_rate=0.5,
        regrade_flip_rate=0.0,
        variance_share=0.4,
    )


def summary() -> MeasurementSummary:
    return MeasurementSummary(
        mean_scalar=0.8,
        pooled_spread=0.02,
        spread_of_runs=0.03,
        independence_check=IndependenceCheck.PASSED,
        spread=0.02,
        flip_rate=0.5,
    )


def question(question_id: str, qualities: tuple[float, ...], *, with_rates: bool = True):
    return CanaryQuestionScores(
        id=question_id,
        scores=tuple(
            score(quality, DIGEST if index % 2 == 0 else OTHER_DIGEST)
            for index, quality in enumerate(qualities)
        ),
        rates=rates() if with_rates else None,
    )


def measurement(**changes: Any) -> CanaryMeasurement:
    """Three repeats asked and kept, looks 4 to 6, two questions whose mean quality is 0.8."""
    base: dict[str, Any] = {
        "measurement_id": MEASUREMENT_ID,
        "topic": "agentic-systems",
        "principal": reading().principal,
        "corpus_ref": f"git:{COMMIT}",
        "harness_version": "h-1",
        "judge_samples": 3,
        "models": reading().models,
        "tokens": reading().tokens,
        "canary_manifest_sha": MANIFEST_SHA,
        "questions": 2,
        "repeats_asked": 3,
        "repeats": 3,
        "stopped_reason": None,
        "runs": tuple(
            CanaryRun(look=look, outcome=LookOutcome.SCORED, cost_usd=0.1, scalar=0.8)
            for look in (4, 5, 6)
        ),
        "per_question": (
            question(FIRST, (0.9, 0.8, 0.7)),
            question(SECOND, (0.7, 0.8, 0.9)),
        ),
        "summary": summary(),
        "cost_usd": 0.3,
    }
    return CanaryMeasurement(**{**base, **changes})


def stopped_after_one() -> CanaryMeasurement:
    return measurement(
        repeats_asked=5,
        repeats=1,
        stopped_reason=StopReason.FAILED,
        runs=(
            CanaryRun(look=1, outcome=LookOutcome.SCORED, cost_usd=0.1, scalar=0.8),
            CanaryRun(look=2, outcome=LookOutcome.FAILED, cost_usd=0.05, scalar=None),
        ),
        per_question=(
            question(FIRST, (0.9,), with_rates=False),
            question(SECOND, (0.7,), with_rates=False),
        ),
        summary=None,
        cost_usd=0.15,
    )


def interrupted_at_the_first() -> CanaryMeasurement:
    return measurement(
        repeats_asked=5,
        repeats=0,
        stopped_reason=StopReason.INTERRUPTED,
        runs=(CanaryRun(look=1, outcome=LookOutcome.INTERRUPTED, cost_usd=0.02, scalar=None),),
        per_question=(
            question(FIRST, (), with_rates=False),
            question(SECOND, (), with_rates=False),
        ),
        summary=None,
        cost_usd=0.02,
    )


def wire(record: CanaryMeasurement) -> dict[str, Any]:
    parsed: dict[str, Any] = json.loads(record.to_json())
    return parsed


def refused_on_parse(data: dict[str, Any]) -> RecordParseError:
    with pytest.raises(RecordParseError) as raised:
        CanaryMeasurement.from_json(json.dumps(data))
    return raised.value


# ---------------------------------------------------------------------------
# The flat wire form and the round trip
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("build", [measurement, stopped_after_one, interrupted_at_the_first])
def test_a_measurement_round_trips_to_the_same_text(build: Any) -> None:
    record = build()

    assert CanaryMeasurement.from_json(record.to_json()) == record
    assert CanaryMeasurement.from_json(record.to_json()).to_json() == record.to_json()


def test_a_measurements_keys_are_exactly_the_documented_list() -> None:
    data = wire(measurement())

    assert set(data) == REQUIRED_KEYS
    assert data["independence_check"] == "passed"
    assert data["principal"] == {"kind": "human", "id": "owner"}


def test_a_score_holds_the_digest_of_the_answer_and_never_the_answer() -> None:
    data = wire(measurement())

    scores = [score for row in data["per_question"] for score in row["scores"]]

    assert {tuple(sorted(score)) for score in scores} == {
        ("answer_sha256", "citation_validity", "qa_accuracy", "quality")
    }
    assert {key for key in data["per_question"][0]} == {"id", "scores"} | RATE_KEYS


def test_every_repeat_that_made_a_request_is_listed_with_its_look_and_outcome() -> None:
    runs = wire(stopped_after_one())["runs"]

    assert runs == [
        {"look": 1, "outcome": "scored", "cost_usd": 0.1, "scalar": 0.8},
        {"look": 2, "outcome": "failed", "cost_usd": 0.05},
    ]


def test_with_fewer_than_two_kept_repeats_the_summary_and_the_rates_are_null() -> None:
    data = wire(stopped_after_one())

    assert {key: data[key] for key in SUMMARY_KEYS} == dict.fromkeys(SUMMARY_KEYS)
    assert data["stopped_reason"] == "failed"
    assert [{key: row[key] for key in RATE_KEYS} for row in data["per_question"]] == [
        dict.fromkeys(RATE_KEYS)
    ] * 2


def test_a_measurement_that_kept_no_repeat_is_recorded_with_no_score_at_all() -> None:
    data = wire(interrupted_at_the_first())

    assert data["repeats"] == 0
    assert [row["scores"] for row in data["per_question"]] == [[], []]
    assert [(run["look"], run["outcome"]) for run in data["runs"]] == [(1, "interrupted")]


def test_a_measurement_knows_where_it_lives_and_when_it_was_taken() -> None:
    record = measurement()

    assert record.record_path == (
        f"agentic-systems/.knotica/canary/measurements/{MEASUREMENT_ID}.json"
    )
    assert record.recorded_at == "2026-12-13T12:00:00Z"


def test_an_unknown_field_is_dropped_on_ingress() -> None:
    data = {**wire(measurement()), "added_later": A_SENTENCE}

    parsed = CanaryMeasurement.from_json(json.dumps(data))

    assert A_SENTENCE not in parsed.to_json()
    assert parsed == measurement()


def test_a_score_row_that_carries_an_answer_drops_it_on_ingress() -> None:
    data = wire(measurement())
    data["per_question"][0]["scores"][0]["answer"] = A_SENTENCE

    parsed = CanaryMeasurement.from_json(json.dumps(data))

    assert A_SENTENCE not in parsed.to_json()


# ---------------------------------------------------------------------------
# Refusals at construction
# ---------------------------------------------------------------------------


def run(look: int, outcome: LookOutcome = LookOutcome.SCORED, scalar: float | None = 0.8):
    return CanaryRun(look=look, outcome=outcome, cost_usd=0.1, scalar=scalar)


@pytest.mark.parametrize(
    ("changes", "mentions"),
    [
        ({"repeats": 2}, "repeats"),
        ({"runs": ()}, "runs"),
        ({"runs": (run(4), run(6), run(7))}, "consecutive"),
        ({"repeats_asked": 2}, "repeats_asked"),
        ({"repeats_asked": 4}, "stopped_reason"),
        ({"stopped_reason": StopReason.FAILED}, "stopped_reason"),
        ({"questions": 3}, "questions"),
        ({"per_question": (question(FIRST, (0.9, 0.8, 0.7)),), "questions": 1}, "mean"),
        (
            {"per_question": (question(FIRST, (0.9, 0.8)), question(SECOND, (0.7, 0.8, 0.9)))},
            "scores",
        ),
        (
            {"per_question": (question(FIRST, (0.9, 0.8, 0.7)), question(FIRST, (0.7, 0.8, 0.9)))},
            "twice",
        ),
        ({"summary": None}, "summary"),
        (
            {
                "per_question": (
                    question(FIRST, (0.9, 0.8, 0.7), with_rates=False),
                    question(SECOND, (0.7, 0.8, 0.9)),
                )
            },
            "rates",
        ),
        ({"runs": (run(4, scalar=0.5), run(5), run(6))}, "scalar"),
        ({"judge_samples": 0}, "judge_samples"),
        ({"cost_usd": -1.0}, "cost_usd"),
        ({"schema_version": 0}, "schema_version"),
        ({"measurement_id": "abc"}, "measurement_id"),
        ({"canary_manifest_sha": "short"}, "canary_manifest_sha"),
    ],
)
def test_a_measurement_refuses_an_inconsistent_record_at_construction(
    changes: dict[str, Any], mentions: str
) -> None:
    with pytest.raises(ValueError, match=mentions):
        measurement(**changes)


def test_one_kept_repeat_may_not_carry_a_summary() -> None:
    with pytest.raises(ValueError, match="summary"):
        dataclasses.replace(stopped_after_one(), summary=summary())


def test_a_measurement_that_kept_every_repeat_asked_may_not_name_a_reason_to_stop() -> None:
    with pytest.raises(ValueError, match="stopped_reason"):
        measurement(stopped_reason=StopReason.CEILING)


@pytest.mark.parametrize(
    "build",
    [
        lambda: score(1.5),
        lambda: run(0),
        lambda: run(5, scalar=None),
        lambda: run(5, LookOutcome.FAILED, 0.8),
        lambda: score(0.5, digest="not-a-digest"),
        lambda: CanaryRun(look=1, outcome=LookOutcome.SCORED, cost_usd=0.1, scalar=None),
        lambda: QuestionRates(
            flip_rate=2.0,
            accuracy_flip_rate=0.0,
            citation_flip_rate=0.0,
            answer_change_rate=0.0,
            regrade_flip_rate=0.0,
            variance_share=None,
        ),  # fmt: skip
        lambda: CanaryQuestionScores(id="what is it", scores=(), rates=None),
        lambda: MeasurementSummary(
            mean_scalar=0.8,
            pooled_spread=-1.0,
            spread_of_runs=0.0,
            independence_check=IndependenceCheck.PASSED,
            spread=0.0,
            flip_rate=0.0,
        ),  # fmt: skip
    ],
)
def test_every_closed_value_refuses_what_it_cannot_hold(build: Any) -> None:
    with pytest.raises(ValueError):
        build()


# ---------------------------------------------------------------------------
# Refusals on parse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing", sorted(REQUIRED_KEYS))
def test_a_measurement_missing_any_field_is_refused_naming_it(missing: str) -> None:
    data = wire(measurement())
    del data[missing]

    assert missing in str(refused_on_parse(data))


def test_a_wrong_schema_version_is_refused_naming_the_field() -> None:
    data = {**wire(measurement()), "schema_version": None}

    assert "schema_version" in str(refused_on_parse(data))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("stopped_reason",), "because"),
        (("independence_check",), "maybe"),
        (("runs", 0, "outcome"), "stopped"),
        (("runs", 0, "look"), "first"),
        (("per_question", 0, "scores", 0, "answer_sha256"), "x"),
        (("per_question", 0, "id"), "a question"),
        (("tokens", "claude-judge-1", "output_tokens"), -5),
    ],
)
def test_a_value_outside_its_closed_set_is_refused_on_parse(
    path: tuple[str | int, ...], value: Any
) -> None:
    data = wire(measurement())
    cursor: Any = data
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value

    refused_on_parse(data)


def test_a_summary_that_is_only_partly_there_is_refused() -> None:
    data = {**wire(measurement()), "pooled_spread": None}

    assert "pooled_spread" in str(refused_on_parse(data))


def test_a_scored_run_with_no_scalar_is_refused_on_parse() -> None:
    data = wire(measurement())
    del data["runs"][0]["scalar"]

    assert "scalar" in str(refused_on_parse(data))


# ---------------------------------------------------------------------------
# Census: no field of either record can hold a question, an answer, a quote or a page's text
# ---------------------------------------------------------------------------

#: The only fields typed as a bare ``str``: each is validated at construction as a short
#: word of a closed grammar (a digest, an id, a commit reference, a model or version name).
BARE_STR_FIELDS = {
    ("CanaryReading", "reading_id"): "an id",
    ("CanaryReading", "topic"): "a folder name",
    ("CanaryReading", "corpus_ref"): "a commit reference",
    ("CanaryReading", "harness_version"): "an instrument fingerprint",
    ("CanaryReading", "canary_manifest_sha"): "a digest",
    ("RecordPrincipal", "id"): "a principal id",
    ("LookModels", "judge"): "a model name",
    ("LookModels", "worker"): "a model name",
    ("ModelTokens", "model"): "a model name",
    ("QuestionScore", "id"): "a question id",
    ("Decided", "baseline_corpus_ref"): "a commit reference",
    ("CanaryMeasurement", "measurement_id"): "an id",
    ("CanaryMeasurement", "topic"): "a folder name",
    ("CanaryMeasurement", "corpus_ref"): "a commit reference",
    ("CanaryMeasurement", "harness_version"): "an instrument fingerprint",
    ("CanaryMeasurement", "canary_manifest_sha"): "a digest",
    ("CanaryQuestionScores", "id"): "a question id",
    ("CanaryScore", "answer_sha256"): "a digest",
}


def _leaves(hint: Any) -> list[Any]:
    """The types a field's annotation is made of: the union's arms, a tuple's or mapping's items."""
    arguments = typing.get_args(hint)
    if not arguments:
        return [hint]
    return [leaf for argument in arguments for leaf in _leaves(argument)]


def _record_types() -> list[type]:
    found: list[type] = []
    pending: list[type] = [CanaryReading, CanaryMeasurement]
    while pending:
        kind = pending.pop()
        if kind in found:
            continue
        found.append(kind)
        for hint in typing.get_type_hints(kind).values():
            pending.extend(leaf for leaf in _leaves(hint) if dataclasses.is_dataclass(leaf))
    return found


def _valid_instances() -> dict[str, Any]:
    record = reading()
    built = measurement()
    return {
        "CanaryReading": record,
        "RecordPrincipal": record.principal,
        "LookModels": record.models,
        "ModelTokens": record.tokens[0],
        "QuestionScore": record.result.per_question[0],  # type: ignore[union-attr]
        "Decided": record.result.alarm,  # type: ignore[union-attr]
        "CanaryMeasurement": built,
        "CanaryQuestionScores": built.per_question[0],
        "CanaryScore": built.per_question[0].scores[0],
    }


def test_the_census_reaches_every_type_the_two_records_are_made_of() -> None:
    names = {kind.__name__ for kind in _record_types()}

    assert {
        "CanaryReading", "ScoredReading", "UnscoredReading", "QuestionScore", "LossFigures",
        "Decided", "Unarmed", "MainSide", "RecordPrincipal", "LookModels", "ModelTokens",
        "CanaryMeasurement", "CanaryRun", "CanaryQuestionScores", "CanaryScore",
        "QuestionRates", "MeasurementSummary",
    } <= names  # fmt: skip


def test_the_only_bare_string_fields_are_the_named_closed_or_hashed_values() -> None:
    found = {
        (kind.__name__, name)
        for kind in _record_types()
        for name, hint in typing.get_type_hints(kind).items()
        if any(leaf is str for leaf in _leaves(hint))
    }

    assert found == set(BARE_STR_FIELDS)


@pytest.mark.parametrize(("owner", "field"), sorted(BARE_STR_FIELDS))
def test_every_bare_string_field_refuses_a_sentence(owner: str, field: str) -> None:
    example = _valid_instances()[owner]

    with pytest.raises(ValueError) as raised:
        dataclasses.replace(example, **{field: A_SENTENCE})

    assert A_SENTENCE not in str(raised.value)


def test_every_record_type_is_frozen_and_none_holds_a_mutable_container() -> None:
    mutable = {list, dict, set, typing.Any}
    for kind in _record_types():
        assert kind.__dataclass_params__.frozen, kind.__name__  # type: ignore[attr-defined]
        for name, hint in typing.get_type_hints(kind).items():
            origins = {typing.get_origin(leaf) or leaf for leaf in [hint, *_leaves(hint)]}
            assert not origins & mutable, (kind.__name__, name)
