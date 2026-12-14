"""One moment, one written form, in every record and report of the canary.

The band stores the time it was put into use as ``2026-12-01T08:30:00Z`` (the form its model
writes for a UTC moment), the report's band prints it so, and a reading's recorded alarm must write the same
moment with the same characters: a person or a script compares the two as text. The reading's
parser still accepts both spellings of a UTC moment, since older records may carry either.
"""

import json
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from test_canary_records import ADOPTED, decided, reading, scored_result, wire

from knotica.core.band import CanaryBand, CanaryInUse, Multiples, render_canary_band
from knotica.core.records.canary import CanaryReading, LookReason, Unarmed

MOMENT = "2026-12-01T08:30:00Z"
MICROSECONDS = datetime(2026, 12, 1, 8, 30, 0, 652538, tzinfo=UTC)
MICROSECONDS_TEXT = "2026-12-01T08:30:00.652538Z"


def alarm_of(record: CanaryReading) -> dict[str, Any]:
    return wire(record)["alarm"]


def band_adopted_at(moment: datetime) -> str:
    """The moment as the report's band prints it, from a band built the way the adoption does."""
    band = CanaryBand(
        spread=0.01,
        spread_upper=0.02,
        repeats=5,
        questions=3,
        measurement_ids=("20261201T080000Z-aaaaaaaa",),
        harness_version="h-1",
        judge_samples=3,
        canary_manifest_sha="f" * 64,
        adopted_at=moment,
        multiples=Multiples(),
    )
    report = render_canary_band(CanaryInUse(band))
    return str(report["adopted_at"])


def test_a_decided_alarm_writes_the_band_s_moment_with_the_band_s_characters() -> None:
    assert alarm_of(reading())["adopted_at"] == MOMENT == band_adopted_at(ADOPTED)


def test_the_two_forms_agree_for_a_moment_with_microseconds() -> None:
    record = reading(scored_result(alarm=decided(adopted_at=MICROSECONDS)))

    assert alarm_of(record)["adopted_at"] == MICROSECONDS_TEXT
    assert band_adopted_at(MICROSECONDS) == MICROSECONDS_TEXT


def test_a_moment_given_in_another_zone_is_written_in_utc_with_a_z() -> None:
    elsewhere = datetime(2026, 12, 1, 10, 30, tzinfo=timezone(timedelta(hours=2)))

    record = reading(scored_result(alarm=decided(adopted_at=elsewhere)))

    assert alarm_of(record)["adopted_at"] == MOMENT


def test_an_unarmed_alarm_writes_the_moment_it_carries_the_same_way() -> None:
    result = scored_result(alarm=Unarmed(reason=LookReason.UNPAIRED, adopted_at=ADOPTED), loss=None)

    assert alarm_of(reading(result))["adopted_at"] == MOMENT


@pytest.mark.parametrize("spelling", ["2026-12-01T08:30:00Z", "2026-12-01T08:30:00+00:00"])
def test_the_parser_accepts_either_spelling_and_reads_one_moment(spelling: str) -> None:
    data = wire(reading())
    data["alarm"]["adopted_at"] = spelling

    parsed = CanaryReading.from_json(json.dumps(data))

    assert parsed.result.alarm.adopted_at == ADOPTED  # type: ignore[union-attr]


def test_a_record_written_with_the_old_spelling_is_rewritten_with_the_one_form() -> None:
    data = wire(reading())
    data["alarm"]["adopted_at"] = "2026-12-01T08:30:00+00:00"

    parsed = CanaryReading.from_json(json.dumps(data))

    assert alarm_of(parsed)["adopted_at"] == MOMENT
