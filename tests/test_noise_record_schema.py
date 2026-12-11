"""Behavior of the noise measurement record (``knotica.core.records.noise``).

A record is built from kept scores the way the repeat run builds it: the numbers it
reports come from ``core.noise_stats``, the record only holds them. The tests pin the
parse-once boundary (every invariant has a refusal), the round trip, the twelve-field
summary, the path, the identity, and that the vault constitution lists every field.
"""

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import knotica.core.records as records
from knotica.core.noise_stats import (
    RepeatScores,
    accuracy_flip_rate,
    answer_change_rate,
    citation_flip_rate,
    flip_rate,
    regrade_flip_rate,
    summarize,
    topic_flip_rate,
    variance_shares,
)
from knotica.core.records import (
    NOISE_SCHEMA_VERSION,
    NoiseMeasurement,
    NoiseQuestion,
    NoiseRun,
    NoiseScore,
    RecordParseError,
    new_measurement_id,
)

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "vault-template" / "SCHEMA.md"
MEASUREMENT_ID = "20261207T232627Z-1a2b3c4d"
SCALARS = (0.90, 0.92, 0.91)
COSTS = (1.0, 1.25, 1.5)
# question -> (accuracy, citation validity, quality, answer) in each of three repeats
KEPT = {
    "golden-0001": [(1.0, 1.0, 1.0, "same"), (1.0, 1.0, 1.0, "same"), (1.0, 1.0, 1.0, "same")],
    "golden-0002": [(0.5, 1.0, 0.6, "a"), (0.5, 1.0, 0.6, "a"), (1.0, 0.5, 0.9, "b")],
}
TWELVE_SUMMARY_FIELDS = {
    "measurement_id",
    "recorded_at",
    "corpus_ref",
    "harness_version",
    "golden_manifest_sha",
    "questions",
    "repeats_asked",
    "repeats",
    "stopped_reason",
    "spread",
    "mean_scalar",
    "cost_usd",
}


def build_measurement(*, repeats_asked: int = 3, stopped_reason: str | None = None):
    """A record computed from the kept scores, as the repeat run computes it."""
    qualities = tuple(tuple(score[2] for score in kept) for kept in KEPT.values())
    spread = summarize(RepeatScores(scalars=SCALARS, qualities=qualities))
    questions = tuple(_question(name, kept) for name, kept in KEPT.items())
    shares = variance_shares(qualities)
    return NoiseMeasurement(
        measurement_id=MEASUREMENT_ID,
        topic="memory-core",
        corpus_ref="git:0123456789abcdef0123456789abcdef01234567",
        harness_version="h-1",
        golden_manifest_sha="f" * 64,
        questions=len(questions),
        repeats_asked=repeats_asked,
        repeats=len(SCALARS),
        stopped_reason=stopped_reason,
        runs=tuple(NoiseRun(scalar=s, cost_usd=c) for s, c in zip(SCALARS, COSTS, strict=True)),
        per_question=tuple(
            _with_share(question, share) for question, share in zip(questions, shares, strict=True)
        ),
        mean_scalar=spread.mean_scalar,
        pooled_spread=spread.pooled_spread,
        spread_of_runs=spread.spread_of_runs,
        independence_check=spread.independence_check,
        spread=spread.spread,
        flip_rate=topic_flip_rate([q.flip_rate for q in questions]),
        cost_usd=sum(COSTS),
    )


def _question(name: str, kept: list[tuple[float, float, float, str]]) -> NoiseQuestion:
    accuracies = [k[0] for k in kept]
    answers = [k[3] for k in kept]
    return NoiseQuestion(
        id=name,
        scores=tuple(
            NoiseScore(qa_accuracy=a, citation_validity=c, quality=q, answer=text)
            for a, c, q, text in kept
        ),
        flip_rate=flip_rate([k[2] for k in kept]),
        accuracy_flip_rate=accuracy_flip_rate(accuracies),
        citation_flip_rate=citation_flip_rate([k[1] for k in kept]),
        answer_change_rate=answer_change_rate(answers),
        regrade_flip_rate=regrade_flip_rate(answers, accuracies),
        variance_share=None,
    )


def _with_share(question: NoiseQuestion, share: float | None) -> NoiseQuestion:
    return NoiseQuestion(**{**question.__dict__, "variance_share": share})


def payload_of(record: NoiseMeasurement) -> dict[str, Any]:
    return json.loads(record.to_json())


# ---------------------------------------------------------------------------
# The record and its round trip
# ---------------------------------------------------------------------------


def test_a_record_built_from_kept_scores_round_trips_through_its_json() -> None:
    record = build_measurement()

    assert NoiseMeasurement.from_json(record.to_json()) == record


def test_a_run_stopped_early_round_trips_with_its_reason() -> None:
    record = build_measurement(repeats_asked=5, stopped_reason="the confirmed amount was reached")

    parsed = NoiseMeasurement.from_json(record.to_json())

    assert (parsed.repeats, parsed.repeats_asked) == (3, 5)
    assert parsed.stopped_reason == "the confirmed amount was reached"


def test_the_numbers_a_record_reports_are_the_ones_its_kept_scores_give() -> None:
    parsed = NoiseMeasurement.from_json(build_measurement().to_json())
    qualities = tuple(tuple(s.quality for s in q.scores) for q in parsed.per_question)

    expected = summarize(
        RepeatScores(scalars=tuple(r.scalar for r in parsed.runs), qualities=qualities)
    )

    assert (parsed.mean_scalar, parsed.pooled_spread, parsed.spread_of_runs, parsed.spread) == (
        expected.mean_scalar,
        expected.pooled_spread,
        expected.spread_of_runs,
        expected.spread,
    )
    assert parsed.independence_check == expected.independence_check


def test_a_questions_share_of_variance_is_kept_and_may_be_null() -> None:
    payload = payload_of(build_measurement())
    assert [q["variance_share"] for q in payload["per_question"]] == [0.0, 1.0]
    payload["per_question"][1]["variance_share"] = None

    parsed = NoiseMeasurement.from_json(json.dumps(payload))

    assert [q.variance_share for q in parsed.per_question] == [0.0, None]


def test_an_unknown_field_at_any_level_is_tolerated_and_dropped() -> None:
    payload = payload_of(build_measurement())
    payload["a_later_field"] = {"x": 1}
    payload["runs"][0]["a_later_field"] = 2
    payload["per_question"][0]["a_later_field"] = 3
    payload["per_question"][0]["scores"][0]["a_later_field"] = 4

    parsed = NoiseMeasurement.from_json(json.dumps(payload))

    assert parsed == build_measurement()


def test_the_schema_version_is_one() -> None:
    assert NOISE_SCHEMA_VERSION == 1
    assert payload_of(build_measurement())["schema_version"] == 1


# ---------------------------------------------------------------------------
# The invariants: every one is refused, at the boundary and at construction
# ---------------------------------------------------------------------------


def _drop_last_run(payload: dict[str, Any]) -> None:
    payload["runs"].pop()


def _drop_a_score(payload: dict[str, Any]) -> None:
    payload["per_question"][1]["scores"].pop()


def _drop_a_question(payload: dict[str, Any]) -> None:
    payload["per_question"].pop()


def _one_repeat_only(payload: dict[str, Any]) -> None:
    payload.update(repeats=1, stopped_reason="a request failed")
    payload["runs"] = payload["runs"][:1]
    for question in payload["per_question"]:
        question["scores"] = question["scores"][:1]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        pytest.param(
            lambda p: p.update(repeats=4), "repeats must be between", id="more-than-asked"
        ),
        pytest.param(_one_repeat_only, "repeats must be between", id="fewer-than-two"),
        pytest.param(_drop_last_run, "runs must hold 3 repeats", id="runs-differ-from-repeats"),
        pytest.param(_drop_a_score, "must hold 3 scores", id="scores-differ-from-repeats"),
        pytest.param(_drop_a_question, "questions must count", id="questions-differ-from-kept"),
        pytest.param(
            lambda p: p.update(stopped_reason="why"),
            "stopped_reason must be null",
            id="reason-though-every-repeat-was-kept",
        ),
        pytest.param(
            lambda p: p.update(repeats_asked=5),
            "stopped_reason must name why",
            id="no-reason-though-repeats-are-missing",
        ),
        pytest.param(
            lambda p: p.update(measurement_id="2026-12-07-abc"),
            "measurement_id must be",
            id="a-malformed-identity",
        ),
        pytest.param(
            lambda p: p.update(schema_version=0), "schema_version", id="a-version-below-one"
        ),
    ],
)
def test_a_record_that_breaks_an_invariant_is_refused_at_the_boundary(
    mutate: Any, message: str
) -> None:
    payload = payload_of(build_measurement())
    mutate(payload)

    with pytest.raises(RecordParseError, match=message):
        NoiseMeasurement.from_json(json.dumps(payload))


def test_a_record_that_breaks_an_invariant_cannot_be_constructed() -> None:
    kept = build_measurement()

    with pytest.raises(ValueError, match="repeats must be between"):
        NoiseMeasurement(**{**kept.__dict__, "repeats": 4})


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        pytest.param(lambda p: p.pop("spread"), "missing required field 'spread'", id="missing"),
        pytest.param(
            lambda p: p.update(repeats="3"), "'repeats' must be an integer", id="a-string-count"
        ),
        pytest.param(
            lambda p: p.update(spread="wide"), "'spread' must be a number", id="a-string-number"
        ),
        pytest.param(
            lambda p: p.update(runs={}), "'runs' must be an array", id="runs-not-an-array"
        ),
        pytest.param(
            lambda p: p.update(independence_check="maybe"),
            "independence_check",
            id="an-unknown-check",
        ),
        pytest.param(
            lambda p: p["per_question"][0]["scores"][0].pop("answer"),
            "missing required field 'answer'",
            id="a-score-without-its-answer",
        ),
    ],
)
def test_a_record_with_a_missing_or_mistyped_field_is_refused(mutate: Any, message: str) -> None:
    payload = payload_of(build_measurement())
    mutate(payload)

    with pytest.raises(RecordParseError, match=message):
        NoiseMeasurement.from_json(json.dumps(payload))


@pytest.mark.parametrize("text", ["", "not json", "[]", "3"])
def test_text_that_is_not_a_json_object_is_refused(text: str) -> None:
    with pytest.raises(RecordParseError):
        NoiseMeasurement.from_json(text)


# ---------------------------------------------------------------------------
# What a listing shows, and where the record lives
# ---------------------------------------------------------------------------


def test_the_summary_has_exactly_the_twelve_fields_a_listing_shows() -> None:
    summary = build_measurement().summary()

    assert set(summary) == TWELVE_SUMMARY_FIELDS
    assert summary["spread"] == build_measurement().spread
    assert summary["cost_usd"] == pytest.approx(3.75)


def test_a_measurement_was_recorded_at_the_instant_its_identity_names() -> None:
    assert build_measurement().summary()["recorded_at"] == "2026-12-07T23:26:27Z"


def test_a_record_lives_in_the_topics_noise_folder_under_its_identity() -> None:
    assert build_measurement().record_path == f"memory-core/.knotica/noise/{MEASUREMENT_ID}.json"


# ---------------------------------------------------------------------------
# Identity: the clock and the randomness are injected
# ---------------------------------------------------------------------------


def test_an_identity_is_the_utc_time_and_eight_hex_from_the_injected_sources() -> None:
    clock = lambda: datetime(2026, 12, 7, 23, 26, 27, tzinfo=UTC)  # noqa: E731

    assert new_measurement_id(clock, lambda n: bytes.fromhex("1a2b3c4d")[:n]) == MEASUREMENT_ID


def test_a_clock_in_another_zone_is_read_in_utc() -> None:
    zone = timezone(timedelta(hours=-8))
    clock = lambda: datetime(2026, 12, 7, 15, 26, 27, tzinfo=zone)  # noqa: E731

    assert new_measurement_id(clock, lambda n: bytes(n)).startswith("20261207T232627Z-")


def test_a_clock_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        new_measurement_id(lambda: datetime(2026, 12, 7, 23, 26, 27), lambda n: bytes(n))


def test_a_source_of_randomness_of_the_wrong_length_is_refused() -> None:
    clock = lambda: datetime(2026, 12, 7, 23, 26, 27, tzinfo=UTC)  # noqa: E731

    with pytest.raises(ValueError, match="measurement_id must be"):
        new_measurement_id(clock, lambda n: bytes(n + 1))


# ---------------------------------------------------------------------------
# The public surface and the constitution
# ---------------------------------------------------------------------------


def test_the_records_package_exports_the_noise_family() -> None:
    exported = {
        "NOISE_SCHEMA_VERSION",
        "NoiseMeasurement",
        "NoiseQuestion",
        "NoiseRun",
        "NoiseScore",
        "new_measurement_id",
    }

    assert exported <= set(records.__all__)


def documented_fields_by_table(section: str) -> list[set[str]]:
    """The backticked first-column names of each table in the section, in document order."""
    tables = [block for block in section.split("\n\n") if block.lstrip().startswith("| Field")]
    return [set(re.findall(r"^\| `(\w+)` \|", table, re.MULTILINE)) for table in tables]


def test_the_vault_constitution_lists_every_field_of_the_record_at_its_own_level() -> None:
    constitution = SCHEMA_PATH.read_text(encoding="utf-8")
    section = constitution.split("### 6. Noise measurement", 1)[1]
    payload = payload_of(build_measurement())
    per_question = payload["per_question"][0]
    record_levels = [
        set(payload),
        set(per_question),
        set(payload["runs"][0]),
        set(per_question["scores"][0]),
    ]

    assert documented_fields_by_table(section)[:4] == record_levels
