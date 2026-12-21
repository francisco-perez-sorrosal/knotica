"""When the catalog reads changed by hand: only when a generated file differs from its newest build's.

A person's commit after the newest build makes the catalog read changed by hand only when some
tracked file other than the log and the format record (the two a build never writes) differs
between that build's commit and the tip. A commit that edits only the log, removes only the format
record, changes nothing, or changes a page and then puts it back reads as the stamp says, before a
build and after one, and a build has nothing to commit for it. A page edited, a file added or a
generated file deleted reads changed by hand until the next build, whose one commit restores it.

Each catalog here is first made real by one apply of the build, with the gather that reads the
world's vaults, so its tip holds exactly what a build writes, the log and the format record too.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.catalog.build import Built, apply_build
from knotica.core.catalog.gather import gather_listing
from knotica.core.catalog.listing import folder_of
from knotica.core.catalog.render import ABOUT_FOLDER, CONSTITUTION_PATH, LOG_PATH
from knotica.core.catalog.state import CatalogRead, CatalogState, read_catalog
from knotica.core.config import ConfiguredVaults, configured_vaults
from knotica.core.vault_layout import FORMAT_RECORD_PATH
from knotica.core.vcs import VaultVcs

from .worlds import OWNER, Topic, World, catalogued_machine, commit_all, tip_of

#: The git runs one read of a catalog whose newest commit is a build's makes in that catalog,
#: as measured before the hand change was read from what differs: three to find the default
#: branch's tip, two to read the stamp there, one for the history.
BUILD_TIP_CATALOG_RUNS = 6


@dataclass(frozen=True)
class BuiltWorld:
    """A world whose catalog's tip is one real build's commit."""

    world: World
    build: str


def _configured(world: World) -> ConfiguredVaults:
    found = configured_vaults(world.config)
    assert isinstance(found, ConfiguredVaults), found
    return found


def _read(world: World) -> CatalogRead:
    found = read_catalog(_configured(world))
    assert isinstance(found, CatalogRead), found
    return found


def _apply(world: World) -> Built:
    answered = apply_build(_configured(world), gather_listing, OWNER)
    assert isinstance(answered, Built), answered
    return answered


@pytest.fixture
def built(vault_seed: Path, tmp_path: Path) -> BuiltWorld:
    """alpha and beta, and a catalog one apply of the build has made exactly what it generates."""
    world = catalogued_machine(
        vault_seed, tmp_path, {"alpha": {"field-notes": Topic(description="About alpha.")}}
    )
    answered = _apply(world)
    assert answered.commit is not None
    assert {LOG_PATH, FORMAT_RECORD_PATH} <= _tracked(world.catalog)
    return BuiltWorld(world, answered.commit)


def _tracked(catalog: Path) -> set[str]:
    return set(run_git(catalog, "ls-files").split())


def _count(catalog: Path) -> int:
    return int(run_git(catalog, "rev-list", "--count", "HEAD").strip())


# --- the hand commits -----------------------------------------------------------------------


def _edit(catalog: Path, path: str, text: str = "Written by a person.\n") -> None:
    target = catalog / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    commit_all(catalog, f"{path}, by hand")


def _log_edited(catalog: Path) -> None:
    log = (catalog / LOG_PATH).read_text("utf-8")
    _edit(catalog, LOG_PATH, f"{log}\nA line a person added.\n")


def _format_record_removed(catalog: Path) -> None:
    (catalog / FORMAT_RECORD_PATH).unlink()
    commit_all(catalog, "the format record removed, by hand")


def _empty(catalog: Path) -> None:
    commit_all(catalog, "nothing, by hand")


def _page_changed_and_put_back(catalog: Path) -> None:
    held = (catalog / CONSTITUTION_PATH).read_text("utf-8")
    _edit(catalog, CONSTITUTION_PATH)
    _edit(catalog, CONSTITUTION_PATH, held)


def _page_edited(catalog: Path) -> None:
    _edit(catalog, CONSTITUTION_PATH)


def _file_added(catalog: Path) -> None:
    _edit(catalog, "note.md")


def _generated_file_deleted(catalog: Path) -> None:
    (catalog / ABOUT_FOLDER / f"{folder_of('alpha')}.md").unlink()
    commit_all(catalog, "an about page deleted, by hand")


HandCommit = Callable[[Path], None]
NOTHING_GENERATED = pytest.mark.parametrize(
    "by_hand",
    [_log_edited, _format_record_removed, _empty, _page_changed_and_put_back],
    ids=["the log edited", "the format record removed", "empty", "a page changed and put back"],
)
SOMETHING_GENERATED = pytest.mark.parametrize(
    "by_hand",
    [_page_edited, _file_added, _generated_file_deleted],
    ids=["a page edited", "a file added", "a generated file deleted"],
)


# --- what reads changed by hand -------------------------------------------------------------


@NOTHING_GENERATED
def test_a_hand_commit_that_changes_nothing_generated_reads_as_the_stamp_says(
    built: BuiltWorld, by_hand: HandCommit
) -> None:
    by_hand(built.world.catalog)

    found = _read(built.world)

    assert (found.changed_by_hand, found.state) == (False, CatalogState.CURRENT)
    assert found.built_commit == built.build


@NOTHING_GENERATED
def test_after_a_build_such_a_catalog_still_reads_current_and_the_build_made_no_commit(
    built: BuiltWorld, by_hand: HandCommit
) -> None:
    by_hand(built.world.catalog)
    before = tip_of(built.world.catalog)

    answered = _apply(built.world)

    assert (answered.commit, tip_of(built.world.catalog)) == (None, before)
    assert _read(built.world).state is CatalogState.CURRENT


def test_a_hand_commit_that_changes_nothing_generated_leaves_a_stale_catalog_stale(
    built: BuiltWorld,
) -> None:
    alpha = built.world.vaults["alpha"]
    (alpha / "field-notes" / "later.md").write_text("A later page.\n", encoding="utf-8")
    commit_all(alpha, "a page after the build")
    _log_edited(built.world.catalog)

    found = _read(built.world)

    assert (found.state, found.freshness.listed_older) == (CatalogState.STALE, ("alpha",))


@SOMETHING_GENERATED
def test_a_hand_commit_that_changes_something_generated_reads_changed_by_hand(
    built: BuiltWorld, by_hand: HandCommit
) -> None:
    by_hand(built.world.catalog)

    found = _read(built.world)

    assert (found.state, found.built_commit) == (CatalogState.CHANGED_BY_HAND, built.build)


@SOMETHING_GENERATED
def test_one_build_commit_makes_a_catalog_changed_by_hand_current_again(
    built: BuiltWorld, by_hand: HandCommit
) -> None:
    by_hand(built.world.catalog)
    before = _count(built.world.catalog)

    answered = _apply(built.world)

    assert answered.committed and _count(built.world.catalog) == before + 1
    assert _read(built.world).state is CatalogState.CURRENT


# --- what the read costs --------------------------------------------------------------------


def _runs_in(monkeypatch: pytest.MonkeyPatch, root: Path) -> list[tuple[Any, ...]]:
    """Every git run the wrapper makes in ``root`` from now on."""
    runs: list[tuple[Any, ...]] = []
    original = VaultVcs._run

    def counting(self: VaultVcs, *arguments: Any, **keywords: Any) -> Any:
        if self.root == root.resolve():
            runs.append(arguments)
        return original(self, *arguments, **keywords)

    monkeypatch.setattr(VaultVcs, "_run", counting)
    return runs


def _diff_reads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    reads: list[tuple[Any, ...]] = []
    original = VaultVcs.changed_paths

    def counting(self: VaultVcs, *arguments: Any, **keywords: Any) -> Any:
        reads.append(arguments)
        return original(self, *arguments, **keywords)

    monkeypatch.setattr(VaultVcs, "changed_paths", counting)
    return reads


def test_when_the_newest_commit_is_a_builds_the_read_makes_no_more_git_runs_than_before(
    built: BuiltWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = _runs_in(monkeypatch, built.world.catalog)
    diffs = _diff_reads(monkeypatch)

    _read(built.world)

    assert (len(runs), len(diffs)) == (BUILD_TIP_CATALOG_RUNS, 0)


def test_after_a_hand_commit_the_read_compares_the_newest_build_with_the_tip_once(
    built: BuiltWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    _empty(built.world.catalog)
    diffs = _diff_reads(monkeypatch)

    _read(built.world)

    assert diffs == [(built.build, tip_of(built.world.catalog))]
