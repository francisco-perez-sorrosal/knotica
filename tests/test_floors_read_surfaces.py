"""The verdicts' read as the command line and the ``floors`` action of ``improve`` offer it.

What the read answers is pinned beside its code; these cases hold what each edge adds: the call
shape, the order and the codes of the refusals, and a person's text.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of
from support.vault import git_head_sha, run_git

from knotica.cli import main
from knotica.core.floors.recorded import (
    VerdictRecord,
    WorkSubject,
    new_record,
    verdict_record_path,
)
from knotica.core.floors.verdict import Finding, FloorResult, Outcome, Sizes, Verdict
from knotica.core.principal import Principal

TOPIC = "agentic-systems"
ITEM = "an-item-with-a-name-long-enough-to-push-a-row-past-eighty-columns"


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The scratch vault, configured as the default."""
    del vault_config
    return template_vault


def keep(vault: Path, commit: str, outcome: Outcome) -> VerdictRecord:
    findings = ()
    if outcome is Outcome.FAILED:
        findings = (Finding(outcome, f"{TOPIC}/a.md", "Nobody measured this.", "No source."),)
    verdict = Verdict(
        topic=TOPIC,
        commit=commit * 40,
        base="b" * 40,
        traceability=FloorResult(1, findings),
        quotations=FloorResult(0),
        structure=FloorResult(0),
        source_preservation=FloorResult(0),
        sizes=Sizes((), None, None),
    )
    record = new_record(
        verdict,
        WorkSubject(kind="work", work_item=ITEM),
        branch=f"loop/c/{TOPIC}/work-1",
        wiki_digest="c" * 64,
        switch="off",
        build="0.8.0",
        judged_at=datetime(2026, 12, 29, 10, int(commit), tzinfo=UTC),
        judged_by=Principal("human", "owner", "cli"),
    )
    path = vault / verdict_record_path(TOPIC, record.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")
    run_git(vault, "add", "-f", "--", str(path))
    run_git(vault, "commit", "-qm", "test: a verdict")
    return record


@pytest.fixture
def two(vault: Path) -> tuple[VerdictRecord, VerdictRecord]:
    return keep(vault, "1", Outcome.FAILED), keep(vault, "2", Outcome.PASSED)


def cli(*argv: str, topic: str = TOPIC) -> int:
    return main(["improve", "floors", "--topic", topic, *argv])


def tool(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    request = {"action": "floors", "floors_action": "read", "topic": TOPIC, **arguments}
    result = call_tool(build_full_server(), "improve", request)
    return bool(result.isError), dict(payload_of(result))


def answered(**arguments: Any) -> dict[str, Any]:
    failed, payload = tool(**arguments)
    assert not failed, payload
    return payload


@pytest.mark.parametrize(
    ("flags", "arguments"),
    [
        ((), {}),
        (("--outcome", "failed", "--limit", "1"), {"outcome": "failed", "limit": 1}),
        (("--seed", "7"), {"seed": "7"}),
    ],
    ids=["list", "filtered", "audit"],
)
def test_the_command_line_prints_the_object_the_tool_answers(
    vault: Path,
    two: tuple[VerdictRecord, VerdictRecord],
    capsys: pytest.CaptureFixture[str],
    flags: tuple[str, ...],
    arguments: dict[str, Any],
) -> None:
    before = git_head_sha(vault)

    assert cli(*flags, "--json") == 0

    assert json.loads(capsys.readouterr().out) == answered(**arguments)
    assert git_head_sha(vault) == before


def test_one_verdict_is_the_same_on_both_surfaces(
    two: tuple[VerdictRecord, VerdictRecord], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli("--verdict", two[0].id, "--json") == 0

    shown = json.loads(capsys.readouterr().out)
    assert shown == answered(verdict_id=two[0].id)
    assert shown["verdict"]["outcome"] == "failed"


def test_the_read_ignores_a_state_and_a_mode_and_carries_no_block(
    two: tuple[VerdictRecord, VerdictRecord],
) -> None:
    answer = answered(state="sideways", mode="apply")

    assert answer["total_count"] == 2
    assert "next_stage" not in answer


def test_an_agent_may_read(two: tuple[VerdictRecord, VerdictRecord]) -> None:
    assert answered(principal_kind="agent", principal_id="night-run")["total_count"] == 2


def test_the_text_keeps_to_the_width_and_never_cuts_an_id(
    two: tuple[VerdictRecord, VerdictRecord],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COLUMNS", raising=False)

    assert cli() == 0

    said = capsys.readouterr().out
    lines = said.splitlines()
    assert lines[0] == f"{TOPIC}: the floors' switch is off, so a failed floor only reports"
    assert lines[1] == "2 verdicts: 1 failed, 0 doubtful, 1 passed, 0 not applicable"
    assert max(map(len, lines)) <= 80
    assert all(record.id in said for record in two)
    assert ITEM in said.replace("\n", " ")
    assert "traceability" in said and "2026-12-29 10:01Z" in said


@pytest.mark.parametrize("form", ["verdict", "seed"])
def test_the_other_two_forms_are_printed_in_words_too(
    two: tuple[VerdictRecord, VerdictRecord], capsys: pytest.CaptureFixture[str], form: str
) -> None:
    flags = {"verdict": ("--verdict", two[0].id), "seed": ("--seed", "7")}[form]

    assert cli(*flags) == 0

    said = capsys.readouterr().out
    assert two[0].id in said and "traceability" in said or form == "seed"
    assert two[0].id in said


@pytest.mark.parametrize(
    ("flags", "arguments", "code", "status"),
    [
        (("--seed", "7", "--outcome", "failed"), {"seed": "7", "outcome": "failed"}, None, 2),
        (("--limit", "51"), {"limit": 51}, None, 2),
        (("--outcome", "look"), {"outcome": "look"}, None, 2),
        (("--verdict", "none"), {"verdict_id": "none"}, None, 1),
    ],
    ids=["two-forms", "limit", "outcome", "unknown-id"],
)
def test_a_wrong_argument_is_refused_on_both_surfaces(
    vault: Path,
    capsys: pytest.CaptureFixture[str],
    flags: tuple[str, ...],
    arguments: dict[str, Any],
    code: str | None,
    status: int,
) -> None:
    assert cli(*flags) == status

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith("knotica improve floors: INVALID_ARGUMENT: ")
    failed, payload = tool(**arguments)
    assert failed and payload["error"]["code"] == (code or "INVALID_ARGUMENT")


def test_an_unknown_topic_is_refused_on_both_surfaces(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli(topic="no-such-topic") == 1

    assert "improve floors: TOPIC_NOT_FOUND: " in capsys.readouterr().err
    assert tool(topic="no-such-topic")[1]["error"]["code"] == "TOPIC_NOT_FOUND"


def test_a_list_that_skipped_a_record_prints_and_exits_one(
    vault: Path,
    two: tuple[VerdictRecord, VerdictRecord],
    capsys: pytest.CaptureFixture[str],
) -> None:
    damaged = vault / verdict_record_path(TOPIC, "damaged")
    damaged.write_text("{}", encoding="utf-8")
    run_git(vault, "add", "-f", "--", str(damaged))
    run_git(vault, "commit", "-qm", "test: damage")

    assert cli() == 1

    said = capsys.readouterr().out
    assert "unreadable" in said and two[0].id in said
    assert answered()["skipped"] == 1


def test_with_nothing_configured_the_read_exits_three(
    unconfigured_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli() == 3

    assert "improve floors: NOT_CONFIGURED" in capsys.readouterr().err


@pytest.mark.parametrize("subcommand", ["replay", "switch"])
def test_a_flag_of_the_read_is_not_taken_before_a_subcommand(
    vault: Path, capsys: pytest.CaptureFixture[str], subcommand: str
) -> None:
    argv = ["improve", "floors", "--seed", "7", subcommand]
    if subcommand == "switch":
        argv += ["--topic", TOPIC, "--state", "on"]

    with pytest.raises(SystemExit) as refused:
        main(argv)

    assert refused.value.code == 2
    assert "--seed" in capsys.readouterr().err
