"""The billed check of one goal, as the ``goals`` action ``check`` publishes it.

Each case drives the published server through an in-memory client with the model replaced by a
scripted client, so what is pinned is what a caller sees and what a request costs: a preview
issues none, a confirm that is not honoured issues none, and an honoured one makes the requests
its preview quoted and records one verdict. How a verdict is decided and recorded is pinned
beside its writer.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of, tool_schema
from support.vault import git_head_sha, git_status_porcelain

from knotica.core.capabilities import CLASSIFICATION, McpUnit
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.mcp_server import tools_goal_check

TOPIC = "agentic-systems"
STORED_SOURCE = "wang2024awm"
NO_SOURCE = "nothing2000here"
_CHARTER = {
    "summary": "What agents keep between sessions, and how they find it again.",
    "covers": ["workflow memory"],
    "leaves_out": [],
    "owner_words": "I want this topic to tell me what an agent should remember.",
}


def _goal(number: int) -> dict[str, Any]:
    return {
        "question": f"What does the workflow memory paper store, part {number}?",
        "must_cite": [STORED_SOURCE],
        "sibling": f"Which part of a session does the workflow memory paper keep, part {number}?",
    }


def _improve(action: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    request = {"action": "goals", "goals_action": action, "topic": TOPIC, "vault": "main"}
    result = call_tool(build_full_server(), "improve", {**request, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _approved(count: int) -> list[str]:
    """Approve ``count`` goals as the owner and answer their ids, in priority order."""
    approval = {"mode": "apply", "charter": _CHARTER, "goal_list": [_goal(n) for n in range(count)]}
    failed, payload = _improve("charter", **approval)
    assert not failed, payload
    _, read = _improve("read")
    return [item["id"] for item in read["items"]]


def _answer(**arguments: Any) -> dict[str, Any]:
    failed, payload = _improve("check", **arguments)
    assert not failed, payload
    payload.pop("next_stage", None)
    return payload


def _refusal(**arguments: Any) -> dict[str, Any]:
    failed, payload = _improve("check", **arguments)
    assert failed, payload
    return dict(payload["error"])


def _completion(*cited: str) -> Completion:
    body = json.dumps({"answer": f"It cites {', '.join(cited) or 'nothing'}.", "citations": cited})
    return Completion(text=body, usage=TokenUsage(input_tokens=100, output_tokens=20))


@dataclass
class Model:
    """The model a confirmed check asks: how many clients were built, and what they were asked."""

    answers: list[Completion]
    built: int = 0
    clients: list[FakeLLMClient] = field(default_factory=list)

    def build(self) -> FakeLLMClient:
        self.built += 1
        client = FakeLLMClient(self.answers)
        self.clients.append(client)
        return client

    @property
    def requests(self) -> int:
        return sum(client.call_count for client in self.clients)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Model:
    """Every check asks a scripted client that cites the stored source."""
    scripted = Model([_completion(STORED_SOURCE)])
    monkeypatch.setattr(tools_goal_check, "build_client", scripted.build)
    return scripted


def _confirmed(goal_id: str) -> dict[str, Any]:
    return _answer(goal_id=goal_id, confirm=_answer(goal_id=goal_id)["confirm_nonce"])


# --- the preview -----------------------------------------------------------------------------


def test_a_preview_builds_no_client_asks_nothing_and_writes_nothing(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)
    before = (git_head_sha(template_vault), git_status_porcelain(template_vault))

    shown = _answer(goal_id=goal_id)

    assert (model.built, model.requests) == (0, 0)
    assert (git_head_sha(template_vault), git_status_porcelain(template_vault)) == before
    assert shown["confirm_result"] == "absent" and shown["queries"] == 2
    assert shown["confirm_nonce"] and shown["ttl"] == 300.0


def test_a_preview_shows_neither_the_sibling_question_nor_a_verdict(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)

    shown = _answer(goal_id=goal_id)

    assert _goal(0)["sibling"] not in json.dumps(shown)
    assert shown["last_check"] is None and shown["passes"] is False


def test_the_preview_of_a_goal_without_an_id_of_its_own_shape_is_refused_before_any_nonce(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    _approved(1)

    error = _refusal(goal_id="../../etc/g-001", confirm="anything")

    assert error["code"] == "INVALID_ARGUMENT" and "g-001" in error["fix"]
    assert not list((template_vault / ".knotica" / "locks").glob("*nonce*"))


def test_a_goal_the_topic_does_not_hold_is_refused_goal_not_found(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    _approved(1)

    assert _refusal(goal_id="g-999")["code"] == "GOAL_NOT_FOUND"


# --- the confirm ------------------------------------------------------------------------------


def test_an_honoured_confirm_builds_one_client_and_records_one_verdict_as_the_gate(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)
    before = git_head_sha(template_vault)

    checked = _confirmed(goal_id)

    assert model.built == 1 and model.requests == 2, "the goal's request and its sibling's"
    assert checked["billed"] is True and checked["verdict"] == "pass"
    assert checked["effect"] == "closed" and checked["passes"] is True
    assert checked["commit"] == git_head_sha(template_vault) != before
    assert checked["recorded_as"] == {"kind": "gate", "id": "goal-check"}
    assert checked["requested_by"]["kind"] == "human"
    assert checked["goals"] == {"state": "counted", "passing": 1, "total": 1}


def test_a_first_close_shows_its_sibling_and_a_later_check_does_not(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)

    first = _confirmed(goal_id)
    later = _confirmed(goal_id)

    assert first["sibling_proposed"] is True and first["sibling"] == _goal(0)["sibling"]
    assert first["sibling_check"]["verdict"] == "pass"
    assert later["effect"] == "stayed_closed" and later["sibling_proposed"] is False
    assert "sibling" not in later and "sibling_check" not in later


def test_a_check_that_fails_reports_its_reasons_and_leaves_the_goal_open(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = Model([_completion(NO_SOURCE)])
    monkeypatch.setattr(tools_goal_check, "build_client", failing.build)
    (goal_id,) = _approved(1)

    checked = _confirmed(goal_id)

    assert failing.requests == 1, "no sibling is asked of a goal that did not close"
    assert (checked["verdict"], checked["effect"], checked["passes"]) == (
        "fail",
        "stayed_open",
        False,
    )
    assert checked["reasons"] == ["unresolved_citation", "must_cite_not_cited"]
    assert checked["unresolved"] == [NO_SOURCE] and checked["sibling_proposed"] is False


@pytest.mark.parametrize("given", ["forged-nonce", ""])
def test_a_confirm_that_is_not_honoured_answers_a_fresh_preview_and_builds_no_client(
    vault_config: Path, template_vault: Path, model: Model, given: str
) -> None:
    (goal_id,) = _approved(1)
    minted = _answer(goal_id=goal_id)["confirm_nonce"]

    replied = _answer(goal_id=goal_id, confirm=given or "x")

    assert (model.built, model.requests) == (0, 0)
    assert replied["confirm_result"] == "stale" and replied["confirm_nonce"] != minted


def test_a_second_preview_of_a_goal_does_not_spoil_the_first(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)
    first = _answer(goal_id=goal_id)["confirm_nonce"]
    _answer(goal_id=goal_id)

    checked = _answer(goal_id=goal_id, confirm=first)

    assert checked["billed"] is True and model.built == 1


@pytest.mark.parametrize("given", ["../../x.y", "slot with space.nonce", ".nonce", "a/b.c"])
def test_a_confirm_whose_slot_could_name_another_file_is_not_honoured(
    vault_config: Path, template_vault: Path, model: Model, given: str
) -> None:
    (goal_id,) = _approved(1)

    replied = _answer(goal_id=goal_id, confirm=given)

    assert replied["confirm_result"] == "stale" and model.built == 0


def test_a_preview_removes_the_nonces_of_that_goal_that_outlived_their_ttl(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    first, second = _approved(2)
    abandoned = _answer(goal_id=first)["confirm_nonce"]
    _answer(goal_id=second)
    locks = template_vault / ".knotica" / "locks"
    (old,) = locks.glob(f"goal-check-{first}-*")
    os.utime(old, (0, 0))

    _answer(goal_id=first)

    assert len(list(locks.glob(f"goal-check-{first}-*"))) == 1
    assert len(list(locks.glob(f"goal-check-{second}-*"))) == 1, "another goal's nonce stays"
    assert _answer(goal_id=first, confirm=abandoned)["confirm_result"] == "stale"


def test_the_nonce_of_one_goal_does_not_confirm_another(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    first, second = _approved(2)
    first_nonce = _answer(goal_id=first)["confirm_nonce"]
    _answer(goal_id=second)

    replied = _answer(goal_id=second, confirm=first_nonce)

    assert replied["confirm_result"] == "stale" and model.built == 0


def test_a_retired_goal_answers_goal_changed_without_a_nonce_and_builds_no_client(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    first, second = _approved(2)
    nonce = _answer(goal_id=first)["confirm_nonce"]
    retiring = {"mode": "apply", "goal_list": [{"id": second, **_goal(1)}], "retire": [first]}
    assert not _improve("charter", **retiring)[0]

    replied = _answer(goal_id=first, confirm=nonce)

    assert replied["confirm_result"] == "goal_changed" and replied["retired"] is True
    assert "confirm_nonce" not in replied and (model.built, model.requests) == (0, 0)


def test_a_goal_checked_since_its_preview_answers_a_fresh_preview_of_it_as_it_stands(
    vault_config: Path, template_vault: Path, model: Model
) -> None:
    (goal_id,) = _approved(1)
    stale = _answer(goal_id=goal_id)["confirm_nonce"]
    _confirmed(goal_id)
    built_by_the_other_check = model.built

    replied = _answer(goal_id=goal_id, confirm=stale)

    assert replied["confirm_result"] == "goal_changed" and replied["queries"] == 1
    assert replied["passes"] is True and replied["confirm_nonce"] != stale
    assert model.built == built_by_the_other_check


def test_a_model_that_moved_since_the_preview_answers_a_stale_preview_and_asks_nothing(
    vault_config: Path, template_vault: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    (goal_id,) = _approved(1)
    nonce = _answer(goal_id=goal_id)["confirm_nonce"]
    real = tools_goal_check.resolve_models_config
    monkeypatch.setattr(
        tools_goal_check,
        "resolve_models_config",
        lambda: dataclasses.replace(real(), query="moved"),
    )

    replied = _answer(goal_id=goal_id, confirm=nonce)

    assert replied["confirm_result"] == "stale" and replied["model"] == "moved"
    assert (model.built, model.requests) == (0, 0)


def test_a_runner_that_moved_since_the_preview_answers_a_stale_preview_and_asks_nothing(
    vault_config: Path, template_vault: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    (goal_id,) = _approved(1)
    nonce = _answer(goal_id=goal_id)["confirm_nonce"]
    monkeypatch.setattr("knotica.core.goals.check.runner_kind", lambda *_: "compiled")

    replied = _answer(goal_id=goal_id, confirm=nonce)

    assert replied["confirm_result"] == "stale" and replied["runner"] == "compiled"
    assert (model.built, model.requests) == (0, 0)


def test_a_request_that_fails_answers_its_error_with_nothing_recorded(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        def complete(self, **request: Any) -> Completion:
            raise RuntimeError("down")

    monkeypatch.setattr(tools_goal_check, "build_client", lambda: Down())
    (goal_id,) = _approved(1)
    nonce = _answer(goal_id=goal_id)["confirm_nonce"]
    before = git_head_sha(template_vault)

    error = _refusal(goal_id=goal_id, confirm=nonce)

    assert error["code"] == "LLM_API_ERROR" and error["fix"].endswith("Nothing was recorded.")
    assert git_head_sha(template_vault) == before


def test_a_client_that_cannot_be_built_answers_its_error_and_the_nonce_is_spent(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured() -> FakeLLMClient:
        raise KnoticaError(ErrorCode.NOT_CONFIGURED, "No credential.")

    monkeypatch.setattr(tools_goal_check, "build_client", unconfigured)
    (goal_id,) = _approved(1)
    nonce = _answer(goal_id=goal_id)["confirm_nonce"]

    error = _refusal(goal_id=goal_id, confirm=nonce)

    assert error["code"] == "NOT_CONFIGURED"
    assert _answer(goal_id=goal_id, confirm=nonce)["confirm_result"] == "stale"


# --- who may ask, and how it is counted --------------------------------------------------------


def test_the_check_is_classed_operate() -> None:
    assert CLASSIFICATION[McpUnit("goals", "check")] == "operate"


def test_the_lane_publishes_the_check_with_its_goal_id_and_confirm() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert "check" in properties["goals_action"]["enum"]
    assert {"goal_id", "confirm"} <= set(properties)


def test_each_leg_of_a_check_is_logged_as_a_leg_of_a_two_phase_action(
    vault_config: Path,
    template_vault: Path,
    model: Model,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (goal_id,) = _approved(1)
    caplog.set_level(logging.INFO, logger="knotica.mcp_server.dispatch_telemetry")

    nonce = _answer(goal_id=goal_id)["confirm_nonce"]
    _answer(goal_id=goal_id, confirm="forged")
    _answer(goal_id=goal_id, confirm=nonce)

    legs = [
        record.getMessage().split("outcome=")[1].split()[0]
        for record in caplog.records
        if "two-phase" in record.getMessage()
    ]
    assert legs == ["preview", "stale-confirm", "confirmed"]
