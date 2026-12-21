"""``knotica vault catalog create``: a person's act, a dry run unless ``--apply`` says otherwise.

Each test builds a machine of its own: knowledge vaults alpha (the default) and beta, a configured
vault gamma with no folder, and no catalog until a test makes one. The configuration is a scratch
file named by ``KNOTICA_CONFIG``. The command is run as ``knotica vault`` would run it, through
a private parser holding only the catalog command.
"""

from __future__ import annotations

import argparse
import builtins
import io
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.cli import vault as vault_cli
from knotica.core.config import ConfiguredVaults, configured_vaults
from knotica.mcp_server.tools_dispatch_vault_catalog import catalog_create_payload

from .worlds import OWNER, configure, knowledge_vault

CATALOG = "knotica-catalog"
NOT_A_PERSON = [
    pytest.param(("agent", "claude"), id="agent"),
    pytest.param(("gate", "ci"), id="gate"),
    pytest.param(("policy", "loop"), id="policy"),
]
MODES = [pytest.param((), id="dry-run"), pytest.param(("--apply",), id="apply")]


class _Terminal(io.StringIO):
    """Input that says it is a terminal, as a person's would."""

    def isatty(self) -> bool:
        return True


@dataclass(frozen=True)
class Machine:
    root: Path
    config: Path
    vaults: dict[str, Path]

    @property
    def folder(self) -> Path:
        return self.root / CATALOG

    def written(self) -> dict[str, bytes | None]:
        """Every path under the machine but git's own, with a file's bytes; each vault's tip."""
        paths: dict[str, bytes | None] = {
            str(path.relative_to(self.root)): path.read_bytes() if path.is_file() else None
            for path in sorted(self.root.rglob("*"))
            if ".git" not in path.relative_to(self.root).parts
        }
        for name, vault in self.vaults.items():
            paths[f"tip of {name}"] = run_git(vault, "rev-parse", "HEAD").encode()
        return paths

    def create_args(self, *flags: str) -> tuple[str, ...]:
        return ("create", "--name", CATALOG, "--path", str(self.folder), *flags)


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    root = tmp_path / "machine"
    root.mkdir()
    vaults = {name: knowledge_vault(vault_seed, root, name) for name in ("alpha", "beta")}
    config = root / "config.toml"
    configure(config, {**vaults, "gamma": None}, default="alpha")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    return Machine(root, config, vaults)


@pytest.fixture
def nobody_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any question asked fails the test: ``input`` is not reachable."""

    def refuse(*_: object) -> str:
        raise AssertionError("a question was asked")

    monkeypatch.setattr(builtins, "input", refuse)


def parse(*argv: str) -> argparse.Namespace:
    """The arguments as a private parser holding only the catalog command reads them."""
    parser = argparse.ArgumentParser(prog="knotica vault")
    vault_cli.add_catalog_command(parser.add_subparsers(dest="command"))
    return parser.parse_args(["catalog", *argv])


def run(
    capsys: pytest.CaptureFixture[str], *argv: str, declared: tuple[str, str] | None = None
) -> tuple[int, str, str]:
    """The catalog command run with ``argv``, as the person (or as ``declared``)."""
    given = ("--principal-kind", declared[0], "--principal-id", declared[1]) if declared else ()
    code = vault_cli.run_catalog(parse(*argv, *given))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def commits_of(folder: Path) -> list[str]:
    return run_git(folder, "rev-list", "HEAD").split()


def principal_of(folder: Path) -> tuple[str, str]:
    block = run_git(folder, "log", "-1", "--format=%(trailers:only,unfold)")
    trailers = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
    return trailers["Knotica-Principal-Kind"], trailers["Knotica-Principal-Id"]


def registered(machine: Machine) -> str:
    configured = configured_vaults(machine.config)
    assert isinstance(configured, ConfiguredVaults), configured
    return configured.catalog_name


# --- what it does ----------------------------------------------------------------------------


def test_a_dry_run_prints_what_it_would_do_and_writes_nothing(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    before = machine.written()

    code, out, err = run(capsys, *machine.create_args())

    assert (code, err) == (0, "")
    assert out == (
        f"Would create the catalog at {machine.folder}, register it as {CATALOG}, and build it"
        " once listing 3 knowledge vaults. Nothing was written.\n"
    )
    assert machine.written() == before


def test_the_apply_creates_the_catalog_in_one_commit_as_the_owner(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, *machine.create_args("--apply"))

    (only,) = commits_of(machine.folder)
    assert (code, err) == (0, "")
    assert out == (
        f"created the catalog at {machine.folder}, registered as {CATALOG}; first build"
        f" {only[:8]} lists 3 vaults.\n"
    )
    assert registered(machine) == CATALOG
    assert principal_of(machine.folder) == ("human", "owner")


def test_the_apply_as_a_declared_person_records_that_person(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, *machine.create_args("--apply"), declared=("human", "ada"))

    assert (code, err) == (0, "")
    assert principal_of(machine.folder) == ("human", "ada")


@pytest.mark.parametrize("where", ["before", "after"])
def test_apply_and_json_are_read_before_or_after_the_subcommand(
    where: str, machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    flags = ("--apply", "--json")
    argv = (*flags, *machine.create_args()) if where == "before" else machine.create_args(*flags)

    code, out, err = run(capsys, *argv)

    assert (code, err) == (0, "")
    assert json.loads(out)["created"] is True
    assert registered(machine) == CATALOG


@pytest.mark.usefixtures("nobody_asked")
def test_it_asks_nothing_even_at_a_terminal(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", _Terminal("y\n" * 4))

    code, _, err = run(capsys, *machine.create_args("--apply"))

    assert (code, err) == (0, "")
    assert registered(machine) == CATALOG


# --- --json ----------------------------------------------------------------------------------


def test_with_json_a_dry_run_prints_the_tools_answer_alone(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    expected = catalog_create_payload(CATALOG, str(machine.folder), "dry-run", OWNER)

    code, out, err = run(capsys, *machine.create_args("--json"))

    assert (code, err) == (0, "")
    assert json.loads(out) == expected
    assert out == json.dumps(expected, indent=2, ensure_ascii=False) + "\n"
    assert not machine.folder.exists()


def test_with_json_the_apply_prints_the_tools_answer_alone(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, *machine.create_args("--apply", "--json"))

    answer = json.loads(out)
    assert (code, err) == (0, "")
    assert list(answer) == ["mode", "name", "path", "created", "commit", "build"]
    assert (answer["name"], answer["path"], answer["mode"]) == (
        CATALOG,
        str(machine.folder),
        "apply",
    )
    assert answer["commit"] == commits_of(machine.folder)[0]
    assert [vault["name"] for vault in answer["build"]["vaults"]] == ["alpha", "beta", "gamma"]


def test_with_json_a_refusal_prints_no_document(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(
        capsys, "create", "--name", "beta", "--path", str(machine.folder), "--json"
    )

    assert (code, out) == (1, "")
    assert "beta is already a configured vault" in err
    assert "To fix: Choose another name." in err


# --- a person's act --------------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("declared", NOT_A_PERSON)
def test_a_principal_that_is_not_a_person_is_refused_writing_nothing(
    declared: tuple[str, str],
    mode: tuple[str, ...],
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = machine.written()

    code, out, err = run(capsys, *machine.create_args(*mode), declared=declared)

    assert (code, out) == (6, "")
    assert "is not a person" in err
    assert "To fix: Creating the catalog is a person's act" in err
    assert machine.written() == before


@pytest.mark.parametrize("declared", NOT_A_PERSON)
def test_a_principal_that_is_not_a_person_is_refused_whatever_its_values(
    declared: tuple[str, str], machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        capsys, "create", "--name", "beta", "--path", "relative/there", "--apply", declared=declared
    )

    assert (code, out) == (6, "")
    assert registered(machine) == ""


# --- each refusal ----------------------------------------------------------------------------


def _holding_files(machine: Machine) -> tuple[str, ...]:
    machine.folder.mkdir()
    (machine.folder / "notes.md").write_text("A person's file.\n", "utf-8")
    return machine.create_args()


def _with_a_catalog(machine: Machine) -> tuple[str, ...]:
    catalog_create_payload(CATALOG, str(machine.folder), "apply", OWNER)
    return ("create", "--name", "second", "--path", str(machine.root / "second"))


REFUSALS: list[Any] = [
    pytest.param(
        lambda m: ("create", "--name", "", "--path", str(m.folder)),
        1,
        "failed because it was given no name.",
        "Pass name=<a new vault name>",
        id="no-name",
    ),
    pytest.param(
        lambda m: ("create", "--name", CATALOG, "--path", ""),
        1,
        "failed because it was given no folder.",
        "Pass name=<a new vault name>",
        id="no-folder",
    ),
    pytest.param(
        lambda m: ("create", "--name", "not a name!", "--path", str(m.folder)),
        1,
        "is not a vault name",
        "Use only",
        id="a-name-that-is-not-a-key",
    ),
    pytest.param(
        lambda m: ("create", "--name", CATALOG, "--path", "relative/there"),
        1,
        "is not an absolute path",
        "Pass the folder's absolute path",
        id="a-relative-folder",
    ),
    pytest.param(
        lambda m: ("create", "--name", "beta", "--path", str(m.folder)),
        1,
        "beta is already a configured vault",
        "Choose another name.",
        id="a-name-already-configured",
    ),
    pytest.param(
        lambda m: ("create", "--name", CATALOG, "--path", str(m.vaults["alpha"])),
        1,
        "is already the folder of the configured vault alpha",
        "a folder belongs to one configured vault",
        id="the-folder-of-a-vault",
    ),
    pytest.param(
        _holding_files,
        1,
        "holds files",
        "Choose a folder that does not exist yet, or an empty one.",
        id="a-folder-holding-files",
    ),
    pytest.param(
        _with_a_catalog,
        1,
        f"this machine already has one: {CATALOG}",
        "a machine has one catalog",
        id="a-catalog-already-registered",
    ),
]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("argv", "exit_code", "message", "fix"), REFUSALS)
def test_each_refusal_prints_its_message_and_the_fix_and_writes_nothing(
    argv: Callable[[Machine], tuple[str, ...]],
    exit_code: int,
    message: str,
    fix: str,
    mode: tuple[str, ...],
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    words = argv(machine)
    before = machine.written()

    code, out, err = run(capsys, *words, *mode)

    assert (code, out) == (exit_code, "")
    assert message in err
    assert "To fix: " in err
    assert fix in err
    assert machine.written() == before


@pytest.mark.parametrize("mode", MODES)
def test_with_no_knowledge_vault_configured_it_exits_3_writing_nothing(
    mode: tuple[str, ...], machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    configure(machine.config, {}, default="alpha")
    before = machine.written()

    code, out, err = run(capsys, *machine.create_args(*mode))

    assert (code, out) == (3, "")
    assert "no knowledge vault is configured" in err
    assert machine.written() == before


# --- misuse ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "missing"),
    [
        pytest.param(("create", "--path", "/somewhere"), "--name", id="no-name-option"),
        pytest.param(("create", "--name", CATALOG), "--path", id="no-path-option"),
        pytest.param(("create",), "--name", id="neither-option"),
    ],
)
def test_a_missing_option_is_misuse_found_by_the_parser(
    argv: tuple[str, ...],
    missing: str,
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = machine.written()

    with pytest.raises(SystemExit) as stopped:
        parse(*argv)

    assert stopped.value.code == 2
    assert missing in capsys.readouterr().err
    assert machine.written() == before
