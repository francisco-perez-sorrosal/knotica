"""The canary's four units on the command line: how they are chosen, who is refused them, what they do now.

Generating a canary (``improve eval --canary --bootstrap``), freezing it (``improve freeze
--canary``), evaluating it (``improve eval --canary``) and measuring it (``improve eval --canary
--repeats``) are each a unit of class ``instrument`` of their own. The freeze's own flags and its
statuses are ``test_cli_freeze_canary``'s, generation's flags and its preview
``test_cli_eval_canary``'s. Nothing may carry a ``--canary`` run into golden's bootstrap, golden's
freeze or the repeat measurement.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NoReturn

import pytest

import knotica.cli as cli_mod
from knotica.cli import build_parser, command_unit
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_ERROR, EXIT_MISUSE, EXIT_SUCCESS
from knotica.core.capabilities import CLASSIFICATION, CommandUnit, census_name

TOPIC = "agentic-systems"

GENERATION = CommandUnit("improve eval", "--canary --bootstrap")
FREEZE = CommandUnit("improve freeze", "--canary")
EVALUATION = CommandUnit("improve eval", "--canary")
MEASUREMENT = CommandUnit("improve eval", "--canary --repeats")

GENERATE_ARGV = ["improve", "eval", "--topic", TOPIC, "--canary", "--bootstrap"]
FREEZE_ARGV = ["improve", "freeze", "--topic", TOPIC, "--canary"]
EVALUATE_ARGV = ["improve", "eval", "--topic", TOPIC, "--canary"]
MEASURE_ARGV = ["improve", "eval", "--topic", TOPIC, "--canary", "--repeats", "5"]

NOT_A_PERSON = ["agent", "gate", "policy"]


def _declaring(kind: str) -> list[str]:
    return ["--principal-kind", kind, "--principal-id", f"{kind}-1"]


@pytest.fixture
def no_vault_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make resolving the configured vault a failure: a stub must be reached before it."""

    def _resolved() -> NoReturn:
        raise AssertionError("a canary stub resolved the configured vault")

    for module in ("eval", "datasets"):
        monkeypatch.setattr(f"knotica.cli.{module}.diagnose", _resolved)


@pytest.fixture
def entered(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every command module's ``run`` made to note its command path and succeed."""
    paths: list[str] = []

    def _noting(args: Any) -> int:
        paths.append(getattr(args, cli_mod.COMMAND_PATH_DEST))
        return 0

    for name in cli_mod.COMMAND_NAMES:
        monkeypatch.setattr(f"knotica.cli.{name}.run", _noting)
    return paths


# --- the units and the flags that select them ------------------------------------------------


@pytest.mark.parametrize("unit", [GENERATION, FREEZE, EVALUATION, MEASUREMENT], ids=census_name)
def test_each_canary_unit_is_classified_instrument(unit: CommandUnit):
    assert CLASSIFICATION[unit] == "instrument"


@pytest.mark.parametrize(
    ("argv", "unit"),
    [
        pytest.param(GENERATE_ARGV, GENERATION, id="generation"),
        pytest.param(FREEZE_ARGV, FREEZE, id="freeze"),
        pytest.param(EVALUATE_ARGV, EVALUATION, id="evaluation"),
        pytest.param(MEASURE_ARGV, MEASUREMENT, id="measurement"),
        pytest.param([*EVALUATE_ARGV, "--confirm-usd", "3"], EVALUATION, id="confirmed-evaluation"),
        pytest.param(
            [*MEASURE_ARGV, "--confirm-usd", "3"], MEASUREMENT, id="confirmed-measurement"
        ),
        pytest.param([*GENERATE_ARGV, "--confirm-usd", "3"], GENERATION, id="confirmed-generation"),
        pytest.param(
            [*GENERATE_ARGV, "--repeats", "5"], MEASUREMENT, id="both-modes-typed-read-as-repeats"
        ),
        pytest.param(
            ["improve", "--quiet", "freeze", "--topic", TOPIC, "--canary"],
            FREEZE,
            id="freeze-with-a-flag-before-the-subcommand",
        ),
    ],
)
def test_a_canary_invocation_names_its_unit_by_its_flags(argv: list[str], unit: CommandUnit):
    root, _ = build_parser()

    assert command_unit(root.parse_args(argv)) == unit


@pytest.mark.parametrize(
    ("argv", "unit"),
    [
        pytest.param(
            ["improve", "eval", "--topic", TOPIC], CommandUnit("improve eval"), id="evaluation"
        ),
        pytest.param(
            ["improve", "eval", "--topic", TOPIC, "--bootstrap"],
            CommandUnit("improve eval"),
            id="golden-bootstrap",
        ),
        pytest.param(
            ["improve", "eval", "--topic", TOPIC, "--repeats", "5"],
            CommandUnit("improve eval", "--repeats"),
            id="repeats",
        ),
        pytest.param(
            ["improve", "freeze", "--topic", TOPIC],
            CommandUnit("improve freeze"),
            id="golden-freeze",
        ),
        pytest.param(
            ["improve", "eval", "--topic", TOPIC, "--repeats", "5", "--bootstrap"],
            CommandUnit("improve eval", "--repeats"),
            id="repeats-with-the-bootstrap-typed",
        ),
        pytest.param(
            ["improve", "eval", "--topic", TOPIC, "--repeats", "5", "--confirm-usd", "2.5"],
            CommandUnit("improve eval", "--repeats"),
            id="confirmed-repeats",
        ),
        pytest.param(
            ["improve", "eval", "--topic", TOPIC, "--confirm-usd", "2.5"],
            CommandUnit("improve eval"),
            id="confirmed-amount-alone",
        ),
    ],
)
def test_an_invocation_without_the_canary_flag_keeps_its_unit(argv: list[str], unit: CommandUnit):
    root, _ = build_parser()

    assert command_unit(root.parse_args(argv)) == unit


# --- who is refused ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", NOT_A_PERSON)
@pytest.mark.parametrize(
    ("argv", "unit"),
    [
        pytest.param(GENERATE_ARGV, GENERATION, id="generation"),
        pytest.param(FREEZE_ARGV, FREEZE, id="freeze"),
        pytest.param(EVALUATE_ARGV, EVALUATION, id="evaluation"),
        pytest.param(MEASURE_ARGV, MEASUREMENT, id="measurement"),
        pytest.param([*EVALUATE_ARGV, "--confirm-usd", "3"], EVALUATION, id="confirmed-evaluation"),
        pytest.param(
            [*MEASURE_ARGV, "--confirm-usd", "3"], MEASUREMENT, id="confirmed-measurement"
        ),
    ],
)
def test_a_principal_that_is_not_a_person_is_refused_each_canary_act_naming_instrument(
    kind: str,
    argv: list[str],
    unit: CommandUnit,
    entered: list[str],
    capsys: pytest.CaptureFixture[str],
):
    status = cli_mod.main([*argv, *_declaring(kind)])

    captured = capsys.readouterr()
    assert status == EXIT_ACCESS_DENIED
    assert captured.out == ""
    assert all(word in captured.err for word in (unit.command, "instrument", kind)), captured.err
    assert entered == [], "a refused act must not be entered"


# --- what a person reaches ---------------------------------------------------------------------


def test_a_person_reaches_the_canary_freeze_and_is_told_what_is_missing_when_nothing_was_generated(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
):
    status = cli_mod.main(FREEZE_ARGV)

    captured = capsys.readouterr()
    assert status == EXIT_ERROR
    assert captured.out == ""
    assert captured.err.startswith("knotica: "), captured.err


def test_a_canary_run_asking_no_bootstrap_exits_2_naming_it(
    no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    status = cli_mod.main(["improve", "eval", "--topic", TOPIC, "--canary"])

    captured = capsys.readouterr()
    assert status == EXIT_MISUSE
    assert "--bootstrap" in captured.err
    assert captured.out == ""


def test_a_canary_run_with_repeats_never_reaches_the_repeat_flow(
    monkeypatch: pytest.MonkeyPatch, no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    reached: list[str] = []
    monkeypatch.setattr(
        "knotica.cli.eval_repeats.run", lambda *_a, **_k: reached.append("run") or 0
    )

    status = cli_mod.main(["improve", "eval", "--topic", TOPIC, "--canary", "--repeats", "5"])

    assert reached == [], "the canary's flag was handed to the repeat measurement"
    assert status == EXIT_MISUSE
    assert "--bootstrap" in capsys.readouterr().err


def test_a_canary_generation_never_reaches_the_golden_bootstrap(
    monkeypatch: pytest.MonkeyPatch, vault_config: Path
):
    reached: list[str] = []
    monkeypatch.setattr(
        "knotica.cli.eval._run_bootstrap", lambda *_a, **_k: reached.append("x") or 0
    )

    status = cli_mod.main(GENERATE_ARGV)

    assert reached == [], "the canary's generation fell through into the golden bootstrap"
    assert status == EXIT_SUCCESS


def test_a_canary_freeze_never_reaches_the_golden_freeze(
    monkeypatch: pytest.MonkeyPatch, vault_config: Path
):
    reached: list[str] = []

    def _frozen(*_a: object, **_k: object) -> NoReturn:
        reached.append("freeze")
        raise AssertionError("the canary's freeze fell through into the golden freeze")

    monkeypatch.setattr("knotica.cli.datasets.freeze_reviewed_dataset", _frozen)

    status = cli_mod.main(FREEZE_ARGV)

    assert reached == []
    assert status == EXIT_ERROR


def test_a_freeze_without_the_canary_flag_is_the_golden_freeze_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    class _Vault:
        path = tmp_path

    class _Diagnosis:
        vault = _Vault()

    frozen: list[str] = []

    def _freeze(_store: object, _root: object, topic: str, _principal: object) -> dict[str, Any]:
        frozen.append(topic)
        return {"topic": topic, "n_frozen": 3, "commit_sha": "0123456789ab", "below_floor": False}

    monkeypatch.setattr("knotica.cli.datasets.diagnose", lambda: _Diagnosis())
    monkeypatch.setattr("knotica.cli.datasets.freeze_reviewed_dataset", _freeze)

    status = cli_mod.main(["improve", "freeze", "--topic", TOPIC])

    assert status == EXIT_SUCCESS
    assert frozen == [TOPIC]
    assert "n_frozen=3" in capsys.readouterr().out
