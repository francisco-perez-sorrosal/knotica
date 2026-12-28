"""Quotations: what a page offers as a source's own words is in that source.

A quotation is looked for by one rule after another, each forgiving more of the layout and none
forgiving a word. No likeness is measured: words that are nearly the source's are not found.

The words must stand there whole. A figure or a word that the quotation cuts short is another
one ("10" of "10.5", "significant" of "non-significant"), so a place where the words begin or
end inside a longer word or figure is no place where they stand. That is judged on the text as
a page shows it, whichever rule finds the words.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cached_property, lru_cache
from itertools import accumulate
from typing import NamedTuple
from unicodedata import category, decomposition, name

from knotica.core.floors.change import Change, NotText, Snapshot, Text, citation_key
from knotica.core.floors.folding import fold, fold_dehyphenated
from knotica.core.floors.passages import ELLIPSIS, ParsedPage, Quotation, parse_page
from knotica.core.floors.verdict import Finding, FloorResult, MatchRule, Outcome

__all__ = ["check"]

#: How far apart two pieces of a quotation may stand, in characters of the text as it is read.
_MOST_LEFT_OUT = 300

#: The rules that find words in one stretch, in the order they are tried.
_UNBROKEN = (MatchRule.EXACT, MatchRule.NORMALIZED, MatchRule.DEHYPHENATED)

#: Words in square brackets, with the word before them and the word after them where there is one.
_BRACKETED = re.compile(
    r"(?P<before>\w*\s*)(?P<bracket>\[[^\[\]]*[^\W_][^\[\]]*\])(?=(?P<after>\s*\w*))"
)

_Bodies = Mapping[str, "_Written"]


def check(change: Change) -> FloorResult:
    """Judge the quotations of the topic that the change adds or alters."""
    unreadable = dict(_unreadable_pages(change))
    held = {
        (fold(quotation.text), citation.path)
        for _, quotation in _quotations(change.base, change.topic)
        for citation in quotation.citations
    }
    judged = [
        (page, quotation)
        for page, quotation in _quotations(change.after, change.topic)
        if page not in unreadable
        and not any((fold(quotation.text), cited.path) in held for cited in quotation.citations)
    ]
    doubts = [
        Finding(Outcome.DOUBTFUL, page, "the page", f"the page cannot be read: {why}")
        for page, why in unreadable.items()
    ]
    texts = _Texts(change)
    findings = [_judged(texts, page, quotation) for page, quotation in judged]
    return FloorResult(examined=len(judged), findings=(*doubts, *findings))


def _unreadable_pages(change: Change) -> Iterator[tuple[str, str]]:
    """Each changed page whose text one side cannot give, and why: what is new on it cannot be
    told."""
    pages = {*change.base.pages(change.topic), *change.after.pages(change.topic)}
    for path in change.touched_paths:
        if path in pages:
            for blob in (change.base.read(path), change.after.read(path)):
                if isinstance(blob, NotText):
                    yield path, blob.reason


def _quotations(snapshot: Snapshot, topic: str) -> Iterator[tuple[str, Quotation]]:
    for page, parsed in _parsed_pages(snapshot, topic):
        for quotation in parsed.quotations:
            yield page, quotation


def _parsed_pages(snapshot: Snapshot, topic: str) -> Iterator[tuple[str, ParsedPage]]:
    """Each page of the topic whose text can be had."""
    for page in snapshot.pages(topic):
        if isinstance(blob := snapshot.read(page), Text):
            yield page, parse_page(blob.body, topic, snapshot.source_paths)


class _Texts:
    """What the quotations of one change are looked for in, each text read once for them all.

    A false quotation is looked for in every text of the topic. A cache of a fixed size would
    lose each of them before it is asked for again, once the topic holds more than fits in it,
    and read the whole topic anew for every such quotation. So the texts are held here, and only
    while one change is judged: over a long history nothing is kept but what ``fold`` keeps.
    """

    def __init__(self, change: Change) -> None:
        self.change = change
        self._bodies: dict[str, _Written] = {}

    def bodies(self, paths: tuple[str, ...]) -> _Bodies:
        """The body of each of the sources whose text can be had."""
        for path in paths:
            if path not in self._bodies and isinstance(blob := self.change.after.read(path), Text):
                self._bodies[path] = _Written(blob.body)
        return {path: self._bodies[path] for path in paths if path in self._bodies}

    @cached_property
    def sources(self) -> _Bodies:
        """The topic's stored sources."""
        return self.bodies(self.change.after.sources(self.change.topic))

    @cached_property
    def prose(self) -> tuple[tuple[str, _Written], ...]:
        """The words outside quotation marks of each passage of the topic, after its page."""
        return tuple(
            (page, _Written(passage.prose))
            for page, parsed in _parsed_pages(self.change.after, self.change.topic)
            for passage in parsed.passages
        )


# ---------------------------------------------------------------------------
# One quotation: found, in doubt or failed
# ---------------------------------------------------------------------------


def _judged(texts: _Texts, page: str, quotation: Quotation) -> Finding:
    words = _Written(quotation.text)
    cited = tuple(citation.path for citation in quotation.citations)
    stored = _stored(quotation)
    if not stored:
        # Wherever else the words stand: one dead link would excuse any words at all.
        dead_links = "; ".join(f"{_keys(path)} is not stored" for path in cited)
        return Finding(Outcome.FAILED, page, words.text, dead_links)
    bodies = texts.bodies(stored)
    if found := _found(words, bodies):
        return Finding(
            Outcome.PASSED, page, words.text, f"found in {_keys(found.path)}", found.rule
        )

    others = {path: body for path, body in texts.sources.items() if path not in cited}
    elsewhere = _found(words, others)
    doubts = [f"words found only in {_keys(elsewhere.path)}"] if elsewhere else []
    doubts += _other_doubts(texts, quotation, words, bodies)
    if doubts:
        rule = elsewhere.rule if elsewhere else None
        return Finding(Outcome.DOUBTFUL, page, words.text, "; ".join(doubts), rule)
    return Finding(Outcome.FAILED, page, words.text, f"words not found in {_keys(*stored)}")


def _other_doubts(
    texts: _Texts, quotation: Quotation, words: _Written, bodies: _Bodies
) -> Iterator[str]:
    """What else the words may be than a false quotation, or why that cannot be told."""
    if ours := _page_that_says(words, texts.prose):
        yield f"the topic's own words, on {ours}"
    if any(
        _stand_in_order(words, as_read, math.inf)
        for body in bodies.values()
        for as_read in _as_read_for(words, body)
    ):
        yield f"pieces more than {_MOST_LEFT_OUT} characters apart"
    if _holds_an_editors_words(words.text, bodies):
        yield "an editor's words in square brackets"
    # A source that is not stored is no reason: the stored ones beside it decide.
    for path in _stored(quotation):
        if isinstance(blob := texts.change.after.read(path), NotText):
            yield f"{_keys(path)} cannot be read: {blob.reason}"


def _stored(quotation: Quotation) -> tuple[str, ...]:
    return tuple(citation.path for citation in quotation.citations if citation.stored)


def _holds_an_editors_words(words: str, bodies: _Bodies) -> bool:
    """Whether the quotation holds words in square brackets that no cited source has there.

    A source has them there when they stand beside one of the two words they stand beside in the
    quotation: the other one may be what the quotation altered."""
    sources = [fold(body.text) for body in bodies.values()]
    return any(
        not any(
            part["before"] + part["bracket"] in source or part["bracket"] + part["after"] in source
            for source in sources
        )
        for part in _BRACKETED.finditer(ELLIPSIS.sub(" ", fold(words)))
    )


def _page_that_says(words: _Written, prose: Iterable[tuple[str, _Written]]) -> str | None:
    """The first page that holds the words outside its quotation marks, in one passage."""
    saying = (page for page, said in prose if any(_stand(rule, words, said) for rule in _UNBROKEN))
    return next(saying, None)


def _keys(*source_paths: str) -> str:
    return ", ".join(citation_key(path) for path in source_paths)


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------


class _Match(NamedTuple):
    path: str
    rule: MatchRule


def _found(words: _Written, bodies: _Bodies) -> _Match | None:
    """The first rule that finds the words in any of the sources, and the source."""
    for rule in MatchRule:
        for path, body in bodies.items():
            if any(_stand(rule, words, as_read) for as_read in _as_read_for(words, body)):
                return _Match(path, rule)
    return None


def _as_read_for(words: _Written, body: _Written) -> Iterator[_Written]:
    """The body, and for words that show a mark of a block among them, copied with it or written
    as a dash or a sign, also the body with such marks as text."""
    yield body
    if words.shows_a_mark:
        yield body.with_marks_as_text


def _stand(rule: MatchRule, words: _Written, body: _Written) -> bool:
    if rule is MatchRule.ELIDED:
        return _stand_in_order(words, body, _MOST_LEFT_OUT)
    sought = _without_ends(rule, words.read(rule).text)
    return bool(sought) and next(_places(rule, sought, body), None) is not None


def _stand_in_order(words: _Written, body: _Written, most_left_out: float) -> bool:
    """Whether the pieces of a quotation with an ellipsis stand in ``body`` in its order.

    Every piece is looked for in one reading of the body, so that their distance has a measure.
    A later rule forgives what an earlier one does, so pieces that need different rules are found
    together in the reading of the last one needed. That one is tried first: which of them it was
    is not told, and a place in the text as written takes longest to judge.
    """
    return any(_pieces_stand(rule, words, body, most_left_out) for rule in reversed(_UNBROKEN))


def _pieces_stand(rule: MatchRule, words: _Written, body: _Written, most_left_out: float) -> bool:
    # Read before it is parted: emphasis may open in one piece and close in another.
    parted = ELLIPSIS.split(words.read(rule).text)
    if len(parted) == 1:
        return False
    pieces = [piece for piece in (_without_ends(rule, part) for part in parted) if piece]
    if not all(piece in body.read(rule).text for piece in pieces):
        return False
    # Whether a word is cut takes long to judge, so it is asked only where the pieces are in order.
    return all(
        _in_order(places, rule, pieces, body, most_left_out) for places in (_occurrences, _places)
    )


def _in_order(
    places: Callable[[MatchRule, str, _Written], Iterator[int]],
    rule: MatchRule,
    pieces: list[str],
    body: _Written,
    most_left_out: float,
) -> bool:
    ends: list[int] = []
    for nth, piece in enumerate(pieces):
        # All the places a piece can stand are kept: a later one may be near enough to the next.
        ends = [
            start + len(piece)
            for start in places(rule, piece, body)
            if nth == 0 or _follows(ends, start, most_left_out)
        ]
    return bool(ends)


def _follows(ends: list[int], start: int, most_left_out: float) -> bool:
    """Whether one of the sorted ``ends`` stands before ``start`` and near enough to it."""
    before = bisect_right(ends, start)
    return before > 0 and start - ends[before - 1] <= most_left_out


# ---------------------------------------------------------------------------
# A text as a rule reads it, and where words stand in it
# ---------------------------------------------------------------------------

#: The folding makes a hyphen of every dash, but a long dash parts two words where a hyphen joins
#: them, and a minus sign belongs to the figure after it even when it is set apart, where a hyphen
#: may open an item of a list. So each is folded as a sign that no text holds, and written as a
#: hyphen afterwards.
_PARTED, _MINUS = "\ufdd0", "\ufdd1"
_LONG_DASH = re.compile("[\u2014\u2015\u2e3a\u2e3b]")
#: The minus sign before a figure, and the dash of a range written with spaces ("3 - 5"): a hyphen
#: with a figure before it on its line opens no item.
_MINUS_OF_A_FIGURE = re.compile(
    r"\u2212(?=\s*[^\w\s]*\d)|(?<=\d[ \t\u00a0])[-\u2010-\u2013](?=\s+[^\w\s]*\d)"
)
#: Where a line's end broke a word, which a line may do after a hyphen, a dash or a slash that
#: stands against what is before it. The sign is the word's own, so the space alone is dropped.
_BROKEN_AFTER_ITS_SIGN = re.compile(rf"(?<=[^\s-])(-+|[{_PARTED}{_MINUS}]|(?<=\d)/(?= \d)) (?=\S)")
#: What is left out between two words that stay two: a long dash, and the space after a slash,
#: which may break a word and may as well end the name of a folder.
_LEFT_OUT_BETWEEN_WORDS = re.compile(rf"(?<=[^\W\d_]){_PARTED}(?=[^\W\d_])|(?<=[^\s-]/) (?=\S)")


class _Reading(NamedTuple):
    """``text`` is what words are looked for in. ``told`` is the same text, character for
    character, with its long dashes and minus signs still told from its hyphens. ``parted`` holds
    the places where something was left out between two words, so that neither is cut there."""

    text: str
    told: str
    parted: frozenset[int] = frozenset()


#: What the folding drops at the start of a line, and keeps as text anywhere else.
_MARK_AMONG_WORDS = re.compile(r"(?<!\S)(?:[-*+]|#{1,6})(?!\S)|\|")
_BEFORE_A_MARK_THAT_OPENS_A_LINE = re.compile(r"^[ \t>]*+(?=[-*+#|:])", re.MULTILINE)
#: A character of no width, which the folding drops: a mark behind it opens no line.
_NO_WIDTH = "\u2060"


class _Written:
    """A text, and what each rule reads in it, made when it is first asked for."""

    def __init__(self, text: str) -> None:
        self.text = text
        self._readings: dict[MatchRule, _Reading] = {}

    def read(self, rule: MatchRule) -> _Reading:
        if rule not in self._readings:
            self._readings[rule] = _read(rule, self.text)
        return self._readings[rule]

    @cached_property
    def shows_a_mark(self) -> bool:
        return _MARK_AMONG_WORDS.search(self.text) is not None

    @cached_property
    def with_marks_as_text(self) -> _Written:
        """The text as it reads when no mark that opens a line is dropped."""
        return _Written(_BEFORE_A_MARK_THAT_OPENS_A_LINE.sub(rf"\g<0>{_NO_WIDTH}", self.text))


def _read(rule: MatchRule, text: str) -> _Reading:
    if rule is MatchRule.EXACT:
        return _Reading(text, text)
    signed = _with_signs(text)
    if rule is MatchRule.NORMALIZED:
        told = fold(signed)
        return _Reading(_with_hyphens(told), told)
    joined = _BROKEN_AFTER_ITS_SIGN.sub(r"\1", fold_dehyphenated(signed))
    stretches = _LEFT_OUT_BETWEEN_WORDS.split(joined)
    told = "".join(stretches)
    ends = accumulate(map(len, stretches[:-1]))
    return _Reading(_with_hyphens(told), told, frozenset(ends))


def _with_signs(text: str) -> str:
    return _LONG_DASH.sub(_PARTED, _MINUS_OF_A_FIGURE.sub(_MINUS, text))


def _with_hyphens(told: str) -> str:
    return told.replace(_PARTED, "-").replace(_MINUS, "-")


# The point of ".5" and the sign of "-5" or "- 5" belong to the figure and stay.
_OPENING_PUNCTUATION = re.compile(
    r"(?:[\s;:!?'\"()\[\]{}\u2026]|[.,](?!\d)|-+(?=\s)(?!\s+[^\w\s]*\d))+"
)
_CLOSING_PUNCTUATION = " \t\r\n.,;:!?'\"()[]{}\u2026-"


def _without_ends(rule: MatchRule, words: str) -> str:
    """The words without the punctuation at their ends, or without the space alone when they are
    sought as written."""
    if rule is MatchRule.EXACT:
        return words.strip()
    opening = _OPENING_PUNCTUATION.match(words)
    return words[opening.end() if opening else 0 :].rstrip(_CLOSING_PUNCTUATION)


def _places(rule: MatchRule, words: str, body: _Written) -> Iterator[int]:
    """Where the words begin in the body as the rule reads it, at each place where they stand
    whole."""
    reading = body.read(rule)
    for start in _occurrences(rule, words, body):
        end = start + len(words)
        before, found, after = _surroundings(rule, reading.told, start, end)
        cut_at_start = start not in reading.parted and _is_cut(before, found)
        cut_at_end = end not in reading.parted and _is_cut(found, after)
        if not (cut_at_start or cut_at_end):
            yield start


def _occurrences(rule: MatchRule, words: str, body: _Written) -> Iterator[int]:
    """Where the words begin in the body as the rule reads it, cut short or not."""
    text = body.read(rule).text
    start = text.find(words)
    while start >= 0:
        yield start
        start = text.find(words, start + 1)


# ---------------------------------------------------------------------------
# Whether a word or a figure is cut
# ---------------------------------------------------------------------------

#: Marks a place in a text. Like the signs above, no text holds it.
_HERE = "\ufdd2"
#: How much of a page around the words is read for the marks that a page does not show.
_MARKUP_NEARBY = 1000
_EMPHASIS = "*_`"
#: The marks of HTML that change how letters look and part no words.
_STYLE = re.compile(r"</?(?:b|em|i|mark|s|small|span|strong|u)\b[^<>]*>", re.IGNORECASE)
_NEIGHBOURS = 8


def _surroundings(rule: MatchRule, text: str, start: int, end: int) -> tuple[str, str, str]:
    """What stands before the words, the words and what stands after them, as a page shows it."""
    before = text[max(0, start - _MARKUP_NEARBY) : start]
    after = text[end : end + _MARKUP_NEARBY]
    if rule is MatchRule.EXACT:
        marked = f"{before}{_HERE}{text[start:end]}{_HERE}{after}"
        shown = fold(_with_signs(marked)).split(_HERE)
        if len(shown) == 3:  # fewer when the words stand in a link's address, which is not shown
            return shown[0], shown[1], shown[2]
    return before, text[start:end], after


#: What stands around a place inside a word or a figure, each character written as its ``_kind``.
_CUT = re.compile(
    rf"[a9]{_HERE}[a9]"
    rf"|[a9]{_HERE}['/][a9]|[a9)\]}}]['/]{_HERE}[a9]"  # can't, and/or, mg/kg, 1/2
    # 1/2 over the end of a line; after a word, a slash and a space may end a folder's name
    rf"|9{_HERE}/ 9|9/(?:{_HERE} | {_HERE})9"
    rf"|[)\]}}]{_HERE}-?[a9]|{_HERE}[)\]}}][a9]"  # (un)supervised
    # non-significant, (non)-linear, 3-5, $3-$5, 5%-10%, also over the end of a line
    rf"|[a9]{_HERE}[-{_MINUS}] ?[<=+$]*[a9]"
    rf"|[a9)\]}}][-{_MINUS}](?:{_HERE} ?| {_HERE})[<=+$]*[a9]"
    rf"|%{_HERE}[-{_MINUS}] ?[<=+$]*\.?9|%[-{_MINUS}](?:{_HERE} ?| {_HERE})[<=+$]*\.?9"
    rf"|[a9]{_HERE}[+#^]"  # C++, 5+, 10^2
    rf"|9{_HERE}[.,:]9|9[.,:]{_HERE}9"  # 3.5, 3,500, 10:30
    rf"|(?<!9)9{{1,3}}(?:{_HERE} | {_HERE})999(?!9)"  # 3 500
    rf"|9{_HERE}(?: ?%|[<=$])"  # 5%, 5 %, 10<sup>2</sup>
    rf"|(?:(?<!-)-|{_MINUS} ?|[.+^<=$]){_HERE}[-{_MINUS}]?[<=+$]*\.?9"  # -5, <5, -$5
    # < 5, >= 5; at the very start of a text the sign is the mark of a block quote
    rf"|(?<=.)<=? {_HERE}[-{_MINUS}]?\$?\.?9"
    rf"|9 ?{_HERE} ?{_MINUS} [<=+$]*\.?9"  # 3 - 5; its other end is a minus sign, above
    rf"|[9%]--(?:{_HERE} ?| {_HERE})\$?\.?9|[9%]{_HERE}-- ?\$?\.?9"  # 3--5
)


def _is_cut(before: str, after: str) -> bool:
    """Whether a word or a figure goes on from ``before`` to ``after``, whatever marks of
    emphasis, code or style stand between them."""
    before, after = _STYLE.sub("", before), _STYLE.sub("", after)
    before = before[-_NEIGHBOURS:].replace("\\", "").rstrip(_EMPHASIS)
    after = after[:_NEIGHBOURS].replace("\\", "").lstrip(_EMPHASIS)
    return _CUT.search(_kinds(before) + _HERE + _kinds(after)) is not None


def _kinds(text: str) -> str:
    return "".join(map(_kind, text))


@lru_cache(maxsize=4096)
def _kind(char: str) -> str:
    """The sign that stands in ``_CUT`` for every character of a kind: ``a`` for a part of a word,
    ``9`` for a figure, ``$`` for a currency, ``<`` for a sign of mathematics, ``=`` for one that
    leaves the figure after it as it is when it is set apart, ``%`` for one that follows its
    figure, ``/`` for one that joins two units. Any other character is its own."""
    if char in "+^|":  # the last parts the cells of a table
        return char
    if char in "/\u00b7\u2044\u2215\u22c5":
        return "/"
    if char in "%\u2030\u2031\u2032\u2033\uff05":
        return "%"
    kind = category(char)
    if kind == "So":
        return "%"
    # A sign of no width or an accent written apart, and a raised or lowered figure or sign.
    if kind in ("Cf", "Mn", "Mc", "Me") or decomposition(char).startswith(("<super>", "<sub>")):
        return "a"
    if kind.startswith("N"):
        return "9"
    if kind.startswith("L") or kind == "Pc":
        return "a"
    if kind == "Sm":
        return "=" if char == "=" or "ARROW" in name(char) else "<"
    return "$" if kind == "Sc" else char
