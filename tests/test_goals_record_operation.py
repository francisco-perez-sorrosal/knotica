"""The one writer of a topic's goals and charter: the approval, and a verdict recorded as the gate.

``approve_goals`` answers a dry-run without a lock and writes an apply as one commit; the
``record_goal_verdict`` writer is the only code that moves a goal's check state. These tests
drive both against a real vault: what each writes and keeps, what each refuses before
anything is touched, and that a check overtaken while its answer was made records nothing.
"""

from __future__ import annotations

import inspect
import json
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.approval import RULES
from knotica.core.goals.record import (
    Answered,
    Closed,
    GoalsRecord,
    NeverClosed,
    NotAnswered,
    charter_path,
    goals_path,
    parse_charter,
    parse_goals,
)
from knotica.core.goals.verdict import ANSWER_CAP
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.operations import goals_record
from knotica.core.operations.goals_record import (
    AnswerGiven,
    CheckOutcome,
    NotRecorded,
    Recorded,
    approve_goals,
    record_goal_verdict,
)
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "mcp")
ASKER = Principal("agent", "night-run", "mcp")
NOT_PEOPLE = [
    pytest.param(Principal("agent", "an-agent", "mcp"), id="agent"),
    pytest.param(Principal("gate", "a-gate", "loop"), id="gate"),
    pytest.param(Principal("policy", "a-policy", "loop"), id="policy"),
]
STORED = ("wang2024awm", "wang2024awm-s02-method", "smith2025case")
FIRST, SECOND = "g-001", "g-002"
START = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src" / "knotica"
GOALS, CHARTER = goals_path(TOPIC), charter_path(TOPIC)


# --- the world ----------------------------------------------------------------------------


def store_sources(vault: Path) -> None:
    for name in STORED:
        relative = f"sources/{TOPIC}/{name}.md"
        if not (vault / relative).exists():
            (vault / relative).write_text(f"The text of {name}.\n", encoding="utf-8")
            run_git(vault, "add", "--", relative)
            run_git(vault, "commit", "-q", "-m", f"by hand: {relative}")


def a_charter() -> dict[str, Any]:
    return {
        "summary": "What agents keep between sessions, and how they find it again.",
        "covers": ["workflow memory", "retrieval of past sessions"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }


def a_goal(number: int, must_cite: Sequence[str] = ("wang2024awm",)) -> dict[str, Any]:
    return {
        "question": f"What does the stored source say about workflow item {number}?",
        "must_cite": list(must_cite),
        "sibling": f"Which method does workflow item {number} rely on, per its source?",
    }


def kept(goal_id: str, number: int) -> dict[str, Any]:
    return {"id": goal_id, **a_goal(number)}


def approve(
    vault: Path,
    *,
    mode: str = "apply",
    principal: Principal = OWNER,
    when: datetime = START,
    topic: str = TOPIC,
    **raw: Any,
) -> dict[str, Any]:
    return approve_goals(
        LocalFSStore(vault),
        vault,
        topic,
        raw,
        mode=mode,  # type: ignore[arg-type]
        clock=lambda: when,
        principal=principal,
    )


@pytest.fixture
def approved(template_vault: Path) -> Path:
    """The template vault with its sources stored and two goals approved: ``FIRST``, ``SECOND``."""
    store_sources(template_vault)
    approve(template_vault, charter=a_charter(), goal_list=[a_goal(1), a_goal(2)])
    return template_vault


def stored_goals(vault: Path) -> GoalsRecord:
    record = parse_goals((vault / GOALS).read_text(encoding="utf-8"))
    assert isinstance(record, GoalsRecord)
    return record


def goal_of(vault: Path, goal_id: str) -> Any:
    return next(goal for goal in stored_goals(vault).goals if goal.id == goal_id)


def raw_json(vault: Path, relative: str) -> dict[str, Any]:
    return json.loads((vault / relative).read_text(encoding="utf-8"))


def raw_goal(vault: Path, goal_id: str) -> dict[str, Any]:
    return next(g for g in raw_json(vault, GOALS)["goals"] if g["id"] == goal_id)


def edit_by_hand(vault: Path, relative: str, edit: Callable[[dict[str, Any]], None]) -> None:
    data = raw_json(vault, relative)
    edit(data)
    (vault / relative).write_text(json.dumps(data, indent=2), encoding="utf-8")


def given(vault: Path, cited: Sequence[str], answer: str, **wrong: Any) -> AnswerGiven:
    pages = (f"{TOPIC}/some-page.md",)
    read = AnswerGiven(
        git_head_sha(vault), "model-under-test", "baseline", answer, tuple(cited), pages
    )
    return replace(read, **wrong)


def outcome_of(
    vault: Path, goal_id: str, *, passes: bool, sibling: str = "answered", answer: str = "Reply."
) -> CheckOutcome:
    """What a check hands over for this goal as it stands: a sibling exactly at a first pass."""
    goal = goal_of(vault, goal_id)
    cited = list(goal.must_cite) if passes else ["smith2025case"]
    answered = given(vault, cited, answer)
    if not passes or isinstance(goal.check.closure, Closed):
        return CheckOutcome(answered, None)
    if sibling == "not_answered":
        return CheckOutcome(answered, NotAnswered())
    return CheckOutcome(answered, given(vault, goal.must_cite, "Sibling."))


def record(
    vault: Path,
    goal_id: str,
    outcome: CheckOutcome,
    *,
    expected: int | None = None,
    when: datetime = START,
    by: Principal = OWNER,
) -> Recorded | NotRecorded:
    asked = goal_of(vault, goal_id).check.checks_run if expected is None else expected
    return record_goal_verdict(
        LocalFSStore(vault),
        vault,
        TOPIC,
        goal_id,
        outcome,
        expected_checks_run=asked,
        clock=lambda: when,
        requested_by=by,
    )


def check(vault: Path, goal_id: str, *, passes: bool, sibling="answered", answer="Reply.", **more):
    outcome = outcome_of(vault, goal_id, passes=passes, sibling=sibling, answer=answer)
    recorded = record(vault, goal_id, outcome, **more)
    assert isinstance(recorded, Recorded)
    return recorded


def refused_approval(vault: Path, **raw: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        approve(vault, **raw)
    return refused.value


def refusal(vault: Path, goal_id: str, outcome: CheckOutcome) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        record(vault, goal_id, outcome, expected=0)
    return refused.value


def head_paths(vault: Path) -> set[str]:
    listing = run_git(vault, "show", "--name-only", "--format=", "HEAD")
    return {line.strip() for line in listing.splitlines() if line.strip()}


def head_subject(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%s").strip()


def test_an_empty_dry_run_teaches_every_rule_and_drafts_nothing(template_vault: Path) -> None:
    answered = approve(template_vault, mode="dry-run")

    assert answered["rules"] == dict(RULES)
    assert answered["draft"] == {"charter": None, "goal_list": []}
    assert (answered["mode"], answered["would_commit"]) == ("dry-run", False)
    assert answered["goals_after"] == {"state": "absent"}


def test_a_dry_run_writes_nothing_and_waits_on_no_lock(template_vault: Path) -> None:
    store_sources(template_vault)
    before = git_head_sha(template_vault)

    with vault_lock(template_vault):
        answered = approve(
            template_vault, mode="dry-run", charter=a_charter(), goal_list=[a_goal(1)]
        )

    assert answered["problems"] == [] and answered["would_commit"] is True
    assert [goal["id"] for goal in answered["draft"]["goal_list"]] == ["g-001 (new)"]
    assert git_head_sha(template_vault) == before and git_status_porcelain(template_vault) == ""
    assert not (template_vault / GOALS).exists() and not (template_vault / CHARTER).exists()


def test_a_dry_run_keeps_a_stored_goals_sibling_sealed_until_the_goal_has_closed(
    approved: Path,
) -> None:
    check(approved, FIRST, passes=True)

    shown = approve(approved, mode="dry-run")["draft"]["goal_list"]

    by_id = {goal["id"]: goal for goal in shown}
    assert by_id[FIRST]["sibling"] == a_goal(1)["sibling"]
    assert "sibling" not in by_id[SECOND]


def test_a_dry_run_with_problems_lists_each_and_drafts_nothing_new(template_vault: Path) -> None:
    answered = approve(
        template_vault,
        mode="dry-run",
        charter=a_charter(),
        goal_list=[a_goal(1, must_cite=("nowhere2099",))],
    )

    assert [problem["kind"] for problem in answered["problems"]] == ["must_cite_unknown"]
    assert set(answered["problems"][0]) == {"kind", "where", "message", "fix"}
    assert (answered["would_commit"], answered["draft"]["goal_list"]) == (False, [])


@pytest.mark.parametrize("mode", ["dry-run", "apply"])
def test_a_topic_the_vault_does_not_hold_is_refused(template_vault: Path, mode: str) -> None:
    refused = refused_approval(template_vault, topic="no-such-topic", mode=mode)

    assert refused.code is ErrorCode.TOPIC_NOT_FOUND


def damage_goals(vault: Path) -> None:
    (vault / GOALS).write_text("{ not json", encoding="utf-8")


def newer_goals(vault: Path) -> None:
    edit_by_hand(vault, GOALS, lambda data: data.update(schema_version=99))


def damage_charter(vault: Path) -> None:
    (vault / CHARTER).write_text("[]", encoding="utf-8")


def newer_charter(vault: Path) -> None:
    edit_by_hand(vault, CHARTER, lambda data: data.update(schema_version=99))


@pytest.mark.parametrize("mode", ["dry-run", "apply"])
@pytest.mark.parametrize(
    ("spoil", "wording"),
    [
        pytest.param(damage_goals, "cannot be read", id="goals-unreadable"),
        pytest.param(newer_goals, "newer knotica", id="goals-newer"),
        pytest.param(damage_charter, "cannot be read", id="charter-unreadable"),
        pytest.param(newer_charter, "newer knotica", id="charter-newer"),
    ],
)
def test_a_record_that_is_unreadable_or_newer_is_refused_and_left_as_it_was(
    approved: Path, mode: str, spoil: Callable[[Path], None], wording: str
) -> None:
    spoil(approved)
    before = (git_head_sha(approved), run_git(approved, "status", "--porcelain"))

    refused = refused_approval(approved, mode=mode, goal_list=[])

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert wording in refused.message and TOPIC in refused.message
    assert (git_head_sha(approved), run_git(approved, "status", "--porcelain")) == before


def test_an_apply_writes_both_records_in_one_commit_with_the_log(template_vault: Path) -> None:
    store_sources(template_vault)
    before = git_commit_count(template_vault)

    applied = approve(template_vault, charter=a_charter(), goal_list=[a_goal(1), a_goal(2)])

    assert git_commit_count(template_vault) == before + 1
    # The vault's first write also raises its writer floor, in the same commit.
    assert head_paths(template_vault) - {".knotica/format.json"} == {GOALS, CHARTER, "log.md"}
    assert (applied["committed"], applied["commit"]) == (True, git_head_sha(template_vault))
    assert git_status_porcelain(template_vault) == ""


def test_the_commit_is_a_human_decision_named_goals_approve_and_titled_by_a_count_only(
    approved: Path,
) -> None:
    recorded = read_trailer_block(run_git(approved, "log", "-1", "--format=%B"))
    log = (approved / "log.md").read_text(encoding="utf-8")

    assert recorded is not None
    assert (recorded.principal, recorded.operation) == (OWNER, TransactionOperation.GOALS_APPROVE)
    assert "approve 2 goals" in head_subject(approved)
    charter = parse_charter((approved / CHARTER).read_text(encoding="utf-8"))
    assert (charter.approved_at, charter.approved_by) == ("2026-12-17T10:00:00Z", OWNER)
    for words in (a_goal(1)["question"], a_goal(1)["sibling"], a_charter()["owner_words"]):
        assert words not in log and words not in head_subject(approved)


def test_an_apply_writes_exactly_what_the_dry_run_showed_with_the_ids_minted(
    template_vault: Path,
) -> None:
    store_sources(template_vault)
    raw = {"charter": a_charter(), "goal_list": [a_goal(1), a_goal(2)]}

    shown = approve(template_vault, mode="dry-run", **raw)
    applied = approve(template_vault, **raw)

    assert [goal.id for goal in stored_goals(template_vault).goals] == [FIRST, SECOND]
    minted = applied["draft"]["goal_list"]
    assert [{**g, "id": g["id"][:5]} for g in shown["draft"]["goal_list"]] == minted
    assert minted[0]["id"] == FIRST
    assert shown["draft"]["charter"] == applied["draft"]["charter"]
    assert shown["changes"] == applied["changes"]


def test_an_apply_that_changes_nothing_makes_no_commit_and_keeps_the_stamp(
    approved: Path,
) -> None:
    before = git_head_sha(approved)

    again = approve(
        approved,
        charter=a_charter(),
        goal_list=[kept(FIRST, 1), kept(SECOND, 2)],
        when=START + timedelta(days=1),
    )

    assert (again["committed"], again["commit"]) == (False, None)
    assert git_head_sha(approved) == before
    assert raw_json(approved, CHARTER)["approved_at"] == "2026-12-17T10:00:00Z"


@pytest.mark.parametrize("principal", NOT_PEOPLE)
def test_an_approval_by_a_principal_that_is_not_a_person_is_refused_whoever_calls(
    template_vault: Path, principal: Principal
) -> None:
    store_sources(template_vault)
    before = git_head_sha(template_vault)

    refused = refused_approval(
        template_vault, principal=principal, charter=a_charter(), goal_list=[a_goal(1)]
    )

    assert refused.code is ErrorCode.ACCESS_DENIED
    assert git_head_sha(template_vault) == before and not (template_vault / GOALS).exists()


def test_an_apply_with_problems_refuses_naming_the_first_and_their_count(
    template_vault: Path,
) -> None:
    store_sources(template_vault)
    before = git_head_sha(template_vault)
    goals = [a_goal(1, ("nowhere2099",)), a_goal(2, ("nope",))]

    refused = refused_approval(template_vault, charter=a_charter(), goal_list=goals)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert refused.message.startswith("2 problems; the first: ")
    assert "nowhere2099" in refused.message
    assert refused.fix == "Run mode=dry-run and correct every listed problem."
    assert git_head_sha(template_vault) == before and not (template_vault / GOALS).exists()


@pytest.mark.parametrize(
    ("checkout", "standing"),
    [
        pytest.param(("-b", "side"), "has side checked out", id="another-branch"),
        pytest.param(("--detach",), "has a detached head", id="detached-head"),
    ],
)
def test_an_apply_off_the_default_branch_is_refused_and_writes_nothing(
    template_vault: Path, checkout: tuple[str, ...], standing: str
) -> None:
    store_sources(template_vault)
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", *checkout)
    before = git_head_sha(template_vault)

    refused = refused_approval(template_vault, charter=a_charter(), goal_list=[a_goal(1)])

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert f"{standing}, not its default branch {default}" in refused.message
    assert refused.fix == f"Check out {default} in the vault and call again."
    assert git_head_sha(template_vault) == before and not (template_vault / GOALS).exists()


def racing(before_the_read: Callable[[], None]) -> type[VaultTransaction]:
    """A transaction that lets another writer move the records just as the lock is taken."""

    class Racing(VaultTransaction):
        def __enter__(self) -> VaultTransaction:
            entered = super().__enter__()
            before_the_read()
            return entered

    return Racing


@pytest.mark.parametrize(
    "attempt",
    [
        lambda vault, outcome: refused_approval(vault, retire=[FIRST]),
        lambda vault, outcome: refusal(vault, FIRST, outcome),
    ],
    ids=["approval", "verdict"],
)
def test_a_writer_judges_the_record_as_it_stands_under_the_lock(
    approved: Path, monkeypatch: pytest.MonkeyPatch, attempt: Callable[..., KnoticaError]
) -> None:
    outcome = outcome_of(approved, FIRST, passes=True)
    monkeypatch.setattr(goals_record, "VaultTransaction", racing(lambda: newer_goals(approved)))

    assert attempt(approved, outcome).code is ErrorCode.INVALID_FRONTMATTER


def test_an_apply_whose_goal_count_moved_before_the_lock_asks_to_be_made_again(
    approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def another_goal_arrives() -> None:
        added = {
            **raw_goal(approved, FIRST),
            "id": "g-009",
            "question": "A goal the other writer added, with its own words?",
            "sibling": "Another sibling question for the added goal, apart?",
        }
        edit_by_hand(
            approved, GOALS, lambda data: (data["goals"].append(added), data.update(next_id=10))
        )

    monkeypatch.setattr(goals_record, "VaultTransaction", racing(another_goal_arrives))
    before = git_head_sha(approved)

    refused = refused_approval(approved, retire=[FIRST])

    assert refused.code is ErrorCode.INVALID_ARGUMENT and "dry-run" in (refused.fix or "")
    assert git_head_sha(approved) == before


def test_a_revision_keeps_every_kept_goals_check_state_and_unknown_fields_byte_for_byte(
    approved: Path,
) -> None:
    check(approved, FIRST, passes=True)
    check(approved, SECOND, passes=False)
    edit_by_hand(
        approved,
        GOALS,
        lambda data: (
            data.update(added_later={"by": "a newer build"}),
            data["goals"][0].update(note={"x": 1}),
        ),
    )
    edit_by_hand(approved, CHARTER, lambda data: data.update(added_later=[1, 2, 3]))
    held = {goal_id: raw_goal(approved, goal_id) for goal_id in (FIRST, SECOND)}
    charter_held = raw_json(approved, CHARTER)

    approve(approved, goal_list=[kept(SECOND, 2), kept(FIRST, 1), a_goal(3)])

    assert {goal_id: raw_goal(approved, goal_id) for goal_id in held} == held
    assert raw_json(approved, GOALS)["added_later"] == {"by": "a newer build"}
    assert raw_json(approved, CHARTER) == charter_held
    assert [g["id"] for g in raw_json(approved, GOALS)["goals"]] == [SECOND, FIRST, "g-003"]


# --- a verdict, recorded as the gate ------------------------------------------------------------


def test_a_passing_check_closes_the_goal_in_one_commit_that_changes_the_goals_file_only(
    approved: Path,
) -> None:
    before = git_commit_count(approved)

    recorded = check(approved, FIRST, passes=True, when=START + timedelta(minutes=5))

    goal = goal_of(approved, FIRST)
    assert git_commit_count(approved) == before + 1
    assert head_paths(approved) == {GOALS, "log.md"}
    assert recorded.effect == "closed" and recorded.commit == git_head_sha(approved)
    assert recorded.sibling_proposed is True
    assert isinstance(goal.check.closure.sibling_check, Answered)
    assert (recorded.goals.passing, recorded.goals.total) == (1, 2)
    assert (goal.check.passes, goal.check.checks_run, goal.check.checks_passed) == (True, 1, 1)
    assert goal.check.closure.closed_at == "2026-12-17T10:05:00Z"


def test_the_commit_is_the_gates_and_the_evidence_names_who_asked_when_and_at_which_commit(
    approved: Path,
) -> None:
    asked_at = git_head_sha(approved)

    recorded = check(approved, FIRST, passes=True, by=ASKER, when=START + timedelta(hours=1))

    trailers = read_trailer_block(run_git(approved, "log", "-1", "--format=%B"))
    assert trailers is not None and trailers.operation is TransactionOperation.GOAL_VERDICT
    assert trailers.principal == Principal("gate", "goal-check", "mcp")
    assert f"verdict {FIRST} pass" in head_subject(approved)
    stored = goal_of(approved, FIRST).check.last_check
    assert stored == recorded.evidence
    assert (stored.requested_by, stored.at) == (ASKER, "2026-12-17T11:00:00Z")
    assert stored.asked_at_commit == asked_at
    assert (stored.verdict, stored.reasons, stored.matched) == ("pass", (), ("wang2024awm",))


def test_a_siblings_failed_request_is_stored_as_not_answered_and_the_close_stands(
    approved: Path,
) -> None:
    recorded = check(approved, FIRST, passes=True, sibling="not_answered")

    goal = goal_of(approved, FIRST)
    assert goal.check.passes is True and recorded.sibling_proposed is False
    assert isinstance(goal.check.closure.sibling_check, NotAnswered)


def test_a_sibling_that_fails_its_own_verdict_never_changes_the_goals_pass(approved: Path) -> None:
    cites = goal_of(approved, FIRST).must_cite
    outcome = CheckOutcome(
        given(approved, cites, "Goal."), given(approved, ["smith2025case"], "Sib.")
    )

    recorded = record(approved, FIRST, outcome)

    stored = goal_of(approved, FIRST)
    assert isinstance(recorded, Recorded) and stored.check.passes is True
    assert stored.check.closure.sibling_check.evidence.verdict == "fail"


def test_a_sibling_is_given_at_a_first_pass_and_at_no_other_check(approved: Path) -> None:
    cites = goal_of(approved, FIRST).must_cite
    passing, failing = given(approved, cites, "A."), given(approved, ["smith2025case"], "B.")
    head = git_head_sha(approved)

    with pytest.raises(ValueError):
        record(approved, FIRST, CheckOutcome(passing, None))
    with pytest.raises(ValueError):
        record(approved, FIRST, CheckOutcome(failing, passing))

    assert git_head_sha(approved) == head


@pytest.mark.parametrize(
    "overtake",
    [
        pytest.param(lambda v: check(v, FIRST, passes=False), id="checked-meanwhile"),
        pytest.param(lambda v: approve(v, retire=[FIRST]), id="retired-meanwhile"),
    ],
)
def test_a_check_overtaken_while_its_answer_was_made_records_nothing(
    approved: Path, overtake: Callable[[Path], object]
) -> None:
    outcome = outcome_of(approved, FIRST, passes=True)
    overtake(approved)
    before = (git_head_sha(approved), raw_goal(approved, FIRST))

    overtaken = record(approved, FIRST, outcome, expected=0)

    assert isinstance(overtaken, NotRecorded) and overtaken.evidence.verdict == "pass"
    assert (git_head_sha(approved), raw_goal(approved, FIRST)) == before


@pytest.mark.parametrize(
    "goal_id", ["", "g-1", "g-001\nKnotica-Operation: x", "../g-001", "G-001", "g-009"]
)
def test_a_goal_id_that_names_no_goal_of_the_topic_is_refused_before_anything_is_written(
    approved: Path, goal_id: str
) -> None:
    outcome = outcome_of(approved, FIRST, passes=True)
    before = git_head_sha(approved)

    assert refusal(approved, goal_id, outcome).code is ErrorCode.INVALID_ARGUMENT
    assert git_head_sha(approved) == before


@pytest.mark.parametrize("spoil", [damage_goals, newer_goals], ids=["unreadable", "newer"])
def test_a_verdict_is_never_written_over_an_unreadable_or_newer_record(
    approved: Path, spoil: Callable[[Path], None]
) -> None:
    outcome = outcome_of(approved, FIRST, passes=True)
    spoil(approved)
    before = git_head_sha(approved)

    assert refusal(approved, FIRST, outcome).code is ErrorCode.INVALID_FRONTMATTER
    assert git_head_sha(approved) == before


def test_a_verdict_off_the_default_branch_is_refused_saying_the_requests_were_made(
    approved: Path,
) -> None:
    outcome = outcome_of(approved, FIRST, passes=True)
    default = VaultVcs(approved).default_branch()
    run_git(approved, "checkout", "-q", "-b", "side")
    before = git_head_sha(approved)

    refused = refusal(approved, FIRST, outcome)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert f"has side checked out, not its default branch {default}" in refused.message
    assert f"Check out {default} in the vault and call again." in (refused.fix or "")
    assert "nothing was recorded" in (refused.fix or "")
    assert git_head_sha(approved) == before


def test_a_verdict_leaves_every_other_goal_unknown_fields_and_any_charter_as_they_were(
    approved: Path,
) -> None:
    edit_by_hand(
        approved,
        GOALS,
        lambda data: (
            data.update(added_later={"by": "a newer build"}),
            data["goals"][0].update(note={"x": 1}),
            data["goals"][1].update(note={"y": 2}),
        ),
    )
    newer_charter(approved)
    other = raw_goal(approved, SECOND)
    charter_bytes = (approved / CHARTER).read_bytes()

    check(approved, FIRST, passes=True)

    assert raw_goal(approved, SECOND) == other
    assert raw_goal(approved, FIRST)["note"] == {"x": 1}
    assert raw_json(approved, GOALS)["added_later"] == {"by": "a newer build"}
    assert (approved / CHARTER).read_bytes() == charter_bytes
    assert [g["id"] for g in raw_json(approved, GOALS)["goals"]] == [FIRST, SECOND]


@pytest.mark.parametrize(
    ("text", "cut"), [("word " * 1000, True), ("A short reply.", False)], ids=["long", "short"]
)
def test_a_stored_answer_is_cut_at_the_cap_and_says_so_while_the_reply_keeps_the_text(
    approved: Path, text: str, cut: bool
) -> None:
    recorded = check(approved, FIRST, passes=True, answer=text)

    stored = goal_of(approved, FIRST).check.last_check
    assert (len(stored.answer) <= ANSWER_CAP, stored.answer_truncated) == (True, cut)
    assert (stored.answer == text) is (not cut) and recorded.evidence == stored


# --- the verdict is the writer's, never the caller's, and any sequence of them leaves the rule's state ----------------------------------------------


@pytest.mark.parametrize(
    ("cited", "reasons"),
    [
        pytest.param((), ("no_citations",), id="nothing-cited"),
        pytest.param(("wang2024awm", "invented2099"), ("unresolved_citation",), id="not-stored"),
        pytest.param(("smith2025case",), ("must_cite_not_cited",), id="the-key-not-cited"),
    ],
)
def test_an_answer_that_breaks_the_rule_is_recorded_as_the_fail_the_rule_says(
    approved: Path, cited: tuple[str, ...], reasons: tuple[str, ...]
) -> None:
    recorded = record(approved, FIRST, CheckOutcome(given(approved, cited, "Reply."), None))

    assert isinstance(recorded, Recorded)
    assert (recorded.effect, recorded.evidence.reasons) == ("stayed_open", reasons)
    assert isinstance(goal_of(approved, FIRST).check.closure, NeverClosed)
    assert f"verdict {FIRST} fail" in head_subject(approved)


def test_a_source_stored_after_the_commit_an_answer_read_is_no_name_it_may_cite(
    approved: Path,
) -> None:
    answer = given(approved, ("wang2024awm", "later2027"), "Reply.")
    (approved / f"sources/{TOPIC}/later2027.md").write_text("Later.\n", encoding="utf-8")
    run_git(approved, "add", "--", ".")
    run_git(approved, "commit", "-q", "-m", "by hand: a later source")

    recorded = record(approved, FIRST, CheckOutcome(answer, None))

    assert isinstance(recorded, Recorded) and recorded.evidence.unresolved == ("later2027",)


@pytest.mark.parametrize(
    "wrong",
    [{"asked_at_commit": "HEAD"}, {"asked_at_commit": "abcdef1234"}, {"runner": "oracle"}],
    ids=["a-name-for-a-commit", "a-commit-the-vault-lacks", "a-runner-of-no-kind"],
)
def test_an_answer_that_would_leave_the_goals_unreadable_is_refused_and_writes_nothing(
    approved: Path, wrong: dict[str, str]
) -> None:
    outcome = CheckOutcome(given(approved, (), "A.", **wrong), None)
    before = git_head_sha(approved)

    with pytest.raises(ValueError):
        record(approved, FIRST, outcome)

    assert git_head_sha(approved) == before
    stored_goals(approved)


EFFECTS = {
    (True, True): "stayed_closed",
    (True, False): "reopened",
    (False, True): "closed",
    (False, False): "stayed_open",
}


def generated(seed: int) -> list[bool]:
    chance = random.Random(seed)
    return [chance.random() < 0.5 for _ in range(10)]


@pytest.mark.parametrize("verdicts", [generated(seed) for seed in range(5)])
def test_any_sequence_of_verdicts_leaves_the_state_the_rule_says(
    approved: Path, verdicts: list[bool]
) -> None:
    other = raw_goal(approved, SECOND)
    first_close, sealed = None, NeverClosed()
    for step, passes in enumerate(verdicts, start=1):
        moment = START + timedelta(minutes=step)
        before = git_commit_count(approved)

        recorded = check(approved, FIRST, passes=passes, when=moment)

        first_close = first_close or (moment.strftime("%Y-%m-%dT%H:%M:%SZ") if passes else None)
        goal = goal_of(approved, FIRST)
        sealed = sealed if isinstance(sealed, Closed) else goal.check.closure
        assert git_commit_count(approved) == before + 1
        assert (goal.check.checks_run, goal.check.checks_passed) == (step, sum(verdicts[:step]))
        assert (goal.check.passes, getattr(sealed, "closed_at", None)) == (passes, first_close)
        assert goal.check.closure == sealed
        assert recorded.effect == EFFECTS[(step > 1 and verdicts[step - 2], passes)]
        assert raw_goal(approved, SECOND) == other


@pytest.mark.parametrize("function", [approve_goals, record_goal_verdict, AnswerGiven])
def test_no_parameter_of_either_writer_or_of_an_answer_sets_a_goals_state(
    function: Callable[..., Any],
) -> None:
    forbidden = {"passes", "closed_at", "checks_run", "checks_passed", "last_check"}
    forbidden |= {"sibling_check", "verdict", "decision", "reasons", "matched", "unresolved"}

    assert not set(inspect.signature(function).parameters) & forbidden


def test_no_module_but_this_writer_opens_a_transaction_that_names_either_record() -> None:
    names_a_record = re.compile(r"goals_path|charter_path|goals\.json|charter\.json")
    opens_a_transaction = re.compile(r"VaultTransaction\(")

    writers = sorted(
        path.name
        for path in SOURCE_ROOT.rglob("*.py")
        if names_a_record.search(text := path.read_text(encoding="utf-8"))
        and opens_a_transaction.search(text)
    )

    assert writers == ["goals_record.py"]
