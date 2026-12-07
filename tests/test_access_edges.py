"""The server's edge: what a call carrying a declaration is answered, and what it is derived to be.

The three declaration parameters are published so a caller can say who it is. The nine
flat tools that gained them still discard them in their handlers, so a call carrying a
declaration must return the very payload the same call returns without one. The edge
reads the declaration before any handler runs: a malformed one is an ``INVALID_ARGUMENT``,
and a policy that withholds the unit's class refuses it with ``ACCESS_DENIED``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

import anyio
import pytest

from knotica.core.capabilities import ACTION_VERBS, CLASSIFICATION, McpUnit
from knotica.core.process_model import LANES
from knotica.core.lock import vault_lock
from knotica.core.query_engine import QueryResult
from knotica.discovery.service import DiscoveryService
from knotica.evals.llm import AnthropicClient
from knotica.mcp_server import server as server_mod
from knotica.mcp_server import tools_dispatch_datasets, vault_ctx
from knotica.mcp_server.recording_server import unit_of
from knotica.mcp_server.tools_vault import CADENCE_CHANGE_ARGUMENTS
import knotica.cli as cli_mod
import knotica.cli.loop as loop_cli
import knotica.service.manager as service_manager
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_MISUSE
from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES
from support.capability_surface import mcp_offerings, published_tools
from support.dispatch import build_full_server, call_tool, payload_of
from support.vault import run_git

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


# --- the decision at the edge -------------------------------------------------------

AGENT = {"principal_kind": "agent", "principal_id": "worker-1"}
MALFORMED = {"principal_kind": "robot", "principal_id": "worker-1"}
ENVELOPE_KEYS = {"code", "message", "fix", "retryable"}

# A policy only a test builds: an agent is granted everything but reading.
_NO_READING_FOR_AN_AGENT = Policy(
    {"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}}
)
_REFUSING = server_mod.build_server(policy=_NO_READING_FOR_AN_AGENT)

READS = [
    pytest.param("list_topics", {}, id="flat"),
    pytest.param("improve", {"action": "metrics_read", "topic": TOPIC}, id="lane-action"),
    pytest.param(
        "improve", {"action": "loop", "loop_action": "cadence", "topic": TOPIC}, id="lane-verb"
    ),
]


def _error_of(result: Any) -> dict[str, Any]:
    assert result.isError, payload_of(result)
    return payload_of(result)["error"]


@pytest.mark.parametrize(("tool", "arguments"), READS)
def test_a_policy_that_withholds_the_class_refuses_the_call_naming_tool_unit_class_and_kind(
    tool: str, arguments: dict[str, Any], vault_config: Path
) -> None:
    error = _error_of(call_tool(_REFUSING, tool, {**arguments, **AGENT}))

    assert error["code"] == "ACCESS_DENIED"
    assert error["retryable"] is False
    assert [word for word in (tool, "read", "agent") if word not in error["message"]] == []


@pytest.mark.parametrize(
    "declaration", [{}, {"principal_kind": "human"}], ids=["undeclared", "human"]
)
@pytest.mark.parametrize(("tool", "arguments"), READS)
def test_a_call_that_declares_no_one_or_a_person_is_not_refused_by_that_policy(
    tool: str, arguments: dict[str, Any], declaration: dict[str, str], vault_config: Path
) -> None:
    result = call_tool(_REFUSING, tool, {**arguments, **declaration})

    assert not result.isError, payload_of(result)


def test_a_refusal_has_the_envelope_of_an_error_a_handler_builds(vault_config: Path) -> None:
    refused = call_tool(_REFUSING, "list_topics", AGENT)
    from_handler = call_tool(
        build_full_server(),
        "improve",
        {"action": "loop", "loop_action": "no_such_action", "topic": TOPIC},
    )

    assert _error_of(from_handler)["code"] == "INVALID_ARGUMENT"
    assert set(_error_of(refused)) == set(_error_of(from_handler)) == ENVELOPE_KEYS
    assert refused.isError is from_handler.isError is True


def test_a_refusal_is_recorded_as_denied_and_nothing_else(
    vault_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KNOTICA_TELEMETRY_DIR", str(tmp_path / "telemetry"))

    call_tool(_REFUSING, "list_topics", AGENT)

    lines = [
        json.loads(line)
        for day in sorted((tmp_path / "telemetry").glob("dispatch-*.jsonl"))
        for line in day.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["outcome"] for record in lines if record["event"] == "dispatch"] == ["denied"]


CALLS_THAT_TAKE_A_DECLARATION = [
    *[pytest.param(tool, arguments, id=tool) for tool, arguments in CALLS.items()],
    pytest.param("improve", {"action": "metrics_read", "topic": TOPIC}, id="improve"),
    pytest.param("fill", {"action": "gaps_read", "topic": TOPIC}, id="fill"),
]


@pytest.mark.parametrize(("tool", "arguments"), CALLS_THAT_TAKE_A_DECLARATION)
def test_a_malformed_declaration_is_an_invalid_argument_naming_the_value_before_any_handler_runs(
    tool: str, arguments: dict[str, Any], vault_config: Path
) -> None:
    error = _error_of(call_tool(build_full_server(), tool, {**arguments, **MALFORMED}))

    assert error["code"] == "INVALID_ARGUMENT"
    assert "robot" in error["message"]


def test_a_declared_agent_calling_a_name_the_server_does_not_publish_is_answered_as_an_undeclared_caller(
    vault_config: Path,
) -> None:
    arguments = {"action": "set_baseline", "topic": TOPIC, "scalar": 0.5}

    declared = call_tool(build_full_server(), "loop", {**arguments, **AGENT})
    undeclared = call_tool(build_full_server(), "loop", arguments)

    assert declared.isError and undeclared.isError
    assert declared.content[0].text == undeclared.content[0].text
    assert "ACCESS_DENIED" not in declared.content[0].text


# --- a refused call does nothing -----------------------------------------------------

# A worker is granted everything but the acts that spend: it may read and write, never bill.
_NO_OPERATING_FOR_AN_AGENT = Policy(
    {"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"operate"}}
)
_NO_OPERATING = server_mod.build_server(policy=_NO_OPERATING_FOR_AN_AGENT)

# Every unit of class ``operate`` a client can reach, by the tool that reaches it. The first
# six bill in the one call that names them; the last three preview first and mint a nonce.
_QUESTION = "What is AWM?"
OPERATE_CALLS: dict[str, tuple[str, dict[str, Any]]] = {
    "query": ("query", {"question": _QUESTION}),
    "query-through-answer": ("answer", {"action": "query", "question": _QUESTION}),
    "source_ingest_submit": (
        "fill",
        {"action": "source_ingest_submit", "suggestion_id": "sg-1", "mode": "apply"},
    ),
    "compile-run": ("improve", {"action": "compile", "compile_action": "run"}),
    "datasets-bootstrap": ("improve", {"action": "datasets", "datasets_action": "bootstrap"}),
    "datasets-bootstrap_train": (
        "improve",
        {"action": "datasets", "datasets_action": "bootstrap_train"},
    ),
    "loop-run_eval": ("improve", {"action": "loop", "loop_action": "run_eval"}),
    "loop-run_once": ("improve", {"action": "loop", "loop_action": "run_once"}),
    "gapfill_discover": ("fill", {"action": "gapfill_discover"}),
}
MISSING_TOPIC = "no-such-topic"
VAULT_RESOLUTION = "vault resolution"
SITUATIONS = ["configured", "no-vault-configured", "missing-topic", "vault-locked"]


@dataclass(frozen=True)
class Situation:
    """Where a refused call lands: the topic it names, the vault if one is configured, the home."""

    topic: str
    vault: Path | None
    home: Path


@pytest.fixture(params=SITUATIONS)
def situation(request: pytest.FixtureRequest) -> Iterator[Situation]:
    if request.param == "no-vault-configured":
        yield Situation(TOPIC, None, request.getfixturevalue("unconfigured_env"))
        return
    request.getfixturevalue("vault_config")
    vault: Path = request.getfixturevalue("template_vault")
    home = request.getfixturevalue("isolated_home")
    topic = MISSING_TOPIC if request.param == "missing-topic" else TOPIC
    with ExitStack() as held:
        if request.param == "vault-locked":
            held.enter_context(vault_lock(vault))
        yield Situation(topic, vault, home)


@pytest.fixture
def delegate_boundary(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What a call that got past the edge would touch first, each made to leave a name here.

    The model client and the search service fail when built; the two places a handler
    resolves the vault only note that they were reached.
    """
    reached: list[str] = []

    def _fail(self: object, *args: object, **kwargs: object) -> None:
        reached.append(type(self).__name__)
        raise AssertionError(f"{type(self).__name__} was built: a refused call reached billing")

    def _noting(original: Callable[..., Any]) -> Callable[..., Any]:
        def resolve(*args: Any, **kwargs: Any) -> Any:
            reached.append(VAULT_RESOLUTION)
            return original(*args, **kwargs)

        return resolve

    monkeypatch.setattr(AnthropicClient, "__init__", _fail)
    monkeypatch.setattr(DiscoveryService, "__init__", _fail)
    for module in (vault_ctx, tools_dispatch_datasets):
        monkeypatch.setattr(module, "resolve", _noting(module.resolve))
    return reached


def _files_under(root: Path) -> dict[str, str]:
    """Every file by relative path (ignored and runtime ones too, git's own store aside)."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.relative_to(root).parts[0] != ".git"
    }


def _left_behind(situation: Situation) -> tuple[Any, ...]:
    """Everything a call could change: the vault's files, commits, branches and worktrees, the home."""
    vault = situation.vault
    history = (
        ()
        if vault is None
        else (
            _files_under(vault),
            run_git(vault, "log", "--all", "--format=%H"),
            run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
            run_git(vault, "worktree", "list", "--porcelain"),
        )
    )
    return (*history, _files_under(situation.home))


def _nonces(situation: Situation) -> list[Path]:
    """The confirmation nonces minted in the vault, if there is one."""
    if situation.vault is None:
        return []
    return sorted(situation.vault.glob(".knotica/locks/*-nonce-*"))


def _refused(tool: str, arguments: dict[str, Any], topic: str) -> Any:
    return call_tool(_NO_OPERATING, tool, {**arguments, "topic": topic, **AGENT})


@pytest.mark.parametrize(("tool", "arguments"), OPERATE_CALLS.values(), ids=OPERATE_CALLS)
def test_a_call_whose_class_the_policy_withholds_is_refused_in_every_situation(
    tool: str,
    arguments: dict[str, Any],
    situation: Situation,
    delegate_boundary: list[str],
) -> None:
    before = _left_behind(situation)

    error = _error_of(_refused(tool, arguments, situation.topic))

    assert error["code"] == "ACCESS_DENIED"
    assert "operate" in error["message"]
    assert delegate_boundary == []
    assert _nonces(situation) == []
    assert _left_behind(situation) == before


def test_the_calls_listed_are_every_unit_of_class_operate_the_server_offers() -> None:
    reached = {unit_of(tool, arguments) for tool, arguments in OPERATE_CALLS.values()}

    operate_units = {
        unit
        for unit, cls in CLASSIFICATION.items()
        if cls == "operate" and isinstance(unit, McpUnit)
    }
    assert reached == operate_units


# The same calls, permitted: what the refusals above kept from happening does happen.
BILLS_IN_ONE_CALL = [
    "query",
    "query-through-answer",
    "datasets-bootstrap",
    "datasets-bootstrap_train",
]
PREVIEWS_FIRST = ["loop-run_eval", "loop-run_once", "gapfill_discover"]


def _permitted(name: str) -> Any:
    tool, arguments = OPERATE_CALLS[name]
    return call_tool(build_full_server(), tool, {**arguments, "topic": TOPIC, **AGENT})


@pytest.mark.parametrize("name", BILLS_IN_ONE_CALL)
def test_a_permitted_call_that_bills_in_one_call_builds_the_model_client(
    name: str, vault_config: Path, delegate_boundary: list[str]
) -> None:
    _permitted(name)

    assert "AnthropicClient" in delegate_boundary


@pytest.mark.parametrize("name", PREVIEWS_FIRST)
def test_a_permitted_call_that_previews_first_mints_a_confirm_nonce(
    name: str, vault_config: Path, template_vault: Path
) -> None:
    result = _permitted(name)

    assert not result.isError, payload_of(result)
    assert len(list(template_vault.glob(".knotica/locks/*-nonce-*"))) == 1


# --- the command-line edge ---------------------------------------------------------------

_AN_AGENT_FLAGS = ["--principal-kind", "agent", "--principal-id", "worker-1"]


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every command module's ``run`` made to note the command path it was handed and succeed."""
    paths: list[str] = []

    def _noting(args: Any) -> int:
        paths.append(getattr(args, cli_mod.COMMAND_PATH_DEST))
        return 0

    for name in cli_mod.COMMAND_NAMES:
        monkeypatch.setattr(f"knotica.cli.{name}.run", _noting)
    return paths


def test_a_command_the_policy_withholds_is_refused_in_one_line_naming_it_its_class_and_kind(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    withholding = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}})

    status = cli_mod.main(["status", "--json", *_AN_AGENT_FLAGS], policy=withholding)

    captured = capsys.readouterr()
    assert status == EXIT_ACCESS_DENIED
    assert captured.out == ""
    lines = captured.err.strip().splitlines()
    assert len(lines) == 1, captured.err
    assert all(word in lines[0] for word in ("status", "read", "agent")), lines[0]
    assert reached == [], "a refused command must not be entered"


def test_the_same_command_is_not_refused_to_a_caller_that_declares_no_one(
    reached: list[str],
) -> None:
    withholding = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"read"}})

    assert cli_mod.main(["status"], policy=withholding) == 0
    assert reached == ["status"]


@pytest.mark.parametrize(
    ("arguments", "words"),
    [
        pytest.param(["improve", "freeze", "--topic", TOPIC], ("improve freeze",), id="freeze"),
        pytest.param(
            ["improve", "loop", "--topic", TOPIC, "--set-baseline", "0.5"],
            ("improve loop", "set-baseline"),
            id="loop-mode",
        ),
    ],
)
def test_an_instrument_command_is_refused_by_the_shipped_policy_naming_its_mode(
    arguments: list[str],
    words: tuple[str, ...],
    reached: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = cli_mod.main([*arguments, *_AN_AGENT_FLAGS])

    captured = capsys.readouterr()
    assert status == EXIT_ACCESS_DENIED
    assert captured.out == ""
    assert all(word in captured.err for word in (*words, "instrument", "agent")), captured.err
    assert reached == []


def test_a_malformed_declaration_is_misuse_on_a_command_that_ignored_it(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        cli_mod.main(["status", "--principal-kind", "robot", "--principal-id", "x"])

    assert exit_.value.code == EXIT_MISUSE
    assert "robot" in capsys.readouterr().err
    assert reached == []


# What the plugin's hooks and slash commands run, and the old names, for a caller declaring no one.
UNDECLARED_CALLS = [
    pytest.param(["status"], "status", id="status"),
    pytest.param(["prompt", "ingest"], "prompt", id="prompt"),
    pytest.param(["tend", "doctor"], "tend doctor", id="tend-doctor"),
    pytest.param(["tend", "doctor", "repair", "--dry-run"], "tend doctor repair", id="repair"),
    pytest.param(["tend", "migrate", "--check"], "tend migrate", id="migrate-check"),
    pytest.param(
        ["tend", "guillotine", "--topic", TOPIC, "a claim"], "tend guillotine", id="guillotine"
    ),
    pytest.param(["init", "--yes"], "init", id="init"),
    pytest.param(["improve", "loop", "--topic", TOPIC], "improve loop", id="loop-watch"),
    pytest.param(["improve", "loop", "--topic", TOPIC, "--once"], "improve loop", id="loop-once"),
    pytest.param(["doctor"], "tend doctor", id="deprecated-name"),
    pytest.param(["improve"], "improve", id="bare-lane"),
]


@pytest.mark.parametrize(("arguments", "command"), UNDECLARED_CALLS)
def test_a_caller_that_declares_no_one_reaches_every_command_the_plugin_runs(
    arguments: list[str], command: str, reached: list[str]
) -> None:
    assert cli_mod.main(arguments) == 0
    assert reached == [command]


def test_no_command_is_misuse_and_the_help_and_version_flags_exit_cleanly(
    reached: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli_mod.main([]) == EXIT_MISUSE
    for flag in ("--help", "--version"):
        with pytest.raises(SystemExit) as exit_:
            cli_mod.main([flag])
        assert exit_.value.code == 0
    assert reached == []
    capsys.readouterr()


# The scheduled pass: decided afresh at each tick, by the service's tick and the watcher's.
WITHHOLDING_THE_PASS = Policy(
    {"human": frozenset(CLASSES), "policy": frozenset(CLASSES) - {"operate"}}
)


class _IdleRunner:
    """A loop runner that observes nothing and has no candidate to gate."""

    def observe_default(self) -> Any:
        return type("Idle", (), {"acted": False})()

    poll_once = observe_default


@pytest.fixture
def built_runners(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The loop's runner factory made to note each build and hand back an idle runner."""
    builds: list[dict[str, Any]] = []

    def _build(*args: Any, **kwargs: Any) -> _IdleRunner:
        builds.append(kwargs)
        return _IdleRunner()

    monkeypatch.setattr("knotica.core.loop.build_loop_runner", _build)
    return builds


def test_the_service_tick_a_policy_withholds_prints_one_line_and_builds_no_runner_then_decides_again(
    template_vault: Path,
    built_runners: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    for _ in range(2):
        service_manager._default_run_topic(template_vault, TOPIC, policy=WITHHOLDING_THE_PASS)

    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 2, lines
    assert all(word in line for line in lines for word in ("loop pass", "operate", "policy"))
    assert built_runners == []

    service_manager._default_run_topic(template_vault, TOPIC)
    assert len(built_runners) == 1, "the next tick decides afresh, under the shipped policy"
    assert capsys.readouterr().err == ""


def _watch_for(
    ticks: int,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    policy: Policy | None = None,
) -> list[str]:
    """Run the watcher for ``ticks`` iterations; return what each tick did to the runner."""
    ran: list[str] = []
    slept: list[float] = []

    def _sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) >= ticks:
            raise KeyboardInterrupt

    clock = type("Clock", (), {"sleep": staticmethod(_sleep)})
    monkeypatch.setattr(loop_cli, "time", clock)
    monkeypatch.setattr(loop_cli, "_tick", lambda runner, observe: ran.append("tick") or False)
    monkeypatch.setattr(loop_cli, "_refresh_runner", lambda runner, cadence, *_: (runner, cadence))
    args = argparse.Namespace(interval=0.2, topic=TOPIC, no_observe=False, no_arena=False)
    kwargs = {} if policy is None else {"policy": policy}
    watching = loop_cli._watch(_IdleRunner(), args, vault, **kwargs)  # type: ignore[arg-type]
    assert watching == 0
    return ran


def test_the_watcher_tick_a_policy_withholds_prints_one_line_and_skips_the_tick_while_the_schedule_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran = _watch_for(3, tmp_path, monkeypatch, policy=WITHHOLDING_THE_PASS)

    assert ran == [], "a refused tick must not touch the runner"
    refusals = [line for line in capsys.readouterr().err.splitlines() if "loop pass" in line]
    assert len(refusals) == 3, "each tick decides afresh and prints its own line"
    assert all(word in refusals[0] for word in ("operate", "policy"))


def test_the_watcher_runs_every_tick_under_the_shipped_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _watch_for(3, tmp_path, monkeypatch) == ["tick", "tick", "tick"]
    assert "loop pass" not in capsys.readouterr().err
