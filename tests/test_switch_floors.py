"""The floors' switch: a preview that writes nothing, and one commit of a person's that does.

What the default branch's tip holds decides, whatever lies in the work tree, because the tip is
all the gate reads."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git
from test_transaction_merge_refusal import (
    CONTESTED,
    begin_a_merge,
    merging,
    what_a_person_sees,
)

from knotica.core import format_level
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import WorkSubject, new_record, verdict_record_path
from knotica.core.floors.switch import floors_switch_path, read_switches, state_of
from knotica.core.floors.verdict import (
    RULES_VERSION,
    Finding,
    FloorResult,
    Outcome,
    Sizes,
    Verdict,
)
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import RecordedCommit, TransactionOperation, read_trailer_block
from knotica.core.operations.record_floor_verdict import record_floor_verdict
from knotica.core.operations.switch_floors import (
    StatedAudits,
    SwitchRequest,
    switch_floors,
    switch_request,
)
from knotica.core.principal import Principal
from knotica.core.running_build import RUNNING_BUILD
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
PATH = floors_switch_path(TOPIC)
PERSON = Principal("human", "owner", "cli")
GATE = Principal("gate", "loop-gate", "cli")
NONE = FloorResult(0)
FAILED = FloorResult(
    1, (Finding(Outcome.FAILED, f"{TOPIC}/a.md", "Nobody measured this.", "It cites no source."),)
)


def ask(
    vault: Path,
    state: str,
    mode: str = "dry-run",
    *,
    topic: str = TOPIC,
    audited: int | None = None,
    wrong: int | None = None,
    principal: Principal = PERSON,
) -> dict[str, Any]:
    request = switch_request(state=state, mode=mode, audited=audited, wrong=wrong)
    return switch_floors(
        LocalFSStore(vault), vault, topic=topic, request=request, principal=principal
    )


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def state(vault: Path) -> str:
    return state_of(read_switches(VaultVcs(vault), [TOPIC])[TOPIC])


def plant(vault: Path, content: bytes, path: str = PATH) -> None:
    (vault / path).parent.mkdir(parents=True, exist_ok=True)
    (vault / path).write_bytes(content)
    run_git(vault, "add", "--force", "--", path)
    run_git(vault, "commit", "-q", "-m", "test: by hand")


def judged(
    vault: Path,
    commit: str,
    *,
    wiki: str = "c",
    rules: int = RULES_VERSION,
    traceability: FloorResult = NONE,
    quotations: FloorResult = NONE,
) -> str:
    """Keep a verdict on the candidate ``commit`` (one character, repeated); its path."""
    verdict = Verdict(
        topic=TOPIC,
        commit=commit * 40,
        base="b" * 40,
        traceability=traceability,
        quotations=quotations,
        structure=FloorResult(1),
        source_preservation=NONE,
        sizes=Sizes((), None, None),
    )
    record = new_record(
        replace(verdict, rules_version=rules),
        WorkSubject(kind="work", work_item="g-002"),
        branch="loop/c/agentic-systems/work-1",
        wiki_digest=wiki * 64,
        switch="off",
        build="0.8.0",
        judged_at=datetime(2026, 12, 29, tzinfo=UTC),
        judged_by=PERSON,
    )
    record_floor_verdict(LocalFSStore(vault), vault, record, principal=GATE)
    return verdict_record_path(TOPIC, record.id)


def condition(answer: dict[str, Any], name: str) -> dict[str, Any]:
    return next(one for one in answer["conditions"] if one["name"] == name)


# --- the preview ------------------------------------------------------------------------------------


@pytest.mark.parametrize("asked", ["on", "off"])
def test_a_preview_writes_nothing_and_says_what_an_apply_would_do(
    template_vault: Path, asked: str
) -> None:
    before = head(template_vault)

    answer = ask(template_vault, asked)

    assert (answer["before"], answer["asked"], answer["mode"]) == ("off", asked, "dry-run")
    assert (answer["would_commit"], answer["committed"], answer["commit"]) == (
        asked == "on",
        False,
        None,
    )
    assert head(template_vault) == before
    assert run_git(template_vault, "status", "--porcelain").strip() == ""
    assert not (template_vault / ".knotica/locks/vault.lock").exists()


def test_both_modes_answer_the_same_keys(template_vault: Path) -> None:
    preview = ask(template_vault, "on")
    applied = ask(template_vault, "on", "apply")

    assert list(preview) == list(applied)
    assert (preview["rules_version"], preview["build"]) == (RULES_VERSION, RUNNING_BUILD.version)


def test_the_recorded_verdicts_are_counted_by_outcome_and_the_failed_ones_by_floor(
    template_vault: Path,
) -> None:
    judged(template_vault, "1", traceability=FAILED, quotations=FAILED)
    judged(template_vault, "2", traceability=FAILED, rules=RULES_VERSION - 1)
    judged(template_vault, "3")

    assert ask(template_vault, "on")["verdicts"] == {
        "state": "counted",
        "total": 3,
        "failed": 2,
        "doubtful": 0,
        "passed": 1,
        "not_applicable": 0,
        "failed_by_floor": {
            "traceability": 2,
            "quotations": 1,
            "structure": 0,
            "source_preservation": 0,
        },
    }


def test_a_damaged_verdict_leaves_the_counts_unknown_and_refuses_nothing(
    template_vault: Path,
) -> None:
    plant(template_vault, b"{ not json", judged(template_vault, "1", traceability=FAILED))

    answer = ask(template_vault, "on", "apply", audited=1, wrong=0)

    audits = condition(answer, "audits")
    assert answer["verdicts"] == {"state": "unreadable", "reason": "malformed"}
    assert (audits["state"], audits["failed"], audits["audited"]) == ("unreadable", None, 1)
    assert (answer["committed"], state(template_vault)) == (True, "on")


def test_verdicts_git_cannot_read_are_unknown_and_refuse_nothing(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_: object) -> object:
        raise GitError("git gave up")

    monkeypatch.setattr("knotica.core.operations.switch_floors.read_verdicts", fails)

    answer = ask(template_vault, "on")

    assert answer["verdicts"] == {"state": "unreadable", "reason": "read_failed"}
    assert condition(answer, "audits")["state"] == "unreadable"


# --- the written rule -------------------------------------------------------------------------------


def test_the_four_conditions_are_shown_in_order_and_the_unchecked_ones_say_so(
    template_vault: Path,
) -> None:
    answer = ask(template_vault, "on")

    assert [(one["name"], one["state"]) for one in answer["conditions"]] == [
        ("planted_faults", "not_checked"),
        ("audits", "not_stated"),
        ("falsifier", "not_checked"),
        ("installs", "not_checked"),
    ]
    assert f"improve floors replay --topic {TOPIC}" in condition(answer, "audits")["says"]
    assert "test_floors_planted_faults.py" in condition(answer, "planted_faults")["says"]


@pytest.mark.parametrize(
    ("audited", "wrong", "expected"),
    [
        pytest.param(2, 0, "met", id="all-audited"),
        pytest.param(5, 0, "met", id="with-the-replays-failures"),
        pytest.param(1, 0, "not_met", id="one-left"),
        pytest.param(2, 1, "not_met", id="one-wrong"),
    ],
)
def test_the_audits_are_held_against_the_candidates_that_failed(
    template_vault: Path, audited: int, wrong: int, expected: str
) -> None:
    judged(template_vault, "1", traceability=FAILED)
    judged(template_vault, "2", quotations=FAILED)
    judged(template_vault, "3")

    audits = condition(ask(template_vault, "on", audited=audited, wrong=wrong), "audits")

    assert (audits["state"], audits["failed"], audits["audited"], audits["wrong"]) == (
        expected,
        2,
        audited,
        wrong,
    )


def test_a_candidate_counts_once_as_failed_when_any_verdict_of_these_rules_failed(
    template_vault: Path,
) -> None:
    judged(template_vault, "1", wiki="c", traceability=FAILED)
    judged(template_vault, "1", wiki="d", traceability=FAILED)
    judged(template_vault, "1", wiki="e")
    judged(template_vault, "2", rules=RULES_VERSION - 1, traceability=FAILED)

    answer = ask(template_vault, "on")

    assert answer["verdicts"]["failed"] == 3
    assert condition(answer, "audits")["failed"] == 1


def test_no_failure_is_met_only_once_the_audits_are_stated(template_vault: Path) -> None:
    assert condition(ask(template_vault, "on"), "audits")["state"] == "not_stated"
    assert condition(ask(template_vault, "on", audited=0, wrong=0), "audits")["state"] == "met"


def test_a_condition_that_is_not_met_does_not_stop_a_person(template_vault: Path) -> None:
    judged(template_vault, "1", traceability=FAILED)

    answer = ask(template_vault, "on", "apply", audited=1, wrong=1)

    assert (condition(answer, "audits")["state"], answer["committed"]) == ("not_met", True)
    assert state(template_vault) == "on"


# --- what is asked ----------------------------------------------------------------------------------


def test_what_is_asked_is_parsed_once() -> None:
    assert switch_request(state="on", mode="dry-run") == SwitchRequest("on", "dry-run", None)
    assert switch_request(state="off", mode="apply", audited=2, wrong=2) == SwitchRequest(
        "off", "apply", StatedAudits(2, 2)
    )


@pytest.mark.parametrize(
    "asked",
    [
        pytest.param({"state": ""}, id="no-state"),
        pytest.param({"state": "ON"}, id="another-spelling"),
        pytest.param({"mode": ""}, id="no-mode"),
        pytest.param({"mode": "force"}, id="another-mode"),
        pytest.param({"audited": 2}, id="audited-alone"),
        pytest.param({"wrong": 0}, id="wrong-alone"),
        pytest.param({"audited": 1, "wrong": 2}, id="more-wrong-than-audited"),
        pytest.param({"audited": -1, "wrong": -1}, id="negative"),
        pytest.param({"audited": 1, "wrong": -1}, id="wrong-negative"),
    ],
)
def test_what_cannot_be_asked_is_refused(asked: dict[str, Any]) -> None:
    with pytest.raises(KnoticaError) as refused:
        switch_request(**{"state": "on", "mode": "dry-run", **asked})

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert refused.value.fix


# --- the apply --------------------------------------------------------------------------------------


def test_an_apply_is_one_commit_of_the_persons_that_holds_the_switch_and_the_log(
    template_vault: Path,
) -> None:
    before = head(template_vault)

    answer = ask(template_vault, "on", "apply")

    after = head(template_vault)
    assert run_git(template_vault, "rev-list", f"{before}..HEAD").split() == [after]
    assert (answer["before"], answer["committed"], answer["commit"]) == ("off", True, after)
    message = run_git(template_vault, "show", "-s", "--format=%B", after)
    assert read_trailer_block(message) == RecordedCommit(PERSON, TransactionOperation.FLOORS_SWITCH)
    changed = run_git(template_vault, "show", "--name-only", "--format=", after).split()
    assert set(changed) - {".knotica/format.json"} == {PATH, "log.md"}
    assert json.loads((template_vault / PATH).read_text()) == {"schema_version": 1, "state": "on"}


@pytest.mark.parametrize(
    ("asked", "stated", "title"),
    [
        (
            "on",
            {"audited": 2, "wrong": 0},
            f"floors switched on: 2 audited, 0 wrong, rules {RULES_VERSION}",
        ),
        ("on", {}, "floors switched on: audits not stated"),
        ("off", {}, "floors switched off"),
    ],
)
def test_the_commits_title_keeps_what_was_stated(
    template_vault: Path, asked: str, stated: dict[str, int], title: str
) -> None:
    if asked == "off":
        ask(template_vault, "on", "apply")

    ask(template_vault, asked, "apply", **stated)

    assert run_git(template_vault, "log", "-1", "--format=%s").strip().endswith(title)


@pytest.mark.parametrize("asked", ["on", "off"])
def test_a_topic_that_already_reads_as_asked_gets_no_commit(
    template_vault: Path, asked: str
) -> None:
    if asked == "on":
        ask(template_vault, "on", "apply")
    before = head(template_vault)

    answer = ask(template_vault, asked, "apply")

    assert (answer["before"], answer["would_commit"], answer["committed"]) == (asked, False, False)
    assert (answer["commit"], head(template_vault)) == (None, before)


def test_fields_a_later_build_stored_are_kept(template_vault: Path) -> None:
    plant(template_vault, b'{"schema_version": 1, "state": "off", "later": {"by": "x"}}')

    ask(template_vault, "on", "apply")

    stored = json.loads((template_vault / PATH).read_text())
    assert stored == {"schema_version": 1, "state": "on", "later": {"by": "x"}}


@pytest.mark.parametrize("asked", ["on", "off"])
def test_a_state_left_uncommitted_in_the_work_tree_decides_nothing(
    template_vault: Path, asked: str
) -> None:
    ask(template_vault, "on", "apply")
    on = (template_vault / PATH).read_bytes()
    ask(template_vault, "off", "apply")
    off = (template_vault / PATH).read_bytes()
    if asked == "off":
        ask(template_vault, "on", "apply")
    # What a writer killed before its commit leaves: the bytes the next apply would write.
    (template_vault / PATH).write_bytes(on if asked == "on" else off)

    answer = ask(template_vault, asked, "apply")

    assert (answer["before"] != asked, answer["committed"]) == (True, True)
    assert state(template_vault) == asked


# --- what is refused --------------------------------------------------------------------------------


def refused_as(code: ErrorCode, vault: Path, mode: str, **asked: Any) -> KnoticaError:
    before = head(vault)
    with pytest.raises(KnoticaError) as refused:
        ask(vault, "on", mode, **asked)
    assert (refused.value.code, head(vault)) == (code, before)
    return refused.value


BOTH_MODES = pytest.mark.parametrize("mode", ["dry-run", "apply"])


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_an_apply_is_refused_to_anyone_but_a_person_whatever_route_it_came_by(
    template_vault: Path, kind: Any
) -> None:
    refused_as(
        ErrorCode.ACCESS_DENIED, template_vault, "apply", principal=Principal(kind, "x", "mcp")
    )

    assert not (template_vault / PATH).exists()


@BOTH_MODES
@pytest.mark.parametrize("topic", ["no-such-topic", "", "a/b", TOPIC.upper()])
def test_a_topic_the_default_branch_does_not_name_so_is_refused(
    template_vault: Path, topic: str, mode: str
) -> None:
    refused_as(ErrorCode.TOPIC_NOT_FOUND, template_vault, mode, topic=topic)

    assert run_git(template_vault, "status", "--porcelain").strip() == ""


@BOTH_MODES
def test_a_build_below_the_vaults_floor_is_refused(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    plant(template_vault, b'{"writer_floor": 9}', ".knotica/format.json")
    monkeypatch.setattr(format_level, "FORMAT_LEVEL", 1)

    refused_as(ErrorCode.WRITER_FLOOR, template_vault, mode)


@BOTH_MODES
@pytest.mark.parametrize("content", [b"{ not json", b"\xff\xfe", b'{"schema_version": 2}'])
def test_a_stored_switch_that_cannot_be_read_is_refused_and_kept(
    template_vault: Path, content: bytes, mode: str
) -> None:
    plant(template_vault, content)

    refusal = refused_as(ErrorCode.RECORD_UNREADABLE, template_vault, mode)

    assert PATH in refusal.message and "history" in refusal.fix and "off" in refusal.fix
    assert (template_vault / PATH).read_bytes() == content


def _damage(path: Path) -> None:
    path.write_bytes(b"{ not json")


def _link(path: Path) -> None:
    elsewhere = path.parent / "elsewhere.json"
    elsewhere.write_text('{"schema_version": 1, "state": "on"}')
    path.unlink(missing_ok=True)
    path.symlink_to(elsewhere.name)


def _folder(path: Path) -> None:
    path.unlink(missing_ok=True)
    path.mkdir(parents=True)


@BOTH_MODES
@pytest.mark.parametrize("left", [_damage, _link, _folder])
def test_what_stands_uncommitted_in_the_switchs_place_is_refused_and_left_alone(
    template_vault: Path, left: Callable[[Path], None], mode: str
) -> None:
    path = template_vault / PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    left(path)
    standing = path.lstat().st_mode

    refusal = refused_as(ErrorCode.RECORD_UNREADABLE, template_vault, mode)

    assert PATH in refusal.message and refusal.fix
    assert path.lstat().st_mode == standing


@BOTH_MODES
def test_a_vault_on_another_branch_is_refused(template_vault: Path, mode: str) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "elsewhere")

    refused_as(ErrorCode.INVALID_ARGUMENT, template_vault, mode)


def test_only_an_apply_waits_for_the_lock(template_vault: Path) -> None:
    with vault_lock(template_vault):
        assert ask(template_vault, "on")["would_commit"] is True
        refused_as(ErrorCode.LOCK_BUSY, template_vault, "apply")


@pytest.mark.parametrize("asked", ["on", "off"])
def test_a_merge_a_person_has_in_progress_is_refused_and_left_as_it_stands(
    template_vault: Path, asked: str
) -> None:
    begin_a_merge(template_vault)
    (template_vault / CONTESTED).write_text("resolved by hand\n", encoding="utf-8")
    before = what_a_person_sees(template_vault)

    with pytest.raises(KnoticaError) as refused:
        ask(template_vault, asked, "apply")

    assert refused.value.code == ErrorCode.GIT_ERROR
    assert "a merge is in progress" in refused.value.message
    assert merging(template_vault)
    assert what_a_person_sees(template_vault) == before
