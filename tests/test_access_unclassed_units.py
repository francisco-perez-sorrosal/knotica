"""A published unit that has no class is refused at the MCP edge, before its handler runs.

The classification is checked against the live server by the verification chain, but the
edge must not rely on that: a tool or an action nobody classed, published by a server the
chain never saw, is refused to every kind of principal and recorded as ``denied``. What
names no unit at all -- an action a verb does not offer, a tool the server does not
publish -- is still answered by the dispatch that answers it today.

The probes are servers built here that publish one thing the classification lacks.
"""

import json
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

import pytest
from pydantic import Field

from knotica.core.capabilities import CLASSIFICATION, McpUnit
from knotica.mcp_server import tools_dispatch_lane_common as lane_common
from knotica.mcp_server.recording_server import RecordingServer, unit_of
from knotica.mcp_server.tool_params import grounded
from support.dispatch import build_full_server, call_tool, payload_of

UNCLASSED_TOOL = "unclassed_probe"
UNCLASSED_ACTION = "unclassed_action"
EVERY_KIND = [
    pytest.param({}, id="undeclared"),
    *[
        pytest.param({"principal_kind": kind, "principal_id": "probe-1"}, id=kind)
        for kind in ("human", "agent", "gate", "policy")
    ],
]
ACTION_OF_THE_VERB = "status"
HANDLER_RAN = "the handler ran"

ActionWithOneThatIsUnclassed = Annotated[
    str | None,
    grounded("What to do.", (ACTION_OF_THE_VERB, UNCLASSED_ACTION)),
]


class Handlers:
    """Records each time a probe's handler is entered, so a refusal can be shown to precede it."""

    def __init__(self) -> None:
        self.entered: list[str] = []


@pytest.fixture
def handlers() -> Handlers:
    return Handlers()


def _probe_server(handlers: Handlers) -> RecordingServer:
    """A server that publishes one flat tool and a ``vault`` offering one unclassed action."""
    server = RecordingServer("probe")

    @server.tool(name=UNCLASSED_TOOL)
    def unclassed_probe() -> dict[str, Any]:
        handlers.entered.append(UNCLASSED_TOOL)
        return {"ok": True, "message": HANDLER_RAN}

    @server.tool(name="vault")
    def vault(action: ActionWithOneThatIsUnclassed = None) -> dict[str, Any]:
        handlers.entered.append(f"vault:{action}")
        return {"ok": True, "message": HANDLER_RAN}

    return server


def _error_of(result: Any) -> dict[str, Any]:
    assert result.isError, payload_of(result)
    return payload_of(result)["error"]


def _dispatch_records(telemetry: Path) -> list[dict[str, Any]]:
    return [
        record
        for day in sorted(telemetry.glob("dispatch-*.jsonl"))
        for record in map(json.loads, day.read_text(encoding="utf-8").splitlines())
        if record["event"] == "dispatch"
    ]


@pytest.fixture
def telemetry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KNOTICA_TELEMETRY_DIR", str(tmp_path / "telemetry"))
    return tmp_path / "telemetry"


# --- the unit a call names, with or without a class ------------------------------------


def test_the_probe_unit_has_no_class_to_begin_with() -> None:
    assert McpUnit(UNCLASSED_TOOL) not in CLASSIFICATION
    assert McpUnit("vault", UNCLASSED_ACTION) not in CLASSIFICATION


def test_a_published_tool_with_no_class_names_its_own_unit(handlers: Handlers) -> None:
    server = _probe_server(handlers)
    handler = server._tool_manager.get_tool(UNCLASSED_TOOL).fn  # noqa: SLF001

    assert unit_of(UNCLASSED_TOOL, {}, handler) == McpUnit(UNCLASSED_TOOL)


def test_a_published_action_with_no_class_names_its_own_unit(handlers: Handlers) -> None:
    server = _probe_server(handlers)
    handler = server._tool_manager.get_tool("vault").fn  # noqa: SLF001

    assert unit_of("vault", {"action": UNCLASSED_ACTION}, handler) == McpUnit(
        "vault", UNCLASSED_ACTION
    )


def test_a_verb_with_actions_is_read_as_having_them_from_its_handler_not_from_the_classification(
    handlers: Handlers,
) -> None:
    # `unclassed_verb` is in no table, so an edge that read "has actions" off the
    # classification would see a flat tool and name a unit with no action.
    server = RecordingServer("probe")

    @server.tool(name="unclassed_verb")
    def unclassed_verb(action: ActionWithOneThatIsUnclassed = None) -> dict[str, Any]:
        handlers.entered.append("unclassed_verb")
        return {"ok": True}

    handler = server._tool_manager.get_tool("unclassed_verb").fn  # noqa: SLF001

    assert unit_of("unclassed_verb", {"action": UNCLASSED_ACTION}, handler) == McpUnit(
        "unclassed_verb", UNCLASSED_ACTION
    )


def test_a_tool_no_handler_is_known_for_is_named_as_a_flat_unit_and_so_refused_by_default() -> None:
    assert unit_of("no_such_tool", {"action": "anything"}) == McpUnit("no_such_tool")


def test_an_action_the_verbs_handler_does_not_publish_names_no_unit(handlers: Handlers) -> None:
    server = _probe_server(handlers)
    handler = server._tool_manager.get_tool("vault").fn  # noqa: SLF001

    assert unit_of("vault", {"action": "no_such_action"}, handler) is None
    assert unit_of("vault", {}, handler) is None


# --- the edge refuses it ---------------------------------------------------------------


@pytest.mark.parametrize("declaration", EVERY_KIND)
def test_a_published_tool_with_no_class_is_refused_to_every_kind_before_its_handler_runs(
    declaration: dict[str, str], handlers: Handlers
) -> None:
    error = _error_of(call_tool(_probe_server(handlers), UNCLASSED_TOOL, declaration))

    assert error["code"] == "ACCESS_DENIED"
    assert error["retryable"] is False
    assert UNCLASSED_TOOL in error["message"]
    assert "no capability class" in error["message"]
    assert handlers.entered == []


@pytest.mark.parametrize("declaration", EVERY_KIND)
def test_a_published_action_with_no_class_is_refused_to_every_kind_before_its_handler_runs(
    declaration: dict[str, str], handlers: Handlers
) -> None:
    arguments = {"action": UNCLASSED_ACTION, **declaration}

    error = _error_of(call_tool(_probe_server(handlers), "vault", arguments))

    assert error["code"] == "ACCESS_DENIED"
    assert UNCLASSED_ACTION in error["message"]
    assert "no capability class" in error["message"]
    assert handlers.entered == []


def test_a_refusal_of_an_unclassed_unit_is_recorded_as_denied(
    handlers: Handlers, telemetry: Path
) -> None:
    call_tool(_probe_server(handlers), UNCLASSED_TOOL, {})
    call_tool(_probe_server(handlers), "vault", {"action": UNCLASSED_ACTION})

    assert [record["outcome"] for record in _dispatch_records(telemetry)] == ["denied", "denied"]


def test_a_classified_action_of_the_same_probe_verb_still_reaches_its_handler(
    handlers: Handlers,
) -> None:
    result = call_tool(_probe_server(handlers), "vault", {"action": ACTION_OF_THE_VERB})

    assert not result.isError, payload_of(result)
    assert handlers.entered == [f"vault:{ACTION_OF_THE_VERB}"]


def test_an_action_the_verb_does_not_offer_is_still_the_handlers_invalid_argument() -> None:
    result = call_tool(build_full_server(), "vault", {"action": "no_such_action"})

    assert _error_of(result)["code"] == "INVALID_ARGUMENT"


def test_a_name_the_server_does_not_publish_still_gets_the_unknown_tool_answer(
    handlers: Handlers,
) -> None:
    result = call_tool(_probe_server(handlers), "no_such_tool", {"principal_kind": "agent"})

    assert result.isError
    assert "ACCESS_DENIED" not in result.content[0].text
    assert handlers.entered == []


# --- a lane routes to a verb whose handler publishes an action the classification lacks ---


@pytest.fixture
def lane_server(monkeypatch: pytest.MonkeyPatch, handlers: Handlers) -> RecordingServer:
    """The full server, built while the handler its lanes route ``loop`` to offers one more action."""

    def loop(
        action: Annotated[
            str | None, Field(json_schema_extra={"enum": ["status", UNCLASSED_ACTION]})
        ] = None,
    ) -> dict[str, Any]:
        handlers.entered.append(f"loop:{action}")
        return {"ok": True}

    real = lane_common._flat_handlers()  # noqa: SLF001
    monkeypatch.setattr(lane_common, "_HANDLERS", MappingProxyType({**real, "loop": loop}))
    return build_full_server()


LANE_CALL = {"action": "loop", "loop_action": UNCLASSED_ACTION}


def test_an_unclassed_action_reached_through_a_lane_names_its_own_unit(
    lane_server: RecordingServer,
) -> None:
    assert unit_of("improve", LANE_CALL) == McpUnit("loop", UNCLASSED_ACTION)


@pytest.mark.parametrize("declaration", EVERY_KIND)
def test_an_unclassed_action_reached_through_a_lane_is_refused_before_the_verb_runs(
    declaration: dict[str, str], lane_server: RecordingServer, handlers: Handlers
) -> None:
    error = _error_of(call_tool(lane_server, "improve", {**LANE_CALL, **declaration}))

    assert error["code"] == "ACCESS_DENIED"
    assert "no capability class" in error["message"]
    assert handlers.entered == []
