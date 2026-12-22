"""Acceptance: a vault's charter, drafted, approved, revised and read.

A dry run answers the rules, the problems and the charter exactly as an apply would store it,
and writes nothing. An apply is a person's act: one commit of ``.knotica/charter.json`` that
records who approved it and when, refused to every other principal. A charter this build
cannot read is never silently rewritten; the merge guard keeps it off the default branch;
and nothing on the answer path reads it.

The scratch vault is the template vault the fixtures build, configured as ``main``.
"""

from __future__ import annotations

import dataclasses
import json
import os
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from drivers.goals_world import (
    asked_questions,
    commits_after,
    head,
    stored_bytes,
    trailers,
)
from drivers.goals_world import completion as a_completion
from drivers.session_world import floor_above_the_build, merge_in_progress, written_state
from drivers.vault_catalog_acts import (
    A_PERSON,
    AN_AGENT,
    APPLY,
    CLI,
    EVERY_KIND,
    KIND,
    MCP,
    NOT_PERSONS,
    VAULT_CHARTER,
    approved,
    charter_act,
    charter_bytes,
    charter_read,
    model_replaced,
    policy_granting_instrument_to_agent,
    policy_granting_only_read,
    read_the_time_around,
    vault_lock_held,
)
from drivers.vault_catalog_answers import (
    ABSENT,
    MALFORMED,
    READ_FAILED,
    SET,
    UNREADABLE,
    charter_state,
    drafted,
    principal_id,
)
from drivers.vault_catalog_surfaces import new_operations
from support.vault import run_git

VAULT = "main"
FIELDS = (KIND, "summary", "covers", "leaves_out", "owner_words")
REQUIRED = (KIND, "summary", "covers", "owner_words")


def a_draft(**overrides: Any) -> dict[str, Any]:
    draft: dict[str, Any] = {
        KIND: "subject",
        "summary": "What agents keep between sessions.",
        "covers": ["workflow memory", "retrieval of past sessions"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I keep this vault to remember how agents remember.",
    }
    draft.update(overrides)
    return draft


def _fake() -> Any:
    from knotica.evals.llm import FakeLLMClient

    return FakeLLMClient(a_completion("unused", []))


def _never_tells_to_declare_as_another(text: str) -> bool:
    lowered = text.lower()
    return not any(words in lowered for words in ("principal_kind", "--principal-kind", "as human"))


# --- drafting -----------------------------------------------------------------------------------


def test_a_dry_run_with_nothing_drafted_answers_one_rule_per_field_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    answered = drafted(charter_act(VAULT))

    assert set(answered.rules) == set(FIELDS)
    assert all(sentence.strip() for sentence in answered.rules.values()), answered.rules
    assert written_state(template_vault) == before


def test_a_dry_run_with_nothing_drafted_answers_one_problem_per_missing_required_field(
    vault_config: Path, template_vault: Path
) -> None:
    answered = drafted(charter_act(VAULT))

    assert sorted(problem.field for problem in answered.problems) == sorted(REQUIRED)


def test_a_dry_run_of_a_valid_draft_with_no_charter_stored_answers_a_new_charter_and_would_commit(
    vault_config: Path, template_vault: Path
) -> None:
    answered = drafted(charter_act(VAULT, a_draft()))

    assert (answered.problems, answered.would_commit) == ([], True)
    assert (answered.is_new, answered.changes) == (True, [])


def test_a_dry_run_answers_the_charter_exactly_as_the_apply_stores_it_with_the_stamp_of_its_call(
    vault_config: Path, template_vault: Path
) -> None:
    with read_the_time_around() as dry_run_time:
        dry = drafted(charter_act(VAULT, a_draft(), declaration=A_PERSON))
    charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    stored = charter_state(charter_read(VAULT))
    assert dry.draft is not None and dry.stamp is not None
    assert {name: dry.draft[name] for name in FIELDS} == {
        name: stored.fields[name] for name in FIELDS
    }
    assert dry_run_time[0].hold(dry.stamp[0]), dry.stamp
    assert dry.stamp[1] == stored.fields["approved_by"]


def test_a_dry_run_writes_nothing_asks_no_model_and_answers_the_same_under_a_held_lock(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)
    with model_replaced(_fake()) as fake:
        free = drafted(charter_act(VAULT, a_draft()))
        with vault_lock_held(template_vault):
            locked = drafted(charter_act(VAULT, a_draft()))

    assert _but_for_the_time(locked) == _but_for_the_time(free)
    assert fake.calls == []
    assert written_state(template_vault) == before


def _but_for_the_time(answer: Any) -> Any:
    """A dry run's answer without the time an apply would stamp: two calls can fall a second apart."""
    draft = {**answer.draft, "approved_at": None} if answer.draft else None
    stamp = (None, answer.stamp[1]) if answer.stamp else None
    return dataclasses.replace(answer, draft=draft, stamp=stamp)


# --- approving and revising ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("declaration", "approver"),
    [
        pytest.param(A_PERSON, "the-owner", id="a-person"),
        pytest.param(None, "owner", id="undeclared"),
    ],
)
def test_an_apply_commits_the_charter_once_stamped_with_the_time_of_the_call_and_the_callers_principal(
    declaration: Any, approver: str, vault_config: Path, template_vault: Path
) -> None:
    before = head(template_vault)

    with read_the_time_around() as call_time:
        answered = drafted(charter_act(VAULT, a_draft(), mode=APPLY, declaration=declaration))

    (commit,) = commits_after(template_vault, before)
    stored = json.loads(stored_bytes(template_vault, VAULT_CHARTER) or b"{}")
    assert (answered.committed, answered.commit) == (True, commit)
    assert call_time[0].hold(stored["approved_at"]), stored
    assert principal_id(stored["approved_by"]) == approver, stored
    assert trailers(template_vault, commit)["Knotica-Principal-Id"] == approver


def test_an_approval_commit_carries_an_operation_of_its_own_and_touches_only_the_charter_and_log(
    vault_config: Path, template_vault: Path
) -> None:
    before = head(template_vault)

    approved(VAULT, a_draft())

    (commit,) = commits_after(template_vault, before)
    changed = set(run_git(template_vault, "show", "--name-only", "--format=", commit).split())
    assert trailers(template_vault, commit)["Knotica-Operation"] in new_operations()
    assert VAULT_CHARTER in changed and changed <= {VAULT_CHARTER, "log.md"}, changed


@pytest.mark.parametrize("surface", [MCP, CLI])
@pytest.mark.parametrize("declaration", NOT_PERSONS, ids=lambda d: d.kind)
def test_an_apply_by_a_principal_that_is_not_a_person_is_refused_access_denied_writing_nothing(
    declaration: Any, surface: str, vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=declaration, surface=surface)

    assert (reply.refused, reply.code) == (True, "ACCESS_DENIED")
    assert written_state(template_vault) == before


@pytest.mark.parametrize("declaration", NOT_PERSONS, ids=lambda d: d.kind)
def test_the_refusal_says_approving_is_a_persons_act_to_ask_for_and_never_to_declare_otherwise(
    declaration: Any, vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_answers import refusal

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=declaration)

    message, fix = refusal(reply)
    assert "person" in (message + fix).lower() and "ask" in (message + fix).lower(), (message, fix)
    assert _never_tells_to_declare_as_another(message + fix), (message, fix)


def test_an_agent_granted_instrument_by_a_policy_is_still_refused_where_the_commit_is_made(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    with policy_granting_instrument_to_agent():
        reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=AN_AGENT)

    assert reply.refused, reply.text
    assert written_state(template_vault) == before


def test_an_apply_equal_to_the_stored_charter_commits_nothing_and_keeps_the_stamp(
    vault_config: Path, template_vault: Path
) -> None:
    approved(VAULT, a_draft())
    stamp = charter_state(charter_read(VAULT)).fields
    before = head(template_vault)

    again = drafted(charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON))

    assert (again.committed, head(template_vault)) == (False, before)
    after = charter_state(charter_read(VAULT)).fields
    assert (after["approved_at"], after["approved_by"]) == (
        stamp["approved_at"], stamp["approved_by"])  # fmt: skip


@pytest.mark.parametrize(
    ("revision", "field"),
    [
        pytest.param(
            {"covers": ["workflow memory", "replay of past sessions"]}, "covers", id="covers"
        ),
        pytest.param({KIND: "project"}, KIND, id="kind"),
    ],
)
def test_an_apply_that_changes_one_field_replaces_the_whole_charter_with_a_new_stamp_in_one_commit(
    revision: dict[str, Any], field: str, vault_config: Path, template_vault: Path
) -> None:
    approved(VAULT, a_draft())
    before = head(template_vault)

    with read_the_time_around() as revision_time:
        answered = drafted(
            charter_act(VAULT, a_draft(**revision), mode=APPLY, declaration=A_PERSON)
        )

    assert len(commits_after(template_vault, before)) == 1
    assert answered.changes == [field]
    stored = charter_state(charter_read(VAULT))
    assert stored.fields[field] == revision[field]
    assert revision_time[0].hold(stored.fields["approved_at"]), stored.fields


def _no_lock(vault: Path) -> Any:
    return nullcontext()


@pytest.mark.parametrize(
    "lock", [pytest.param(_no_lock, id="free"), pytest.param(vault_lock_held, id="lock-held")]
)
def test_an_apply_whose_dry_run_answers_a_problem_is_refused_naming_the_first_and_the_count(
    lock: Any, vault_config: Path, template_vault: Path
) -> None:
    bad = a_draft(summary="", covers=[])
    problems = drafted(charter_act(VAULT, bad)).problems
    before = written_state(template_vault)

    with lock(template_vault):
        reply = charter_act(VAULT, bad, mode=APPLY, declaration=A_PERSON)

    assert (reply.refused, reply.code) == (True, "INVALID_ARGUMENT")
    assert problems[0].field in reply.message, reply.message
    assert str(len(problems)) in reply.message, reply.message
    assert written_state(template_vault) == before


def test_an_apply_of_a_valid_draft_under_a_lock_held_past_its_wait_answers_lock_busy(
    vault_config: Path, template_vault: Path
) -> None:
    charter_act(VAULT)  # the act is published before the lock is taken
    before = written_state(template_vault)

    with vault_lock_held(template_vault):
        reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    assert (reply.refused, reply.code) == (True, "LOCK_BUSY")
    assert written_state(template_vault) == before


def test_an_apply_on_a_vault_whose_writer_floor_is_above_this_build_answers_writer_floor(
    vault_config: Path, template_vault: Path
) -> None:
    charter_act(VAULT)
    floor_above_the_build(template_vault)
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    assert (reply.refused, reply.code) == (True, "WRITER_FLOOR")
    assert written_state(template_vault) == before


def test_an_apply_with_a_merge_in_progress_is_refused_git_error_naming_it_and_leaves_the_merge(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_answers import refusal

    charter_act(VAULT)
    merge_in_progress(template_vault)
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    message, fix = refusal(reply)
    assert reply.code == "GIT_ERROR" and "merge" in message.lower(), (reply.code, message)
    assert "merge" in fix.lower(), fix
    assert written_state(template_vault) == before
    assert (template_vault / ".git" / "MERGE_HEAD").exists(), "the merge is no longer in progress"


# --- what a charter holds -----------------------------------------------------------------------

ONE_WRONG = [
    pytest.param({KIND: None}, KIND, id="no-kind"),
    pytest.param({KIND: "team"}, KIND, id="kind-team"),
    pytest.param({KIND: "Subject"}, KIND, id="kind-in-upper-case"),
    pytest.param({"summary": ""}, "summary", id="empty-summary"),
    pytest.param({"summary": "s" * 1025}, "summary", id="summary-of-1025"),
    pytest.param({"covers": []}, "covers", id="empty-covers"),
    pytest.param({"covers": [f"c{n}" for n in range(13)]}, "covers", id="13-covers"),
    pytest.param({"covers": ["c" * 121]}, "covers", id="a-cover-of-121"),
    pytest.param({"covers": ["one\ntwo"]}, "covers", id="a-cover-with-a-line-break"),
    pytest.param({"covers": ["twice", "twice"]}, "covers", id="a-cover-twice"),
    pytest.param({"leaves_out": [f"l{n}" for n in range(13)]}, "leaves_out", id="13-left-out"),
    pytest.param({"leaves_out": ["one\ntwo"]}, "leaves_out", id="a-left-out-with-a-line-break"),
    pytest.param({"owner_words": ""}, "owner_words", id="empty-owner-words"),
    pytest.param({"owner_words": "o" * 2001}, "owner_words", id="owner-words-of-2001"),
]


@pytest.mark.parametrize(("wrong", "field"), ONE_WRONG)
def test_a_draft_wrong_in_one_way_answers_exactly_one_problem_naming_the_field_and_its_fix(
    wrong: dict[str, Any], field: str, vault_config: Path, template_vault: Path
) -> None:
    draft = {key: value for key, value in a_draft(**wrong).items() if value is not None}

    (problem,) = drafted(charter_act(VAULT, draft)).problems

    assert problem.field == field
    assert problem.message.strip() and problem.fix.strip(), problem


@pytest.mark.parametrize("kind", ["subject", "project", "personal"])
def test_a_draft_at_every_upper_bound_in_characters_outside_the_bmp_answers_no_problem(
    kind: str, vault_config: Path, template_vault: Path
) -> None:
    astral = "\U0001f600"
    draft = {
        KIND: kind,
        "summary": astral * 1024,
        "covers": [chr(0x1F300 + n) * 120 for n in range(12)],
        "leaves_out": [],
        "owner_words": astral * 2000,
    }

    assert drafted(charter_act(VAULT, draft)).problems == []


# --- reading ------------------------------------------------------------------------------------


@pytest.mark.parametrize("surface", [MCP, CLI])
def test_the_read_answers_absent_for_a_vault_with_no_charter(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    assert charter_state(charter_read(VAULT, surface=surface)).state == ABSENT


@pytest.mark.parametrize("surface", [MCP, CLI])
def test_the_read_answers_set_with_every_field_as_stored_and_each_list_in_its_order(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    draft = a_draft(covers=["zeta", "alpha", "mu"], leaves_out=["omega", "beta"])
    with read_the_time_around() as approval_time:
        approved(VAULT, draft)

    read = charter_state(charter_read(VAULT, surface=surface))

    assert read.state == SET
    assert {name: read.fields[name] for name in FIELDS} == draft
    assert approval_time[0].hold(read.fields["approved_at"]), read.fields
    assert principal_id(read.fields["approved_by"]) == A_PERSON.principal_id, read.fields


@pytest.mark.parametrize("surface", [MCP, CLI])
@pytest.mark.parametrize(
    ("content", "reason"),
    [
        pytest.param(b"{ not json", MALFORMED, id="not-json"),
        pytest.param(b"\xff\xfe not text", READ_FAILED, id="not-utf8"),
    ],
)
def test_a_charter_written_by_hand_that_cannot_be_read_answers_unreadable_with_its_reason(
    content: bytes, reason: str, surface: str, vault_config: Path, template_vault: Path
) -> None:
    from drivers.goals_world import commit_file_by_hand

    commit_file_by_hand(template_vault, VAULT_CHARTER, content)
    before = written_state(template_vault)

    read = charter_state(charter_read(VAULT, surface=surface))

    assert (read.state, read.reason) == (UNREADABLE, reason)
    assert written_state(template_vault) == before


@pytest.mark.parametrize("declaration", EVERY_KIND, ids=lambda d: d.kind)
def test_a_principal_of_every_kind_reads_the_charter(
    declaration: Any, vault_config: Path, template_vault: Path
) -> None:
    reply = charter_read(VAULT, declaration=declaration)

    assert charter_state(reply).state == ABSENT


def test_a_principal_under_a_policy_granting_only_read_reads_the_charter(
    vault_config: Path, template_vault: Path
) -> None:
    with policy_granting_only_read():
        reply = charter_read(VAULT, declaration=AN_AGENT)

    assert charter_state(reply).state == ABSENT


# --- a charter this build cannot read -----------------------------------------------------------


def _by_hand(vault: Path, content: bytes) -> None:
    from drivers.goals_world import commit_file_by_hand

    commit_file_by_hand(vault, VAULT_CHARTER, content)


def test_a_newer_charter_reads_set_with_the_fields_this_build_knows(
    vault_config: Path, template_vault: Path
) -> None:
    _by_hand(template_vault, charter_bytes(a_draft(), 2, written_by_a_newer_build="yes"))

    read = charter_state(charter_read(VAULT))

    assert read.state == SET
    assert {name: read.fields[name] for name in FIELDS} == a_draft()


def test_an_apply_over_a_newer_charter_is_refused_invalid_frontmatter_naming_a_newer_knotica(
    vault_config: Path, template_vault: Path
) -> None:
    _by_hand(template_vault, charter_bytes(a_draft(), 2, written_by_a_newer_build="yes"))
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(summary="Changed."), mode=APPLY, declaration=A_PERSON)

    assert (reply.refused, reply.code) == (True, "INVALID_FRONTMATTER")
    assert "newer" in (reply.message + reply.text).lower(), reply.text
    assert written_state(template_vault) == before


def test_an_apply_over_a_charter_of_version_one_keeps_a_field_this_build_does_not_know(
    vault_config: Path, template_vault: Path
) -> None:
    _by_hand(template_vault, charter_bytes(a_draft(), 1, kept_by_every_rewrite={"a": [1, 2]}))

    approved(VAULT, a_draft(summary="A new summary."))

    stored = json.loads(stored_bytes(template_vault, VAULT_CHARTER) or b"{}")
    assert (stored["kept_by_every_rewrite"], stored["summary"]) == ({"a": [1, 2]}, "A new summary.")


@pytest.mark.parametrize(
    "breaking",
    [
        pytest.param({KIND: "team"}, id="kind-team"),
        pytest.param({"covers": [f"c{n}" for n in range(13)]}, id="13-covers"),
    ],
)
def test_a_stored_charter_breaking_a_rule_reads_unreadable_malformed(
    breaking: dict[str, Any], vault_config: Path, template_vault: Path
) -> None:
    _by_hand(template_vault, charter_bytes(a_draft(**breaking), 1))

    read = charter_state(charter_read(VAULT))

    assert (read.state, read.reason) == (UNREADABLE, MALFORMED)


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param(lambda: charter_bytes(a_draft(**{KIND: "team"}), 1), id="kind-team"),
        pytest.param(
            lambda: charter_bytes(a_draft(covers=[f"c{n}" for n in range(13)]), 1), id="13-covers"
        ),
        pytest.param(lambda: b"{ not json", id="not-json"),
    ],
)
def test_an_apply_over_a_charter_that_reads_unreadable_is_refused_invalid_frontmatter(
    stored: Any, vault_config: Path, template_vault: Path
) -> None:
    _by_hand(template_vault, stored())
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    assert (reply.refused, reply.code) == (True, "INVALID_FRONTMATTER")
    assert written_state(template_vault) == before


def _linked_charter(vault: Path, outside: Path, word: str) -> None:
    outside.write_bytes(charter_bytes(a_draft(summary=f"Only out here: {word}."), 1))
    (vault / VAULT_CHARTER).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(outside, vault / VAULT_CHARTER)
    run_git(vault, "add", "--", VAULT_CHARTER)
    run_git(vault, "commit", "-q", "-m", "by hand: a link where the charter belongs")


def test_a_link_standing_at_the_charters_place_reads_unreadable(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    _linked_charter(template_vault, tmp_path / "outside.json", "heliotrope")

    assert charter_state(charter_read(VAULT)).state == UNREADABLE


def test_a_build_carries_no_word_found_only_in_a_charter_reached_through_a_link(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    from drivers.vault_catalog_acts import catalog_created, rebuilt
    from drivers.vault_catalog_world import files_of

    _linked_charter(template_vault, tmp_path / "outside.json", "heliotrope")
    catalog_created(tmp_path / "atlas")
    rebuilt([VAULT])

    holding = [name for name, body in files_of(tmp_path / "atlas").items() if b"heliotrope" in body]
    assert holding == []


def test_an_apply_on_a_vault_whose_charter_is_a_link_is_refused_writing_nothing(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    _linked_charter(template_vault, tmp_path / "outside.json", "heliotrope")
    charter_act(VAULT)
    before = written_state(template_vault)

    reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)

    assert reply.refused, reply.text
    assert written_state(template_vault) == before


# --- the merge guard ----------------------------------------------------------------------------


def _charter_before(change: str) -> None:
    """The charter as the change finds it: absent before an add, approved before the rest."""
    if change == "add":
        assert charter_state(charter_read(VAULT)).state == ABSENT
    else:
        approved(VAULT, a_draft())


def _change_on(vault: Path, branch: str, change: str, at: str) -> None:
    """A commit made by hand on ``branch`` that adds, changes or deletes the vault's charter."""
    from drivers.session_protocol import _commit_on_branch
    from drivers.vault_catalog_world import delete_on_branch

    if change == "delete":
        delete_on_branch(vault, branch, VAULT_CHARTER, at)
    else:
        _commit_on_branch(vault, branch, VAULT_CHARTER, b'{"forged": true}\n', "by hand", at)


@pytest.mark.parametrize("change", ["add", "change", "delete"])
def test_published_work_holding_a_hand_commit_to_the_vault_charter_is_refused_and_kept(
    change: str, vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import NOT_WORSE, begin, frozen_baseline, gate_pass, in_flight
    from drivers.session_protocol import published

    _charter_before(change)
    frozen_baseline()
    branch = published(template_vault, f"charter-{change}")
    _change_on(template_vault, branch, change, "2026-11-21T10:00:00+00:00")
    before = stored_bytes(template_vault, VAULT_CHARTER)

    gate_pass(NOT_WORSE)

    flight = in_flight(begin())
    assert flight.published == []
    assert [kept.work_item for kept in flight.refused] == [f"charter-{change}"]
    assert stored_bytes(template_vault, VAULT_CHARTER) == before


@pytest.mark.parametrize("change", ["add", "change", "delete"])
def test_a_merge_that_would_add_change_or_delete_the_vault_charter_is_refused_naming_it(
    change: str, vault_config: Path, template_vault: Path
) -> None:
    from knotica.core.operation_classes import MergeOperation
    from knotica.core.principal import Principal
    from knotica.core.vcs import MachineRecordMergeError, VaultVcs

    _charter_before(change)
    run_git(template_vault, "branch", "side")
    _change_on(template_vault, "side", change, "2026-11-21T10:00:00+00:00")
    before = head(template_vault)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            "side", principal=Principal("agent", "night-run", "cli"),
            operation=MergeOperation.GATE_MERGE,
        )  # fmt: skip

    assert VAULT_CHARTER in refused.value.paths
    assert head(template_vault) == before


def test_published_work_that_changes_only_a_page_is_judged_and_merged_as_at_the_base(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import NOT_WORSE, begin, frozen_baseline, gate_pass, in_flight
    from drivers.session_protocol import published

    frozen_baseline()
    branch = published(template_vault, "a-page")
    tip = run_git(template_vault, "rev-parse", branch).strip()

    gate_pass(NOT_WORSE)

    flight = in_flight(begin())
    assert (flight.published, flight.refused) == ([], [])
    run_git(template_vault, "merge-base", "--is-ancestor", tip, "HEAD")


# --- nothing on the answer path reads it --------------------------------------------------------

ONLY_IN_THE_CHARTER = "heliotrope"


def test_search_returns_no_hit_for_a_word_found_only_in_the_vaults_charter(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.entry_points import McpClient, _data

    approved(VAULT, a_draft(summary=f"A vault of {ONLY_IN_THE_CHARTER}."))

    found = McpClient().call("search", {"query": ONLY_IN_THE_CHARTER, "vault": VAULT})

    assert _data(found.payload)["results"] == []


def test_the_scope_view_never_lists_the_vaults_machine_folder_as_a_topic(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.control_center import wiki_status
    from drivers.entry_points import _data

    approved(VAULT, a_draft())

    topics = _data(wiki_status("scope", VAULT).payload)["topics"]

    assert ".knotica" not in topics


def test_lint_of_the_vault_reports_nothing_about_its_charter(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.entry_points import McpClient

    approved(VAULT, a_draft(summary=f"A vault of {ONLY_IN_THE_CHARTER}."))

    linted = McpClient().call("tend", {"action": "lint_check", "vault": VAULT})

    text = json.dumps(linted.payload)
    assert VAULT_CHARTER not in text and ONLY_IN_THE_CHARTER not in text, text


def test_the_request_a_query_makes_holds_no_word_found_only_in_the_vaults_charter(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.entry_points import McpClient

    approved(VAULT, a_draft(summary=f"A vault of {ONLY_IN_THE_CHARTER}."))
    question = {"question": "What is agent memory?", "topic": "agentic-systems", "vault": VAULT}

    with model_replaced(_fake()) as fake:
        McpClient().call("query", question)

    assert [text for text in asked_questions(fake) if ONLY_IN_THE_CHARTER in text] == []


# --- the plugin's conversation ------------------------------------------------------------------


def _vault_form() -> tuple[Any, str]:
    """The act spellings, and the charter command's text from its first call of the vault
    charter's read: the vault form of the conversation."""
    from drivers.vault_catalog_surfaces import act_spellings, charter_command_text

    spelled = act_spellings()
    text = charter_command_text()
    assert spelled.charter_read in text, "the charter command never reads a vault's charter"
    return spelled, text[text.index(spelled.charter_read) :]


def test_the_charter_commands_vault_form_reads_the_charter_and_learns_the_rules_from_a_dry_run() -> (
    None
):
    spelled, form = _vault_form()

    assert spelled.charter_dry_run in form
    assert "sentences" in form.lower()


def test_the_charter_commands_vault_form_drafts_with_the_owners_sentences_verbatim() -> None:
    _, form = _vault_form()

    assert "owner_words" in form and "verbatim" in form.lower()


def test_the_charter_commands_vault_form_applies_only_after_approve_and_offers_the_build() -> None:
    spelled, form = _vault_form()

    assert all(word in form for word in ("Approve", "Edit", "Cancel"))
    assert form.index("Approve") < form.index(spelled.charter_apply)
    assert spelled.build in form
    assert not [line for line in form.splitlines() if spelled.build in line and "apply" in line]


def test_the_charter_commands_vault_form_leaves_every_principal_field_empty() -> None:
    import re

    _, form = _vault_form()

    assert re.search(r"principal_(kind|id)\s*=\s*[\"']?\w", form) is None


def test_the_charter_commands_topic_form_still_calls_the_topics_charter_act() -> None:
    from drivers.vault_catalog_surfaces import charter_command_text

    _vault_form()

    assert "goals_action=charter" in charter_command_text()
