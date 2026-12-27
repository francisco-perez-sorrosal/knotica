"""The one parser of the floors: a page's body to passages, claims, quotations and citations.

These tests pin what the floors read. A bullet may be wrapped and cite on its last line; a
quotation may stand inside the text a link shows; an editor's note is a block quote with no
quotation marks. Each has misled a reader of these pages before.
"""

from __future__ import annotations

import pytest

from knotica.core.floors.passages import (
    ELLIPSIS,
    Citation,
    PassageKind,
    Quotation,
    parse_page,
)

TOPIC = "memory-core"
RIVERA, OKAFOR = "rivera2021tides", "okafor2019ledger"


def stored_path(key: str, topic: str = TOPIC) -> str:
    return f"sources/{topic}/{key}.md"


SOURCE_PATHS = frozenset(
    {stored_path(RIVERA), stored_path(OKAFOR), stored_path("lind2018silence", "second")}
)
CITES_RIVERA = Citation(stored_path(RIVERA), stored=True)
CITES_OKAFOR = Citation(stored_path(OKAFOR), stored=True)
WORDS = "the moon was full that night"


def parsed(body: str):
    return parse_page(body, TOPIC, SOURCE_PATHS)


def shapes(body: str) -> list[tuple[PassageKind, str]]:
    return [(passage.kind, passage.text) for passage in parsed(body).passages]


def claims(body: str) -> list[str]:
    return [claim.text for claim in parsed(body).claims]


def quotations(body: str) -> list[Quotation]:
    return list(parsed(body).quotations)


# --- passages -------------------------------------------------------------------------------------

ITEM, PARAGRAPH = PassageKind.ITEM, PassageKind.PARAGRAPH
HEADING, ROW = PassageKind.HEADING, PassageKind.TABLE_ROW


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "# A page\nIts text\nruns on.\n\nThen more.\n",
            [(HEADING, "A page"), (PARAGRAPH, "Its text\nruns on."), (PARAGRAPH, "Then more.")],
            id="a-heading-and-paragraphs",
        ),
        pytest.param(
            "A page\n===\r\n\r\nText.\r\n",
            [(HEADING, "A page"), (PARAGRAPH, "Text.")],
            id="an-underlined-heading-and-other-line-ends",
        ),
        pytest.param(
            "- one\n  runs on\nlazily\n- two\n\n  after a gap\n\nOutside.",
            [(ITEM, "one\nruns on\nlazily"), (ITEM, "two\nafter a gap"), (PARAGRAPH, "Outside.")],
            id="an-item-with-the-lines-that-continue-it",
        ),
        pytest.param(
            "- parent\n  1. child\n     goes on\n\n  parent again\n+ next",
            [(ITEM, "parent\nparent again"), (ITEM, "child\ngoes on"), (ITEM, "next")],
            id="an-item-below-an-item",
        ),
        pytest.param(
            "- costs fell in\n  2019. Then they rose.\n\nIt was in\n1999. Then it was not.",
            [
                (ITEM, "costs fell in\n2019. Then they rose."),
                (PARAGRAPH, "It was in\n1999. Then it was not."),
            ],
            id="a-year-that-opens-a-line-is-no-item",
        ),
        pytest.param(
            "Before\n| a | b |\n|---|:-:|\n| c | d |\nafter",
            [
                (PARAGRAPH, "Before"),
                (ROW, "| a | b |"),
                (ROW, "| c | d |"),
                (PARAGRAPH, "after"),
            ],
            id="a-tables-rows",
        ),
        pytest.param(
            "> **Note.** Said\n> here.\n\n> - an item\n>   runs on\n\nOutside.",
            [
                (PARAGRAPH, "**Note.** Said\nhere."),
                (ITEM, "an item\nruns on"),
                (PARAGRAPH, "Outside."),
            ],
            id="a-block-quotes-passages",
        ),
        pytest.param(
            "- says:\n  > words\n  > more\n- next",
            [(ITEM, "says:\n> words\n> more"), (ITEM, "next")],
            id="a-block-quote-that-continues-an-item",
        ),
        pytest.param(
            "One\n\n---\n\n- item\n* * *\nTwo",
            [(PARAGRAPH, "One"), (ITEM, "item"), (PARAGRAPH, "Two")],
            id="a-rule-between-passages",
        ),
        pytest.param(
            "One\n```python\n- no item\n## no heading\n```\nTwo\n\n    indented code\n\nThree",
            [(PARAGRAPH, "One"), (PARAGRAPH, "Two"), (PARAGRAPH, "Three")],
            id="blocks-of-code-are-no-passages",
        ),
        pytest.param(
            "- item\n  ~~~~\n  ~~~\n  code\n  ~~~~\n  goes on\n- open\n  ```\n  code\n- next",
            [(ITEM, "item\ngoes on"), (ITEM, "open"), (ITEM, "next")],
            id="a-block-of-code-inside-an-item-ends-with-it",
        ),
        pytest.param(
            "- ```python\n  - no item\n  ```\n  goes on\n1. - ~~~\n     no item\n     ~~~\n- next",
            [(ITEM, "goes on"), (ITEM, "next")],
            id="a-block-of-code-that-opens-on-an-items-own-line",
        ),
        pytest.param(
            "- item\n  ## Inside\n  goes on\n- next",
            [(ITEM, "item\ngoes on"), (HEADING, "Inside"), (ITEM, "next")],
            id="a-heading-inside-an-item",
        ),
    ],
)
def test_a_body_is_read_as_its_passages_in_order(
    body: str, expected: list[tuple[PassageKind, str]]
) -> None:
    assert shapes(body) == expected


# --- claims ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "- before\n## Key claims\n- a\n- b\n## Notes\n- after", ["a", "b"], id="plain"
        ),
        pytest.param("#### KEY **Claims** ####\n1) a", ["a"], id="any-level-case-and-emphasis"),
        pytest.param("Key claims\n---\n* a", ["a"], id="an-underlined-heading"),
        pytest.param("## Key claims\n### Later\n- a\n# End\n- b", ["a"], id="a-deeper-heading"),
        pytest.param(
            "## Key claims\n### Key claims\n- a\n### Later\n- b", ["a", "b"], id="named-twice"
        ),
        pytest.param("## Key claims\n- a\n  - b\n    - c", ["a", "b", "c"], id="at-any-depth"),
        pytest.param("## Key claims\nProse.\n\n| - row |\n", [], id="prose-and-rows-are-none"),
        pytest.param("## Key claims and more\n- a", [], id="another-heading"),
        pytest.param("## Key claims\n- \n-\n- a", ["a"], id="an-empty-item-claims-nothing"),
        pytest.param(
            "## Key claims\n- a\n\n> [!note]\n> # Caveat\n> - b\n\n- c\n# End\n- d",
            ["a", "b", "c"],
            id="a-heading-in-a-block-quote-ends-nothing-outside-it",
        ),
        pytest.param(
            "> ## Key claims\n> - a\n>> # Deeper\n>\n> - b\n> ## Later\n> - c",
            ["a", "b"],
            id="a-section-inside-a-block-quote",
        ),
        pytest.param(
            "> ## Key claims\n> - a\n\n- b\n\n> - c", ["a"], id="a-section-ends-with-its-quote"
        ),
        pytest.param(
            "## Key claims\n- a\n  # Aside\n- b\n  > # Said\n- c",
            ["a", "b\n> # Said", "c"],
            id="a-heading-in-an-item-ends-nothing-outside-it",
        ),
        pytest.param("- ## x\n\n  ## Key claims\n  - a\n- b", ["a"], id="a-section-inside-an-item"),
        pytest.param(
            "## Key claims\n- ```\n  code\n  ```\n  - a\n- b",
            ["a", "b"],
            id="after-code-that-opens-on-an-items-own-line",
        ),
    ],
)
def test_the_claims_are_the_items_of_the_section_to_the_next_heading_of_its_level(
    body: str, expected: list[str]
) -> None:
    assert claims(body) == expected


def test_a_wrapped_claim_cites_what_its_last_line_cites() -> None:
    body = f"## Key claims\n\n- Stores double when\n  nobody looks\n  for a week ({RIVERA} §3)."

    (claim,) = parsed(body).claims

    assert claim.citations == (CITES_RIVERA,)


def test_a_claim_that_opens_with_code_cites_what_it_says_after_it() -> None:
    (claim,) = parsed(f"## Key claims\n- ```sh\n  {OKAFOR}\n  ```\n  As {RIVERA} runs it.").claims

    assert claim.citations == (CITES_RIVERA,)


# --- citations ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(f"[[sources/{TOPIC}/{RIVERA}|the study §3]]", [CITES_RIVERA], id="a-link"),
        pytest.param(f"[[sources/{TOPIC}/{RIVERA}.md#A part]]", [CITES_RIVERA], id="to-a-part"),
        pytest.param(f"| [[sources/{TOPIC}/{RIVERA}\\|it]] |", [CITES_RIVERA], id="in-a-table"),
        pytest.param(f"[it](../sources/{TOPIC}/{RIVERA}.md)", [CITES_RIVERA], id="a-page-link"),
        pytest.param(f"({RIVERA}, *{OKAFOR}*).", [CITES_RIVERA, CITES_OKAFOR], id="two-keys"),
        pytest.param(f"{RIVERA}'s table, and _{RIVERA}_.", [CITES_RIVERA], id="a-key-named-twice"),
        pytest.param(f"[{RIVERA}](https://x.org/a)", [CITES_RIVERA], id="a-key-a-link-shows"),
        pytest.param(
            "[[sources/second/lind2018silence]]",
            [Citation(stored_path("lind2018silence", "second"), stored=True)],
            id="another-topics-source",
        ),
        pytest.param(
            f"[[sources/{TOPIC}/ghost1999none]]",
            [Citation(stored_path("ghost1999none"), stored=False)],
            id="a-link-to-no-stored-source",
        ),
        pytest.param("ghost1999none", [], id="a-key-of-no-stored-source"),
        pytest.param("lind2018silence", [], id="the-key-of-another-topics-source"),
        pytest.param(f"{RIVERA}-s3, my-{RIVERA}, {RIVERA}.md", [], id="a-key-in-a-longer-word"),
        pytest.param(f"https://x.org/{RIVERA}", [], id="a-key-in-an-address"),
        pytest.param(f"`{RIVERA}` and `[[sources/{TOPIC}/{RIVERA}]]`", [], id="in-code"),
        pytest.param(f"[[{TOPIC}/a-page|a page]] and [[{RIVERA}]]", [], id="a-link-to-a-page"),
        pytest.param(f"[[sources/{TOPIC}/{RIVERA}|{OKAFOR}]]", [CITES_RIVERA], id="shown-text"),
    ],
)
def test_a_passage_cites_the_sources_it_links_to_and_the_keys_it_names(
    text: str, expected: list[Citation]
) -> None:
    (passage,) = parsed(text).passages

    assert list(passage.citations) == expected


# --- quotations -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        pytest.param(f'"{WORDS}"', id="plain-marks"),
        pytest.param(f"\u201c{WORDS}\u201d", id="typographic-marks"),
        pytest.param(f"\u201e{WORDS}\u201c", id="low-and-high-marks"),
        pytest.param(f'\u201c{WORDS}"', id="mixed-marks"),
        pytest.param(f'" {WORDS} "', id="marks-set-apart"),
        pytest.param(f'(*"{WORDS}"*),', id="between-brackets-and-emphasis"),
        pytest.param(f'the 5" disk: "{WORDS}"', id="after-a-mark-that-is-no-quotation-mark"),
        pytest.param(f'an " alone, then "{WORDS}"', id="after-a-mark-with-no-partner"),
        pytest.param(f'[a page](https://x.org "one title of five words") "{WORDS}"', id="a-title"),
    ],
)
def test_a_span_between_two_double_marks_is_a_quotation_of_the_sources_its_passage_cites(
    said: str,
) -> None:
    (quotation,) = quotations(f"It says {said} ({RIVERA}, {OKAFOR}).")

    assert quotation.text.strip() == WORDS
    assert quotation.citations == (CITES_RIVERA, CITES_OKAFOR)


@pytest.mark.parametrize(
    "passage",
    [
        pytest.param(f'It says "the moon was full" ({RIVERA}).', id="four-words"),
        pytest.param(
            f'It says "the moon \u2026 was [...] full - . . ." ({RIVERA}).', id="ellipses"
        ),
        pytest.param(f"It says '{WORDS}' ({RIVERA}).", id="single-marks"),
        pytest.param(f'It prints `"{WORDS}"` ({RIVERA}).', id="inside-code"),
        pytest.param(
            f'It prints ``say `x` "{WORDS}"`` ({RIVERA}).', id="inside-a-longer-code-span"
        ),
        pytest.param(f'It says "{WORDS}".', id="a-passage-that-cites-no-source"),
        pytest.param(f"> {WORDS} ({RIVERA})", id="a-block-quote-with-no-marks"),
        pytest.param(
            f'It says "{WORDS}.\n\nAnd so on" ({RIVERA}).', id="closed-in-another-passage"
        ),
        pytest.param(f'"One" {WORDS} "two" ({RIVERA}).', id="between-two-quotations"),
    ],
)
def test_a_span_not_offered_as_a_sources_words_is_no_quotation(passage: str) -> None:
    assert quotations(passage) == []


def test_a_quotation_is_kept_as_it_is_written_over_a_line_break_and_with_its_code() -> None:
    (quotation,) = quotations(f'- It says "the `moon`  was\n  *full* that night" ({RIVERA}).')

    assert quotation.text == "the `moon`  was\n*full* that night"


def test_an_unspaced_long_dash_parts_two_words() -> None:
    assert len(quotations(f'"small\u2014and very fast stores" ({RIVERA})')) == 1
    assert quotations(f'"small-scale and fast stores" ({RIVERA})') == []


def test_a_quotation_inside_the_text_a_source_link_shows_is_that_sources_alone() -> None:
    shown = f'"{WORDS}\nand [...] cold"'
    body = f'Compare [[sources/{TOPIC}/{RIVERA}|{shown}]] with "{WORDS} too" in {OKAFOR}.'

    assert quotations(body) == [
        Quotation(shown.strip('"'), (CITES_RIVERA,)),
        Quotation(f"{WORDS} too", (CITES_RIVERA, CITES_OKAFOR)),
    ]


def test_a_quotation_around_a_source_link_is_the_passages() -> None:
    linked = f"[[sources/{TOPIC}/{RIVERA}|the moon]] was full that night"

    assert quotations(f'"{linked}"') == [Quotation(linked, (CITES_RIVERA,))]


def test_a_quotation_inside_a_quotation_is_read_as_well_as_the_whole() -> None:
    (whole, inner) = quotations(f'He wrote "she said "{WORDS}" to us" ({RIVERA}).')

    assert (whole.text, inner.text) == (f'she said "{WORDS}" to us', WORDS)


def test_what_a_passage_says_outside_every_quotation_mark_is_its_own_prose() -> None:
    body = f'Someone said "{WORDS}" of [[sources/{TOPIC}/{RIVERA}|"a tide", a study]] once.'

    (passage,) = parsed(body).passages

    assert passage.prose == (f'Someone said "" of [[sources/{TOPIC}/{RIVERA}|"", a study]] once.')


@pytest.mark.parametrize("mark", ["...", "\u2026", "[...]", "[\u2026]", "(...)", ". . .", "...."])
def test_every_form_of_an_ellipsis_parts_a_quotation_into_its_pieces(mark: str) -> None:
    assert [piece.strip() for piece in ELLIPSIS.split(f"one {mark} two")] == ["one", "two"]


def test_a_page_read_again_is_not_parsed_again() -> None:
    assert parsed("# Once\n") is parsed("# Once\n")
