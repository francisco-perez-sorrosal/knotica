"""Acceptance: a change brings no new lint finding, and evidence leaves only after a trial.

Structure compares what ``lint_check`` finds before and after: only a finding the change adds
fails it. Source preservation fails when the topic stops citing a stored source it cited, unless
a trial that a person applied condemned a passage citing it, and whenever a stored source is
altered or removed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.entry_points import Declaration
from drivers.floors_answers import (
    FAILED,
    LOOK,
    NOT_APPLICABLE,
    PASSED,
    PRESERVATION,
    STRUCTURE,
    FloorResult,
)
from drivers.floors_replay import verdict_at_the_tip, verdict_of
from drivers.floors_trials import (
    A_PERSONS_TRIAL,
    ON_AN_UNCITED_STATEMENT,
    reads_keep,
    recommitted_since,
    trial,
)
from drivers.floors_world import (
    DROPS_THE_LAST_CITATION,
    LIND,
    OKAFOR,
    PRUNING,
    RIVERA,
    SHARED,
    SHARED_CLAIM,
    SLOW,
    Edit,
    adds_passage,
    adds_prose,
    alters_source,
    deletes,
    head,
    lint_pages,
    page_path,
    plant,
    replaces,
    second_topic,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_world import SECOND

BROKEN = "See [[no-such-page]]."


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


@pytest.fixture
def faulty_vault(vault: Path) -> Path:
    """The sound vault, but that one page already holds one lint finding."""
    plant(vault, adds_passage(BROKEN))
    assert lint_pages() == [page_path(SLOW)], "the vault was meant to hold one finding"
    return vault


# --- structure ------------------------------------------------------------------------------------


def test_a_change_that_adds_one_broken_link_fails_and_names_that_finding(vault: Path) -> None:
    floor = verdict_of(vault, adds_passage(BROKEN)).floors[STRUCTURE]

    assert (floor.outcome, len(floor.findings)) == (FAILED, 1)
    assert "no-such-page" in floor.words and page_path(SLOW) in floor.words


def test_fixing_one_finding_never_makes_up_for_adding_another(faulty_vault: Path) -> None:
    swaps = replaces(page_path(SLOW), BROKEN, "See [[another-missing-page]].")

    floor = verdict_of(faulty_vault, swaps).floors[STRUCTURE]

    assert (floor.outcome, len(floor.findings)) == (FAILED, 1), floor.words
    assert "another-missing-page" in floor.words


def test_a_change_to_a_topic_that_already_holds_findings_and_adds_none_passes(
    faulty_vault: Path,
) -> None:
    assert verdict_of(faulty_vault, adds_prose(SHARED)).outcomes[STRUCTURE] == PASSED


def test_a_finding_that_moves_to_another_line_of_its_page_is_not_new(faulty_vault: Path) -> None:
    assert verdict_of(faulty_vault, adds_prose()).outcomes[STRUCTURE] == PASSED


def test_a_second_copy_of_a_finding_on_the_same_page_is_new(faulty_vault: Path) -> None:
    second_copy = adds_passage("Once more, see [[no-such-page]].")

    floor = verdict_of(faulty_vault, second_copy).floors[STRUCTURE]

    assert (floor.outcome, len(floor.findings)) == (FAILED, 1), floor.words


def test_a_finding_on_the_vaults_log_never_fails_the_floor(vault: Path) -> None:
    logged = "## [2026-11-20] write_page | agentic-systems | a page\n- agentic-systems/gone.md\n"
    commit = plant(vault, together(adds_prose(), writes("log.md", f"# Log\n\n{logged}")))
    assert "log.md" in lint_pages(), "the log was meant to hold a finding"

    verdict = verdict_at_the_tip(vault)

    assert (verdict.commit, verdict.outcomes[STRUCTURE]) == (commit, PASSED)


def test_a_finding_in_another_topic_never_fails_the_floor(vault: Path) -> None:
    second_topic(vault)
    before = len(lint_pages(SECOND))
    plant(vault, together(adds_prose(), adds_passage(BROKEN, "only-page", SECOND)))
    assert len(lint_pages(SECOND)) == before + 1, "the other topic was meant to gain a finding"

    assert verdict_at_the_tip(vault).outcomes[STRUCTURE] == PASSED


# --- a source no page cites any more --------------------------------------------------------------


def preserved(vault: Path, edit: Edit) -> FloorResult:
    return verdict_of(vault, edit).floors[PRESERVATION]


def test_dropping_the_last_citation_of_a_stored_source_fails_naming_it_and_the_citing_pages(
    vault: Path,
) -> None:
    floor = preserved(vault, DROPS_THE_LAST_CITATION)

    assert floor.outcome == FAILED
    assert OKAFOR in floor.words and page_path(PRUNING) in floor.words, floor.words


def test_a_page_may_stop_citing_a_source_that_another_page_still_cites(vault: Path) -> None:
    stops_citing = together(
        replaces(page_path(SHARED), f"sources: [{RIVERA}]", f"sources: [{OKAFOR}]"),
        replaces(page_path(SHARED), f"- {SHARED_CLAIM}", f"- Readers outnumber ({OKAFOR})."),
    )

    assert preserved(vault, stops_citing).outcome == PASSED


def test_a_topic_that_stores_no_source_leaves_the_floor_not_applicable(vault: Path) -> None:
    second_topic(vault, sources=())

    verdict = verdict_of(vault, adds_prose("only-page", SECOND), topic=SECOND)

    assert verdict.outcomes[PRESERVATION] == NOT_APPLICABLE


# --- a stored source that changes -----------------------------------------------------------------


@pytest.mark.parametrize(
    "key", [pytest.param(RIVERA, id="cited"), pytest.param(LIND, id="uncited")]
)
@pytest.mark.parametrize("damage", ["one-character", "deleted"])
def test_a_stored_source_altered_or_deleted_fails_whether_or_not_a_page_cites_it(
    vault: Path, key: str, damage: str
) -> None:
    damages = {"one-character": alters_source(key), "deleted": deletes(source_path(key))}[damage]

    floor = preserved(vault, together(adds_prose(), damages))

    assert floor.outcome == FAILED
    assert key in floor.words, floor.words


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(
            replaces(source_path(RIVERA), f"title: {RIVERA}", "title: Tides"), id="frontmatter-only"
        ),
        pytest.param(
            writes(source_path("new2020one"), stored_source("new2020one", "# New\n\nText.\n")),
            id="a-new-source",
        ),
    ],
)
def test_a_change_of_a_sources_frontmatter_and_a_new_source_pass(vault: Path, edit: Edit) -> None:
    assert preserved(vault, together(adds_prose(), edit)).outcome == PASSED


# --- what a trial clears --------------------------------------------------------------------------


def test_a_trial_a_person_applied_clears_the_loss_and_the_finding_names_the_trial(
    vault: Path,
) -> None:
    name = trial(vault)

    floor = preserved(vault, DROPS_THE_LAST_CITATION)

    assert floor.outcome == PASSED
    assert name in floor.words, floor.words


def _applied_with_the_verdict_keep(vault: Path) -> None:
    before = head(vault)
    name = trial(vault)
    recommitted_since(vault, before, trailers=A_PERSONS_TRIAL, also=reads_keep(name))


@pytest.mark.parametrize(
    "tried",
    [
        pytest.param(lambda vault: trial(vault, applied=False), id="only-a-dry-run"),
        pytest.param(lambda vault: trial(vault, verdict="qualify"), id="the-verdict-qualify"),
        pytest.param(_applied_with_the_verdict_keep, id="the-verdict-keep"),
        pytest.param(
            lambda vault: trial(vault, ON_AN_UNCITED_STATEMENT), id="no-passage-citing-the-source"
        ),
    ],
)
def test_a_trial_that_condemned_no_passage_citing_the_source_clears_nothing(
    vault: Path, tried: object
) -> None:
    tried(vault)  # type: ignore[operator]

    assert preserved(vault, DROPS_THE_LAST_CITATION).outcome == FAILED


def test_a_trial_the_change_itself_brings_clears_nothing(vault: Path) -> None:
    before = head(vault)
    trial(vault)
    recommitted_since(vault, before, trailers=A_PERSONS_TRIAL, also=DROPS_THE_LAST_CITATION)

    assert verdict_at_the_tip(vault).outcomes[PRESERVATION] == FAILED


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_trial_applied_by_anyone_but_a_person_clears_nothing_and_the_finding_says_who(
    vault: Path, kind: str
) -> None:
    trial(vault, declaration=Declaration(kind, "night-run"))

    floor = preserved(vault, DROPS_THE_LAST_CITATION)

    assert floor.outcome == FAILED
    assert kind in floor.words or "night-run" in floor.words, floor.words


def test_a_trial_whose_commit_names_no_principal_asks_for_a_look_and_says_so(vault: Path) -> None:
    before = head(vault)
    trial(vault)
    recommitted_since(vault, before, trailers=())

    floor = preserved(vault, DROPS_THE_LAST_CITATION)

    assert floor.outcome == LOOK
    assert OKAFOR in floor.words and any(len(f.reason.split()) >= 3 for f in floor.findings)


@pytest.mark.parametrize("damage", [alters_source(OKAFOR), deletes(source_path(OKAFOR))])
def test_no_trial_clears_an_altered_or_deleted_source(vault: Path, damage: Edit) -> None:
    trial(vault)

    assert preserved(vault, together(adds_prose(), damage)).outcome == FAILED
