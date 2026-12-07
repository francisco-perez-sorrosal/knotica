"""The principal recorded by the three writers that put pages and sources in a vault.

``write_page``, ``store_source`` and ``create_topic`` each take the principal as an
argument and record it as the commit's trailer block, leaving the subject, author
and committer as they were. Over MCP each tool resolves the call's declaration once,
before any vault is opened: an undeclared call records the owner, a declared one
records itself for that call only, and a malformed one is refused with no commit.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
import pytest

from knotica.core.operations.create_topic import create_topic
from knotica.core.operations.store_source import store_source
from knotica.core.operations.write_page import write_page
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
NEW_TOPIC = "robotics"
PAGE = "planning-loops"
CITATION_KEY = "wang2024newkey"
SUMMARY = "add planning loops"
SOURCE_TITLE = "AWM"
SOURCE_URL = "https://example.org/awm"

PAGE_CONTENT = """\
---
type: concept
topic: agentic-systems
created: 2026-07-03
updated: 2026-07-03
confidence: high
sources: [yao2022react]
status: active
tags: [reasoning, planning]
---

# Planning Loops

Deliberate interleaving of planning and acting.
"""

SOURCE_BODY = "# AWM\n\nBody.\n"

# What each writer is told to record: its tool name, as the operation it commits under.
OPERATION_OF = {
    "write_page": "write-page",
    "store_source": "store-source",
    "create_topic": "create-topic",
}


def _head_trailers(vault: Path) -> list[str]:
    """The HEAD commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)")
    return [line for line in out.splitlines() if line]


def _head_subject(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%s").strip()


def _block(kind: str, principal_id: str, surface: str, tool: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {principal_id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {OPERATION_OF[tool]}",
    ]


# --- the three operations, called directly ---------------------------------------


def _write_page_directly(vault: Path, **extra: Any) -> dict[str, object]:
    return write_page(LocalFSStore(vault), vault, TOPIC, PAGE, PAGE_CONTENT, SUMMARY, **extra)


def _store_source_directly(vault: Path, **extra: Any) -> dict[str, object]:
    return store_source(
        LocalFSStore(vault),
        vault,
        TOPIC,
        CITATION_KEY,
        SOURCE_TITLE,
        SOURCE_BODY,
        SOURCE_URL,
        **extra,
    )


def _create_topic_directly(vault: Path, **extra: Any) -> dict[str, object]:
    return create_topic(LocalFSStore(vault), vault, NEW_TOPIC, **extra)


DIRECT_WRITERS = {
    "write_page": (_write_page_directly, f"knotica(write_page): {TOPIC} — {SUMMARY}"),
    "store_source": (
        _store_source_directly,
        f"knotica(store_source): {TOPIC} — {SOURCE_TITLE}",
    ),
    "create_topic": (
        _create_topic_directly,
        f"knotica(create_topic): {NEW_TOPIC} — new topic {NEW_TOPIC}",
    ),
}


@pytest.mark.parametrize("tool", sorted(DIRECT_WRITERS))
def test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject(
    tool: str, template_vault: Path
) -> None:
    write, expected_subject = DIRECT_WRITERS[tool]

    write(template_vault, principal=TEST_PRINCIPAL)

    assert _head_trailers(template_vault) == _block("human", "test-owner", "cli", tool)
    assert _head_subject(template_vault) == expected_subject


@pytest.mark.parametrize("tool", sorted(DIRECT_WRITERS))
def test_a_writer_given_no_principal_is_refused_and_commits_nothing(
    tool: str, template_vault: Path
) -> None:
    write, _ = DIRECT_WRITERS[tool]
    before = git_commit_count(template_vault)

    with pytest.raises(TypeError, match="principal"):
        write(template_vault)

    assert git_commit_count(template_vault) == before


def test_recreating_an_existing_topic_with_a_principal_makes_no_commit(
    template_vault: Path,
) -> None:
    before = git_commit_count(template_vault)

    create_topic(LocalFSStore(template_vault), template_vault, TOPIC, principal=TEST_PRINCIPAL)

    assert git_commit_count(template_vault) == before


# --- the three tools, called over MCP --------------------------------------------


async def _call(tool: str, arguments: dict[str, Any]) -> Any:
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(build_verb_server()) as session:
        await session.initialize()
        return await session.call_tool(tool, arguments)


def _call_tool(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Run one tool call; return whether it errored and its decoded payload."""
    result = anyio.run(_call, tool, arguments)
    return bool(result.isError), json.loads(result.content[0].text)


MCP_ARGUMENTS: dict[str, dict[str, str]] = {
    "write_page": {"topic": TOPIC, "page": PAGE, "content": PAGE_CONTENT, "summary": SUMMARY},
    "store_source": {
        "topic": TOPIC,
        "citation_key": CITATION_KEY,
        "title": SOURCE_TITLE,
        "content": SOURCE_BODY,
        "source_url": SOURCE_URL,
    },
    "create_topic": {"topic": NEW_TOPIC},
}


@pytest.mark.parametrize("tool", sorted(MCP_ARGUMENTS))
def test_a_tool_called_without_a_declaration_records_the_owner_through_mcp(
    tool: str, vault_config: Path, template_vault: Path
) -> None:
    errored, _ = _call_tool(tool, MCP_ARGUMENTS[tool])

    assert not errored
    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", tool)


@pytest.mark.parametrize("tool", sorted(MCP_ARGUMENTS))
def test_a_declared_agent_is_recorded_on_its_own_call_only(
    tool: str, vault_config: Path, template_vault: Path
) -> None:
    declared = {**MCP_ARGUMENTS[tool], "principal_kind": "agent", "principal_id": "worker-1"}
    _call_tool(tool, declared)
    assert _head_trailers(template_vault) == _block("agent", "worker-1", "mcp", tool)

    # A second, undeclared write after it: a distinct page, source or topic.
    later = {
        "write_page": {**MCP_ARGUMENTS[tool], "page": "another-page"},
        "store_source": {**MCP_ARGUMENTS[tool], "citation_key": "wang2024other"},
        "create_topic": {"topic": "chemistry"},
    }[tool]
    _call_tool(tool, later)

    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", tool)


@pytest.mark.parametrize("tool", sorted(MCP_ARGUMENTS))
def test_an_invalid_declaration_is_refused_naming_the_value_with_no_commit(
    tool: str, vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    errored, body = _call_tool(tool, {**MCP_ARGUMENTS[tool], "principal_kind": "robot"})

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before
