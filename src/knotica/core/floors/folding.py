"""When two texts read the same: the one folding, applied alike to both.

It drops layout (white space, letter case, typography, Markdown's marks) and nothing that could
carry meaning: digits, signs, accents, raised figures and fractions stay as they are written.
So the whole text is never put in a compatibility form, which would turn a power into plain
digits; only letters joined into one character are written out.

A quotation is folded apart from the page it was cut from, and must still read as its source's
passage does. Each rule therefore looks no further than one paragraph.
"""

from __future__ import annotations

import re
from functools import lru_cache
from unicodedata import normalize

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
_TYPOGRAPHY = str.maketrans(
    dict.fromkeys(_NO_WIDTH)
    | dict.fromkeys("\u201c\u201d\u201e\u201f\u00ab\u00bb\uff02", '"')
    | dict.fromkeys("\u2018\u2019\u201a\u201b\u2039\u203a\u02bc\uff07", "'")
    # The minus sign is Unicode's dash as well: a source's typographic minus is typed as a hyphen.
    | dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d", "-")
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

_HYPHEN = re.compile(r"(?<=(\w))- ?(?=(\w))")


@lru_cache(maxsize=8192)
def fold(text: str) -> str:
    """``text`` as it reads: two texts read the same exactly when their foldings are equal."""
    hyphenated = _SOFT_HYPHEN_THAT_SHOWS.sub("-", text)
    plain = normalize("NFC", hyphenated.translate(_TYPOGRAPHY))
    written_out = _JOINED_LETTERS.sub(lambda joined: normalize("NFKC", joined[0]), plain)
    # Lower case, not case folding, which would also make one word of "Maße" and "Masse".
    return " ".join(_without_markdown(written_out).lower().split())


@lru_cache(maxsize=8192)
def fold_dehyphenated(text: str) -> str:
    """``fold``, with each hyphen between two letters left out, and the space after it.

    Rejoins a word that one text breaks at the end of a line."""
    return _HYPHEN.sub(
        lambda hyphen: "" if hyphen[1].isalpha() and hyphen[2].isalpha() else hyphen[0], fold(text)
    )


def _without_markdown(text: str) -> str:
    text = MARKDOWN_LINK.sub(lambda link: link["shown"], text)
    text = WIKILINK.sub(lambda link: link["shown"] or link["target"].rstrip("\\"), text)
    text = _BLOCK_QUOTE_MARK.sub("", text).replace("`", "")
    for _ in range(_LEVELS_OF_EMPHASIS):
        text = _UNDERSCORED.sub(r"\2", _STARRED.sub(r"\2", text))
    return _HALF_OF_A_PAIR.sub("", text)
