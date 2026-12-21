"""The listing's types: the vaults and topics a catalog lists, their order, folders and scored text.

Each case builds the value the way the gather would and states what a page, a stamp or a refusal
may rely on: a vault is read or a hole, a name has one safe folder, two vaults never share a
folder, and the scored text of an entry holds what a question may match and nothing it leaves out.
"""

from __future__ import annotations

import itertools
from dataclasses import FrozenInstanceError

import pytest

from knotica.core.catalog.listing import (
    CharterCoverage,
    Chartered,
    FolderCollision,
    Listing,
    ListedTopic,
    ListedVault,
    ReadVault,
    UnreadableVault,
    Uncharted,
    coverage_text,
    folder_of,
)
from knotica.core.config import VaultProblem

SAFE = "alpha-Beta_09"


def topic(
    name: str = "t1",
    *,
    coverage: CharterCoverage | None = None,
    index_line: str | None = None,
    page_entries: tuple[str, ...] = (),
    leaves_out: tuple[str, ...] = (),
) -> ListedTopic:
    return ListedTopic(
        name=name,
        folder=folder_of(name),
        charter_coverage=coverage,
        index_line=index_line,
        page_entries=page_entries,
        leaves_out=leaves_out,
    )


def read_vault(
    name: str = "alpha",
    *,
    charter: Chartered | Uncharted | None = None,
    repository: str | None = None,
    commit: str = "c0ffee",
    topics: tuple[ListedTopic, ...] = (),
) -> ReadVault:
    return ReadVault(
        name=name,
        folder=folder_of(name),
        charter=charter or Uncharted("absent"),
        repository=repository,
        commit=commit,
        topics=topics,
    )


def hole(name: str = "gone", reason: VaultProblem = VaultProblem.MISSING) -> UnreadableVault:
    return UnreadableVault(name=name, folder=folder_of(name), reason=reason)


def chartered(**given: object) -> Chartered:
    fields: dict[str, object] = {
        "kind": "subject",
        "summary": "Everything about orchids",
        "covers": ("orchid care", "orchid breeding"),
        "leaves_out": ("cacti",),
    }
    fields.update(given)
    return Chartered(**fields)  # type: ignore[arg-type]


def listed(listing: Listing | FolderCollision) -> Listing:
    assert isinstance(listing, Listing), listing
    return listing


# ---------------------------------------------------------------------------
# The three shapes of a listed vault
# ---------------------------------------------------------------------------


def test_a_vault_that_was_read_holds_its_charter_repository_commit_and_topics() -> None:
    vault = read_vault(
        "alpha",
        charter=chartered(),
        repository="https://example.org/a.git",
        topics=(topic("t1"),),
    )

    assert isinstance(vault.charter, Chartered)
    assert vault.charter.kind == "subject"
    assert vault.repository == "https://example.org/a.git"
    assert vault.commit == "c0ffee"
    assert [each.name for each in vault.topics] == ["t1"]


@pytest.mark.parametrize("why", ["absent", "unreadable"])
def test_a_vault_with_no_usable_charter_says_which_of_the_two_it_is(why: str) -> None:
    vault = read_vault(charter=Uncharted(why))  # type: ignore[arg-type]

    assert vault.charter == Uncharted(why)  # type: ignore[arg-type]


def test_a_charter_that_is_neither_absent_nor_unreadable_is_not_an_uncharted_state() -> None:
    with pytest.raises(ValueError, match="absent"):
        Uncharted("malformed")  # type: ignore[arg-type]


@pytest.mark.parametrize("reason", list(VaultProblem))
def test_a_vault_that_cannot_be_read_carries_its_reason_and_nothing_else(
    reason: VaultProblem,
) -> None:
    vault = hole("gone", reason)

    assert vault.reason is reason
    assert set(vars(vault)) == {"name", "folder", "reason"}


def test_a_reason_outside_the_closed_five_is_refused() -> None:
    with pytest.raises(ValueError, match="reason"):
        UnreadableVault("gone", "gone", "locked")  # type: ignore[arg-type]


def test_a_listed_value_is_frozen() -> None:
    with pytest.raises(FrozenInstanceError):
        read_vault().commit = "other"  # type: ignore[misc]


def test_a_topic_holds_no_owner_words_and_no_vault_name_by_construction() -> None:
    fields = set(vars(topic()))

    assert fields == {
        "name",
        "folder",
        "charter_coverage",
        "index_line",
        "page_entries",
        "leaves_out",
    }


def test_a_chartered_vault_holds_no_owner_words() -> None:
    assert set(vars(chartered())) == {"kind", "summary", "covers", "leaves_out"}


def test_a_folder_that_is_not_the_names_own_is_refused() -> None:
    with pytest.raises(ValueError, match="folder"):
        ReadVault("alpha", "other", Uncharted("absent"), None, "c0ffee", ())
    with pytest.raises(ValueError, match="folder"):
        UnreadableVault("gone", "other", VaultProblem.MISSING)
    with pytest.raises(ValueError, match="folder"):
        ListedTopic("t1", "other", None, None, (), ())


def test_topics_out_of_name_order_or_repeated_are_refused() -> None:
    with pytest.raises(ValueError, match="name order"):
        read_vault(topics=(topic("b"), topic("a")))
    with pytest.raises(ValueError, match="name order"):
        read_vault(topics=(topic("a"), topic("a")))


# ---------------------------------------------------------------------------
# Name order, unique names, unique folders
# ---------------------------------------------------------------------------


def test_the_listing_is_in_name_order_by_code_point() -> None:
    names = ["émile", "alpha2", "alpha10", "alpha", "Zed", "Beta"]
    vaults = [read_vault(name) for name in names]

    listing = listed(Listing.of(vaults))

    assert [vault.name for vault in listing.vaults] == [
        "Beta",
        "Zed",
        "alpha",
        "alpha10",
        "alpha2",
        "émile",
    ]


def test_the_order_does_not_depend_on_the_order_given() -> None:
    vaults: list[ListedVault] = [read_vault("b"), hole("a"), read_vault("c")]

    forward = listed(Listing.of(vaults))
    backward = listed(Listing.of(list(reversed(vaults))))

    assert forward == backward


def test_names_that_differ_in_case_a_digit_or_a_letter_are_three_distinct_vaults() -> None:
    listing = listed(Listing.of([read_vault("a1"), read_vault("a2"), read_vault("b1")]))

    assert [vault.name for vault in listing.vaults] == ["a1", "a2", "b1"]


def test_a_vault_that_cannot_be_read_is_listed_in_its_place_in_the_order() -> None:
    listing = listed(Listing.of([read_vault("c"), hole("b"), read_vault("a")]))

    assert [type(vault) for vault in listing.vaults] == [ReadVault, UnreadableVault, ReadVault]


def test_an_empty_listing_is_a_listing() -> None:
    assert listed(Listing.of([])).vaults == ()


def test_a_repeated_name_is_a_collision_of_the_name_with_itself() -> None:
    result = Listing.of([read_vault("alpha"), hole("alpha")])

    assert result == FolderCollision(first="alpha", second="alpha")


def test_two_names_equal_when_case_folded_collide_and_are_both_named() -> None:
    result = Listing.of([read_vault("Notes"), read_vault("beta"), read_vault("notes")])

    assert result == FolderCollision(first="Notes", second="notes")


def test_names_whose_encoded_folders_differ_only_in_the_case_of_hex_digits_do_not_collide() -> None:
    # 'é' is %C3%A9 and 'É' is %C3%89: different folders even when case-folded.
    listing = listed(Listing.of([read_vault("é"), read_vault("É")]))

    assert [vault.name for vault in listing.vaults] == ["É", "é"]


def test_the_collision_names_the_pair_in_name_order_whatever_the_order_given() -> None:
    first = Listing.of([read_vault("b"), read_vault("B"), read_vault("a")])
    second = Listing.of([read_vault("a"), read_vault("B"), read_vault("b")])

    assert first == second == FolderCollision(first="B", second="b")


def test_a_listing_built_directly_out_of_order_or_colliding_is_refused() -> None:
    with pytest.raises(ValueError, match="name order"):
        Listing((read_vault("b"), read_vault("a")))
    with pytest.raises(ValueError, match="collide"):
        Listing((read_vault("B"), read_vault("b")))


# ---------------------------------------------------------------------------
# The folder of a name
# ---------------------------------------------------------------------------


def test_letters_digits_hyphen_and_underscore_are_their_own_folder() -> None:
    assert folder_of(SAFE) == SAFE


@pytest.mark.parametrize(
    ("name", "folder"),
    [
        (".hidden", "%2Ehidden"),
        ("a/b", "a%2Fb"),
        ("my notes", "my%20notes"),
        ("100%", "100%25"),
        ("é", "%C3%A9"),
        ("日", "%E6%97%A5"),
        ("..", "%2E%2E"),
        ("a.b", "a%2Eb"),
    ],
)
def test_every_other_character_is_percent_encoded_byte_by_byte_in_capitals(
    name: str, folder: str
) -> None:
    assert folder_of(name) == folder


def test_a_name_of_255_characters_is_one_segment_and_its_own_folder() -> None:
    name = "a" * 255

    assert folder_of(name) == name


def test_an_empty_name_still_has_one_safe_folder_no_other_name_has() -> None:
    assert folder_of("") == "%"


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "x y", "%41", "é", "\x00", "\n", "a\\b"])
def test_a_folder_is_one_safe_segment(name: str) -> None:
    folder = folder_of(name)

    assert folder not in {"", ".", ".."}
    assert not set(folder) & set("/\\\x00 .\n")
    assert all(ch.isascii() and (ch.isalnum() or ch in "-_%") for ch in folder)


def test_a_name_that_already_looks_encoded_is_encoded_again_so_names_stay_apart() -> None:
    assert folder_of("%41") == "%2541"
    assert folder_of("%41") != folder_of("A")


def test_no_two_names_of_seven_characters_share_a_folder_up_to_length_four() -> None:
    alphabet = ("a", "A", "-", "%", "/", ".", "é")
    seen: dict[str, str] = {}

    for length in range(0, 5):
        for chars in itertools.product(alphabet, repeat=length):
            name = "".join(chars)
            folder = folder_of(name)
            assert seen.setdefault(folder, name) == name, (name, seen[folder])

    assert len(seen) == sum(len(alphabet) ** n for n in range(0, 5))


# ---------------------------------------------------------------------------
# The names the catalog's own folders could be confused with
# ---------------------------------------------------------------------------


def test_a_topic_named_vault_and_one_named_about_keep_their_own_folders() -> None:
    vault = read_vault("alpha", topics=(topic("about"), topic("vault")))

    assert [each.folder for each in vault.topics] == ["about", "vault"]


def test_a_vault_named_vaults_or_about_is_its_own_folder_too() -> None:
    listing = listed(Listing.of([read_vault("vaults"), read_vault("about")]))

    assert [vault.folder for vault in listing.vaults] == ["about", "vaults"]


# ---------------------------------------------------------------------------
# What is scored
# ---------------------------------------------------------------------------


def test_a_charted_vaults_scored_text_is_its_name_summary_and_covers() -> None:
    text = coverage_text(read_vault("alpha", charter=chartered()))

    assert text == "# alpha\nEverything about orchids\norchid care\norchid breeding\n"


@pytest.mark.parametrize("why", ["absent", "unreadable"])
def test_a_vault_with_no_usable_charter_is_scored_by_its_name_alone(why: str) -> None:
    assert coverage_text(read_vault("alpha", charter=Uncharted(why))) == "# alpha\n"  # type: ignore[arg-type]


def test_a_vault_that_cannot_be_read_is_scored_by_its_name_alone() -> None:
    assert coverage_text(hole("gone")) == "# gone\n"


def test_a_topic_with_nothing_is_scored_by_its_name_alone() -> None:
    assert coverage_text(topic("t3")) == "# t3\n"


def test_a_topic_with_a_charter_an_index_line_and_pages_is_scored_in_that_order() -> None:
    entry = topic(
        "t1",
        coverage=CharterCoverage(summary="Growing orchids", covers=("repotting", "light")),
        index_line="How orchids are grown",
        page_entries=("Repotting: when and how", "Light: how much"),
    )

    assert coverage_text(entry) == (
        "# t1\nGrowing orchids\nrepotting\nlight\nHow orchids are grown\n"
        "Repotting: when and how\nLight: how much\n"
    )


def test_a_topic_with_a_description_and_no_charter_is_scored_from_the_index_alone() -> None:
    entry = topic("t2", index_line="What t2 is", page_entries=("One page",))

    assert coverage_text(entry) == "# t2\nWhat t2 is\nOne page\n"


def test_page_entries_keep_the_order_of_the_index() -> None:
    entry = topic("t", page_entries=("zeta", "alpha", "mid"))

    assert coverage_text(entry).splitlines()[1:] == ["zeta", "alpha", "mid"]


def test_what_a_vault_leaves_out_is_in_no_scored_text() -> None:
    vault = read_vault("alpha", charter=chartered(leaves_out=("LEAVESOUTMARKER",)))

    assert "LEAVESOUTMARKER" not in coverage_text(vault)


def test_what_a_topic_leaves_out_is_in_no_scored_text() -> None:
    entry = topic(
        "t1",
        coverage=CharterCoverage(summary="s", covers=("c",)),
        leaves_out=("LEAVESOUTMARKER",),
    )

    assert "LEAVESOUTMARKER" not in coverage_text(entry)


def test_a_topics_scored_text_never_names_its_vault() -> None:
    vault = read_vault("VAULTNAMEMARKER", charter=chartered(), repository="https://x/REPOMARKER")
    vault = ReadVault(
        vault.name, vault.folder, vault.charter, vault.repository, vault.commit, (topic("t1"),)
    )

    scored = [coverage_text(each) for each in vault.topics]

    assert all("VAULTNAMEMARKER" not in text and "REPOMARKER" not in text for text in scored)


def test_a_vaults_scored_text_holds_neither_its_repository_nor_its_commit() -> None:
    vault = read_vault("alpha", repository="https://x/REPOMARKER", commit="COMMITMARKER")

    text = coverage_text(vault)

    assert "REPOMARKER" not in text and "COMMITMARKER" not in text


def test_the_scored_text_is_the_same_for_the_same_entry() -> None:
    assert coverage_text(read_vault("alpha", charter=chartered())) == coverage_text(
        read_vault("alpha", charter=chartered())
    )
