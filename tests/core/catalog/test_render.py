"""The catalog's pages, byte for byte: what a build writes for a listing, and nothing else.

A scored page holds exactly the entry's scored text, so the search's corpus is those texts alone;
everything else a reader needs, and nothing an owner said in private, is on the page of what is
not scored. The same listing always renders the same bytes, and the one function that names the
generated set is the one the build deletes by.
"""

from __future__ import annotations

import re
import time

import pytest

from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    coverage_text,
    folder_of,
)
from knotica.core.catalog.render import (
    EXEMPT_PATHS,
    GITIGNORE,
    CONSTITUTION,
    generated_paths,
    render,
)
from knotica.core import writer_floor
from knotica.core.catalog.stamp import STAMP_PATH, parse_stamp, render_stamp, stamp_of
from knotica.core.config import VaultProblem

LEFT_OUT = "LEFTOUTMARKER"


def topic(
    name: str,
    *,
    coverage: CharterCoverage | None = None,
    index_line: str | None = None,
    page_entries: tuple[str, ...] = (),
    leaves_out: tuple[str, ...] = (),
) -> ListedTopic:
    return ListedTopic(name, folder_of(name), coverage, index_line, page_entries, leaves_out)


def vault(
    name: str,
    *,
    charter: Chartered | Uncharted | None = None,
    repository: str | None = None,
    commit: str = "c0ffee",
    topics: tuple[ListedTopic, ...] = (),
) -> ReadVault:
    return ReadVault(
        name, folder_of(name), charter or Uncharted("absent"), repository, commit, topics
    )


def hole(name: str, reason: VaultProblem = VaultProblem.MISSING) -> UnreadableVault:
    return UnreadableVault(name, folder_of(name), reason)


def listing_of(*vaults: ListedVault) -> Listing:
    listing = Listing.of(vaults)
    assert isinstance(listing, Listing)
    return listing


def chartered(**given: object) -> Chartered:
    fields: dict[str, object] = {
        "kind": "subject",
        "summary": "Everything about orchids",
        "covers": ("orchid care", "orchid breeding"),
        "leaves_out": (LEFT_OUT,),
    }
    fields.update(given)
    return Chartered(**fields)  # type: ignore[arg-type]


def two_vaults_and_a_hole() -> Listing:
    alpha = vault(
        "alpha",
        charter=chartered(),
        repository="https://example.org/a.git",
        commit="abc123",
        topics=(
            topic(
                "t1",
                coverage=CharterCoverage("Growing orchids", ("repotting",)),
                index_line="How orchids are grown",
                page_entries=("Repotting: when",),
                leaves_out=("cacti",),
            ),
            topic("t2", index_line="Watering"),
            topic("t3"),
        ),
    )
    beta = vault("beta", commit="def456", topics=(topic("hive", page_entries=("Jesses",)),))
    return listing_of(alpha, beta, hole("gamma"))


# ---------------------------------------------------------------------------
# The file set
# ---------------------------------------------------------------------------


def test_the_files_of_a_listing_of_two_vaults_and_a_hole_are_exactly_these() -> None:
    assert sorted(render(two_vaults_and_a_hole())) == [
        ".gitignore",
        ".knotica/catalog.json",
        "SCHEMA.md",
        "about/alpha.md",
        "about/beta.md",
        "about/gamma.md",
        "vaults/alpha/topics/t1.md",
        "vaults/alpha/topics/t2.md",
        "vaults/alpha/topics/t3.md",
        "vaults/alpha/vault.md",
        "vaults/beta/topics/hive.md",
        "vaults/beta/vault.md",
        "vaults/gamma/vault.md",
    ]


def test_the_generated_set_is_the_rendered_paths_and_nothing_else() -> None:
    listing = two_vaults_and_a_hole()

    assert generated_paths(listing) == frozenset(render(listing))


def test_the_two_files_a_build_never_writes_nor_deletes_are_named_as_exempt() -> None:
    listing = two_vaults_and_a_hole()

    assert set(EXEMPT_PATHS) == {"log.md", ".knotica/format.json"}
    assert writer_floor.FLOOR_PATH in EXEMPT_PATHS
    assert not set(EXEMPT_PATHS) & generated_paths(listing)


def test_an_empty_listing_renders_the_constitution_the_ignore_file_and_the_stamp_only() -> None:
    files = render(listing_of())

    assert files == {
        "SCHEMA.md": CONSTITUTION,
        ".gitignore": GITIGNORE,
        STAMP_PATH: render_stamp(stamp_of(listing_of())),
    }


def test_the_ignore_file_is_one_line_naming_the_lock_folder() -> None:
    assert GITIGNORE == ".knotica/locks/\n"


def test_the_constitution_says_the_vault_is_generated_by_a_build_and_names_the_layout() -> None:
    text = CONSTITUTION.lower()

    assert "generated" in text and "build" in text
    assert all(part in CONSTITUTION for part in ("vaults/", "about/", ".knotica/catalog.json"))


def test_the_stamp_file_is_the_stamp_of_the_listing() -> None:
    listing = two_vaults_and_a_hole()

    assert parse_stamp(render(listing)[STAMP_PATH]) == stamp_of(listing)


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_the_same_listing_renders_the_same_bytes_twice() -> None:
    assert render(two_vaults_and_a_hole()) == render(two_vaults_and_a_hole())


def test_the_order_the_vaults_were_given_in_does_not_move_a_byte() -> None:
    a, b = vault("a", topics=(topic("x"),)), vault("b", commit="beef")

    assert render(listing_of(a, b)) == render(listing_of(b, a))


def test_no_file_holds_a_date_or_a_time_and_a_commit_appears_only_as_its_hash() -> None:
    files = render(two_vaults_and_a_hole())

    dated = [
        path
        for path, text in files.items()
        if re.search(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2}", text)
    ]
    assert dated == []
    assert "abc123" in files["about/alpha.md"]


# ---------------------------------------------------------------------------
# The scored pages
# ---------------------------------------------------------------------------


def test_a_vaults_scored_page_is_its_coverage_text() -> None:
    listing = two_vaults_and_a_hole()
    alpha, beta, gamma = listing.vaults
    files = render(listing)

    assert files["vaults/alpha/vault.md"] == coverage_text(alpha)
    assert files["vaults/beta/vault.md"] == coverage_text(beta) == "# beta\n"
    assert files["vaults/gamma/vault.md"] == coverage_text(gamma) == "# gamma\n"


def test_a_topics_scored_page_is_its_coverage_text_in_the_vaults_topics_folder() -> None:
    listing = two_vaults_and_a_hole()
    alpha = listing.vaults[0]
    assert isinstance(alpha, ReadVault)
    files = render(listing)

    assert all(
        files[f"vaults/alpha/topics/{each.folder}.md"] == coverage_text(each)
        for each in alpha.topics
    )


def test_a_topic_with_nothing_to_say_is_its_name_alone() -> None:
    assert render(two_vaults_and_a_hole())["vaults/alpha/topics/t3.md"] == "# t3\n"


def test_a_scored_page_has_no_frontmatter_no_label_and_never_the_name_of_its_vault() -> None:
    files = render(two_vaults_and_a_hole())

    topic_page = files["vaults/alpha/topics/t1.md"]
    assert not topic_page.startswith("---")
    assert "alpha" not in topic_page
    assert topic_page.splitlines()[0] == "# t1"


def test_what_a_vault_or_a_topic_leaves_out_is_on_no_scored_page() -> None:
    files = render(two_vaults_and_a_hole())

    scored = {path: text for path, text in files.items() if path.startswith("vaults/")}
    assert [path for path, text in scored.items() if LEFT_OUT in text or "cacti" in text] == []


def test_the_scored_folder_holds_only_scored_pages() -> None:
    listing = two_vaults_and_a_hole()
    files = render(listing)

    scored = sorted(path for path in files if path.startswith("vaults/"))

    assert all(re.fullmatch(r"vaults/[^/]+/(vault|topics/[^/]+)\.md", path) for path in scored)
    assert len(scored) == 7


# ---------------------------------------------------------------------------
# The page of what is not scored
# ---------------------------------------------------------------------------


def about(listing: Listing, name: str) -> str:
    return render(listing)[f"about/{folder_of(name)}.md"]


def test_a_chartered_vaults_about_page_holds_its_kind_repository_commit_and_what_it_leaves_out() -> (
    None
):
    text = about(two_vaults_and_a_hole(), "alpha")

    assert text.startswith("# alpha\n")
    assert "Kind: subject" in text
    assert "Repository: https://example.org/a.git" in text
    assert "Newest commit: abc123" in text
    assert "Charter: set" in text
    assert LEFT_OUT in text


def test_a_vault_with_no_origin_says_it_has_no_remote() -> None:
    assert "Repository: no remote" in about(two_vaults_and_a_hole(), "beta")


def test_a_vault_with_no_charter_says_so_and_names_no_kind() -> None:
    text = about(two_vaults_and_a_hole(), "beta")

    assert "Charter: no charter" in text
    assert "Kind:" not in text


def test_a_vault_whose_charter_cannot_be_read_says_so() -> None:
    listing = listing_of(vault("alpha", charter=Uncharted("unreadable")))

    assert "Charter: its charter cannot be read" in about(listing, "alpha")


def test_a_vault_that_cannot_be_read_says_why_and_nothing_more() -> None:
    listing = listing_of(hole("gamma", VaultProblem.NOT_GIT))

    assert about(listing, "gamma") == "# gamma\n\ngamma cannot be read: not_git\n"


def test_each_topic_says_where_its_description_came_from() -> None:
    text = about(two_vaults_and_a_hole(), "alpha")

    assert "### t1\nDescription: its charter, the index line, its page entries\n" in text
    assert "### t2\nDescription: the index line\n" in text
    assert "### t3\nDescription: no description\n" in text


def test_a_topics_about_entry_holds_what_it_leaves_out() -> None:
    text = about(two_vaults_and_a_hole(), "alpha")

    assert "Leaves out:\n- cacti\n" in text.split("### t1")[1].split("### t2")[0]


def test_a_topic_with_only_page_entries_is_described_by_them() -> None:
    assert "Description: its page entries" in about(two_vaults_and_a_hole(), "beta")


def test_the_about_page_of_a_vault_with_no_topic_has_no_topics_section() -> None:
    listing = listing_of(vault("solo"))

    assert "Topics" not in about(listing, "solo")


# ---------------------------------------------------------------------------
# Names that are special, and names that need encoding
# ---------------------------------------------------------------------------


def test_a_topic_named_vault_and_one_named_about_have_pages_beside_the_vaults_own() -> None:
    listing = listing_of(vault("alpha", topics=(topic("about"), topic("vault"))))

    assert sorted(path for path in render(listing) if path.startswith("vaults/")) == [
        "vaults/alpha/topics/about.md",
        "vaults/alpha/topics/vault.md",
        "vaults/alpha/vault.md",
    ]


@pytest.mark.parametrize(
    ("name", "folder"),
    [("my vault", "my%20vault"), (".hidden", "%2Ehidden"), ("a/b", "a%2Fb"), ("é", "%C3%A9")],
)
def test_a_name_that_needs_encoding_has_its_pages_under_its_encoded_folder(
    name: str, folder: str
) -> None:
    files = render(listing_of(vault(name, topics=(topic(name),))))

    assert files[f"vaults/{folder}/vault.md"] == f"# {name}\n"
    assert files[f"vaults/{folder}/topics/{folder}.md"] == f"# {name}\n"
    assert f"about/{folder}.md" in files


def test_a_vault_named_vaults_or_about_collides_with_no_catalog_folder() -> None:
    files = render(listing_of(vault("about"), vault("vaults")))

    assert sorted(path for path in files if path.endswith("vault.md")) == [
        "vaults/about/vault.md",
        "vaults/vaults/vault.md",
    ]


# ---------------------------------------------------------------------------
# Size
# ---------------------------------------------------------------------------


def test_a_listing_of_five_thousand_topics_renders_in_under_a_second() -> None:
    topics = tuple(topic(f"t{index:05d}", page_entries=("an entry",)) for index in range(5000))
    listing = listing_of(vault("big", topics=topics))

    started = time.perf_counter()
    files = render(listing)
    elapsed = time.perf_counter() - started

    assert len(files) == 5000 + 5
    assert elapsed < 1.0
