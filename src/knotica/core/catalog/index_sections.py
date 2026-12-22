"""A vault's index.md read into topic sections: the description line and the page entries' text.

The index is a person's file as much as knotica's, so the parse is tolerant and never raises. A
section is what sits under a ``### <name>`` heading up to the next heading of any depth. Its
description is the paragraph before the first bullet (the placeholder a new topic carries is no
description). Its entries are the bullets that open with a wikilink, read as the text after it with
their continuation lines joined. ``sections_of`` answers the sections as the file holds them, and
which of them name a topic of the vault is the caller's to say. ``topic_sections`` answers the
topics of a vault: an entry is listed for the topic its link names, wherever it stands, and a
topic's description stays the paragraph of its own section.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from knotica.core.index_catalog import NO_PAGES_NOTE

_TOPIC_HEADING = "### "
_LEADING_WIKILINK = re.compile(r"-\s+\[\[([^\]]*)\]\]\s*(?:—\s*)?(.*)")


@dataclass(frozen=True)
class IndexSection:
    """One ``### <name>`` section: its description, if any, and its entries' text in order."""

    description: str | None
    entries: tuple[str, ...]


class _Entry(NamedTuple):
    """A page entry: the topic its link names, as far as the link says, and the text after it."""

    link_topic: str
    text: str


def sections_of(text: str) -> dict[str, IndexSection]:
    """Every section of ``text`` by heading name, in the index's order; the first of a name wins."""
    sections: dict[str, IndexSection] = {}
    for name, body in _blocks(text.splitlines()):
        if name is not None:
            sections.setdefault(name, _section_of(body))
    return sections


def topic_sections(text: str, topics: Collection[str]) -> dict[str, IndexSection]:
    """The section of each of ``topics`` that has a heading or an entry, by the link of each entry.

    An entry is listed for the topic its link names when it stands in that topic's section, in
    another topic's, or above the first section. An entry whose link names no topic is listed for
    the topic whose section holds it; one in a section that names no topic is not listed. A topic's
    entries keep the index's order, and its description is the paragraph of its first section.
    """
    descriptions: dict[str, str | None] = {}
    listed: dict[str, list[str]] = {}
    for section, body in _blocks(text.splitlines()):
        if section is not None:
            descriptions.setdefault(section, _description_of(body))
        for entry in _entries(body):
            owner = _owner(entry, section, topics)
            if owner is not None:
                listed.setdefault(owner, []).append(entry.text)
    return {
        topic: IndexSection(descriptions.get(topic), tuple(listed.get(topic, ())))
        for topic in topics
        if topic in descriptions or topic in listed
    }


def _owner(entry: _Entry, section: str | None, topics: Collection[str]) -> str | None:
    """The topic ``entry`` is listed for, or ``None``; ``section`` is ``None`` above the first one."""
    if section is not None and section not in topics:
        return None
    return entry.link_topic if entry.link_topic in topics else section


def _blocks(lines: Sequence[str]) -> Iterator[tuple[str | None, list[str]]]:
    """What stands above the first section as ``(None, lines)``, then each section as ``(name, lines)``.

    Each runs up to the next heading of any depth. Lines under a heading of another depth that
    comes after a section belong to no block.
    """
    name: str | None = None
    body: list[str] = []
    collecting = True
    sectioned = False
    for line in lines:
        if not line.lstrip().startswith("#"):
            if collecting:
                body.append(line)
            continue
        if collecting:
            yield name, body
        name = _topic_name(line)
        sectioned = sectioned or name is not None
        collecting = name is not None or not sectioned
        body = []
    if collecting:
        yield name, body


def _topic_name(heading: str) -> str | None:
    """The name a ``### <name>`` heading gives, or ``None`` for any other heading."""
    if not heading.startswith(_TOPIC_HEADING):
        return None
    return heading.removeprefix(_TOPIC_HEADING).strip() or None


def _section_of(body: Sequence[str]) -> IndexSection:
    return IndexSection(_description_of(body), tuple(entry.text for entry in _entries(body)))


def _description_of(body: Sequence[str]) -> str | None:
    start = next((i for i, line in enumerate(body) if line.strip()), len(body))
    end = start
    while end < len(body) and body[end].strip() and not _is_bullet(body[end]):
        end += 1
    paragraph = " ".join(line.strip() for line in body[start:end])
    return None if paragraph in ("", NO_PAGES_NOTE) else paragraph


def _entries(lines: Sequence[str]) -> Iterator[_Entry]:
    """Each bullet that opens with a wikilink and says something after it."""
    for bullet in _bullets(lines):
        opened = _LEADING_WIKILINK.fullmatch(" ".join(line.strip() for line in bullet))
        if opened and opened.group(2):
            yield _Entry(_first_segment(opened.group(1)), opened.group(2))


def _first_segment(target: str) -> str:
    """The first path segment of a link's target, before any alias and any anchor."""
    return target.split("|", 1)[0].split("#", 1)[0].split("/", 1)[0]


def _bullets(lines: Sequence[str]) -> Iterator[list[str]]:
    """Each bullet with the lines that continue it; a blank line ends the continuation."""
    bullet: list[str] | None = None
    for line in lines:
        if _is_bullet(line):
            if bullet is not None:
                yield bullet
            bullet = [line]
        elif line.strip() and bullet is not None:
            bullet.append(line)
        else:
            if bullet is not None:
                yield bullet
            bullet = None
    if bullet is not None:
        yield bullet


def _is_bullet(line: str) -> bool:
    return line.lstrip().startswith("- ")
