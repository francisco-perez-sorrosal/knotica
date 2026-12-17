"""A topic's goals as the ``goals`` action of the ``improve`` lane reads them.

Each case drives the published server through an in-memory client, so what is pinned is what a
client sees: the answer, the refusal's code and the call shape. The reader's own rules (the
states, the filters, the cursor) are pinned beside the reader; these cases hold what the edge
adds: the lane's call shape, the class the action is granted under, and the three structured
parameters the owner's approval will take, tried here because the lane's generated call shape
must be able to carry an object, an array and an array of strings.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of, tool_schema

from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES, CLASSIFICATION, McpUnit
from knotica.core.goals.record import (
    Answered,
    Charter,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    NeverClosed,
    Retired,
    charter_path,
    goals_path,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    render_charter,
    render_goals,
)
from knotica.core.principal import Principal
from knotica.mcp_server import server as server_mod
from knotica.mcp_server import tools_dispatch_lane_common as lane_common

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "mcp")
AN_AGENT = {"principal_kind": "agent", "principal_id": "night-run"}
SEALED = "Which fields does the paper keep, sealed case"


def _call(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    request = {"action": "goals", "goals_action": "read", "topic": TOPIC, "vault": "main"}
    result = call_tool(build_full_server(), "improve", {**request, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _read(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert not failed, payload
    payload.pop("next_stage", None)
    return payload


def _refusal(**arguments: Any) -> dict[str, Any]:
    failed, payload = _call(**arguments)
    assert failed, payload
    return dict(payload["error"])


# --- a topic's records, written the way the one writer leaves them ----------------------------


def _evidence() -> Evidence:
    return Evidence(
        at="2026-12-16T21:03:55Z",
        asked_at_commit="9f2b11e",
        requested_by=Principal("human", "owner", "cli"),
        model="claude-test-model",
        runner="compiled",
        answer="It keeps the step's state.",
        answer_truncated=False,
        cited=("wang2024awm",),
        pages_used=("agentic-systems/awm.md",),
        unresolved=(),
        matched=("wang2024awm",),
        verdict="pass",
        reasons=(),
    )


def _goal(number: int, *, closed: bool = False, retired: bool = False) -> Goal:
    check = (
        CheckState(1, 1, _evidence(), Closed("2026-12-16T21:03:55Z", Answered(_evidence())))
        if closed
        else CheckState(0, 0, None, NeverClosed())
    )
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the workflow memory store, case {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(f"{SEALED} {number}?"),
        life=Retired("2026-12-16T22:00:00Z") if retired else Current(),
        check=check,
    )


def _put(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _approve(vault: Path, *goals: Goal) -> None:
    _put(vault, goals_path(TOPIC), render_goals(GoalsRecord(1, 100, goals)))
    stored = Charter(
        schema_version=1,
        summary="Agent memory, for questions on how agents remember.",
        covers=("workflow memory",),
        leaves_out=(),
        owner_words="I want this topic to answer how agents keep memory.",
        approved_at="2026-12-16T20:11:04Z",
        approved_by=OWNER,
    )
    _put(vault, charter_path(TOPIC), render_charter(stored))


# --- the answer -------------------------------------------------------------------------------


def test_a_topic_with_no_charter_and_no_goals_reads_absent_and_says_how_to_begin(
    vault_config: Path, template_vault: Path
) -> None:
    read = _read()

    assert read["goals"] == {"state": "absent"} and read["charter"] == {"state": "absent"}
    assert read["items"] == [] and read["total_count"] == 0
    assert "goals_action=charter mode=dry-run" in read["next"]


def test_a_topic_with_a_charter_and_no_goal_counts_none_approved(
    vault_config: Path, template_vault: Path
) -> None:
    _approve(template_vault)

    read = _read()

    assert read["goals"] == {"state": "none_approved"} and read["charter"]["state"] == "set"


def test_the_current_goals_read_in_priority_order_with_their_rank(
    vault_config: Path, template_vault: Path
) -> None:
    _approve(template_vault, _goal(3), _goal(1, closed=True), _goal(2, retired=True))

    read = _read()

    assert [(item["id"], item["rank"]) for item in read["items"]] == [("g-003", 1), ("g-001", 2)]
    assert read["goals"] == {"state": "counted", "passing": 1, "total": 2}


def test_the_filter_keeps_the_failing_goals_or_the_passing_ones(
    vault_config: Path, template_vault: Path
) -> None:
    _approve(template_vault, _goal(1), _goal(2, closed=True))

    assert [item["id"] for item in _read(which="failing")["items"]] == ["g-001"]
    assert [item["id"] for item in _read(which="passing")["items"]] == ["g-002"]


def test_a_goal_never_closed_carries_no_sibling_and_a_closed_one_carries_it(
    vault_config: Path, template_vault: Path
) -> None:
    _approve(template_vault, _goal(1), _goal(2, closed=True))

    first, second = _read()["items"]

    assert not {"sibling", "sibling_check"} & first.keys()
    assert second["sibling"] == f"{SEALED} 2?" and second["sibling_check"]["verdict"] == "pass"


def test_pages_walk_the_goals_by_cursor_and_a_changed_list_makes_the_cursor_stale(
    vault_config: Path, template_vault: Path
) -> None:
    _approve(template_vault, _goal(1), _goal(2), _goal(3))

    first = _read(limit=2)
    second = _read(limit=2, cursor=first["next_cursor"])
    _approve(template_vault, _goal(1), _goal(2))
    stale = _refusal(limit=2, cursor=first["next_cursor"])

    assert [item["id"] for item in first["items"] + second["items"]] == ["g-001", "g-002", "g-003"]
    assert (first["has_more"], second["has_more"]) == (True, False)
    assert stale["code"] == "INVALID_CURSOR" and "without a cursor" in stale["fix"]


@pytest.mark.parametrize(
    ("arguments", "named"),
    [({"which": "some"}, "which"), ({"limit": 0}, "limit"), ({"limit": 51}, "limit")],
)
def test_a_filter_or_a_page_size_outside_its_set_is_refused_naming_it(
    vault_config: Path, template_vault: Path, arguments: dict[str, Any], named: str
) -> None:
    error = _refusal(**arguments)

    assert error["code"] == "INVALID_ARGUMENT" and named in error["message"]


def test_a_goals_record_that_cannot_be_read_answers_unreadable_and_not_an_error(
    vault_config: Path, template_vault: Path
) -> None:
    _put(template_vault, goals_path(TOPIC), "{not json")

    assert _read()["goals"] == {"state": "unreadable", "reason": "malformed"}


def test_a_topic_the_vault_does_not_hold_is_refused(
    vault_config: Path, template_vault: Path
) -> None:
    assert _refusal(topic="no-such-topic")["code"] == "TOPIC_NOT_FOUND"


def test_the_answer_a_lane_call_gives_names_where_the_lane_goes_next(
    vault_config: Path, template_vault: Path
) -> None:
    failed, payload = _call()

    assert not failed and payload["next_stage"]["lane"] == "improve"


# --- the class the action is granted under ----------------------------------------------------

#: A policy only a test builds: an agent is granted every class but reading.
_NO_READING_FOR_AN_AGENT = Policy(
    {"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}}
)


def test_the_goals_read_is_classed_read_and_granted_to_the_kind_that_may_read(
    vault_config: Path, template_vault: Path
) -> None:
    assert CLASSIFICATION[McpUnit("goals", "read")] == "read"

    failed, payload = _call(**AN_AGENT)

    assert not failed and payload["goals"] == {"state": "absent"}


def test_the_goals_read_is_refused_to_a_kind_that_is_not_granted_reading(
    vault_config: Path, template_vault: Path
) -> None:
    server = server_mod.build_server(policy=_NO_READING_FOR_AN_AGENT)
    request = {"action": "goals", "goals_action": "read", "topic": TOPIC, "vault": "main"}

    result = call_tool(server, "improve", {**request, **AN_AGENT})

    assert result.isError and payload_of(result)["error"]["code"] == "ACCESS_DENIED"


# --- the call shape ---------------------------------------------------------------------------

#: What an approved goal's state is made of; no call takes any of it, so no call can set it.
_CHECK_FIELDS = frozenset(
    {"passes", "closed_at", "checks_run", "checks_passed", "last_check", "sibling_check"}
)


def test_the_lane_publishes_the_goals_actions_and_their_parameters() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert properties["goals_action"]["enum"] == ["read", "charter", "check"]
    assert properties["which"]["enum"] == ["all", "failing", "passing"]


def test_no_published_parameter_sets_the_state_of_a_goal() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert not _CHECK_FIELDS & properties.keys()


def test_the_lane_declares_the_three_structured_parameters_as_an_object_and_two_arrays() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert _types(properties["charter"]) == {"object"}
    assert _types(properties["goal_list"]) == {"array"}
    assert _types(properties["retire"]) == {"array"}
    assert _item_types(properties["retire"]) == {"string"}


def _types(schema: dict[str, Any]) -> set[str]:
    options = schema.get("anyOf", [schema])
    return {option["type"] for option in options if option.get("type") != "null"}


def _item_types(schema: dict[str, Any]) -> set[str]:
    options = schema.get("anyOf", [schema])
    return {option["items"]["type"] for option in options if "items" in option}


def _spy_on_goals_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """Replace the registered ``goals`` handler by one that records what reached it."""
    received: dict[str, Any] = {}
    real = lane_common._flat_handlers()["goals"]

    @functools.wraps(real)
    def spy(**arguments: Any) -> Any:
        received.update(arguments)
        return real(**arguments)

    handlers: dict[str, Callable[..., Any]] = {**lane_common._flat_handlers(), "goals": spy}
    monkeypatch.setattr(lane_common, "_HANDLERS", MappingProxyType(handlers))
    return received


def test_an_object_and_two_arrays_reach_the_handler_as_an_object_and_two_arrays(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received = _spy_on_goals_handler(monkeypatch)
    charter = {"summary": "s", "covers": ["a", "b"], "leaves_out": [], "owner_words": "w"}
    goal_list = [
        {"id": "g-002", "question": "q", "must_cite": ["k"], "sibling": "s"},
        {"question": "new", "must_cite": ["k", "j"], "sibling": "t"},
    ]

    failed, payload = _call(charter=charter, goal_list=goal_list, retire=["g-004", "g-005"])

    assert not failed, payload
    assert received["charter"] == charter
    assert received["goal_list"] == goal_list
    assert received["retire"] == ["g-004", "g-005"]
    assert isinstance(received["retire"], list) and isinstance(received["retire"][0], str)
