"""Quotations: what a page offers as a source's own words is in that source.

A quotation is looked for by one rule after another, each forgiving more of the layout and none
forgiving a word. No likeness is measured: words that are nearly the source's are not found.

The words must stand there whole. A figure or a word that the quotation cuts short is another
one ("10" of "10.5", "significant" of "non-significant"), so a place where the words begin or
end inside a longer word or figure is no place where they stand.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import NamedTuple
from unicodedata import category

from knotica.core.floors.change import Change, NotText, Snapshot, Text, citation_key
from knotica.core.floors.folding import fold, fold_dehyphenated
from knotica.core.floors.passages import ELLIPSIS, Quotation, parse_page
from knotica.core.floors.verdict import Finding, FloorResult, MatchRule, Outcome

__all__ = ["check"]

#: How far apart two pieces of a quotation may stand, in characters of the text as it is read.
_MOST_LEFT_OUT = 300

#: The rules that find words in one stretch, in the order they are tried.
_UNBROKEN = (MatchRule.EXACT, MatchRule.NORMALIZED, MatchRule.DEHYPHENATED)

_EDITORS_WORDS = re.compile(r"\[[^\[\]]*[^\W_][^\[\]]*\]")

_Bodies = Mapping[str, str]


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
    findings = [_judged(change, page, quotation) for page, quotation in judged]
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
    for page, body in _bodies(snapshot, snapshot.pages(topic)).items():
        for quotation in parse_page(body, topic, snapshot.source_paths).quotations:
            yield page, quotation


def _bodies(snapshot: Snapshot, paths: tuple[str, ...]) -> dict[str, str]:
    """The body of each of the files whose text can be had."""
    blobs = ((path, snapshot.read(path)) for path in paths)
    return {path: blob.body for path, blob in blobs if isinstance(blob, Text)}


# ---------------------------------------------------------------------------
# One quotation: found, in doubt or failed
# ---------------------------------------------------------------------------


def _judged(change: Change, page: str, quotation: Quotation) -> Finding:
    words, after = quotation.text, change.after
    cited = tuple(citation.path for citation in quotation.citations)
    bodies = _bodies(after, tuple(cite.path for cite in quotation.citations if cite.stored))
    if found := _found(words, bodies):
        return Finding(Outcome.PASSED, page, words, f"found in {_keys(found.path)}", found.rule)

    others = tuple(path for path in after.sources(change.topic) if path not in cited)
    elsewhere = _found(words, _bodies(after, others))
    doubts = [f"words found only in {_keys(elsewhere.path)}"] if elsewhere else []
    doubts += _other_doubts(change, quotation, bodies)
    if doubts:
        rule = elsewhere.rule if elsewhere else None
        return Finding(Outcome.DOUBTFUL, page, words, "; ".join(doubts), rule)
    return Finding(Outcome.FAILED, page, words, f"words not found in {_keys(*cited)}")


def _other_doubts(change: Change, quotation: Quotation, bodies: _Bodies) -> Iterator[str]:
    """What else the words may be than a false quotation, or why that cannot be told."""
    words = quotation.text
    if ours := _page_that_says(words, change.after, change.topic):
        yield f"the topic's own words, on {ours}"
    if any(_stand_in_order(words, body, math.inf) for body in bodies.values()):
        yield f"pieces more than {_MOST_LEFT_OUT} characters apart"
    if _EDITORS_WORDS.search(ELLIPSIS.sub(" ", fold(words))):
        yield "an editor's words in square brackets"
    for citation in quotation.citations:
        key = _keys(citation.path)
        if not citation.stored:
            yield f"{key} is not stored"
        elif isinstance(blob := change.after.read(citation.path), NotText):
            yield f"{key} cannot be read: {blob.reason}"


def _page_that_says(words: str, snapshot: Snapshot, topic: str) -> str | None:
    """The first page of the topic that holds the words outside its quotation marks."""
    for page, body in _bodies(snapshot, snapshot.pages(topic)).items():
        for passage in parse_page(body, topic, snapshot.source_paths).passages:
            if any(_stand(rule, words, passage.prose) for rule in _UNBROKEN):
                return page
    return None


def _keys(*source_paths: str) -> str:
    return ", ".join(citation_key(path) for path in source_paths)


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------


class _Match(NamedTuple):
    path: str
    rule: MatchRule


def _found(words: str, bodies: _Bodies) -> _Match | None:
    """The first rule that finds the words in any of the sources, and the source."""
    for rule in MatchRule:
        for path, body in bodies.items():
            if _stand(rule, words, body):
                return _Match(path, rule)
    return None


def _stand(rule: MatchRule, words: str, body: str) -> bool:
    if rule is MatchRule.ELIDED:
        return _stand_in_order(words, body, _MOST_LEFT_OUT)
    sought = _without_ends(rule, _read(rule, words).text)
    return bool(sought) and next(_places(sought, _read(rule, body)), None) is not None


def _stand_in_order(words: str, body: str, most_left_out: float) -> bool:
    """Whether the pieces of a quotation with an ellipsis stand in ``body`` in its order.

    Every piece is looked for in one reading of the body, so that their distance has a measure.
    A later rule forgives what an earlier one does, so pieces that need different rules are found
    together in the reading of the last one needed.
    """
    return any(_pieces_stand(rule, words, body, most_left_out) for rule in _UNBROKEN)


def _pieces_stand(rule: MatchRule, words: str, body: str, most_left_out: float) -> bool:
    # Read before it is parted: emphasis may open in one piece and close in another.
    parted = ELLIPSIS.split(_read(rule, words).text)
    if len(parted) == 1:
        return False
    pieces = [piece for piece in (_without_ends(rule, part) for part in parted) if piece]
    ends: list[int] = []
    for nth, piece in enumerate(pieces):
        # All the places a piece can stand are kept: a later one may be near enough to the next.
        ends = [
            start + len(piece)
            for start in _places(piece, _read(rule, body))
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

#: A long dash parts two words, a hyphen joins them, and the folding makes both a hyphen. So a
#: long dash is folded as this sign, which no text holds, and written as a hyphen afterwards.
_PARTED = "\ufdd0"
_LONG_DASHES = str.maketrans(dict.fromkeys("\u2014\u2015\u2e3a\u2e3b", _PARTED))


class _Reading(NamedTuple):
    """``text`` is what words are looked for in. ``parted`` is the same text, character for
    character, with its long dashes still told from its hyphens."""

    text: str
    parted: str


@lru_cache(maxsize=16384)
def _read(rule: MatchRule, text: str) -> _Reading:
    if rule is MatchRule.EXACT:
        return _Reading(text, text)
    if rule is MatchRule.DEHYPHENATED:
        joined = fold_dehyphenated(text)
        return _Reading(joined, joined)
    parted = fold(text.translate(_LONG_DASHES))
    return _Reading(parted.replace(_PARTED, "-"), parted)


# The point of ".5" and the sign of "-5" belong to the figure and stay.
_OPENING_PUNCTUATION = re.compile(r"(?:[\s;:!?'\"()\[\]{}\u2026]|[.,](?!\d)|-+(?=\s))+")
_CLOSING_PUNCTUATION = " \t\r\n.,;:!?'\"()[]{}\u2026-"


def _without_ends(rule: MatchRule, words: str) -> str:
    """The words without the punctuation at their ends, or without the space alone when they are
    sought as written."""
    if rule is MatchRule.EXACT:
        return words.strip()
    opening = _OPENING_PUNCTUATION.match(words)
    return words[opening.end() if opening else 0 :].rstrip(_CLOSING_PUNCTUATION)


def _places(words: str, reading: _Reading) -> Iterator[int]:
    """Where the words begin, at each place where they stand whole."""
    start = reading.text.find(words)
    while start >= 0:
        if not (
            _is_inside(reading.parted, start) or _is_inside(reading.parted, start + len(words))
        ):
            yield start
        start = reading.text.find(words, start + 1)


_HYPHENS = "-\u2010\u2011\u2012\u2013\u2212"
_HERE = "\ufdd1"
#: What stands around a place inside a word or a figure.
_INSIDE = re.compile(
    rf"\w{_HERE}\w"
    rf"|\w{_HERE}[{_HYPHENS}'\u2019]\w|\w[{_HYPHENS}'\u2019]{_HERE}\w"  # non-significant, can't
    rf"|\w{_HERE}[+#^]"  # C++, 5+, 10^2
    rf"|\d{_HERE}[.,:/]\d|\d[.,:/]{_HERE}\d"  # 3.5, 3,500, 10:30, 1/2
    rf"|\d{_HERE}\\?[%\u2030\u00b0\u00d7\u00b1<\u20ac\u00a3\u00a5]"  # 5%, 10<sup>2</sup>
    rf"|(?:(?<!-)[{_HYPHENS}]|[.+^<>~\u00b1\u2264\u2265\u2248$\u20ac\u00a3\u00a5]){_HERE}\d"  # -5
)
_EMPHASIS = "*_`"
_NEIGHBOURS = 8


def _is_inside(text: str, place: int) -> bool:
    """Whether ``place`` lies inside a word or a figure of ``text``, whatever emphasis or code
    marks stand there."""
    before = text[max(0, place - _NEIGHBOURS) : place].rstrip(_EMPHASIS)
    after = text[place : place + _NEIGHBOURS].lstrip(_EMPHASIS)
    around = "".join(map(_as_letter, f"{before[-2:]}{_HERE}{after[:2]}"))
    return _INSIDE.search(around) is not None


def _as_letter(char: str) -> str:
    """An accent written apart from its letter, or a sign of no width, as the part of a word it
    is."""
    return "a" if category(char) in ("Mn", "Mc", "Me", "Cf") else char
