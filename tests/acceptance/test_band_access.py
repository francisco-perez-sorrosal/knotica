"""Acceptance: measuring is anyone's act; putting a measurement into use is a person's.

The repeat mode is a unit of class ``operate``, which every principal kind holds; putting
measurements into use is a unit of class ``instrument``, refused to an ``agent``, a
``gate`` and a ``policy`` at each entry point's edge. These scenarios read the census
and the reference documentation, and declare a principal that is not a person on the
adoption over MCP and on the command line.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from drivers.access_calls import dispatch_outcomes, error_of
from drivers.bands import (
    adopt_from_cli,
    adopt_over_mcp,
    band_returned,
    measured_topic,
    take_band_out_of_use_over_mcp,
    tracked_state,
)
from drivers.census import REFERENCE, census_entries
from drivers.entry_points import Declaration, run_cli
from drivers.scripted_models import ScriptedModels

REFUSED_EXIT_STATUS = 6

NOT_A_PERSON = [
    pytest.param(Declaration("agent", "worker-1"), id="agent"),
    pytest.param(Declaration("gate", "loop-gate"), id="gate"),
    pytest.param(Declaration("policy", "nightly"), id="policy"),
]


# ---------------------------------------------------------------------------
# The census
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("cli: improve eval --repeats", "operate"),
        ("loop.adopt_band", "instrument"),
        ("cli: improve loop --adopt-band", "instrument"),
    ],
)
def test_the_census_classes_the_repeat_mode_as_operate_and_the_adoption_as_instrument(
    unit: str, expected: str
) -> None:
    assert dict(census_entries()).get(unit) == expected


def test_the_census_lists_116_units_of_which_12_are_instrument() -> None:
    classes = Counter(cls for _, cls in census_entries())

    assert (sum(classes.values()), classes["instrument"]) == (116, 12)


# ---------------------------------------------------------------------------
# The documentation and the help
# ---------------------------------------------------------------------------

DOCUMENTED_FLAGS = [
    "--adopt-band",
    "--baseline-from",
    "--better-multiple",
    "--worse-multiple",
    "--alarm-multiple",
]


@pytest.mark.parametrize("flag", DOCUMENTED_FLAGS)
def test_the_reference_documents_each_flag_of_the_adoption(flag: str) -> None:
    assert flag in REFERENCE.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["adopt_band", "noise-record", "band-adopt"])
def test_the_reference_names_the_adoption_action_and_the_two_new_operations(name: str) -> None:
    assert name in REFERENCE.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("flag", "default"),
    [
        ("--baseline-from", "keep"),
        ("--better-multiple", "2"),
        ("--worse-multiple", "2"),
        ("--alarm-multiple", "3"),
    ],
)
def test_the_help_of_improve_loop_states_each_adoption_flag_with_its_default(
    flag: str, default: str, isolated_home: Path
) -> None:
    help_text = run_cli("improve", "loop", "--help").stdout

    entry = _help_entry(help_text, flag)
    assert entry, f"improve loop --help does not list {flag}"
    assert default in entry, entry


def test_the_help_of_improve_loop_lists_the_adoption_mode(isolated_home: Path) -> None:
    assert _help_entry(run_cli("improve", "loop", "--help").stdout, "--adopt-band")


def test_the_reference_says_what_the_plus_minus_beside_a_scalar_means() -> None:
    text = REFERENCE.read_text(encoding="utf-8")

    assert "±" in text
    assert "confidence interval" in text


def test_the_reference_no_longer_lists_a_pass_replacing_a_hand_set_baseline_as_known_debt() -> None:
    lines = REFERENCE.read_text(encoding="utf-8").splitlines()

    assert [line for line in lines if "td-086" in line and "known debt" in line] == []


def _help_entry(help_text: str, flag: str) -> str:
    """The help line of ``flag`` with its wrapped continuation lines, joined."""
    entry: list[str] = []
    for line in help_text.splitlines():
        stripped = line.strip()
        if entry and (stripped.startswith("-") or not stripped):
            break
        if entry or stripped.startswith(flag):
            entry.append(stripped)
    return " ".join(entry)


# ---------------------------------------------------------------------------
# Refused to a principal that is not a person
# ---------------------------------------------------------------------------


@pytest.fixture
def measurement_id(vault_config: Path, template_vault: Path) -> str:
    _, _, measurement = measured_topic(ScriptedModels({}), template_vault)
    return measurement.measurement_id


@pytest.mark.parametrize("declaration", NOT_A_PERSON)
def test_putting_a_measurement_into_use_over_mcp_by_a_principal_that_is_not_a_person_is_refused(
    declaration: Declaration, measurement_id: str, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    error = error_of(adopt_over_mcp([measurement_id], declaration=declaration))

    assert error.get("code") == "ACCESS_DENIED", error
    assert error.get("retryable") is False, error
    message = str(error.get("message", ""))
    assert "instrument" in message and str(declaration.kind) in message, message
    assert tracked_state(template_vault) == before


def test_a_refused_adoption_over_mcp_is_recorded_in_dispatch_telemetry_as_denied(
    measurement_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = tmp_path / "telemetry"
    monkeypatch.setenv("KNOTICA_TELEMETRY_DIR", str(sink))

    error = error_of(adopt_over_mcp([measurement_id], declaration=Declaration("agent", "worker-1")))

    assert error.get("code") == "ACCESS_DENIED", error
    outcomes = dispatch_outcomes(sink)
    assert "denied" in outcomes, outcomes
    assert {"error", "ok"} & set(outcomes) == set(), outcomes


@pytest.mark.parametrize("declaration", NOT_A_PERSON)
def test_putting_a_measurement_into_use_on_the_command_line_by_a_principal_that_is_not_a_person_exits_6(
    declaration: Declaration, measurement_id: str, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    run = adopt_from_cli(
        ScriptedModels({}), template_vault, [measurement_id], declaration=declaration
    )

    assert run.exit_code == REFUSED_EXIT_STATUS, run.stderr
    assert run.stdout == ""
    assert "instrument" in run.stderr and str(declaration.kind) in run.stderr, run.stderr
    assert tracked_state(template_vault) == before


def test_a_person_declared_explicitly_may_put_a_measurement_into_use(
    measurement_id: str, template_vault: Path
) -> None:
    result = adopt_over_mcp([measurement_id], declaration=Declaration("human", "owner"))

    assert not result.is_error, result.payload


@pytest.fixture
def band_in_use(measurement_id: str) -> str:
    band_returned(adopt_over_mcp([measurement_id]))
    return measurement_id


@pytest.mark.parametrize("declaration", NOT_A_PERSON)
def test_taking_a_band_out_of_use_over_mcp_by_a_principal_that_is_not_a_person_is_refused(
    declaration: Declaration, band_in_use: str, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    error = error_of(take_band_out_of_use_over_mcp(declaration))

    assert error.get("code") == "ACCESS_DENIED", error
    assert error.get("retryable") is False, error
    assert tracked_state(template_vault) == before


@pytest.mark.parametrize("declaration", NOT_A_PERSON)
def test_taking_a_band_out_of_use_on_the_command_line_by_a_principal_that_is_not_a_person_exits_6(
    declaration: Declaration, band_in_use: str, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    run = adopt_from_cli(ScriptedModels({}), template_vault, ["none"], declaration=declaration)

    assert run.exit_code == REFUSED_EXIT_STATUS, run.stderr
    assert run.stdout == ""
    assert tracked_state(template_vault) == before
