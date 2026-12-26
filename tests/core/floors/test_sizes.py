"""The size measure: the bytes of each touched page, and of the topic, on both sides.

A size is that of a file's body. What cannot be measured is left unknown, never counted as
nothing, and a page is marked from its bytes and not from a rounded share.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from knotica.core.floors import sizes
from knotica.core.floors.change import Blob, Change, Entry, EntryKind, NotText, Snapshot, Text
from knotica.core.floors.verdict import SHRINK_THRESHOLD, PageSize, TopicSize

TOPIC = "memory-core"
PAGE, OTHER_PAGE = f"{TOPIC}/a.md", f"{TOPIC}/concepts/b.md"
SOURCE = f"sources/{TOPIC}/rivera2021tides.md"
FRONTMATTER = "---\ntype: concept\n---\n"


def snapshot(files: dict[str, str | None], commit: str) -> Snapshot:
    """A snapshot holding the given texts; ``None`` stands for bytes that are no text."""
    entries = {path: Entry(EntryKind.FILE, f"id of {text!r}") for path, text in files.items()}
    blobs: dict[str, Blob] = {
        f"id of {text!r}": NotText("not UTF-8") if text is None else Text(text)
        for text in files.values()
    }
    return Snapshot(commit=commit, entries=entries, blobs=blobs)


def change(base: dict[str, str | None], after: dict[str, str | None]) -> Change:
    return Change(topic=TOPIC, base=snapshot(base, "b" * 40), after=snapshot(after, "a" * 40))


def test_each_touched_page_is_given_the_bytes_of_its_body_on_both_sides() -> None:
    untouched = {OTHER_PAGE: "kept", f"{TOPIC}/SCHEMA.md": "rules", SOURCE: "said"}
    measured = sizes.measure(
        change(
            {**untouched, PAGE: f"{FRONTMATTER}caf\u00e9\r\n", f"{TOPIC}/gone.md": "gone"},
            {
                **untouched,
                PAGE: f"{FRONTMATTER}caf\u00e9 au lait\r\n",
                f"{TOPIC}/new.md": "new page",
                f"{TOPIC}/SCHEMA.md": "other rules",
                "log.md": "a line",
            },
        )
    )

    assert measured.pages == (
        PageSize(PAGE, before=7, after=15),
        PageSize(f"{TOPIC}/gone.md", before=4, after=None),
        PageSize(f"{TOPIC}/new.md", before=None, after=8),
    )


def test_a_change_of_frontmatter_alone_moves_no_size() -> None:
    measured = sizes.measure(
        change({PAGE: f"{FRONTMATTER}text"}, {PAGE: "---\ntype: entity\n---\ntext"})
    )

    assert measured.pages == (PageSize(PAGE, before=4, after=4),)


def test_the_topic_is_given_the_bytes_of_all_its_pages_and_all_its_sources() -> None:
    elsewhere = {"second/a.md": "not ours", "sources/second/lind.md": "nor this", "index.md": "i"}
    base = {
        **elsewhere,
        PAGE: f"{FRONTMATTER}12345",
        OTHER_PAGE: "123",
        SOURCE: "---\ntype: source\n---\n1234567890",
    }

    measured = sizes.measure(change(base, {**base, PAGE: f"{FRONTMATTER}1234567"}))

    assert measured.before == TopicSize(pages_bytes=8, sources_bytes=10)
    assert measured.after == TopicSize(pages_bytes=10, sources_bytes=10)
    assert measured.before is not None and measured.before.ratio == Fraction(4, 5)


def test_a_topic_with_no_stored_source_has_no_ratio() -> None:
    measured = sizes.measure(change({PAGE: "one"}, {PAGE: "two two"}))

    assert measured.after == TopicSize(pages_bytes=7, sources_bytes=0)
    assert measured.after.ratio is None


@pytest.mark.parametrize(
    ("after", "marked"),
    [
        pytest.param("x" * 800, True, id="a-fifth-lost"),
        pytest.param("x" * 801, False, id="one-byte-less-than-a-fifth-lost"),
        pytest.param("x" * 1400, False, id="only-grown"),
        pytest.param(None, True, id="removed"),
    ],
)
def test_a_page_that_loses_a_fifth_of_its_bytes_or_is_removed_is_marked(
    after: str | None, marked: bool
) -> None:
    left = {} if after is None else {PAGE: after}

    (page,) = sizes.measure(change({PAGE: "x" * 1000}, left)).pages

    assert page.is_marked(SHRINK_THRESHOLD) is marked


@pytest.mark.parametrize(
    "path", [pytest.param(PAGE, id="a-page"), pytest.param(SOURCE, id="a-source")]
)
def test_a_file_that_cannot_be_measured_leaves_its_side_of_the_topic_unknown(path: str) -> None:
    readable = {OTHER_PAGE: "stays", path: "readable"}

    measured = sizes.measure(change(readable, {**readable, path: None}))

    assert measured.pages == (), "a page that cannot be measured has no row"
    assert measured.before is not None
    assert measured.after is None, "unknown, never a smaller total"


def test_a_link_standing_in_for_a_page_is_not_measured() -> None:
    base = snapshot({PAGE: "a page"}, "b" * 40)
    after = Snapshot("a" * 40, {PAGE: Entry(EntryKind.LINK, "elsewhere")}, {})

    measured = sizes.measure(Change(topic=TOPIC, base=base, after=after))

    assert (measured.pages, measured.after) == ((), None)
