"""The offer a build and a check answer when no catalog is registered, and its one renderer.

The proposal is a pure function of the configured vaults: a name no entry holds and a folder
beside one of the vaults the person already keeps, never one derived from the home directory.
The renderer states the question, what creating needs, the proposal, the dry-run call and the
note that creating is a person's act, and it is the only place those words are written.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from knotica.core.catalog.offer import CatalogOffer, offer_payload, propose_offer
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem, configured_vaults

from .worlds import configure

PROPOSED = "knotica-catalog"


def vault(name: str, root: str | None) -> ConfiguredVault:
    """An entry as the configuration names it; its folder need not exist for a proposal."""
    if root is None:
        return ConfiguredVault(name, None, VaultProblem.NO_PATH)
    return ConfiguredVault(name, Path(root), VaultProblem.MISSING)


def machine(*entries: ConfiguredVault, default: str = "", catalog: str = "") -> ConfiguredVaults:
    return ConfiguredVaults(default, tuple(sorted(entries, key=lambda e: e.name)), catalog)


def proposed(configured: ConfiguredVaults) -> CatalogOffer:
    offer = propose_offer(configured)
    assert offer is not None
    return offer


# --- the name -----------------------------------------------------------------------------------


def test_with_alpha_the_default_the_name_is_the_catalogs_own_and_the_folder_is_beside_alpha() -> (
    None
):
    configured = machine(vault("alpha", "/work/vaults/alpha"), default="alpha")

    assert proposed(configured) == CatalogOffer(PROPOSED, Path("/work/vaults") / PROPOSED)


def test_a_configured_catalog_name_makes_the_next_free_one_the_second() -> None:
    configured = machine(vault("alpha", "/w/alpha"), vault(PROPOSED, "/w/other"), default="alpha")

    assert proposed(configured).name == f"{PROPOSED}-2"


def test_the_first_name_free_is_proposed_not_the_next_after_the_last_taken() -> None:
    configured = machine(
        vault("alpha", "/w/alpha"), vault(f"{PROPOSED}-2", "/w/two"), default="alpha"
    )

    assert proposed(configured).name == PROPOSED


@pytest.mark.parametrize("taken", [2, 3])
def test_names_taken_up_to_the_second_and_third_leave_the_next_one(taken: int) -> None:
    held = [PROPOSED, *(f"{PROPOSED}-{n}" for n in range(2, taken + 1))]
    configured = machine(
        vault("alpha", "/w/alpha"), *(vault(n, f"/w/{n}") for n in held), default="alpha"
    )

    assert proposed(configured).name == f"{PROPOSED}-{taken + 1}"


def test_the_name_the_configuration_gives_the_catalog_is_taken_even_with_no_entry_of_it() -> None:
    configured = machine(vault("alpha", "/w/alpha"), default="alpha", catalog=PROPOSED)

    assert proposed(configured).name == f"{PROPOSED}-2"


def test_a_name_held_in_another_case_is_taken_so_the_build_never_meets_a_case_collision() -> None:
    configured = machine(
        vault("alpha", "/w/alpha"), vault("Knotica-Catalog", "/w/k"), default="alpha"
    )

    assert proposed(configured).name == f"{PROPOSED}-2"


# --- the folder ---------------------------------------------------------------------------------


def test_the_folder_is_beside_the_default_vault_not_the_first_by_name() -> None:
    configured = machine(
        vault("alpha", "/a-side/alpha"), vault("beta", "/b-side/beta"), default="beta"
    )

    assert proposed(configured).path == Path("/b-side") / PROPOSED


def test_with_no_default_the_folder_is_beside_the_first_vault_in_name_order() -> None:
    configured = machine(vault("beta", "/b-side/beta"), vault("alpha", "/a-side/alpha"))

    assert proposed(configured).path == Path("/a-side") / PROPOSED


def test_a_default_naming_no_entry_is_no_default() -> None:
    configured = machine(
        vault("alpha", "/a-side/alpha"), vault("beta", "/b-side/beta"), default="gone"
    )

    assert proposed(configured).path == Path("/a-side") / PROPOSED


def test_a_vault_with_no_folder_is_passed_over_for_the_next_one_that_has_one() -> None:
    configured = machine(vault("alpha", None), vault("beta", "/b-side/beta"), default="alpha")

    assert proposed(configured).path == Path("/b-side") / PROPOSED


def test_a_default_whose_folder_is_a_filesystem_roots_child_proposes_the_root_itself() -> None:
    configured = machine(vault("alpha", "/alpha"), default="alpha")

    assert proposed(configured).path == Path("/") / PROPOSED


def test_the_catalogs_own_entry_is_never_the_vault_to_sit_beside() -> None:
    configured = machine(
        vault("alpha", "/a-side/alpha"), vault("cat", "/c-side/cat"), default="alpha", catalog="cat"
    )
    no_default = machine(
        vault("alpha", "/a-side/alpha"), vault("0-cat", "/c-side/cat"), catalog="0-cat"
    )

    assert proposed(configured).path == Path("/a-side") / f"{PROPOSED}"
    assert proposed(no_default).path == Path("/a-side") / PROPOSED


def test_no_vault_with_a_folder_leaves_nothing_to_sit_beside_and_no_offer() -> None:
    assert propose_offer(machine(vault("alpha", None), default="alpha")) is None
    assert propose_offer(machine()) is None


def test_the_folder_comes_from_the_configuration_not_from_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    config = tmp_path / "config.toml"
    configure(config, {"alpha": elsewhere / "alpha"}, "alpha")

    offer = proposed(configured_vaults(config))

    assert offer.path == elsewhere / PROPOSED
    assert home not in offer.path.parents


def test_the_offer_read_from_a_configuration_file_names_the_same_proposal(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    configure(config, {"beta": tmp_path / "b" / "beta", "alpha": tmp_path / "a" / "alpha"}, "")

    assert proposed(configured_vaults(config)) == CatalogOffer(PROPOSED, tmp_path / "a" / PROPOSED)


# --- the renderer -------------------------------------------------------------------------------


def test_the_payload_states_the_question_the_needs_the_proposal_the_call_and_the_note() -> None:
    offer = CatalogOffer("knotica-catalog-2", Path("/w/vaults/knotica-catalog-2"))

    assert offer_payload(offer) == {
        "question": "This machine has no catalog. Create one?",
        "needs": ["name", "path"],
        "proposed": {"name": "knotica-catalog-2", "path": "/w/vaults/knotica-catalog-2"},
        "call": (
            "vault action=catalog_create name=knotica-catalog-2 "
            "path=/w/vaults/knotica-catalog-2 mode=dry-run"
        ),
        "note": (
            "Creating the catalog is a person's act: ask the person, and create only on their yes."
        ),
    }


def test_two_renders_of_one_offer_are_equal_byte_for_byte() -> None:
    configured = machine(vault("alpha", "/w/alpha"), default="alpha")

    first = json.dumps(offer_payload(proposed(configured)), sort_keys=False)
    second = json.dumps(offer_payload(proposed(configured)), sort_keys=False)

    assert first == second


def test_the_payload_is_made_of_text_and_lists_only_so_it_serialises_as_it_is() -> None:
    payload = offer_payload(CatalogOffer(PROPOSED, Path("/w") / PROPOSED))

    assert json.loads(json.dumps(payload)) == payload
