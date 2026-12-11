"""Acceptance: a principal that is not a person is refused every act on the instrument.

The instrument is what knowledge is measured against: the golden set and the baseline.
Under the shipped policy a declared ``agent``, ``gate`` or ``policy`` holds every class
but ``instrument``, so these scenarios declare one of them on each instrument unit, at
each entry point that offers it, and read the refusal and everything the call could have
changed from the outside.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.access_calls import (
    dispatch_outcomes,
    error_of,
    home_state,
    instrument_commands,
    instrument_mcp_units,
    call_lane,
    run_command,
    vault_lock_held,
    vault_state,
)
from drivers.entry_points import Declaration
from drivers.vault_history import every_commit

REFUSED_EXIT_STATUS = 6

NOT_A_PERSON = [
    pytest.param(Declaration("agent", "worker-1"), id="agent"),
    pytest.param(Declaration("gate", "loop-gate"), id="gate"),
    pytest.param(Declaration("policy", "nightly"), id="policy"),
    pytest.param(Declaration("agent", "dashboard-helper", "dashboard"), id="agent-via-dashboard"),
]
AN_AGENT = Declaration("agent", "worker-1")

MCP_UNITS = [pytest.param(label, id=label.replace(" ", "-")) for label in instrument_mcp_units()]
COMMANDS = [pytest.param(label, id=label.replace(" ", "-")) for label in instrument_commands()]


# ---------------------------------------------------------------------------
# Over MCP
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("declaration", NOT_A_PERSON)
@pytest.mark.parametrize("label", MCP_UNITS)
def test_an_instrument_act_over_mcp_by_a_principal_that_is_not_a_person_is_refused_naming_unit_class_and_kind(
    label: str, declaration: Declaration, vault_config: Path
) -> None:
    unit = instrument_mcp_units()[label]

    error = error_of(call_lane(unit, declaration))

    assert error.get("code") == "ACCESS_DENIED", error
    assert error.get("retryable") is False, error
    message = str(error.get("message", ""))
    named = [*unit.routed_names, "instrument", str(declaration.kind)]
    assert [word for word in named if word not in message] == [], message
    assert "instrument" in str(error.get("fix", "")), error


@pytest.mark.parametrize("label", MCP_UNITS)
def test_a_refused_instrument_act_over_mcp_leaves_history_files_and_configuration_untouched(
    label: str, vault_config: Path, isolated_home: Path, template_vault: Path
) -> None:
    commits_before = every_commit(template_vault)
    vault_before = vault_state(template_vault)
    home_before = home_state(isolated_home)

    error = error_of(call_lane(instrument_mcp_units()[label], AN_AGENT))

    assert error.get("code") == "ACCESS_DENIED", error
    assert every_commit(template_vault) == commits_before, "a refusal must make no commit"
    assert vault_state(template_vault) == vault_before, "a refusal must change no vault file"
    assert home_state(isolated_home) == home_before, "a refusal must change no configuration"


def test_a_refused_call_is_recorded_in_dispatch_telemetry_as_denied_and_never_as_an_error(
    vault_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = tmp_path / "telemetry"
    monkeypatch.setenv("KNOTICA_TELEMETRY_DIR", str(sink))

    error = error_of(call_lane(instrument_mcp_units()["loop set_baseline"], AN_AGENT))

    assert error.get("code") == "ACCESS_DENIED", error
    outcomes = dispatch_outcomes(sink)
    assert "denied" in outcomes, outcomes
    assert {"error", "ok"} & set(outcomes) == set(), outcomes


@pytest.mark.parametrize("label", MCP_UNITS)
def test_an_instrument_act_over_mcp_is_refused_the_same_way_without_a_configured_vault(
    label: str, unconfigured_env: Path
) -> None:
    home_before = home_state(unconfigured_env)

    error = error_of(call_lane(instrument_mcp_units()[label], AN_AGENT))

    assert error.get("code") == "ACCESS_DENIED", error
    assert home_state(unconfigured_env) == home_before, "a refusal must write no configuration"


def test_an_instrument_act_over_mcp_is_refused_the_same_way_on_a_topic_that_does_not_exist(
    vault_config: Path, template_vault: Path
) -> None:
    vault_before = vault_state(template_vault)

    error = error_of(
        call_lane(instrument_mcp_units("no-such-topic")["loop set_baseline"], AN_AGENT)
    )

    assert error.get("code") == "ACCESS_DENIED", error
    assert vault_state(template_vault) == vault_before


def test_an_instrument_act_over_mcp_is_refused_the_same_way_while_the_vault_is_locked(
    vault_config: Path, template_vault: Path
) -> None:
    with vault_lock_held(template_vault):
        error = error_of(call_lane(instrument_mcp_units()["loop set_baseline"], AN_AGENT))

    assert error.get("code") == "ACCESS_DENIED", error


# ---------------------------------------------------------------------------
# On the command line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("declaration", NOT_A_PERSON[:3])
@pytest.mark.parametrize("label", COMMANDS)
def test_an_instrument_command_by_a_principal_that_is_not_a_person_exits_6_with_one_message_naming_it(
    label: str, declaration: Declaration, vault_config: Path
) -> None:
    unit = instrument_commands()[label]

    completed = run_command(unit.arguments, declaration)

    assert completed.returncode == REFUSED_EXIT_STATUS, completed.stderr
    assert completed.stdout == ""
    assert len(completed.stderr.strip().splitlines()) == 1, completed.stderr
    named = [*unit.named_words, "instrument", str(declaration.kind)]
    assert [word for word in named if word not in completed.stderr] == [], completed.stderr


def test_a_refused_command_writes_nothing_to_standard_output_even_with_json(
    vault_config: Path,
) -> None:
    unit = instrument_commands()["improve freeze"]

    completed = run_command((*unit.arguments, "--json"), AN_AGENT)

    assert completed.returncode == REFUSED_EXIT_STATUS, completed.stderr
    assert completed.stdout == ""


@pytest.mark.parametrize("label", COMMANDS)
def test_a_refused_instrument_command_leaves_history_files_and_configuration_untouched(
    label: str, vault_config: Path, isolated_home: Path, template_vault: Path
) -> None:
    commits_before = every_commit(template_vault)
    vault_before = vault_state(template_vault)
    home_before = home_state(isolated_home)

    completed = run_command(instrument_commands()[label].arguments, AN_AGENT)

    assert completed.returncode == REFUSED_EXIT_STATUS, completed.stderr
    assert every_commit(template_vault) == commits_before, "a refusal must make no commit"
    assert vault_state(template_vault) == vault_before, "a refusal must change no vault file"
    assert home_state(isolated_home) == home_before, "a refusal must change no configuration"


@pytest.mark.parametrize("label", COMMANDS)
def test_an_instrument_command_is_refused_with_status_6_not_3_without_a_configured_vault(
    label: str, unconfigured_env: Path
) -> None:
    completed = run_command(instrument_commands()[label].arguments, AN_AGENT)

    assert completed.returncode == REFUSED_EXIT_STATUS, completed.stderr
    assert completed.stdout == ""
