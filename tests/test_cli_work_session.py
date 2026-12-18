"""``knotica improve session``: the bearings of a working session on the command line.

The bare group is ``begin``. Each case parses the arguments through the ``improve`` lane's own
registration (the module is not wired under ``improve`` yet, so the lane here names it as its one
member) against a configured scratch vault with real git history, and reads the exit status and
both streams. The core decides every bearing; these cases hold what the command adds: the
arguments it takes, the streams, the exit statuses, the answer ``--json`` prints and the text
form of every state.
"""

from __future__ import annotations

import argparse
import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import payload_of
from support.vault import run_git

from knotica.cli import work_session
from knotica.cli.common import LaneCommand
from knotica.core.principal import Principal
from knotica.core.session import bearings
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tools_dispatch_work_session as tool
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
AN_AGENT = ["--principal-kind", "agent", "--principal-id", "night-run"]
WIDTH = 80


class Ran:
    """One run of the command: its exit status and what it said on each stream."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err


type RunCommand = Callable[..., Ran]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> RunCommand:
    """Run ``knotica improve <arguments>`` with the module as the lane's only member."""

    def _run(*arguments: str) -> Ran:
        root = argparse.ArgumentParser(prog="knotica")
        lane = LaneCommand(lane="improve", summary="test", members=("work_session",))
        lane.configure(root.add_subparsers(dest="command"))
        capsys.readouterr()
        try:
            code = lane.run(root.parse_args(["improve", *arguments]))
        except SystemExit as refused:  # a parser refusal carries its exit status
            code = refused.code if isinstance(refused.code, int) else 2
        captured = capsys.readouterr()
        return Ran(code, captured.out, captured.err)

    return _run


def _answer_of(vault: Path, principal: Principal = OWNER) -> dict[str, Any]:
    return bearings.assemble(LocalFSStore(vault), VaultVcs(vault), TOPIC, principal)


# --- the arguments and the exit statuses ----------------------------------------------------


def test_the_bare_group_prints_the_bearings_and_exits_zero(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC)

    assert ran.code == 0
    assert ran.out.startswith(f"{TOPIC}: bearings for a person (owner)\n")
    labels = ["Next", "In flight", "Health", "Goals", "Gaps", "Hot layer", "Journal"]
    positions = [ran.out.index(f"\n{label}") for label in labels]
    assert positions == sorted(positions)


def test_a_declared_agent_is_the_one_the_bearings_are_judged_for(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC, *AN_AGENT)

    assert ran.code == 0
    assert ran.out.startswith(f"{TOPIC}: bearings for an agent (night-run)\n")


def test_no_topic_is_misuse_and_prints_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--json")

    assert (ran.code, ran.out) == (2, "")
    assert "--topic is required" in ran.err


def test_an_unknown_topic_is_refused_with_its_message_and_its_fix_and_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    for extra in ([], ["--json"]):
        ran = run("session", "--topic", "no-such-topic", *extra)

        assert (ran.code, ran.out) == (1, "")
        assert "no-such-topic" in ran.err and "To fix:" in ran.err


def test_no_vault_configured_exits_three_and_prints_no_document(
    unconfigured_env: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC)

    assert (ran.code, ran.out) == (3, "")
    assert "not configured" in ran.err


def test_a_vault_that_is_not_configured_by_name_exits_three(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC, "--vault", "no-such-vault")

    assert (ran.code, ran.out) == (3, "")
    assert "no-such-vault" in ran.err


def test_a_malformed_principal_declaration_is_misuse(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC, "--principal-kind", "agent")

    assert (ran.code, ran.out) == (2, "")


def test_the_command_writes_nothing(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    def state() -> tuple[str, str, str]:
        return (
            run_git(template_vault, "rev-parse", "HEAD"),
            run_git(template_vault, "for-each-ref"),
            run_git(template_vault, "status", "--porcelain", "--ignored"),
        )

    before = state()
    ran = run("session", "--topic", TOPIC)

    assert ran.code == 0
    assert state() == before


# --- --json ---------------------------------------------------------------------------------


def test_json_prints_the_tools_answer_alone_on_standard_output_with_no_next_stage(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC, "--json")

    document = json.loads(ran.out)
    assert ran.code == 0
    assert list(document) == ["topic", "recommendation", "bearings"]
    assert "next_stage" not in document


@pytest.mark.parametrize("declared", [[], AN_AGENT])
def test_the_json_answer_equals_the_handlers_for_the_same_arguments(
    vault_config: Path, template_vault: Path, run: RunCommand, declared: list[str]
) -> None:
    kind, ident = (declared[1], declared[3]) if declared else ("", "")
    handled = payload_of(tool.begin(TOPIC, principal_kind=kind, principal_id=ident))

    ran = run("session", "--topic", TOPIC, "--json", *declared)

    assert json.loads(ran.out) == dict(handled)


def test_a_flag_typed_before_the_json_flag_or_after_it_reads_the_same(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    first = run("session", "--json", "--topic", TOPIC)
    second = run("session", "--topic", TOPIC, "--json")

    assert first.code == second.code == 0
    assert json.loads(first.out) == json.loads(second.out)


# --- the text form --------------------------------------------------------------------------


def test_every_state_of_a_fresh_topic_reads_as_a_word(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC)

    lines = ran.out.splitlines()
    assert "Goals      no goal list; approving one is a person's act (/knotica:charter)" in lines
    assert "In flight  0 claimed, 0 at the gate, 0 refused" in lines
    assert "Hot layer  absent" in lines
    assert "Journal    absent" in lines
    assert "Health     0 of 12 failing" in lines and "  12 ok" in lines


def test_the_text_leaves_the_entry_bodies_to_the_journal_command_and_says_where(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC)
    quiet = run("session", "--topic", TOPIC, "--quiet")

    assert f"knotica improve progress --topic {TOPIC}" in ran.err
    assert quiet.err == ""


def test_no_line_of_the_text_is_wider_than_eighty_columns(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "--topic", TOPIC)

    assert all(len(line) <= WIDTH for line in ran.out.splitlines())


# --- the text form of every state, over answers built by hand --------------------------------


@pytest.fixture
def answer(template_vault: Path) -> dict[str, Any]:
    """A real answer, which a case edits to put one bearing in the state it is testing."""
    return copy.deepcopy(_answer_of(template_vault))


def _lines(answer: dict[str, Any], vault: str = "") -> list[str]:
    return work_session.render_bearings(answer, OWNER, vault).splitlines()


def test_a_recommended_goal_shows_its_question_whole_its_sources_and_the_claim_that_acts_on_it(
    answer: dict[str, Any],
) -> None:
    question = "How does the gate decide that a candidate is worse than the baseline? " * 2
    answer["recommendation"] = {
        "kind": "goal",
        "judged_for": "human",
        "why": "g-002 is the first failing goal in the goal list's order that is not in flight.",
        "work_item": "g-002",
        "question": question.strip(),
        "must_cite": ["loop-design", "gate-notes#refusal"],
    }

    text = "\n".join(_lines(answer, vault="main"))

    assert "Next (goal g-002): g-002 is the first failing goal" in text
    assert " ".join(text.split("  must cite:")[0].split()).count(question.strip()) == 1
    assert "must cite: loop-design, gate-notes#refusal" in text
    assert "knotica improve session claim --topic agentic-systems --vault main \\\n" in text
    assert "    --work-item g-002 --apply" in text


def test_a_recommended_open_claim_names_its_candidate_and_the_end_command(
    answer: dict[str, Any],
) -> None:
    answer["recommendation"] = {
        "kind": "open_claim",
        "judged_for": "human",
        "why": "g-007 has an open claim, the oldest by its newest commit.",
        "work_item": "g-007",
        "candidate": "work/claim/agentic-systems/g-007",
    }

    text = "\n".join(_lines(answer))

    assert "candidate work/claim/agentic-systems/g-007" in text
    assert "knotica improve session end --topic agentic-systems --work-item g-007 ..." in text


def test_a_recommended_check_shows_that_checks_fix(answer: dict[str, Any]) -> None:
    checks = answer["bearings"]["health"]["checks"]
    checks[2] = {
        "check": "uncommitted_changes",
        "state": "failing",
        "cleared_by": "anyone",
        "message": "3 files of agentic-systems hold changes not committed (a.md, b.md, c.md).",
        "fix": "Commit or discard them: a.md, b.md, c.md.",
        "count": 3,
    }
    answer["bearings"]["health"]["failing"] = 1
    answer["recommendation"] = {
        "kind": "check",
        "judged_for": "human",
        "why": "uncommitted_changes fails and you may clear it.",
        "check": "uncommitted_changes",
    }

    lines = _lines(answer)

    assert "Health     1 of 12 failing" in lines
    assert any(
        line.startswith("  uncommitted_changes  anyone  3 files of agentic-systems")
        for line in lines
    )
    assert "    fix: Commit or discard them: a.md, b.md, c.md." in lines
    assert "  11 ok" in lines
    assert lines.count("  fix: Commit or discard them: a.md, b.md, c.md.") == 1


def test_a_person_only_check_reads_person_not_human(answer: dict[str, Any]) -> None:
    answer["bearings"]["health"]["checks"][10] = {
        "check": "canary_alarm",
        "state": "failing",
        "cleared_by": "human",
        "message": "The topic's canary alarm has fired.",
        "fix": "This is a person's act: ask the person to read the alarm.",
    }
    answer["bearings"]["health"]["failing"] = 1

    lines = _lines(answer)

    assert "  canary_alarm  person  The topic's canary alarm has fired." in lines


def test_nothing_to_recommend_says_why(answer: dict[str, Any]) -> None:
    answer["recommendation"] = {"kind": "nothing", "judged_for": "human", "why": "Nothing is free."}

    assert "Next (nothing): Nothing is free." in _lines(answer)


def test_the_work_in_flight_lists_each_kind_under_its_count(answer: dict[str, Any]) -> None:
    flight = answer["bearings"]["work_in_flight"]
    flight["open_claims"] = {
        "total_count": 2,
        "has_more": False,
        "items": [
            {
                "work_item": "g-007",
                "candidate": "work/claim/agentic-systems/g-007",
                "commits": 2,
                "holder": {"kind": "agent", "id": "coordinator"},
                "last_commit_at": "2026-12-16T22:41:07Z",
            },
            {
                "work_item": "g-008",
                "candidate": "work/claim/agentic-systems/g-008",
                "commits": 0,
                "holder": None,
                "last_commit_at": None,
            },
        ],
    }
    flight["awaiting_gate"] = {
        "total_count": 1,
        "has_more": False,
        "items": [
            {
                "work_item": "g-001",
                "branch": "loop/c/agentic-systems/work-g-001.0123456789ab",
                "last_commit_at": "2026-12-15T10:00:00Z",
            }
        ],
    }
    flight["awaiting_rework"] = {
        "total_count": 25,
        "has_more": True,
        "items": [
            {
                "work_item": "g-005",
                "branch": "work/refused/agentic-systems/g-005.0123456789ab",
                "last_commit_at": "2026-12-14T09:12:00Z",
                "reason": "evaluation_failed",
            }
        ],
    }

    lines = _lines(answer)

    assert "In flight  2 claimed, 1 at the gate, 25 refused" in lines
    assert "  claimed  g-007  2 commits, agent:coordinator, last 2026-12-16 22:41Z" in lines
    assert "           candidate work/claim/agentic-systems/g-007" in lines
    assert "  claimed  g-008  no commit yet" in lines
    assert any(
        line.startswith("  at gate  g-001  last 2026-12-15 10:00Z  loop/c/") for line in lines
    )
    assert any("refused  g-005  last 2026-12-14 09:12Z" in line for line in lines)
    assert "  24 more refused not shown" in lines


def test_every_unreadable_bearing_says_unreadable_with_its_reason(answer: dict[str, Any]) -> None:
    unreadable = {"state": "unreadable", "reason": "read_failed"}
    for key in ("work_in_flight", "health", "goals", "gaps", "commits"):
        answer["bearings"][key] = dict(unreadable)
    answer["bearings"]["hot"] = {"topic": TOPIC, "state": "unreadable", "reason": "not_utf8"}
    answer["bearings"]["progress"] = {"topic": TOPIC, "state": "unreadable", "reason": "not_utf8"}

    lines = _lines(answer)

    for label in ("In flight", "Health", "Goals", "Gaps", "Commits"):
        assert f"{label:<11}unreadable (read_failed)" in lines
    assert "Hot layer  unreadable (not UTF-8)" in lines
    assert "Journal    unreadable (not UTF-8)" in lines


def test_the_goals_list_their_rank_their_last_check_and_their_question(
    answer: dict[str, Any],
) -> None:
    answer["bearings"]["goals"] = {
        "state": "counted",
        "passing": 1,
        "total": 12,
        "failing": 11,
        "items": [
            {
                "id": "g-002",
                "rank": 2,
                "question": "How does the gate decide?",
                "checks_run": 0,
                "last_check": None,
            },
            {
                "id": "g-003",
                "rank": 3,
                "question": "Which floors?",
                "checks_run": 2,
                "last_check": {"verdict": "fail", "at": "2026-12-14T09:12:00Z"},
            },
        ],
        "has_more": True,
    }

    lines = _lines(answer)

    assert "Goals      1 of 12 passing, 11 failing (first 2)" in lines
    assert "   2  g-002  never checked            How does the gate decide?" in lines
    assert "   3  g-003  fail, 2026-12-14 09:12Z  Which floors?" in lines


def test_the_gaps_count_by_origin_and_list_their_first_entries(answer: dict[str, Any]) -> None:
    answer["bearings"]["gaps"] = {
        "state": "present",
        "measured": 2,
        "reported": 1,
        "retracted": 1,
        "open_total": 4,
        "answered_in_vault": 0,
        "items": [
            {
                "gap_id": "9f3ab2c41d0e7a55",
                "origin": "measured",
                "question": "Why does the arena abort when the budget is spent?",
                "detected_at": "2026-12-10T08:00:00Z",
            }
        ],
        "has_more": True,
    }

    lines = _lines(answer)

    assert "Gaps       4 open: 2 measured, 1 reported, 1 retracted; 0 answered in vault" in lines
    gap = next(
        line
        for line in lines
        if line.startswith("  9f3ab2c41d0e7a55  measured  2026-12-10  Why does")
    )
    assert len(gap) == WIDTH and gap.endswith("…")


def test_the_hot_layer_is_printed_whole_indented_with_its_control_characters_escaped(
    answer: dict[str, Any],
) -> None:
    answer["bearings"]["hot"] = {
        "topic": TOPIC,
        "state": "present",
        "hot_text": "Read the charter.\nThen \x1b[2Jthe journal.\n",
        "bytes": 1204,
        "limit_bytes": 2048,
        "soft_limit_bytes": 1536,
        "over_soft_limit": False,
        "over_limit": False,
        "truncated": False,
        "written": {
            "at": "2026-12-16T22:40:00Z",
            "principal": {"kind": "agent", "id": "coordinator", "surface": "mcp"},
        },
    }

    text = work_session.render_bearings(answer, OWNER, "")

    assert "Hot layer  1,204 of 2,048 bytes, written 2026-12-16 22:40Z by agent:coordinator" in text
    assert "\n  Read the charter.\n  Then \\x1b[2Jthe journal." in text
    assert "\x1b" not in text


def test_the_journal_and_the_commits_list_one_cut_line_each(answer: dict[str, Any]) -> None:
    entry = {
        "id": "2026-12-16T22:41:00Z",
        "at": "2026-12-16T22:41:00Z",
        "principal": {"kind": "agent", "id": "coordinator"},
        "title": "Ended step 2.1's review " + "x" * 90,
        "work_item": "g-007",
        "body": "A body that stays in the journal.",
    }
    answer["bearings"]["progress"] = {
        "topic": TOPIC,
        "state": "present",
        "entries": [entry],
        "total_count": 23,
        "has_more": True,
        "next_cursor": "c",
        "skipped": 0,
    }
    answer["bearings"]["commits"] = {
        "state": "present",
        "has_more": True,
        "items": [
            {
                "commit": "a1b2c3d" + "0" * 33,
                "at": "2026-12-16T22:41:00Z",
                "subject": "progress entry",
                "principal": {"kind": "agent", "id": "coordinator"},
            },
            {
                "commit": "b" * 40,
                "at": "2026-12-16T22:00:00Z",
                "subject": "no one",
                "principal": None,
            },
        ],
    }

    lines = _lines(answer)

    assert "Journal    1 newest of 23 entries" in lines
    journal = next(line for line in lines if line.startswith("  2026-12-16 22:41Z  agent:coord"))
    assert len(journal) == WIDTH and journal.endswith("…")
    assert "A body that stays" not in "\n".join(lines)
    assert "Commits    2 newest that touch agentic-systems; older ones are not shown" in lines
    assert "  a1b2c3d  2026-12-16 22:41Z  agent:coordinator  progress entry" in lines
    assert "  bbbbbbb  2026-12-16 22:00Z  no one" in lines


def test_the_budget_says_it_is_not_tracked_and_gives_one_runs_ceilings(
    answer: dict[str, Any],
) -> None:
    text = work_session.render_bearings(answer, OWNER, "")

    assert "Budget     not tracked; one evaluation run may spend at most" in text
    assert "5,000,000 tokens" in text and "$10.00" in text
    assert "left" not in text.split("Budget")[1] and "remaining" not in text.split("Budget")[1]


def test_text_a_person_or_an_agent_wrote_cannot_break_a_row_or_move_the_cursor(
    answer: dict[str, Any],
) -> None:
    answer["bearings"]["gaps"] = {
        "state": "present",
        "measured": 1,
        "reported": 0,
        "retracted": 0,
        "open_total": 1,
        "answered_in_vault": 0,
        "items": [
            {
                "gap_id": "9f3ab2c41d0e7a55",
                "origin": "measured",
                "question": "line one\nline two\x1b[31m",
                "detected_at": "2026-12-10T08:00:00Z",
            }
        ],
        "has_more": False,
    }

    text = work_session.render_bearings(answer, OWNER, "")

    assert "line one line two\\x1b[31m" in text
    assert "\x1b" not in text
