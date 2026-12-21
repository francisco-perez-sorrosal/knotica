"""A vault's index.md read into topic sections: the description line and the page entries' text.

The index is a person's file as much as knotica's, so the parse is tolerant and never raises. A
section is what sits under a ``### <name>`` heading up to the next heading of any depth. Its
description is the paragraph before the first bullet (the placeholder a new topic carries is no
description). Its entries are the bullets that open with a wikilink, read as the text after it with
their continuation lines joined. Which sections name a topic of the vault is the gather's to say.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from knotica.core.index_catalog import NO_PAGES_NOTE

_TOPIC_HEADING = "### "
_LEADING_WIKILINK = re.compile(r"-\s+\[\[[^\]]*\]\]\s*(?:—\s*)?(.*)")


@dataclass(frozen=True)
class IndexSection:
    """One ``### <name>`` section: its description, if any, and its entries' text in order."""

    description: str | None
    entries: tuple[str, ...]


def sections_of(text: str) -> dict[str, IndexSection]:
    """Every section of ``text`` by heading name, in the index's order; the first of a name wins."""
    sections: dict[str, IndexSection] = {}
    for name, body in _blocks(text.splitlines()):
        sections.setdefault(name, _section_of(body))
    return sections


def _blocks(lines: Sequence[str]) -> Iterator[tuple[str, list[str]]]:
    """The topic headings' names with the lines under each, up to the next heading of any depth."""
    name: str | None = None
    body: list[str] = []
    for line in lines:
        if line.lstrip().startswith("#"):
            if name is not None:
                yield name, body
            name = _topic_name(line)
            body = []
        elif name is not None:
            body.append(line)
    if name is not None:
        yield name, body


def _topic_name(heading: str) -> str | None:
    """The name a ``### <name>`` heading gives, or ``None`` for any other heading."""
    if not heading.startswith(_TOPIC_HEADING):
        return None
    return heading.removeprefix(_TOPIC_HEADING).strip() or None


def _section_of(body: Sequence[str]) -> IndexSection:
    start = next((i for i, line in enumerate(body) if line.strip()), len(body))
    end = start
    while end < len(body) and body[end].strip() and not _is_bullet(body[end]):
        end += 1
    paragraph = " ".join(line.strip() for line in body[start:end])
    description = None if paragraph in ("", NO_PAGES_NOTE) else paragraph
    return IndexSection(description, tuple(_entries(body[end:])))


def _entries(lines: Sequence[str]) -> Iterator[str]:
    """The text of each bullet that opens with a wikilink and says something after it."""
    for bullet in _bullets(lines):
        opened = _LEADING_WIKILINK.fullmatch(" ".join(line.strip() for line in bullet))
        if opened and opened.group(1):
            yield opened.group(1)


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
