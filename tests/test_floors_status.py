"""The floors on a topic's status and on its overview row: the switch and the recorded verdicts.

Numbers that cannot be known are stated as unreadable, with no count that could pass for zero.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of
from support.vault import run_git

from knotica.cli.overview import table_lines
from knotica.core import overview_read
from knotica.core.floors.recorded import (
    VerdictRecord,
    WorkSubject,
    new_record,
    read_answer,
    read_request,
    verdict_record_path,
)
from knotica.core.floors.switch import floors_switch_path
from knotica.core.floors.verdict import Finding, FloorResult, Outcome, Sizes, Verdict
from knotica.core.overview import render_overview
from knotica.core.principal import Principal
from knotica.core.status import gather_wiki_status
from knotica.core.vcs import GitError
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
NO_COUNT = {"total": 0, "failed": 0, "doubtful": 0, "passed": 0, "not_applicable": 0}


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The scratch vault, configured as the default."""
    del vault_config
    return template_vault


def commit(vault: Path, relative: str, content: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    run_git(vault, "add", "-f", "--", str(path))
    run_git(vault, "commit", "-qm", f"test: {relative}")


def judged(vault: Path, commit_digit: str, outcome: Outcome) -> VerdictRecord:
    findings = ()
    if outcome in (Outcome.FAILED, Outcome.DOUBTFUL):
        findings = (Finding(outcome, f"{TOPIC}/a.md", "Nobody measured this.", "No source."),)
    verdict = Verdict(
        topic=TOPIC,
        commit=commit_digit * 40,
        base="b" * 40,
        traceability=FloorResult(1, findings),
        quotations=FloorResult(0),
        structure=FloorResult(0),
        source_preservation=FloorResult(0),
        sizes=Sizes((), None, None),
    )
    record = new_record(
        verdict,
        WorkSubject(kind="work", work_item="an-item"),
        branch=f"loop/c/{TOPIC}/work-1",
        wiki_digest="c" * 64,
        switch="off",
        build="0.8.0",
        judged_at=datetime(2026, 12, 29, 10, int(commit_digit), tzinfo=UTC),
        judged_by=Principal("human", "owner", "cli"),
    )
    commit(vault, verdict_record_path(TOPIC, record.id), record.model_dump_json())
    return record


def turn_on(vault: Path) -> None:
    commit(vault, floors_switch_path(TOPIC), json.dumps({"schema_version": 1, "state": "on"}))


def three_judged(vault: Path) -> None:
    judged(vault, "1", Outcome.FAILED)
    judged(vault, "2", Outcome.PASSED)
    judged(vault, "3", Outcome.DOUBTFUL)


def damage_one_record(vault: Path) -> None:
    damaged = judged(vault, "4", Outcome.PASSED)
    commit(vault, verdict_record_path(TOPIC, damaged.id), "{ no record")


def status(vault: Path, topic: str = TOPIC) -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, topic=topic)


def row() -> Mapping[str, Any]:
    overview = overview_read.read_overview()
    assert not isinstance(overview, overview_read.ConfigProblem), overview
    (entry,) = render_overview(overview)["vaults"]
    return next(one for one in entry["topics"] if one["name"] == TOPIC)


def refuse(*_read: Any) -> Any:
    raise GitError("git cannot read this")


# --- the status ------------------------------------------------------------------------------------


def test_the_status_of_a_topic_counts_its_verdicts_and_gives_the_newest_as_the_list_does(
    vault: Path,
) -> None:
    three_judged(vault)
    turn_on(vault)

    floors = status(vault)["floors"]

    listed = read_answer(LocalFSStore(vault), vault, topic=TOPIC, request=read_request())
    counted = {**NO_COUNT, "total": 3, "failed": 1, "doubtful": 1, "passed": 1}
    assert floors == {
        "switch": "on",
        "verdicts": {"state": "counted", **counted, "newest": listed["items"][0]},
    }


def test_the_status_of_a_topic_never_judged_is_off_with_zeros_and_no_newest(vault: Path) -> None:
    assert status(vault)["floors"] == {
        "switch": "off",
        "verdicts": {"state": "counted", **NO_COUNT, "newest": None},
    }


def test_the_status_of_the_whole_vault_answers_no_floors(vault: Path) -> None:
    assert "floors" not in status(vault, topic="")


def test_the_tool_answers_the_floors_where_the_autonomy_stands(vault: Path) -> None:
    arguments = {"view": "summary", "topic": TOPIC}

    payload = payload_of(call_tool(build_full_server(), "wiki_status", arguments))

    assert (payload["autonomy"], payload["floors"]["switch"]) == ("off", "off")


def test_a_record_that_cannot_be_read_leaves_no_count_and_hides_nothing_else(
    vault: Path,
) -> None:
    three_judged(vault)
    turn_on(vault)
    before = status(vault)

    damage_one_record(vault)
    after = status(vault)

    unknown = {"switch": "on", "verdicts": {"state": "unreadable", "reason": "malformed"}}
    assert (after["floors"], row()["floors"]) == (unknown, unknown)
    assert (after["topics"][0]["pages"], after["autonomy"]) == (
        before["topics"][0]["pages"],
        before["autonomy"],
    )


def test_verdicts_git_cannot_read_are_unknown_and_the_switch_is_still_answered(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    three_judged(vault)
    turn_on(vault)
    monkeypatch.setattr(overview_read, "read_verdicts", refuse)

    unknown = {"switch": "on", "verdicts": {"state": "unreadable", "reason": "read_failed"}}
    assert (status(vault)["floors"], row()["floors"]) == (unknown, unknown)


def test_a_vault_whose_history_cannot_be_read_shows_its_rows_off_and_unknown(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    three_judged(vault)
    turn_on(vault)
    monkeypatch.setattr(overview_read.VaultVcs, "history_rows", refuse)

    assert row()["floors"] == {
        "switch": "off",
        "verdicts": {"state": "unreadable", "reason": "read_failed"},
    }


# --- the overview ------------------------------------------------------------------------------------


def test_the_overview_row_counts_the_verdicts_and_names_no_newest(vault: Path) -> None:
    three_judged(vault)

    counted = {**NO_COUNT, "total": 3, "failed": 1, "doubtful": 1, "passed": 1}
    assert row()["floors"] == {"switch": "off", "verdicts": {"state": "counted", **counted}}
    assert row()["signals"] == []


def shown(floors: Mapping[str, Any] | None) -> list[str]:
    """The lines the table prints for one topic with these floors and a signal."""
    topic = {
        "name": "notes",
        "status": "read",
        "score": None,
        "band": {"state": "none"},
        "trend": {"direction": "level"},
        "signals": [{"kind": "compile_ready"}],
        "goals": {"state": "absent"},
    }
    if floors is not None:
        topic["floors"] = floors
    vault = {
        "name": "main",
        "default": True,
        "managed": "connected",
        "status": "read",
        "attention": {"blocked": 0, "waiting": 0, "running": 0},
        "last_activity": {"status": "unavailable"},
        "topics": [topic],
    }
    return table_lines({"vaults": [vault]}, datetime(2026, 12, 30, tzinfo=UTC))


def counted(total: int, failed: int = 0, doubtful: int = 0) -> dict[str, Any]:
    return {"state": "counted", "total": total, "failed": failed, "doubtful": doubtful}


@pytest.mark.parametrize(
    ("switch", "verdicts", "line"),
    [
        ("off", counted(3, 1, 1), "floors: off, 3 judged, 1 failed, 1 doubtful"),
        ("on", counted(2), "floors: on, 2 judged, 0 failed, 0 doubtful"),
        ("on", counted(0), "floors: on, no verdict yet"),
        ("off", {"state": "unreadable", "reason": "malformed"}, "floors: off, verdicts unreadable"),
    ],
    ids=["judged", "judged-on", "on-and-nothing", "unreadable"],
)
def test_the_table_says_the_floors_of_a_topic_just_before_what_it_needs(
    switch: str, verdicts: Mapping[str, Any], line: str
) -> None:
    lines = shown({"switch": switch, "verdicts": verdicts})

    needs = next(place for place, text in enumerate(lines) if "needs:" in text)
    assert lines[needs - 1].strip() == line
    assert lines[needs - 1].index("floors:") == lines[needs].index("needs:")


@pytest.mark.parametrize(
    "floors",
    [None, {"switch": "off", "verdicts": counted(0)}],
    ids=["absent", "off-and-nothing"],
)
def test_the_table_says_nothing_of_floors_that_are_off_and_judged_nothing(
    floors: Mapping[str, Any] | None,
) -> None:
    assert not any("floors:" in line for line in shown(floors))
