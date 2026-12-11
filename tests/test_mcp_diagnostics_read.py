"""``improve action=diagnostics_read``: the MCP adapter over the retrieval diagnostic.

The verb is lane-only, so the published surface does not grow. Its refusals are the
house envelope, each naming the argument it refuses; the narration ``home`` and the
``improve`` description carry is the one description an agent reads; and the
optional ``limit`` keeps the one grounding every ``improve`` action shows.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, list_tools, payload_of

from knotica.core.capabilities import CLASSIFICATION, McpUnit
from knotica.core.process_model import LANE_MEMBERSHIP

TOPIC = "agentic-systems"
VERB = "diagnostics_read"
PUBLISHED_TOOL_COUNT = 21


def _improve(**arguments: Any) -> Any:
    return call_tool(build_full_server(), "improve", {"action": VERB, **arguments})


def _error(**arguments: Any) -> dict[str, Any]:
    result = _improve(**arguments)
    assert result.isError is True, result
    return dict(payload_of(result)["error"])


def _improve_schema_property(name: str) -> dict[str, Any]:
    tools = {tool.name: tool for tool in list_tools(build_full_server())}
    return dict(tools["improve"].inputSchema["properties"][name])


def _narration() -> str:
    ((lane, stage, text),) = LANE_MEMBERSHIP[(VERB, None)]
    assert (lane, stage) == ("improve", "observe")
    return text


def test_the_verb_is_reached_through_improve_and_the_published_tools_stay_21(
    isolated_home: Path,
) -> None:
    names = {tool.name for tool in list_tools(build_full_server())}

    assert (VERB in names, len(names)) == (False, PUBLISHED_TOOL_COUNT)


def test_the_verb_is_classed_read() -> None:
    assert CLASSIFICATION.get(McpUnit(VERB)) == "read"


def test_a_topic_with_no_evaluation_answers_an_empty_window(vault_config: Path) -> None:
    result = _improve(topic=TOPIC)

    assert result.isError is False, result
    assert payload_of(result) == {"topic": TOPIC, "has_more": False, "generations": []}


@pytest.mark.parametrize(
    ("arguments", "message", "fix"),
    [
        pytest.param(
            {"limit": 101},
            "diagnostics_read failed because limit must be a whole number from 1 to 100, got 101",
            "Pass limit between 1 and 100, or omit it for the newest 100 generations.",
            id="limit",
        ),
        pytest.param(
            {"generation": 0},
            "diagnostics_read failed because generation must be 1 or more, got 0",
            "Pass a recorded generation number, or omit generation to list the recorded ones.",
            id="generation",
        ),
        pytest.param(
            {"generation": 3, "limit": 5},
            "diagnostics_read failed because generation and limit were both given: "
            "generation reads one generation, limit sizes a window",
            "Pass generation alone for one generation, or limit alone for a window.",
            id="both",
        ),
        pytest.param(
            {"generation": 7},
            f"diagnostics_read failed because topic '{TOPIC}' has no recorded generation 7",
            f"Call improve action=diagnostics_read topic={TOPIC} without generation "
            "to list the recorded generations.",
            id="no-folder",
        ),
    ],
)
def test_each_refusal_is_an_invalid_argument_with_its_message_and_fix(
    vault_config: Path, arguments: dict[str, Any], message: str, fix: str
) -> None:
    error = _error(topic=TOPIC, **arguments)

    assert (error["code"], error["message"], error["fix"]) == ("INVALID_ARGUMENT", message, fix)


def test_a_topic_longer_than_a_file_name_may_be_is_not_found_and_names_no_path_of_the_machine(
    vault_config: Path,
) -> None:
    error = _error(topic="x" * 5_000)

    assert error["code"] == "TOPIC_NOT_FOUND"
    assert "/" not in error["message"] + error["fix"]


def test_with_no_vault_configured_the_call_answers_not_configured(
    unconfigured_env: Path,
) -> None:
    assert _error(topic=TOPIC)["code"] == "NOT_CONFIGURED"


def test_generation_keeps_its_grounding_in_the_improve_schema(isolated_home: Path) -> None:
    description = _improve_schema_property("generation").get("description", "")

    assert description.startswith("diagnostics_read only:"), description
    assert "Never together with limit." in description


def test_limit_keeps_one_grounding_across_the_improve_actions(isolated_home: Path) -> None:
    description = _improve_schema_property("limit").get("description", "")

    assert description.startswith("Maximum records to return in this call."), description


@pytest.mark.parametrize(
    "words",
    [
        "knowledge absent",
        "page not retrieved",
        "answer still wrong",
        "read-only",
        "100",
        "generation",
    ],
)
def test_the_narration_states_the_causes_that_it_is_read_only_its_default_and_generation(
    words: str,
) -> None:
    assert words in _narration()
