"""Acceptance: one verdict names what every floor found.

A change is planted as one commit on a sound scratch vault and read by the replay. All four
floors answer whatever any of them finds, each with what it examined and each finding in words;
a floor with nothing to judge says so, and what cannot be read asks a person to look. No model
is asked, and the same change is always judged the same.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.floors_answers import (
    FAILED,
    FLOORS,
    LOOK,
    NOT_APPLICABLE,
    PASSED,
    PRESERVATION,
    QUOTATIONS,
    STRUCTURE,
    TRACEABILITY,
)
from drivers.floors_replay import run_replay, verdict_at_the_tip, verdict_of
from drivers.floors_world import (
    DROPS_THE_LAST_CITATION,
    OKAFOR,
    PLAIN,
    PRUNING,
    RIVERA,
    SLOW,
    adds_claim,
    adds_passage,
    adds_prose,
    page_path,
    plant,
    quotes,
    second_topic,
    sound_vault,
    together,
    writes,
)
from drivers.session_world import SECOND

A_SOUND_CHANGE = together(
    adds_claim(f"Notes were read again before each new one ({RIVERA})."),
    quotes('"The agent kept 42 notes in its store"'),
)
BREAKS_ALL_FOUR = together(
    adds_claim("Nobody ever measured this at all."),
    quotes('"The agent kept 24 notes in its store"'),
    adds_passage("See [[no-such-page]]."),
    DROPS_THE_LAST_CITATION,
)


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def test_a_sound_change_passes_all_four_floors_and_says_how_much_each_examined(
    vault: Path,
) -> None:
    verdict = verdict_of(vault, A_SOUND_CHANGE)

    assert verdict.outcome == PASSED
    assert verdict.outcomes == dict.fromkeys(FLOORS, PASSED)
    assert (verdict.floors[TRACEABILITY].examined, verdict.floors[QUOTATIONS].examined) == (1, 1)
    assert min(verdict.floors[floor].examined for floor in FLOORS) > 0


def test_a_change_that_breaks_all_four_floors_gets_one_failed_verdict_naming_all_four(
    vault: Path,
) -> None:
    verdict = verdict_of(vault, BREAKS_ALL_FOUR)

    assert verdict.outcome == FAILED
    assert verdict.failed_floors == set(FLOORS)


@pytest.mark.parametrize(
    ("floor", "page", "at_fault"),
    [
        (TRACEABILITY, SLOW, "Nobody ever measured this"),
        (QUOTATIONS, SLOW, "24 notes in its store"),
        (STRUCTURE, SLOW, "no-such-page"),
        (PRESERVATION, PRUNING, OKAFOR),
    ],
)
def test_each_finding_names_its_page_what_is_at_fault_and_the_reason_in_words(
    vault: Path, floor: str, page: str, at_fault: str
) -> None:
    verdict = verdict_of(vault, BREAKS_ALL_FOUR)

    naming = [f for f in verdict.floors[floor].findings if at_fault in f.words]
    assert naming, verdict.floors[floor].words
    assert any(page_path(page) in f.words for f in naming), verdict.floors[floor].words
    assert all(len(f.reason.split()) >= 3 for f in naming), "the reason is not said in words"


def test_a_sentence_of_plain_prose_leaves_claims_and_quotations_not_applicable(
    vault: Path,
) -> None:
    verdict = verdict_of(vault, adds_prose())

    assert (verdict.outcomes[TRACEABILITY], verdict.outcomes[QUOTATIONS]) == (
        NOT_APPLICABLE,
        NOT_APPLICABLE,
    )
    assert (verdict.floors[TRACEABILITY].examined, verdict.floors[QUOTATIONS].examined) == (0, 0)


def _becomes_a_link(root: Path) -> None:
    (root / page_path(PLAIN)).unlink()
    (root / page_path(PLAIN)).symlink_to(f"{SLOW}.md")


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(writes(page_path(PLAIN), b"\xff\xfe not text \x00" * 60), id="not-text"),
        pytest.param(_becomes_a_link, id="a-link-standing-in-for-a-file"),
    ],
)
def test_a_page_that_cannot_be_read_asks_for_a_look_with_the_reason_and_the_floors_still_answer(
    vault: Path, edit: object
) -> None:
    verdict = verdict_of(vault, edit)  # type: ignore[arg-type]

    looks = [f for r in verdict.floors.values() if r.outcome == LOOK for f in r.findings]
    assert verdict.outcome == LOOK
    assert verdict.failed_floors == set() and set(verdict.floors) == set(FLOORS)
    assert any(page_path(PLAIN) in f.words and f.reason for f in looks), looks


def test_a_page_that_cannot_be_read_does_not_hide_a_fault_on_another_page(vault: Path) -> None:
    unreadable = writes(page_path(PLAIN), b"\xff\xfe not text \x00" * 60)

    verdict = verdict_of(vault, together(unreadable, adds_claim("Nobody measured this either.")))

    assert (verdict.outcome, verdict.outcomes[TRACEABILITY]) == (FAILED, FAILED)


def test_files_of_another_topic_are_named_as_not_judged_and_ask_for_a_look(vault: Path) -> None:
    second_topic(vault)

    verdict = verdict_of(vault, together(A_SOUND_CHANGE, adds_prose("only-page", SECOND)))

    assert verdict.failed_floors == set()
    assert (verdict.outcome, verdict.not_judged) == (LOOK, (page_path("only-page", SECOND),))


def test_no_model_is_asked_while_the_floors_run(vault: Path) -> None:
    plant(vault, BREAKS_ALL_FOUR)

    ran = run_replay()

    assert (ran.run.exit_code, ran.model_requests) == (0, 0), ran.run.stderr


def test_the_same_change_judged_twice_gets_the_same_verdict(vault: Path) -> None:
    plant(vault, BREAKS_ALL_FOUR)

    assert verdict_at_the_tip(vault) == verdict_at_the_tip(vault)


def test_a_verdict_names_the_version_of_the_rules_that_judged(vault: Path) -> None:
    assert verdict_of(vault, A_SOUND_CHANGE).rules_version != ""
