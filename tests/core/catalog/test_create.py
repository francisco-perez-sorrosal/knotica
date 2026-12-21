"""Creating the catalog: a person's act that makes the folder in one commit, then registers it.

Only a person creates the catalog: any other principal is refused before anything is read,
whatever its arguments and whatever a policy grants. A person's dry run names the folder, the name
and the vaults the first listing would hold, and writes nothing. A person's apply gathers, renders
the first listing, makes the folder with its one commit (a build's, carrying the person) and only
then registers it, so a failure before the registration leaves the configuration as it was. Every
refusal holds in both modes and leaves the configuration's bytes and the disk as they were.

The listing is passed in: each test's gather reads every knowledge vault's tip and lists it with
no topic, and a vault with no folder as the hole a gather would list.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core import access, vault_scaffold
from knotica.core.catalog import create
from knotica.core.catalog.create import Created, WouldCreate, create_catalog
from knotica.core.catalog.listing import (
    FolderCollision,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.catalog.state import CatalogRead, CatalogState, read_catalog
from knotica.core.config import (
    ConfiguredVault,
    ConfiguredVaults,
    VaultProblem,
    configured_vaults,
    resolve,
)
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.search.ripgrep import RipgrepBackend

from .worlds import OWNER, configure, knowledge_vault

CATALOG = "knotica-catalog"
DECLARED_PERSON = Principal("human", "alice", "mcp")
PERSONS = pytest.mark.parametrize("person", [DECLARED_PERSON, OWNER], ids=["declared", "owner"])
NOT_PERSONS = (
    Principal("agent", "claude", "mcp"),
    Principal("gate", "ci", "cli"),
    Principal("policy", "loop", "loop"),
)
MODES = pytest.mark.parametrize("mode", ["dry-run", "apply"])
PERSONS_FIX = (
    "Creating the catalog is a person's act: ask the person to run knotica vault catalog create"
    " --name NAME --path PATH."
)


# --- the machine and the gather passed in ---------------------------------------------------


def _listed(entry: ConfiguredVault) -> ListedVault:
    """``entry`` read at its default tip with no topic, or the hole a gather would list."""
    folder = folder_of(entry.name)
    tip = None if entry.root is None or entry.problem else VaultVcs(entry.root).default_tip()
    if tip is None:
        return UnreadableVault(entry.name, folder, entry.problem or VaultProblem.UNREADABLE)
    return ReadVault(entry.name, folder, Uncharted("absent"), None, tip, ())


def gather_at_tips(configured: ConfiguredVaults) -> Listing | FolderCollision:
    return Listing.of(_listed(entry) for entry in configured.knowledge)


def gather_never(configured: ConfiguredVaults) -> Listing | FolderCollision:
    raise AssertionError("the gather must not be called")


@dataclass(frozen=True)
class Machine:
    """Knowledge vaults alpha and beta, a configured vault with no folder, and no catalog."""

    root: Path
    config: Path
    vaults: dict[str, Path]

    @property
    def folder(self) -> Path:
        return self.root / CATALOG

    def written(self) -> tuple[bytes, tuple[str, ...], tuple[str, ...]]:
        """The configuration's bytes, every name under the machine's folder, and each vault's tip."""
        names = tuple(sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")))
        tips = tuple(str(VaultVcs(path).default_tip()) for path in self.vaults.values())
        return self.config.read_bytes(), names, tips

    def create(
        self,
        name: str = CATALOG,
        path: str | Path | None = None,
        principal: Principal = OWNER,
        mode: Any = "apply",
        gather: Callable[[ConfiguredVaults], Listing | FolderCollision] = gather_at_tips,
    ) -> WouldCreate | Created:
        where = self.folder if path is None else path
        return create_catalog(self.config, name, where, principal, mode, gather)

    def refused(self, **arguments: Any) -> KnoticaError:
        before = self.written()
        with pytest.raises(KnoticaError) as raised:
            self.create(**arguments)
        assert self.written() == before
        return raised.value


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path) -> Machine:
    root = tmp_path / "machine"
    root.mkdir()
    vaults = {name: knowledge_vault(vault_seed, root, name) for name in ("alpha", "beta")}
    config = root / "config.toml"
    configure(config, {**vaults, "gamma": None}, default="alpha")
    return Machine(root, config, vaults)


def _trailers(folder: Path) -> dict[str, str]:
    block = run_git(folder, "log", "-1", "--format=%(trailers:only,unfold)")
    return dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)


# --- a person's dry run and apply -----------------------------------------------------------


@PERSONS
def test_a_persons_dry_run_names_the_folder_the_name_and_the_vaults_and_writes_nothing(
    person: Principal, machine: Machine
) -> None:
    before = machine.written()

    answered = machine.create(principal=person, mode="dry-run")

    assert isinstance(answered, WouldCreate), answered
    assert (answered.name, answered.path) == (CATALOG, machine.folder)
    assert [vault.name for vault in answered.listing.vaults] == ["alpha", "beta", "gamma"]
    assert answered.message == (
        f"Would create the catalog at {machine.folder}, register it as {CATALOG}, and build it"
        " once listing 3 knowledge vaults. Nothing was written."
    )
    assert machine.written() == before and not machine.folder.exists()


@PERSONS
def test_a_persons_apply_makes_one_build_commit_carrying_the_person_then_registers_it(
    person: Principal, machine: Machine
) -> None:
    tips = machine.written()[2]

    answered = machine.create(principal=person)

    assert isinstance(answered, Created), answered
    (first,) = run_git(machine.folder, "rev-list", "HEAD").split()
    assert (answered.name, answered.path, answered.commit) == (CATALOG, machine.folder, first)
    trailers = _trailers(machine.folder)
    assert trailers["Knotica-Operation"] == TransactionOperation.CATALOG_BUILD.trailer
    assert (trailers["Knotica-Principal-Kind"], trailers["Knotica-Principal-Id"]) == (
        person.kind,
        person.id,
    )
    tracked = run_git(machine.folder, "ls-files").split()
    assert STAMP_PATH in tracked and "vaults/alpha/vault.md" in tracked
    assert machine.written()[2] == tips, "a knowledge vault moved"
    assert run_git(machine.folder, "status", "--porcelain") == ""


def test_once_created_the_catalog_is_the_registered_one_reads_current_and_search_answers(
    machine: Machine,
) -> None:
    machine.create()

    configured = configured_vaults(machine.config)
    assert isinstance(configured, ConfiguredVaults)
    assert configured.catalog == ConfiguredVault(CATALOG, machine.folder, None)
    assert [entry.name for entry in configured.knowledge] == ["alpha", "beta", "gamma"]
    read = read_catalog(configured)
    assert isinstance(read, CatalogRead) and read.state is CatalogState.CURRENT
    resolved = resolve(CATALOG, machine.config, reads_catalog=True)
    found = RipgrepBackend(resolved.path, in_process=True).search("alpha")
    assert found.results, "search found nothing in the catalog"


@MODES
def test_an_existing_empty_folder_is_accepted(mode: Any, machine: Machine) -> None:
    machine.folder.mkdir()

    answered = machine.create(mode=mode)

    assert isinstance(answered, Created if mode == "apply" else WouldCreate), answered
    assert any(machine.folder.iterdir()) == (mode == "apply")


@pytest.mark.parametrize("variable", ["HOME", "CATALOG_PARENT"])
def test_the_path_is_expanded_as_the_configuration_expands_one(
    variable: str, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(variable, str(machine.root))
    given = f"~/{CATALOG}" if variable == "HOME" else f"${variable}/{CATALOG}"

    answered = machine.create(path=given)

    assert isinstance(answered, Created) and answered.path == machine.folder
    configured = configured_vaults(machine.config)
    assert isinstance(configured, ConfiguredVaults)
    assert configured.catalog == ConfiguredVault(CATALOG, machine.folder, None)


# --- the refusals, in both modes ------------------------------------------------------------


@MODES
@pytest.mark.parametrize(
    ("arguments", "cause"),
    [
        ({"name": ""}, "given no name"),
        ({"name": "a catalog"}, "a catalog"),
        ({"path": ""}, "given no folder"),
        ({"path": "relative/catalog"}, "relative/catalog"),
        ({"name": "alpha"}, "alpha is already a configured vault"),
        ({"name": "gamma"}, "gamma is already a configured vault"),
        ({"name": "ALPHA"}, "alpha and ALPHA"),
    ],
    ids=["no-name", "not-bare", "no-folder", "relative", "configured", "no-path-entry", "case"],
)
def test_a_bad_argument_is_refused_naming_its_cause_and_fix(
    arguments: dict[str, Any], cause: str, mode: Any, machine: Machine
) -> None:
    refusal = machine.refused(mode=mode, gather=gather_never, **arguments)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT, refusal
    assert refusal.message.startswith("Creating the catalog failed because ") and cause in (
        refusal.message
    ), refusal.message
    assert refusal.fix and not machine.folder.exists()


@MODES
@pytest.mark.parametrize("occupant", ["note.md", "inner/", ".DS_Store", ".git/"])
def test_a_folder_that_holds_files_is_refused_naming_it(
    occupant: str, mode: Any, machine: Machine
) -> None:
    machine.folder.mkdir()
    if occupant.endswith("/"):
        (machine.folder / occupant).mkdir()
    else:
        (machine.folder / occupant).write_text("here\n", encoding="utf-8")

    refusal = machine.refused(mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert refusal.message == f"Creating the catalog failed because {machine.folder} holds files."
    assert refusal.fix == "Choose a folder that does not exist yet, or an empty one."


@MODES
@pytest.mark.parametrize("what", ["a-file", "a-link"])
def test_a_path_that_is_not_a_folder_is_refused(what: str, mode: Any, machine: Machine) -> None:
    target = machine.root / "elsewhere"
    target.mkdir()
    if what == "a-file":
        machine.folder.write_text("not a folder\n", encoding="utf-8")
    else:
        machine.folder.symlink_to(target)

    refusal = machine.refused(mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert (
        refusal.message == f"Creating the catalog failed because {machine.folder} is not a folder."
    )
    assert list(target.iterdir()) == []


@MODES
@pytest.mark.parametrize(
    "entry", ["absent", "empty", "its-case", "a-dangling-link", "a-knowledge-vault"]
)
def test_a_folder_another_configured_vault_names_is_refused_naming_that_vault(
    entry: str, mode: Any, machine: Machine
) -> None:
    target = machine.vaults["alpha"] if entry == "a-knowledge-vault" else machine.folder
    owner = "alpha" if entry == "a-knowledge-vault" else "wiki"
    if entry == "empty":
        machine.folder.mkdir()
    wiki = {
        "its-case": machine.root / CATALOG.upper(),
        "a-dangling-link": machine.root / "wiki-link",
    }.get(entry, machine.folder)
    if entry == "a-dangling-link":
        wiki.symlink_to(machine.folder)
    configure(machine.config, {**machine.vaults, "wiki": wiki}, default="alpha")

    refusal = machine.refused(path=target, mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT, refusal
    assert refusal.message == (
        f"Creating the catalog failed because {target} is already the folder of the configured"
        f" vault {owner}."
    )
    assert refusal.fix == "Choose another folder: a folder belongs to one configured vault."


@MODES
def test_a_folder_inside_a_file_is_refused_in_both_modes(mode: Any, machine: Machine) -> None:
    plain = machine.root / "plain.txt"
    plain.write_text("a file\n", encoding="utf-8")

    refusal = machine.refused(path=plain / CATALOG, mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT, refusal
    assert refusal.message == f"Creating the catalog failed because {plain} is not a folder."


@MODES
@pytest.mark.skipif(os.geteuid() == 0, reason="the superuser reads every folder")
def test_a_folder_that_cannot_be_read_is_refused_in_both_modes(mode: Any, machine: Machine) -> None:
    machine.folder.mkdir()
    configuration = machine.config.read_bytes()
    machine.folder.chmod(0)
    try:
        with pytest.raises(KnoticaError) as raised:
            machine.create(mode=mode, gather=gather_never)
    finally:
        machine.folder.chmod(0o755)

    assert raised.value.code is ErrorCode.INVALID_ARGUMENT, raised.value
    assert raised.value.message.startswith(
        f"Creating the catalog failed because {machine.folder} cannot be read"
    )
    assert machine.config.read_bytes() == configuration and not any(machine.folder.iterdir())


@MODES
def test_a_home_folder_of_no_user_is_refused_in_both_modes(mode: Any, machine: Machine) -> None:
    given = "~no-such-user-of-this-machine/catalog"

    refusal = machine.refused(path=given, mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT, refusal
    assert given in refusal.message and refusal.fix


@MODES
def test_a_path_holding_a_nul_byte_is_refused_in_both_modes(mode: Any, machine: Machine) -> None:
    refusal = machine.refused(path=f"{machine.folder}\0x", mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT, refusal
    assert "is not a path" in refusal.message and refusal.fix


def test_a_configured_vault_whose_path_holds_a_nul_byte_shares_no_folder(machine: Machine) -> None:
    configure(
        machine.config, {**machine.vaults, "odd": Path(f"{machine.folder}\0x")}, default="alpha"
    )

    assert isinstance(machine.create(mode="dry-run"), WouldCreate)


def test_a_mode_that_is_not_apply_writes_nothing(machine: Machine) -> None:
    before = machine.written()

    answered = machine.create(mode="dryrun")

    assert isinstance(answered, WouldCreate), answered
    assert machine.written() == before


@MODES
def test_a_catalog_already_registered_is_refused_naming_it(mode: Any, machine: Machine) -> None:
    machine.create()

    refusal = machine.refused(name="second", path=machine.root / "second", mode=mode)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert refusal.message == (
        f"Creating the catalog failed because this machine already has one: {CATALOG}."
    )
    assert refusal.fix == (
        "Refresh it with vault action=catalog_build mode=apply; a machine has one catalog."
    )
    assert not (machine.root / "second").exists()


@MODES
def test_two_configured_names_equal_once_case_is_folded_are_refused_naming_both(
    mode: Any, machine: Machine
) -> None:
    configure(machine.config, {**machine.vaults, "Alpha": machine.vaults["beta"]}, "alpha")

    refusal = machine.refused(mode=mode, gather=gather_never)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert "Alpha and alpha" in refusal.message, refusal.message
    assert not machine.folder.exists()


@MODES
@pytest.mark.parametrize("configuration", ["no-vault", "no-file"])
def test_no_vault_configured_is_refused_not_configured(
    configuration: str, mode: Any, machine: Machine
) -> None:
    if configuration == "no-vault":
        configure(machine.config, {}, default="")
    else:
        machine.config.unlink()

    with pytest.raises(KnoticaError) as raised:
        machine.create(mode=mode, gather=gather_never)

    refusal = raised.value
    assert refusal.code is ErrorCode.NOT_CONFIGURED, refusal
    assert refusal.message.startswith("Creating the catalog failed because ")
    expected = (
        NotConfiguredCause.NO_VAULT if configuration == "no-vault" else NotConfiguredCause.NO_FILE
    )
    assert refusal.not_configured_cause is expected
    assert not machine.folder.exists()
    assert (configuration == "no-file") != machine.config.exists()


@MODES
def test_a_listing_whose_folders_collide_is_refused_writing_nothing(
    mode: Any, machine: Machine
) -> None:
    def colliding(configured: ConfiguredVaults) -> FolderCollision:
        return FolderCollision("alpha", "beta")

    refusal = machine.refused(mode=mode, gather=colliding)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert "alpha and beta" in refusal.message and not machine.folder.exists()


# --- only a person creates it ---------------------------------------------------------------


@MODES
@pytest.mark.parametrize("principal", NOT_PERSONS, ids=lambda p: p.kind)
@pytest.mark.parametrize("arguments", ["sound", "no-name", "no-folder", "nothing-readable"])
def test_a_principal_that_is_not_a_person_is_refused_before_anything_is_read(
    arguments: str, principal: Principal, mode: Any, machine: Machine
) -> None:
    given: dict[str, Any] = {
        "sound": {},
        "no-name": {"name": ""},
        "no-folder": {"path": ""},
        "nothing-readable": {"path": machine.root / "missing" / "folder"},
    }[arguments]
    if arguments == "nothing-readable":
        machine.config.unlink()
        machine.config.mkdir()

    with pytest.raises(KnoticaError) as raised:
        machine.create(principal=principal, mode=mode, gather=gather_never, **given)

    refusal = raised.value
    assert refusal.code is ErrorCode.ACCESS_DENIED, refusal
    assert refusal.fix == PERSONS_FIX
    assert "principal_kind" not in str(refusal) and "--principal-kind" not in str(refusal)
    assert "person" in refusal.message and not machine.folder.exists()


def test_an_agent_under_a_policy_granting_instrument_is_still_refused(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    grants = dict(access.SHIPPED_POLICY.grants)
    grants["agent"] = grants["agent"] | {"instrument"}
    monkeypatch.setattr(access, "SHIPPED_POLICY", access.Policy(grants))

    refusal = machine.refused(principal=NOT_PERSONS[0], gather=gather_never)

    assert refusal.code is ErrorCode.ACCESS_DENIED and not machine.folder.exists()


# --- a failure part way ---------------------------------------------------------------------


@pytest.mark.parametrize("folder", ["absent", "empty"])
def test_a_failed_scaffold_leaves_no_catalog_and_no_registration(
    folder: str, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    if folder == "empty":
        machine.folder.mkdir()
    before = machine.written()

    def failing(*args: Any, **kwargs: Any) -> bool:
        raise KnoticaError(ErrorCode.GIT_ERROR, "the commit failed", fix="try again")

    monkeypatch.setattr(vault_scaffold, "_git_bootstrap", failing)

    with pytest.raises(KnoticaError, match="the commit failed"):
        machine.create()

    assert machine.written() == before
    assert machine.folder.exists() == (folder == "empty")


def test_a_failed_registration_leaves_the_folder_which_the_next_call_names(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    configuration = machine.config.read_bytes()

    def failing(*args: Any, **kwargs: Any) -> None:
        raise OSError("the disk is full")

    with monkeypatch.context() as patched:
        patched.setattr(create, "register_catalog", failing)
        with pytest.raises(OSError, match="the disk is full"):
            machine.create()

    assert machine.config.read_bytes() == configuration
    assert run_git(machine.folder, "rev-list", "HEAD").strip()
    refusal = machine.refused()
    assert refusal.message == f"Creating the catalog failed because {machine.folder} holds files."
