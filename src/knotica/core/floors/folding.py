"""When two texts read the same: the one folding, applied alike to both.

It drops layout (white space, letter case, typography, Markdown's marks) and nothing that could
carry meaning: digits, signs, accents, raised figures and fractions stay as they are written.
So the whole text is never put in a compatibility form, which would turn a power into plain
digits; only letters joined into one character are written out.

A quotation is folded apart from the page it was cut from, and must still read as its source's
passage does. Each rule therefore looks no further than one block of the page: a paragraph, a
table, a block of code.
"""

from __future__ import annotations

import re
from functools import lru_cache
from itertools import pairwise
from unicodedata import category, normalize

__all__ = ["MARKDOWN_LINK", "SHOWN_TEXT", "WIKILINK", "fold", "fold_dehyphenated"]

#: The text a link shows, as a pattern. It may hold brackets in pairs, one pair inside another.
SHOWN_TEXT = r"(?P<shown>(?:[^\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*+\])*+)"

#: ``[shown](target "title")`` and ``[[target|shown]]``, either as an embed too.
MARKDOWN_LINK = re.compile(
    rf"!?\[{SHOWN_TEXT}\]"
    r"\(\s*(?P<target><[^<>\n]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
WIKILINK = re.compile(rf"!?\[\[(?P<target>[^\[\]|]+)(?:\|{SHOWN_TEXT})?\]\]")

_NO_WIDTH = (
    "\u00ad\u034f\u061c\u180e\u200b\u200c\u200d\u200e\u200f\u2060\u2061\u2062\u2063\u2064\ufeff"
)
#: A soft hyphen shows only where it breaks a word, and there it is the hyphen of a line break.
_SOFT_HYPHEN_THAT_SHOWS = re.compile(r"\u00ad(?=[ \t]*[\r\n])")
# The minus sign is Unicode's dash as well: a source's typographic minus is typed as a hyphen.
_DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d"
_TYPOGRAPHY = str.maketrans(
    dict.fromkeys(_NO_WIDTH)
    | dict.fromkeys("\u201c\u201d\u201e\u201f\u00ab\u00bb\uff02", '"')
    | dict.fromkeys("\u2018\u2019\u201a\u201b\u2039\u203a\u02bc\uff07", "'")
    | dict.fromkeys(_DASHES, "-")
)
_JOINED_LETTERS = re.compile("[\ufb00-\ufb06\ufb13-\ufb17\u0132\u0133]")

# Not at the start of the text: a quotation that opens with ">" opens with a sign.
_BLOCK_QUOTE_MARK = re.compile(r"(?<=\n)[ \t]*(?:>[ \t]?)+")

_SAME_PARAGRAPH = r"(?!\n[ \t]*\n)"
# A star between two letters or digits, or beside a space, is a sign; an underscore inside a
# word is part of a name.
_STARRED = re.compile(
    rf"(?<![^\W_])(?<!\*)(\*{{1,3}})(?=[^\s*])((?:{_SAME_PARAGRAPH}[^*])+)(?<!\s)\1(?![*\d])"
)
_UNDERSCORED = re.compile(
    rf"(?<![^\W_])(?<!_)(_{{1,3}})(?=[^\s_])"
    rf"((?:{_SAME_PARAGRAPH}(?:[^_]|(?<=[^\W_])_(?=[^\W_])))+)(?<!\s)\1(?!\w)"
)
#: Strong emphasis whose other half was left outside the quotation.
_HALF_OF_A_PAIR = re.compile(
    r"(?<![^\W_])(?<!\*)\*{2,3}(?=[^\s*])|(?<=[^\s*])\*{2,3}(?!\*)(?![^\W_])"
)
_LEVELS_OF_EMPHASIS = 3

# A line of a table holds a pipe, and is no item and no heading. A table is one by the row of
# rules below its first line.
_ROW = r"(?![ \t>]*(?:[-*+]|#{1,6})[ \t])(?=[^\n]*\|)[^\n]*(?:\n|\Z)"
_LINE_ENDS = r"\r?(?:\n|\Z)"
_ROW_OF_RULES = (
    rf"(?=[^\n]*\|)[ \t>]*+\|?(?:[ \t]*+:?-++:?[ \t]*+(?:\||(?={_LINE_ENDS})))++[ \t]*+{_LINE_ENDS}"
)
#: What is a mark at the start of a line, behind the marks of a block quote: the bullet of an item,
#: the hashes of a heading and the pipes of a table. A block of code or a formula holds none.
_OPENS_A_BLOCK = re.compile(
    r"^(?P<lead>[ \t>]*+)(?:"
    r"(?P<verbatim>(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*"
    r"(?P<fence>`{3,}|~{3,}|\$\$)(?s:.*?)(?:(?P=fence)|\Z))"
    rf"|(?P<head>{_ROW}){_ROW_OF_RULES}(?P<rows>(?:{_ROW})*)"
    r"|(?P<bullet>[-*+])(?P<item>[ \t][^\n]*)"
    r"|(?<![ \t]{4})(?<!\t)#{1,6}(?P<title>[ \t][^\n]*)"
    r")",
    re.MULTILINE,
)
_CLOSING_HASHES = re.compile(r"(?<![ \t])[ \t]+#+(?=\s*\Z)")
#: A pipe that parts two cells: not one that is escaped, nor the one inside a link to a page.
_CELL = re.compile(r"(?:\[\[[^\[\]\n]*\]\]|\\.|[^|\n])+")
# A letter, and no fraction and no raised or lowered character, which Python counts as letters too.
_LETTER = r"[^\W\d_\u00b2\u00b3\u00b9\u00bc-\u00be\u1d2c-\u1d6a\u2070-\u209c\u2150-\u218b]"
#: What a bullet may be the sign of: a figure, or a term of a formula, which begins with a command
#: or with a letter that stands alone (not the article, the pronoun or the first of "k-means").
_MAY_HAVE_A_SIGN = re.compile(
    rf"[\W_]*(?:\\{_LETTER}|(?!{_LETTER})[^\W_]"
    rf"|(?![aAI](?:[ \t]+{_LETTER}{{2}}|['\u2019])){_LETTER}(?!-?{_LETTER}{{2}}|{_LETTER}))"
)
_NEARBY = 80
_EMPHASIS = " \t\r\n*_`"
_PARTING = ".,;:!?)]}'\"\u2019\u201d\u00bb\u2026"
_OPENING = "([{'\"\u2018\u201c\u00ab"

_HYPHEN = re.compile(r"(?<=(\w))- ?(?=(\w))")


@lru_cache(maxsize=8192)
def fold(text: str) -> str:
    """``text`` as it reads: two texts read the same exactly when their foldings are equal."""
    hyphenated = _SOFT_HYPHEN_THAT_SHOWS.sub("-", text)
    # Before every dash becomes a hyphen: only a hyphen that is typed as one opens an item.
    in_one = _OPENS_A_BLOCK.sub(_without_its_mark, hyphenated)
    plain = normalize("NFC", in_one.translate(_TYPOGRAPHY))
    written_out = _JOINED_LETTERS.sub(lambda joined: normalize("NFKC", joined[0]), plain)
    # Lower case, not case folding, which would also make one word of "Maße" and "Masse".
    return " ".join(_without_markdown(written_out).lower().split())


def fold_dehyphenated(text: str) -> str:
    """``fold``, with each hyphen between two letters left out, and the space after it.

    Rejoins a word that one text breaks at the end of a line."""
    return _HYPHEN.sub(
        lambda hyphen: "" if hyphen[1].isalpha() and hyphen[2].isalpha() else hyphen[0], fold(text)
    )


def _without_its_mark(block: re.Match[str]) -> str:
    """The block without the marks that open it, except where one of them may be a sign or alone
    keeps two figures, or the halves of a word, apart."""
    before = block.string[max(0, block.start() - _NEARBY) : block.start()]
    if block["verbatim"]:
        return block[0]
    if block["head"]:
        after = block.string[block.end() : block.end() + _NEARBY]
        return block["lead"] + _in_one_row(before, block["head"] + block["rows"], after)
    said = block["item"] or _CLOSING_HASHES.sub("", block["title"])
    is_kept = (
        # A quotation may open with a sign, as with ">".
        block.start() == 0
        or not any(char.isalnum() for char in said)
        or (block["bullet"] and _MAY_HAVE_A_SIGN.match(said))
        or _would_join(before, said)
    )
    return block[0] if is_kept else block["lead"] + said


def _in_one_row(before: str, rows: str, after: str) -> str:
    """The cells of a table one after the other, a pipe left only between two that would join."""
    lines = (line.lstrip(" \t>") for line in rows.splitlines())
    cells = [cell.strip() for line in lines for cell in _CELL.findall(line) if cell.strip()]
    pipes = ["| " if _would_join(*two) else "" for two in pairwise([before, *cells, after])]
    return "".join(f" {pipe}{cell}" for pipe, cell in zip(pipes, [*cells, ""], strict=True)) + "\n"


def _would_join(left: str, right: str) -> bool:
    """Whether the end of ``left`` and the start of ``right``, with only a space between them, may
    read as one figure, range or word."""
    left = left.rstrip(f"{_EMPHASIS}|")
    first = right.lstrip(f"{_EMPHASIS}{_OPENING}|#")[:1]
    if not left or not first:
        return False
    if not first.isalpha():
        return not left[-1].isalpha() and left[-1] not in _PARTING
    # A word goes on after a dash that stands against its beginning, a formula after a sign of
    # mathematics that stands apart.
    stands_apart = left[-2:-1].isspace()
    if left[-1] in _DASHES:
        return len(left) > 1 and not stands_apart
    return stands_apart and category(left[-1]) == "Sm"


def _without_markdown(text: str) -> str:
    text = MARKDOWN_LINK.sub(lambda link: link["shown"], text)
    text = WIKILINK.sub(lambda link: link["shown"] or link["target"].rstrip("\\"), text)
    text = _BLOCK_QUOTE_MARK.sub("", text).replace("`", "")
    for _ in range(_LEVELS_OF_EMPHASIS):
        text = _UNDERSCORED.sub(r"\2", _STARRED.sub(r"\2", text))
    return _HALF_OF_A_PAIR.sub("", text)
