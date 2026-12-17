"""The owner's approval of a topic's charter and goal list, as the ``goals`` action ``charter``.

Each case drives the published server through an in-memory client, so what is pinned is what a
client sees. The drafting and approval rules are pinned beside their writer; these cases hold
what the edge adds: the class the action is granted under (only a person may draft or approve,
in either mode), what a dry-run and an apply leave in the vault, the refusal of a request that
tries to set a goal's state, and the call shape.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of, tool_schema
from support.vault import git_head_sha, git_status_porcelain, run_git

from knotica.core.capabilities import CLASSIFICATION, McpUnit
from knotica.core.goals.record import charter_path, goals_path

TOPIC = "agentic-systems"
STORED_SOURCE = "wang2024awm"
NOT_PEOPLE = [
    pytest.param({"principal_kind": "agent", "principal_id": "night-run"}, id="agent"),
    pytest.param({"principal_kind": "gate", "principal_id": "a-gate"}, id="gate"),
    pytest.param({"principal_kind": "policy", "principal_id": "a-policy"}, id="policy"),
]
A_PERSON = {"principal_kind": "human", "principal_id": "the-owner"}

_CHARTER = {
    "summary": "What agents keep between sessions, and how they find it again.",
    "covers": ["workflow memory", "retrieval of past sessions"],
    "leaves_out": ["model fine-tuning"],
    "owner_words": "I want this topic to tell me what an agent should remember.",
}
_GOAL = {
    "question": "What does the workflow memory paper store between sessions?",
    "must_cite": [STORED_SOURCE],
    "sibling": "Which part of a session does the workflow memory paper keep?",
}


def _call(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    request = {"action": "goals", "goals_action": "charter", "topic": TOPIC, "vault": "main"}
    result = call_tool(build_full_server(), "improve", {**request, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _answer(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert not failed, payload
    payload.pop("next_stage", None)
    return payload


def _refusal(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert failed, payload
    return dict(payload["error"])


def _message_of_last_commit(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%B")


# --- the dry-run -------------------------------------------------------------------------------


def test_an_empty_dry_run_teaches_the_rules_and_asks_for_a_charter(
    vault_config: Path, template_vault: Path
) -> None:
    dry = _answer(mode="dry-run")

    assert dry["mode"] == "dry-run" and dry["would_commit"] is False
    assert [problem["kind"] for problem in dry["problems"]] == ["charter_required"]
    assert set(dry["rules"]) >= {"summary", "goal_list", "retire", "closing"}


def test_a_dry_run_is_the_default_mode_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_head_sha(template_vault)

    dry = _answer(charter=_CHARTER, goal_list=[_GOAL])

    assert dry["mode"] == "dry-run" and dry["problems"] == [] and dry["would_commit"] is True
    assert git_head_sha(template_vault) == before
    assert git_status_porcelain(template_vault) == ""
    assert not (template_vault / goals_path(TOPIC)).exists()


# --- the apply ---------------------------------------------------------------------------------


def test_an_apply_commits_the_charter_and_the_goals_once_naming_the_person_and_the_operation(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_head_sha(template_vault)

    applied = _answer(mode="apply", charter=_CHARTER, goal_list=[_GOAL])

    assert applied["committed"] is True and applied["commit"] == git_head_sha(template_vault)
    assert run_git(template_vault, "rev-list", "--count", f"{before}..HEAD").strip() == "1"
    assert (template_vault / goals_path(TOPIC)).is_file()
    assert (template_vault / charter_path(TOPIC)).is_file()
    message = _message_of_last_commit(template_vault)
    assert "Knotica-Operation: goals-approve" in message
    assert "Knotica-Principal-Kind: human" in message


def test_an_apply_with_a_problem_is_refused_naming_it_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_head_sha(template_vault)

    error = _refusal(
        mode="apply", charter=_CHARTER, goal_list=[{**_GOAL, "must_cite": ["nowhere"]}]
    )

    assert error["code"] == "INVALID_ARGUMENT" and "1 problem" in error["message"]
    assert git_head_sha(template_vault) == before


@pytest.mark.parametrize("mode", ["", "preview", "APPLY"])
def test_a_mode_that_is_neither_is_refused_and_writes_nothing(
    vault_config: Path, template_vault: Path, mode: str
) -> None:
    before = git_head_sha(template_vault)

    error = _refusal(mode=mode, charter=_CHARTER, goal_list=[_GOAL])

    assert error["code"] == "INVALID_ARGUMENT" and "mode" in error["message"]
    assert git_head_sha(template_vault) == before


# --- a request cannot set a goal's state -------------------------------------------------------


@pytest.mark.parametrize(
    "field", ["passes", "closed_at", "checks_run", "checks_passed", "last_check", "sibling_check"]
)
def test_a_goal_that_carries_a_check_field_is_refused_as_a_shape_and_writes_nothing(
    vault_config: Path, template_vault: Path, field: str
) -> None:
    before = git_head_sha(template_vault)

    error = _refusal(mode="apply", charter=_CHARTER, goal_list=[{**_GOAL, field: True}])

    assert error["code"] == "INVALID_ARGUMENT" and field in error["message"]
    assert git_head_sha(template_vault) == before


def test_a_charter_that_carries_an_unknown_field_is_refused_as_a_shape(
    vault_config: Path, template_vault: Path
) -> None:
    error = _refusal(charter={**_CHARTER, "approved_by": "someone"}, goal_list=[_GOAL])

    assert error["code"] == "INVALID_ARGUMENT" and "approved_by" in error["message"]


# --- the class the action is granted under -----------------------------------------------------


def test_the_charter_is_classed_instrument() -> None:
    assert CLASSIFICATION[McpUnit("goals", "charter")] == "instrument"


@pytest.mark.parametrize("declaration", NOT_PEOPLE)
@pytest.mark.parametrize("mode", ["dry-run", "apply"])
def test_a_kind_that_is_not_a_person_is_refused_in_either_mode_and_nothing_is_written(
    vault_config: Path, template_vault: Path, declaration: dict[str, str], mode: str
) -> None:
    before = git_head_sha(template_vault)

    error = _refusal(mode=mode, charter=_CHARTER, goal_list=[_GOAL], **declaration)

    assert error["code"] == "ACCESS_DENIED"
    assert git_head_sha(template_vault) == before
    assert git_status_porcelain(template_vault) == ""


def test_a_declared_person_and_an_undeclared_owner_are_both_granted(
    vault_config: Path, template_vault: Path
) -> None:
    declared = _answer(charter=_CHARTER, goal_list=[_GOAL], **A_PERSON)
    undeclared = _answer(charter=_CHARTER, goal_list=[_GOAL])

    assert declared["problems"] == [] and undeclared["problems"] == []


# --- the call shape ----------------------------------------------------------------------------


def test_the_lane_publishes_the_three_goals_actions() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert properties["goals_action"]["enum"] == ["read", "charter", "check"]


def test_no_published_parameter_sets_the_state_of_a_goal() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert not {"passes", "closed_at", "checks_run", "checks_passed", "last_check"} & set(
        properties
    )
