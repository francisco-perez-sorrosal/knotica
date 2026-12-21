"""The build's and the creation's answers, as the ``vault`` tool and the command line give them.

Each test builds a machine of its own: knowledge vaults alpha (a charter, an origin, one topic)
and beta (neither), a configured vault gamma with no folder, and no catalog until a test creates
one through the creation's own answer. The configuration is a scratch file named by
``KNOTICA_CONFIG``; the gather is the real one, so the answers list what a machine holds.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.catalog.offer import offer_payload, propose_offer
from knotica.core.config import ConfiguredVaults, configured_vaults
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.goals.record import UtcSecond
from knotica.core.principal import Principal
from knotica.core.vault_charter import VaultCharter, VaultKind
from knotica.core.vcs import VaultVcs
from knotica.mcp_server.tools_dispatch_vault_catalog import (
    catalog_build_payload,
    catalog_create_payload,
)
from knotica.mcp_server.vault_ctx import resolve_principal

from .worlds import OWNER, Topic, commit_all, configure, knowledge_vault

CATALOG = "knotica-catalog"
ORIGIN = "https://example.invalid/team/alpha.git"
CALLERS = pytest.mark.parametrize(
    "caller",
    [
        Principal("human", "alice", "mcp"),
        Principal("agent", "claude", "mcp"),
        Principal("gate", "ci", "cli"),
        Principal("policy", "loop", "loop"),
        resolve_principal("", "", ""),
    ],
    ids=["human", "agent", "gate", "policy", "undeclared-owner"],
)
MODES = pytest.mark.parametrize("mode", ["dry-run", "apply"])
BUILD_FIELDS = [
    "catalog",
    "mode",
    "catalog_state",
    "uncommitted",
    "changes",
    "would_commit",
    "vaults",
]
APPLIED_FIELDS = [*BUILD_FIELDS, "committed", "commit"]
NO_CATALOG_MESSAGE = "This machine has no catalog, so the build listed nothing and wrote nothing."
ARGUMENTS_FIX = "Pass name=<a new vault name> and path=<a folder that does not exist yet>."
FOLDER_FIX = "Choose a folder that does not exist yet, or an empty one."
PERSONS_FIX = (
    "Creating the catalog is a person's act: ask the person to run knotica vault catalog create"
    " --name NAME --path PATH."
)
#: Words a fix would use to tell a caller to declare itself as another principal.
DECLARING = ("principal_kind", "principal-kind", "declare")


def alpha_charter() -> VaultCharter:
    return VaultCharter(
        schema_version=1,
        kind=VaultKind.SUBJECT,
        summary="Rocks and how they form.",
        covers=("basalt", "gneiss"),
        leaves_out=("sonatas",),
        owner_words="I keep this vault by the harbour.",
        approved_at=UtcSecond("2026-12-02T09:00:00Z"),
        approved_by=OWNER,
    )


@dataclass(frozen=True)
class Machine:
    """Knowledge vaults alpha and beta, a configured vault gamma with no folder, and a config."""

    root: Path
    config: Path
    vaults: dict[str, Path]

    @property
    def folder(self) -> Path:
        return self.root / CATALOG

    def configured(self) -> ConfiguredVaults:
        configured = configured_vaults(self.config)
        assert isinstance(configured, ConfiguredVaults), configured
        return configured

    def written(self) -> tuple[dict[str, bytes], tuple[str, ...]]:
        """Every file's bytes under the machine's folder but git's own, and each vault's tip."""
        files = {
            str(path.relative_to(self.root)): path.read_bytes()
            for path in sorted(self.root.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(self.root).parts
        }
        tips = tuple(str(VaultVcs(path).default_tip()) for path in self.vaults.values())
        return files, tips

    def create(self, mode: str = "apply", **how: Any) -> dict[str, Any]:
        name, path = how.pop("name", CATALOG), how.pop("path", str(self.folder))
        return catalog_create_payload(name, path, mode, how.pop("principal", OWNER))

    def build(self, mode: str, principal: Principal = OWNER, **how: Any) -> dict[str, Any]:
        return catalog_build_payload(how.get("name", ""), how.get("path", ""), mode, principal)


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    root = tmp_path / "machine"
    root.mkdir()
    topics = {"field-notes": Topic("Notes from the field.")}
    alpha = knowledge_vault(
        vault_seed, root, "alpha", topics, charter=alpha_charter(), origin=ORIGIN
    )
    vaults = {"alpha": alpha, "beta": knowledge_vault(vault_seed, root, "beta")}
    config = root / "config.toml"
    configure(config, {**vaults, "gamma": None}, default="alpha")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    return Machine(root, config, vaults)


def _trailers(folder: Path) -> dict[str, str]:
    block = run_git(folder, "log", "-1", "--format=%(trailers:only,unfold)")
    return dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)


def _listed(machine: Machine) -> list[dict[str, Any]]:
    """The machine's three vaults as a build lists them."""
    tips = {name: VaultVcs(path).default_tip() for name, path in machine.vaults.items()}
    return [
        {
            "name": "alpha",
            "status": "read",
            "charter": "set",
            "kind": "subject",
            "repository": ORIGIN,
            "commit": tips["alpha"],
            "topics": ["field-notes"],
        },
        {
            "name": "beta",
            "status": "read",
            "charter": "absent",
            "kind": None,
            "repository": None,
            "commit": tips["beta"],
            "topics": [],
        },
        {"name": "gamma", "status": "unavailable", "reason": "no_path"},
    ]


# --- the build with no catalog ---------------------------------------------------------------


@CALLERS
@MODES
def test_the_build_with_no_catalog_answers_the_offer_for_every_caller_and_writes_nothing(
    caller: Principal, mode: str, machine: Machine
) -> None:
    before = machine.written()
    offer = propose_offer(machine.configured())
    assert offer is not None

    answer = machine.build(mode, caller)

    assert list(answer) == ["state", "reason", "message", "offer"]
    assert answer == {
        "state": "no_catalog",
        "reason": "not_built",
        "message": NO_CATALOG_MESSAGE,
        "offer": offer_payload(offer),
    }
    assert answer["offer"]["proposed"] == {"name": CATALOG, "path": str(machine.folder)}
    assert machine.written() == before and not machine.folder.exists()


# --- the build with a catalog registered -----------------------------------------------------


@CALLERS
def test_with_a_catalog_registered_a_caller_of_each_kind_commits_and_the_commit_carries_it(
    caller: Principal, machine: Machine
) -> None:
    machine.create()
    commit_all(machine.vaults["beta"], "a later commit in beta")

    answer = machine.build("apply", caller)

    assert list(answer) == APPLIED_FIELDS
    head = run_git(machine.folder, "rev-parse", "HEAD").strip()
    assert (answer["committed"], answer["commit"]) == (True, head)
    trailers = _trailers(machine.folder)
    assert (trailers["Knotica-Principal-Kind"], trailers["Knotica-Principal-Id"]) == (
        caller.kind,
        caller.id,
    )


def test_the_dry_run_answers_every_field_in_order_and_writes_nothing(machine: Machine) -> None:
    machine.create()
    commit_all(machine.vaults["beta"], "a later commit in beta")
    before = machine.written()

    answer = machine.build("dry-run")

    assert answer == {
        "catalog": CATALOG,
        "mode": "dry-run",
        "catalog_state": "stale",
        "uncommitted": [],
        "changes": {"added": [], "changed": ["beta"], "removed": []},
        "would_commit": True,
        "vaults": _listed(machine),
    }
    assert list(answer) == BUILD_FIELDS
    assert [list(vault) for vault in answer["vaults"]] == [list(v) for v in _listed(machine)]
    assert list(answer["changes"]) == ["added", "changed", "removed"]
    assert machine.written() == before


def test_the_dry_run_lists_files_not_committed_and_the_apply_is_refused_over_them(
    machine: Machine,
) -> None:
    machine.create()
    (machine.folder / "vaults" / "alpha" / "vault.md").write_text("edited by hand\n", "utf-8")

    looked = machine.build("dry-run")
    with pytest.raises(KnoticaError) as refused:
        machine.build("apply")

    assert looked["uncommitted"] == ["vaults/alpha/vault.md"]
    assert refused.value.code is ErrorCode.GIT_ERROR


def test_an_apply_with_nothing_to_change_commits_nothing(machine: Machine) -> None:
    machine.create()
    head = run_git(machine.folder, "rev-parse", "HEAD").strip()

    answer = machine.build("apply")

    assert list(answer) == APPLIED_FIELDS
    assert (answer["would_commit"], answer["committed"], answer["commit"]) == (False, False, None)
    assert answer["catalog_state"] == "current" and answer["mode"] == "apply"
    assert run_git(machine.folder, "rev-parse", "HEAD").strip() == head


@MODES
def test_a_name_and_a_folder_given_to_the_build_change_nothing(
    mode: str, machine: Machine, tmp_path: Path
) -> None:
    machine.create()
    elsewhere = tmp_path / "elsewhere"

    plain = machine.build("dry-run")
    answer = machine.build(mode, name="beta", path=str(elsewhere))

    assert answer["catalog"] == CATALOG
    assert {k: v for k, v in answer.items() if k not in ("mode", "committed", "commit")} == {
        k: v for k, v in plain.items() if k != "mode"
    }
    assert not elsewhere.exists()


def test_the_build_on_a_configuration_that_cannot_be_read_is_not_configured(
    machine: Machine,
) -> None:
    machine.config.unlink()

    with pytest.raises(KnoticaError) as refused:
        machine.build("dry-run")

    assert refused.value.code is ErrorCode.NOT_CONFIGURED
    assert refused.value.not_configured_cause is NotConfiguredCause.NO_FILE
    assert refused.value.message.startswith("Building the catalog failed because ")


@pytest.mark.parametrize("payload", [catalog_build_payload, catalog_create_payload])
def test_a_mode_other_than_dry_run_or_apply_is_refused(payload: Any, machine: Machine) -> None:
    before = machine.written()

    with pytest.raises(KnoticaError) as refused:
        payload(CATALOG, str(machine.folder), "force", OWNER)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert "mode must be one of dry-run|apply, got 'force'" in refused.value.message
    assert machine.written() == before


# --- creating the catalog --------------------------------------------------------------------


def test_the_creations_dry_run_names_the_folder_and_the_name_and_writes_nothing(
    machine: Machine,
) -> None:
    before = machine.written()

    answer = machine.create("dry-run")

    assert answer == {
        "mode": "dry-run",
        "name": CATALOG,
        "path": str(machine.folder),
        "would_create": True,
        "message": (
            f"Would create the catalog at {machine.folder}, register it as {CATALOG}, and build"
            " it once listing 3 knowledge vaults. Nothing was written."
        ),
    }
    assert list(answer) == ["mode", "name", "path", "would_create", "message"]
    assert machine.written() == before and not machine.folder.exists()


def test_the_creations_apply_answers_its_commit_and_the_first_builds_answer(
    machine: Machine,
) -> None:
    answer = machine.create("apply", path=f"{machine.root}/./{CATALOG}")

    (first,) = run_git(machine.folder, "rev-list", "HEAD").split()
    assert list(answer) == ["mode", "name", "path", "created", "commit", "build"]
    assert {k: v for k, v in answer.items() if k != "build"} == {
        "mode": "apply",
        "name": CATALOG,
        "path": str(machine.folder),
        "created": True,
        "commit": first,
    }
    assert list(answer["build"]) == APPLIED_FIELDS
    assert answer["build"] == {
        "catalog": CATALOG,
        "mode": "apply",
        "catalog_state": None,
        "uncommitted": [],
        "changes": {"added": ["alpha", "beta", "gamma"], "changed": [], "removed": []},
        "would_commit": True,
        "vaults": _listed(machine),
        "committed": True,
        "commit": first,
    }
    assert machine.configured().catalog_name == CATALOG


def test_after_creating_a_build_finds_the_catalog_current_and_nothing_to_change(
    machine: Machine,
) -> None:
    machine.create()

    answer = machine.build("dry-run")

    assert (answer["catalog_state"], answer["would_commit"]) == ("current", False)
    assert answer["vaults"] == _listed(machine)


def _register_a_catalog(machine: Machine) -> dict[str, Any]:
    machine.create()
    return {"name": "atlas", "path": str(machine.root / "atlas")}


def _fill_a_folder(machine: Machine) -> dict[str, Any]:
    full = machine.root / "full"
    full.mkdir()
    (full / "kept.md").write_text("kept\n", "utf-8")
    return {"path": str(full)}


REFUSALS = [
    pytest.param(
        lambda m: {"name": ""},
        "Creating the catalog failed because it was given no name.",
        ARGUMENTS_FIX,
        id="no-name",
    ),
    pytest.param(
        lambda m: {"path": "  "},
        "Creating the catalog failed because it was given no folder.",
        ARGUMENTS_FIX,
        id="no-folder",
    ),
    pytest.param(
        lambda m: {"name": "beta"},
        "Creating the catalog failed because beta is already a configured vault.",
        "Choose another name.",
        id="name-configured",
    ),
    pytest.param(
        _fill_a_folder,
        "Creating the catalog failed because {root}/full holds files.",
        FOLDER_FIX,
        id="folder-holds-files",
    ),
    pytest.param(
        _register_a_catalog,
        f"Creating the catalog failed because this machine already has one: {CATALOG}.",
        "Refresh it with vault action=catalog_build mode=apply; a machine has one catalog.",
        id="catalog-registered",
    ),
    pytest.param(
        lambda m: {"name": "Alpha"},
        "Creating the catalog failed because two vault names, alpha and Alpha, differ only in"
        " letter case.",
        "Choose another name, or rename one of them in the configuration.",
        id="names-equal-case-folded",
    ),
    pytest.param(
        lambda m: {"principal": Principal("agent", "claude", "mcp")},
        "Creating the catalog failed because a principal of kind agent is not a person.",
        PERSONS_FIX,
        id="not-a-person",
    ),
]


@MODES
@pytest.mark.parametrize(("arrange", "message", "fix"), REFUSALS)
def test_each_refusal_of_the_creation_names_its_cause_and_fix_and_writes_nothing(
    mode: str, arrange: Any, message: str, fix: str, machine: Machine
) -> None:
    how = arrange(machine)
    before = machine.written()

    with pytest.raises(KnoticaError) as refused:
        machine.create(mode, **how)

    assert refused.value.message == message.format(root=machine.root)
    assert refused.value.fix == fix
    assert not any(word in fix.lower() for word in DECLARING)
    assert machine.written() == before
