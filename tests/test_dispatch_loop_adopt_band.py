"""The ``adopt_band`` action of the ``loop`` dispatcher: what it asks of the operation, and what it answers.

The operation's own behavior (pooling, refusals, the one commit) is pinned in
``test_adopt_band.py``; the end-to-end acts over MCP are the acceptance suite's. These tests
stand a spy where the dispatcher calls the operation, so each one pins one thing the
dispatcher itself decides: how the arguments are read, which are passed on, and how a
success and a refusal come back.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from support.dispatch import TOPIC, build_dispatch_server, call_tool, list_tools, payload_of

from knotica.core.errors import ErrorCode, err, ok
from knotica.mcp_server import tools_dispatch_loop
from knotica.mcp_server.tools_dispatch_loop import register_dispatch_loop_tools

BAND_IN_USE: dict[str, object] = {"state": "in_use", "spread": 0.012}


class SpyOperation:
    """Stands in for ``adopt_band``: records what it was asked and answers as told."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *args: Any, **asked: Any) -> dict[str, Any]:
        self.calls.append(asked)
        return self.answer


@pytest.fixture
def operation(monkeypatch: pytest.MonkeyPatch) -> SpyOperation:
    spy = SpyOperation(ok({"band": BAND_IN_USE}))
    monkeypatch.setattr(tools_dispatch_loop, "adopt_band", spy)
    return spy


def _adopt(**arguments: Any) -> Any:
    server = build_dispatch_server(register_dispatch_loop_tools)
    return call_tool(server, "loop", {"action": "adopt_band", "topic": TOPIC, **arguments})


def _error_of(result: Any) -> dict[str, Any]:
    assert result.isError, payload_of(result)
    return dict(payload_of(result)["error"])


@pytest.mark.usefixtures("vault_config", "template_vault")
class TestWhatTheOperationIsAsked:
    def test_the_measurement_ids_are_split_on_commas_and_trimmed(
        self, operation: SpyOperation
    ) -> None:
        _adopt(measurements="first-id, second-id ,third-id")

        assert operation.calls[0]["ids"] == ("first-id", "second-id", "third-id")

    def test_none_alone_is_passed_on_as_the_one_id_that_takes_the_band_out_of_use(
        self, operation: SpyOperation
    ) -> None:
        _adopt(measurements="none")

        assert operation.calls[0]["ids"] == ("none",)

    def test_the_baseline_is_kept_and_no_multiple_is_given_unless_the_call_says_so(
        self, operation: SpyOperation
    ) -> None:
        _adopt(measurements="a-measurement")

        asked = operation.calls[0]
        assert (asked["baseline_from"], asked["multiples"]) == ("keep", {})

    def test_only_the_multiples_given_are_passed_on_under_their_names(
        self, operation: SpyOperation
    ) -> None:
        _adopt(measurements="a-measurement", baseline_from="mean", worse_multiple=2.5)
        _adopt(measurements="a-measurement", better_multiple=1.5, alarm_multiple=4)

        first, second = operation.calls
        assert (first["baseline_from"], first["multiples"]) == ("mean", {"worse": 2.5})
        assert second["multiples"] == {"better": 1.5, "alarm": 4}

    def test_the_act_is_the_callers_and_is_stamped_with_the_time_it_is_made(
        self, operation: SpyOperation
    ) -> None:
        _adopt(measurements="a-measurement")

        asked = operation.calls[0]
        assert asked["topic"] == TOPIC
        assert asked["principal"].kind == "human"
        assert isinstance(asked["now"], datetime) and asked["now"].tzinfo is not None


@pytest.mark.usefixtures("vault_config", "template_vault")
class TestWhatComesBack:
    def test_a_success_returns_the_band_the_operation_rendered(
        self, operation: SpyOperation
    ) -> None:
        result = _adopt(measurements="a-measurement")

        assert not result.isError
        assert payload_of(result) == {"band": BAND_IN_USE}

    @pytest.mark.parametrize(
        "code", [ErrorCode.INVALID_ARGUMENT, ErrorCode.TOPIC_NOT_FOUND, ErrorCode.ACCESS_DENIED]
    )
    def test_a_refusal_comes_back_as_an_error_with_its_code_message_and_fix(
        self, operation: SpyOperation, code: ErrorCode
    ) -> None:
        operation.answer = err(code, "the reason it was refused", fix="what to do next")

        error = _error_of(_adopt(measurements="a-measurement"))

        assert (error["code"], error["message"], error["fix"]) == (
            code.value,
            "the reason it was refused",
            "what to do next",
        )


@pytest.mark.usefixtures("vault_config", "template_vault")
class TestWhatIsRefusedBeforeTheOperationIsAsked:
    @pytest.mark.parametrize("measurements", ["", "  ", " , "], ids=["empty", "blank", "commas"])
    def test_a_call_naming_no_measurement_is_refused_naming_the_parameter(
        self, operation: SpyOperation, measurements: str
    ) -> None:
        error = _error_of(_adopt(measurements=measurements))

        assert error["code"] == "INVALID_ARGUMENT"
        assert "measurements" in error["message"]
        assert operation.calls == []

    def test_a_baseline_from_other_than_keep_or_mean_is_refused_naming_both(
        self, operation: SpyOperation
    ) -> None:
        error = _error_of(_adopt(measurements="a-measurement", baseline_from="median"))

        assert error["code"] == "INVALID_ARGUMENT"
        assert "keep" in error["message"] and "mean" in error["message"]
        assert operation.calls == []


class TestThePublishedSchema:
    PARAMETERS = [
        "measurements",
        "baseline_from",
        "better_multiple",
        "worse_multiple",
        "alarm_multiple",
    ]

    @pytest.fixture
    def properties(self) -> dict[str, Any]:
        tools = {tool.name: tool for tool in list_tools(_dispatch_only())}
        return dict(tools["loop"].inputSchema["properties"])

    @pytest.mark.parametrize("name", PARAMETERS)
    def test_each_parameter_of_the_adoption_is_published_with_a_description(
        self, properties: dict[str, Any], name: str
    ) -> None:
        assert properties[name].get("description"), properties.get(name)

    def test_baseline_from_publishes_its_two_values(self, properties: dict[str, Any]) -> None:
        assert properties["baseline_from"]["enum"] == ["keep", "mean"]

    def test_the_action_is_one_of_the_actions_the_dispatcher_publishes(
        self, properties: dict[str, Any]
    ) -> None:
        assert "adopt_band" in properties["action"]["enum"]


def _dispatch_only() -> Any:
    return build_dispatch_server(register_dispatch_loop_tools)
