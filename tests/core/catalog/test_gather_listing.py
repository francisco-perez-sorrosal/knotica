"""The listing a build reads from the configuration: every knowledge vault, and nothing else.

``gather_listing`` reads each vault the configuration names as knowledge, at its default tip, and
lists them in name order through the listing's one constructor, so two names that would share a
folder come back as the typed collision. The catalog the configuration registers, and any entry
on its folder under another name, is never read; a knowledge vault whose tip holds a catalog's
stamp is a second catalog made by hand and is left out. The worlds are scratch vaults and a
scratch configuration; nothing reads a real one.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from knotica.core.catalog.gather import gather_listing
from knotica.core.catalog.listing import (
    FolderCollision,
    Listing,
    ReadVault,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.stamp import STAMP_PATH, Stamp, render_stamp
from knotica.core.config import ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.goals.record import Charter, UtcSecond, charter_path, render_charter
from knotica.core.vcs import VaultVcs

from .worlds import OWNER, Topic, commit_all, configure, knowledge_vault

APPROVED_AT = UtcSecond("2026-12-02T09:00:00Z")
CATALOG = "knotica-catalog"
#: The scale the build must meet within its 60 seconds; the bound asserted here leaves it room.
SCALE_VAULTS = 20
SCALE_TOPICS = 20
SCALE_PAGES = 5
SCALE_BOUND_SECONDS = 20.0


def read_configuration(
    config: Path, vaults: Mapping[str, Path | None], catalog: str = ""
) -> ConfiguredVaults:
    configure(config, vaults, default=next(iter(vaults)), catalog=catalog)
    configured = configured_vaults(config)
    assert isinstance(configured, ConfiguredVaults), configured
    return configured


def listing_of(configured: ConfiguredVaults) -> Listing:
    listing = gather_listing(configured)
    assert isinstance(listing, Listing), listing
    return listing


def names_in(listing: Listing) -> list[str]:
    return [vault.name for vault in listing.vaults]


def commit_a_stamp(vault: Path) -> None:
    (vault / STAMP_PATH).write_text(render_stamp(Stamp(())), encoding="utf-8")
    commit_all(vault, "a catalog's stamp, by hand")


def refusing_runner(root: Path) -> Callable[..., Any]:
    """``VaultVcs._run`` that fails the test outright for any git command run in ``root``."""
    original = VaultVcs._run
    forbidden = root.resolve()

    def run(self: VaultVcs, arguments: Any, **kwargs: Any) -> Any:
        if self.root == forbidden:
            raise AssertionError(f"read {forbidden}, which the listing must never read")
        return original(self, arguments, **kwargs)

    return run


# --- the criterion's vaults -------------------------------------------------------------------


def test_the_criterions_vaults_are_listed_alpha_beta_gamma_in_name_order(
    vault_seed: Path, tmp_path: Path
) -> None:
    beta = knowledge_vault(vault_seed, tmp_path, "beta", {"t1": Topic(description="Ice.")})
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha", {"t1": Topic(description="Rock.")})
    configured = read_configuration(
        tmp_path / "config.toml",
        {"gamma": tmp_path / "gamma-is-not-here", "beta": beta, "alpha": alpha},
    )

    listing = listing_of(configured)

    assert names_in(listing) == ["alpha", "beta", "gamma"]
    assert [type(vault) for vault in listing.vaults] == [ReadVault, ReadVault, UnreadableVault]
    assert listing.vaults[2] == UnreadableVault("gamma", "gamma", VaultProblem.MISSING)


def test_as_many_vaults_are_listed_as_the_configuration_names_knowledge_vaults(
    vault_seed: Path, tmp_path: Path
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    catalog = knowledge_vault(vault_seed, tmp_path, CATALOG)
    configured = read_configuration(
        tmp_path / "config.toml",
        {"alpha": alpha, "gone": tmp_path / "gone", "nowhere": None, CATALOG: catalog},
        catalog=CATALOG,
    )

    listing = listing_of(configured)

    assert names_in(listing) == [entry.name for entry in configured.knowledge]
    assert len(listing.vaults) == 3


# --- the catalog is never read ----------------------------------------------------------------


def test_the_registered_catalog_is_never_read_nor_listed(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    catalog = knowledge_vault(vault_seed, tmp_path, CATALOG)
    configured = read_configuration(
        tmp_path / "config.toml", {"alpha": alpha, CATALOG: catalog}, catalog=CATALOG
    )
    monkeypatch.setattr(VaultVcs, "_run", refusing_runner(catalog))

    assert names_in(listing_of(configured)) == ["alpha"]


def test_an_entry_on_the_catalogs_folder_under_another_name_is_never_read(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    catalog = knowledge_vault(vault_seed, tmp_path, CATALOG)
    configured = read_configuration(
        tmp_path / "config.toml",
        {"alpha": alpha, "alias": catalog, CATALOG: catalog},
        catalog=CATALOG,
    )
    monkeypatch.setattr(VaultVcs, "_run", refusing_runner(catalog))

    assert names_in(listing_of(configured)) == ["alpha"]


def test_a_knowledge_vault_whose_tip_holds_a_stamp_is_left_out(
    vault_seed: Path, tmp_path: Path
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    by_hand = knowledge_vault(vault_seed, tmp_path, "by-hand")
    commit_a_stamp(by_hand)
    configured = read_configuration(tmp_path / "config.toml", {"alpha": alpha, "by-hand": by_hand})

    assert names_in(listing_of(configured)) == ["alpha"]


def test_a_stamp_written_and_not_committed_leaves_the_vault_listed(
    vault_seed: Path, tmp_path: Path
) -> None:
    alpha = knowledge_vault(vault_seed, tmp_path, "alpha")
    (alpha / STAMP_PATH).write_text(render_stamp(Stamp(())), encoding="utf-8")
    configured = read_configuration(tmp_path / "config.toml", {"alpha": alpha})

    assert names_in(listing_of(configured)) == ["alpha"]


# --- what the listing refuses, and the empty configuration ------------------------------------


def test_two_names_equal_once_case_is_folded_answer_the_typed_collision(tmp_path: Path) -> None:
    configured = read_configuration(
        tmp_path / "config.toml", {"alpha": tmp_path / "a", "Alpha": tmp_path / "b"}
    )

    assert gather_listing(configured) == FolderCollision(first="Alpha", second="alpha")


def test_no_vault_configured_answers_an_empty_listing() -> None:
    assert gather_listing(ConfiguredVaults(default_name="", entries=())) == Listing(())


def test_a_configuration_naming_only_the_catalog_answers_an_empty_listing(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = knowledge_vault(vault_seed, tmp_path, CATALOG)
    configured = read_configuration(tmp_path / "config.toml", {CATALOG: catalog}, catalog=CATALOG)
    monkeypatch.setattr(VaultVcs, "_run", refusing_runner(catalog))

    assert gather_listing(configured) == Listing(())


# --- the scale --------------------------------------------------------------------------------


def _topic_charter(summary: str) -> Charter:
    return Charter(
        schema_version=1,
        summary=summary,
        covers=("one", "two"),
        leaves_out=(),
        owner_words="Mine.",
        approved_at=APPROVED_AT,
        approved_by=OWNER,
    )


def _scale_vault(seed: Path, root: Path) -> Path:
    """A vault of twenty topics, each with a charter, an index section and five pages."""
    vault = knowledge_vault(seed, root, "v00")
    sections = []
    for topic in (f"topic-{number:02d}" for number in range(SCALE_TOPICS)):
        (vault / topic / ".knotica").mkdir(parents=True)
        text = render_charter(_topic_charter(f"All about {topic}."))
        (vault / charter_path(topic)).write_text(text, encoding="utf-8")
        entries = []
        for page in (f"page-{number}" for number in range(SCALE_PAGES)):
            (vault / topic / f"{page}.md").write_text(f"# {page}\n", encoding="utf-8")
            entries.append(f"- [[{topic}/{page}]] — {page} of {topic}.")
        sections.append(f"### {topic}\n\nAbout {topic}.\n\n" + "\n".join(entries))
    index = vault / "index.md"
    index.write_text(index.read_text("utf-8") + "\n" + "\n\n".join(sections) + "\n", "utf-8")
    commit_all(vault, "twenty topics by hand")
    return vault


@pytest.fixture(scope="module")
def scale_configuration(
    vault_seed: Path, tmp_path_factory: pytest.TempPathFactory
) -> ConfiguredVaults:
    """Twenty vaults of twenty topics, built once for the module: one made, nineteen copied."""
    root = tmp_path_factory.mktemp("scale")
    first = _scale_vault(vault_seed, root)
    vaults = {"v00": first}
    for number in range(1, SCALE_VAULTS):
        name = f"v{number:02d}"
        vaults[name] = Path(shutil.copytree(first, root / name, symlinks=True))
    return read_configuration(root / "config.toml", vaults)


def test_twenty_vaults_of_twenty_topics_are_gathered_inside_the_builds_bound(
    scale_configuration: ConfiguredVaults,
) -> None:
    started = time.perf_counter()
    listing = listing_of(scale_configuration)
    elapsed = time.perf_counter() - started

    assert [len(vault.topics) for vault in listing.vaults if isinstance(vault, ReadVault)] == [
        SCALE_TOPICS
    ] * SCALE_VAULTS
    assert elapsed < SCALE_BOUND_SECONDS, f"gathered in {elapsed:.1f} s"


def test_every_vault_of_the_scale_world_is_listed_under_its_own_folder(
    scale_configuration: ConfiguredVaults,
) -> None:
    listing = listing_of(scale_configuration)

    assert [vault.folder for vault in listing.vaults] == [
        folder_of(f"v{number:02d}") for number in range(SCALE_VAULTS)
    ]
