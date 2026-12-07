"""The nine flat tools that gained the principal declaration answer exactly as before.

The three declaration parameters are published so a caller can say who it is; until an
edge reads them, the handlers discard them. So a call that carries a declaration must
return the very payload the same call returns without one -- the declaration is not
yet an input to anything a flat tool computes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import anyio
import pytest

from knotica.core.capabilities import ACTION_VERBS, McpUnit
from knotica.core.process_model import LANES
from knotica.core.query_engine import QueryResult
from knotica.mcp_server import server as server_mod
from knotica.mcp_server.recording_server import unit_of
from knotica.mcp_server.tools_vault import CADENCE_CHANGE_ARGUMENTS
from support.capability_surface import mcp_offerings, published_tools
from support.dispatch import build_full_server

TOPIC = "agentic-systems"
KNOWN_PAGE = "agent-workflow-memory"

DECLARATION = {
    "principal_kind": "agent",
    "principal_id": "worker-1",
    "principal_surface": "mcp",
}

# One representative call per tool; every one of them succeeds on the template vault.
CALLS: dict[str, dict[str, Any]] = {
    "list_topics": {},
    "read_page": {"topic": TOPIC, "page": KNOWN_PAGE},
    "search": {"query": "workflow", "topic": TOPIC},
    "list_links": {"topic": TOPIC, "page": KNOWN_PAGE},
    "read_protocol": {"operation": "ingest", "topic": TOPIC},
    "wiki_status": {"topic": TOPIC},
    "ingest_progress": {
        "topic": TOPIC,
        "stage": "resolve_topic",
        "title": "declaration is discarded",
        "run_id": "access-edges-run",
    },
    "open_dashboard": {"topic": TOPIC},
    "query": {"topic": TOPIC, "question": "What is AWM?"},
}


async def _call(tool: str, arguments: dict[str, Any]) -> Any:
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(server_mod.build_server()) as session:
        await session.initialize()
        return await session.call_tool(tool, arguments)


def _payload_of(result: Any) -> Any:
    assert not result.isError, result
    if result.structuredContent is not None:
        return result.structuredContent
    return [
        json.loads(block.text) if block.text.startswith("{") else block.text
        for block in result.content
    ]


def _answered(topic: str, question: str, **_kwargs: Any) -> QueryResult:
    return QueryResult(
        answer="AWM induces workflows from trajectories.",
        citations=["wang2024awm"],
        pages_used=[f"{TOPIC}/{KNOWN_PAGE}.md"],
        topic=topic,
        question=question,
    )


def _drop_the_clock(payload: Any) -> Any:
    """The one clock-derived field an ingest event carries; the two calls land in different seconds."""
    if isinstance(payload, dict) and isinstance(payload.get("event"), dict):
        payload = {**payload, "event": {k: v for k, v in payload["event"].items() if k != "ts"}}
    return payload


def _answer(tool: str, declared: bool) -> Any:
    arguments = {**CALLS[tool], **(DECLARATION if declared else {})}
    with patch(
        "knotica.mcp_server.tools_query.answer_question",
        side_effect=lambda store, topic, question, **kw: _answered(topic, question),
    ):
        return _drop_the_clock(_payload_of(anyio.run(_call, tool, arguments)))


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_a_declaration_changes_nothing_a_flat_tool_returns(
    tool: str, vault_config: Path, template_vault: Path
) -> None:
    del vault_config, template_vault

    assert _answer(tool, declared=True) == _answer(tool, declared=False)


# --- the unit of a call ------------------------------------------------------------

_SERVER = build_full_server()
_OFFERINGS = [(unit, tool) for unit, tools in mcp_offerings(_SERVER).items() for tool in tools]


def _call_naming(unit: McpUnit, tool: str) -> dict[str, Any]:
    """The arguments a client passes to reach ``unit`` through ``tool``, as the tool publishes them."""
    arguments: dict[str, Any] = {}
    if tool in LANES:
        arguments["action"] = unit.verb
        action_key = f"{unit.verb}_action"
    else:
        action_key = "action"
    if unit.action is not None:
        arguments[action_key] = unit.action
        assert action_key in published_tools(_SERVER)[tool], f"{tool} publishes no {action_key}"
    if unit.form == "change":
        arguments[CADENCE_CHANGE_ARGUMENTS[0]] = 1
    return arguments


@pytest.mark.parametrize(
    ("unit", "tool"), _OFFERINGS, ids=[f"{tool}:{unit}" for unit, tool in _OFFERINGS]
)
def test_every_unit_the_live_server_offers_is_derived_from_the_call_that_reaches_it(
    unit: McpUnit, tool: str
) -> None:
    assert unit_of(tool, _call_naming(unit, tool)) == unit


def test_home_is_a_unit_of_its_own_and_takes_no_arguments() -> None:
    assert unit_of("home", {}) == McpUnit("home")
    assert unit_of("home", {"action": "ignored"}) == McpUnit("home")


@pytest.mark.parametrize("spelling", [" Query ", "QUERY", "\tquery\n"])
def test_whitespace_and_case_in_a_lane_action_do_not_change_its_unit(spelling: str) -> None:
    assert unit_of("answer", {"action": spelling}) == unit_of("answer", {"action": "query"})
    assert unit_of("answer", {"action": "query"}) == McpUnit("query")


@pytest.mark.parametrize("spelling", ["  RUN_ONCE ", "Run_Once"])
def test_whitespace_and_case_in_a_verbs_own_action_do_not_change_its_unit(spelling: str) -> None:
    unit = unit_of("improve", {"action": "loop", "loop_action": spelling})

    assert unit == McpUnit("loop", "run_once")


def test_a_flat_verb_reads_its_action_from_action_not_from_a_suffixed_name() -> None:
    assert unit_of("vault", {"action": " Status "}) == McpUnit("vault", "status")
    assert unit_of("vault", {"vault_action": "status"}) is None


def test_a_flat_verb_that_takes_actions_maps_to_its_action_like_any_other() -> None:
    assert unit_of("suggestions_review", {"action": "approve"}) == McpUnit(
        "suggestions_review", "approve"
    )
    assert unit_of(
        "fill", {"action": "suggestions_review", "suggestions_review_action": "defer"}
    ) == (McpUnit("suggestions_review", "defer"))


def test_a_superseded_lane_action_is_derived_as_its_live_successor(monkeypatch) -> None:
    from knotica.mcp_server import tools_dispatch_answer

    monkeypatch.setitem(tools_dispatch_answer.SUPERSEDED_ACTIONS, "ask", "query")

    assert unit_of("answer", {"action": " Ask "}) == McpUnit("query")


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("no_such_tool", {}),
        ("answer", {"action": "no_such_verb"}),
        ("answer", {}),
        ("improve", {"action": "loop", "loop_action": "no_such_action"}),
        ("improve", {"action": "loop"}),
        ("improve", {"action": "loop", "loop_action": 7}),
        ("vault", {"action": "no_such_action"}),
        ("vault", {}),
        ("suggestions_review", {"action": "no_such_action"}),
    ],
)
def test_a_call_naming_no_known_tool_verb_or_action_has_no_unit(
    tool: str, arguments: dict[str, Any]
) -> None:
    assert unit_of(tool, arguments) is None


def test_the_cadence_is_read_without_any_change_argument() -> None:
    call = {"action": "loop", "loop_action": "cadence"}

    assert unit_of("improve", call) == McpUnit("loop", "cadence", "read")
    assert unit_of("improve", {**call, CADENCE_CHANGE_ARGUMENTS[0]: None}) == McpUnit(
        "loop", "cadence", "read"
    )


@pytest.mark.parametrize("argument", CADENCE_CHANGE_ARGUMENTS)
def test_the_cadence_is_a_change_when_any_one_change_argument_is_set(argument: str) -> None:
    call = {"action": "loop", "loop_action": "cadence", argument: 1}

    assert unit_of("improve", call) == McpUnit("loop", "cadence", "change")


def test_the_verbs_with_actions_are_the_ones_the_derivation_reads_an_action_for() -> None:
    assert unit_of("search", {"action": "anything"}) == McpUnit("search")
    assert "search" not in ACTION_VERBS
