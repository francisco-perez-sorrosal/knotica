"""``knotica improve session`` reached through the real ``knotica`` entry point.

The group's own cases (``test_cli_work_session*.py``) parse through a stand-in lane. These hold what
only the real wiring adds: the group is a member of the ``improve`` lane, the three commands are
three units of the census with the classes the design gives them, the access decision is made at
the entry point's edge before the module is entered, and no top-level command is added.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.vault import git_head_sha, run_git

import knotica.cli as cli_mod
from knotica.cli.common import EXIT_ACCESS_DENIED
from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES, CLASSIFICATION, CommandUnit, census_name

TOPIC = "agentic-systems"
ITEM = "g-002"
AN_AGENT = ["--principal-kind", "agent", "--principal-id", "night-run"]
ENTRY = ["--entry-title", "Closed the item", "--entry-body", "Both keys cited."]
CENSUS_ROWS = (
    ("cli: improve session", "read"),
    ("cli: improve session claim", "write"),
    ("cli: improve session end", "write"),
)
NO_WRITES = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"write"}})


@pytest.mark.parametrize(("name", "expected"), CENSUS_ROWS)
def test_each_command_is_one_unit_of_the_census_with_its_class(name: str, expected: str) -> None:
    command = name.removeprefix("cli: ")

    assert CLASSIFICATION[CommandUnit(command)] == expected
    assert census_name(CommandUnit(command)) == name


def test_the_group_and_both_acts_are_commands_of_the_improve_lane() -> None:
    parser, _ = cli_mod.build_parser()

    paths = {path for path, _command in cli_mod.walk_commands(parser)}

    assert {"improve session", "improve session claim", "improve session end"} <= paths


def test_the_group_adds_no_top_level_command() -> None:
    parser, modules = cli_mod.build_parser()

    assert set(modules) == set(cli_mod.COMMAND_NAMES)
    assert "session" not in {path for path, _command in cli_mod.walk_commands(parser)}


def test_a_policy_withholding_writes_refuses_both_acts_and_lets_the_bearings_through(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_head_sha(template_vault)
    refs_before = run_git(template_vault, "for-each-ref")

    bearings = cli_mod.main(["improve", "session", "--topic", TOPIC, *AN_AGENT], policy=NO_WRITES)
    claim = cli_mod.main(
        [
            "improve",
            "session",
            "claim",
            "--topic",
            TOPIC,
            "--work-item",
            ITEM,
            "--apply",
            *AN_AGENT,
        ],
        policy=NO_WRITES,
    )
    dry_claim = cli_mod.main(
        ["improve", "session", "claim", "--topic", TOPIC, "--work-item", ITEM, *AN_AGENT],
        policy=NO_WRITES,
    )
    end = cli_mod.main(
        ["improve", "session", "end", "--topic", TOPIC, *ENTRY, "--apply", *AN_AGENT],
        policy=NO_WRITES,
    )

    assert (bearings, claim, dry_claim, end) == (0, EXIT_ACCESS_DENIED, EXIT_ACCESS_DENIED, 6)
    assert git_head_sha(template_vault) == before
    assert run_git(template_vault, "for-each-ref") == refs_before
