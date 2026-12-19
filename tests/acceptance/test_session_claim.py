"""Acceptance: claiming a work item, writing on the claim, and the protocol's determinism.

A claim is the item's work-in-progress branch, made from the default branch's tip without a
commit; a second claim of the same item (in any letter case) is refused naming who holds it as
far as git shows. ``write_page`` with the claim's handle as ``candidate`` writes on the claim;
an empty ``candidate`` writes on the default branch as before. ``begin``, the claim and ``end``
are decided from the vault alone, ask no model and stay within their time bound.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from drivers import session_world as world
from drivers.entry_points import Declaration, McpClient
from drivers.goals_world import head, model_replaced
from drivers.session_protocol import (
    APPLY,
    CLI,
    DRY_RUN,
    KEEP_OPEN,
    MCP,
    PUBLISH,
    Reply,
    begin,
    claim,
    claimed,
    claims_from_two_processes,
    commit_on_claim,
    default_branch,
    end,
    ended,
    handle,
    write_on,
)
from drivers.session_world import written_state
from drivers.vault_history import principal
from support.vault import run_git

AN_AGENT = Declaration("agent", "coordinator")
A_PERSON_BLOCK = principal("human", "owner", "cli", "write-page")


def _tip(vault: Path, branch: str) -> str:
    return run_git(vault, "rev-parse", f"refs/heads/{branch}").strip()


# --- making a claim ------------------------------------------------------------------------


def test_a_claim_with_apply_makes_the_branch_from_the_default_tip_and_commits_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    tip, branch_name = head(template_vault), default_branch(template_vault)
    before = written_state(template_vault)

    branch = handle(claim("free-item", mode=APPLY))

    assert _tip(template_vault, branch) == tip
    assert (head(template_vault), default_branch(template_vault)) == (tip, branch_name)
    after = written_state(template_vault)
    assert (after.tracked, after.untracked, after.staged) == (
        before.tracked, before.untracked, before.staged)  # fmt: skip


def test_a_claim_with_dry_run_answers_the_handle_it_would_make_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    would = handle(claim("free-item", mode=DRY_RUN))

    assert written_state(template_vault) == before
    assert would == claimed("free-item")


@pytest.mark.parametrize("second", ["held-item", "HELD-Item"], ids=["same-name", "other-case"])
def test_a_second_claim_of_a_held_item_is_refused_naming_the_item_and_its_branch(
    second: str, vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("held-item")
    before = written_state(template_vault)

    reply = claim(second, mode=APPLY)

    assert reply.refused and reply.code not in (None, "INVALID_ARGUMENT"), reply.text
    assert "held-item" in reply.message and branch in reply.message
    assert written_state(template_vault) == before


def test_a_refusal_of_a_claim_holding_commits_names_its_first_principal_and_newest_time(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("held-item")
    commit_on_claim(
        template_vault, branch, f"{world.TOPIC}/a.md", at=world.day(3), trailers=A_PERSON_BLOCK
    )
    commit_on_claim(template_vault, branch, f"{world.TOPIC}/b.md", at=world.day(7))

    reply = claim("held-item", mode=APPLY)

    assert "owner" in reply.message and "2026-11-07" in reply.message, reply.message


def test_a_refusal_of_a_claim_holding_no_commits_says_git_shows_no_holder(
    vault_config: Path, template_vault: Path
) -> None:
    claimed("held-item")

    reply = claim("held-item", mode=DRY_RUN)

    assert reply.refused and "no holder" in reply.message.lower(), reply.message


def test_two_claims_of_one_item_started_together_from_two_processes_leave_exactly_one(
    vault_config: Path, template_vault: Path
) -> None:
    replies = claims_from_two_processes("raced-item")

    assert sorted(reply.refused for reply in replies) == [False, True]
    assert [r.code for r in replies if r.refused][0] not in (None, "INVALID_ARGUMENT")


BAD_NAMES = [
    pytest.param("", "INVALID_ARGUMENT", id="empty"),
    pytest.param("w" * 65, "INVALID_ARGUMENT", id="65-characters"),
    pytest.param("has space", "INVALID_ARGUMENT", id="outside-the-alphabet"),
    pytest.param("two..dots", "INVALID_ARGUMENT", id="two-dots-in-a-row"),
    pytest.param("trailing.", "INVALID_ARGUMENT", id="trailing-dot"),
    pytest.param("trailing/", "INVALID_ARGUMENT", id="trailing-slash"),
    pytest.param("part/.hidden", "INVALID_ARGUMENT", id="part-beginning-with-a-dot"),
    pytest.param("name.lock", "INVALID_ARGUMENT", id="ending-in-lock"),
]


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize(("name", "code"), BAD_NAMES)
def test_a_name_no_work_item_or_branch_can_carry_is_refused_naming_its_rule(
    name: str, code: str, mode: str, vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = claim(name, mode=mode)

    assert (reply.refused, reply.code) == (True, code)
    assert reply.message.strip()
    assert written_state(template_vault) == before


def test_a_claim_on_an_unknown_topic_is_refused_topic_not_found(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = claim("free-item", mode=APPLY, topic="no-such-topic")

    assert (reply.refused, reply.code) == (True, "TOPIC_NOT_FOUND")
    assert written_state(template_vault) == before


def test_a_claim_from_a_build_below_the_writer_floor_is_refused_writer_floor(
    vault_config: Path, template_vault: Path
) -> None:
    world.floor_above_the_build(template_vault)
    before = written_state(template_vault)

    reply = claim("free-item", mode=APPLY)

    assert (reply.refused, reply.code) == (True, "WRITER_FLOOR")
    assert written_state(template_vault) == before


# --- writing on a claim ------------------------------------------------------------------------


def test_write_page_with_a_claims_handle_lands_one_commit_on_the_claim_and_not_on_the_default(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("free-item")
    tip, claim_tip = head(template_vault), _tip(template_vault, branch)

    written = write_on(branch, "a-page-on-the-claim", AN_AGENT)

    assert not written.is_error, written.payload
    assert run_git(template_vault, "rev-list", "--count", f"{claim_tip}..{branch}").strip() == "1"
    assert head(template_vault) == tip


def test_write_page_with_an_empty_candidate_still_commits_on_the_default_branch_while_a_claim_is_open(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("free-item")
    claim_tip, tip = _tip(template_vault, branch), head(template_vault)

    written = McpClient().write_page(world.TOPIC, "a-page-as-today", "a write")

    assert not written.is_error, written.payload
    assert run_git(template_vault, "rev-list", "--count", f"{tip}..HEAD").strip() == "1"
    assert _tip(template_vault, branch) == claim_tip


@pytest.mark.parametrize("item_holds_commits", [True, False], ids=["published", "removed"])
def test_write_page_with_the_handle_of_an_ended_claim_is_refused_writing_nothing(
    item_holds_commits: bool, vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("ended-item")
    commit_on_claim(
        template_vault, branch, f"{world.TOPIC}/x.md", at=world.day(2)
    ) if item_holds_commits else None
    assert not end(work_item="ended-item", outcome=PUBLISH, mode=APPLY).refused
    before = written_state(template_vault)

    written = write_on(branch, "too-late")

    assert written.is_error
    text = str(written.payload).lower()
    assert "no open claim" in text and "claim" in text.split("no open claim", 1)[1], text
    assert written_state(template_vault) == before


def test_write_page_with_the_handle_of_a_claim_kept_open_still_writes_on_it(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("kept-item")
    assert not end(work_item="kept-item", outcome=KEEP_OPEN, mode=APPLY).refused
    claim_tip = _tip(template_vault, branch)

    written = write_on(branch, "after-keep-open")

    assert not written.is_error, written.payload
    assert run_git(template_vault, "rev-list", "--count", f"{claim_tip}..{branch}").strip() == "1"


# --- determinism, cost and bounds --------------------------------------------------------------


def test_begin_answers_the_same_a_day_later_on_an_unchanged_vault(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import clock_at

    world.journal(2)
    world.goals(2)
    with clock_at("2026-12-01T09:00:00Z"):
        first = begin().answer
    with clock_at("2026-12-02T09:00:00Z"):
        second = begin().answer

    assert first == second


def test_two_dry_runs_of_end_differ_only_in_the_entrys_time_and_id(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import clock_at

    world.journal(1)
    with clock_at("2026-12-01T09:00:00Z"):
        first = ended(end(work_item="free-item"))
    with clock_at("2026-12-02T09:00:00Z"):
        second = ended(end(work_item="free-item"))

    assert first.entry is not None and second.entry is not None
    differing = {k for k in first.entry if first.entry[k] != second.entry.get(k)}
    assert differing <= {"at", "id"}
    assert (first.claim, first.conditions, first.notes) == (
        second.claim,
        second.conditions,
        second.notes,
    )


def test_no_act_asks_the_model_or_writes_a_spend_or_evaluation_record(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.goals_world import FailingModel

    world.goals(1)
    fake = FailingModel()
    before = head(template_vault)
    with model_replaced(fake):
        begin()
        claimed("free-item")
        end(work_item="free-item", outcome=KEEP_OPEN, mode=APPLY)
    created = run_git(template_vault, "log", "--name-only", "--format=", f"{before}..HEAD")
    untracked = run_git(template_vault, "ls-files", "--others", "-z").split("\0")

    assert fake.requests == 0
    touched = [p for p in created.split() + untracked if p]
    assert [p for p in touched if any(w in p for w in ("spend", "eval-runs", "metrics"))] == []


@pytest.fixture
def large_vault(vault_config: Path, template_vault: Path) -> Path:
    world.large_history(template_vault)  # 10,000 pages of the topic in 1,000 commits
    return template_vault


@pytest.mark.parametrize(
    "act",
    ["begin", "claim with apply", "end with dry-run", "end with apply"],
)
def test_each_act_returns_within_sixty_seconds_on_a_vault_of_ten_thousand_pages(
    act: str, large_vault: Path
) -> None:
    calls = {
        "begin": lambda: begin(),
        "claim with apply": lambda: claim("big-item", mode=APPLY),
        "end with dry-run": lambda: end(),
        "end with apply": lambda: end(mode=APPLY),
    }
    started = time.monotonic()

    reply = calls[act]()

    assert time.monotonic() - started < 60 and not reply.refused, reply.text


# --- the sealed sibling ----------------------------------------------------------------------------

MARKER = "sealed-sibling-marker-7f3a"
SIBLING = f"Which method does the source name, {MARKER}?"


def _leaks(reply: Reply) -> list[str]:
    digests = [
        hashlib.new(name, SIBLING.encode()).hexdigest() for name in ("sha256", "sha1", "md5")
    ]
    found = [MARKER] if MARKER in reply.text else []
    found += [d for d in digests if d in reply.text or d[:12] in reply.text]
    found += ["its length"] if len(SIBLING) in _integers(reply.answer) else []
    return found


def _integers(value: object) -> list[int]:
    """Every integer anywhere in an answer (a truth value is not one)."""
    if isinstance(value, dict):
        return [n for item in value.values() for n in _integers(item)]
    if isinstance(value, list):
        return [n for item in value for n in _integers(item)]
    return [value] if isinstance(value, int) and not isinstance(value, bool) else []


@pytest.mark.parametrize("closed", [False, True], ids=["before-close", "after-first-close"])
@pytest.mark.parametrize("surface", [MCP, CLI])
def test_no_answer_of_any_act_holds_the_sibling_its_length_or_a_digest_of_it(
    closed: bool, surface: str, vault_config: Path, template_vault: Path
) -> None:
    (goal_id,) = world.goals(1, siblings=[SIBLING])
    world.goal_checked(goal_id, passes=True) if closed else None

    replies = [
        begin(surface=surface),
        claim(goal_id, mode=DRY_RUN, surface=surface),
        claim(goal_id, mode=APPLY, surface=surface),
        end(work_item=goal_id, outcome=KEEP_OPEN, mode=DRY_RUN, surface=surface),
        end(work_item=goal_id, outcome=KEEP_OPEN, mode=APPLY, surface=surface),
    ]

    assert [_leaks(reply) for reply in replies] == [[]] * 5
