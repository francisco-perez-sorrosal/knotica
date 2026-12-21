"""How the overview words a vault's connection to the catalog, and the catalog's own row.

Everything here is a value in and a value out: a vault read carries its connection, the overview
words it as ``managed`` (and its reason when the vault is on its own), and the catalog is one more
row of the same list. No vault, no file, no clock.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from knotica.core.catalog.state import (
    STANDALONE_REASONS,
    CatalogProblem,
    CatalogState,
    Connected,
    Connection,
    Stale,
    Standalone,
    StandaloneReason,
)
from knotica.core.config import VaultProblem
from knotica.core.last_activity import ActivityUnavailable
from knotica.core.overview import (
    CatalogHole,
    CatalogRow,
    Managed,
    Overview,
    TopicHole,
    VaultHole,
    VaultRead,
    render_overview,
)

READ_KEYS = {"name", "default", "managed", "status", "last_activity", "attention", "topics"}
HOLE_KEYS = {"name", "default", "managed", "status", "reason"}
CATALOG_KEYS = {
    "name",
    "default",
    "managed",
    "status",
    "catalog_state",
    "built_at",
    "built_commit",
    "vaults_listed",
}
BUILT_AT = "2026-12-05T10:00:00Z"
BUILT_COMMIT = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def vault(connection: Connection, name: str = "alpha", topics: tuple[Any, ...] = ()) -> VaultRead:
    return VaultRead(name, False, connection, ActivityUnavailable(), topics)


def catalog_row(**overrides: Any) -> CatalogRow:
    fields: dict[str, Any] = {
        "name": "knotica-catalog",
        "default": False,
        "state": CatalogState.CURRENT,
        "built_at": BUILT_AT,
        "built_commit": BUILT_COMMIT,
        "vaults_listed": 3,
    }
    return CatalogRow(**{**fields, **overrides})


def rendered(*entries: Any) -> list[dict[str, Any]]:
    return render_overview(Overview(vaults=tuple(entries)))["vaults"]  # type: ignore[no-any-return]


# --- a knowledge vault's connection, in words -------------------------------------------------


def test_a_connected_vault_renders_connected_and_no_reason() -> None:
    [row] = rendered(vault(Connected()))

    assert (row["managed"], set(row)) == ("connected", READ_KEYS)


def test_a_stale_vault_renders_stale_and_no_reason() -> None:
    [row] = rendered(vault(Stale()))

    assert (row["managed"], set(row)) == ("stale", READ_KEYS)


@pytest.mark.parametrize("reason", STANDALONE_REASONS, ids=lambda reason: reason.value)
def test_a_vault_on_its_own_renders_standalone_with_its_reason(reason: StandaloneReason) -> None:
    [row] = rendered(vault(Standalone(reason)))

    assert (row["managed"], row["managed_reason"]) == ("standalone", reason.value)
    assert set(row) == READ_KEYS | {"managed_reason"}
    assert type(row["managed_reason"]) is str


def test_the_reason_sits_straight_after_the_word_it_explains() -> None:
    [row] = rendered(vault(Standalone(StandaloneReason.NOT_LISTED)))

    keys = list(row)
    assert keys[keys.index("managed") + 1] == "managed_reason"


@pytest.mark.parametrize(
    ("connection", "word"),
    [
        (Connected(), Managed.CONNECTED),
        (Stale(), Managed.STALE),
        (Standalone(StandaloneReason.NO_CATALOG), Managed.STANDALONE),
    ],
    ids=["connected", "stale", "standalone"],
)
def test_a_vault_read_is_worded_from_its_connection_alone(
    connection: Connection, word: Managed
) -> None:
    assert vault(connection).managed is word


def test_only_a_vault_on_its_own_has_a_reason() -> None:
    reasons = [
        vault(connection).managed_reason
        for connection in (Connected(), Stale(), Standalone(StandaloneReason.NO_CHARTER))
    ]

    assert reasons == [None, None, StandaloneReason.NO_CHARTER]


def test_the_managed_words_are_the_three_of_a_vault_and_the_catalogs_own() -> None:
    assert {member.value for member in Managed} == {"standalone", "connected", "stale", "catalog"}


def test_a_vault_that_could_not_be_read_keeps_its_five_keys_and_stands_alone_with_no_reason() -> (
    None
):
    hole = VaultHole("gone", False, Managed.STANDALONE, VaultProblem.MISSING)

    [row] = rendered(hole)

    assert (set(row), row["managed"]) == (HOLE_KEYS, "standalone")


# --- no state touches what a vault's topics and attention say ---------------------------------


@pytest.mark.parametrize(
    "connection",
    [Connected(), Stale(), *(Standalone(reason) for reason in STANDALONE_REASONS)],
    ids=lambda connection: type(connection).__name__,
)
def test_a_vault_of_any_connection_renders_the_topics_and_attention_of_its_twin(
    connection: Connection,
) -> None:
    topics = (TopicHole("broken"),)
    [twin] = rendered(vault(Standalone(StandaloneReason.NO_CHARTER), topics=topics))

    [row] = rendered(vault(connection, topics=topics))

    assert (row["topics"], row["attention"]) == (twin["topics"], twin["attention"])
    assert row["attention"] == {"blocked": 0, "waiting": 0, "running": 0}


# --- the catalog's row ------------------------------------------------------------------------


def test_the_catalog_renders_as_the_catalog_with_its_state_its_newest_build_and_its_count() -> None:
    [row] = rendered(catalog_row())

    assert row == {
        "name": "knotica-catalog",
        "default": False,
        "managed": "catalog",
        "status": "catalog",
        "catalog_state": "current",
        "built_at": BUILT_AT,
        "built_commit": BUILT_COMMIT,
        "vaults_listed": 3,
    }


@pytest.mark.parametrize("state", list(CatalogState), ids=lambda state: state.value)
def test_the_catalog_names_each_state_it_can_stand_in(state: CatalogState) -> None:
    [row] = rendered(catalog_row(state=state))

    assert (row["catalog_state"], set(row)) == (state.value, CATALOG_KEYS)


def test_a_catalog_whose_history_holds_no_build_has_null_build_facts() -> None:
    [row] = rendered(catalog_row(built_at=None, built_commit=None))

    assert (row["built_at"], row["built_commit"], set(row)) == (None, None, CATALOG_KEYS)


def test_the_catalog_has_no_topics_and_no_attention_counts() -> None:
    [row] = rendered(catalog_row())

    assert not {"topics", "attention", "last_activity"} & set(row)


@pytest.mark.parametrize(
    "reason",
    [*VaultProblem, *CatalogProblem],
    ids=lambda reason: f"{type(reason).__name__}-{reason.value}",
)
def test_a_catalog_that_cannot_be_read_is_a_hole_with_its_reason_that_still_says_catalog(
    reason: VaultProblem | CatalogProblem,
) -> None:
    [row] = rendered(CatalogHole("knotica-catalog", False, reason))

    assert (set(row), row["managed"], row["status"], row["reason"]) == (
        HOLE_KEYS,
        "catalog",
        "unavailable",
        reason.value,
    )
    assert type(row["reason"]) is str


def test_the_catalog_is_one_more_entry_in_the_order_the_list_gives() -> None:
    rows = rendered(vault(Connected(), "alpha"), catalog_row(), vault(Stale(), "zulu"))

    assert [(row["name"], row["managed"]) for row in rows] == [
        ("alpha", "connected"),
        ("knotica-catalog", "catalog"),
        ("zulu", "stale"),
    ]


def test_a_default_set_by_hand_to_the_catalog_is_marked_on_its_row() -> None:
    [row] = rendered(catalog_row(default=True))

    assert row["default"] is True


def test_the_catalogs_row_is_a_value_that_cannot_change() -> None:
    row = catalog_row()

    with pytest.raises(dataclasses.FrozenInstanceError):
        row.vaults_listed = 4  # type: ignore[misc]


# --- the rendering stays one fixed text -------------------------------------------------------


def test_the_answer_is_the_same_bytes_each_time_it_is_rendered() -> None:
    entries = (
        vault(Standalone(StandaloneReason.NO_CATALOG), "alpha"),
        vault(Connected(), "beta"),
        catalog_row(),
        CatalogHole("other", False, CatalogProblem.NO_STAMP),
    )

    first = json.dumps(render_overview(Overview(entries)))
    second = json.dumps(render_overview(Overview(tuple(entries))))

    assert first == second
