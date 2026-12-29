"""Acceptance: a person can read every unit's capability class, and how access is decided.

The census in the reference documentation lists every unit of work with exactly one of
the five classes. These scenarios read it from the outside and hold it to the classes
the specification fixes by name, to the closed set of five, and to the published
surface; they also read the documented policy, the refusal's error row and its exit
status.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from drivers.access_calls import published_parameters
from drivers.census import (
    CLASSES,
    SCHEDULED_PASS,
    census_entries,
    documented_policy,
    error_table_row,
    exit_code_meanings,
)

INSTRUMENT_UNITS = {
    "datasets.freeze",
    "golden.save",
    "loop.set_baseline",
    "loop.rebaseline",
    "loop.baseline_policy",
    "loop.adopt_band",
    "cli: improve freeze",
    "cli: improve loop --set-baseline",
    "cli: improve loop --rebaseline",
    "cli: improve loop --baseline-policy",
    "cli: improve loop --fake-scalar",
    "cli: improve loop --adopt-band",
    # Every act on a canary is a person's: generating, freezing, evaluating and measuring it.
    "cli: improve eval --canary --bootstrap",
    "cli: improve freeze --canary",
    "cli: improve eval --canary",
    "cli: improve eval --canary --repeats",
    # The switch that lets the loop act unattended, and the repair's apply, are a person's.
    "loop.autonomy",
    "cli: improve loop --autonomy",
    "vault_health.unattended (apply)",
    "cli: tend doctor unattended --apply",
    # Approving a topic's charter and goal list decides what is measured: a person's act.
    "goals.charter",
    # Approving a vault's charter and creating the catalog are a person's acts too.
    "vault.charter",
    "vault.catalog_create",
    "cli: vault charter approve",
    "cli: vault catalog create",
    # The switch that lets a failed floor refuse a candidate is a person's.
    "floors.switch",
    "cli: improve floors switch",
}

CLASSES_FIXED_BY_NAME = [
    # Staging unreviewed golden candidates and writing the trainset are not the instrument.
    ("datasets.bootstrap", "operate"),
    ("cli: improve eval", "operate"),
    ("curate_example", "write"),
    ("notes.promote", "write"),
    ("datasets.bootstrap_train", "operate"),
    ("cli: improve bootstrap-train", "operate"),
    ("baseline_probe", "write"),
    # The forms of one unit.
    ("loop.cadence (read)", "read"),
    ("loop.cadence (change)", "admin"),
    ("cli: improve loop --once", "operate"),
    ("cli: improve loop --mark-observed", "write"),
    ("cli: improve loop --fake-scalar", "instrument"),
    ("cli: improve loop (watch)", "operate"),
    ("loop.run_once", "operate"),
    ("loop.run_eval", "operate"),
    (SCHEDULED_PASS, "operate"),
    # Commands with no MCP counterpart.
    ("cli: init", "admin"),
    ("cli: desktop install", "admin"),
    ("cli: service install", "admin"),
    ("cli: service uninstall", "admin"),
    ("cli: desktop status", "read"),
    ("cli: service status", "read"),
    ("cli: learn", "read"),
    ("cli: answer", "read"),
    ("cli: mcp", "read"),
    ("cli: tend migrate", "write"),
    ("cli: tend guillotine", "write"),
    ("cli: tend okf export", "write"),
]

LANE_TOOLS = {"learn", "answer", "improve", "fill", "tend"}

ROUTED_VERBS = [
    "datasets",
    "golden",
    "loop",
    "compile",
    "branches",
    "arena",
    "notes",
    "vault_health",
    "create_topic",
    "baseline_probe",
    "metrics_read",
    "prompt_diff",
    "gaps_read",
    "gapfill_discover",
    "review_gap",
    "suggestions_read",
    "suggestions_review",
    "source_ingest_open",
    "source_ingest_submit",
    "session_status",
    "ingest_activity_read",
    "lint_check",
]

NAMED_ACTIONS = [
    *(f"datasets.{a}" for a in ("freeze", "bootstrap", "bootstrap_train", "inventory", "records")),
    "golden.save",
    "golden.load",
    *(f"loop.{a}" for a in ("run_once", "run_eval", "set_baseline", "rebaseline")),
    "loop.baseline_policy",
    *(f"compile.{a}" for a in ("run", "status", "promote")),
    *(f"vault.{a}" for a in ("use", "add", "create", "list")),
]

COMMANDS = [
    "init",
    "desktop install",
    "desktop status",
    "mcp",
    "status",
    "prompt",
    "home",
    "learn",
    "answer",
    "improve eval",
    "improve compile",
    "improve promote",
    "improve bootstrap-train",
    "improve freeze",
    "fill discover",
    "tend doctor",
    "tend doctor repair",
    "tend okf check",
    "tend okf export",
    "tend okf repair",
    "tend migrate",
    "tend guillotine",
    "service install",
    "service uninstall",
    "service status",
]

IMPROVE_LOOP_MODES = ["--once", "--set-baseline", "--rebaseline", "--baseline-policy"]


def census() -> dict[str, str]:
    return dict(census_entries())


# ---------------------------------------------------------------------------
# Exactly one class, out of five
# ---------------------------------------------------------------------------


def test_every_unit_in_the_census_is_listed_once() -> None:
    listed = Counter(unit for unit, _ in census_entries())

    assert {unit: n for unit, n in listed.items() if n > 1} == {}


def test_every_class_in_the_census_is_one_of_the_five() -> None:
    outside = {unit: cls for unit, cls in census_entries() if cls not in CLASSES}

    assert outside == {}


def test_the_instrument_units_are_exactly_the_hand_set_baselines_the_golden_freeze_and_save_and_the_canarys_acts() -> (
    None
):
    instrument = {unit for unit, cls in census_entries() if cls == "instrument"}

    assert instrument == INSTRUMENT_UNITS


@pytest.mark.parametrize(("unit", "expected"), CLASSES_FIXED_BY_NAME)
def test_the_census_gives_each_named_unit_the_class_its_effect_calls_for(
    unit: str, expected: str
) -> None:
    assert census().get(unit) == expected


def test_a_lane_tool_has_no_class_of_its_own() -> None:
    assert LANE_TOOLS & set(census()) == set()


# ---------------------------------------------------------------------------
# Every unit is listed
# ---------------------------------------------------------------------------


def test_every_published_tool_that_is_not_a_lane_is_in_the_census_itself_or_by_its_actions(
    isolated_home: Path,
) -> None:
    units = set(census())
    tools = set(published_parameters()) - LANE_TOOLS

    unlisted = {
        t for t in tools if t not in units and not any(u.startswith(f"{t}.") for u in units)
    }
    assert unlisted == set()


@pytest.mark.parametrize("verb", ROUTED_VERBS)
def test_every_verb_a_lane_routes_to_is_in_the_census_itself_or_by_its_actions(verb: str) -> None:
    units = set(census())

    assert verb in units or any(unit.startswith(f"{verb}.") for unit in units), verb


@pytest.mark.parametrize("unit", NAMED_ACTIONS)
def test_every_named_action_is_in_the_census(unit: str) -> None:
    assert unit in census()


@pytest.mark.parametrize("command", COMMANDS)
def test_every_command_is_in_the_census(command: str) -> None:
    assert f"cli: {command}" in census()


@pytest.mark.parametrize("mode", IMPROVE_LOOP_MODES)
def test_every_mode_of_improve_loop_is_in_the_census_on_its_own(mode: str) -> None:
    assert f"cli: improve loop {mode}" in census()


# ---------------------------------------------------------------------------
# The policy and the refusal, as documented
# ---------------------------------------------------------------------------


def test_the_documented_policy_grants_a_person_everything_and_no_other_kind_the_instrument() -> (
    None
):
    not_the_instrument = frozenset(CLASSES - {"instrument"})

    assert documented_policy() == {
        "human": frozenset(CLASSES),
        "agent": not_the_instrument,
        "gate": not_the_instrument,
        "policy": not_the_instrument,
    }


def test_the_error_table_has_an_access_denied_row_with_a_fix() -> None:
    row = error_table_row("ACCESS_DENIED")

    assert row is not None, "the error envelope table must list ACCESS_DENIED"
    meaning, fix = row
    assert meaning.strip() and fix.strip(), row


def test_the_exit_codes_list_status_6_for_a_refusal() -> None:
    meanings = exit_code_meanings()

    assert 6 in meanings, sorted(meanings)
