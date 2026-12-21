"""What the overview reads of each vault's connection to the catalog, and of the catalog itself.

Each state of the control center's table is built on a scratch machine: knowledge vaults made by
the shared world, a catalog folder with a stamp and a trailer-bearing build commit, and a
configuration file. The overview is read through ``read_overview`` and judged on the values it
renders, the same plain values both surfaces print. No model, nothing billed.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core import overview_read
from knotica.core.catalog.state import CatalogRead, read_catalog
from knotica.core.config import configured_vaults
from knotica.core.goals.record import UtcSecond
from knotica.core.overview import (
    CatalogHole,
    CatalogRow,
    Overview,
    VaultHole,
    VaultRead,
    render_overview,
)
from knotica.core.overview_read import read_overview
from knotica.core.vault_charter import CHARTER_PATH, VaultCharter, VaultKind
from knotica.core.vcs import VaultVcs

from .worlds import (
    OWNER,
    Topic,
    World,
    build_commit,
    catalog_folder,
    commit_all,
    configure,
    hand_commit,
    knowledge_vault,
    stamp_of_vaults,
    tip_of,
)

CATALOG = "knotica-catalog"
SECOND_BUILD_AT = "2026-12-05T10:00:00Z"
HAND_AT = "2026-12-07T10:00:00Z"
THIRD_BUILD_AT = "2026-12-09T10:00:00Z"
SUBJECT = VaultCharter(
    schema_version=1,
    kind=VaultKind.SUBJECT,
    summary="Rocks and the minerals in them.",
    covers=("basalt", "gneiss"),
    leaves_out=("sonatas",),
    owner_words="I keep this vault by the harbour.",
    approved_at=UtcSecond("2026-12-02T09:00:00Z"),
    approved_by=OWNER,
)
UNREADABLE_CHARTER = "this is not a charter {{{\n"
Charters = Mapping[str, "VaultCharter | str | None"]
Make = Callable[..., World]


@pytest.fixture
def make(vault_seed: Path, tmp_path: Path) -> Make:
    """A machine of the named vaults, each with the charter given (a record, raw text or none)."""

    def build(charters: Charters, *, with_catalog: bool = True) -> World:
        made = {
            name: vault_with_charter(vault_seed, tmp_path, name, charter)
            for name, charter in charters.items()
        }
        stamp = stamp_of_vaults(made)
        folder = catalog_folder(tmp_path / CATALOG, stamp)
        config = tmp_path / "config.toml"
        listed = {**made, CATALOG: folder} if with_catalog else dict(made)
        configure(config, listed, next(iter(made)), CATALOG if with_catalog else "")
        return World(config, made, folder, stamp)

    return build


def vault_with_charter(
    seed: Path, root: Path, name: str, charter: VaultCharter | str | None
) -> Path:
    topics = {"field-notes": Topic(description=f"About {name}.")}
    record = charter if isinstance(charter, VaultCharter) else None
    vault = knowledge_vault(seed, root, name, topics, charter=record)
    if isinstance(charter, str):
        (vault / CHARTER_PATH).parent.mkdir(parents=True, exist_ok=True)
        (vault / CHARTER_PATH).write_text(charter, encoding="utf-8")
        commit_all(vault, "a charter nothing can read")
    return vault


def read(config: Path) -> list[dict[str, Any]]:
    overview = read_overview(config)
    assert isinstance(overview, Overview), overview
    return render_overview(overview)["vaults"]  # type: ignore[no-any-return]


def row(config: Path, name: str) -> dict[str, Any]:
    return next(entry for entry in read(config) if entry["name"] == name)


def standing(config: Path, name: str) -> tuple[str, str | None]:
    entry = row(config, name)
    return entry["managed"], entry.get("managed_reason")


def commit_a_page(vault: Path) -> None:
    (vault / "field-notes" / "wiki").mkdir(parents=True, exist_ok=True)
    (vault / "field-notes" / "wiki" / "new-page.md").write_text("# A new page\n", encoding="utf-8")
    commit_all(vault, "a page")


def rebuild(world: World, at: str) -> None:
    build_commit(world.catalog, stamp_of_vaults(world.vaults), at)


# --- the ten states of a vault ----------------------------------------------------------------


def test_a_vault_with_no_charter_and_no_catalog_registered_is_on_its_own_for_want_of_a_charter(
    make: Make,
) -> None:
    world = make({"alpha": None}, with_catalog=False)

    assert standing(world.config, "alpha") == ("standalone", "no_charter")


def test_a_chartered_vault_with_no_catalog_registered_is_on_its_own_for_want_of_a_catalog(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT}, with_catalog=False)

    assert standing(world.config, "alpha") == ("standalone", "no_catalog")


def test_a_chartered_vault_whose_registered_catalog_folder_was_removed_says_it_cannot_be_read(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    shutil.rmtree(world.catalog)

    assert standing(world.config, "alpha") == ("standalone", "catalog_unreadable")


def test_a_chartered_vault_configured_after_the_newest_build_is_not_listed(
    make: Make, vault_seed: Path, tmp_path: Path
) -> None:
    world = make({"alpha": SUBJECT})
    added = vault_with_charter(vault_seed, tmp_path, "gamma", SUBJECT)
    configure(
        world.config, {**world.vaults, "gamma": added, CATALOG: world.catalog}, "alpha", CATALOG
    )

    assert standing(world.config, "gamma") == ("standalone", "not_listed")


def test_a_chartered_vault_listed_at_its_newest_commit_is_connected(make: Make) -> None:
    world = make({"alpha": SUBJECT})

    assert standing(world.config, "alpha") == ("connected", None)


def test_a_page_committed_after_the_build_makes_the_vault_stale(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    commit_a_page(world.vaults["alpha"])

    assert standing(world.config, "alpha") == ("stale", None)


def test_the_next_build_makes_it_connected_again(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    commit_a_page(world.vaults["alpha"])
    rebuild(world, SECOND_BUILD_AT)

    assert standing(world.config, "alpha") == ("connected", None)


def test_a_charter_that_cannot_be_read_keeps_a_listed_vault_on_its_own(make: Make) -> None:
    world = make({"alpha": UNREADABLE_CHARTER})

    assert standing(world.config, "alpha") == ("standalone", "charter_unreadable")


def test_a_vault_with_no_charter_stays_on_its_own_though_it_is_listed_at_its_newest_commit(
    make: Make,
) -> None:
    world = make({"alpha": None})

    assert standing(world.config, "alpha") == ("standalone", "no_charter")


def test_a_vault_whose_folder_is_missing_is_a_hole_with_its_reason_as_at_the_base(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT, "beta": SUBJECT})
    shutil.rmtree(world.vaults["beta"])

    entry = row(world.config, "beta")

    assert entry == {
        "name": "beta",
        "default": False,
        "managed": "standalone",
        "status": "unavailable",
        "reason": "missing",
    }


def test_each_vault_of_a_machine_reads_the_state_of_its_own_charter_and_its_own_listing(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT, "beta": None, "gamma": UNREADABLE_CHARTER})
    commit_a_page(world.vaults["alpha"])

    states = {name: standing(world.config, name) for name in world.vaults}

    assert states == {
        "alpha": ("stale", None),
        "beta": ("standalone", "no_charter"),
        "gamma": ("standalone", "charter_unreadable"),
    }


# --- a state changes what is said of a vault and nothing it holds -----------------------------


def test_a_vaults_topics_and_attention_are_the_same_whatever_the_catalog_says_of_it(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    alone = tmp_config_without_catalog(world)
    listed = row(world.config, "alpha")

    on_its_own = row(alone, "alpha")

    assert (listed["topics"], listed["attention"]) == (
        on_its_own["topics"],
        on_its_own["attention"],
    )
    assert listed["managed"] != on_its_own["managed"]


def tmp_config_without_catalog(world: World) -> Path:
    alone = world.config.with_name("alone.toml")
    configure(alone, dict(world.vaults), next(iter(world.vaults)))
    return alone


@pytest.mark.parametrize("state", ["connected", "stale", "no_catalog", "no_charter"])
def test_no_state_raises_an_attention_signal_or_counts_one(make: Make, state: str) -> None:
    charters: dict[str, Any] = {"alpha": None if state == "no_charter" else SUBJECT}
    world = make(charters, with_catalog=state != "no_catalog")
    if state == "stale":
        commit_a_page(world.vaults["alpha"])

    entry = row(world.config, "alpha")

    assert entry["attention"] == {"blocked": 0, "waiting": 0, "running": 0}
    assert all(topic["signals"] == [] for topic in entry["topics"])


# --- the catalog's own row --------------------------------------------------------------------


def catalog_row(config: Path) -> dict[str, Any]:
    return row(config, CATALOG)


def test_a_catalog_built_and_nothing_changed_since_reads_current_with_its_build_and_its_count(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT, "beta": SUBJECT})

    entry = catalog_row(world.config)

    assert entry == {
        "name": CATALOG,
        "default": False,
        "managed": "catalog",
        "status": "catalog",
        "catalog_state": "current",
        "built_at": "2026-12-01T10:00:00Z",
        "built_commit": tip_of(world.catalog),
        "vaults_listed": 2,
    }


def test_the_catalog_reads_stale_after_a_page_is_committed_in_a_listed_vault(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    commit_a_page(world.vaults["alpha"])

    assert catalog_row(world.config)["catalog_state"] == "stale"


def test_the_catalog_reads_stale_after_a_vault_is_added_to_the_configuration(
    make: Make, vault_seed: Path, tmp_path: Path
) -> None:
    world = make({"alpha": SUBJECT})
    added = vault_with_charter(vault_seed, tmp_path, "gamma", SUBJECT)
    configure(
        world.config, {**world.vaults, "gamma": added, CATALOG: world.catalog}, "alpha", CATALOG
    )

    assert catalog_row(world.config)["catalog_state"] == "stale"


def test_the_catalog_reads_stale_after_a_listed_vault_is_removed_from_the_configuration(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT, "beta": SUBJECT})
    configure(
        world.config, {"alpha": world.vaults["alpha"], CATALOG: world.catalog}, "alpha", CATALOG
    )

    assert catalog_row(world.config)["catalog_state"] == "stale"


def test_a_commit_made_by_hand_in_the_catalog_reads_changed_by_hand_whatever_else_holds(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    commit_a_page(world.vaults["alpha"])
    hand_commit(world.catalog, HAND_AT)

    assert catalog_row(world.config)["catalog_state"] == "changed_by_hand"


def test_the_next_build_after_a_hand_commit_reads_current_again_with_the_new_build(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    hand_commit(world.catalog, HAND_AT)
    rebuild(world, THIRD_BUILD_AT)

    entry = catalog_row(world.config)

    assert (entry["catalog_state"], entry["built_at"], entry["built_commit"]) == (
        "current",
        THIRD_BUILD_AT,
        tip_of(world.catalog),
    )


def test_a_registered_catalog_whose_folder_is_missing_is_a_hole_with_its_reason(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    shutil.rmtree(world.catalog)

    assert catalog_row(world.config) == {
        "name": CATALOG,
        "default": False,
        "managed": "catalog",
        "status": "unavailable",
        "reason": "missing",
    }


def test_a_folder_that_holds_no_stamp_is_a_hole_naming_the_stamp(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    run_git(world.catalog, "rm", "-q", ".knotica/catalog.json")
    run_git(world.catalog, "commit", "-q", "-m", "drop the stamp")

    entry = catalog_row(world.config)

    assert (entry["status"], entry["reason"]) == ("unavailable", "no_stamp")


def test_the_catalog_is_one_row_in_the_listings_order_and_never_a_knowledge_vault(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT, "zulu": SUBJECT})
    overview = read_overview(world.config)
    assert isinstance(overview, Overview)

    kinds = [(entry.name, type(entry)) for entry in overview.vaults]

    assert kinds == [("alpha", VaultRead), (CATALOG, CatalogRow), ("zulu", VaultRead)]


def test_a_hole_of_the_catalog_is_its_own_type_and_never_a_vault_hole(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    shutil.rmtree(world.catalog)
    overview = read_overview(world.config)
    assert isinstance(overview, Overview)

    found = [type(entry) for entry in overview.vaults if entry.name == CATALOG]

    assert found == [CatalogHole] and VaultHole not in found


def test_the_catalog_has_no_topics_and_no_attention_counts(make: Make) -> None:
    world = make({"alpha": SUBJECT})

    assert not {"topics", "attention", "last_activity"} & set(catalog_row(world.config))


def test_no_catalog_registered_means_no_catalog_row(make: Make) -> None:
    world = make({"alpha": SUBJECT}, with_catalog=False)

    assert [entry["name"] for entry in read(world.config)] == ["alpha"]


def test_a_second_entry_on_the_catalogs_folder_is_not_read_as_a_knowledge_vault(
    make: Make,
) -> None:
    world = make({"alpha": SUBJECT})
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], CATALOG: world.catalog, "alias": world.catalog},
        "alpha",
        CATALOG,
    )

    assert [entry["name"] for entry in read(world.config)] == ["alpha", CATALOG]


# --- what one call costs ----------------------------------------------------------------------


def test_the_catalog_is_read_once_for_the_whole_call(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = make({"alpha": SUBJECT, "beta": SUBJECT, "gamma": SUBJECT})
    asked: list[object] = []

    def counting(configured: Any) -> Any:
        asked.append(configured)
        return read_catalog(configured)

    monkeypatch.setattr(overview_read, "read_catalog", counting)

    read(world.config)

    assert len(asked) == 1


def test_a_vault_is_never_asked_for_the_catalog_as_a_knowledge_vault(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = make({"alpha": SUBJECT})
    opened: list[Path] = []
    original = VaultVcs.__init__

    def counting(self: VaultVcs, root: Any) -> None:
        opened.append(Path(root))
        original(self, root)

    monkeypatch.setattr(VaultVcs, "__init__", counting)

    read(world.config)

    assert opened.count(world.vaults["alpha"]) == 2 and opened.count(world.catalog) == 1


def test_a_vault_costs_the_same_git_processes_for_two_topics_as_for_twenty_with_a_catalog(
    make: Make, vault_seed: Path, tmp_path: Path
) -> None:
    from support.bound import create_topic

    from knotica.store.local import LocalFSStore

    world = make({"alpha": SUBJECT})
    few = _processes(world.config)
    for number in range(18):
        create_topic(
            LocalFSStore(world.vaults["alpha"]), world.vaults["alpha"], f"topic-{number:02d}"
        )
        # A topic commit moves the tip, so the stamp is rebuilt: the machine stays connected.
    rebuild(world, SECOND_BUILD_AT)

    many = _processes(world.config)

    assert few == many > 0


def _processes(config: Path) -> int:
    started: list[str] = []
    original = VaultVcs._run

    def counted(self: VaultVcs, arguments: Any, **kwargs: Any) -> Any:
        started.append(arguments[0])
        return original(self, arguments, **kwargs)

    VaultVcs._run = counted  # type: ignore[method-assign]
    try:
        read(config)
    finally:
        VaultVcs._run = original  # type: ignore[method-assign]
    return len(started)


def test_the_connection_is_read_from_the_default_tip_and_not_the_working_tree(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    (world.vaults["alpha"] / CHARTER_PATH).write_text(UNREADABLE_CHARTER, encoding="utf-8")

    assert standing(world.config, "alpha") == ("connected", None)


def test_the_catalog_read_the_overview_shows_is_the_one_the_state_module_reads(make: Make) -> None:
    world = make({"alpha": SUBJECT})
    configured = configured_vaults(world.config)
    found = read_catalog(configured)  # type: ignore[arg-type]
    assert isinstance(found, CatalogRead)

    entry = catalog_row(world.config)

    assert (entry["catalog_state"], entry["built_commit"], entry["vaults_listed"]) == (
        found.state.value,
        found.built_commit,
        found.vaults_listed,
    )
