"""How each knowledge vault stands with the catalog, as one pure decision.

``connection_of`` takes the charter's read, what the catalog is, the vault's name and its default
tip, and answers connected, stale, or on its own with the first reason that holds. A vault that
cannot be read at all is a hole, which the overview owns and this function is never asked about.
Each case below is a row of the states a person meets, built with no vault, no git and no store.
"""

from __future__ import annotations

import ast
from pathlib import Path


import knotica.core.catalog.state
from knotica.core.catalog.listing import folder_of
from knotica.core.catalog.stamp import HoleEntry, ReadEntry, Stamp
from knotica.core.catalog.state import (
    STANDALONE_REASONS,
    CatalogUnreadable,
    Connected,
    NoCatalog,
    Stale,
    Standalone,
    StandaloneReason,
    connection_of,
)
from knotica.core.config import VaultProblem
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.principal import Principal
from knotica.core.vault_charter import CharterSet, VaultCharter, VaultKind

TIP = "tip-of-alpha"
SET = CharterSet(
    VaultCharter(
        schema_version=1,
        kind=VaultKind.SUBJECT,
        summary="s",
        covers=("c",),
        leaves_out=(),
        owner_words="w",
        approved_at="2026-12-21T00:00:00Z",  # type: ignore[arg-type]
        approved_by=Principal("human", "owner", "cli"),
    ),
    newer=False,
)
UNREADABLE = Unreadable("malformed")


def stamp_listing(name: str = "alpha", commit: str = TIP) -> Stamp:
    return Stamp((ReadEntry(name, folder_of(name), commit),))


def standalone(reason: StandaloneReason) -> Standalone:
    return Standalone(reason)


# ---------------------------------------------------------------------------
# The states of the table, each as a pure case
# ---------------------------------------------------------------------------


def test_a_vault_with_no_charter_and_no_catalog_is_on_its_own_for_want_of_a_charter() -> None:
    result = connection_of(Absent(), NoCatalog(), "alpha", TIP)

    assert result == standalone(StandaloneReason.NO_CHARTER)


def test_a_chartered_vault_with_no_catalog_registered_is_on_its_own_for_want_of_a_catalog() -> None:
    assert connection_of(SET, NoCatalog(), "alpha", TIP) == standalone(StandaloneReason.NO_CATALOG)


def test_a_chartered_vault_whose_registered_catalog_cannot_be_read_says_so() -> None:
    result = connection_of(SET, CatalogUnreadable(), "alpha", TIP)

    assert result == standalone(StandaloneReason.CATALOG_UNREADABLE)


def test_a_chartered_vault_configured_after_the_newest_build_is_not_listed() -> None:
    result = connection_of(SET, stamp_listing("beta"), "alpha", TIP)

    assert result == standalone(StandaloneReason.NOT_LISTED)


def test_a_chartered_vault_listed_at_its_newest_commit_is_connected() -> None:
    assert connection_of(SET, stamp_listing(), "alpha", TIP) == Connected()


def test_a_page_committed_after_the_build_makes_the_vault_stale() -> None:
    assert connection_of(SET, stamp_listing(), "alpha", "a-newer-commit") == Stale()


def test_the_next_build_makes_it_connected_again() -> None:
    assert connection_of(
        SET, stamp_listing(commit="a-newer-commit"), "alpha", "a-newer-commit"
    ) == (Connected())


def test_a_charter_that_cannot_be_read_keeps_the_vault_on_its_own_though_it_is_listed() -> None:
    result = connection_of(UNREADABLE, stamp_listing(), "alpha", TIP)

    assert result == standalone(StandaloneReason.CHARTER_UNREADABLE)


def test_a_vault_with_no_charter_stays_on_its_own_though_it_is_listed_at_its_newest_commit() -> (
    None
):
    assert connection_of(Absent(), stamp_listing(), "alpha", TIP) == standalone(
        StandaloneReason.NO_CHARTER
    )


# ---------------------------------------------------------------------------
# Which reason wins
# ---------------------------------------------------------------------------


def test_the_reasons_are_closed_and_in_the_order_they_are_tried() -> None:
    assert [reason.value for reason in STANDALONE_REASONS] == [
        "no_charter",
        "charter_unreadable",
        "no_catalog",
        "catalog_unreadable",
        "not_listed",
    ]


def test_no_charter_beats_no_catalog() -> None:
    assert connection_of(Absent(), NoCatalog(), "alpha", TIP) == standalone(
        StandaloneReason.NO_CHARTER
    )


def test_an_unreadable_charter_beats_an_unreadable_catalog() -> None:
    result = connection_of(UNREADABLE, CatalogUnreadable(), "alpha", TIP)

    assert result == standalone(StandaloneReason.CHARTER_UNREADABLE)


def test_an_unreadable_charter_beats_no_catalog() -> None:
    assert connection_of(UNREADABLE, NoCatalog(), "alpha", None) == standalone(
        StandaloneReason.CHARTER_UNREADABLE
    )


def test_no_catalog_beats_not_listed_because_nothing_can_list_it() -> None:
    assert connection_of(SET, NoCatalog(), "alpha", None) == standalone(StandaloneReason.NO_CATALOG)


# ---------------------------------------------------------------------------
# Edges
# ---------------------------------------------------------------------------


def test_a_vault_with_no_resolvable_tip_is_on_its_own_and_never_raises() -> None:
    assert connection_of(SET, stamp_listing(), "alpha", None) == standalone(
        StandaloneReason.NOT_LISTED
    )


def test_a_vault_the_catalog_listed_as_unreadable_is_stale_once_it_reads_again() -> None:
    stamp = Stamp((HoleEntry("alpha", "alpha", VaultProblem.MISSING),))

    assert connection_of(SET, stamp, "alpha", TIP) == Stale()


def test_the_vault_is_found_by_its_name_and_not_by_a_similar_folder() -> None:
    stamp = Stamp((ReadEntry("Alpha", "Alpha", TIP),))

    assert connection_of(SET, stamp, "alpha", TIP) == standalone(StandaloneReason.NOT_LISTED)


def test_a_charter_written_by_a_newer_knotica_still_connects_the_vault() -> None:
    newer = CharterSet(SET.charter, newer=True)

    assert connection_of(newer, stamp_listing(), "alpha", TIP) == Connected()


def test_the_decision_names_no_git_and_no_store() -> None:
    """The module also reads the catalog, so the purity is the decision's: what its functions use."""
    tree = ast.parse(Path(knotica.core.catalog.state.__file__).read_text(encoding="utf-8"))
    impure_modules = ("knotica.store", "knotica.core.vcs", "subprocess", "os", "pathlib")
    impure_names = {
        (alias.asname or alias.name).split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
        if (getattr(node, "module", None) or alias.name).startswith(impure_modules)
    }
    decision = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in {"connection_of", "_against_stamp"}
    ]
    used = {
        name.id
        for function in decision
        for name in ast.walk(function)
        if isinstance(name, ast.Name)
    }

    assert len(decision) == 2
    assert used & impure_names == set()
