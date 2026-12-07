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

from knotica.core.query_engine import QueryResult
from knotica.mcp_server import server as server_mod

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
