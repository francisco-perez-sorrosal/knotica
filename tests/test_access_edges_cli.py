"""The command-line edge: what a command is answered when its caller declares who it is.

The edge reads the declaration flags before any command module runs: a malformed one is
misuse, and a policy that withholds the command's class refuses it in one line. A caller that
declares no one reaches every command the plugin runs.
"""

from __future__ import annotations

from typing import Any

import pytest

import knotica.cli as cli_mod
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_MISUSE
from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES

TOPIC = "agentic-systems"

_AN_AGENT_FLAGS = ["--principal-kind", "agent", "--principal-id", "worker-1"]


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every command module's ``run`` made to note the command path it was handed and succeed."""
    paths: list[str] = []

    def _noting(args: Any) -> int:
        paths.append(getattr(args, cli_mod.COMMAND_PATH_DEST))
        return 0

    for name in cli_mod.COMMAND_NAMES:
        monkeypatch.setattr(f"knotica.cli.{name}.run", _noting)
    return paths


def test_a_command_the_policy_withholds_is_refused_in_one_line_naming_it_its_class_and_kind(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    withholding = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}})

    status = cli_mod.main(["status", "--json", *_AN_AGENT_FLAGS], policy=withholding)

    captured = capsys.readouterr()
    assert status == EXIT_ACCESS_DENIED
    assert captured.out == ""
    lines = captured.err.strip().splitlines()
    assert len(lines) == 1, captured.err
    assert all(word in lines[0] for word in ("status", "read", "agent")), lines[0]
    assert reached == [], "a refused command must not be entered"


def test_the_same_command_is_not_refused_to_a_caller_that_declares_no_one(
    reached: list[str],
) -> None:
    withholding = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}})

    assert cli_mod.main(["status"], policy=withholding) == 0
    assert reached == ["status"]


@pytest.mark.parametrize(
    ("arguments", "words"),
    [
        pytest.param(["improve", "freeze", "--topic", TOPIC], ("improve freeze",), id="freeze"),
        pytest.param(
            ["improve", "loop", "--topic", TOPIC, "--set-baseline", "0.5"],
            ("improve loop", "set-baseline"),
            id="loop-mode",
        ),
        pytest.param(
            ["improve", "loop", "--topic", TOPIC, "--once", "--fake-scalar", "0.9"],
            ("improve loop", "fake-scalar"),
            id="loop-supplied-reading",
        ),
        pytest.param(
            ["improve", "loop", "--topic", TOPIC, "--autonomy", "on"],
            ("improve loop", "autonomy", "person"),
            id="loop-autonomy",
        ),
        pytest.param(
            ["tend", "doctor", "unattended", "--apply", "a-plan"],
            ("tend doctor unattended", "--apply"),
            id="unattended-apply",
        ),
    ],
)
def test_an_instrument_command_is_refused_by_the_shipped_policy_naming_its_mode(
    arguments: list[str],
    words: tuple[str, ...],
    reached: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = cli_mod.main([*arguments, *_AN_AGENT_FLAGS])

    captured = capsys.readouterr()
    assert status == EXIT_ACCESS_DENIED
    assert captured.out == ""
    assert all(word in captured.err for word in (*words, "instrument", "agent")), captured.err
    assert reached == []


def test_a_malformed_declaration_is_misuse_on_a_command_that_ignored_it(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        cli_mod.main(["status", "--principal-kind", "robot", "--principal-id", "x"])

    assert exit_.value.code == EXIT_MISUSE
    assert "robot" in capsys.readouterr().err
    assert reached == []


# What the plugin's hooks and slash commands run, and the old names, for a caller declaring no one.
UNDECLARED_CALLS = [
    pytest.param(["status"], "status", id="status"),
    pytest.param(["prompt", "ingest"], "prompt", id="prompt"),
    pytest.param(["tend", "doctor"], "tend doctor", id="tend-doctor"),
    pytest.param(["tend", "doctor", "repair", "--dry-run"], "tend doctor repair", id="repair"),
    pytest.param(["tend", "migrate", "--check"], "tend migrate", id="migrate-check"),
    pytest.param(
        ["tend", "guillotine", "--topic", TOPIC, "a claim"], "tend guillotine", id="guillotine"
    ),
    pytest.param(["init", "--yes"], "init", id="init"),
    pytest.param(["improve", "loop", "--topic", TOPIC], "improve loop", id="loop-watch"),
    pytest.param(["improve", "loop", "--topic", TOPIC, "--once"], "improve loop", id="loop-once"),
    pytest.param(
        ["improve", "loop", "--topic", TOPIC, "--autonomy", "on"], "improve loop", id="loop-switch"
    ),
    pytest.param(
        ["improve", "loop", "--topic", TOPIC, "--once", "--fake-scalar", "0.9"],
        "improve loop",
        id="loop-supplied-reading",
    ),
    pytest.param(
        ["tend", "doctor", "unattended", "--vault", "main"], "tend doctor unattended", id="plan"
    ),
    pytest.param(
        ["tend", "doctor", "unattended", "--apply", "a-plan"],
        "tend doctor unattended",
        id="apply-by-the-owner",
    ),
    pytest.param(["doctor"], "tend doctor", id="deprecated-name"),
    pytest.param(["improve"], "improve", id="bare-lane"),
]


@pytest.mark.parametrize(("arguments", "command"), UNDECLARED_CALLS)
def test_a_caller_that_declares_no_one_reaches_every_command_the_plugin_runs(
    arguments: list[str], command: str, reached: list[str]
) -> None:
    assert cli_mod.main(arguments) == 0
    assert reached == [command]


def test_no_command_is_misuse_and_the_help_and_version_flags_exit_cleanly(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli_mod.main([]) == EXIT_MISUSE
    for flag in ("--help", "--version"):
        with pytest.raises(SystemExit) as exit_:
            cli_mod.main([flag])
        assert exit_.value.code == 0
    assert reached == []
    capsys.readouterr()
