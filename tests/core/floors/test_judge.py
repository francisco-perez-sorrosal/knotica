"""The judge: the four floors and the sizes of one change, put together as one verdict.

Every floor is asked whatever the others answer, and one that cannot answer asks a person to
look. The tests stand their own floors in the judge's table, so they hold whatever the real
floors find.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from knotica.core.floors import judge as judging
from knotica.core.floors import preservation, quotations, sizes, structure, traceability
from knotica.core.floors.change import Change, Entry, EntryKind, Snapshot, Text
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome, Sizes, Verdict

TOPIC = "memory-core"
BASE, AFTER = "b" * 40, "a" * 40
PAGE = f"{TOPIC}/a.md"

PASSES = FloorResult(examined=2)
EMPTY = FloorResult(examined=0)
FAILS = FloorResult(
    examined=1,
    findings=(Finding(Outcome.FAILED, PAGE, "a claim", "The claim cites no stored source."),),
)


class Unforeseen(Exception):
    """A fault no floor was written to meet."""


def snapshot(files: dict[str, str], commit: str) -> Snapshot:
    entries = {path: Entry(EntryKind.FILE, f"id of {text}") for path, text in files.items()}
    return Snapshot(commit, entries, {f"id of {text}": Text(text) for text in files.values()})


def change(base: dict[str, str] | None = None, after: dict[str, str] | None = None) -> Change:
    base = {PAGE: "a page"} if base is None else base
    after = {PAGE: "a longer page"} if after is None else after
    return Change(topic=TOPIC, base=snapshot(base, BASE), after=snapshot(after, AFTER))


def answers(result: FloorResult) -> Callable[[Change], FloorResult]:
    return lambda _change: result


def breaks(_change: Change) -> FloorResult:
    raise Unforeseen("a message that names /a/path and so never reaches the verdict")


@pytest.fixture(autouse=True)
def floors(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Stand floors in the judge's table: all of them find nothing until a test says more."""

    def stand(**checks: Callable[[Change], FloorResult]) -> None:
        for name, check in checks.items():
            monkeypatch.setitem(judging.FLOOR_CHECKS, Floor(name), check)

    stand(**{floor.value: answers(EMPTY) for floor in Floor})
    return stand


def test_the_judges_table_holds_the_check_of_each_of_the_four_floors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()

    assert judging.FLOOR_CHECKS == {
        Floor.TRACEABILITY: traceability.check,
        Floor.QUOTATIONS: quotations.check,
        Floor.STRUCTURE: structure.check,
        Floor.SOURCE_PRESERVATION: preservation.check,
    }


def test_each_floor_is_given_the_change_and_answers_under_its_own_name(
    floors: Callable[..., None],
) -> None:
    given: list[Change] = []
    results = {floor: FloorResult(examined=count) for count, floor in enumerate(Floor, start=1)}

    def records(result: FloorResult) -> Callable[[Change], FloorResult]:
        return lambda judged: given.append(judged) or result

    floors(**{floor.value: records(result) for floor, result in results.items()})
    judged = change()

    verdict = judging.judge(judged)

    assert verdict.floors == results
    assert given == [judged] * len(Floor)
    assert (verdict.topic, verdict.commit, verdict.base) == (TOPIC, AFTER, BASE)


def test_a_floor_that_raises_reads_doubtful_by_the_faults_type_and_the_others_still_answer(
    floors: Callable[..., None],
) -> None:
    floors(traceability=answers(PASSES), quotations=breaks, structure=answers(FAILS))

    verdict = judging.judge(change())

    broken = verdict.quotations
    assert (broken.outcome, broken.examined) == (Outcome.DOUBTFUL, 0)
    assert [(f.page, f.reason) for f in broken.findings] == [(None, "the floor raised Unforeseen")]
    assert (verdict.traceability, verdict.structure) == (PASSES, FAILS)


@pytest.mark.parametrize(
    ("first", "second", "outcome"),
    [
        pytest.param(answers(FAILS), breaks, Outcome.FAILED, id="failed-before-doubtful"),
        pytest.param(answers(PASSES), breaks, Outcome.DOUBTFUL, id="doubtful-before-passed"),
        pytest.param(answers(PASSES), answers(EMPTY), Outcome.PASSED, id="passed-before-n-a"),
        pytest.param(answers(EMPTY), answers(EMPTY), Outcome.NOT_APPLICABLE, id="nothing-to-judge"),
    ],
)
def test_the_verdicts_outcome_is_the_worst_its_floors_give(
    floors: Callable[..., None],
    first: Callable[[Change], FloorResult],
    second: Callable[[Change], FloorResult],
    outcome: Outcome,
) -> None:
    floors(traceability=first, source_preservation=second)

    assert judging.judge(change()).outcome is outcome


def test_the_verdict_holds_the_sizes_of_the_change() -> None:
    judged = change()

    assert judging.judge(judged).sizes == sizes.measure(judged)


def test_a_size_measure_that_raises_leaves_a_doubt_and_the_floors_still_answer(
    floors: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sizes, "measure", breaks)
    floors(structure=answers(PASSES))

    verdict = judging.judge(change())

    assert (verdict.sizes.pages, verdict.sizes.before, verdict.sizes.after) == ((), None, None)
    assert verdict.structure == PASSES
    assert verdict.outcome is Outcome.DOUBTFUL
    assert verdict.reason == "the size measure raised Unforeseen"


def test_the_pages_and_stored_sources_of_another_topic_are_named_as_not_judged(
    floors: Callable[..., None],
) -> None:
    theirs = ("second/only-page.md", "sources/second/lind2018silence.md", "third/dropped.md")
    not_theirs = (
        "index.md",
        "log.md",
        "notes/second/a-note.md",
        "second/SCHEMA.md",
        "second/reports/guillotine/a-trial.md",
        "second/.knotica/prompts/query.md",
        "second/records.json",
        "sources/memory-core/rivera2021tides.md",
    )
    floors(structure=answers(PASSES))

    verdict = judging.judge(
        change(
            {PAGE: "a page", "third/dropped.md": "gone soon"},
            {PAGE: "a page", **{path: "new" for path in (*theirs[:2], *not_theirs)}},
        )
    )

    assert verdict.not_judged == theirs
    assert verdict.outcome is Outcome.DOUBTFUL


def test_a_change_that_cannot_be_read_gives_four_doubtful_floors_with_the_reason() -> None:
    reason = "git no longer has the tree of this commit"

    verdict: Verdict = judging.unreadable_verdict(TOPIC, commit=AFTER, base=BASE, reason=reason)

    shown = [
        (r.outcome, r.examined, [f.reason for f in r.findings]) for r in verdict.floors.values()
    ]
    assert shown == [(Outcome.DOUBTFUL, 0, [reason])] * len(Floor)
    assert (verdict.topic, verdict.commit, verdict.base) == (TOPIC, AFTER, BASE)
    assert verdict.sizes == Sizes(pages=(), before=None, after=None)
    assert reason in verdict.reason


def test_the_same_change_judged_twice_gets_the_same_verdict(floors: Callable[..., None]) -> None:
    floors(traceability=answers(FAILS), quotations=breaks)

    assert judging.judge(change()) == judging.judge(change())
