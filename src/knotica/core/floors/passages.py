"""The one parser the floors share: a page's body to passages, claims, quotations and citations.

It reads the Markdown the vaults are written in, in two passes. ``_Blocks`` cuts the body into
passages line by line: an item with the lines that continue it, a paragraph, a heading, a row of
a table. What a page never shows is left out there: a comment, the id of a block, the address a
reference link is given. Then each passage is read alone for what it cites and quotes, with its
code blanked first, so that nothing inside code ever counts.

Marks are looked for in a copy of the passage where what must not count is blanked to the same
length. The offsets found there cut the passage itself, so a quotation keeps its words as they
are written.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import PurePosixPath
from typing import NamedTuple
from urllib.parse import unquote

from knotica.core.floors.change import citation_key
from knotica.core.floors.folding import MARKDOWN_LINK, SHOWN_TEXT, WIKILINK, fold
from knotica.core.vault_layout import SOURCES_DIR

__all__ = [
    "ELLIPSIS",
    "Citation",
    "ParsedPage",
    "Passage",
    "PassageKind",
    "Quotation",
    "comment_spans",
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
    """A source a passage points at. One that is not ``stored`` can only come from a link, and
    its ``path`` is then the one the page names, whatever kind of file or folder that is."""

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
    blocks, addresses = _blocks(body)
    stored = _Stored(source_paths, _paths_by_key(topic, source_paths))
    return ParsedPage(tuple(_read_passage(kind, text, addresses, stored) for kind, text in blocks))


@lru_cache(maxsize=64)
def _paths_by_key(topic: str, source_paths: frozenset[str]) -> dict[str, str]:
    folder = PurePosixPath(SOURCES_DIR, topic)
    return {citation_key(p): p for p in source_paths if PurePosixPath(p).parent == folder}


class _Stored(NamedTuple):
    """The vault's stored sources, and those of the page's topic by their keys."""

    paths: frozenset[str]
    paths_by_key: Mapping[str, str]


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
_ANCHOR = re.compile(
    r"<a\b[^<>]*?\shref\s*=\s*(?P<target>\"[^\"]*\"|'[^']*'|[^\s\"'<>]+)[^<>]*>(?P<shown>.*?)</a\s*>",
    re.DOTALL | re.IGNORECASE,
)
#: ``[shown][label]``, ``[label][]`` or ``[label]``: a link where the page gives the label an address.
_REFERENCE = re.compile(rf"!?\[{SHOWN_TEXT}\](?:\[(?P<label>[^\[\]]*)\])?")
# A key ends where a possessive, a comma or a closing dot begins, and holds single joiners.
_WORD = re.compile(r"[^\W_]+(?:[-_.+][^\W_]+)*")


@dataclass(frozen=True)
class _Link:
    span: _Span
    shown: _Span | None
    source_path: str | None  # the stored source it opens, or what else it names among them


def _read_passage(
    kind: PassageKind, text: str, addresses: Mapping[str, str], stored: _Stored
) -> Passage:
    readable = _CODE_SPAN.sub(_blanked, text)
    links = _links(text, readable, addresses, stored.paths)
    # The text a source link shows is that source's alone, so the rest is read without it.
    rest = _blank_spans(readable, _spans_apart_from_the_rest(links))

    named = [(link.span[0], link.source_path) for link in links if link.source_path] + [
        (word.start(), stored.paths_by_key[word[0]])
        for word in _WORD.finditer(_ADDRESS.sub(_blanked, rest))
        if word[0] in stored.paths_by_key
    ]
    citations = _citations((path for _, path in sorted(named)), stored.paths)

    offered = [(span, citations) for span in _quoted_spans(rest)]
    for link in links:
        if link.source_path and link.shown:
            start, end = link.shown
            own = _citations([link.source_path], stored.paths)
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


def _links(
    text: str, readable: str, addresses: Mapping[str, str], source_paths: frozenset[str]
) -> list[_Link]:
    """Every link of a passage. A web link's shown text may hold brackets, so it goes first; what
    is still in brackets after the others may be a reference."""
    links: list[_Link] = []
    for pattern, source_of in (
        (MARKDOWN_LINK, _source_linked),
        (WIKILINK, _source_in_wiki_link),
        (_ANCHOR, _source_linked),
    ):
        for link in pattern.finditer(readable):
            shown = link.span("shown") if link["shown"] is not None else None
            links.append(_Link(link.span(), shown, source_of(link["target"], source_paths)))
        readable = pattern.sub(_blanked, readable)
    for link in _REFERENCE.finditer(readable):
        label = text[slice(*link.span("label" if link["label"] else "shown"))]
        if address := addresses.get(_as_label(label)):
            source = _source_linked(address, source_paths)
            links.append(_Link(link.span(), link.span("shown"), source))
    return links


def _as_label(written: str) -> str:
    return " ".join(written.casefold().split())


def _source_linked(address: str, source_paths: frozenset[str]) -> str | None:
    """The source a web link's address names, from the page's folder or the vault's root."""
    address = address.strip("<>\"'")
    return None if _SCHEME.match(address) else _source_named(unquote(address), source_paths)


def _source_in_wiki_link(target: str, source_paths: frozenset[str]) -> str | None:
    named = _source_named(target, source_paths)
    if named is None or named.count("/") < 2 or "." in PurePosixPath(named).name:
        return named
    return f"{named}.md"  # a wiki link leaves out the suffix of the page it opens


def _source_named(target: str, source_paths: frozenset[str]) -> str | None:
    """The stored source that ``target`` names, or else the path below the sources folder as it
    is named there; ``None`` for any other page. The folder counts whatever its capitals, as a
    file system that takes no account of them opens it."""
    path = target.partition("#")[0].strip().rstrip("\\")
    parts = [part for part in path.split("/") if part not in ("", ".", "..")]
    if len(parts) < 2 or parts[0].lower() != SOURCES_DIR:
        return None
    source = "/".join((SOURCES_DIR, *parts[1:])).removesuffix(".md") + ".md"
    return source if source in source_paths else "/".join(parts)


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
_ADDRESS_OF_A_REFERENCE = re.compile(
    r"\s*\[(?!\^)(?P<label>(?=\s*[^\[\]\s])[^\[\]]++)\]:\s*(?P<address><[^<>]*>|[^\s<]\S*)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?\s*$"  # not "[^1]: ...", which is a footnote
)
_BLOCK_ID = re.compile(r"(?:\A|\s)\^[A-Za-z0-9-]+\s*\Z")
_CODE_SPAN_OR_COMMENT = re.compile(rf"{_CODE_SPAN.pattern}|(?P<comment><!--|%%)")
_COMMENT_ENDS = {"<!--": "-->", "%%": "%%"}
_BYTE_ORDER_MARK = "\ufeff"
_CODE_INDENT = 4


@dataclass
class _Outline:
    """The headings of a page, or of one block quote or item: a heading inside either is part of
    it and opens or ends nothing outside. ``claims_level`` is the level of the "Key claims"
    heading being read under."""

    claims_level: int | None = None

    def head(self, level: int, title: str) -> None:
        if self.claims_level is None or level <= self.claims_level:
            title = fold(_BLOCK_ID.sub("", title))
            self.claims_level = level if title == _CLAIMS_HEADING else None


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


class _Shown(NamedTuple):
    """The passages of a body, each with its text, and the addresses it gives its references."""

    blocks: tuple[tuple[PassageKind, str], ...]
    addresses: Mapping[str, str]


@lru_cache(maxsize=8192)
def _blocks(body: str) -> _Shown:
    """What a body holds. It is read once whatever sources are stored."""
    reader = _Blocks()
    reader.read(body)
    texts = ((block.kind, "\n".join(block.lines).strip()) for block in reader.found)
    shown = ((kind, _BLOCK_ID.sub("", text)) for kind, text in texts)
    return _Shown(tuple((kind, text) for kind, text in shown if text), reader.addresses)


@dataclass
class _Blocks:
    """Reads a body line by line. Where Markdown lets a line belong to two blocks, it goes where
    a page shows it."""

    found: list[_Block] = field(default_factory=list)
    addresses: dict[str, str] = field(default_factory=dict)  # of the references, by label
    _items: list[_Block] = field(default_factory=list)  # the open items, outermost first
    _text: _Block | None = None  # what a next line of plain text goes on with
    # The page's outline, then that of each block quote the open blocks stand in.
    _outlines: list[_Outline] = field(default_factory=lambda: [_Outline()])
    _fence: _OpenFence | None = None

    @property
    def _depth(self) -> int:
        """How many block quotes the open blocks stand in."""
        return len(self._outlines) - 1

    def read(self, body: str) -> None:
        lines = deque(_LINE_END.split(body.removeprefix(_BYTE_ORDER_MARK)))
        while lines:
            self.feed(lines.popleft(), lines)

    def feed(self, line: str, following: deque[str]) -> None:
        """Read a line, and with it the ``following`` ones that a comment it opens runs over."""
        line = _LEADING.sub(lambda lead: lead[0].expandtabs(_CODE_INDENT), line, count=1)
        depth, line = self._out_of_block_quotes(line)
        if self._is_code(depth, line):
            return
        if line.strip():
            line = self._without_comments(line, depth, following)
            if not line.strip():
                return
        else:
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
            if not self._items and indent >= _CODE_INDENT:
                return
            if given := _ADDRESS_OF_A_REFERENCE.match(text):
                self.addresses.setdefault(_as_label(given["label"]), given["address"])
                return
            if self._items:
                self._text = self._items[-1]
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

    def _without_comments(self, line: str, depth: int, following: deque[str]) -> str:
        """The line as a page shows it, up to its end or that of the last comment it opens."""
        is_indented_code = (
            self._text is None and _indent(line) - self._container(_indent(line)) >= _CODE_INDENT
        )
        if is_indented_code or _FENCE_IN_AN_ITEM.match(line.lstrip()):
            return line
        read_to = 0
        while mark := _CODE_SPAN_OR_COMMENT.search(line, read_to):
            read_to = mark.end()
            if mark["comment"]:
                before = line[: mark.start()]
                rest = self._after_comment(mark, depth, following)
                if rest is not None:
                    line, read_to = before + rest, len(before)
        return line

    def _after_comment(self, mark: re.Match[str], depth: int, following: deque[str]) -> str | None:
        """What stands after the comment on the line it ends on; ``None`` when it never ends.

        One that opens a line runs over any block. One that opens within a line is part of that
        line's passage and must end there: two stray marks hide nothing that stands between them.
        """
        ends = _COMMENT_ENDS[mark["comment"]]
        _, end, rest = mark.string[mark.start() + 2 :].partition(ends)  # "<!-->" is a whole one
        if end:
            return rest
        if not any(ends in raw for raw in following):
            return None
        opens_the_line = not mark.string[: mark.start()].strip()
        over_a_blank_line = False
        for taken, raw in enumerate(following, start=1):
            inside, text = self._out_of_block_quotes(raw)
            is_blank = not text.strip()
            starts_another = is_blank or (_starts_a_block(text) and not _FENCE.match(text))
            if inside < depth or (starts_another and not opens_the_line):
                return None
            _, end, rest = text.partition(ends)
            if end:
                for _ in range(taken):
                    following.popleft()
                if over_a_blank_line:
                    self._text = None
                return rest
            over_a_blank_line = over_a_blank_line or is_blank
        return None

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


def comment_spans(body: str) -> tuple[_Span, ...]:
    """The start and end in ``body`` of each comment a page does not show, its marks included,
    in order."""
    below = [len(body) - end.start() for end in _LINE_END.finditer(body)] + [0]
    finder = _CommentFinder(below=below)
    finder.read(body)
    return tuple((len(body) - opens, len(body) - ends) for opens, ends in finder.comments)


@dataclass
class _CommentFinder(_Blocks):
    """The parser, noting each comment it takes out of a body: what is a comment is decided in
    one place.

    A place is told by how many characters stand from it to the end of the body: the parser may
    strip the start of a line it holds, never its end.
    """

    below: list[int] = field(default_factory=list)  # characters below each line's text
    comments: list[tuple[int, int]] = field(default_factory=list)

    def _after_comment(self, mark: re.Match[str], depth: int, following: deque[str]) -> str | None:
        opens = self._below_the_line_before(following) + len(mark.string) - mark.start()
        rest = super()._after_comment(mark, depth, following)
        if rest is not None:  # the parser has now taken the lines the comment ran over
            self.comments.append((opens, self._below_the_line_before(following) + len(rest)))
        return rest

    def _below_the_line_before(self, following: deque[str]) -> int:
        return self.below[-1 - len(following)]


def _starts_a_block(line: str) -> bool:
    return any(pattern.match(line) for pattern in (_HEADING, _RULE, _FENCE, _TABLE_ROW, _ITEM))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))
