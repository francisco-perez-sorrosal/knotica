"""Acceptance: an evaluation that ended gives its candidate an ending, in the same pass.

A candidate that was evaluated, or that cannot be merged, is merged or refused with a reason. It
never stays at its name to be paid for again, to block the ones behind it, or to be lost: a
refused source keeps every commit under a name of its own and can be re-opened. A candidate
waits only while the vault cannot be written.

Every evaluation here is a stand-in that calls no model and counts how often it is asked.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from drivers import UnboundDriverError
from drivers.candidate_endings import (
    CONFLICTED,
    EVALUATION_FAILED,
    GUARDED,
    MERGED,
    NOT_APPROVED,
    REFUSED,
    WORSE_THAN_BASELINE,
    a_pass,
    catalog_lines,
    commits_kept,
    ending_of,
    holding_the_lock_from,
    newer_refused_sources,
    no_longer_approved,
    opened_sources,
    pages_to_write_again,
    premise,
    published,
    refused_as_worse,
    reopened,
    submission,
    with_no_shared_history,
    writes_a_catalogued_page,
    written,
    written_from,
)
from drivers.floors_gate import (
    Candidate,
    evaluations,
    is_merged,
    kept_under,
    reopen,
    suggestion_as_read,
    work_candidate,
)
from drivers.floors_world import (
    PLAIN,
    PRUNING,
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    head,
    page_path,
    plant,
    replaces,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_protocol import (
    APPLY,
    NOT_WORSE,
    PUBLISH,
    WORSE,
    begin,
    claimed,
    end,
    frozen_baseline,
    in_flight,
)
from drivers.session_world import TOPIC
from support.vault import run_git


def not_yet(
    today: str, raises: type[Exception] | tuple[type[Exception], ...] = AssertionError
) -> pytest.MarkDecorator:
    """Marks a scenario the build does not meet yet; ``today`` says what it does instead.

    The change that brings the behaviour takes the marker away with it: left in place, it would
    hide the day the behaviour breaks again. A setup that breaks raises another error, which no
    marker accepts."""
    return pytest.mark.xfail(raises=raises, strict=False, reason=f"today {today}")


THE_WIKIS_WORDS = "The wiki says this of slow writing"
THE_SOURCES_WORDS = "The source says that of slow writing"


def stores(key: str) -> Edit:
    return writes(source_path(key), stored_source(key, f"# {key}\n\nA short study.\n"))


NEW_SOURCE = stores("wang2024flow")
A_CLAIM = together(NEW_SOURCE, adds_claim(f"{THE_SOURCES_WORDS} ({RIVERA})."))
A_CLAIM_IN_THE_WAY = adds_claim(f"{THE_WIKIS_WORDS} ({RIVERA}).")
CHANGES_THE_LOOPS_STATE = together(A_CLAIM, writes(f"{TOPIC}/.knotica/loop-state.json", "{}\n"))


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


# --- candidates that cannot be merged -------------------------------------------------------------


def a_sound_source(vault: Path, suggestion: str) -> Candidate:
    return written(vault, suggestion, A_CLAIM)


def a_source_in_conflict(vault: Path, suggestion: str) -> Candidate:
    candidate = written(vault, suggestion, adds_prose(SHARED), A_CLAIM)
    plant(vault, A_CLAIM_IN_THE_WAY)
    return candidate


def a_source_the_guard_refuses(vault: Path, suggestion: str) -> Candidate:
    return written(vault, suggestion, CHANGES_THE_LOOPS_STATE)


def a_source_of_another_history(vault: Path, suggestion: str) -> Candidate:
    return with_no_shared_history(vault, a_sound_source(vault, suggestion))


Makes = Callable[[Path, str], Candidate]


@pytest.mark.parametrize(
    ("makes", "reason", "cause"),
    [
        pytest.param(a_source_in_conflict, CONFLICTED, page_path(SLOW), id="conflict"),
        pytest.param(a_source_the_guard_refuses, GUARDED, "loop-state.json", id="guard"),
        pytest.param(a_source_of_another_history, CONFLICTED, "history", id="no-shared-history"),
    ],
)
@not_yet("its submission answers an error and the source stays at its candidate name")
def test_a_source_that_cannot_be_merged_is_tried_once_and_kept(
    vault: Path, makes: Makes, reason: str, cause: str
) -> None:
    (suggestion,) = opened_sources(vault, 1)
    candidate = makes(vault, suggestion)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE) as asked:
        answered = submission(suggestion)
        asked_by_then = list(asked.commits)
        a_pass(vault)

    assert (answered.is_error, answered.verdict) == (False, REFUSED), answered.text
    ending = ending_of(suggestion)
    assert (ending.reason, cause in ending.text) == (reason, True), ending.text
    assert asked.times(candidate.tip) <= 1
    assert asked.commits == asked_by_then, "the next pass asked for an evaluation again"
    assert kept_under(vault, "loop/c/") == {}
    assert set(candidate.commits) <= commits_kept(vault)
    assert reopen(suggestion)["state"] == "resumed"


@not_yet("its submission answers an error and the source cannot be re-opened")
def test_a_kept_source_is_reopened_and_lands_once_the_conflict_is_gone(vault: Path) -> None:
    (suggestion,) = opened_sources(vault, 1)
    candidate = a_source_in_conflict(vault, suggestion)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE):
        first = submission(suggestion)
        assert first.verdict == REFUSED, first.text
        plant(vault, replaces(page_path(SLOW), f"- {THE_WIKIS_WORDS} ({RIVERA}).\n", ""))
        reopen(suggestion)
        answered = submission(suggestion)

    assert answered.verdict == MERGED, answered.text
    assert is_merged(vault, candidate.tip)


@not_yet("work whose history shares no commit with the wiki's stays at its candidate name")
def test_work_with_no_shared_history_is_refused_and_awaits_rework(vault: Path) -> None:
    candidate = with_no_shared_history(vault, work_candidate(vault, "the-item", adds_prose(SHARED)))
    frozen_baseline()

    with evaluations(vault, NOT_WORSE) as asked:
        a_pass(vault)
        a_pass(vault)

    assert list(kept_under(vault, "work/refused/").values()) == [candidate.tip]
    assert [line.work_item for line in in_flight(begin()).refused] == ["the-item"]
    assert asked.times(candidate.tip) <= 1


# --- candidates open at the same time -------------------------------------------------------------


@not_yet("the second source collides on the files its evaluation wrote and never lands")
def test_two_sources_open_at_once_both_land(vault: Path) -> None:
    one, other = opened_sources(vault, 2)
    first = written(vault, one, together(stores("ames2024a"), adds_prose(SHARED)))
    second = written(vault, other, together(stores("bose2024b"), adds_prose(PRUNING)))
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, leaves_files=True) as asked:
        answered = [submission(one), submission(other)]

    premise(asked.generations[0] == asked.generations[1], "the evaluations take one number")
    assert [answer.verdict for answer in answered] == [MERGED, MERGED], answered[1].text
    assert is_merged(vault, first.tip) and is_merged(vault, second.tip)
    assert ending_of(other).reading == NOT_WORSE


def two_works_that_each_add_a_page(vault: Path) -> list[str]:
    items = {"item-one": "page-one", "item-two": "page-two"}
    branches = {claimed(item): page for item, page in items.items()}
    for branch, page in branches.items():
        writes_a_catalogued_page(branch, page)
    for item in items:
        reply = end(work_item=item, outcome=PUBLISH, mode=APPLY)
        premise(not reply.refused, reply.text)
    return list(kept_under(vault, "loop/c/").values())


def two_sources_that_each_add_a_page(vault: Path) -> list[str]:
    suggestions = opened_sources(vault, 2)
    for branch, page in zip(kept_under(vault, "loop/wip/"), ("page-one", "page-two"), strict=True):
        writes_a_catalogued_page(branch, page)
    both = [
        written(vault, suggestion, stores(f"study202{n}"))
        for n, suggestion in enumerate(suggestions)
    ]
    return [published(vault, candidate).tip for candidate in both]


@pytest.mark.parametrize(
    "makes",
    [
        pytest.param(two_works_that_each_add_a_page, id="work"),
        pytest.param(two_sources_that_each_add_a_page, id="source"),
    ],
)
@not_yet("the second candidate conflicts on the catalog and does not land")
def test_two_candidates_that_each_add_a_page_both_land_with_both_catalog_lines(
    vault: Path, makes: Callable[[Path], list[str]]
) -> None:
    frozen_baseline()
    tips = makes(vault)

    with evaluations(vault, NOT_WORSE):
        a_pass(vault)
        a_pass(vault)

    assert [is_merged(vault, tip) for tip in tips] == [True, True]
    assert len(catalog_lines(vault, "page-one", "page-two")) == 2


@not_yet("its suggestion holds the refusal and no reason of the closed list")
def test_a_source_that_reads_worse_names_that_reason_on_its_suggestion(vault: Path) -> None:
    (suggestion,) = opened_sources(vault, 1)
    a_sound_source(vault, suggestion)
    frozen_baseline()

    with evaluations(vault, WORSE):
        refused_as_worse(suggestion)

    ending = ending_of(suggestion)
    assert (ending.reason, ending.reading) == (WORSE_THAN_BASELINE, WORSE)


# --- a second refusal -----------------------------------------------------------------------------


def goes_on_from_the_first(vault: Path, first: Candidate, _fork: str) -> Candidate:
    return written(vault, first.named, adds_prose(PRUNING))


def starts_over(vault: Path, first: Candidate, fork: str) -> Candidate:
    return written_from(vault, first.named, fork, together(stores("diaz2024d"), adds_prose(PLAIN)))


@pytest.mark.parametrize(
    "again",
    [
        pytest.param(goes_on_from_the_first, id="contains-the-first"),
        pytest.param(starts_over, id="does-not-contain-the-first"),
    ],
)
@not_yet("the second refusal meets the name the first one took")
def test_a_second_refusal_loses_no_commit(
    vault: Path, again: Callable[[Path, Candidate, str], Candidate]
) -> None:
    (suggestion,) = opened_sources(vault, 1)
    fork = head(vault)
    first = a_sound_source(vault, suggestion)
    frozen_baseline()

    with evaluations(vault, WORSE):
        refused_as_worse(suggestion)
        reopen(suggestion)
        second = again(vault, first, fork)
        answered = submission(suggestion)

    assert (answered.is_error, answered.verdict) == (False, REFUSED), answered.text
    assert {*first.commits, second.tip} <= commits_kept(vault)


# --- a source nobody approves any more ------------------------------------------------------------


@not_yet("it is evaluated all the same")
def test_a_source_with_a_dismissed_suggestion_is_not_evaluated(vault: Path) -> None:
    frozen_baseline()
    (suggestion,) = opened_sources(vault, 1)
    candidate = published(vault, a_sound_source(vault, suggestion))
    no_longer_approved(suggestion)

    with evaluations(vault, NOT_WORSE) as asked:
        a_pass(vault)

    assert asked.commits == []
    assert ending_of(suggestion).reason == NOT_APPROVED
    assert candidate.tip in commits_kept(vault)
    assert not is_merged(vault, candidate.tip)


@not_yet("its submission answers an error and the source stays at its candidate name")
def test_a_source_whose_suggestion_is_dismissed_during_the_evaluation_is_not_merged(
    vault: Path,
) -> None:
    (suggestion,) = opened_sources(vault, 1)
    candidate = a_sound_source(vault, suggestion)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE, meanwhile=lambda: no_longer_approved(suggestion)) as asked:
        answered = submission(suggestion)

    assert asked.commits == [candidate.tip]
    assert not is_merged(vault, candidate.tip)
    assert (answered.is_error, answered.verdict) == (False, REFUSED), answered.text
    assert ending_of(suggestion).reason == NOT_APPROVED
    assert candidate.tip in commits_kept(vault)
    assert suggestion_as_read(suggestion)["status"] != "ingested"


# --- an evaluation that failed --------------------------------------------------------------------


@not_yet("it stays at its candidate name with no reason stored")
def test_a_source_whose_evaluation_failed_is_evaluated_again_after_a_reopening(
    vault: Path,
) -> None:
    (suggestion,) = opened_sources(vault, 1)
    candidate = a_sound_source(vault, suggestion)
    frozen_baseline()
    with evaluations(vault, NOT_WORSE, failing_on=candidate.tip) as asked:
        failed = submission(suggestion)

    assert (failed.is_error, asked.commits) == (True, [candidate.tip])
    assert ending_of(suggestion).reason == EVALUATION_FAILED
    assert set(candidate.commits) <= commits_kept(vault)
    reopen(suggestion)

    with evaluations(vault, NOT_WORSE) as asked:
        answered = submission(suggestion)

    assert (asked.commits, answered.verdict) == ([candidate.tip], MERGED), answered.text


@not_yet("it answers the older refusal")
def test_a_failed_evaluation_answers_an_error_over_an_older_refusal(vault: Path) -> None:
    (suggestion,) = opened_sources(vault, 1)
    a_sound_source(vault, suggestion)
    frozen_baseline()
    with evaluations(vault, WORSE):
        refused_as_worse(suggestion)
    reopen(suggestion)
    reworked = written(vault, suggestion, adds_prose(PRUNING))

    with evaluations(vault, WORSE, failing_on=reworked.tip) as asked:
        answered = submission(suggestion)

    assert asked.commits == [reworked.tip]
    assert answered.is_error, answered.text
    assert "source_ingest_open" in answered.text, "the error says to re-open the source"


# --- the ones behind it ---------------------------------------------------------------------------


def nothing_more(_suggestion: str) -> None:
    """The source is still approved when the gate takes it up."""


@pytest.mark.parametrize(
    ("makes", "then", "fails"),
    [
        pytest.param(a_source_in_conflict, nothing_more, False, id="conflict"),
        pytest.param(a_source_the_guard_refuses, nothing_more, False, id="guard"),
        pytest.param(a_source_of_another_history, nothing_more, False, id="no-shared-history"),
        pytest.param(a_sound_source, nothing_more, True, id="evaluation-failed"),
        pytest.param(a_sound_source, no_longer_approved, False, id="not-approved"),
    ],
)
@not_yet("the first candidate keeps its name after its pass")
def test_the_next_candidate_is_taken_up_after_any_ending(
    vault: Path, makes: Makes, then: Callable[[str], None], fails: bool
) -> None:
    frozen_baseline()
    ahead_of, behind = sorted(opened_sources(vault, 2))  # a pass takes them in the names' order
    ahead = published(vault, makes(vault, ahead_of))
    sound = written(vault, behind, together(stores("bose2024b"), adds_prose(PRUNING)))
    waiting = published(vault, sound)
    then(ahead_of)

    with evaluations(vault, NOT_WORSE, failing_on=ahead.tip if fails else None):
        a_pass(vault)
        left = kept_under(vault, "loop/c/")
        a_pass(vault)

    assert left == {waiting.branch: waiting.tip}
    assert is_merged(vault, waiting.tip)
    assert not is_merged(vault, ahead.tip)


@not_yet("a source that conflicts is not kept as a refused one at all")
def test_a_source_that_just_ended_is_never_the_one_pruned(vault: Path) -> None:
    (suggestion,) = opened_sources(vault, 1)
    candidate = a_source_in_conflict(vault, suggestion)
    newer_refused_sources(vault, 5)
    frozen_baseline()

    with evaluations(vault, NOT_WORSE):
        submission(suggestion)

    assert candidate.tip in commits_kept(vault)
    assert len(kept_under(vault, "loop/x/")) == 5


# --- while the vault cannot be written ------------------------------------------------------------


def test_a_source_waits_unchanged_while_another_writer_holds_the_lock_and_then_lands(
    vault: Path,
) -> None:
    frozen_baseline()
    (suggestion,) = opened_sources(vault, 1)
    candidate = published(vault, a_sound_source(vault, suggestion))

    with holding_the_lock_from(vault) as take_the_lock:
        with evaluations(vault, NOT_WORSE, meanwhile=take_the_lock):
            a_pass(vault)
    assert kept_under(vault, "loop/c/") == {candidate.branch: candidate.tip}
    assert ending_of(suggestion).verdict is None

    with evaluations(vault, NOT_WORSE):
        a_pass(vault)

    assert is_merged(vault, candidate.tip)


# --- re-opening a source that conflicted ----------------------------------------------------------


@pytest.fixture
def refused_for_a_conflict(vault: Path) -> Candidate:
    """A source that changed two pages, refused because the wiki changed one of them too and
    gained a remark on a third."""
    (suggestion,) = opened_sources(vault, 1)
    candidate = written(
        vault, suggestion, A_CLAIM, adds_passage("The source adds this remark.", SHARED)
    )
    plant(vault, together(A_CLAIM_IN_THE_WAY, adds_prose(PLAIN)))
    frozen_baseline()
    with evaluations(vault, NOT_WORSE):
        answered = submission(suggestion)
    assert answered.verdict == REFUSED, answered.text
    return candidate


NOT_REOPENED_YET = "a source that conflicts answers an error, so it is never re-opened"


@not_yet(NOT_REOPENED_YET)
def test_reopening_a_conflicted_source_brings_the_wikis_newer_state_and_loses_no_commit(
    vault: Path, refused_for_a_conflict: Candidate
) -> None:
    wikis_tip = head(vault)

    _answered, copy = reopened(vault, refused_for_a_conflict.named)

    assert wikis_tip in run_git(copy, "rev-list", "HEAD").split()
    in_conflict, untouched = page_path(SLOW), page_path(PLAIN)
    assert (copy / in_conflict).read_text() == (vault / in_conflict).read_text()
    assert (copy / untouched).read_text() == (vault / untouched).read_text()
    assert "The source adds this remark." in (copy / page_path(SHARED)).read_text()
    assert (copy / source_path("wang2024flow")).is_file()
    assert run_git(copy, "status", "--porcelain") == ""
    assert set(refused_for_a_conflict.commits) <= commits_kept(vault)


@not_yet(NOT_REOPENED_YET, (AssertionError, UnboundDriverError))
def test_reopening_a_conflicted_source_names_the_pages_to_write_again(
    vault: Path, refused_for_a_conflict: Candidate
) -> None:
    answered, _copy = reopened(vault, refused_for_a_conflict.named)

    assert pages_to_write_again(answered) == {page_path(SLOW)}


@not_yet(NOT_REOPENED_YET)
def test_a_conflicted_source_lands_once_its_page_is_written_again(
    vault: Path, refused_for_a_conflict: Candidate
) -> None:
    suggestion = refused_for_a_conflict.named
    reopened(vault, suggestion)
    again = written(vault, suggestion, adds_claim(f"{THE_SOURCES_WORDS} ({RIVERA})."))

    with evaluations(vault, NOT_WORSE):
        answered = submission(suggestion)

    assert answered.verdict == MERGED, answered.text
    assert is_merged(vault, again.tip)
    landed = (vault / page_path(SLOW)).read_text()
    assert THE_WIKIS_WORDS in landed and THE_SOURCES_WORDS in landed
