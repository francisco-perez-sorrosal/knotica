"""A vault's ``index.md`` read into topic sections: a description and the page entries' text.

The index is a person's file as much as knotica's, so the parse is tolerant: a section is whatever
sits under a ``### <name>`` heading up to the next heading of any depth, a description is the
paragraph before the first bullet (the placeholder a new topic carries is no description), and an
entry is a bullet that opens with a wikilink, read as the text after it. A heading that names no
topic of the vault is returned like any other; the gather ignores it. ``topic_sections`` answers the
sections of the vault's topics: an entry is listed for the topic its link names.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from knotica.core.catalog.index_sections import IndexSection, sections_of, topic_sections
from knotica.core.index_catalog import NO_PAGES_NOTE
from .worlds import Topic, knowledge_vault


def one(text: str, name: str = "t1") -> IndexSection:
    return sections_of(text)[name]


def test_a_topic_created_with_no_description_has_none_and_no_entries() -> None:
    assert one(f"### t1\n\n{NO_PAGES_NOTE}\n") == IndexSection(None, ())


def test_the_placeholder_is_one_definition_shared_with_create_topic() -> None:
    module = importlib.import_module("knotica.core.operations.create_topic")
    assert not hasattr(module, "_NO_PAGES_NOTE")
    assert module.NO_PAGES_NOTE is NO_PAGES_NOTE


def test_a_placeholder_with_stray_spaces_is_still_no_description() -> None:
    assert one(f"### t1\n\n  {NO_PAGES_NOTE}  \n").description is None


def test_a_one_line_description_is_read_whole() -> None:
    assert one("### t1\n\nMammals.\n") == IndexSection("Mammals.", ())


def test_the_templates_two_line_paragraph_is_joined_by_a_space() -> None:
    text = (
        "### agentic-systems\n\n"
        "Agentic AI systems — papers and the methods.\n"
        "Conventions: [[agentic-systems/SCHEMA]].\n\n"
        "- [[agentic-systems/memory]] — persistent memory.\n"
    )
    section = one(text, "agentic-systems")
    assert section.description == (
        "Agentic AI systems — papers and the methods. Conventions: [[agentic-systems/SCHEMA]]."
    )
    assert section.entries == ("persistent memory.",)


def test_a_description_directly_under_the_heading_is_read() -> None:
    assert one("### t1\nMammals.\n\n- [[t1/a]] — warm.\n") == IndexSection("Mammals.", ("warm.",))


def test_only_the_first_paragraph_before_the_bullets_is_the_description() -> None:
    assert one("### t1\n\nFirst.\n\nSecond.\n\n- [[t1/a]] — warm.\n").description == "First."


def test_a_section_that_opens_with_a_bullet_has_no_description() -> None:
    assert one("### t1\n- [[t1/a]] — warm.\n") == IndexSection(None, ("warm.",))


def test_a_bullet_straight_after_the_description_is_not_part_of_it() -> None:
    assert one("### t1\n\nMammals.\n- [[t1/a]] — warm.\n") == IndexSection("Mammals.", ("warm.",))


def test_entries_are_the_text_after_the_wikilink_in_the_indexs_order() -> None:
    text = (
        "### t1\n\nD.\n\n- [[t1/zebra]] — striped.\n- [[t1/ant]] — small.\n- [[t1/moth]] — night.\n"
    )
    assert one(text).entries == ("striped.", "small.", "night.")


def test_an_entrys_continuation_lines_are_joined_by_a_space() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a]] — first part\n  second part\n  third part.\n- [[t1/b]] — next.\n"
    assert one(text).entries == ("first part second part third part.", "next.")


def test_a_blank_line_ends_an_entrys_continuation() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a]] — first.\n\nProse after the list.\n"
    assert one(text).entries == ("first.",)


def test_a_bullet_with_no_wikilink_is_ignored() -> None:
    text = "### t1\n\nD.\n\n- a plain bullet\n- [[t1/a]] — warm.\n- see [[t1/b]] — late link.\n"
    assert one(text).entries == ("warm.",)


def test_a_wikilink_with_an_alias_is_removed_whole() -> None:
    assert one("### t1\n\nD.\n\n- [[t1/a|Title]] — warm.\n").entries == ("warm.",)


def test_an_entry_with_no_text_after_its_wikilink_is_dropped() -> None:
    assert one("### t1\n\nD.\n\n- [[t1/a]]\n- [[t1/b]] —\n- [[t1/c]] — here.\n").entries == (
        "here.",
    )


def test_an_entry_without_the_em_dash_keeps_the_text_after_the_wikilink() -> None:
    assert one("### t1\n\nD.\n\n- [[t1/a]] warm blooded.\n").entries == ("warm blooded.",)


def test_an_empty_index_has_no_sections() -> None:
    assert sections_of("") == {}


def test_an_index_with_no_topic_heading_has_no_sections() -> None:
    assert sections_of("# Index\n\nIntro.\n\n## Topics\n\n- [[t1/a]] — warm.\n") == {}


def test_text_before_the_first_topic_heading_belongs_to_no_section() -> None:
    text = "# Index\n\n- [[t0/a]] — stray.\n\n### t1\n\nD.\n"
    assert list(sections_of(text)) == ["t1"]
    assert one(text).entries == ()


def test_crlf_line_ends_read_as_lf() -> None:
    text = "### t1\r\n\r\nTwo\r\nlines.\r\n\r\n- [[t1/a]] — first\r\n  and more.\r\n"
    assert one(text) == IndexSection("Two lines.", ("first and more.",))


def test_two_sections_of_one_name_keep_the_first() -> None:
    text = "### t1\n\nFirst.\n\n- [[t1/a]] — one.\n\n### t1\n\nSecond.\n\n- [[t1/b]] — two.\n"
    assert one(text) == IndexSection("First.", ("one.",))


def test_sections_come_in_the_indexs_order() -> None:
    text = "### zeta\n\nZ.\n\n### alpha\n\nA.\n\n### mid\n\nM.\n"
    assert list(sections_of(text)) == ["zeta", "alpha", "mid"]


def test_a_section_of_a_removed_topic_is_returned_like_any_other() -> None:
    assert one("### gone\n\nStill here.\n", "gone") == IndexSection("Still here.", ())


def test_the_reports_section_is_returned_like_any_other() -> None:
    text = "### t1\n\nD.\n\n### Reports\n\n- [[t1/report]] — a report.\n"
    assert one(text, "Reports") == IndexSection(None, ("a report.",))


@pytest.mark.parametrize("heading", ["# Top", "## Topics", "#### Deeper", "##### Deepest"])
def test_a_heading_of_another_depth_ends_the_section_and_names_none(heading: str) -> None:
    text = f"### t1\n\nD.\n\n- [[t1/a]] — warm.\n\n{heading}\n\n- [[t1/b]] — not mine.\n"
    assert one(text) == IndexSection("D.", ("warm.",))
    assert list(sections_of(text)) == ["t1"]


def test_a_heading_with_trailing_spaces_names_its_topic_without_them() -> None:
    assert list(sections_of("### t1   \n\nD.\n")) == ["t1"]


def test_a_heading_with_no_name_names_no_section() -> None:
    assert sections_of("### \n\nD.\n\n###\n\nE.\n") == {}


def test_a_very_long_line_is_read_whole() -> None:
    long_line = "word " * 20_000
    assert one(f"### t1\n\n{long_line}\n").description == long_line.strip()


def test_the_entries_of_a_section_are_not_those_of_the_next() -> None:
    text = "### a\n\nA.\n\n- [[a/p]] — in a.\n\n### b\n\nB.\n\n- [[b/q]] — in b.\n"
    assert one(text, "a").entries == ("in a.",)
    assert one(text, "b").entries == ("in b.",)


def test_the_sections_of_a_real_vaults_index_hold_what_create_topic_wrote(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(
        vault_seed,
        tmp_path,
        "alpha",
        {
            "bare": Topic(),
            "described": Topic(description="Ice and what it leaves."),
            "paged": Topic(description="Rivers.", entries=(("delta", "Where a river ends."),)),
        },
    )
    sections = sections_of((vault / "index.md").read_text(encoding="utf-8"))
    assert sections["bare"] == IndexSection(None, ())
    assert sections["described"] == IndexSection("Ice and what it leaves.", ())
    assert sections["paged"] == IndexSection("Rivers.", ("Where a river ends.",))


def test_the_shipped_templates_index_reads_its_demo_topic() -> None:
    template = Path(__file__).resolve().parents[3] / "vault-template" / "index.md"
    section = one(template.read_text(encoding="utf-8"), "agentic-systems")
    assert section.description is not None
    assert section.description.startswith("Agentic AI systems")
    assert len(section.entries) == 3
    assert all("[[" not in entry.split(" — ")[0] for entry in section.entries)


# --- the sections of a vault's topics: an entry is listed for the topic its link names ------------


def listed(text: str, *topics: str) -> dict[str, IndexSection]:
    return topic_sections(text, set(topics))


def entries_of(text: str, topic: str, *topics: str) -> tuple[str, ...]:
    return listed(text, topic, *topics).get(topic, IndexSection(None, ())).entries


def test_an_entry_in_its_own_topics_section_is_listed_for_that_topic() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a]] — warm.\n"
    assert listed(text, "t1", "t2") == {"t1": IndexSection("D.", ("warm.",))}


def test_an_entry_in_another_topics_section_is_listed_for_the_topic_its_link_names() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a]] — mine.\n- [[t2/b]] — theirs.\n"
    assert entries_of(text, "t1", "t2") == ("mine.",)
    assert entries_of(text, "t2", "t1") == ("theirs.",)


def test_an_entry_above_the_first_section_is_listed_for_the_topic_its_link_names() -> None:
    text = "# Index\n\nIntro.\n\n- [[t2/a]] — stray.\n\n### t1\n\nD.\n"
    assert listed(text, "t1", "t2") == {
        "t1": IndexSection("D.", ()),
        "t2": IndexSection(None, ("stray.",)),
    }


def test_an_entry_below_a_heading_of_another_depth_above_the_first_section_is_listed() -> None:
    text = "# Index\n\n## Topics\n\n- [[t2/a]] — stray.\n\n### t1\n\nD.\n"
    assert entries_of(text, "t2", "t1") == ("stray.",)


def test_every_entry_of_an_index_with_no_section_is_listed_for_the_topic_its_link_names() -> None:
    text = "- [[t2/a]] — one.\n- [[t1/b]] — two.\n- [[t2/c]] — three.\n"
    assert listed(text, "t1", "t2") == {
        "t1": IndexSection(None, ("two.",)),
        "t2": IndexSection(None, ("one.", "three.")),
    }


def test_an_entry_whose_link_names_no_topic_is_listed_for_the_topic_whose_section_holds_it() -> (
    None
):
    text = "### t1\n\nD.\n\n- [[archive/old]] — kept.\n"
    assert entries_of(text, "t1", "t2") == ("kept.",)


def test_an_entry_above_the_first_section_whose_link_names_no_topic_is_not_listed() -> None:
    text = "- [[archive/old]] — lost.\n\n### t1\n\nD.\n"
    assert listed(text, "t1") == {"t1": IndexSection("D.", ())}


@pytest.mark.parametrize("link", ["t1/a", "t2/a", "archive/a"])
def test_an_entry_in_a_section_naming_no_topic_is_not_listed_whatever_its_link_names(
    link: str,
) -> None:
    text = f"### t1\n\nD.\n\n### Reports\n\n- [[{link}]] — a report.\n"
    assert listed(text, "t1", "t2") == {"t1": IndexSection("D.", ())}


@pytest.mark.parametrize("heading", ["# Top", "## Topics", "#### Deeper", "###", "### "])
def test_a_bullet_below_a_heading_that_ends_a_section_and_opens_none_is_not_listed(
    heading: str,
) -> None:
    text = f"### t1\n\nD.\n\n{heading}\n\n- [[t1/a]] — orphan.\n- [[t2/b]] — orphan.\n"
    assert listed(text, "t1", "t2") == {"t1": IndexSection("D.", ())}


def test_a_bullet_straight_below_a_heading_that_ends_a_section_is_not_continued_from_it() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a]] — warm.\n## Elsewhere\n- [[t1/b]] — orphan.\n"
    assert entries_of(text, "t1") == ("warm.",)


@pytest.mark.parametrize(
    "link", ["t2/a|Title", "t2/a#part", "t2#part|Title", "t2|Title", "t2", "t2/deep/page"]
)
def test_a_link_names_the_topic_before_its_alias_its_anchor_and_its_first_slash(link: str) -> None:
    text = f"### t1\n\nD.\n\n- [[{link}]] — far.\n"
    assert entries_of(text, "t2", "t1") == ("far.",)
    assert entries_of(text, "t1", "t2") == ()


def test_an_alias_that_holds_a_slash_does_not_change_the_topic_the_link_names() -> None:
    text = "### t1\n\nD.\n\n- [[t1/a|t2/b]] — mine.\n"
    assert entries_of(text, "t1", "t2") == ("mine.",)
    assert entries_of(text, "t2", "t1") == ()


def test_a_link_whose_first_segment_only_begins_like_a_topic_names_no_topic() -> None:
    text = "### t1\n\nD.\n\n- [[t10/a]] — kept.\n"
    assert entries_of(text, "t1", "t2") == ("kept.",)


def test_entries_of_a_section_of_the_same_name_standing_later_are_entries_too() -> None:
    text = "### t1\n\nFirst.\n\n- [[t1/a]] — one.\n\n### t2\n\nM.\n\n### t1\n\nSecond.\n\n- [[t1/b]] — two.\n"
    assert listed(text, "t1", "t2")["t1"] == IndexSection("First.", ("one.", "two."))


def test_a_topics_entries_keep_the_indexs_order_wherever_they_stand() -> None:
    text = (
        "- [[t2/a]] — first.\n\n"
        "### t1\n\nD.\n\n- [[t2/b]] — second.\n- [[t1/c]] — mine.\n\n"
        "### t3\n\nE.\n\n- [[t2/d]] — third.\n\n"
        "### t2\n\nF.\n\n- [[t2/e]] — fourth.\n"
    )
    assert entries_of(text, "t2", "t1", "t3") == ("first.", "second.", "third.", "fourth.")


def test_a_topics_description_is_the_paragraph_of_its_own_section_whatever_stands_in_it() -> None:
    text = "### t1\n\nMammals.\n\n- [[t2/a]] — far.\n\n### t2\n\nRocks.\n"
    assert listed(text, "t1", "t2") == {
        "t1": IndexSection("Mammals.", ()),
        "t2": IndexSection("Rocks.", ("far.",)),
    }


def test_a_topic_with_entries_and_no_section_has_no_description() -> None:
    assert listed("- [[t2/a]] — far.\n", "t2")["t2"].description is None


def test_the_paragraph_above_the_first_section_is_no_topics_description() -> None:
    text = "# Index\n\nIntro.\n\n- [[t1/a]] — warm.\n"
    assert listed(text, "t1") == {"t1": IndexSection(None, ("warm.",))}


def test_a_topic_with_neither_a_section_nor_an_entry_is_not_answered() -> None:
    assert "t3" not in listed("### t1\n\nD.\n", "t1", "t3")


def test_a_section_of_a_name_that_is_no_topic_is_not_answered() -> None:
    assert listed("### t1\n\nD.\n\n### gone\n\nG.\n", "t1") == {"t1": IndexSection("D.", ())}


def test_a_bullet_with_no_wikilink_or_nothing_after_it_is_not_listed_wherever_it_stands() -> None:
    text = "- [[t2/a]]\n- plain\n\n### t1\n\nD.\n\n- [[t2/b]] —\n- see [[t2/c]] — late.\n"
    assert "t2" not in listed(text, "t1", "t2")


def test_a_far_entrys_continuation_lines_are_joined_by_a_space() -> None:
    text = "### t1\n\nD.\n\n- [[t2/a|Title]] — first part\n  second part.\n"
    assert entries_of(text, "t2", "t1") == ("first part second part.",)


def test_crlf_line_ends_read_as_lf_when_an_entry_stands_in_another_section() -> None:
    text = "### t1\r\n\r\nTwo\r\nlines.\r\n\r\n- [[t2/a]] — first\r\n  and more.\r\n"
    assert listed(text, "t1", "t2") == {
        "t1": IndexSection("Two lines.", ()),
        "t2": IndexSection(None, ("first and more.",)),
    }


def test_an_empty_index_answers_no_topic() -> None:
    assert listed("", "t1") == {}


def test_a_vault_with_no_topic_answers_none() -> None:
    assert listed("### t1\n\nD.\n\n- [[t1/a]] — warm.\n") == {}


def test_an_index_whose_entries_stand_in_their_own_sections_reads_as_its_sections_read() -> None:
    text = (
        "# Index\n\n### a\n\nA.\n\n- [[a/p]] — in a.\n- [[a/q]] — also.\n\n"
        "### b\n\nB.\n\n- [[b/r]] — in b.\n\n### c\n\n_Nothing yet._\n"
    )
    assert listed(text, "a", "b", "c") == sections_of(text)
