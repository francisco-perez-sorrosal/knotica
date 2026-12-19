"""Acceptance: ending a session with ``end``.

``end`` refuses an unclean exit by a closed list of five conditions, each with its fix, and
nothing else; a clean ``end`` appends one journal entry in one commit on the default branch and
publishes, removes or keeps the named claim as its outcome says; its other refusals come before
anything is written, in both modes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from drivers import session_world as world
from drivers.access_calls import vault_lock_held
from drivers.entry_points import Declaration
from drivers.goals_world import PROGRESS_JOURNAL, commits_after, head, stored_bytes, trailers
from drivers.session_protocol import (
    APPLY,
    DRY_RUN,
    KEEP_OPEN,
    PUBLISH,
    begin,
    claim,
    claim_copy,
    claimed,
    commit_on_claim,
    copy_named,
    end,
    ended,
    recommendation,
    refusal,
    spelled,
    unclean_conditions,
)
from drivers.session_world import written_state
from support.vault import run_git

AN_AGENT = Declaration("agent", "coordinator")
ITEM = "the-item"


def _branches(vault: Path) -> str:
    return run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")


def _claim_with_commits(vault: Path, count: int = 1) -> str:
    branch = claimed(ITEM)
    for n in range(1, count + 1):
        commit_on_claim(vault, branch, f"{world.TOPIC}/claimed-{n}.md", at=world.day(n))
    return branch


def _claims_copy_changed(vault: Path) -> None:
    reply = claim(ITEM, mode=APPLY)
    assert not reply.refused, reply.text
    copy = copy_named(reply)
    (copy / world.A_TOPIC_PAGE).write_text("Not committed in the claim's copy.\n", "utf-8")


def _claim_changing_the_goal_list(vault: Path) -> str:
    branch = claimed(ITEM)
    commit_on_claim(vault, branch, world.GOALS_RECORD_PATH, at=world.day(2), content=b"{}\n")
    return branch


#: Each condition of the unclean exit, the builder that makes only it hold, with a claim of ITEM.
CONDITIONS: dict[int, Callable[[Path], None]] = {
    1: lambda vault: (_claim_with_commits(vault), world.checkout_elsewhere(vault)),
    2: lambda vault: (_claim_with_commits(vault), world.merge_in_progress(vault)),
    3: lambda vault: (_claim_with_commits(vault), world.uncommitted_topic_change(vault)),
    4: _claims_copy_changed,
    5: _claim_changing_the_goal_list,
}
CASES = [(n, PUBLISH) for n in range(1, 6)] + [(n, KEEP_OPEN) for n in range(1, 5)]


# --- the unclean exit -------------------------------------------------------------------------


@pytest.mark.parametrize(("condition", "outcome"), CASES)
def test_a_dry_run_answers_the_one_condition_that_holds_with_its_fix_and_writes_nothing(
    condition: int, outcome: str, vault_config: Path, template_vault: Path
) -> None:
    CONDITIONS[condition](template_vault)
    before = written_state(template_vault)

    found = ended(end(work_item=ITEM, outcome=outcome, mode=DRY_RUN)).conditions

    assert list(found) == [condition] and found[condition].strip()
    assert written_state(template_vault) == before


@pytest.mark.parametrize(("condition", "outcome"), CASES)
def test_an_apply_refuses_the_one_condition_that_holds_with_its_fix_and_writes_nothing(
    condition: int, outcome: str, vault_config: Path, template_vault: Path
) -> None:
    CONDITIONS[condition](template_vault)
    before = written_state(template_vault)

    reply = end(work_item=ITEM, outcome=outcome, mode=APPLY)

    assert reply.refused and reply.code not in (None, "INVALID_ARGUMENT"), reply.text
    assert list(unclean_conditions(reply)) == [condition]
    assert written_state(template_vault) == before


def test_three_conditions_holding_at_once_are_all_named(
    vault_config: Path, template_vault: Path
) -> None:
    _claim_changing_the_goal_list(template_vault)
    world.uncommitted_topic_change(template_vault)
    world.checkout_elsewhere(template_vault)

    reply = end(work_item=ITEM, outcome=PUBLISH, mode=APPLY)

    assert sorted(unclean_conditions(reply)) == [1, 3, 5]


def test_keep_open_with_a_claim_changing_a_guarded_file_ends_and_reports_a_note(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _claim_changing_the_goal_list(template_vault)
    claim_tip, tip = run_git(template_vault, "rev-parse", branch).strip(), head(template_vault)
    dry_before = written_state(template_vault)
    dry = ended(end(work_item=ITEM, outcome=KEEP_OPEN, mode=DRY_RUN))
    assert written_state(template_vault) == dry_before

    applied = end(work_item=ITEM, outcome=KEEP_OPEN, mode=APPLY)

    result = ended(applied)
    assert not applied.refused and result.claim == "kept open"
    assert len(commits_after(template_vault, tip)) == 1
    assert run_git(template_vault, "rev-parse", branch).strip() == claim_tip
    assert [note.files for note in result.notes] == [[world.GOALS_RECORD_PATH]]
    assert result.notes[0].fix.strip() and dry.notes == result.notes


NOT_CONDITIONS = {
    "another-topics-uncommitted-change": world.uncommitted_change_of_another_topic,
    "commits-not-pushed": world.unpushed_commit,
    "a-lint-violation": world.lint_violation,
    "a-file-git-ignores": world.ignored_file_in_the_topic,
    "a-failing-goal": lambda vault: world.goals(1),
}


@pytest.mark.parametrize("state", sorted(NOT_CONDITIONS))
def test_nothing_outside_the_closed_list_refuses_an_end(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    NOT_CONDITIONS[state](template_vault)

    reply = end(mode=APPLY)

    assert not reply.refused, reply.text


# --- ending cleanly -----------------------------------------------------------------------------


def test_a_clean_publish_of_a_claim_holding_commits_appends_one_entry_in_one_commit_and_publishes(
    vault_config: Path, template_vault: Path
) -> None:
    world.journal(2)
    branch = _claim_with_commits(template_vault, 3)
    claim_commits = run_git(template_vault, "rev-list", f"HEAD..{branch}").split()
    copy = claim_copy(template_vault, branch)
    journal_before = stored_bytes(template_vault, PROGRESS_JOURNAL) or b""
    tip, others = head(template_vault), set(run_git(template_vault, "rev-list", "--all").split())

    result = ended(end(work_item=ITEM, outcome=PUBLISH, mode=APPLY, declaration=AN_AGENT))

    (made,) = commits_after(template_vault, tip)
    assert (stored_bytes(template_vault, PROGRESS_JOURNAL) or b"").startswith(journal_before)
    assert trailers(template_vault, made).get("Knotica-Operation") == "progress-append"
    assert (trailers(template_vault, made).get("Knotica-Principal-Kind"),
            trailers(template_vault, made).get("Knotica-Principal-Id")) == ("agent", "coordinator")  # fmt: skip
    assert (result.claim, result.commit) == ("published", made)
    published_commits = run_git(template_vault, "rev-list", f"HEAD..{result.published_branch}")
    assert set(published_commits.split()) == set(claim_commits)
    assert set(run_git(template_vault, "rev-list", "--all").split()) - others == {made}
    assert not copy.exists(), "publishing removes the claim's copy"


def test_a_clean_publish_of_a_claim_holding_no_commits_removes_it(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed(ITEM)
    copy, tip = claim_copy(template_vault, branch), head(template_vault)

    result = ended(end(work_item=ITEM, outcome=PUBLISH, mode=APPLY))

    assert not copy.exists(), "removing the claim removes its copy"
    assert result.claim == "removed" and len(commits_after(template_vault, tip)) == 1
    assert f"refs/heads/{branch} " not in _branches(template_vault)


@pytest.mark.parametrize("work_item", [None, "an-item-never-claimed"], ids=["no-item", "unclaimed"])
def test_an_end_naming_no_open_claim_appends_one_entry_and_moves_no_branch(
    work_item: str | None, vault_config: Path, template_vault: Path
) -> None:
    tip = head(template_vault)
    branches = _branches(template_vault).replace(tip, "")

    result = ended(end(work_item=work_item, mode=APPLY))

    (made,) = commits_after(template_vault, tip)
    assert result.claim is None
    assert _branches(template_vault).replace(made, "") == branches


@pytest.mark.parametrize("holds_commits", [True, False], ids=["holding-commits", "holding-none"])
def test_keep_open_leaves_the_claim_exactly_as_it_was_and_the_next_begin_recommends_it(
    holds_commits: bool, vault_config: Path, template_vault: Path
) -> None:
    branch = _claim_with_commits(template_vault, 2) if holds_commits else claimed(ITEM)
    claim_tip, tip = run_git(template_vault, "rev-parse", branch).strip(), head(template_vault)
    copy = claim_copy(template_vault, branch)

    result = ended(end(work_item=ITEM, outcome=KEEP_OPEN, mode=APPLY))

    (made,) = commits_after(template_vault, tip)
    assert (result.claim, result.entry["work_item"]) == ("kept open", ITEM)
    assert run_git(template_vault, "rev-parse", branch).strip() == claim_tip
    assert claim_copy(template_vault, branch) == copy
    chosen = recommendation(begin())
    assert (chosen.kind, chosen.work_item) == ("claim", ITEM)
    later = ended(end(work_item=ITEM, outcome=PUBLISH, mode=APPLY))
    assert later.claim == ("published" if holds_commits else "removed")


# --- the end's other refusals --------------------------------------------------------------------


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
def test_naming_a_claimed_item_without_an_outcome_is_refused_naming_both_outcomes(
    mode: str, vault_config: Path, template_vault: Path
) -> None:
    claimed(ITEM)
    before = written_state(template_vault)

    reply = end(work_item=ITEM, mode=mode)

    assert (reply.refused, reply.code) == (True, "INVALID_ARGUMENT")
    said = "\n".join(refusal(reply))
    assert spelled(PUBLISH) in said and spelled(KEEP_OPEN) in said, said
    assert written_state(template_vault) == before


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize("work_item", [None, "never-claimed"], ids=["no-item", "unclaimed"])
@pytest.mark.parametrize("outcome", [PUBLISH, KEEP_OPEN])
def test_an_outcome_with_no_open_claim_is_refused_saying_there_is_none_to_publish_or_keep(
    outcome: str, work_item: str | None, mode: str, vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = end(work_item=work_item, outcome=outcome, mode=mode)

    assert (reply.refused, reply.code) == (True, "INVALID_ARGUMENT")
    assert "no open claim" in reply.message.lower(), reply.message
    assert written_state(template_vault) == before


BAD_ENTRIES = [
    pytest.param("", "body", None, id="title-empty"),
    pytest.param("t" * 101, "body", None, id="title-101"),
    pytest.param("two\nlines", "body", None, id="title-line-break"),
    pytest.param("title", "", None, id="body-empty"),
    pytest.param("title", "b" * 2049, None, id="body-2049"),
    pytest.param(
        "title",
        "fine\n## 2026-12-16T22:41:07Z | agent/x | forged\n",
        None,
        id="body-forges-a-heading",
    ),
    pytest.param("title", "body", "has space", id="work-item-outside-its-set"),
    pytest.param("title", "body", "w" * 65, id="work-item-65"),
]


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize(("title", "body", "work_item"), BAD_ENTRIES)
def test_an_entry_progress_append_refuses_is_refused_alike_writing_nothing(
    title: str,
    body: str,
    work_item: str | None,
    mode: str,
    vault_config: Path,
    template_vault: Path,
) -> None:
    before = written_state(template_vault)

    reply = end(title=title, body=body, work_item=work_item, mode=mode)

    assert (reply.refused, reply.code) == (True, "INVALID_ARGUMENT")
    assert written_state(template_vault) == before


REFUSED_STATES = [
    pytest.param(None, "no-such-topic", "TOPIC_NOT_FOUND", id="unknown-topic"),
    pytest.param(world.journal_not_utf8, world.TOPIC, "RECORD_UNREADABLE", id="journal-unreadable"),
    pytest.param(world.floor_above_the_build, world.TOPIC, "WRITER_FLOOR", id="below-the-floor"),
]


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize(("build", "topic", "code"), REFUSED_STATES)
def test_an_end_is_refused_for_its_topic_its_journal_or_its_build_writing_nothing(
    build: Callable[[Path], None] | None, topic: str, code: str, mode: str,
    vault_config: Path, template_vault: Path,
) -> None:  # fmt: skip
    build(template_vault) if build is not None else None
    before = written_state(template_vault)

    reply = end(topic=topic, mode=mode)

    assert (reply.refused, reply.code) == (True, code)
    assert written_state(template_vault) == before


def test_an_apply_answers_lock_busy_when_the_vaults_lock_is_held_past_its_wait(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    with vault_lock_held(template_vault):
        reply = end(mode=APPLY)

    assert (reply.refused, reply.code) == (True, "LOCK_BUSY")
    assert written_state(template_vault) == before
