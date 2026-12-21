"""The loop's daemon walks the knowledge vaults only, never the catalog.

The machine: two knowledge vaults, ``alpha`` (the default) and ``beta``, each with its topic
switched on, and a catalog made by hand and registered as ``catalog_vault``. The catalog's folder
``vaults`` holds a switch record reading ``on`` at its tip, written by hand. The daemon's ticks,
``knotica service status`` and ``knotica service install`` never take the catalog for a vault nor
its folder for a topic, nor another entry whose path is the catalog's folder by another spelling;
with no entry named the catalog, the same folder is walked as any vault is.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from support.vault import run_git

from knotica.cli import main
from knotica.cli.common import EXIT_NOT_CONFIGURED, EXIT_SUCCESS
from knotica.service.manager import configured_topics, detect_platform, supervise

TOPIC = "agentic-systems"
CATALOG = "cat"
#: The catalog's folder of listing pages: a topic-shaped name the daemon would otherwise walk.
CATALOGS_FOLDER = "vaults"
SERVICE_MANAGER_PROGRAMS = frozenset({"launchctl", "systemctl"})


class Machine(NamedTuple):
    config: Path
    alpha: Path
    beta: Path
    catalog: Path


@pytest.fixture(autouse=True)
def _forbid_the_service_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail if any path under test reaches a real ``launchctl`` or ``systemctl``; git runs."""
    real_run = subprocess.run

    def _guarded(args: object, *rest: object, **kwargs: object) -> object:
        program = args[0] if isinstance(args, (list, tuple)) and args else args
        if program in SERVICE_MANAGER_PROGRAMS:
            raise AssertionError("a daemon-walk test reached a real service manager")
        return real_run(args, *rest, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", _guarded)


def _switch_on(vault: Path, topic: str) -> None:
    """Commit the topic's switch reading ``on``, the record a person's switch leaves."""
    record = vault / topic / ".knotica" / "autonomy.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text('{"schema_version": 1, "state": "on"}\n', encoding="utf-8")
    run_git(vault, "add", "--", str(record.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", f"switch {topic} on")


def _hand_made_catalog(folder: Path) -> Path:
    """A catalog folder with its schema, one listing page and a switch on its ``vaults`` folder."""
    page = folder / CATALOGS_FOLDER / "alpha" / "vault.md"
    page.parent.mkdir(parents=True)
    (folder / "SCHEMA.md").write_text("# The catalog\n", "utf-8")
    page.write_text("# alpha\n\nA knowledge vault.\n", "utf-8")
    for arguments in (
        ("init", "-q"),
        ("config", "user.name", "knotica-tests"),
        ("config", "user.email", "tests@knotica.invalid"),
        ("config", "commit.gpgsign", "false"),
        ("add", "-A"),
        ("commit", "-q", "-m", "catalog: made by hand"),
    ):
        run_git(folder, *arguments)
    _switch_on(folder, CATALOGS_FOLDER)
    return folder


def _configure(config: Path, *, default: str, catalog_vault: str | None, **vaults: Path) -> None:
    """Write the configuration: ``catalog_vault`` only when given, the entries in order."""
    catalog_line = "" if catalog_vault is None else f'catalog_vault = "{catalog_vault}"\n'
    tables = "".join(f'\n[vaults.{name}]\npath = "{path}"\n' for name, path in vaults.items())
    config.write_text(
        f'schema_version = 1\ndefault_vault = "{default}"\n{catalog_line}{tables}', "utf-8"
    )


@pytest.fixture
def machine(vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path) -> Machine:
    """``alpha`` and ``beta`` with their topic on, and the catalog registered beside them."""
    beta = tmp_path / "beta"
    shutil.copytree(vault_seed, beta)
    for vault in (template_vault, beta):
        _switch_on(vault, TOPIC)
    catalog = _hand_made_catalog(tmp_path / CATALOG)
    _configure(
        vault_config,
        default="alpha",
        catalog_vault=CATALOG,
        alpha=template_vault,
        beta=beta,
        cat=catalog,
    )
    return Machine(vault_config, template_vault, beta, catalog)


def _ticks(config: Path, *, cycles: int = 2) -> list[tuple[Path, str]]:
    """The ticks a bounded daemon gave over ``cycles`` cycles, with a fake tick."""
    ticks: list[tuple[Path, str]] = []
    supervise(
        config_path=config,
        run_topic=lambda root, topic: ticks.append((root, topic)),
        sleep=lambda _seconds: None,
        max_cycles=cycles,
    )
    return ticks


# --- the daemon's ticks ---------------------------------------------------------------------


def test_the_daemon_gives_no_tick_to_a_topic_of_the_catalog_switched_on_by_hand(
    machine: Machine,
) -> None:
    assert _ticks(machine.config) == [(machine.alpha, TOPIC), (machine.beta, TOPIC)] * 2


def test_the_walk_lists_the_knowledge_vaults_topics_and_nothing_of_the_catalog(
    machine: Machine,
) -> None:
    found = configured_topics(machine.config)

    assert {(item.vault, item.topic) for item in found} == {("alpha", TOPIC), ("beta", TOPIC)}
    assert machine.catalog not in {item.root for item in found}


@pytest.mark.parametrize(
    "catalog_vault",
    [None, "gone"],
    ids=["no-catalog-registered", "catalog-vault-naming-no-entry"],
)
def test_with_no_entry_named_the_catalog_every_entry_is_walked_as_at_the_base(
    machine: Machine, catalog_vault: str | None
) -> None:
    _configure(
        machine.config,
        default="alpha",
        catalog_vault=catalog_vault,
        alpha=machine.alpha,
        beta=machine.beta,
        cat=machine.catalog,
    )

    assert _ticks(machine.config, cycles=1) == [
        (machine.alpha, TOPIC),
        (machine.beta, TOPIC),
        (machine.catalog, CATALOGS_FOLDER),
    ]


def test_with_the_catalog_the_only_entry_no_topic_is_walked(machine: Machine) -> None:
    _configure(machine.config, default=CATALOG, catalog_vault=CATALOG, cat=machine.catalog)

    assert configured_topics(machine.config) == ()
    assert _ticks(machine.config) == []


def test_an_entry_named_like_the_catalog_but_for_case_is_a_knowledge_vault(
    machine: Machine,
) -> None:
    _configure(
        machine.config,
        default="alpha",
        catalog_vault=CATALOG,
        alpha=machine.alpha,
        Cat=machine.beta,
        cat=machine.catalog,
    )

    assert {item.vault for item in configured_topics(machine.config)} == {"alpha", "Cat"}
    assert set(_ticks(machine.config, cycles=1)) == {(machine.alpha, TOPIC), (machine.beta, TOPIC)}


def _linked(catalog: Path) -> Path:
    link = catalog.with_name("link-to-the-catalog")
    link.symlink_to(catalog, target_is_directory=True)
    return link


def _cased(catalog: Path) -> Path:
    variant = catalog.with_name(catalog.name.upper())
    if not variant.is_dir():
        pytest.skip("this volume tells the cases of a path apart")
    return variant


@pytest.mark.parametrize(
    "spelled",
    [
        pytest.param(lambda catalog: catalog, id="the-same-path"),
        pytest.param(_linked, id="a-link-to-it"),
        pytest.param(_cased, id="its-path-in-another-case"),
    ],
)
def test_an_entry_whose_folder_is_the_catalogs_under_another_name_is_not_walked(
    machine: Machine, spelled: Callable[[Path], Path]
) -> None:
    _configure(
        machine.config,
        default="alpha",
        catalog_vault=CATALOG,
        alias=spelled(machine.catalog),
        alpha=machine.alpha,
        beta=machine.beta,
        cat=machine.catalog,
    )

    assert {item.vault for item in configured_topics(machine.config)} == {"alpha", "beta"}
    assert _ticks(machine.config, cycles=1) == [(machine.alpha, TOPIC), (machine.beta, TOPIC)]


# --- the service's commands -----------------------------------------------------------------


def test_service_status_lists_the_knowledge_vaults_topics_and_nothing_of_the_catalog(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["service", "status", "--json"]) == EXIT_SUCCESS

    topics = json.loads(capsys.readouterr().out)["topics"]
    assert {(entry["vault"], entry["topic"]) for entry in topics} == {
        ("alpha", TOPIC),
        ("beta", TOPIC),
    }
    assert {entry["autonomy"] for entry in topics} == {"on"}


def test_service_status_narrowed_to_the_catalog_lists_no_topic(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["service", "status", "--vault", CATALOG, "--json"]) == EXIT_SUCCESS

    assert json.loads(capsys.readouterr().out)["topics"] == []


def test_service_install_given_the_catalog_is_refused_as_a_vault_that_does_not_resolve(
    machine: Machine, isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["service", "install", "--vault", CATALOG]) == EXIT_NOT_CONFIGURED

    err = capsys.readouterr().err
    assert f"Using {CATALOG} as the vault failed because it is the catalog" in err
    assert "To fix" in err
    assert not detect_platform().unit_path(isolated_home).exists()
