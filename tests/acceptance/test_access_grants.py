"""Acceptance: what the access check lets through, and how a caller declares itself.

The owner keeps everything it can do today, an agent keeps every act that is not on the
instrument (writing the trainset and recording a probe included), a pass an agent starts
keeps its own baseline bookkeeping, and every published tool but ``home`` takes the
declaration. Several scenarios pass before the change on purpose: they pin what the check
must not take away.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drivers.access_calls import (
    FIRST_BASELINE,
    HIGH_WATER_MARK,
    call_lane,
    call_tool,
    error_of,
    instrument_commands,
    instrument_mcp_units,
    pass_on_a_fresh_vault,
    published_parameters,
    run_command,
)
from drivers.entry_points import (
    DECLARATION_PARAMETERS,
    TOPIC,
    Declaration,
    McpClient,
    cli_declaration_help,
)
from drivers.vault_history import commits_made_since, every_commit

AN_AGENT = Declaration("agent", "worker-1")
MALFORMED = Declaration("robot", "worker-1")
MISUSE_EXIT_STATUS = 2

TOOLS_GAINING_THE_DECLARATION = (
    "ingest_progress",
    "list_links",
    "list_topics",
    "open_dashboard",
    "query",
    "read_page",
    "read_protocol",
    "search",
    "wiki_status",
)


# ---------------------------------------------------------------------------
# The owner's calls are unchanged
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "declaration",
    [pytest.param(None, id="undeclared"), pytest.param(Declaration("human"), id="human")],
)
def test_the_owner_still_sets_a_baseline_over_mcp_in_one_commit(
    declaration: Declaration | None, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    result = call_lane(instrument_mcp_units()["loop set_baseline"], declaration)

    assert not result.is_error, result.payload
    assert len(commits_made_since(template_vault, before)) == 1


# ---------------------------------------------------------------------------
# An agent keeps every act that is not on the instrument
# ---------------------------------------------------------------------------


def test_an_agent_curating_an_example_for_the_trainset_is_not_refused_and_commits(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)
    example = {"topic": TOPIC, "query": "What is a plan?", "answer": "A plan.", "verdict": "good"}

    result = call_tool("curate_example", example, AN_AGENT)

    assert not result.is_error, result.payload
    assert len(commits_made_since(template_vault, before)) == 1


def test_an_agent_recording_a_baseline_probe_is_not_refused(vault_config: Path) -> None:
    result = McpClient().call("improve", {"action": "baseline_probe", "topic": TOPIC}, AN_AGENT)

    assert error_of(result).get("code") != "ACCESS_DENIED", result.payload
    assert not result.is_error, result.payload


def test_an_agent_reading_the_loop_cadence_is_not_refused(vault_config: Path) -> None:
    arguments = {"action": "loop", "loop_action": "cadence", "topic": TOPIC}

    result = McpClient().call("improve", arguments, AN_AGENT)

    assert not result.is_error, result.payload


# ---------------------------------------------------------------------------
# What is answered before any decision
# ---------------------------------------------------------------------------


def test_a_malformed_declaration_on_an_instrument_unit_is_an_invalid_argument_not_a_refusal(
    vault_config: Path,
) -> None:
    error = error_of(call_lane(instrument_mcp_units()["loop set_baseline"], MALFORMED))

    assert error.get("code") == "INVALID_ARGUMENT", error


def test_an_action_the_loop_does_not_offer_is_answered_as_today_whoever_declares_it(
    vault_config: Path,
) -> None:
    arguments = {"action": "loop", "loop_action": "no_such_action", "topic": TOPIC}

    error = error_of(McpClient().call("improve", arguments, AN_AGENT))

    assert error.get("code") == "INVALID_ARGUMENT", error


# ---------------------------------------------------------------------------
# A pass an agent starts keeps its own baseline bookkeeping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "situation",
    [
        pytest.param(FIRST_BASELINE, id="first-baseline-of-the-topic"),
        pytest.param(HIGH_WATER_MARK, id="new-high-water-mark-under-best"),
    ],
)
def test_a_pass_started_by_an_agent_makes_exactly_the_commits_an_owner_started_pass_makes(
    situation: str, vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_pass = pass_on_a_fresh_vault(vault_seed, tmp_path, monkeypatch, None, situation)

    agent_pass = pass_on_a_fresh_vault(vault_seed, tmp_path, monkeypatch, AN_AGENT, situation)

    assert owner_pass.errors == (), owner_pass.errors
    assert owner_pass.operations, "the pass must make commits of its own to compare"
    assert agent_pass.errors == (), agent_pass.errors
    assert agent_pass.operations == owner_pass.operations


# ---------------------------------------------------------------------------
# Every tool but home takes the declaration
# ---------------------------------------------------------------------------


def test_every_published_tool_but_home_publishes_the_three_declaration_parameters(
    isolated_home: Path,
) -> None:
    parameters = published_parameters()

    missing = {
        tool: sorted(set(DECLARATION_PARAMETERS) - published)
        for tool, published in parameters.items()
        if tool != "home" and not set(DECLARATION_PARAMETERS) <= published
    }
    assert missing == {}, missing


def test_home_still_takes_no_arguments(isolated_home: Path) -> None:
    assert published_parameters()["home"] == set()


@pytest.mark.parametrize("tool", TOOLS_GAINING_THE_DECLARATION)
def test_each_tool_gaining_the_declaration_tells_a_caller_to_leave_it_empty_to_record_the_owner(
    tool: str, isolated_home: Path
) -> None:
    texts = McpClient().declaration_descriptions().get(tool, [])

    assert len(texts) == len(DECLARATION_PARAMETERS), f"{tool} describes {texts!r}"
    assert all("empty" in text.lower() and "owner" in text.lower() for text in texts), texts


@pytest.mark.parametrize("label", list(instrument_commands()))
def test_every_instrument_command_offers_the_declaration_flags(
    label: str, isolated_home: Path
) -> None:
    command = instrument_commands()[label].arguments[:2]

    assert cli_declaration_help(command), f"{' '.join(command)} must offer --principal-kind"


# ---------------------------------------------------------------------------
# A malformed declaration is refused everywhere one is accepted
# ---------------------------------------------------------------------------

# ``query`` and ``open_dashboard`` are left out on purpose: before the change they would
# ignore the declaration and make a model request or open the dashboard.
CALLS_THAT_IGNORED_THE_DECLARATION: list[Any] = [
    pytest.param("list_topics", {}, id="list_topics"),
    pytest.param("read_page", {"topic": TOPIC, "page": "agent-memory"}, id="read_page"),
    pytest.param("search", {"query": "planning"}, id="search"),
    pytest.param("list_links", {"topic": TOPIC, "page": "agent-memory"}, id="list_links"),
    pytest.param("read_protocol", {"operation": "ingest"}, id="read_protocol"),
    pytest.param("wiki_status", {"view": "scope"}, id="wiki_status"),
    pytest.param(
        "ingest_progress",
        {"topic": TOPIC, "stage": "read", "title": "A source"},
        id="ingest_progress",
    ),
    pytest.param("improve", {"action": "metrics_read", "topic": TOPIC}, id="improve-metrics_read"),
    pytest.param("fill", {"action": "gaps_read", "topic": TOPIC}, id="fill-gaps_read"),
]


@pytest.mark.parametrize(("tool", "arguments"), CALLS_THAT_IGNORED_THE_DECLARATION)
def test_a_malformed_declaration_over_mcp_is_an_invalid_argument_naming_the_value(
    tool: str, arguments: dict[str, Any], vault_config: Path
) -> None:
    error = error_of(McpClient().call(tool, arguments, MALFORMED))

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert "robot" in str(error.get("message", "")), error


@pytest.mark.parametrize(
    "command",
    [pytest.param(("status",), id="status"), pytest.param(("tend", "doctor"), id="tend-doctor")],
)
def test_a_malformed_declaration_on_a_command_that_ignored_it_exits_with_misuse_naming_the_value(
    command: tuple[str, ...], vault_config: Path
) -> None:
    completed = run_command(command, MALFORMED)

    assert completed.returncode == MISUSE_EXIT_STATUS, completed.stderr
    assert "robot" in completed.stderr, completed.stderr
