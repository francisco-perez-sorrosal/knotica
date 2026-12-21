"""The catalog's own state: current, stale, or changed by hand, and the facts of its newest build.

``read_catalog`` reads a registered catalog once per call, at its default branch's tip: the stamp,
the commit history for the newest commit's operation and the newest build's time and hash, and
each configured knowledge vault's tip. Its state is derived, never stored: a commit made by hand
beats everything else, then any vault the stamp lists at an older commit, leaves out or no longer
names, else the catalog is current. Each way a catalog cannot be read answers a reason, never an
exception. The last section pins the shared world the other lanes build their machines from.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_status_porcelain, run_git

from knotica.core.catalog.listing import folder_of
from knotica.core.catalog.stamp import STAMP_PATH, HoleEntry, ReadEntry, Stamp, parse_stamp
from knotica.core.catalog.state import (
    CatalogProblem,
    CatalogRead,
    CatalogState,
    CatalogUnreadable,
    Freshness,
    NoCatalog,
    read_catalog,
)
from knotica.core.config import ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.goals.record import Charter, UtcSecond, charter_path, render_charter
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.vault_charter import CHARTER_PATH, CharterSet, VaultCharter, VaultKind, parse
from knotica.core.vault_charter import render as render_vault_charter
from knotica.core.vcs import VaultVcs

from .worlds import (
    FIRST_BUILD_AT,
    OWNER,
    Topic,
    World,
    build_commit,
    catalog_folder,
    catalogued_machine,
    commit_all,
    configure,
    hand_commit,
    knowledge_vault,
    stamp_of_vaults,
    tip_of,
)

SECOND_BUILD_AT = "2026-12-05T10:00:00Z"
THIRD_BUILD_AT = "2026-12-09T10:00:00Z"
HAND_AT = "2026-12-07T10:00:00Z"
APPROVED_AT = UtcSecond("2026-12-02T09:00:00Z")
Machine = Callable[..., World]


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path) -> Machine:
    """A world of ``alpha`` and ``beta`` (more by name), the catalog listing each at its tip."""

    def make(*names: str) -> World:
        vaults = {name: {"field-notes": Topic(description=f"About {name}.")} for name in names}
        return catalogued_machine(vault_seed, tmp_path, vaults or {"alpha": {}, "beta": {}})

    return make


def configured(world: World) -> ConfiguredVaults:
    found = configured_vaults(world.config)
    assert isinstance(found, ConfiguredVaults), found
    return found


def read(world: World) -> CatalogRead:
    found = read_catalog(configured(world))
    assert isinstance(found, CatalogRead), found
    return found


def unreadable(world: World) -> CatalogProblem | VaultProblem:
    found = read_catalog(configured(world))
    assert isinstance(found, CatalogUnreadable), found
    return found.reason


def commit_page(vault: Path) -> str:
    (vault / "field-notes").mkdir(exist_ok=True)
    (vault / "field-notes" / "later.md").write_text(
        "A page made after the build.\n", encoding="utf-8"
    )
    return commit_all(vault, "a page after the build")


def rebuild(world: World, at: str = SECOND_BUILD_AT) -> str:
    return build_commit(world.catalog, stamp_of_vaults(world.vaults), at)


# ---------------------------------------------------------------------------
# The state is a pure derivation of two facts
# ---------------------------------------------------------------------------

LISTING = Stamp((ReadEntry("alpha", folder_of("alpha"), "c1"),))
NOTHING_STALE = Freshness((), (), ())


def a_read(*, by_hand: bool, freshness: Freshness) -> CatalogRead:
    return CatalogRead(LISTING, by_hand, freshness, FIRST_BUILD_AT, "c1")


@pytest.mark.parametrize(
    "freshness",
    [Freshness(("alpha",), (), ()), Freshness((), ("beta",), ()), Freshness((), (), ("gamma",))],
    ids=["listed older", "not listed", "no longer configured"],
)
def test_each_way_a_vault_differs_from_the_stamp_makes_the_catalog_stale(
    freshness: Freshness,
) -> None:
    assert a_read(by_hand=False, freshness=freshness).state is CatalogState.STALE


def test_a_catalog_nothing_differs_in_is_current() -> None:
    assert a_read(by_hand=False, freshness=NOTHING_STALE).state is CatalogState.CURRENT


@pytest.mark.parametrize("freshness", [NOTHING_STALE, Freshness(("alpha",), ("beta",), ("gamma",))])
def test_a_commit_made_by_hand_beats_every_other_state(freshness: Freshness) -> None:
    assert a_read(by_hand=True, freshness=freshness).state is CatalogState.CHANGED_BY_HAND


def test_the_states_are_the_three_words_the_wire_carries() -> None:
    assert [state.value for state in CatalogState] == ["changed_by_hand", "stale", "current"]


def test_the_number_of_vaults_listed_is_the_stamps() -> None:
    assert a_read(by_hand=False, freshness=NOTHING_STALE).vaults_listed == 1


# ---------------------------------------------------------------------------
# The three states, read from a real catalog
# ---------------------------------------------------------------------------


def test_a_catalog_built_from_every_vault_at_its_tip_is_current(machine: Machine) -> None:
    found = read(machine())

    assert (found.state, found.freshness) == (CatalogState.CURRENT, NOTHING_STALE)


def test_a_page_committed_in_a_listed_vault_makes_the_catalog_stale(machine: Machine) -> None:
    world = machine()
    commit_page(world.vaults["alpha"])

    found = read(world)

    assert (found.state, found.freshness) == (CatalogState.STALE, Freshness(("alpha",), (), ()))


def test_a_vault_added_to_the_configuration_makes_the_catalog_stale(
    machine: Machine, vault_seed: Path, tmp_path: Path
) -> None:
    world = machine()
    delta = knowledge_vault(vault_seed, tmp_path, "delta")
    configure(
        world.config,
        {**world.vaults, "delta": delta, "knotica-catalog": world.catalog},
        default="alpha",
        catalog="knotica-catalog",
    )

    found = read(world)

    assert (found.state, found.freshness) == (CatalogState.STALE, Freshness((), ("delta",), ()))


def test_a_listed_vault_removed_from_the_configuration_makes_the_catalog_stale(
    machine: Machine,
) -> None:
    world = machine()
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], "knotica-catalog": world.catalog},
        default="alpha",
        catalog="knotica-catalog",
    )

    found = read(world)

    assert (found.state, found.freshness) == (CatalogState.STALE, Freshness((), (), ("beta",)))


def test_the_vaults_that_differ_are_named_each_list_in_name_order(
    machine: Machine, vault_seed: Path, tmp_path: Path
) -> None:
    world = machine("alpha", "beta", "gamma")
    for name in ("gamma", "alpha"):
        commit_page(world.vaults[name])
    added = {name: knowledge_vault(vault_seed, tmp_path, name) for name in ("zeta", "delta")}
    configure(
        world.config,
        {**{n: p for n, p in world.vaults.items() if n != "beta"}, **added, "cat": world.catalog},
        default="alpha",
        catalog="cat",
    )

    assert read(world).freshness == Freshness(("alpha", "gamma"), ("delta", "zeta"), ("beta",))


def test_a_commit_made_by_hand_makes_the_catalog_changed_by_hand(machine: Machine) -> None:
    world = machine()
    hand_commit(world.catalog, HAND_AT)

    assert read(world).state is CatalogState.CHANGED_BY_HAND


def test_a_hand_commit_wins_over_a_stale_catalog_and_the_staleness_is_still_told(
    machine: Machine,
) -> None:
    world = machine()
    commit_page(world.vaults["beta"])
    hand_commit(world.catalog, HAND_AT)

    found = read(world)

    assert (found.state, found.freshness.listed_older) == (CatalogState.CHANGED_BY_HAND, ("beta",))


def test_the_next_build_makes_a_hand_changed_catalog_current_again(machine: Machine) -> None:
    world = machine()
    hand_commit(world.catalog, HAND_AT)
    rebuild(world, THIRD_BUILD_AT)

    assert read(world).state is CatalogState.CURRENT


def test_a_commit_whose_trailer_block_is_incomplete_is_not_a_build(machine: Machine) -> None:
    world = machine()
    (world.catalog / "note.md").write_text("Added under half a block.\n", encoding="utf-8")
    commit_all(world.catalog, "half a block\n\nKnotica-Operation: catalog-build", HAND_AT)

    assert read(world).state is CatalogState.CHANGED_BY_HAND


def test_a_stamp_edited_by_hand_with_the_trailers_of_a_build_removed_is_changed_by_hand(
    machine: Machine,
) -> None:
    world = machine()
    build_commit(world.catalog, Stamp(world.stamp.vaults[:1]), HAND_AT, by_hand=True)

    assert read(world).state is CatalogState.CHANGED_BY_HAND


# ---------------------------------------------------------------------------
# The newest build's time and hash, and how many vaults the stamp lists
# ---------------------------------------------------------------------------


def test_the_build_facts_are_the_newest_builds_not_the_newest_commits(machine: Machine) -> None:
    world = machine()
    newest_build = rebuild(world, SECOND_BUILD_AT)
    hand_commit(world.catalog, HAND_AT)

    found = read(world)

    assert (found.built_commit, found.built_at) == (newest_build, SECOND_BUILD_AT)


def test_the_build_time_is_utc_text_of_the_commits_instant(machine: Machine) -> None:
    assert read(machine()).built_at == FIRST_BUILD_AT


def test_a_catalog_whose_history_holds_no_build_has_no_build_time_or_hash(
    vault_seed: Path, tmp_path: Path
) -> None:
    vaults = {"alpha": knowledge_vault(vault_seed, tmp_path, "alpha")}
    folder = catalog_folder(tmp_path / "cat", stamp_of_vaults(vaults), by_hand=True)
    configure(tmp_path / "config.toml", {**vaults, "cat": folder}, default="alpha", catalog="cat")

    found = read_catalog(configured_vaults(tmp_path / "config.toml"))  # type: ignore[arg-type]

    assert isinstance(found, CatalogRead)
    assert (found.built_at, found.built_commit, found.state) == (
        None,
        None,
        CatalogState.CHANGED_BY_HAND,
    )


def test_the_number_listed_counts_every_vault_the_stamp_names_holes_included(
    machine: Machine,
) -> None:
    world = machine()
    hole = HoleEntry("gamma", folder_of("gamma"), VaultProblem.MISSING)
    build_commit(world.catalog, Stamp((*world.stamp.vaults, hole)), SECOND_BUILD_AT)

    assert read(world).vaults_listed == 3


def test_a_vault_the_stamp_lists_as_a_hole_and_that_is_still_a_hole_is_current(
    machine: Machine, tmp_path: Path
) -> None:
    world = machine()
    hole = HoleEntry("gamma", folder_of("gamma"), VaultProblem.MISSING)
    build_commit(world.catalog, Stamp((*world.stamp.vaults, hole)), SECOND_BUILD_AT)
    configure(
        world.config,
        {**world.vaults, "gamma": tmp_path / "nowhere", "knotica-catalog": world.catalog},
        default="alpha",
        catalog="knotica-catalog",
    )

    assert read(world).state is CatalogState.CURRENT


def test_a_vault_listed_as_a_hole_that_reads_again_is_listed_at_an_older_state(
    machine: Machine,
) -> None:
    world = machine()
    hole = HoleEntry("beta", folder_of("beta"), VaultProblem.MISSING)
    listed = Stamp((world.stamp.vaults[0], hole))
    build_commit(world.catalog, listed, SECOND_BUILD_AT)

    assert read(world).freshness.listed_older == ("beta",)


def test_a_vault_listed_as_read_that_can_no_longer_be_read_is_listed_at_an_older_state(
    machine: Machine, tmp_path: Path
) -> None:
    world = machine()
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], "beta": tmp_path / "gone", "k": world.catalog},
        default="alpha",
        catalog="k",
    )

    assert read(world).freshness.listed_older == ("beta",)


def test_a_vaults_commit_moved_since_the_build_not_just_any_commit_makes_it_older(
    machine: Machine,
) -> None:
    world = machine()
    run_git(world.vaults["alpha"], "commit", "--allow-empty", "-q", "-m", "moved")
    assert tip_of(world.vaults["alpha"]) != world.stamp.vaults[0].commit  # type: ignore[union-attr]

    assert read(world).freshness.listed_older == ("alpha",)


# ---------------------------------------------------------------------------
# Each way a catalog cannot be read answers a reason and never raises
# ---------------------------------------------------------------------------


def test_with_no_catalog_registered_the_answer_is_no_catalog(
    vault_seed: Path, tmp_path: Path
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    configure(tmp_path / "config.toml", {"alpha": alpha}, default="alpha")

    assert read_catalog(configured_vaults(tmp_path / "config.toml")) == NoCatalog()  # type: ignore[arg-type]


def test_a_catalog_name_that_names_no_entry_is_unreadable_with_no_path(machine: Machine) -> None:
    world = machine()
    configure(world.config, dict(world.vaults), default="alpha", catalog="knotica-catalog")

    assert unreadable(world) is VaultProblem.NO_PATH


def test_a_catalog_whose_folder_was_removed_is_unreadable_as_missing(machine: Machine) -> None:
    world = machine()
    shutil.rmtree(world.catalog)

    assert unreadable(world) is VaultProblem.MISSING


def test_a_catalog_folder_that_is_not_a_git_repository_is_unreadable_as_not_git(
    machine: Machine,
) -> None:
    world = machine()
    shutil.rmtree(world.catalog / ".git")

    assert unreadable(world) is VaultProblem.NOT_GIT


def test_a_catalog_with_no_commit_is_unreadable_for_having_none(
    machine: Machine, tmp_path: Path
) -> None:
    world = machine()
    empty = tmp_path / "empty-catalog"
    empty.mkdir()
    run_git(empty, "init", "-q", "-b", "main")
    (empty / "SCHEMA.md").write_text("# The catalog\n", encoding="utf-8")
    configure(world.config, {**world.vaults, "k": empty}, default="alpha", catalog="k")

    assert unreadable(world) is CatalogProblem.NO_COMMIT


def test_a_catalog_whose_tip_holds_no_stamp_is_unreadable_for_having_none(
    machine: Machine,
) -> None:
    world = machine()
    run_git(world.catalog, "rm", "-q", STAMP_PATH)
    commit_all(world.catalog, "the record removed", HAND_AT)

    assert unreadable(world) is CatalogProblem.NO_STAMP


@pytest.mark.parametrize("field", ["schema_version", "layout"])
def test_a_stamp_of_a_newer_version_or_layout_is_unreadable_as_newer(
    machine: Machine, field: str
) -> None:
    world = machine()
    record = json.loads((world.catalog / STAMP_PATH).read_text(encoding="utf-8"))
    record[field] += 1
    (world.catalog / STAMP_PATH).write_text(json.dumps(record), encoding="utf-8")
    commit_all(world.catalog, "a newer record", HAND_AT)

    assert unreadable(world) is CatalogProblem.NEWER_STAMP


@pytest.mark.parametrize(
    "content", [b"not json at all", b'{"schema_version": 1}', b"\xff\xfe not utf-8"]
)
def test_a_stamp_that_is_no_stamp_or_no_text_is_unreadable(
    machine: Machine, content: bytes
) -> None:
    world = machine()
    (world.catalog / STAMP_PATH).write_bytes(content)
    commit_all(world.catalog, "a broken record", HAND_AT)

    assert unreadable(world) is CatalogProblem.STAMP_UNREADABLE


def test_a_stamp_that_is_a_link_is_unreadable_and_is_never_followed(machine: Machine) -> None:
    world = machine()
    outside = world.catalog.parent / "elsewhere.json"
    outside.write_text((world.catalog / STAMP_PATH).read_text(encoding="utf-8"), encoding="utf-8")
    (world.catalog / STAMP_PATH).unlink()
    os.symlink(outside, world.catalog / STAMP_PATH)
    commit_all(world.catalog, "the record is a link", HAND_AT)

    assert unreadable(world) is CatalogProblem.STAMP_UNREADABLE


def test_a_catalog_unreadable_without_a_stated_reason_reads_as_one_that_could_not_be_read() -> None:
    assert CatalogUnreadable().reason is VaultProblem.UNREADABLE


def test_the_reasons_a_catalog_cannot_be_read_for_are_closed_and_spelled_for_the_wire() -> None:
    assert [reason.value for reason in CatalogProblem] == [
        "no_commit",
        "no_stamp",
        "newer_stamp",
        "stamp_unreadable",
    ]


# ---------------------------------------------------------------------------
# What is read, how often, and that nothing is written
# ---------------------------------------------------------------------------


def test_the_stamp_is_read_at_the_catalogs_tip_never_from_its_working_tree(
    machine: Machine,
) -> None:
    world = machine()
    (world.catalog / STAMP_PATH).write_text("{}", encoding="utf-8")

    assert read(world).state is CatalogState.CURRENT


def _counted(monkeypatch: pytest.MonkeyPatch, name: str) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    original = getattr(VaultVcs, name)

    def counting(self: VaultVcs, *arguments: Any, **keywords: Any) -> Any:
        calls.append(arguments)
        return original(self, *arguments, **keywords)

    monkeypatch.setattr(VaultVcs, name, counting)
    return calls


def test_the_stamp_and_the_commit_facts_are_each_read_once_whatever_the_vault_count(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = machine("alpha", "beta", "gamma", "delta", "epsilon", "zeta")
    stamp_reads = _counted(monkeypatch, "text_at")
    history_reads = _counted(monkeypatch, "history_rows")
    tip_reads = _counted(monkeypatch, "default_tip")

    read(world)

    assert (len(stamp_reads), len(history_reads), len(tip_reads)) == (1, 1, 6 + 1)


def test_a_read_changes_no_commit_and_leaves_the_working_tree_as_it_was(machine: Machine) -> None:
    world = machine()
    before = (tip_of(world.catalog), git_status_porcelain(world.catalog))

    read(world)

    assert (tip_of(world.catalog), git_status_porcelain(world.catalog)) == before


# ---------------------------------------------------------------------------
# The shared world other lanes build on
# ---------------------------------------------------------------------------

SUBJECT = VaultCharter(
    schema_version=1,
    kind=VaultKind.SUBJECT,
    summary="Rocks and the minerals in them.",
    covers=("basalt", "gneiss"),
    leaves_out=("sonatas",),
    owner_words="I keep this vault by the harbour.",
    approved_at=APPROVED_AT,
    approved_by=OWNER,
)
TOPIC_CHARTER = Charter(
    schema_version=1,
    summary="Igneous rocks.",
    covers=("basalt",),
    leaves_out=(),
    owner_words="I want the igneous ones.",
    approved_at=APPROVED_AT,
    approved_by=OWNER,
)


def test_the_world_makes_topics_with_the_index_sections_and_pages_a_person_would(
    vault_seed: Path, tmp_path: Path
) -> None:
    topics = {
        "igneous": Topic(description="Fire-made rocks.", entries=(("basalt", "Dark and fine."),)),
        "bare": Topic(),
    }

    vault = knowledge_vault(vault_seed, tmp_path, "alpha", topics)

    index = (vault / "index.md").read_text(encoding="utf-8")
    assert "### igneous\n\nFire-made rocks.\n\n- [[igneous/basalt]] — Dark and fine." in index
    assert sorted(
        path.name for path in vault.iterdir() if path.is_dir() and path.name[0] != "."
    ) == [
        "bare",
        "igneous",
        "sources",
    ]
    assert git_status_porcelain(vault) == ""


def test_the_world_writes_the_vault_and_topic_charters_the_readers_parse(
    vault_seed: Path, tmp_path: Path
) -> None:
    topics = {"igneous": Topic(charter=TOPIC_CHARTER)}

    vault = knowledge_vault(vault_seed, tmp_path, "alpha", topics, charter=SUBJECT)

    stored = parse((vault / CHARTER_PATH).read_text(encoding="utf-8"))
    assert stored == CharterSet(SUBJECT, newer=False)
    assert (vault / charter_path("igneous")).read_text(encoding="utf-8") == render_charter(
        TOPIC_CHARTER
    )
    assert render_vault_charter(SUBJECT) == (vault / CHARTER_PATH).read_text(encoding="utf-8")


def test_the_world_gives_a_vault_an_origin_only_when_asked(
    vault_seed: Path, tmp_path: Path
) -> None:
    with_origin = knowledge_vault(vault_seed, tmp_path, "alpha", origin="https://example.org/a.git")
    without = knowledge_vault(vault_seed, tmp_path, "beta")

    assert (VaultVcs(with_origin).origin_address(), VaultVcs(without).origin_address()) == (
        "https://example.org/a.git",
        None,
    )


def test_the_worlds_catalog_tip_is_a_build_commit_holding_the_stamp_of_its_vaults(
    machine: Machine,
) -> None:
    world = machine()
    vcs = VaultVcs(world.catalog)
    message = run_git(world.catalog, "log", "-1", "--format=%B")

    recorded = read_trailer_block(message)

    assert recorded is not None
    assert recorded.operation is TransactionOperation.CATALOG_BUILD
    assert parse_stamp(str(vcs.text_at(vcs.head_sha(), STAMP_PATH))) == world.stamp
    assert [entry.name for entry in world.stamp.vaults] == ["alpha", "beta"]


def test_the_worlds_configuration_names_every_vault_and_the_catalog_apart(
    machine: Machine,
) -> None:
    world = machine()

    vaults = configured(world)

    assert [entry.name for entry in vaults.knowledge] == ["alpha", "beta"]
    assert vaults.catalog is not None and vaults.catalog.root == world.catalog
    assert vaults.default_name == "alpha"


def test_a_world_is_the_same_twice_where_the_instants_are_fixed(
    vault_seed: Path, tmp_path: Path
) -> None:
    first = catalogued_machine(vault_seed, tmp_path / "one", {"alpha": {}})
    second = catalogued_machine(vault_seed, tmp_path / "two", {"alpha": {}})

    assert first.stamp.vaults[0].name == second.stamp.vaults[0].name
    assert run_git(first.catalog, "log", "-1", "--format=%ct") == run_git(
        second.catalog, "log", "-1", "--format=%ct"
    )
