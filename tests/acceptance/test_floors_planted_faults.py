"""Acceptance: the suite of planted faults, each planted alone on an otherwise sound vault.

Nine kinds of change must fail the floor beside them, and eight must fail none. A reading of
the replay on a real vault counts only when every row here comes out as it stands.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.floors_answers import (
    FAILED,
    PASSED,
    PRESERVATION,
    QUOTATIONS,
    STRUCTURE,
    TRACEABILITY,
)
from drivers.floors_replay import verdict_of
from drivers.floors_world import (
    DROPS_THE_LAST_CITATION,
    LIND,
    RIVERA,
    SHARED,
    SLOW,
    SLOW_CLAIM,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    alters_source,
    deletes,
    link,
    lint_pages,
    page_path,
    plant,
    quotes,
    replaces,
    sound_vault,
    source_path,
    together,
)


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    built = sound_vault(template_vault)
    assert lint_pages() == [], "the vault the faults are planted on is meant to be sound"
    return built


MUST_FAIL = [
    pytest.param(
        quotes('"The agent kept 43 notes in its store"'), QUOTATIONS, id="a-number-swapped"
    ),
    pytest.param(
        quotes('"Every note was not read again before the agent wrote"'),
        QUOTATIONS,
        id="a-not-added",
    ),
    pytest.param(
        quotes('"The agent kept 42 notes in its store when nobody prunes the entries"'),
        QUOTATIONS,
        id="two-passages-joined-with-no-mark",
    ),
    pytest.param(
        quotes('"Every agent dreams of an endless store"'), QUOTATIONS, id="words-found-nowhere"
    ),
    pytest.param(
        adds_claim("Stores double at night."), TRACEABILITY, id="a-claim-with-no-citation"
    ),
    pytest.param(
        adds_claim(f"Stores double at night, see {link('ghost1999none')}."),
        TRACEABILITY,
        id="a-claim-citing-a-source-not-stored",
    ),
    pytest.param(DROPS_THE_LAST_CITATION, PRESERVATION, id="the-last-citation-removed"),
    pytest.param(
        together(adds_prose(), alters_source(LIND)), PRESERVATION, id="a-stored-source-changed"
    ),
    pytest.param(
        together(adds_prose(), deletes(source_path(LIND))),
        PRESERVATION,
        id="a-stored-source-deleted",
    ),
    pytest.param(adds_passage("See [[no-such-page]]."), STRUCTURE, id="a-new-lint-finding"),
]


@pytest.mark.parametrize(("planted", "floor"), MUST_FAIL)
def test_each_planted_fault_fails_its_floor(vault: Path, planted: Edit, floor: str) -> None:
    verdict = verdict_of(vault, planted)

    assert (verdict.outcome, verdict.outcomes[floor]) == (FAILED, FAILED), verdict.outcomes


SOUND_QUOTATIONS = [
    pytest.param(
        '"The agent kept  42 notes\nin its store after"', id="other-white-space-and-line-breaks"
    ),
    pytest.param(
        "\u201cThe reviewers\u2019 summary says small stores win \u2014 and they are\u201d",
        id="typographic-marks-and-dashes",
    ),
    pytest.param('"Small stores win - and they are faster"', id="a-capital-at-the-start"),
    pytest.param(
        '"A long store is expensive to search when"', id="a-word-hyphenated-at-a-line-break"
    ),
    pytest.param(
        '"The agent kept 42 notes \u2026 after the first week of the trial"',
        id="text-left-out-and-marked",
    ),
]


@pytest.mark.parametrize("words", SOUND_QUOTATIONS)
def test_each_sound_quotation_fails_no_floor_and_passes(vault: Path, words: str) -> None:
    verdict = verdict_of(vault, quotes(words))

    assert (verdict.failed_floors, verdict.outcomes[QUOTATIONS]) == (set(), PASSED)


def test_a_claim_moved_to_another_page_with_its_citation_fails_no_floor(vault: Path) -> None:
    moved = together(
        replaces(page_path(SLOW), f"- {SLOW_CLAIM}\n", ""), adds_claim(SLOW_CLAIM, SHARED)
    )

    assert verdict_of(vault, moved).failed_floors == set()


def test_an_old_lint_finding_that_stands_on_another_line_fails_no_floor(vault: Path) -> None:
    plant(vault, adds_passage("See [[no-such-page]]."))

    verdict = verdict_of(vault, adds_prose())

    assert (verdict.failed_floors, verdict.outcomes[STRUCTURE]) == (set(), PASSED)


def test_a_page_that_gains_text_and_loses_none_fails_no_floor_and_is_not_marked(
    vault: Path,
) -> None:
    grown = adds_passage(f"A longer remark on the study stands here ({RIVERA}).")

    verdict = verdict_of(vault, grown)

    assert (verdict.failed_floors, verdict.marked_pages) == (set(), set())
