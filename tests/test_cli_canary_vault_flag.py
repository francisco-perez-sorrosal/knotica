"""``--vault NAME`` on ``improve eval`` and ``improve freeze``: which vault an act is carried out on.

The configuration holds two vaults, ``main`` (its default) and ``other``; each test builds both in its
own temporary directory. What is pinned is what a person meets: with the flag the act reads the vault
named and says so, without it the act reads the default and says so, and a name the configuration
does not hold (or one whose folder is no vault) exits 3 naming it, before any request to a model and
before anything is written. A client that fails the test when it is built or called stands in for the
model; the two vaults' heads and ``git status`` are read before and after.
"""

from __future__ import annotations

import json
import shlex
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest
from test_canary_in_force import a_question, write_canary
from test_cli_freeze_canary import Scripted, model  # noqa: F401 -- the scripted model's fixture

import knotica.cli as cli_mod
from knotica.cli.common import EXIT_NO_GOLDEN_SET, EXIT_NOT_CONFIGURED, EXIT_SUCCESS
from knotica.evals.golden import GoldenSetMissingError
from support.vault import run_git

TOPIC = "agentic-systems"
SEED = "0123456789abcdef0123456789abcdef"
BASE = ["improve", "eval", "--topic", TOPIC]
GENERATE = [*BASE, "--canary", "--bootstrap", "--json"]
LOOK = [*BASE, "--canary", "--json"]
MEASURE = [*BASE, "--canary", "--repeats", "3", "--json"]
FREEZE = ["improve", "freeze", "--topic", TOPIC, "--canary", "--json"]
QUESTIONS = tuple(a_question(number) for number in range(1, 4))
RECORDS = ("alpha-s01-one", "alpha-s02-two", "beta-s01-one", "gamma-s01-one")
NOT_A_VAULT = "not-a-vault"
UNKNOWN = "no-such-vault"


def _commit_all(vault: Path, message: str) -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", message)


def _store_records(vault: Path) -> None:
    folder = vault / "sources" / TOPIC
    for key in RECORDS:
        words = " ".join(f"{key.replace('-', '')}w{n}" for n in range(60))
        (folder / f"{key}.md").write_text(f"# {key}\n\n{words}\n", encoding="utf-8")
    _commit_all(vault, "store the records")


def _freeze_canary(vault: Path) -> None:
    write_canary(vault, QUESTIONS, topic=TOPIC)
    folder = vault / "sources" / TOPIC
    for question in QUESTIONS:
        (folder / f"{question.citation_key}.md").write_text(
            f"# {question.citation_key}\n\nProse.\n", encoding="utf-8"
        )
    _commit_all(vault, "freeze the canary and store its records")


@pytest.fixture
def vaults(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> tuple[Path, Path]:
    """The configuration's default vault and a second one it names ``other``, and a folder that is no vault."""
    other = tmp_path / "other-vault"
    shutil.copytree(vault_seed, other)
    (tmp_path / NOT_A_VAULT).mkdir()
    vault_config.write_text(
        f'schema_version = 1\ndefault_vault = "main"\n\n[vaults.main]\npath = "{template_vault}"\n'
        f'\n[vaults.other]\npath = "{other}"\n'
        f'\n[vaults.{NOT_A_VAULT}]\npath = "{tmp_path / NOT_A_VAULT}"\n',
        encoding="utf-8",
    )
    return template_vault, other


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make building or calling the model's client a failure: a preview and a refusal never reach it."""

    def _called(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("a command that must not bill reached the model's client")

    monkeypatch.setattr("knotica.evals.llm.AnthropicClient.__init__", _called)
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient.complete", _called)


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    status = cli_mod.main(argv)
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def _vault_object(argv: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    status, out, err = _run(argv, capsys)
    assert status == EXIT_SUCCESS, err
    return dict(json.loads(out)["vault"])


def _state(*roots: Path) -> list[tuple[str, str]]:
    return [
        (run_git(root, "rev-parse", "HEAD"), run_git(root, "status", "--porcelain", "--ignored"))
        for root in roots
    ]


# --- a generation, a look and a measurement act on the vault the flag names ----------------------

#: Each act's argv, and the preparation that gives a vault what the act reads.
ACTS = [
    pytest.param(GENERATE, _store_records, id="generation"),
    pytest.param(LOOK, _freeze_canary, id="look"),
    pytest.param(MEASURE, _freeze_canary, id="measurement"),
]


@pytest.mark.parametrize(("argv", "prepare"), ACTS)
def test_a_preview_with_the_flag_acts_on_the_named_vault_and_says_it_was_named_by_the_flag(
    argv: list[str],
    prepare: Callable[[Path], None],
    vaults: tuple[Path, Path],
    no_model: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, other = vaults
    prepare(other)
    before = _state(main, other)

    shown = _vault_object([*argv, "--vault", "other"], capsys)

    assert shown == {"name": "other", "path": str(other), "chosen_by": "flag"}
    assert _state(main, other) == before


@pytest.mark.parametrize(("argv", "prepare"), ACTS)
def test_a_preview_without_the_flag_acts_on_the_default_vault_and_says_so(
    argv: list[str],
    prepare: Callable[[Path], None],
    vaults: tuple[Path, Path],
    no_model: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, other = vaults
    prepare(main)

    shown = _vault_object(argv, capsys)

    assert shown == {"name": "main", "path": str(main), "chosen_by": "default"}


@pytest.mark.parametrize(("argv", "prepare"), ACTS)
def test_the_table_of_a_preview_names_the_vault_and_how_it_was_chosen(
    argv: list[str],
    prepare: Callable[[Path], None],
    vaults: tuple[Path, Path],
    no_model: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, other = vaults
    prepare(main)
    prepare(other)
    table_argv = [word for word in argv if word != "--json"]

    flagged = _run([*table_argv, "--vault", "other"], capsys)[1]
    defaulted = _run(table_argv, capsys)[1]

    assert f"other  {other}  (named by --vault)" in flagged
    assert f"main  {main}  (the configuration's default; --vault names another)" in defaulted


# --- the canary's freeze --------------------------------------------------------------------------


@pytest.fixture
def staged_in_other(vaults: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> Path:
    """A generation, run on ``other`` by the flag, left its two local files there (needs ``model``)."""
    _store_records(vaults[1])
    status, _out, err = _run(
        [*BASE, "--canary", "--bootstrap", "--seed", SEED, "--confirm-usd", "1000", "--size", "1"]
        + ["--vault", "other"],
        capsys,
    )
    assert status == EXIT_SUCCESS, err
    return vaults[1]


@pytest.mark.usefixtures("model")
def test_a_canary_freeze_preview_with_the_flag_acts_on_the_named_vault_and_says_so(
    staged_in_other: Path, vaults: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    main, other = vaults
    before = _state(main, other)

    shown = _vault_object([*FREEZE, "--vault", "other"], capsys)

    assert shown == {"name": "other", "path": str(other), "chosen_by": "flag"}
    assert _state(main, other) == before


@pytest.mark.usefixtures("model")
def test_a_canary_freeze_preview_without_the_flag_acts_on_the_default_vault_and_says_so(
    staged_in_other: Path, vaults: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    status, _out, err = _run(FREEZE, capsys)

    assert status != EXIT_SUCCESS
    assert err.splitlines()[-1].startswith(
        f"Vault: main ({vaults[0]}), the configuration's default; --vault names another."
    )


# --- the plain evaluation and the golden set's own commands reach the named vault ----------------


def test_the_plain_evaluation_runs_on_the_named_vault(
    vaults: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    roots: list[Path] = []

    def _no_golden_set(topic: str, *, source_root: Path, **_rest: Any) -> NoReturn:
        roots.append(source_root)
        raise GoldenSetMissingError(topic)

    monkeypatch.setattr("knotica.cli.eval.run_eval", _no_golden_set)

    status = _run([*BASE, "--vault", "other"], capsys)[0]

    assert status == EXIT_NO_GOLDEN_SET and roots == [vaults[1]]


def test_the_golden_freeze_runs_on_the_named_vault(
    vaults: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    roots: list[Path] = []

    def _frozen(_store: object, root: Path, topic: str, _principal: object) -> dict[str, Any]:
        roots.append(root)
        return {"topic": topic, "n_frozen": 0, "commit_sha": "0" * 40, "below_floor": False}

    monkeypatch.setattr("knotica.cli.datasets.freeze_reviewed_dataset", _frozen)

    status = _run(["improve", "freeze", "--topic", TOPIC, "--vault", "other"], capsys)[0]

    assert status == EXIT_SUCCESS and roots == [vaults[1]]


def test_the_trainset_bootstrap_runs_on_the_named_vault(
    vaults: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    roots: list[Path] = []

    def _bootstrapped(_store: object, root: Path, topic: str, *_rest: object, **_kw: object) -> Any:
        roots.append(root)
        return {"topic": topic, "appended": 0, "pages_read": 0, "source": "seed_train"}

    monkeypatch.setattr("knotica.evals.llm.AnthropicClient.__init__", lambda _self: None)
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", _bootstrapped)

    status = _run(["improve", "bootstrap-train", "--topic", TOPIC, "--vault", "other"], capsys)[0]

    assert status == EXIT_SUCCESS and roots == [vaults[1]]


# --- a vault that cannot be used is refused before anything is asked or written -------------------

EVERY_COMMAND = [
    pytest.param(BASE, id="evaluation"),
    pytest.param([*BASE, "--repeats", "3"], id="repeats"),
    pytest.param([*BASE, "--bootstrap"], id="golden-bootstrap"),
    pytest.param(GENERATE, id="generation"),
    pytest.param(LOOK, id="look"),
    pytest.param(MEASURE, id="measurement"),
    pytest.param(["improve", "freeze", "--topic", TOPIC], id="golden-freeze"),
    pytest.param(FREEZE, id="canary-freeze"),
    pytest.param(["improve", "bootstrap-train", "--topic", TOPIC], id="trainset-bootstrap"),
]


@pytest.mark.parametrize("name", [UNKNOWN, NOT_A_VAULT])
@pytest.mark.parametrize("argv", EVERY_COMMAND)
def test_a_vault_that_cannot_be_used_exits_3_naming_it_and_asks_and_writes_nothing(
    argv: list[str],
    name: str,
    vaults: tuple[Path, Path],
    no_model: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = _state(*vaults)

    status, out, err = _run([*argv, "--vault", name], capsys)

    assert (status, out) == (EXIT_NOT_CONFIGURED, "")
    assert name in err
    assert _state(*vaults) == before


@pytest.mark.parametrize("command", ["eval", "freeze", "bootstrap-train"])
def test_the_flag_states_its_default_in_the_help_of_every_command_that_takes_it(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        cli_mod.main(["improve", command, "--help"])

    assert "a configured vault's name (default: the configured default vault)" in " ".join(
        capsys.readouterr().out.split()
    )


# --- what the output prints, pasted back, acts on the same vault ----------------------------------


def _pasted(table: str, marker: str) -> list[str]:
    """The arguments of the one ``knotica`` command the table prints on the line holding ``marker``."""
    (line,) = [line for line in table.splitlines() if marker in line]
    words = shlex.split(line[line.index("knotica ") :])
    return words[1:]


GENERATED = [
    *BASE,
    "--canary",
    "--bootstrap",
    "--seed",
    SEED,
    "--confirm-usd",
    "1000",
    "--size",
    "1",
]


def test_a_generation_stores_the_same_digest_and_files_with_or_without_the_flag_and_the_sheet_differs_by_it(
    vaults: tuple[Path, Path], request: pytest.FixtureRequest, capsys: pytest.CaptureFixture[str]
) -> None:
    scripted: Scripted = request.getfixturevalue("model")
    main, _other = vaults
    _store_records(main)
    sheet, staging = main / TOPIC / ".knotica" / "canary", None

    def generate(*flags: str) -> tuple[str, str, str]:
        scripted.drafted = 0
        status, out, err = _run([*GENERATED, "--json", *flags], capsys)
        assert status == EXIT_SUCCESS, err
        files = sorted((sheet).glob("*"))
        texts = {file.name: file.read_text(encoding="utf-8") for file in files}
        review = next(text for name, text in texts.items() if name != "canary.staging.jsonl")
        kept = next(text for name, text in texts.items() if name == "canary.staging.jsonl")
        return str(json.loads(out)["digest"]), review, kept

    plain_digest, plain_sheet, plain_staging = generate()
    named_digest, named_sheet, named_staging = generate("--vault", "main")

    assert named_digest == plain_digest and named_staging == plain_staging
    assert named_sheet.count(" --vault main") == 2
    assert named_sheet.replace(" --vault main", "") == plain_sheet
    assert staging is None


@pytest.mark.usefixtures("model")
def test_the_commands_a_flagged_generation_and_freeze_print_act_on_the_named_vault_when_pasted(
    vaults: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    main, other = vaults
    _store_records(other)
    before_main = _state(main)
    status, table, err = _run([*GENERATED, "--vault", "other"], capsys)
    assert status == EXIT_SUCCESS, err

    preview = _run(_pasted(table, "then preview what you would sign"), capsys)
    freeze = _run(_pasted(preview[1], "--confirm-digest"), capsys)

    assert preview[0] == EXIT_SUCCESS and f"other  {other}  (named by --vault)" in preview[1]
    assert freeze[0] == EXIT_SUCCESS and "--topic " + TOPIC + " --vault other" in freeze[1]
    assert (other / TOPIC / ".knotica" / "canary" / "MANIFEST.json").exists()
    assert _state(main) == before_main
