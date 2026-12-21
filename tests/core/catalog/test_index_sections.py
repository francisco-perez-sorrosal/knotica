"""A vault's ``index.md`` read into topic sections: a description and the page entries' text.

The index is a person's file as much as knotica's, so the parse is tolerant: a section is whatever
sits under a ``### <name>`` heading up to the next heading of any depth, a description is the
paragraph before the first bullet (the placeholder a new topic carries is no description), and an
entry is a bullet that opens with a wikilink, read as the text after it. A heading that names no
topic of the vault is returned like any other; the gather ignores it.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from knotica.core.catalog.index_sections import IndexSection, sections_of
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
