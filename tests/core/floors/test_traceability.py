"""The traceability floor: each new or changed claim cites a stored source.

Only a claim the topic did not hold on the base is judged. What the floor cannot tell, because
a page or a source is no text it can read, asks a person to look: it neither passes nor fails.
"""

from __future__ import annotations

import pytest

from knotica.core.floors import traceability
from knotica.core.floors.change import Blob, Change, Entry, EntryKind, NotText, Snapshot, Text
from knotica.core.floors.verdict import Finding, FloorResult, Outcome

TOPIC = "memory-core"
PAGE, OTHER_PAGE = f"{TOPIC}/a.md", f"{TOPIC}/concepts/b.md"
RIVERA, OKAFOR = "rivera2021tides", "okafor2019salt"
RIVERA_PATH, OKAFOR_PATH = f"sources/{TOPIC}/{RIVERA}.md", f"sources/{TOPIC}/{OKAFOR}.md"
SOURCES: dict[str, str | None] = {RIVERA_PATH: "the tide", OKAFOR_PATH: "the salt"}
NOT_STORED = f"sources/{TOPIC}/ghost1999none.md"
UNCITED = "Stores double at night."
NOT_UTF8 = "the file is not UTF-8 text"

Files = dict[str, str | None]


def claims(*said: str) -> str:
    return "\n".join(
        ["---\ntype: concept\n---\n# A page\n\n## Key claims\n", *map("- {}".format, said)]
    )


def snapshot(files: Files, commit: str, links: tuple[str, ...] = ()) -> Snapshot:
    """The given texts; ``None`` stands for bytes that are no text, ``links`` for symbolic links."""
    blobs: dict[str, Blob] = {
        f"id of {text!r}": NotText(NOT_UTF8) if text is None else Text(text)
        for text in files.values()
    }
    entries = {path: Entry(EntryKind.FILE, f"id of {text!r}") for path, text in files.items()}
    entries |= {path: Entry(EntryKind.LINK, "elsewhere") for path in links}
    return Snapshot(commit=commit, entries=entries, blobs=blobs)


def judged(base: Files, after: Files, *, links: tuple[str, ...] = ()) -> FloorResult:
    """The floor's answer; ``links`` stand in the change alone."""
    return traceability.check(
        Change(TOPIC, base=snapshot(base, "b" * 40), after=snapshot(after, "a" * 40, links))
    )


def test_each_new_claim_is_counted_and_only_those_that_fail_are_listed() -> None:
    old = claims(UNCITED)
    result = judged(
        {**SOURCES, PAGE: old},
        {
            **SOURCES,
            PAGE: f"{old}\n- Held ({RIVERA}).\n- Nobody ever\n  measured this.",
            OTHER_PAGE: claims(f"Said once, [[{NOT_STORED}|there]], and by {OKAFOR}."),
        },
    )

    assert (result.outcome, result.examined) == (Outcome.FAILED, 3)
    assert result.findings == (
        Finding(
            Outcome.FAILED,
            PAGE,
            "Nobody ever\nmeasured this.",
            "The claim cites no stored source.",
        ),
        Finding(
            Outcome.FAILED,
            OTHER_PAGE,
            f"Said once, [[{NOT_STORED}|there]], and by {OKAFOR}.",
            f"The claim links to a source that is not stored: {NOT_STORED}.",
        ),
    )


@pytest.mark.parametrize(
    ("before", "after", "examined"),
    [
        pytest.param(f"Kept ({RIVERA}).", f"*kept*\n  ({RIVERA}).", 0, id="only-its-layout"),
        pytest.param(f"Kept ({RIVERA}).", f"Not kept ({RIVERA}).", 1, id="one-word-more"),
        pytest.param(f"5 years ({RIVERA}).", f"6 years ({RIVERA}).", 1, id="one-figure"),
        pytest.param(
            f"Kept, says [[{RIVERA_PATH}|the study]].", "Kept, says the study.", 1, id="its-source"
        ),
        pytest.param(
            f"Kept, says [[{RIVERA_PATH}|the study]].",
            f"Kept, says [[{NOT_STORED}|the study]].",
            1,
            id="its-source-for-one-not-stored",
        ),
    ],
)
def test_a_claim_is_judged_when_its_words_or_its_sources_changed(
    before: str, after: str, examined: int
) -> None:
    result = judged({**SOURCES, PAGE: claims(before)}, {**SOURCES, PAGE: claims(after)})

    assert result.examined == examined


@pytest.mark.parametrize(
    "said",
    [
        pytest.param(f"Kept ({RIVERA}).", id="by-its-key"),
        pytest.param(f"Kept, says [[{RIVERA_PATH}|the study]].", id="by-a-link"),
    ],
)
@pytest.mark.parametrize("page", [PAGE, OTHER_PAGE], ids=["in-place", "moved"])
def test_a_claim_the_author_left_alone_is_not_new_when_its_source_is_deleted(
    said: str, page: str
) -> None:
    result = judged(
        {**SOURCES, PAGE: claims(said)}, {OKAFOR_PATH: "the salt", page: f"{claims(said)}\n\nMore."}
    )

    assert (result.outcome, result.examined) == (Outcome.NOT_APPLICABLE, 0)


def test_a_new_claim_is_held_to_the_sources_the_change_leaves_stored() -> None:
    brought = "sources/memory-core/lind2024new.md"
    result = judged(
        {**SOURCES, PAGE: claims()},
        {
            OKAFOR_PATH: "the salt",
            brought: "new",
            PAGE: claims("One (lind2024new).", f"Two ({RIVERA})."),
        },
    )

    assert result.examined == 2
    assert [finding.about for finding in result.findings] == [f"Two ({RIVERA})."]


def test_a_new_claim_with_a_sound_citation_may_name_the_key_of_a_deleted_source() -> None:
    result = judged(
        {**SOURCES, PAGE: claims()},
        {OKAFOR_PATH: "the salt", PAGE: claims(f"Said by {OKAFOR}, once by {RIVERA}.")},
    )

    assert (result.outcome, result.examined) == (Outcome.PASSED, 1)


def test_what_is_no_page_of_the_topic_neither_holds_a_claim_nor_is_judged() -> None:
    elsewhere = ("second/a.md", f"{TOPIC}/SCHEMA.md", "index.md")
    base = {**SOURCES, PAGE: "a page", **dict.fromkeys(elsewhere, claims(UNCITED))}

    unjudged = judged(base, {**base, **dict.fromkeys(elsewhere, claims("Another."))})
    copied = judged(base, {**base, PAGE: claims(UNCITED)})

    assert unjudged == FloorResult(examined=0)
    assert (copied.outcome, copied.examined) == (Outcome.FAILED, 1)


@pytest.mark.parametrize(
    ("before", "after", "side"),
    [
        pytest.param(claims(), None, "after the change", id="after"),
        pytest.param(None, claims(UNCITED), "on the base", id="before"),
        pytest.param(None, "never read", "on the base", id="before-and-holding-no-claim"),
    ],
)
def test_a_changed_page_that_cannot_be_read_is_one_doubt_and_none_of_its_claims_is_judged(
    before: str | None, after: str | None, side: str
) -> None:
    result = judged({**SOURCES, PAGE: before}, {**SOURCES, PAGE: after})

    assert result == FloorResult(
        examined=0,
        findings=(
            Finding(
                Outcome.DOUBTFUL, PAGE, "the page", f"The page cannot be read {side}: {NOT_UTF8}."
            ),
        ),
    )


def test_a_link_put_in_the_place_of_a_page_is_a_doubt() -> None:
    result = judged({**SOURCES, PAGE: claims()}, SOURCES, links=(PAGE,))

    (finding,) = result.findings
    assert (finding.outcome, finding.page) == (Outcome.DOUBTFUL, PAGE)
    assert "a link stands in for the file" in finding.reason


def test_a_page_that_becomes_unreadable_excuses_no_claim_of_another_page() -> None:
    result = judged(
        {**SOURCES, PAGE: claims(), OTHER_PAGE: claims()},
        {**SOURCES, PAGE: None, OTHER_PAGE: claims(UNCITED)},
    )

    assert (result.outcome, result.examined) == (Outcome.FAILED, 1)


def test_an_unsound_claim_that_may_stand_on_an_unreadable_page_of_the_base_is_a_doubt() -> None:
    result = judged(
        {**SOURCES, PAGE: None, OTHER_PAGE: claims()},
        {**SOURCES, PAGE: None, OTHER_PAGE: claims(UNCITED, f"Held ({RIVERA}).")},
    )

    assert result == FloorResult(
        examined=2,
        findings=(
            Finding(
                Outcome.DOUBTFUL,
                OTHER_PAGE,
                UNCITED,
                "The claim cites no stored source, and whether it is new cannot be told: "
                f"{PAGE} cannot be read on the base.",
            ),
        ),
    )


def test_a_claim_that_rests_on_a_link_standing_in_for_a_source_is_a_doubt() -> None:
    base = {OKAFOR_PATH: "the salt", PAGE: claims()}
    alone, beside = f"Held ({RIVERA}).", f"Held by both ({RIVERA}, {OKAFOR})."

    result = judged(base, {**base, PAGE: claims(alone, beside)}, links=(RIVERA_PATH,))

    assert (result.examined, len(result.findings)) == (2, 1)
    assert (result.findings[0].outcome, result.findings[0].about) == (Outcome.DOUBTFUL, alone)
    assert RIVERA_PATH in result.findings[0].reason


def test_a_stored_source_that_is_no_text_can_still_be_cited() -> None:
    base = {**SOURCES, RIVERA_PATH: None, PAGE: claims()}

    result = judged(base, {**base, PAGE: claims(f"Held ({RIVERA}).")})

    assert (result.outcome, result.examined) == (Outcome.PASSED, 1)


def test_a_claim_copied_from_a_page_the_change_leaves_alone_is_not_new() -> None:
    base = {**SOURCES, OTHER_PAGE: claims(UNCITED)}

    result = judged(base, {**base, PAGE: claims(UNCITED)})

    assert (result.outcome, result.examined) == (Outcome.NOT_APPLICABLE, 0)


def test_a_page_unreadable_on_the_base_and_deleted_since_is_a_doubt() -> None:
    result = judged({**SOURCES, PAGE: None}, SOURCES)

    assert [(found.outcome, found.page) for found in result.findings] == [(Outcome.DOUBTFUL, PAGE)]


def test_a_source_that_is_another_repository_is_no_file_a_claim_can_rest_on() -> None:
    entries = {RIVERA_PATH: Entry(EntryKind.SUBMODULE, "elsewhere")}
    base = Snapshot(commit="b" * 40, entries=entries, blobs={})
    page = claims(f"Held ({RIVERA}).")
    after = Snapshot(
        commit="a" * 40,
        entries={**entries, PAGE: Entry(EntryKind.FILE, "the page")},
        blobs={"the page": Text(page)},
    )

    (finding,) = traceability.check(Change(TOPIC, base=base, after=after)).findings

    assert (finding.outcome, finding.page) == (Outcome.DOUBTFUL, PAGE)
