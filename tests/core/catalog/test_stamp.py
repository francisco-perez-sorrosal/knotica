"""The catalog's stamp: what each build listed, kept in ``.knotica/catalog.json`` with no time.

The stamp is rendered from the listing in the build's own commit and is the one place a folder of
the catalog is mapped back to a vault's name. A stamp written by a newer knotica reads as newer
(never overwritten), and one that breaks a rule of its shape reads as malformed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

import pytest

from knotica.core.catalog.listing import (
    Chartered,
    ListedVault,
    Listing,
    ReadVault,
    UnreadableVault,
    Uncharted,
    folder_of,
)
from knotica.core.catalog.stamp import (
    HoleEntry,
    MalformedStamp,
    NewerStamp,
    ReadEntry,
    Stamp,
    parse_stamp,
    render_stamp,
    stamp_of,
)
from knotica.core.config import VaultProblem


def read_vault(name: str, commit: str = "c0ffee") -> ReadVault:
    return ReadVault(name, folder_of(name), Uncharted("absent"), None, commit, ())


def hole(name: str, reason: VaultProblem = VaultProblem.MISSING) -> UnreadableVault:
    return UnreadableVault(name, folder_of(name), reason)


def listing_of(*vaults: ListedVault) -> Listing:
    listing = Listing.of(vaults)
    assert isinstance(listing, Listing)
    return listing


def document(**changes: object) -> dict[str, object]:
    """A stamp's JSON with one read vault, changed by ``changes``."""
    fields: dict[str, object] = {
        "schema_version": 1,
        "layout": 1,
        "vaults": [{"name": "alpha", "folder": "alpha", "state": "read", "commit": "abc"}],
    }
    fields.update(changes)
    return fields


def parsed(fields: object) -> object:
    return parse_stamp(json.dumps(fields))


def with_entry(entry: Mapping[str, object]) -> dict[str, object]:
    return document(vaults=[entry])


# ---------------------------------------------------------------------------
# From a listing to bytes and back
# ---------------------------------------------------------------------------


def test_a_stamp_rendered_and_parsed_is_the_stamp_it_was() -> None:
    stamp = stamp_of(listing_of(read_vault("alpha"), hole("beta", VaultProblem.NOT_GIT)))

    assert parse_stamp(render_stamp(stamp)) == stamp


def test_the_stamp_of_a_listing_has_one_entry_for_each_vault_in_name_order() -> None:
    stamp = stamp_of(listing_of(read_vault("c"), hole("a"), read_vault("b", "beef")))

    assert stamp.vaults == (
        HoleEntry("a", "a", VaultProblem.MISSING),
        ReadEntry("b", "b", "beef"),
        ReadEntry("c", "c", "c0ffee"),
    )


def test_a_read_vault_is_listed_at_its_commit_and_a_hole_by_its_reason() -> None:
    stamp = stamp_of(listing_of(read_vault("alpha", "abc123"), hole("beta", VaultProblem.NO_PATH)))

    assert json.loads(render_stamp(stamp))["vaults"] == [
        {"name": "alpha", "folder": "alpha", "state": "read", "commit": "abc123"},
        {"name": "beta", "folder": "beta", "state": "unavailable", "reason": "no_path"},
    ]


def test_the_bytes_are_pinned_for_a_known_listing() -> None:
    stamp = stamp_of(listing_of(read_vault("alpha", "abc"), hole("my vault")))

    assert render_stamp(stamp) == (
        "{\n"
        '  "schema_version": 1,\n'
        '  "layout": 1,\n'
        '  "vaults": [\n'
        "    {\n"
        '      "name": "alpha",\n'
        '      "folder": "alpha",\n'
        '      "state": "read",\n'
        '      "commit": "abc"\n'
        "    },\n"
        "    {\n"
        '      "name": "my vault",\n'
        '      "folder": "my%20vault",\n'
        '      "state": "unavailable",\n'
        '      "reason": "missing"\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


def test_the_same_listing_gives_the_same_bytes_whatever_the_order_it_was_given_in() -> None:
    forward = render_stamp(stamp_of(listing_of(read_vault("a"), read_vault("b"))))
    backward = render_stamp(stamp_of(listing_of(read_vault("b"), read_vault("a"))))

    assert forward == backward


def test_what_a_vault_says_about_itself_does_not_reach_the_stamp() -> None:
    plain = read_vault("alpha")
    chartered = ReadVault(
        "alpha",
        "alpha",
        Chartered("project", "SUMMARYMARKER", ("COVERSMARKER",), ("LEAVESMARKER",)),
        "https://example.org/REPOMARKER",
        "c0ffee",
        (),
    )

    assert render_stamp(stamp_of(listing_of(chartered))) == render_stamp(
        stamp_of(listing_of(plain))
    )


def test_no_time_is_in_the_bytes() -> None:
    text = render_stamp(stamp_of(listing_of(read_vault("alpha", "2026-12-21"), hole("b"))))

    assert not re.search(r"\d{4}-\d{2}-\d{2}T|\d{2}:\d{2}:\d{2}", text.replace("2026-12-21", ""))
    assert set(json.loads(text)) == {"schema_version", "layout", "vaults"}


def test_an_empty_listing_has_an_empty_stamp_that_round_trips() -> None:
    stamp = stamp_of(listing_of())

    assert stamp.vaults == ()
    assert parse_stamp(render_stamp(stamp)) == stamp


def test_a_non_ascii_name_is_escaped_so_the_bytes_are_ascii_and_round_trips() -> None:
    stamp = stamp_of(listing_of(read_vault("émile")))

    text = render_stamp(stamp)

    assert text.isascii()
    assert '"name": "\\u00e9mile"' in text
    assert '"folder": "%C3%A9mile"' in text
    assert parse_stamp(text) == stamp


@pytest.mark.parametrize("reason", list(VaultProblem))
def test_each_reason_a_vault_cannot_be_read_survives_the_round_trip(reason: VaultProblem) -> None:
    stamp = stamp_of(listing_of(hole("gone", reason)))

    assert parse_stamp(render_stamp(stamp)) == stamp


# ---------------------------------------------------------------------------
# Finding a vault in a stamp, and a folder's name
# ---------------------------------------------------------------------------


def test_a_folder_is_mapped_back_to_its_name_through_the_stamp_never_by_decoding() -> None:
    stamp = stamp_of(listing_of(read_vault("my vault"), hole("a.b")))

    assert stamp.name_of("my%20vault") == "my vault"
    assert stamp.name_of("a%2Eb") == "a.b"
    assert stamp.name_of("a b") is None
    assert stamp.name_of("unknown") is None


def test_a_vaults_entry_is_found_by_name() -> None:
    stamp = stamp_of(listing_of(read_vault("alpha", "abc"), hole("beta")))

    assert stamp.entry("alpha") == ReadEntry("alpha", "alpha", "abc")
    assert stamp.entry("beta") == HoleEntry("beta", "beta", VaultProblem.MISSING)
    assert stamp.entry("gamma") is None


# ---------------------------------------------------------------------------
# What reads as newer and what reads as malformed
# ---------------------------------------------------------------------------


def test_a_higher_schema_version_reads_as_newer_whatever_else_it_holds() -> None:
    assert parsed({"schema_version": 2, "layout": 1, "shape": "unknown"}) == NewerStamp()


def test_a_higher_layout_reads_as_newer() -> None:
    assert parsed(document(layout=2)) == NewerStamp()


@pytest.mark.parametrize("text", ["", "not json", "{", "[]", "null", '"stamp"', "12"])
def test_text_that_is_not_a_json_object_is_malformed(text: str) -> None:
    assert parse_stamp(text) == MalformedStamp()


@pytest.mark.parametrize("version", [0, -1, 1.5, "1", True, None])
def test_a_schema_version_that_is_not_a_whole_number_of_one_or_more_is_malformed(
    version: object,
) -> None:
    assert parsed(document(schema_version=version)) == MalformedStamp()


@pytest.mark.parametrize("layout", [0, "1", True, None])
def test_a_layout_that_is_not_a_whole_number_of_one_or_more_is_malformed(layout: object) -> None:
    assert parsed(document(layout=layout)) == MalformedStamp()


@pytest.mark.parametrize("missing", ["schema_version", "layout", "vaults"])
def test_a_stamp_missing_a_top_level_field_is_malformed(missing: str) -> None:
    fields = document()
    del fields[missing]

    assert parsed(fields) == MalformedStamp()


@pytest.mark.parametrize("missing", ["name", "folder", "state", "commit"])
def test_a_read_entry_missing_a_field_is_malformed(missing: str) -> None:
    entry = {"name": "alpha", "folder": "alpha", "state": "read", "commit": "abc"}
    del entry[missing]

    assert parsed(with_entry(entry)) == MalformedStamp()


@pytest.mark.parametrize("missing", ["name", "folder", "state", "reason"])
def test_an_unavailable_entry_missing_a_field_is_malformed(missing: str) -> None:
    entry = {"name": "beta", "folder": "beta", "state": "unavailable", "reason": "missing"}
    del entry[missing]

    assert parsed(with_entry(entry)) == MalformedStamp()


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "alpha", "folder": "other", "state": "read", "commit": "abc"},
        {"name": "my vault", "folder": "my vault", "state": "read", "commit": "abc"},
        {"name": "alpha", "folder": "alpha", "state": "gone", "commit": "abc"},
        {"name": "alpha", "folder": "alpha", "state": "unavailable", "reason": "locked"},
        {"name": "alpha", "folder": "alpha", "state": "read", "commit": 7},
        {"name": 7, "folder": "7", "state": "read", "commit": "abc"},
        {"name": "alpha", "folder": "alpha", "state": "read", "commit": "abc", "reason": "missing"},
        {
            "name": "alpha",
            "folder": "alpha",
            "state": "unavailable",
            "reason": "missing",
            "commit": "x",
        },
        {"name": "alpha", "folder": "alpha", "state": "read", "commit": "abc", "time": "x"},
        "alpha",
        None,
    ],
)
def test_an_entry_that_breaks_the_rules_of_its_shape_is_malformed(entry: object) -> None:
    assert parsed(document(vaults=[entry])) == MalformedStamp()


def test_a_stamp_whose_vaults_are_not_a_list_is_malformed() -> None:
    assert parsed(document(vaults={"alpha": "abc"})) == MalformedStamp()


def test_a_stamp_with_a_field_of_its_own_is_malformed() -> None:
    assert parsed(document(written_at="2026-12-21T00:00:00Z")) == MalformedStamp()


def test_vaults_out_of_name_order_or_repeated_are_malformed() -> None:
    one = {"name": "b", "folder": "b", "state": "read", "commit": "x"}
    two = {"name": "a", "folder": "a", "state": "read", "commit": "x"}

    assert parsed(document(vaults=[one, two])) == MalformedStamp()
    assert parsed(document(vaults=[two, two])) == MalformedStamp()


def test_a_stamp_built_directly_out_of_name_order_is_refused() -> None:
    with pytest.raises(ValueError, match="name order"):
        Stamp((ReadEntry("b", "b", "x"), ReadEntry("a", "a", "x")))


def test_an_entry_whose_folder_is_not_its_names_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="folder"):
        ReadEntry("alpha", "other", "abc")
    with pytest.raises(ValueError, match="folder"):
        HoleEntry("alpha", "other", VaultProblem.MISSING)
