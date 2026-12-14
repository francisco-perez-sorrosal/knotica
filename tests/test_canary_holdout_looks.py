"""The list of looks ``scripts/canary_holdout_looks.py`` renders, and where the script prints it.

One line for each look, in the looks' order: what the record's "every look so far" is written
from, so that nobody opens a canary record (which holds ids and scores by question) to write it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import test_canary_holdout_numbers as numbers_tests
from knotica.core.records.canary import (
    CanaryReading,
    LookOutcome,
    LookReason,
    Unarmed,
    UnscoredReading,
)
from test_canary_holdout_numbers import TOPIC, quiet, write_vault
from test_canary_records import COMMIT, reading, scored_result

LOOKS_PATH = Path(__file__).resolve().parents[1] / "scripts" / "canary_holdout_looks.py"
AT = f"git:{COMMIT[:8]}"

#: The numbers script, loaded as its own test file loads it.
numbers = numbers_tests.numbers


@pytest.fixture(scope="module")
def looks() -> ModuleType:
    """Load the module as the script does -- `scripts/` is not an importable package."""
    spec = importlib.util.spec_from_file_location("canary_holdout_looks", LOOKS_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def records(*readings: CanaryReading) -> SimpleNamespace:
    """Two sessions of five repeats (looks 1 to 10) and the readings given, as the script holds them."""
    return SimpleNamespace(measurements=tuple(quiet()), readings=readings, skipped=0)


def a_reading(look: int, hour: int, **changes: object) -> CanaryReading:
    return reading(topic=TOPIC, reading_id=f"20261214T{hour}1500Z-1a2b3c4d", look=look, **changes)


def test_every_look_is_listed_in_its_numbers_order_with_who_took_it_and_what_it_gave(
    looks: ModuleType,
) -> None:
    """Date, record kind, principal's kind, commit, outcome and scalar; a reading adds its pairing,
    the alarm it recorded and the conservative loss figure. A look that did not score shows none."""
    failed = a_reading(12, 11, result=UnscoredReading(outcome=LookOutcome.FAILED))

    lines = looks.section(records(failed, a_reading(11, 10))).splitlines()

    assert lines[0] == "every look so far: 12 (2 measurements, 2 readings)"
    assert [line.split(":")[0] for line in lines[1:]] == [f"look {n}" for n in range(1, 13)]
    assert lines[1].startswith(f"look 1: 2026-12-08T10:15:00Z measurement, human, {AT}, scored, ")
    assert lines[6].startswith(f"look 6: 2026-12-09T10:15:00Z measurement, human, {AT}, scored, ")
    assert lines[11] == (
        f"look 11: 2026-12-14T10:15:00Z reading, human, {AT}, scored, scalar 0.800000, "
        "paired with main generation 4, alarm quiet, "
        "detectable loss (upper) 0.050000 (0.100 questions)"
    )
    assert lines[12] == f"look 12: 2026-12-14T11:15:00Z reading, human, {AT}, failed"


def test_a_reading_whose_alarm_was_not_armed_says_why(looks: ModuleType) -> None:
    unarmed = scored_result(alarm=Unarmed(reason=LookReason.NO_BAND, adopted_at=None), loss=None)

    last = looks.section(records(a_reading(11, 10, result=unarmed))).splitlines()[-1]

    assert last.endswith("scalar 0.800000, paired with main generation 4, alarm unarmed (no-band)")


def test_the_records_read_are_counted_by_kind_with_the_readings_that_scored(
    looks: ModuleType,
) -> None:
    failed = a_reading(12, 11, result=UnscoredReading(outcome=LookOutcome.FAILED))

    counted = looks.records_read(records(a_reading(11, 10), failed))

    assert counted == "records read: 2 measurements, 2 readings (1 scored); skipped 0"


def test_the_script_prints_the_list_after_its_numbers(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    assert numbers.main(["--draws", "200", str(folder)]) == 0

    printed = capsys.readouterr().out
    listed = printed.index("every look so far: 10 (2 measurements, 0 readings)")
    assert printed.index("canary holdout numbers") < listed
