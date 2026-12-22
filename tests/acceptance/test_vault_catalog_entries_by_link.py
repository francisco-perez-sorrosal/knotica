"""Acceptance: an index entry is listed for the topic its link names.

A vault's index may hold a page's entry outside its topic's section: an older build's writer left
it at the end of the file, under whichever section came last, or above every section. The build
lists such an entry for the topic its link names when it stands in that topic's section, in
another topic's or above the first section. An entry whose link names no topic stays with the
topic whose section holds it, a section that names no topic is not listed, and a topic's
description stays the paragraph of its own section. The check then routes a question by those
entries.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from drivers.entry_points import McpClient, _data
from drivers.vault_catalog_acts import CATALOG, asked, catalog_created, rebuilt
from drivers.vault_catalog_answers import COVERED, COVERS, listing_pages
from drivers.vault_catalog_world import (
    ALPHA,
    T1,
    T2,
    T3,
    commit_all,
    configure,
    create_topic,
    knowledge_vault,
)

#: One marker word per entry, found nowhere else the world writes, so a page tells which it holds.
T3_ABOVE_THE_FIRST_SECTION = ("wolframite", "scheelite")
T2_UNDER_T1 = ("kestrel", "merlin")
T2_IN_ITS_OWN_SECTION = "goshawk"
T1_IN_ITS_OWN_SECTION = "liverwort"
LINK_TO_NO_TOPIC_UNDER_T1 = "columbite"
UNDER_A_SECTION_NAMING_NO_TOPIC = ("tantalite", "niobium")
T2_DESCRIPTION_WORD = "raptor"
EVERY_MARKER = (
    *T3_ABOVE_THE_FIRST_SECTION,
    *T2_UNDER_T1,
    T2_IN_ITS_OWN_SECTION,
    T1_IN_ITS_OWN_SECTION,
    LINK_TO_NO_TOPIC_UNDER_T1,
    *UNDER_A_SECTION_NAMING_NO_TOPIC,
)

#: t3 has no section and its entries stand above the first one; t2's first two entries stand in
#: t1's section, its third in its own; a section names no topic of the vault.
REGROUPED_INDEX = f"""\
- [[t3/ore-one]] — {T3_ABOVE_THE_FIRST_SECTION[0]} in the hills.
- [[t3/ore-two]] — {T3_ABOVE_THE_FIRST_SECTION[1]} in the valleys.

### t1

Plants with no flowers.

- [[t1/moss]] — {T1_IN_ITS_OWN_SECTION} on stones.
- [[t2/bird-one]] — {T2_UNDER_T1[0]} over fields.
- [[t2/bird-two]] — {T2_UNDER_T1[1]} over moors.
- [[archive/old-note]] — {LINK_TO_NO_TOPIC_UNDER_T1} from an old note.

### Reports

- [[t1/report]] — {UNDER_A_SECTION_NAMING_NO_TOPIC[0]} in a report.
- [[archive/report]] — {UNDER_A_SECTION_NAMING_NO_TOPIC[1]} in a report.

### t2

Birds of prey: {T2_DESCRIPTION_WORD}.

- [[t2/bird-three]] — {T2_IN_ITS_OWN_SECTION} in the woods.
"""

#: Only the template's preamble: no ``### `` section at all.
INDEX_WITH_NO_SECTION = f"""\
- [[t2/bird-one]] — {T2_UNDER_T1[0]} over fields.
- [[t1/moss]] — {T1_IN_ITS_OWN_SECTION} on stones.
- [[t2/bird-two]] — {T2_UNDER_T1[1]} over moors.
"""

#: Ten words, each found in one of t3's entries and in no other text of the catalog.
T3_ENTRY_WORDS = ("wolframite", "scheelite", "cassiterite", "chalcopyrite", "sphalerite",
                  "molybdenite", "stibnite", "cinnabar", "galena", "bornite")  # fmt: skip

#: t3 has no section and its two entries, which hold the ten words, stand above the first one.
INDEX_WITH_T3_WORDS_ABOVE_THE_FIRST_SECTION = f"""\
- [[t3/ore-one]] — {" ".join(T3_ENTRY_WORDS[:5])}.
- [[t3/ore-two]] — {" ".join(T3_ENTRY_WORDS[5:])}.

### t1

Plants with no flowers.

- [[t1/moss]] — liverwort on stones.
- [[t2/bird-one]] — kestrel over fields.
- [[t2/bird-two]] — merlin over moors.
"""


def _alpha_catalogued_with_index(
    config: Path, vault_seed: Path, root: Path, entries_and_sections: str
) -> None:
    """alpha alone, with the topics t1, t2 and t3, its index's sections replaced by hand with
    ``entries_and_sections`` below the template's preamble, a page for every entry whose link
    names one of its topics, all committed by hand; then the catalog created and built."""
    alpha = knowledge_vault(vault_seed, root, ALPHA)
    configure(config, {ALPHA: alpha})
    for topic in (T1, T2, T3):
        create_topic(ALPHA, topic)
    index = alpha / "index.md"
    preamble = index.read_text(encoding="utf-8").split("\n### ", 1)[0].rstrip()
    index.write_text(f"{preamble}\n\n{entries_and_sections}", encoding="utf-8")
    for link in re.findall(r"\[\[((?:t1|t2|t3)/[^\]]+)\]\]", entries_and_sections):
        (alpha / f"{link}.md").write_text(f"# {link}\n\nA page.\n", encoding="utf-8")
    commit_all(alpha, "by hand: the index regrouped")
    catalog_created(root / CATALOG)
    rebuilt([ALPHA])


def _topic_page(topic: str) -> str:
    """The text of ``topic``'s own page in alpha's listing, read through ``read_page``."""
    pages = listing_pages(ALPHA, CATALOG)
    found = [(folder, page) for folder, page in pages if page.endswith(f"/topics/{topic}")]
    assert len(found) == 1, f"alpha's listing has no one page for {topic}: {pages}"
    ((folder, page),) = found
    result = McpClient().call("read_page", {"topic": folder, "page": page, "vault": CATALOG})
    assert not result.is_error, result.payload
    return str(_data(result.payload).get("content", ""))


def _markers_on(text: str, markers: tuple[str, ...]) -> list[str]:
    """The ``markers`` that ``text`` holds, in the order they stand in it."""
    return sorted((marker for marker in markers if marker in text), key=text.index)


@pytest.fixture
def regrouped(vault_config: Path, vault_seed: Path, tmp_path: Path) -> None:
    _alpha_catalogued_with_index(vault_config, vault_seed, tmp_path, REGROUPED_INDEX)


def test_entries_of_a_topic_standing_in_another_topics_section_are_listed_on_their_own_topics_page(
    regrouped: None,
) -> None:
    t1_page, t2_page = _topic_page(T1), _topic_page(T2)

    assert _markers_on(t2_page, EVERY_MARKER) == [*T2_UNDER_T1, T2_IN_ITS_OWN_SECTION], t2_page
    assert T2_DESCRIPTION_WORD in t2_page, t2_page
    assert _markers_on(t1_page, T2_UNDER_T1) == [], t1_page


def test_entries_above_the_first_section_are_listed_for_the_topic_their_link_names_with_no_section(
    regrouped: None,
) -> None:
    t1_page, t3_page = _topic_page(T1), _topic_page(T3)

    assert _markers_on(t3_page, EVERY_MARKER) == list(T3_ABOVE_THE_FIRST_SECTION), t3_page
    assert _markers_on(t1_page, T3_ABOVE_THE_FIRST_SECTION) == [], t1_page


def test_an_entry_whose_link_names_no_topic_is_listed_for_the_topic_whose_section_holds_it(
    regrouped: None,
) -> None:
    t1_page, t2_page, t3_page = _topic_page(T1), _topic_page(T2), _topic_page(T3)

    assert LINK_TO_NO_TOPIC_UNDER_T1 in t1_page, t1_page
    assert LINK_TO_NO_TOPIC_UNDER_T1 not in t2_page + t3_page, (t2_page, t3_page)


def test_an_entry_in_a_section_naming_no_topic_is_on_no_topics_page_whatever_its_link_names(
    regrouped: None,
) -> None:
    every_topic_page = "\n".join(_topic_page(topic) for topic in (T1, T2, T3))

    assert _markers_on(every_topic_page, UNDER_A_SECTION_NAMING_NO_TOPIC) == [], every_topic_page


def test_an_index_with_no_section_lists_every_entry_for_the_topic_its_link_names_in_order(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    _alpha_catalogued_with_index(vault_config, vault_seed, tmp_path, INDEX_WITH_NO_SECTION)

    t1_page, t2_page = _topic_page(T1), _topic_page(T2)

    assert _markers_on(t2_page, EVERY_MARKER) == list(T2_UNDER_T1), t2_page
    assert _markers_on(t1_page, EVERY_MARKER) == [T1_IN_ITS_OWN_SECTION], t1_page


def test_words_only_entries_above_the_first_section_hold_are_covered_by_the_topic_their_links_name(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    _alpha_catalogued_with_index(
        vault_config, vault_seed, tmp_path, INDEX_WITH_T3_WORDS_ABOVE_THE_FIRST_SECTION
    )

    answered = asked(" ".join(T3_ENTRY_WORDS))

    assert answered.verdict == COVERED, answered
    first = answered.entries[0]
    assert (first.vault, first.topic, first.level) == (ALPHA, T3, COVERS), answered.entries
