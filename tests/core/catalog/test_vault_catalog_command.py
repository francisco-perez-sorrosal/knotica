"""``knotica vault catalog``: the build, and with no catalog the offer to create one at a terminal.

Each test builds a machine of its own: knowledge vaults alpha (the default, a charter, an origin,
one topic) and beta, a configured vault gamma with no folder, and no catalog until a test makes
one. The configuration is a scratch file named by ``KNOTICA_CONFIG``. A terminal is a stream that
says it is one and holds the person's answers, one line each; anything else is a pipe.
"""

from __future__ import annotations

import argparse
import builtins
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.cli import vault as vault_cli
from knotica.core.config import ConfiguredVaults, configured_vaults
from knotica.core.goals.record import UtcSecond
from knotica.core.vault_charter import VaultCharter, VaultKind
from knotica.mcp_server.tools_dispatch_vault_catalog import (
    catalog_build_payload,
    catalog_create_payload,
)

from .worlds import OWNER, Topic, commit_all, configure, knowledge_vault

CATALOG = "knotica-catalog"
ORIGIN = "https://example.invalid/team/alpha.git"
ORIGIN_IN_ITS_COLUMN = "https://example.in…id/team/alpha.git"
NOTHING_CREATED = "The catalog was not created; nothing was written.\n"
CANNOT_ASK = (
    "knotica vault catalog asks a person before it creates the catalog, and cannot ask here:"
    " nothing was written.\n"
)
NOT_A_PERSON = [
    pytest.param(("agent", "claude"), id="agent"),
    pytest.param(("gate", "ci"), id="gate"),
    pytest.param(("policy", "loop"), id="policy"),
]


class _Terminal(io.StringIO):
    """Input that says it is a terminal, as a person's would, and holds their answers."""

    def isatty(self) -> bool:
        return True


@dataclass(frozen=True)
class Machine:
    root: Path
    config: Path
    vaults: dict[str, Path]

    @property
    def proposed(self) -> Path:
        """The folder the offer proposes: beside alpha, the default vault."""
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

    def catalogued(self) -> dict[str, Any]:
        """The catalog created at the proposed folder, as the owner's apply answers it."""
        return catalog_create_payload(CATALOG, str(self.proposed), "apply", OWNER)

    def a_new_page_in_alpha(self) -> None:
        (self.vaults["alpha"] / "field-notes" / "later.md").write_text("A later page.\n", "utf-8")
        commit_all(self.vaults["alpha"], "a later page")


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    root = tmp_path / "machine"
    root.mkdir()
    charter = VaultCharter(
        schema_version=1,
        kind=VaultKind.SUBJECT,
        summary="Rocks and how they form.",
        covers=("basalt",),
        leaves_out=(),
        owner_words="I keep this vault by the harbour.",
        approved_at=UtcSecond("2026-12-02T09:00:00Z"),
        approved_by=OWNER,
    )
    topics = {"field-notes": Topic("Notes from the field.")}
    alpha = knowledge_vault(vault_seed, root, "alpha", topics, charter=charter, origin=ORIGIN)
    vaults = {"alpha": alpha, "beta": knowledge_vault(vault_seed, root, "beta")}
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
    """The arguments as a private parser holding only this command reads them."""
    parser = argparse.ArgumentParser(prog="knotica vault")
    vault_cli.add_catalog_command(parser.add_subparsers(dest="command"))
    return parser.parse_args(["catalog", *argv])


def run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *argv: str,
    answers: list[str] | None = None,
) -> tuple[int, str, str]:
    """The command run with ``answers`` at a terminal, or, with none, its input a pipe."""
    if answers is None:
        monkeypatch.setattr("sys.stdin", io.StringIO(""))
    else:
        monkeypatch.setattr("sys.stdin", _Terminal("".join(f"{a}\n" for a in answers)))
    code = vault_cli.run_catalog(parse(*argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def registered(machine: Machine) -> str:
    """The name of the catalog the configuration registers now, or ``""``."""
    configured = configured_vaults(machine.config)
    assert isinstance(configured, ConfiguredVaults), configured
    return configured.catalog_name


def commits_of(folder: Path) -> list[str]:
    return run_git(folder, "rev-list", "HEAD").split()


def principal_kind_of(folder: Path) -> str:
    block = run_git(folder, "log", "-1", "--format=%(trailers:only,unfold)")
    trailers = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
    return trailers["Knotica-Principal-Kind"]


# --- the build, with a catalog registered --------------------------------------------------


def test_the_dry_run_prints_the_title_the_changes_one_line_a_vault_and_what_to_run_next(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.catalogued()
    machine.a_new_page_in_alpha()
    before = machine.written()

    code, out, err = run(monkeypatch, capsys)

    assert (code, err) == (0, "")
    assert out == (
        f"catalog {CATALOG}  dry run, nothing written\n"
        "would change: alpha\n"
        f"{'alpha':18}{'subject':14}{ORIGIN_IN_ITS_COLUMN:38}1 topic\n"
        f"{'beta':18}{'no charter':14}{'-':38}0 topics\n"
        "gamma             unavailable (no_path)\n"
        "run again with --apply to build\n"
    )
    assert machine.written() == before


def test_a_dry_run_with_nothing_to_build_does_not_tell_to_run_again(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.catalogued()

    code, out, _ = run(monkeypatch, capsys)

    assert code == 0
    assert out.startswith(f"catalog {CATALOG}  dry run, nothing written\nalpha ")
    assert "run again" not in out


def test_the_dry_run_lists_the_catalogs_uncommitted_files(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.catalogued()
    (machine.proposed / "scribble.md").write_text("by hand\n", "utf-8")

    code, out, _ = run(monkeypatch, capsys)

    assert code == 0
    assert out.splitlines()[1] == "uncommitted: scribble.md"


def test_the_apply_builds_in_one_commit_and_prints_it(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.catalogued()
    machine.a_new_page_in_alpha()
    first = commits_of(machine.proposed)

    code, out, err = run(monkeypatch, capsys, "--apply")

    tip, *rest = commits_of(machine.proposed)
    assert (code, err, rest) == (0, "", first)
    assert out.splitlines()[:2] == [f"catalog {CATALOG}  built {tip[:8]}", "changed: alpha"]
    assert "run again" not in out


def test_an_apply_with_nothing_to_build_commits_nothing_and_says_so(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.catalogued()
    before = machine.written()

    code, out, _ = run(monkeypatch, capsys, "--apply")

    assert code == 0
    assert out.splitlines()[0] == f"catalog {CATALOG}  nothing changed, nothing committed"
    assert machine.written() == before


@pytest.mark.parametrize("flags", [(), ("--apply",)], ids=["dry-run", "apply"])
def test_with_json_the_build_prints_the_tools_answer(
    flags: tuple[str, ...],
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    machine.catalogued()

    code, out, _ = run(monkeypatch, capsys, "--json", *flags)

    mode = "apply" if flags else "dry-run"
    assert code == 0
    assert json.loads(out) == catalog_build_payload("", "", mode, OWNER)


@pytest.mark.parametrize("option", ["--name", "--path"])
def test_a_name_or_a_folder_given_to_the_build_is_misuse_and_writes_nothing(
    option: str,
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    machine.catalogued()
    machine.a_new_page_in_alpha()
    before = machine.written()

    code, out, err = run(monkeypatch, capsys, "--apply", option, "elsewhere")

    assert (code, out) == (2, "")
    assert "knotica vault catalog create --name NAME --path PATH" in err
    assert machine.written() == before


def test_a_vaults_line_keeps_to_its_columns_whatever_the_lengths() -> None:
    vault = {
        "name": "a-name-far-longer-than-its-column",
        "status": "read",
        "charter": "unreadable",
        "kind": None,
        "repository": "git@example.invalid:" + "deep/" * 20 + "repo.git",
        "commit": "0" * 40,
        "topics": ["t"] * 12,
    }

    line = vault_cli.catalog_lines(
        {
            "catalog": CATALOG,
            "mode": "dry-run",
            "uncommitted": [],
            "changes": {"added": [], "changed": [], "removed": []},
            "would_commit": False,
            "vaults": [vault],
        }
    )[1]

    assert len(line) <= 80
    assert line.startswith("a-name-far-longe… unreadable    git@example.inval")
    assert line.endswith("deep/repo.git  12 topics")


# --- no catalog, at a terminal ---------------------------------------------------------------


def test_at_a_terminal_yes_with_the_proposed_values_creates_the_catalog_in_one_commit(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(monkeypatch, capsys, answers=["y", "", "", "y"])

    (only,) = commits_of(machine.proposed)
    assert code == 0, err
    assert registered(machine) == CATALOG
    assert principal_kind_of(machine.proposed) == "human"
    assert out.splitlines() == [
        f"Would create the catalog at {machine.proposed}, register it as {CATALOG}, and build it"
        " once listing 3 knowledge vaults. Nothing was written.",
        f"created the catalog at {machine.proposed}, registered as {CATALOG}; first build"
        f" {only[:8]} lists 3 vaults.",
    ]


def test_the_questions_offer_the_proposed_values_on_standard_error(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, err = run(monkeypatch, capsys, answers=["y", "", "", "n"])

    assert err == (
        "This machine has no catalog. Create one? (y/n) [n]: "
        f"Name [{CATALOG}]: "
        f"Folder [{machine.proposed}]: "
        "Create it? (y/n) [n]: " + NOTHING_CREATED
    )


def test_at_a_terminal_the_name_and_the_folder_typed_are_the_ones_created(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = machine.root / "elsewhere"

    code, _, err = run(monkeypatch, capsys, answers=["yes", "routes", str(folder), "yes"])

    assert code == 0, err
    assert registered(machine) == "routes"
    assert len(commits_of(folder)) == 1
    assert not machine.proposed.exists()


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param(["n"], id="no-to-creating"),
        pytest.param([""], id="empty-to-creating"),
        pytest.param(["y", "", "", "n"], id="no-to-confirming"),
        pytest.param(["y", "", "", ""], id="empty-to-confirming"),
        pytest.param(["y", "", "", "maybe"], id="other-to-confirming"),
    ],
)
def test_at_a_terminal_anything_but_yes_writes_nothing_and_exits_0(
    answers: list[str],
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = machine.written()

    code, _, err = run(monkeypatch, capsys, answers=answers)

    assert code == 0
    assert err.endswith(NOTHING_CREATED)
    assert machine.written() == before


@pytest.mark.parametrize("given", [0, 1, 2, 3], ids=["creating", "name", "folder", "confirming"])
def test_at_a_terminal_the_end_of_input_at_any_question_writes_nothing_and_exits_0(
    given: int,
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = machine.written()

    code, _, err = run(monkeypatch, capsys, answers=["y", "", ""][:given])

    assert code == 0
    assert err.endswith(NOTHING_CREATED)
    assert machine.written() == before


def test_at_a_terminal_a_name_already_configured_is_refused_before_the_last_question(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = machine.written()

    code, _, err = run(monkeypatch, capsys, answers=["y", "beta", "", "y"])

    assert code == 1
    assert "To fix: " in err
    assert "Create it?" not in err
    assert machine.written() == before


# --- no catalog, with nobody to ask ----------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "answers"),
    [
        pytest.param(("--no-input",), ["y", "", "", "y"], id="no-input"),
        pytest.param(("--no-input", "--apply"), ["y", "", "", "y"], id="no-input-apply"),
        pytest.param((), None, id="a-pipe"),
    ],
)
@pytest.mark.usefixtures("nobody_asked")
def test_with_nobody_to_ask_the_offer_and_the_creating_command_are_printed_and_exit_2(
    flags: tuple[str, ...],
    answers: list[str] | None,
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = machine.written()

    code, out, err = run(monkeypatch, capsys, *flags, answers=answers)

    assert code == 2
    assert out == (
        "This machine has no catalog, so the build listed nothing and wrote nothing.\n"
        "This machine has no catalog. Create one?\n"
        f"  name    {CATALOG}\n"
        f"  folder  {machine.proposed}\n"
        "Creating the catalog is a person's act: ask the person, and create only on their yes.\n"
    )
    assert err == (
        CANNOT_ASK
        + f"To create it: knotica vault catalog create --name {CATALOG} --path {machine.proposed}\n"
    )
    assert machine.written() == before


@pytest.mark.usefixtures("nobody_asked")
def test_with_json_at_a_terminal_the_tools_answer_is_printed_and_nothing_asked_exit_2(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = machine.written()

    code, out, err = run(monkeypatch, capsys, "--json", answers=["y", "", "", "y"])

    assert code == 2
    assert json.loads(out) == catalog_build_payload("", "", "dry-run", OWNER)
    assert "knotica vault catalog create --name" in err
    assert machine.written() == before


def test_a_folder_holding_a_space_is_quoted_in_the_creating_command(
    vault_seed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "my vaults"
    root.mkdir()
    configure(tmp_path / "c.toml", {"alpha": knowledge_vault(vault_seed, root, "alpha")}, "alpha")
    monkeypatch.setenv("KNOTICA_CONFIG", str(tmp_path / "c.toml"))

    _, _, err = run(monkeypatch, capsys, "--no-input")

    assert f"--path '{root / CATALOG}'\n" in err


# --- no catalog, with --yes ------------------------------------------------------------------


@pytest.mark.usefixtures("nobody_asked")
def test_with_yes_the_catalog_is_created_with_the_proposed_values_as_the_owner(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(monkeypatch, capsys, "--yes", answers=["n"])

    (only,) = commits_of(machine.proposed)
    assert (code, err) == (0, "")
    assert registered(machine) == CATALOG
    assert principal_kind_of(machine.proposed) == "human"
    assert out == (
        f"created the catalog at {machine.proposed}, registered as {CATALOG}; first build"
        f" {only[:8]} lists 3 vaults.\n"
    )


@pytest.mark.usefixtures("nobody_asked")
def test_with_yes_and_json_the_creations_answer_is_printed(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(monkeypatch, capsys, "--yes", "--json")

    answer = json.loads(out)
    assert code == 0
    assert (answer["name"], answer["path"], answer["created"]) == (
        CATALOG,
        str(machine.proposed),
        True,
    )
    assert answer["commit"] == commits_of(machine.proposed)[0]


@pytest.mark.parametrize("declared", NOT_A_PERSON)
@pytest.mark.usefixtures("nobody_asked")
def test_with_yes_a_principal_that_is_not_a_person_is_refused_writing_nothing(
    declared: tuple[str, str],
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    kind, ident = declared
    before = machine.written()

    code, out, err = run(
        monkeypatch, capsys, "--yes", "--principal-kind", kind, "--principal-id", ident
    )

    assert (code, out) == (6, "")
    assert "person's act" in err
    assert machine.written() == before
