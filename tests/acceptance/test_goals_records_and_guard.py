"""Acceptance: reading the goals, the sibling sealed until a first close, the records a
later build or a hand wrote, and the merge guard over the two records.

``goals.read`` answers the pass rate in each of its states, the charter and the current
goals, paged; no unit of knotica answers an open goal's sibling, its length or a digest of
it. Fields a build does not know ride through every rewrite; a record of a higher version
is read but never written; a record that contradicts itself reads ``unreadable``. A merge
into the default branch that would add, change or delete either record is refused.
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

import pytest

from drivers.entry_points import McpClient
from drivers.goals_world import (
    CHARTER_RECORD,
    GOALS_RECORD,
    STORED_SOURCE,
    a_charter,
    a_goal,
    answer,
    approve,
    call,
    charter_call,
    check,
    citing,
    commit_file_by_hand,
    edit_goals_record_by_hand,
    first_approval,
    goal_entries,
    head,
    items_by_id,
    kept,
    model_replaced,
    preview,
    read_goals,
    refusal,
)
from knotica.evals.llm import FakeLLMClient
from support.vault import run_git

MARKER = "Zephyrine marker sentence about quokka lattices"


# --- the pass rate's states and paging --------------------------------------------------


def test_a_topic_with_no_record_reads_absent(vault_config: Path, template_vault: Path) -> None:
    read = read_goals()

    assert read["goals"] == {"state": "absent"}
    assert read["charter"]["state"] == "absent" and read["items"] == []


def test_a_charter_with_every_goal_retired_reads_none_approved(
    vault_config: Path, template_vault: Path
) -> None:
    (goal_id,) = first_approval(1)
    approve([], retire=[goal_id])

    assert read_goals()["goals"] == {"state": "none_approved"}


def test_approved_goals_read_counted_zero_of_n_with_the_charter_stamped(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(3)

    read = read_goals()

    assert read["goals"] == {"state": "counted", "passing": 0, "total": 3}
    assert read["charter"]["state"] == "set" and read["charter"]["approved_at"]
    assert read["charter"]["approved_by"]["kind"] == "human"
    assert [item["rank"] for item in read["items"]] == [1, 2, 3]


@pytest.mark.parametrize(("which", "ids"), [("all", 3), ("passing", 1), ("failing", 2)])
def test_which_filters_the_current_goals(
    vault_config: Path, template_vault: Path, which: str, ids: int
) -> None:
    first, *_ = first_approval(3)
    with model_replaced(FakeLLMClient([citing(STORED_SOURCE)])):
        check(first)

    assert len(read_goals(which=which)["items"]) == ids


@pytest.mark.parametrize(("limit", "refused"), [(0, True), (1, False), (50, False), (51, True)])
def test_the_limit_holds_at_its_edges(
    vault_config: Path, template_vault: Path, limit: int, refused: bool
) -> None:
    first_approval(2)

    assert call("goals", "read", limit=limit).is_error is refused


def test_a_cursor_pages_through_every_goal_once(vault_config: Path, template_vault: Path) -> None:
    first_approval(5)
    page_one = answer(call("goals", "read", limit=2))

    page_two = answer(call("goals", "read", limit=2, cursor=page_one["next_cursor"]))

    assert page_one["has_more"] is True and page_one["total_count"] == 5
    assert [i["rank"] for i in page_one["items"] + page_two["items"]] == [1, 2, 3, 4]


# --- the sealed sibling -----------------------------------------------------------------


def _sealed_world() -> str:
    """One approved goal whose sibling holds the marker text; the goal's id."""
    approve([a_goal(1, sibling=f"{MARKER}?")], charter=a_charter())
    (goal_id,) = items_by_id(read_goals())
    return goal_id


def _every_read_answer(goal_id: str) -> str:
    client = McpClient()
    previewed = preview(goal_id).payload
    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        confirmed = check(goal_id)
        # Ask something other than the sibling: query echoes its question, and the point is that no
        # unit reveals the sibling, not that query forgets what its caller typed.
        queried = client.call(
            "query", {"topic": "agentic-systems", "question": "What does this topic cover?"}
        )
    answers = [
        read_goals(),
        previewed,
        confirmed,
        queried.payload,
        call("hot", "read").payload,
        call("progress", "read").payload,
        *(
            client.call("wiki_status", {"view": v}).payload
            for v in ("summary", "scope", "attention")
        ),
        client.call("vault", {"action": "overview"}).payload,
        client.call(
            "improve", {"action": "golden", "golden_action": "load", "topic": "agentic-systems"}
        ).payload,
    ]
    return json.dumps(answers, ensure_ascii=False)


def test_no_unit_answers_an_open_goals_sibling_its_length_or_its_digest(
    vault_config: Path, template_vault: Path
) -> None:
    sibling = f"{MARKER}?"
    goal_id = _sealed_world()

    seen = _every_read_answer(goal_id)

    assert MARKER not in seen
    assert hashlib.sha256(sibling.encode()).hexdigest() not in seen
    assert f'"sibling_length": {len(sibling)}' not in seen
    assert "sibling" not in items_by_id(read_goals())[goal_id]


def test_a_closed_goal_reads_its_sibling_and_its_check(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id = _sealed_world()
    with model_replaced(FakeLLMClient([citing(STORED_SOURCE), citing(STORED_SOURCE)])):
        check(goal_id)

    item = items_by_id(read_goals())[goal_id]

    assert item["sibling"] == f"{MARKER}?" and item["sibling_check"]["verdict"] == "pass"


# --- records a later build or a hand wrote ----------------------------------------------


@pytest.mark.parametrize("seed", range(4))
def test_unknown_fields_ride_through_every_approval_and_verdict(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    rng = random.Random(seed)
    by_id = first_approval(2)
    unknown = {"later_field": rng.randint(0, 999), "nested_later": {"x": [rng.random()]}}
    edit_goals_record_by_hand(template_vault, lambda r: _add_unknown(r, unknown))
    for step in range(3):
        if rng.random() < 0.5:
            with model_replaced(FakeLLMClient([citing(rng.choice([STORED_SOURCE, "no2000x"]))])):
                check(rng.choice(list(by_id)))
        else:
            approve([*(kept(i, d) for i, d in by_id.items()), a_goal(50 + step)])
            by_id = {i["id"]: by_id.get(i["id"], a_goal(50 + step)) for i in read_goals()["items"]}
        record = json.loads((template_vault / GOALS_RECORD).read_text(encoding="utf-8"))
        assert {k: record.get(k) for k in unknown} == unknown
        kept_goals = [g for g in goal_entries(record) if g["id"] in _first_two(record)]
        assert all({k: g.get(k) for k in unknown} == unknown for g in kept_goals)


def _add_unknown(record: dict[str, Any], unknown: dict[str, Any]) -> None:
    record.update(unknown)
    for goal in goal_entries(record):
        goal.update(unknown)


def _first_two(record: dict[str, Any]) -> set[str]:
    return {g["id"] for g in goal_entries(record)[:2]}


def test_a_record_of_a_higher_version_is_read_but_both_writers_refuse_it(
    vault_config: Path, template_vault: Path
) -> None:
    by_id = first_approval(1)
    edit_goals_record_by_hand(template_vault, lambda r: r.update(schema_version=99))
    (goal_id,) = by_id

    read = read_goals()

    assert read["goals"]["state"] == "counted" and goal_id in items_by_id(read)
    approval = charter_call("apply", goal_list=[kept(goal_id, by_id[goal_id]), a_goal(7)])
    assert refusal(approval).get("code") == "INVALID_FRONTMATTER"
    assert refusal(preview(goal_id)).get("code") == "INVALID_FRONTMATTER"


def _closed_at_without_a_pass(goal: dict[str, Any]) -> None:
    goal.update(closed_at="2026-12-16T10:00:00Z", checks_passed=0)


def _more_passed_than_run(goal: dict[str, Any]) -> None:
    goal.update(checks_run=1, checks_passed=2)


def _passes_without_a_passing_check(goal: dict[str, Any]) -> None:
    goal.update(passes=True, last_check=None)


def _sibling_check_while_open(goal: dict[str, Any]) -> None:
    goal.update(sibling_check="not_answered", closed_at=None)


@pytest.mark.parametrize(
    "damage",
    [
        _closed_at_without_a_pass,
        _more_passed_than_run,
        _passes_without_a_passing_check,
        _sibling_check_while_open,
        "id-twice",
        "not-json",
    ],
    ids=lambda d: d if isinstance(d, str) else d.__name__.strip("_"),
)
def test_a_record_that_contradicts_itself_reads_unreadable_and_both_writers_refuse_it(
    vault_config: Path, template_vault: Path, damage: Any
) -> None:
    by_id = first_approval(2)
    _damage(template_vault, damage)
    first = next(iter(by_id))

    read = read_goals()

    assert read["goals"] == {"state": "unreadable", "reason": "malformed"}
    approval = charter_call(
        "apply",
        goal_list=[kept(i, d) for i, d in by_id.items()],
        charter=a_charter(summary="changed"),
    )
    assert refusal(approval).get("code") == "INVALID_FRONTMATTER"
    assert refusal(preview(first)).get("code") == "INVALID_FRONTMATTER"


def _damage(vault: Path, damage: Any) -> None:
    if damage == "not-json":
        commit_file_by_hand(vault, GOALS_RECORD, b"{ this is not json")
    elif damage == "id-twice":
        edit_goals_record_by_hand(vault, lambda r: goal_entries(r).append(goal_entries(r)[0]))
    else:
        edit_goals_record_by_hand(vault, lambda r: damage(goal_entries(r)[0]))


# --- the merge guard ---------------------------------------------------------------------


def _branch_changing(vault: Path, relative: str, content: bytes | None) -> str:
    """A side branch from HEAD whose one commit writes (or deletes) ``relative``."""
    from drivers.goals_world import default_branch

    base = default_branch(vault)
    run_git(vault, "checkout", "-q", "-b", "side")
    path = vault / relative
    if content is None:
        run_git(vault, "rm", "-q", "--", relative)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        run_git(vault, "add", "--", relative)
    run_git(vault, "commit", "-q", "-m", "side change")
    run_git(vault, "checkout", "-q", base)
    return "side"


def _merge(vault: Path, branch: str, **options: bool) -> str:
    from knotica.core.operation_classes import MergeOperation
    from knotica.core.principal import Principal
    from knotica.core.vcs import VaultVcs

    agent = Principal("agent", "night-run", "cli")
    return VaultVcs(vault).merge_branch(
        branch, principal=agent, operation=MergeOperation.GATE_MERGE, **options
    )


@pytest.mark.parametrize("relative", [GOALS_RECORD, CHARTER_RECORD])
@pytest.mark.parametrize("change", ["add", "change", "delete"])
@pytest.mark.parametrize("shape", [{}, {"ff_only": True}], ids=["one-merge-base", "fast-forward"])
def test_a_merge_touching_a_goals_record_is_refused_naming_the_path(
    vault_config: Path, template_vault: Path, relative: str, change: str, shape: dict[str, bool]
) -> None:
    from knotica.core.vcs import MachineRecordMergeError

    if change != "add":
        first_approval(1)
    content = None if change == "delete" else b'{"schema_version": 1, "forged": true}\n'
    branch = _branch_changing(template_vault, relative, content)
    before = head(template_vault)

    with pytest.raises(MachineRecordMergeError) as refused:
        _merge(template_vault, branch, **shape)

    assert relative in refused.value.paths
    assert head(template_vault) == before


def test_a_link_standing_in_for_a_goals_record_is_refused(
    vault_config: Path, template_vault: Path
) -> None:
    from knotica.core.vcs import MachineRecordMergeError

    run_git(template_vault, "checkout", "-q", "-b", "side")
    link = template_vault / GOALS_RECORD
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to("../agent-memory.md")
    run_git(template_vault, "add", "--", GOALS_RECORD)
    run_git(template_vault, "commit", "-q", "-m", "a link")
    run_git(template_vault, "checkout", "-q", "-")
    before = head(template_vault)

    with pytest.raises(MachineRecordMergeError):
        _merge(template_vault, "side")

    assert head(template_vault) == before


def test_a_criss_cross_branch_that_undoes_an_approval_is_refused(
    vault_config: Path, template_vault: Path
) -> None:
    """The default branch approves (D1); the branch merges D1 and puts the record back."""
    from knotica.core.vcs import MachineRecordMergeError

    base = run_git(template_vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(template_vault, "branch", "side")
    first_approval(1)
    run_git(template_vault, "checkout", "-q", "side")
    run_git(template_vault, "merge", "-q", "--no-ff", "-m", "take D1", base)
    run_git(template_vault, "rm", "-q", "--", GOALS_RECORD, CHARTER_RECORD)
    run_git(template_vault, "commit", "-q", "-m", "undo the approval")
    run_git(template_vault, "checkout", "-q", base)
    before = head(template_vault)

    with pytest.raises(MachineRecordMergeError):
        _merge(template_vault, "side")

    assert head(template_vault) == before


def test_a_conflicted_merge_resolved_by_a_caller_onto_a_goals_record_is_refused(
    vault_config: Path, template_vault: Path
) -> None:
    from knotica.core.operation_classes import MergeOperation
    from knotica.core.principal import Principal
    from knotica.core.vcs import MachineRecordMergeError, VaultVcs

    page = "agentic-systems/agent-memory.md"
    run_git(template_vault, "checkout", "-q", "-b", "side")
    commit_file_by_hand(template_vault, page, b"side text\n")
    run_git(template_vault, "checkout", "-q", "-")
    commit_file_by_hand(template_vault, page, b"main text\n")
    vcs = VaultVcs(template_vault)
    agent = Principal("agent", "night-run", "cli")
    with pytest.raises(Exception):
        vcs.merge_branch("side", principal=agent, operation=MergeOperation.GATE_MERGE)
    (template_vault / page).write_bytes(b"resolved\n")
    (template_vault / GOALS_RECORD).parent.mkdir(parents=True, exist_ok=True)
    (template_vault / GOALS_RECORD).write_bytes(b'{"schema_version": 1}\n')
    run_git(template_vault, "add", "--", page, GOALS_RECORD)

    with pytest.raises(MachineRecordMergeError):
        vcs.continue_merge(principal=agent, operation=MergeOperation.GATE_MERGE)


def test_a_merge_changing_neither_record_still_merges(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(1)
    branch = _branch_changing(template_vault, "agentic-systems/agent-memory.md", b"new text\n")

    _merge(template_vault, branch)

    assert (template_vault / "agentic-systems/agent-memory.md").read_bytes() == b"new text\n"
