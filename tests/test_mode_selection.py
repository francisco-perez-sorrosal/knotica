"""Which unit a moded command is: the order its mode flags are read in, pinned as it stands.

``tests/test_capability_classification.py::INVOCATIONS`` pins the unit of each ordinary invocation.
This file pins what that list cannot reach: the argparse tree refuses two loop mode flags typed
together, so the order the flags are read in is observable only on a namespace built by hand.
"""

from __future__ import annotations

import argparse

import pytest

from knotica.cli import (
    COMMAND_PATH_DEST,
    LOOP_COMMAND,
    LOOP_MODE_FLAGS,
    MODE_SELECTION,
    ModeRow,
    SUPPLIED_READING_FLAG,
    build_parser,
    command_unit,
)
from knotica.core.capabilities import CLASSIFICATION, WATCH_MODE, CommandUnit

LOOP_FLAGS = (SUPPLIED_READING_FLAG, *LOOP_MODE_FLAGS)


def _namespace(command: str, **given: object) -> argparse.Namespace:
    """A namespace as the parser leaves it: every mode flag of the two moded commands, unset."""
    unset: dict[str, object] = {
        flag.removeprefix("--").replace("-", "_"): None for flag in LOOP_FLAGS
    }
    unset.update(repeats=None, confirm_usd=None, bootstrap=False, canary=False)
    return argparse.Namespace(**{COMMAND_PATH_DEST: command, **unset, **given})


def _loop(**given: object) -> CommandUnit:
    return command_unit(_namespace(LOOP_COMMAND, **given))


def _eval(**given: object) -> CommandUnit:
    return command_unit(_namespace("improve eval", **given))


def test_improve_loop_with_no_mode_flag_is_the_watch():
    assert _loop() == CommandUnit(LOOP_COMMAND, WATCH_MODE)


@pytest.mark.parametrize("flag", LOOP_MODE_FLAGS)
def test_the_supplied_reading_is_read_before_each_of_the_loops_mode_flags(flag: str):
    given = {
        flag.removeprefix("--").replace("-", "_"): 1,
        SUPPLIED_READING_FLAG.removeprefix("--").replace("-", "_"): 0.9,
    }

    assert _loop(**given) == CommandUnit(LOOP_COMMAND, SUPPLIED_READING_FLAG)


@pytest.mark.parametrize(
    ("earlier", "later"),
    list(zip(LOOP_MODE_FLAGS, LOOP_MODE_FLAGS[1:], strict=False)),
    ids=lambda flag: flag,
)
def test_the_first_of_two_loop_mode_flags_in_the_tables_order_wins(earlier: str, later: str):
    given = {flag.removeprefix("--").replace("-", "_"): 1 for flag in (later, earlier)}

    assert _loop(**given) == CommandUnit(LOOP_COMMAND, earlier)


@pytest.mark.parametrize("flag", LOOP_FLAGS)
def test_a_loop_flag_given_as_zero_point_zero_counts_as_given(flag: str):
    given = {flag.removeprefix("--").replace("-", "_"): 0.0}

    assert _loop(**given) == CommandUnit(LOOP_COMMAND, flag)


def test_a_loop_flag_given_as_false_does_not_count_as_given():
    assert _loop(once=False) == CommandUnit(LOOP_COMMAND, WATCH_MODE)


def test_repeats_given_as_zero_counts_as_given():
    assert _eval(repeats=0) == CommandUnit("improve eval", "--repeats")


def test_a_confirmed_amount_of_zero_point_zero_alone_is_not_a_mode():
    assert _eval(confirm_usd=0.0) == CommandUnit("improve eval")


def test_repeats_with_the_bootstrap_is_still_the_repeat_unit():
    assert _eval(repeats=5, bootstrap=True) == CommandUnit("improve eval", "--repeats")


def test_the_canary_with_repeats_is_read_before_the_bootstrap_typed_beside_them():
    assert _eval(canary=True, bootstrap=True, repeats=5) == CommandUnit(
        "improve eval", "--canary --repeats"
    )


def test_the_canary_flag_alone_or_with_repeats_or_the_bootstrap_is_a_unit_of_its_own():
    assert (
        _eval(canary=True),
        _eval(canary=True, repeats=5),
        _eval(canary=True, bootstrap=True),
    ) == (
        CommandUnit("improve eval", "--canary"),
        CommandUnit("improve eval", "--canary --repeats"),
        CommandUnit("improve eval", "--canary --bootstrap"),
    )


def test_the_canary_flag_makes_the_freeze_a_unit_of_its_own():
    assert command_unit(_namespace("improve freeze", canary=True)) == CommandUnit(
        "improve freeze", "--canary"
    )


def test_a_command_with_no_modes_is_its_own_unit_whatever_flags_the_namespace_holds():
    namespace = _namespace("improve freeze", repeats=5, once=True)

    assert command_unit(namespace) == CommandUnit("improve freeze")


def test_a_flag_typed_before_the_subcommand_does_not_change_the_evaluations_unit():
    root, _ = build_parser()

    parsed = root.parse_args(["improve", "--quiet", "eval", "--topic", "t", "--repeats", "5"])

    assert command_unit(parsed) == CommandUnit("improve eval", "--repeats")


def test_the_supplied_reading_typed_with_a_loop_mode_names_its_own_unit_on_the_parsed_tree():
    root, _ = build_parser()

    parsed = root.parse_args(
        ["improve", "loop", "--topic", "t", "--set-baseline", "0.5", "--fake-scalar", "0.0"]
    )

    assert command_unit(parsed) == CommandUnit(LOOP_COMMAND, SUPPLIED_READING_FLAG)


# --- the table the choice is made from -------------------------------------------------------


def test_the_table_holds_the_evaluations_rows_the_freezes_the_supplied_reading_each_loop_mode_and_the_repairs_apply():
    assert MODE_SELECTION == (
        ModeRow("improve eval", ("--canary", "--repeats"), "--canary --repeats"),
        ModeRow("improve eval", ("--canary", "--bootstrap"), "--canary --bootstrap"),
        ModeRow("improve eval", ("--canary",), "--canary"),
        ModeRow("improve eval", ("--repeats",), "--repeats"),
        ModeRow("improve freeze", ("--canary",), "--canary"),
        ModeRow(LOOP_COMMAND, ("--fake-scalar",), "--fake-scalar"),
        *(ModeRow(LOOP_COMMAND, (flag,), flag) for flag in LOOP_MODE_FLAGS),
        ModeRow("tend doctor unattended", ("--apply",), "--apply"),
    )


def test_every_row_of_the_table_names_a_unit_the_classification_holds():
    units = {CommandUnit(row.command, row.mode) for row in MODE_SELECTION}

    assert units <= set(CLASSIFICATION)


def test_the_tables_rows_are_distinct():
    assert len(set(MODE_SELECTION)) == len(MODE_SELECTION)
