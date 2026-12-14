"""Behavior of the canary's band, baseline and state in ``knotica.core.band``: closed value
types whose invariants hold where a value is built, a status derived on each read and
never stored, and the one rendering every report shows.
"""

import json
import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from knotica.core.band import (
    CanaryBand,
    CanaryBaseline,
    CanaryInUse,
    CanaryNoBand,
    CanaryStale,
    CanaryState,
    Multiples,
    canary_band_status,
    parse_canary_state,
    render_canary_band,
)

TOPIC = "alpha"
HARNESS = "harness-1"
SET_IN_FORCE = "canary-sha-1"
OTHER_SET = "canary-sha-2"
ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
SPREAD = 0.0123
SPREAD_UPPER = 0.02
MEASUREMENTS = ("20261208T100000Z-aaaaaaaa", "20261208T110000Z-bbbbbbbb")


def _band_fields(**overrides: Any) -> dict[str, Any]:
    return {
        "spread": SPREAD,
        "spread_upper": SPREAD_UPPER,
        "repeats": 5,
        "questions": 12,
        "measurement_ids": MEASUREMENTS,
        "harness_version": HARNESS,
        "judge_samples": 3,
        "canary_manifest_sha": SET_IN_FORCE,
        "adopted_at": ADOPTED_AT,
        "multiples": Multiples(),
        **overrides,
    }


def _baseline_fields(**overrides: Any) -> dict[str, Any]:
    return {
        "scalar": 0.81,
        "baseline_runs": 5,
        "harness_version": HARNESS,
        "judge_samples": 3,
        "canary_manifest_sha": SET_IN_FORCE,
        "baseline_corpus_ref": "c0ffee",
        "measurement_ids": MEASUREMENTS,
        **overrides,
    }


def _band(**overrides: Any) -> CanaryBand:
    return CanaryBand(**_band_fields(**overrides))


def _baseline(**overrides: Any) -> CanaryBaseline:
    return CanaryBaseline(**_baseline_fields(**overrides))


def _state(*, band: CanaryBand | None, baseline: CanaryBaseline | None) -> CanaryState:
    return CanaryState(topic=TOPIC, band=band, baseline=baseline)


def _status(state: CanaryState, canary_manifest_sha: str | None = SET_IN_FORCE) -> Any:
    return canary_band_status(state, canary_manifest_sha=canary_manifest_sha)


# --- the band's invariants, held where it is built ----------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spread", 0.0),
        ("spread", -0.01),
        ("spread", float("nan")),
        ("spread", float("inf")),
        ("spread_upper", float("nan")),
        ("spread_upper", float("inf")),
        ("spread_upper", SPREAD - 0.001),
        ("repeats", 4),
        ("questions", 0),
        ("measurement_ids", ()),
        ("measurement_ids", ("20261208T100000Z-aaaaaaaa", "20261208T100000Z-aaaaaaaa")),
        ("judge_samples", 0),
        ("canary_manifest_sha", ""),
        ("adopted_at", datetime(2026, 12, 8, 10, 30)),
    ],
)
def test_a_canary_band_breaking_an_invariant_is_refused_naming_the_field(
    field: str, value: Any
) -> None:
    with pytest.raises(ValidationError, match=field):
        _band(**{field: value})


def test_a_band_whose_upper_bound_equals_its_spread_is_accepted() -> None:
    assert _band(spread_upper=SPREAD).spread_upper == SPREAD


def test_the_smallest_canary_band_allowed_has_five_repeats_and_one_question() -> None:
    band = _band(repeats=5, questions=1)

    assert (band.repeats, band.questions) == (5, 1)


def test_the_canary_bands_measurement_ids_are_kept_sorted() -> None:
    band = _band(measurement_ids=tuple(reversed(MEASUREMENTS)))

    assert band.measurement_ids == MEASUREMENTS


def test_the_canary_bands_adoption_time_is_held_in_utc() -> None:
    plus_two = timezone(timedelta(hours=2))

    band = _band(adopted_at=datetime(2026, 12, 8, 12, 30, tzinfo=plus_two))

    assert band.adopted_at == ADOPTED_AT
    assert band.adopted_at.utcoffset() == timedelta(0)


def test_a_canary_band_cannot_be_changed() -> None:
    with pytest.raises(ValidationError):
        _band().spread = 0.5  # type: ignore[misc]


# --- the baseline's invariants ------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("scalar", float("nan")),
        ("scalar", float("inf")),
        ("baseline_runs", 0),
        ("judge_samples", 0),
        ("canary_manifest_sha", ""),
        ("baseline_corpus_ref", ""),
        ("measurement_ids", ()),
        ("measurement_ids", ("20261208T100000Z-aaaaaaaa", "20261208T100000Z-aaaaaaaa")),
    ],
)
def test_a_canary_baseline_breaking_an_invariant_is_refused_naming_the_field(
    field: str, value: Any
) -> None:
    with pytest.raises(ValidationError, match=field):
        _baseline(**{field: value})


@pytest.mark.parametrize("missing", ["baseline_runs", "baseline_corpus_ref", "scalar"])
def test_a_canary_baseline_without_its_commit_or_run_count_cannot_be_built(missing: str) -> None:
    fields = _baseline_fields()
    del fields[missing]

    with pytest.raises(ValidationError, match=missing):
        CanaryBaseline(**fields)


# --- the state, and its reading -----------------------------------------------------


def test_a_canary_state_stores_no_status() -> None:
    assert set(CanaryState.model_fields) == {"schema_version", "topic", "band", "baseline"}


def test_a_canary_state_starts_at_schema_version_one_with_neither_band_nor_baseline() -> None:
    state = CanaryState(topic=TOPIC)

    assert (state.schema_version, state.band, state.baseline) == (1, None, None)


def test_a_canary_state_survives_its_own_json() -> None:
    state = _state(band=_band(), baseline=_baseline())

    assert parse_canary_state(state.model_dump_json(), topic=TOPIC) == state


def test_a_state_with_unknown_fields_reads_without_them() -> None:
    raw = json.loads(_state(band=_band(), baseline=_baseline()).model_dump_json())
    raw["added_later"] = {"anything": 1}

    assert parse_canary_state(json.dumps(raw), topic=TOPIC) == _state(
        band=_band(), baseline=_baseline()
    )


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        "[]",
        "null",
        '{"schema_version": 1, "topic": "alpha", "band": {"spread": 0}}',
        '{"schema_version": 2, "topic": "alpha"}',
        '{"schema_version": 1, "topic": "someone-else"}',
    ],
)
def test_a_malformed_canary_state_reads_as_no_band_and_no_baseline_with_a_warning(
    text: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="knotica.core.band"):
        state = parse_canary_state(text, topic=TOPIC)

    assert state == CanaryState(topic=TOPIC)
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


def test_a_band_that_breaks_its_invariant_in_a_stored_state_takes_the_baseline_with_it() -> None:
    raw = json.loads(_state(band=_band(), baseline=_baseline()).model_dump_json())
    raw["band"]["spread_upper"] = 0.001

    state = parse_canary_state(json.dumps(raw), topic=TOPIC)

    assert (state.band, state.baseline) == (None, None)


# --- whether the band applies, derived on each read ---------------------------------


def test_no_canary_band_is_no_band_whatever_the_baseline() -> None:
    assert _status(_state(band=None, baseline=_baseline())) == CanaryNoBand()


def test_a_band_and_baseline_on_the_set_in_force_and_one_instrument_are_in_use() -> None:
    band = _band()

    assert _status(_state(band=band, baseline=_baseline())) == CanaryInUse(band)


def test_a_band_on_another_set_than_the_one_in_force_is_stale_naming_the_set() -> None:
    band = _band(canary_manifest_sha=OTHER_SET)

    assert _status(_state(band=band, baseline=_baseline())) == CanaryStale(band, "canary-set")


def test_no_set_in_force_leaves_the_band_stale_naming_the_set() -> None:
    band = _band()

    status = _status(_state(band=band, baseline=_baseline()), canary_manifest_sha=None)

    assert status == CanaryStale(band, "canary-set")


def test_a_band_with_no_baseline_is_stale_naming_the_baseline() -> None:
    band = _band()

    assert _status(_state(band=band, baseline=None)) == CanaryStale(band, "baseline")


@pytest.mark.parametrize(
    "baseline_overrides",
    [
        {"canary_manifest_sha": OTHER_SET},
        {"harness_version": "harness-2"},
        {"judge_samples": 5},
    ],
)
def test_a_baseline_on_another_set_or_instrument_than_the_band_makes_it_stale_naming_the_baseline(
    baseline_overrides: dict[str, Any],
) -> None:
    band = _band()

    status = _status(_state(band=band, baseline=_baseline(**baseline_overrides)))

    assert status == CanaryStale(band, "baseline")


def test_the_set_is_named_before_the_baseline_when_both_differ() -> None:
    band = _band(canary_manifest_sha=OTHER_SET)

    assert _status(_state(band=band, baseline=None)) == CanaryStale(band, "canary-set")


def test_the_status_follows_the_set_in_force_on_each_read() -> None:
    state = _state(band=_band(), baseline=_baseline())

    assert isinstance(_status(state, SET_IN_FORCE), CanaryInUse)
    assert isinstance(_status(state, OTHER_SET), CanaryStale)
    assert isinstance(_status(state, SET_IN_FORCE), CanaryInUse)


# --- the one rendering --------------------------------------------------------------


def test_no_canary_band_renders_as_its_state_alone() -> None:
    assert render_canary_band(CanaryNoBand()) == {"state": "none"}


def test_a_canary_band_in_use_renders_its_fields_and_never_its_upper_bound() -> None:
    rendered = render_canary_band(CanaryInUse(_band()))

    assert rendered == {
        "state": "in_use",
        "spread": SPREAD,
        "repeats": 5,
        "questions": 12,
        "measurements": list(MEASUREMENTS),
        "harness_version": HARNESS,
        "judge_samples": 3,
        "canary_manifest_sha": SET_IN_FORCE,
        "adopted_at": "2026-12-08T10:30:00Z",
        "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
    }


def test_a_stale_canary_band_renders_the_same_fields_with_the_reason() -> None:
    in_use = render_canary_band(CanaryInUse(_band()))

    stale = render_canary_band(CanaryStale(_band(), "baseline"))

    assert stale == {**in_use, "state": "stale", "reason": "baseline"}
    assert "spread_upper" not in stale
