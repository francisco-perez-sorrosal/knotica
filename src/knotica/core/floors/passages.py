"""The one parser the floors share: a page's body to passages, claims, quotations and citations.

It reads the Markdown the vaults are written in, in two passes. ``_Blocks`` cuts the body into
passages line by line: an item with the lines that continue it, a paragraph, a heading, a row of
a table. Then each passage is read alone for what it cites and quotes, with its code blanked
first, so that nothing inside code ever counts.

Marks are looked for in a copy of the passage where what must not count is blanked to the same
length. The offsets found there cut the passage itself, so a quotation keeps its words as they
are written.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import unquote

from knotica.core.floors.change import citation_key
from knotica.core.floors.folding import MARKDOWN_LINK, WIKILINK, fold
from knotica.core.vault_layout import SOURCES_DIR

__all__ = [
    "ELLIPSIS",
    "Citation",
    "ParsedPage",
    "Passage",
    "PassageKind",
    "Quotation",
    "parse_page",
]

#: The mark of text left out: three dots or more, or the one character, alone or in brackets.
ELLIPSIS = re.compile(
    r"\[\s*(?:\.(?:\s?\.){2,}|\u2026)\s*\]"
    r"|\(\s*(?:\.(?:\s?\.){2,}|\u2026)\s*\)"
    r"|\.(?:\s?\.){2,}|\u2026"
)

_CLAIMS_HEADING = "key claims"
_WORDS_OF_A_QUOTATION = 5


class PassageKind(StrEnum):
    CLAIM = "claim"  # an item under the heading "Key claims"
    ITEM = "item"  # any other item
    PARAGRAPH = "paragraph"
    HEADING = "heading"
    TABLE_ROW = "table_row"


@dataclass(frozen=True)
class Citation:
    """A source a passage points at. One that is not ``stored`` can only come from a link."""

    path: str
    stored: bool


@dataclass(frozen=True)
class Quotation:
    """Five words or more between double quotation marks, as written and without the marks.

    ``citations`` are the sources the words are offered as: every one the passage cites, or the
    one source whose link shows the quotation.
    """

    text: str
    citations: tuple[Citation, ...]


@dataclass(frozen=True)
class Passage:
    """One passage without its item, heading or block-quote mark, its lines kept apart.

    ``prose`` is the text with the words between any two double quotation marks left out, short
    spans and spans in a passage that cites nothing included.
    """

    kind: PassageKind
    text: str
    citations: tuple[Citation, ...]
    quotations: tuple[Quotation, ...]
    prose: str


@dataclass(frozen=True)
class ParsedPage:
    """The passages of a body, in order."""

    passages: tuple[Passage, ...]

    @property
    def claims(self) -> tuple[Passage, ...]:
        return tuple(p for p in self.passages if p.kind is PassageKind.CLAIM)

    @property
    def quotations(self) -> tuple[Quotation, ...]:
        return tuple(quotation for passage in self.passages for quotation in passage.quotations)


@lru_cache(maxsize=8192)
def parse_page(body: str, topic: str, source_paths: frozenset[str]) -> ParsedPage:
    """Read the body of one of ``topic``'s pages.

    ``source_paths`` are the vault's stored sources (``sources/<topic>/<key>.md``), of every
    topic: a link reaches any of them, a key in plain text only those of ``topic``.
    """
    paths_by_key = _paths_by_key(topic, source_paths)
    return ParsedPage(
        tuple(_read_passage(kind, text, paths_by_key, source_paths) for kind, text in _blocks(body))
    )


@lru_cache(maxsize=64)
def _paths_by_key(topic: str, source_paths: frozenset[str]) -> dict[str, str]:
    folder = PurePosixPath(SOURCES_DIR, topic)
    return {citation_key(p): p for p in source_paths if PurePosixPath(p).parent == folder}


# ---------------------------------------------------------------------------
# One passage: what it cites and what it quotes
# ---------------------------------------------------------------------------

_Span = tuple[int, int]

#: Stands in for what must not count. It is no space and no letter, so a quotation mark beside a
#: blanked link or code span still reads as standing beside a word.
_BLANK = "\ufffc"

_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
_ADDRESS = re.compile(r"\w+://[^\s\"\u201d<>]+")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:|//")
# A key ends where a possessive, a comma or a closing dot begins, and holds single joiners.
_WORD = re.compile(r"[^\W_]+(?:[-_.+][^\W_]+)*")


@dataclass(frozen=True)
class _Link:
    span: _Span
    shown: _Span | None
    source_path: str | None  # the path it names below the sources folder, stored or not


def _read_passage(
    kind: PassageKind, text: str, paths_by_key: dict[str, str], source_paths: frozenset[str]
) -> Passage:
    readable = _CODE_SPAN.sub(_blanked, text)
    links = _links(readable)
    # The text a source link shows is that source's alone, so the rest is read without it.
    rest = _blank_spans(readable, _spans_apart_from_the_rest(links))

    named = [(link.span[0], link.source_path) for link in links if link.source_path] + [
        (word.start(), paths_by_key[word[0]])
        for word in _WORD.finditer(_ADDRESS.sub(_blanked, rest))
        if word[0] in paths_by_key
    ]
    citations = _citations((path for _, path in sorted(named)), source_paths)

    offered = [(span, citations) for span in _quoted_spans(rest)]
    for link in links:
        if link.source_path and link.shown:
            start, end = link.shown
            own = _citations([link.source_path], source_paths)
            offered += [
                ((start + opened, start + closed), own)
                for opened, closed in _quoted_spans(readable[start:end])
            ]
    offered.sort(key=lambda one: one[0])
    return Passage(
        kind=kind,
        text=text,
        citations=citations,
        quotations=tuple(
            Quotation(text[start:end], cited)
            for (start, end), cited in offered
            if cited and _count_words(text[start:end]) >= _WORDS_OF_A_QUOTATION
        ),
        prose=_without_spans(text, (span for span, _ in offered)),
    )


def _citations(paths: Iterable[str], source_paths: frozenset[str]) -> tuple[Citation, ...]:
    return tuple(Citation(path, stored=path in source_paths) for path in dict.fromkeys(paths))


def _count_words(text: str) -> int:
    parted = re.sub("[\u2014\u2015]", " ", ELLIPSIS.sub(" ", text))
    return sum(any(char.isalnum() for char in word) for word in fold(parted).split())


def _links(readable: str) -> list[_Link]:
    """Every link of a passage. A web link's shown text may hold brackets, so it goes first."""
    links: list[_Link] = []
    for pattern, source_of in ((MARKDOWN_LINK, _source_linked), (WIKILINK, _source_named)):
        for link in pattern.finditer(readable):
            shown = link.span("shown") if link["shown"] is not None else None
            links.append(_Link(link.span(), shown, source_of(link["target"])))
        readable = pattern.sub(_blanked, readable)
    return links


def _source_linked(address: str) -> str | None:
    """The source a Markdown link's address names, from the page's folder or the vault's root."""
    address = address.strip("<>")
    return None if _SCHEME.match(address) else _source_named(unquote(address))


def _source_named(target: str) -> str | None:
    """The path below the sources folder that ``target`` names, or ``None`` for any other page."""
    path = target.partition("#")[0].strip().rstrip("\\")
    parts = [part for part in path.split("/") if part not in ("", ".", "..")]
    if len(parts) < 2 or parts[0] != SOURCES_DIR:
        return None
    return "/".join(parts).removesuffix(".md") + ".md"


def _spans_apart_from_the_rest(links: Iterable[_Link]) -> Iterator[_Span]:
    for link in links:
        start, end = link.span
        if link.source_path or link.shown is None:
            yield start, end
        else:
            yield start, link.shown[0]
            yield link.shown[1], end


def _blanked(match: re.Match[str]) -> str:
    return _BLANK * len(match[0])


def _blank_spans(text: str, spans: Iterable[_Span]) -> str:
    for start, end in spans:
        text = text[:start] + _BLANK * (end - start) + text[end:]
    return text


def _without_spans(text: str, spans: Iterable[_Span]) -> str:
    """``text`` without what the sorted ``spans`` hold; one inside another adds nothing."""
    kept: list[str] = []
    reached = 0
    for start, end in spans:
        if start >= reached:
            kept.append(text[reached:start])
            reached = end
    return "".join(kept) + text[reached:]


# ---------------------------------------------------------------------------
# Quotation marks in pairs
# ---------------------------------------------------------------------------

_OPENING, _CLOSING = "\u201c\u201e\u201f\u00ab", "\u201d\u00bb"
_MARK = re.compile(f'["{_OPENING}{_CLOSING}]')
# A plain mark tells which side it is on by what stands beside it: the one in `5" wide` can only
# close, the one in `says "the` can only open.
_ONLY_OPENS = re.compile(
    r"(?<![^\W_]).(?=[^\W_])"
    r"|(?:(?<=\s)|\A).(?=\S)(?![,;:!?)\]]|\.(?!\s?\.))"
)
_ONLY_CLOSES = re.compile(r"(?<=[^\W_]).(?![^\W_])|(?<=\S).(?=\s|\Z)")


def _quoted_spans(text: str) -> list[_Span]:
    """What stands between each two double quotation marks that pair, one pair inside another
    included. A mark with no partner is passed over."""
    spans: list[_Span] = []
    opened: list[re.Match[str]] = []
    for mark in _MARK.finditer(text):
        if opened and _closes(mark, opened[-1][0]):
            spans.append((opened.pop().end(), mark.start()))
        elif _opens(mark):
            opened.append(mark)
    return spans


def _closes(mark: re.Match[str], opened_by: str) -> bool:
    if mark[0] in _CLOSING:
        return True
    if mark[0] in _OPENING:
        return (opened_by, mark[0]) == ("\u201e", "\u201c")  # as German sets them
    return not _ONLY_OPENS.match(mark.string, mark.start())


def _opens(mark: re.Match[str]) -> bool:
    if mark[0] in _OPENING:
        return True
    if mark[0] in _CLOSING:
        return _ONLY_OPENS.match(mark.string, mark.start()) is not None  # as Swedish sets them
    return not _ONLY_CLOSES.match(mark.string, mark.start())


# ---------------------------------------------------------------------------
# A body to its passages
# ---------------------------------------------------------------------------

_LINE_END = re.compile(r"\r\n|\r|\n")
_LEADING = re.compile(r"[ \t]*")
_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(?P<title>.*?))?(?:[ \t]+#+)?[ \t]*$")
_UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*$")
_RULE = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_ITEM = re.compile(
    r" *(?P<mark>[-*+]|(?P<number>\d{1,9})[.)])(?:(?P<gap>[ \t]+)(?P<said>\S.*)|[ \t]*)$"
)
_TABLE_ROW = re.compile(r"\s*\|.*\|\s*$")
_ROW_OF_RULES = re.compile(r"[\s|:-]+$")
_FENCE = re.compile(r" *(?P<fence>`{3,}(?=[^`]*$)|~{3,})(?P<info>.*)$")
_FENCE_IN_AN_ITEM = re.compile(rf"(?:(?:[-*+]|\d{{1,9}}[.)])[ \t]+)*{_FENCE.pattern}")
_BLOCK_QUOTE = re.compile(r" {0,3}> ?")
_CODE_INDENT = 4


@dataclass
class _Outline:
    """The headings of a page, or of one block quote or item: a heading inside either is part of
    it and opens or ends nothing outside. ``claims_level`` is the level of the "Key claims"
    heading being read under."""

    claims_level: int | None = None

    def head(self, level: int, title: str) -> None:
        if self.claims_level is None or level <= self.claims_level:
            self.claims_level = level if fold(title) == _CLAIMS_HEADING else None


@dataclass
class _Block:
    """A passage being read. ``indent`` is where the text of an item starts on its line."""

    kind: PassageKind
    lines: list[str]
    indent: int = 0
    outline: _Outline = field(default_factory=_Outline)


@dataclass(frozen=True)
class _OpenFence:
    fence: str
    depth: int
    indent: int


@lru_cache(maxsize=8192)
def _blocks(body: str) -> tuple[tuple[PassageKind, str], ...]:
    """The passages of a body, each with its text. It is read once whatever sources are stored."""
    reader = _Blocks()
    for line in _LINE_END.split(body):
        reader.feed(line)
    texts = ((block.kind, "\n".join(block.lines).strip()) for block in reader.found)
    return tuple((kind, text) for kind, text in texts if text)


@dataclass
class _Blocks:
    """Reads a body line by line. Where Markdown lets a line belong to two blocks, it goes where
    a page shows it."""

    found: list[_Block] = field(default_factory=list)
    _items: list[_Block] = field(default_factory=list)  # the open items, outermost first
    _text: _Block | None = None  # what a next line of plain text goes on with
    # The page's outline, then that of each block quote the open blocks stand in.
    _outlines: list[_Outline] = field(default_factory=lambda: [_Outline()])
    _fence: _OpenFence | None = None

    @property
    def _depth(self) -> int:
        """How many block quotes the open blocks stand in."""
        return len(self._outlines) - 1

    def feed(self, line: str) -> None:
        line = _LEADING.sub(lambda lead: lead[0].expandtabs(_CODE_INDENT), line, count=1)
        depth, line = self._out_of_block_quotes(line)
        if self._is_code(depth, line):
            return
        if not line.strip():
            self._text = None
            if depth < self._depth:
                self._close_all(depth)
            return
        if depth != self._depth:
            if depth < self._depth and self._text and not _starts_a_block(line):
                self._text.lines.append(line.strip())
                return
            self._close_all(depth)
        self._read(line, _indent(line))

    def _read(self, line: str, indent: int) -> None:
        if self._text and self._text.kind is PassageKind.PARAGRAPH and _UNDERLINE.match(line):
            self._text.kind = PassageKind.HEADING
            self._head(1 if "=" in line else 2, " ".join(self._text.lines))
        elif _RULE.match(line):
            self._close_all(self._depth)
        elif heading := _HEADING.match(line):
            self._leave_items(indent)
            title = heading["title"] or ""
            self.found.append(_Block(PassageKind.HEADING, [title]))
            self._head(len(heading[1]), title)
        elif (fence := _FENCE.match(line)) and indent - self._container(indent) < _CODE_INDENT:
            self._leave_items(indent)
            self._text = None
            self._fence = _OpenFence(fence["fence"], self._depth, self._container(indent))
        elif _TABLE_ROW.match(line):
            self._leave_items(indent)
            self._text = None
            if not _ROW_OF_RULES.match(line):
                self.found.append(_Block(PassageKind.TABLE_ROW, [line.strip()]))
        elif (item := _ITEM.match(line)) and not self._goes_on(item, indent):
            self._open_item(item, indent)
        else:
            self._add_text(line.strip(), indent)

    def _head(self, level: int, title: str) -> None:
        self._text = None
        innermost = self._items[-1].outline if self._items else self._outlines[-1]
        innermost.head(level, title)

    def _open_item(self, item: re.Match[str], indent: int) -> None:
        self._leave_items(indent)
        gap = len(item["gap"] or " ")
        text_starts = indent + len(item["mark"]) + (gap if gap <= _CODE_INDENT else 1)
        outlines = (*self._outlines, *(above.outline for above in self._items))
        claimed = any(outline.claims_level is not None for outline in outlines)
        said = item["said"] or ""
        block = _Block(PassageKind.CLAIM if claimed else PassageKind.ITEM, [], text_starts)
        self.found.append(block)
        self._items.append(block)
        if _FENCE_IN_AN_ITEM.match(said):
            self._text = None
            text_at = item.start("said")
            self._read(" " * text_at + said, text_at)
        else:
            block.lines.append(said)
            self._text = block

    def _add_text(self, text: str, indent: int) -> None:
        if self._text is None:
            self._leave_items(indent)
            if self._items:
                self._text = self._items[-1]
            elif indent >= _CODE_INDENT:
                return
            else:
                self._text = _Block(PassageKind.PARAGRAPH, [])
                self.found.append(self._text)
        self._text.lines.append(text)

    def _goes_on(self, item: re.Match[str], indent: int) -> bool:
        """Whether what looks like an item only goes on with the open text: a wrapped line that
        begins with a year and a dot, or a lone mark."""
        if self._text is None or indent < self._text.indent:
            return False
        numbered = item["number"] is not None and int(item["number"]) != 1
        return numbered or item["said"] is None

    def _is_code(self, depth: int, line: str) -> bool:
        """Whether the line stands inside a fenced block of code, the closing fence included."""
        fence = self._fence
        if fence is None:
            return False
        if depth < fence.depth or (line.strip() and _indent(line) < fence.indent):
            self._fence = None  # what held the block has ended
            return False
        closing = _FENCE.match(line)
        if closing and not closing["info"].strip() and closing["fence"].startswith(fence.fence):
            self._fence = None
        return True

    def _out_of_block_quotes(self, line: str) -> tuple[int, str]:
        """How many block quotes the line stands in, and the line without their marks. A mark
        that stands inside an open item is left: it goes on with that item."""
        depth = 0
        while mark := _BLOCK_QUOTE.match(line):
            inside_item = self._items and _indent(line) >= self._items[-1].indent
            if depth >= self._depth and (self._fence or inside_item):
                break
            line = line[mark.end() :]
            depth += 1
        return depth, line

    def _container(self, indent: int) -> int:
        """Where the text starts of the innermost open item that a line at ``indent`` is in."""
        return max((item.indent for item in self._items if item.indent <= indent), default=0)

    def _leave_items(self, indent: int) -> None:
        while self._items and self._items[-1].indent > indent:
            self._items.pop()

    def _close_all(self, depth: int) -> None:
        self._items.clear()
        self._text = None
        self._outlines[depth + 1 :] = [_Outline() for _ in range(depth - self._depth)]


def _starts_a_block(line: str) -> bool:
    return any(pattern.match(line) for pattern in (_HEADING, _RULE, _FENCE, _TABLE_ROW, _ITEM))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))
