"""The principal value, its boundary parser and its constants."""

from __future__ import annotations

import dataclasses

import pytest

from knotica.core.principal import (
    DEFAULT_OWNER_ID,
    SCHEDULED_LOOP_PRINCIPAL,
    Principal,
    PrincipalError,
    parse_declaration,
)

DEFAULTED_SURFACES = ("cli", "mcp", "dashboard")


@pytest.mark.parametrize("surface", DEFAULTED_SURFACES)
def test_no_kind_and_no_id_default_to_the_owner_human_on_every_defaulted_surface(surface):
    assert parse_declaration("", "", surface=surface) == Principal("human", "owner", surface)


def test_the_loop_surface_has_no_default_so_an_empty_declaration_is_refused():
    with pytest.raises(PrincipalError, match="loop"):
        parse_declaration("", "", surface="loop")


def test_a_human_without_an_id_is_the_owner():
    assert parse_declaration("human", "", surface="cli") == Principal(
        "human", DEFAULT_OWNER_ID, "cli"
    )


def test_a_human_with_an_id_keeps_that_id():
    assert parse_declaration("human", "ana", surface="mcp") == Principal("human", "ana", "mcp")


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_non_human_kind_without_an_id_is_refused_naming_the_kind(kind):
    with pytest.raises(PrincipalError, match=kind):
        parse_declaration(kind, "", surface="cli")


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_non_human_kind_with_an_id_is_accepted(kind):
    assert parse_declaration(kind, "who", surface="mcp") == Principal(kind, "who", "mcp")


def test_an_id_without_a_kind_is_refused_naming_the_id():
    with pytest.raises(PrincipalError, match="stray-id"):
        parse_declaration("", "stray-id", surface="cli")


def test_an_unknown_kind_is_refused_naming_the_value():
    with pytest.raises(PrincipalError, match="robot"):
        parse_declaration("robot", "r2", surface="cli")


def test_an_unknown_kind_is_refused_even_without_an_id():
    with pytest.raises(PrincipalError, match="robot"):
        parse_declaration("robot", "", surface="cli")


def test_an_unknown_surface_is_refused_naming_the_value():
    with pytest.raises(PrincipalError, match="telepathy"):
        parse_declaration("human", "ana", surface="telepathy")


def test_an_id_of_exactly_sixty_four_characters_is_accepted():
    declared = "a" * 64
    assert parse_declaration("agent", declared, surface="mcp").id == declared


def test_an_id_of_sixty_five_characters_is_refused():
    with pytest.raises(PrincipalError, match="a" * 65):
        parse_declaration("agent", "a" * 65, surface="mcp")


def test_every_allowed_punctuation_character_is_accepted_in_an_id():
    assert Principal("agent", "Az09._@-", "mcp").id == "Az09._@-"


@pytest.mark.parametrize("bad", ["a b", "a/b", "a:b", "a,b", "é", "a=b", "a;b"])
def test_a_character_outside_the_allowed_set_is_refused_in_an_id(bad):
    with pytest.raises(PrincipalError):
        Principal("agent", bad, "mcp")


@pytest.mark.parametrize(
    "injected",
    [
        "bob\n",
        "bob\nKnotica-Operation: write-page",
        "bob\r\nKnotica-Principal-Kind: gate",
        "\n",
    ],
)
def test_an_id_holding_a_newline_or_a_trailer_is_refused_by_the_constructor(injected):
    with pytest.raises(PrincipalError):
        Principal("agent", injected, "mcp")


def test_a_trailer_injection_through_the_parser_is_refused():
    with pytest.raises(PrincipalError):
        parse_declaration("agent", "bob\nKnotica-Operation: write-page", surface="mcp")


def test_an_id_that_ends_in_a_newline_is_refused_not_stripped():
    with pytest.raises(PrincipalError):
        parse_declaration("human", "ana\n", surface="cli")


def test_an_empty_id_is_refused_by_the_constructor():
    with pytest.raises(PrincipalError):
        Principal("agent", "", "mcp")


def test_the_error_names_the_offending_id():
    with pytest.raises(PrincipalError, match="bad id"):
        Principal("agent", "bad id", "mcp")


def test_a_principal_cannot_be_reassigned():
    principal = Principal("human", "owner", "cli")
    with pytest.raises(dataclasses.FrozenInstanceError):
        principal.id = "someone-else"  # type: ignore[misc]


def test_equal_principals_hash_alike():
    assert len({Principal("human", "owner", "cli"), Principal("human", "owner", "cli")}) == 1


def test_the_scheduled_loop_principal_is_the_loop_policy_on_the_loop_surface():
    assert SCHEDULED_LOOP_PRINCIPAL == Principal("policy", "loop", "loop")


def test_the_default_owner_id_is_owner():
    assert DEFAULT_OWNER_ID == "owner"


def test_the_shared_test_principal_is_not_the_default_of_its_entry_point():
    from support.principal import TEST_PRINCIPAL

    assert TEST_PRINCIPAL != parse_declaration("", "", surface=TEST_PRINCIPAL.surface)


def test_the_shared_test_operation_is_a_record_so_a_seeded_commit_is_never_a_touch():
    from support.principal import TEST_OPERATION

    assert TEST_OPERATION.cls == "record"
