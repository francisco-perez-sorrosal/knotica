"""Acceptance: every new or changed claim cites a stored source.

A claim is an item under the heading "Key claims". Only a claim that the topic did not already
hold, word for word and with the same sources, is judged. It passes when one of its citations is
a stored source and none of its links is to a source that is not stored.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.floors_answers import FAILED, NOT_APPLICABLE, PASSED, TRACEABILITY
from drivers.floors_replay import verdict_of
from drivers.floors_world import (
    OKAFOR,
    PLAIN,
    RIVERA,
    SHARED,
    SLOW,
    SLOW_CLAIM,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    link,
    page_path,
    plant,
    replaces,
    sound_vault,
    together,
)

NOT_STORED = "ghost1999none"
CLAIMS_OF_SLOW = "## Key claims\n\n"


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


@pytest.mark.parametrize(
    "claim",
    [
        pytest.param("Stores double at night.", id="no-citation"),
        pytest.param(f"Stores double, see {link(NOT_STORED)}.", id="a-link-to-no-stored-source"),
        pytest.param(f"Stores double at night ({NOT_STORED}).", id="a-key-of-no-stored-source"),
        pytest.param(
            f"Stores double ({RIVERA}), see {link(NOT_STORED)}.",
            id="a-sound-citation-and-a-link-to-no-stored-source",
        ),
        pytest.param(f"Stores double at night, see [[{SHARED}]].", id="only-another-page"),
        pytest.param(
            f"Stores double at night ({RIVERA}).\n  - By a factor nobody wrote down.",
            id="an-item-below-a-sound-item",
        ),
    ],
)
def test_a_new_claim_that_cannot_be_followed_to_a_stored_source_fails(
    vault: Path, claim: str
) -> None:
    floor = verdict_of(vault, adds_claim(claim)).floors[TRACEABILITY]

    assert (floor.outcome, len(floor.findings)) == (FAILED, 1), floor.words


@pytest.mark.parametrize(
    "claim",
    [
        pytest.param(f"Stores double at night, see {link(RIVERA)}.", id="a-link"),
        pytest.param(f"Stores double at night, says {RIVERA} once.", id="a-key-in-plain-text"),
        pytest.param(
            f"Stores double at night when\n  no reader looks at them\n  for a week ({RIVERA}).",
            id="over-several-lines-cited-on-the-last",
        ),
    ],
)
def test_a_new_claim_that_cites_a_stored_source_passes(vault: Path, claim: str) -> None:
    floor = verdict_of(vault, adds_claim(claim)).floors[TRACEABILITY]

    assert (floor.outcome, floor.examined) == (PASSED, 1), floor.words


@pytest.mark.parametrize(
    "section",
    [
        pytest.param("### KEY CLAIMS\n\n- Stores double at night.", id="another-level-and-case"),
        pytest.param("### key claims\n\n1. Stores double at night.", id="a-numbered-item"),
        pytest.param(
            f"### Key claims\n\n- Held ({RIVERA}).\n\n#### Later\n\n- Stores double at night.",
            id="under-a-deeper-heading-of-the-section",
        ),
    ],
)
def test_the_section_is_known_by_its_words_whatever_the_level_and_ends_at_its_own_level(
    vault: Path, section: str
) -> None:
    floor = verdict_of(vault, adds_passage(section, PLAIN)).floors[TRACEABILITY]

    assert floor.outcome == FAILED
    assert "double at night" in floor.words


REWRAPPED = SLOW_CLAIM.replace("without a pause", "without\n  a   pause")


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(
            replaces(page_path(SLOW), f"- {SLOW_CLAIM}", f"- {REWRAPPED}"),
            id="only-its-white-space-and-wrapping-changed",
        ),
        pytest.param(
            together(
                replaces(page_path(SLOW), f"- {SLOW_CLAIM}\n", ""), adds_claim(SLOW_CLAIM, SHARED)
            ),
            id="moved-unchanged-to-another-page",
        ),
    ],
)
def test_a_claim_the_topic_already_held_is_not_judged_as_new(vault: Path, edit: Edit) -> None:
    floor = verdict_of(vault, edit).floors[TRACEABILITY]

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words


def test_an_old_claim_with_no_citation_is_not_judged_when_its_page_is_edited_elsewhere(
    vault: Path,
) -> None:
    plant(vault, adds_claim("An old remark that nobody ever cited."))

    floor = verdict_of(vault, adds_prose()).floors[TRACEABILITY]

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words


def test_a_claim_of_the_same_words_that_now_cites_another_source_is_judged(vault: Path) -> None:
    said = "Balance is kept for a year, says {}."
    plant(vault, adds_claim(said.format(link(RIVERA, "the study"))))
    cites_another = replaces(page_path(SLOW), link(RIVERA, "the study"), link(OKAFOR, "the study"))

    floor = verdict_of(vault, cites_another).floors[TRACEABILITY]

    assert (floor.outcome, floor.examined) == (PASSED, 1), floor.words


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(adds_passage("- A remark with no citation."), id="an-item-outside-it"),
        pytest.param(
            replaces(page_path(SLOW), CLAIMS_OF_SLOW, f"{CLAIMS_OF_SLOW}These are held.\n\n"),
            id="a-sentence-of-prose-inside-it",
        ),
    ],
)
def test_what_is_not_an_item_of_the_section_is_not_judged_as_a_claim(
    vault: Path, edit: Edit
) -> None:
    floor = verdict_of(vault, edit).floors[TRACEABILITY]

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words
