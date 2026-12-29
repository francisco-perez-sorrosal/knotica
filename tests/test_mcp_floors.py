"""The floors' switch as the ``floors`` action of the ``improve`` lane offers it.

Each case drives the published server through an in-memory client. What the switch decides is
pinned beside its operation; these cases hold what the edge adds: the call shape, the order of
the refusals and what an answer carries beside the operation's own.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of, tool_schema
from support.vault import git_head_sha, run_git

from knotica.core.floors.switch import floors_switch_path
from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations.switch_autonomy import STATES as AUTONOMY_STATES
from knotica.core.operations.switch_floors import MODES, STATES
from knotica.core.principal import Principal

TOPIC = "agentic-systems"
AN_AGENT = {"principal_kind": "agent", "principal_id": "night-run"}


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The scratch vault, configured as the default."""
    del vault_config
    return template_vault


def _call(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    request = {"action": "floors", "floors_action": "switch", "topic": TOPIC, "state": "on"}
    result = call_tool(build_full_server(), "improve", {**request, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _answer(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert not failed, payload
    return payload


def _refusal(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert failed, payload
    return dict(payload["error"])


def test_a_call_without_a_mode_is_a_preview(vault: Path) -> None:
    before = git_head_sha(vault)

    answer = _answer()

    assert (answer["mode"], answer["before"], answer["asked"]) == ("dry-run", "off", "on")
    assert answer["committed"] is False
    assert git_head_sha(vault) == before
    assert not (vault / floors_switch_path(TOPIC)).exists()


def test_an_apply_commits_as_the_declared_person_and_keeps_the_numbers_stated(
    vault: Path,
) -> None:
    person = {"principal_kind": "human", "principal_id": "owner-1"}

    answer = _answer(mode="apply", audited=2, wrong=0, **person)

    assert answer["commit"] == git_head_sha(vault)
    said = run_git(vault, "log", "-1", "--format=%B")
    commit = read_trailer_block(said)
    assert "2 audited, 0 wrong" in said
    assert commit is not None and commit.principal == Principal("human", "owner-1", "mcp")


@pytest.mark.parametrize("mode", MODES)
def test_no_switch_carries_a_next_stage(vault: Path, mode: str) -> None:
    """A switch moves no rail, and the block after the gate would name a billed act."""
    assert "next_stage" not in _answer(mode=mode)


@pytest.mark.parametrize(
    "wrong_argument",
    [
        {"state": "maybe"},
        {"state": ""},
        {"mode": "force"},
        {"audited": 2},
        {"wrong": 0},
        {"audited": 1, "wrong": 2},
        {"floors_action": "replay"},
    ],
    ids=str,
)
def test_an_argument_outside_its_set_is_refused_before_any_vault_is_looked_for(
    unconfigured_env: Path, wrong_argument: dict[str, Any]
) -> None:
    del unconfigured_env

    assert _refusal(**wrong_argument)["code"] == "INVALID_ARGUMENT"


def test_with_nothing_configured_a_sound_call_is_refused_so(unconfigured_env: Path) -> None:
    del unconfigured_env

    assert _refusal()["code"] == "NOT_CONFIGURED"


@pytest.mark.parametrize("mode", MODES)
def test_an_agent_is_refused_before_its_arguments_are_read(
    unconfigured_env: Path, mode: str
) -> None:
    del unconfigured_env

    refused = _refusal(mode=mode, state="maybe", **AN_AGENT)

    assert refused["code"] == "ACCESS_DENIED"
    assert "person" in refused["fix"]


def test_an_unknown_topic_is_refused_by_its_code(vault: Path) -> None:
    assert _refusal(topic="no-such-topic")["code"] == "TOPIC_NOT_FOUND"


def test_a_vault_with_no_commit_is_refused_by_a_code(vault: Path) -> None:
    run_git(vault, "update-ref", "-d", "HEAD")

    refused = _refusal()

    assert refused["code"] == "GIT_ERROR"
    assert str(vault) not in refused["message"]


def test_the_lane_publishes_one_description_for_the_state_both_switches_take() -> None:
    published = tool_schema(build_full_server(), "improve")["properties"]

    state = published["state"]
    assert "loop_action=autonomy" in state["description"]
    assert "floors_action=switch" in state["description"]
    assert state["enum"] == list(STATES) == list(AUTONOMY_STATES)
    assert published["floors_action"]["enum"] == ["switch", "read"]
    assert "audited" in published["wrong"]["description"]
    assert "wrong" in published["audited"]["description"]
