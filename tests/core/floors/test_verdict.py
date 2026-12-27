"""The floors' input and output types: what a change shows, and what a verdict says of it.

Every other floor module is written against these shapes, so a shape that could contradict
itself (a failed finding under a passed floor, a page read from a machine folder) is refused
where it is built.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from fractions import Fraction

import pytest

from knotica.core.floors.change import (
    Another,
    Blob,
    Change,
    Entry,
    EntryKind,
    NotText,
    Person,
    Snapshot,
    Text,
    Trial,
    TrialVerdict,
    citation_key,
    is_page,
    may_be_read,
)
from knotica.core.floors.verdict import (
    RULES_VERSION,
    SHRINK_THRESHOLD,
    Finding,
    FloorResult,
    MatchRule,
    Outcome,
    PageSize,
    Sizes,
    TopicSize,
    Verdict,
    document,
)

COMMIT, BASE = "3f2a9c1b7d04" + "e" * 28, "b" * 40
TOPIC = "memory-core"

NOTHING_TO_JUDGE = FloorResult(examined=0)
SOUND = FloorResult(examined=1)
NO_SIZES = Sizes(pages=(), before=None, after=None)


def finding(outcome: Outcome, reason: str = "The words say why.") -> Finding:
    return Finding(outcome=outcome, page="memory-core/a.md", about="the text", reason=reason)


def floor(*outcomes: Outcome, examined: int = 3) -> FloorResult:
    return FloorResult(examined=examined, findings=tuple(finding(one) for one in outcomes))


def verdict(
    traceability: FloorResult = NOTHING_TO_JUDGE,
    quotations: FloorResult = NOTHING_TO_JUDGE,
    structure: FloorResult = NOTHING_TO_JUDGE,
    source_preservation: FloorResult = NOTHING_TO_JUDGE,
    *,
    sizes: Sizes = NO_SIZES,
    not_judged: tuple[str, ...] = (),
    commit: str = COMMIT,
) -> Verdict:
    return Verdict(
        topic=TOPIC,
        commit=commit,
        base=BASE,
        traceability=traceability,
        quotations=quotations,
        structure=structure,
        source_preservation=source_preservation,
        sizes=sizes,
        not_judged=not_judged,
    )


# --- a floor's outcome ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "outcome"),
    [
        pytest.param(
            floor(Outcome.PASSED, Outcome.DOUBTFUL, Outcome.FAILED), Outcome.FAILED, id="failed"
        ),
        pytest.param(floor(Outcome.PASSED, Outcome.DOUBTFUL), Outcome.DOUBTFUL, id="doubtful"),
        pytest.param(floor(Outcome.DOUBTFUL, examined=0), Outcome.DOUBTFUL, id="could-not-judge"),
        pytest.param(floor(Outcome.PASSED), Outcome.PASSED, id="a-passed-finding"),
        pytest.param(SOUND, Outcome.PASSED, id="examined-and-nothing-to-say"),
        pytest.param(NOTHING_TO_JUDGE, Outcome.NOT_APPLICABLE, id="nothing-to-judge"),
    ],
)
def test_a_floors_outcome_follows_from_what_it_examined_and_found(
    result: FloorResult, outcome: Outcome
) -> None:
    assert result.outcome is outcome


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: finding(Outcome.NOT_APPLICABLE), id="a-finding-not-applicable"),
        pytest.param(lambda: finding(Outcome.FAILED, reason=" "), id="a-finding-with-no-reason"),
        pytest.param(
            lambda: Finding(Outcome.FAILED, None, "words", "Not found.", MatchRule.EXACT),
            id="a-failed-finding-that-names-a-match",
        ),
        pytest.param(lambda: FloorResult(examined=-1), id="fewer-than-none-examined"),
        pytest.param(
            lambda: floor(Outcome.PASSED, examined=0), id="a-passed-finding-with-none-examined"
        ),
        pytest.param(lambda: PageSize("a.md", None, None), id="a-page-on-neither-side"),
        pytest.param(
            lambda: Sizes(pages=(), before=TopicSize(9, 9), after=None, fault="It raised."),
            id="sizes-of-a-measure-that-raised",
        ),
        pytest.param(
            lambda: Sizes(pages=(), before=None, after=None, fault=" "),
            id="a-measure-that-raised-with-no-reason",
        ),
        pytest.param(lambda: verdict(commit="3f2a9c1"), id="an-abbreviated-commit"),
    ],
)
def test_a_shape_that_contradicts_itself_is_refused_when_it_is_built(
    build: Callable[[], object],
) -> None:
    with pytest.raises(ValueError):
        build()


# --- a verdict's outcome and reason ---------------------------------------------------------------

SHRUNK = Sizes(pages=(PageSize("memory-core/a.md", 1000, 800),), before=None, after=None)
UNMEASURED = Sizes(pages=(), before=None, after=None, fault="the size measure raised KeyError")
OTHERS = ("second/a.md",)


@pytest.mark.parametrize(
    ("judged", "outcome", "reason"),
    [
        pytest.param(
            verdict(
                floor(Outcome.FAILED), floor(Outcome.DOUBTFUL), sizes=SHRUNK, not_judged=OTHERS
            ),
            Outcome.FAILED,
            "traceability failed: 1 of 3 claims",
            id="any-failed-floor-fails-it",
        ),
        pytest.param(
            verdict(
                structure=floor(Outcome.FAILED, Outcome.FAILED, examined=1),
                source_preservation=floor(Outcome.FAILED, Outcome.FAILED, examined=17),
            ),
            Outcome.FAILED,
            "structure failed: 2 new findings; source preservation failed: 1 of 17 sources",
            id="every-failed-floor-is-named-and-a-source-counts-once",
        ),
        pytest.param(
            verdict(SOUND, floor(Outcome.DOUBTFUL, Outcome.DOUBTFUL)),
            Outcome.DOUBTFUL,
            "quotations doubtful: The words say why, and 1 more",
            id="a-doubtful-floor",
        ),
        pytest.param(
            verdict(SOUND, sizes=SHRUNK), Outcome.DOUBTFUL, "1 page marked for size", id="size"
        ),
        pytest.param(
            verdict(SOUND, sizes=UNMEASURED),
            Outcome.DOUBTFUL,
            "the size measure raised KeyError",
            id="sizes-that-could-not-be-measured",
        ),
        pytest.param(
            verdict(SOUND, floor(Outcome.DOUBTFUL), sizes=UNMEASURED, not_judged=OTHERS),
            Outcome.DOUBTFUL,
            "quotations doubtful: The words say why; the size measure raised KeyError; "
            "1 file of other topics not judged",
            id="every-doubt-is-named",
        ),
        pytest.param(
            verdict(floor(Outcome.FAILED), sizes=UNMEASURED),
            Outcome.FAILED,
            "traceability failed: 1 of 3 claims",
            id="a-failed-floor-before-sizes-that-could-not-be-measured",
        ),
        pytest.param(
            verdict(SOUND, not_judged=OTHERS),
            Outcome.DOUBTFUL,
            "1 file of other topics not judged",
            id="another-topics-file",
        ),
        pytest.param(
            verdict(SOUND, structure=SOUND),
            Outcome.PASSED,
            "traceability and structure passed",
            id="passed",
        ),
        pytest.param(
            verdict(),
            Outcome.NOT_APPLICABLE,
            "the change holds nothing for a floor to judge",
            id="nothing-to-judge",
        ),
    ],
)
def test_a_verdicts_outcome_and_reason_follow_from_its_floors_its_sizes_and_what_was_not_judged(
    judged: Verdict, outcome: Outcome, reason: str
) -> None:
    assert (judged.outcome, judged.reason) == (outcome, reason)


def test_one_doubt_that_every_floor_shares_is_said_once_and_on_one_line() -> None:
    doubt = FloorResult(examined=0, findings=(finding(Outcome.DOUBTFUL, "git lost\nthe commit."),))

    assert verdict(doubt, doubt, doubt, doubt).reason == (
        "traceability, quotations, structure and source preservation doubtful: git lost the commit"
    )


def test_the_document_shows_sizes_that_could_not_be_measured_as_unknown_under_no_new_key() -> None:
    shown, known = document(verdict(SOUND, sizes=UNMEASURED)), document(verdict(SOUND))

    assert shown.keys() == known.keys()
    assert (shown["page_sizes"], shown["topic_size"]) == ([], {"before": None, "after": None})


# --- sizes ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "marked", "lost_share"),
    [
        pytest.param(1000, 800, True, 0.2, id="exactly-the-threshold"),
        pytest.param(1000, 801, False, 0.199, id="a-byte-less"),
        pytest.param(1000, None, True, 1.0, id="removed"),
        pytest.param(0, None, True, 1.0, id="an-empty-page-removed"),
        pytest.param(1000, 1200, False, 0.0, id="grown"),
        pytest.param(None, 1200, False, 0.0, id="new"),
        pytest.param(0, 0, False, 0.0, id="empty-on-both-sides"),
    ],
)
def test_a_page_is_marked_from_its_bytes_exactly_at_the_threshold(
    before: int | None, after: int | None, marked: bool, lost_share: float
) -> None:
    page = PageSize("memory-core/a.md", before, after)

    assert (page.is_marked(SHRINK_THRESHOLD), float(page.lost_share)) == (marked, lost_share)


def test_a_topic_with_no_source_text_has_no_ratio() -> None:
    assert TopicSize(pages_bytes=90, sources_bytes=300).ratio == Fraction(3, 10)
    assert TopicSize(pages_bytes=90, sources_bytes=0).ratio is None


# --- the document ---------------------------------------------------------------------------------


def test_the_document_is_the_public_contracts_shape_with_the_failed_findings_first() -> None:
    found = Finding(Outcome.PASSED, "memory-core/a.md", "words", "Found.", MatchRule.NORMALIZED)
    judged = verdict(
        floor(Outcome.FAILED),
        FloorResult(
            examined=3, findings=(found, *floor(Outcome.DOUBTFUL, Outcome.FAILED).findings)
        ),
        SOUND,
        sizes=Sizes(
            pages=(PageSize("memory-core/a.md", 1200, 1260), PageSize("memory-core/b.md", 9, None)),
            before=TopicSize(pages_bytes=30, sources_bytes=300),
            after=None,
        ),
        not_judged=("second/b.md", "second/a.md"),
    )

    def shown(outcome: str) -> dict[str, object]:
        return {
            "outcome": outcome,
            "page": "memory-core/a.md",
            "about": "the text",
            "reason": "The words say why.",
            "matched_by": None,
        }

    found_shown = shown("passed") | {
        "about": "words",
        "reason": "Found.",
        "matched_by": "normalized",
    }
    written = document(judged)

    assert written == {
        "id": "memory-core.3f2a9c1b7d04",
        "topic": "memory-core",
        "commit": COMMIT,
        "base": BASE,
        "outcome": "failed",
        "reason": "traceability failed: 1 of 3 claims; quotations failed: 1 of 3 quotations",
        "floors": {
            "traceability": {"outcome": "failed", "examined": 3, "findings": [shown("failed")]},
            "quotations": {
                "outcome": "failed",
                "examined": 3,
                "findings": [shown("failed"), shown("doubtful"), found_shown],
            },
            "structure": {"outcome": "passed", "examined": 1, "findings": []},
            "source_preservation": {"outcome": "not_applicable", "examined": 0, "findings": []},
        },
        "page_sizes": [
            {
                "page": "memory-core/a.md",
                "before_bytes": 1200,
                "after_bytes": 1260,
                "lost_share": 0.0,
                "marked": False,
            },
            {
                "page": "memory-core/b.md",
                "before_bytes": 9,
                "after_bytes": None,
                "lost_share": 1.0,
                "marked": True,
            },
        ],
        "topic_size": {
            "before": {"pages_bytes": 30, "sources_bytes": 300, "ratio": 0.1},
            "after": None,
        },
        "not_judged": ["second/a.md", "second/b.md"],
        "shrink_threshold": 0.2,
        "rules_version": RULES_VERSION,
    }
    assert json.loads(json.dumps(written)) == written, "a value is not plain JSON"
    assert list(written["floors"]) == [  # type: ignore[call-overload]
        "traceability",
        "quotations",
        "structure",
        "source_preservation",
    ]


# --- the change -----------------------------------------------------------------------------------


def snapshot(files: dict[str, str | None], commit: str = BASE) -> Snapshot:
    """A snapshot whose files hold the given texts; ``None`` stands for bytes that are no text."""
    entries = {path: Entry(EntryKind.FILE, f"id of {text}") for path, text in files.items()}
    blobs: dict[str, Blob] = {
        f"id of {text}": NotText("not UTF-8") if text is None else Text(text)
        for text in files.values()
    }
    return Snapshot(commit=commit, entries=entries, blobs=blobs)


def test_the_touched_paths_are_those_whose_entries_differ_in_order() -> None:
    link = {"memory-core/a.md": Entry(EntryKind.LINK, "id of same")}
    base = snapshot({"memory-core/a.md": "same", "log.md": "one", "gone.md": "x", "kept.md": "k"})
    after = snapshot({"log.md": "two", "new.md": "n", "kept.md": "k"}, COMMIT)
    after = Snapshot(COMMIT, {**after.entries, **link}, after.blobs)

    change = Change(topic=TOPIC, base=base, after=after)

    assert change.touched_paths == ("gone.md", "log.md", "memory-core/a.md", "new.md")


def test_a_snapshot_tells_a_topics_pages_and_stored_sources_from_every_other_file() -> None:
    held = snapshot(
        {
            path: "text"
            for path in (
                "memory-core/a.md",
                "memory-core/concepts/b.md",
                "memory-core/reports/weekly.md",
                "memory-core/SCHEMA.md",
                "memory-core/SCHEMA.md-notes.md",
                "memory-core/reports/guillotine/2026-12-01-claim.md",
                "memory-core/.knotica/prompts/query.md",
                "memory-core/picture.png",
                "memory-core-two/a.md",
                "sources/memory-core/rivera2021tides.md",
                "sources/memory-core/scans/page.md",
                "sources/memory-core/.hidden.md",
                "sources/second/lind2018silence.md",
                "sources/README.md",
                "index.md",
            )
        }
    )

    assert held.pages(TOPIC) == (
        "memory-core/SCHEMA.md-notes.md",
        "memory-core/a.md",
        "memory-core/concepts/b.md",
        "memory-core/reports/weekly.md",
    )
    assert held.sources(TOPIC) == ("sources/memory-core/rivera2021tides.md",)
    assert held.source_paths == {
        "sources/memory-core/rivera2021tides.md",
        "sources/second/lind2018silence.md",
    }
    assert citation_key("sources/memory-core/rivera2021tides.md") == "rivera2021tides"


@pytest.mark.parametrize(
    ("path", "answer"),
    [
        ("memory-core/a.md", True),
        ("memory-core/concepts/b.md", True),
        ("memory-core/SCHEMA.md", False),
        ("memory-core/reports/guillotine/2026-12-01-claim.md", False),
        ("memory-core/.knotica/prompts/query.md", False),
        ("memory-core/picture.png", False),
        ("memory-core-two/a.md", False),
        ("sources/memory-core/rivera2021tides.md", False),
        ("", False),
        ("/memory-core/a.md", False),
    ],
)
def test_a_path_alone_tells_whether_it_is_a_page_of_the_topic(path: str, answer: bool) -> None:
    assert is_page(path, TOPIC) is answer


def test_a_snapshot_reads_a_file_and_says_why_it_cannot_read_what_stands_in_for_one() -> None:
    files = snapshot({"memory-core/a.md": "---\r\ntype: x\r\n---\r\n# A\r\n", "b.md": None})
    others = {
        "link.md": Entry(EntryKind.LINK, "1"),
        "other.md": Entry(EntryKind.SUBMODULE, "2"),
    }
    held = Snapshot(BASE, {**files.entries, **others}, files.blobs)

    page = held.read("memory-core/a.md")

    assert isinstance(page, Text)
    assert page.body == "# A\r\n", "the line ends of a body are kept as they are stored"
    assert held.read("b.md") == NotText("not UTF-8")
    assert isinstance(held.read("link.md"), NotText)
    assert isinstance(held.read("other.md"), NotText)
    assert held.read("missing.md") is None


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("memory-core/a.md", True),
        ("memory-core/a.b/c.md", True),
        ("memory-core/a.json", False),
        ("memory-core/.knotica/canary/questions.md", False),
        (".obsidian/a.md", False),
        ("memory-core/.hidden.md", False),
    ],
)
def test_only_a_markdown_file_with_no_dot_name_in_its_path_may_be_read(
    path: str, allowed: bool
) -> None:
    assert may_be_read(path) is allowed


def test_no_machine_record_is_ever_read_through_a_snapshot() -> None:
    record = "memory-core/.knotica/canary/questions.md"
    same_bytes = {record: Entry(EntryKind.FILE, "id"), "a.md": Entry(EntryKind.FILE, "id")}
    held = Snapshot(BASE, same_bytes, {"id": Text("sealed"), "other": Text("a cache's")})

    with pytest.raises(ValueError, match="canary"):
        held.read(record)
    assert set(held.blobs) == {"id"}, "a snapshot keeps the blobs of its own Markdown files alone"


def test_a_snapshot_that_lacks_the_text_of_a_markdown_file_is_refused() -> None:
    with pytest.raises(ValueError, match="a.md"):
        Snapshot(BASE, {"a.md": Entry(EntryKind.FILE, "id")}, {})


def test_a_trial_names_a_person_or_the_other_principal_who_applied_it() -> None:
    trial = Trial("2026-12-01-claim", TrialVerdict.RETRACT, ("A passage.",), Person())

    assert trial.applier == Person()
    with pytest.raises(ValueError):
        Another("human", "owner")  # type: ignore[arg-type]
