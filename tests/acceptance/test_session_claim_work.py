"""Acceptance: working on a claim: starting from refused work, reading and storing on a claim.

A claim of an item whose refused work awaits rework starts from that work, holding its commits,
and leaves the refused work kept as it was. ``read_page`` given a claim's handle reads the page
as it stands on the claim; ``store_source`` given the handle stores on the claim. With no handle,
or with an open ingest session's branch, both do what they did before.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers import session_world as world
from drivers.entry_points import McpClient, page_content
from drivers.goals_world import head
from drivers.session_protocol import (
    APPLY,
    KEEP_OPEN,
    NOT_WORSE,
    PUBLISH,
    WORSE,
    begin,
    claim,
    claim_copy,
    claimed,
    commit_on_claim,
    copy_named,
    end,
    ended,
    frozen_baseline,
    gate_pass,
    handle,
    in_flight,
    ingest_session,
    read_page,
    started_from,
    store_on,
    write_on,
)
from drivers.session_world import Gap, written_state
from support.vault import run_git

P1, P2 = f"{world.TOPIC}/refused-p1.md", f"{world.TOPIC}/refused-p2.md"


def _tip(vault: Path, ref: str) -> str:
    return run_git(vault, "rev-parse", ref).strip()


def _commits(vault: Path, ref: str) -> set[str]:
    return set(run_git(vault, "rev-list", f"HEAD..{ref}").split())


def _paths_at(vault: Path, ref: str) -> set[str]:
    return set(run_git(vault, "ls-tree", "-r", "--name-only", ref).split())


# --- a claim's own copy ---------------------------------------------------------------------


def test_a_claim_names_its_copy_on_its_branch_and_says_it_started_from_no_refused_work(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = claim("free-item", mode=APPLY)

    branch, copy = handle(reply), copy_named(reply)
    assert started_from(reply) is None
    assert run_git(copy, "symbolic-ref", "HEAD").strip() == f"refs/heads/{branch}"
    after = written_state(template_vault)
    assert (after.tracked, after.untracked, after.staged, after.checked_out) == (
        before.tracked, before.untracked, before.staged, before.checked_out)  # fmt: skip


# --- starting from refused work ----------------------------------------------------------------


@pytest.fixture
def refused_g001(vault_config: Path, template_vault: Path) -> tuple[str, set[str]]:
    """g-001's published work holding pages P1 and P2, refused at the gate; its kept branch
    and its commits, as begin lists them."""
    (goal_id, *_) = world.goals(2)
    assert goal_id == "g-001"
    branch = claimed(goal_id)
    commit_on_claim(template_vault, branch, P1, at=world.day(3))
    commit_on_claim(template_vault, branch, P2, at=world.day(4))
    assert not end(work_item=goal_id, outcome=PUBLISH, mode=APPLY).refused
    frozen_baseline()
    gate_pass(WORSE)
    (kept,) = in_flight(begin()).refused
    return kept.branch, _commits(template_vault, kept.branch)


def test_a_claim_of_an_item_with_refused_work_holds_its_commits_and_names_it(
    refused_g001: tuple[str, set[str]], template_vault: Path
) -> None:
    refused_branch, refused_commits = refused_g001
    refused_tip = _tip(template_vault, refused_branch)

    reply = claim("g-001", mode=APPLY)

    assert started_from(reply) == refused_branch
    assert refused_commits <= _commits(template_vault, handle(reply))
    assert _tip(template_vault, refused_branch) == refused_tip
    assert in_flight(begin()).refused == []


def test_a_dry_run_claim_names_the_refused_work_it_would_start_from_and_writes_nothing(
    refused_g001: tuple[str, set[str]], template_vault: Path
) -> None:
    refused_branch, _ = refused_g001
    before = written_state(template_vault)

    reply = claim("g-001")

    assert started_from(reply) == refused_branch
    assert written_state(template_vault) == before


def test_rework_that_merges_brings_both_pages_and_the_new_one_and_keeps_the_refused_work(
    refused_g001: tuple[str, set[str]], template_vault: Path
) -> None:
    refused_branch, _ = refused_g001
    refused_tip = _tip(template_vault, refused_branch)
    branch = claimed("g-001")
    assert not write_on(branch, "reworked-page").is_error
    assert not end(work_item="g-001", outcome=PUBLISH, mode=APPLY).refused

    gate_pass(NOT_WORSE)

    on_default = _paths_at(template_vault, "HEAD")
    assert {P1, P2} <= on_default and any(p.endswith("reworked-page.md") for p in on_default)
    assert _tip(template_vault, refused_branch) == refused_tip
    assert in_flight(begin()).refused == []


def test_rework_that_is_refused_again_awaits_rework_and_keeps_the_earlier_refused_work(
    refused_g001: tuple[str, set[str]], template_vault: Path
) -> None:
    refused_branch, _ = refused_g001
    refused_tip = _tip(template_vault, refused_branch)
    branch = claimed("g-001")
    assert not write_on(branch, "reworked-page").is_error
    assert not end(work_item="g-001", outcome=PUBLISH, mode=APPLY).refused

    gate_pass(WORSE)

    (awaiting,) = in_flight(begin()).refused
    assert awaiting.work_item == "g-001" and awaiting.branch != refused_branch
    assert _tip(template_vault, refused_branch) == refused_tip


# --- reading a page from a claim ------------------------------------------------------------------


DEFAULT_VERSION = page_content(world.TOPIC, "page-p").replace(
    "A page written by an acceptance scenario.", "The default branch's version."
)


def _session_a_keeps_page_p_open(on_default_too: bool) -> str:
    if on_default_too:
        written = McpClient().call(
            "write_page",
            {"topic": world.TOPIC, "page": "page-p", "content": DEFAULT_VERSION,
             "summary": "the default version", "vault": world.VAULT},
        )  # fmt: skip
        assert not written.is_error, written.payload
    branch = claimed("item-c")
    assert not write_on(branch, "page-p").is_error
    assert not end(work_item="item-c", outcome=KEEP_OPEN, mode=APPLY).refused
    return branch


def test_a_later_session_reads_the_claims_version_of_a_page_kept_open(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _session_a_keeps_page_p_open(on_default_too=True)

    read = read_page("page-p", handle=branch)

    assert not read.is_error, read.payload
    assert "A page written by an acceptance scenario." in read.payload["body"]


def test_reading_with_no_handle_still_gives_the_default_branchs_version(
    vault_config: Path, template_vault: Path
) -> None:
    _session_a_keeps_page_p_open(on_default_too=True)

    read = read_page("page-p")

    assert "The default branch's version." in read.payload["body"]


def test_reading_with_no_handle_a_page_only_the_claim_holds_is_refused_as_before(
    vault_config: Path, template_vault: Path
) -> None:
    _session_a_keeps_page_p_open(on_default_too=False)

    read = read_page("page-p")

    assert read.is_error and read.payload["error"]["code"] == "PAGE_NOT_FOUND"


def test_reading_with_a_handle_that_names_no_claim_or_ingest_session_is_refused_writing_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    read = read_page("agent-memory", handle="no-such-claim")

    assert read.is_error, read.payload
    assert written_state(template_vault) == before


def test_reading_a_missing_page_with_no_handle_refuses_page_not_found_as_at_the_base(
    vault_config: Path, template_vault: Path
) -> None:
    read = read_page("no-such-page")

    assert read.is_error and read.payload["error"]["code"] == "PAGE_NOT_FOUND"


# --- storing a source on a claim ---------------------------------------------------------------------


def test_a_source_and_a_page_on_a_gaps_claim_land_one_commit_each_and_publish_together(
    vault_config: Path, template_vault: Path
) -> None:
    world.gap_record(template_vault, [Gap("gap-q")])
    branch = claimed("gap-q")
    claim_start, tip = _tip(template_vault, branch), head(template_vault)

    stored, written = store_on(branch, "q2026"), write_on(branch, "q-page")

    assert (stored.is_error, written.is_error) == (False, False), (stored.payload, written.payload)
    assert run_git(template_vault, "rev-list", "--count", f"{claim_start}..{branch}").strip() == "2"
    assert head(template_vault) == tip
    result = ended(end(work_item="gap-q", outcome=PUBLISH, mode=APPLY))
    holds = _paths_at(template_vault, result.published_branch)
    assert any("q2026" in p for p in holds) and any(p.endswith("q-page.md") for p in holds)


def test_storing_with_an_empty_candidate_stores_on_the_default_branch_as_at_the_base(
    vault_config: Path, template_vault: Path
) -> None:
    tip = head(template_vault)

    stored = store_on("", "plain2026")

    assert not stored.is_error, stored.payload
    assert run_git(template_vault, "rev-list", "--count", f"{tip}..HEAD").strip() == "1"


@pytest.mark.parametrize("write", ["store_source", "write_page"])
def test_an_ingest_sessions_branch_still_takes_its_writes_as_at_the_base(
    write: str, vault_config: Path, template_vault: Path
) -> None:
    branch = ingest_session(template_vault)
    branch_tip, tip = _tip(template_vault, branch), head(template_vault)

    result = store_on(branch, "ingest2026") if write == "store_source" else write_on(branch, "x")

    assert not result.is_error, result.payload
    assert run_git(template_vault, "rev-list", "--count", f"{branch_tip}..{branch}").strip() == "1"
    assert head(template_vault) == tip


def test_storing_with_a_handle_that_names_no_claim_or_ingest_session_is_refused_writing_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    stored = store_on("no-such-claim", "lost2026")

    assert stored.is_error
    assert written_state(template_vault) == before


def test_a_claims_copy_is_left_clean_by_writes_on_the_claim(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("free-item")

    assert not write_on(branch, "clean-copy").is_error

    status = run_git(claim_copy(template_vault, branch), "status", "--porcelain")
    assert status == "", status
