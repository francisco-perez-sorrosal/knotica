"""The principal each entry point resolves where a loop is started.

A loop pass runs as whoever started it. The command line and the MCP loop dispatcher
resolve the declaration once, before the runner is built (an invalid one is refused);
a single call records that call's surface; the watcher and the service daemon run as
the loop itself (``policy``/``loop``/``loop``). The eval commit a pass fetches home is
made inside the evaluate callable, so each case reads the principal the harness's eval
run is handed back off the runner the entry point built. The two MCP tools that
commit outside a pass, ``baseline_probe`` and branch deletion, resolve it the same way.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from knotica.cli import loop as cli_loop
from knotica.cli import main
from knotica.core import loop as core_loop
from knotica.core.compile_run import run_compile
from knotica.core.loop import LoopRunner
from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL, Principal
from knotica.mcp_server import tools_source_ingest
from knotica.programs.query import bootstrap_query_artifact
from knotica.service.manager import _default_run_topic
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.trainset import populate_query_trainset
from support.vault import git_commit_count, git_head_sha, run_git

TOPIC = "agentic-systems"
OWNER_ON_CLI = Principal("human", "owner", "cli")
OWNER_ON_MCP = Principal("human", "owner", "mcp")
AGENT_ON_CLI = Principal("agent", "worker-1", "cli")
AGENT_ON_MCP = Principal("agent", "worker-1", "mcp")
AGENT_DECLARATION = {"principal_kind": "agent", "principal_id": "worker-1"}
# An instrument commit is a person's, so a test that declares a caller there declares one.
PERSON_ON_MCP = Principal("human", "reviewer-1", "mcp")
PERSON_DECLARATION = {"principal_kind": "human", "principal_id": "reviewer-1"}
CLI_AGENT_FLAGS = ["--principal-kind", "agent", "--principal-id", "worker-1"]


# --- reading a commit back, and the eval record a runner would write ----------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _block(principal: Principal, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {principal.kind}",
        f"Knotica-Principal-Id: {principal.id}",
        f"Knotica-Surface: {principal.surface}",
        f"Knotica-Operation: {operation}",
    ]


@pytest.fixture
def eval_principal_seen(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Stand in for the billed harness; record the principal its eval run is handed."""
    seen: dict[str, Any] = {}

    def run_eval(topic: str, *, source_root: Path, **kwargs: Any) -> SimpleNamespace:
        seen["principal"] = kwargs.get("principal")
        return SimpleNamespace(
            record=SimpleNamespace(
                scalar=0.9, generation=1, harness_version="fake", corpus_ref="corpus-1"
            ),
            clone_root=source_root,
        )

    monkeypatch.setattr("knotica.evals.harness.run_eval", run_eval)
    return seen


def _evaluate_as_the_runner_would(
    runner: LoopRunner, vault: Path, seen: dict[str, Any]
) -> Principal | None:
    runner._evaluate(TOPIC, vault, None)  # noqa: SLF001
    return seen["principal"]


# --- the command line ---------------------------------------------------------------


def _parsed_loop_args(vault: Path, *extra: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    cli_loop.configure(parser.add_subparsers())
    return parser.parse_args(["loop", "--topic", TOPIC, "--vault", str(vault), *extra])


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["--once"], OWNER_ON_CLI),
        (["--once", *CLI_AGENT_FLAGS], AGENT_ON_CLI),
        (["--set-baseline", "0.0"], OWNER_ON_CLI),
        (["--rebaseline", "best", *CLI_AGENT_FLAGS], AGENT_ON_CLI),
    ],
    ids=["undeclared", "declared agent", "zero baseline is still a single call", "rebaseline"],
)
def test_a_loop_command_that_is_one_call_runs_as_the_caller_on_the_cli_surface(
    flags: list[str],
    expected: Principal,
    unconfigured_env: Path,
    template_vault: Path,
    eval_principal_seen: dict[str, Any],
) -> None:
    runner = cli_loop._build_runner(_parsed_loop_args(template_vault, *flags), template_vault)

    assert _evaluate_as_the_runner_would(runner, template_vault, eval_principal_seen) == expected


@pytest.mark.parametrize("flags", [[], CLI_AGENT_FLAGS], ids=["undeclared", "declared agent"])
def test_the_watcher_runs_as_the_loop_itself_whatever_is_declared(
    flags: list[str],
    unconfigured_env: Path,
    template_vault: Path,
    eval_principal_seen: dict[str, Any],
) -> None:
    runner = cli_loop._build_runner(_parsed_loop_args(template_vault, *flags), template_vault)

    seen = _evaluate_as_the_runner_would(runner, template_vault, eval_principal_seen)
    assert seen == SCHEDULED_LOOP_PRINCIPAL == Principal("policy", "loop", "loop")


@pytest.mark.parametrize("mode", [["--once"], []], ids=["one call", "watcher"])
def test_an_invalid_declaration_on_a_loop_command_is_refused_before_a_runner_is_built(
    mode: list[str],
    vault_config: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    built: list[object] = []
    monkeypatch.setattr(cli_loop, "build_loop_runner", lambda *a, **k: built.append(a))

    with pytest.raises(SystemExit) as refused:
        main(["improve", "loop", "--topic", TOPIC, *mode, "--principal-kind", "robot"])

    assert refused.value.code == 2
    assert "robot" in capsys.readouterr().err
    assert built == []


# --- the MCP loop dispatcher --------------------------------------------------------


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


def _loop(loop_action: str, **extra: Any) -> tuple[bool, dict[str, Any]]:
    return _call("improve", {"action": "loop", "loop_action": loop_action, "topic": TOPIC, **extra})


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ({}, OWNER_ON_MCP),
        (PERSON_DECLARATION, PERSON_ON_MCP),
        ({"principal_surface": "dashboard"}, Principal("human", "owner", "dashboard")),
    ],
    ids=["undeclared", "declared person", "dashboard"],
)
def test_a_baseline_frozen_over_mcp_is_recorded_as_the_caller_on_a_rebaseline(
    declaration: dict[str, str], expected: Principal, vault_config: Path, template_vault: Path
) -> None:
    errored, body = _loop("set_baseline", scalar=0.5, **declaration)

    assert not errored, body
    assert _trailers(template_vault) == _block(expected, "rebaseline")


def test_a_baseline_policy_changed_over_mcp_by_a_declared_person_records_that_person(
    vault_config: Path, template_vault: Path
) -> None:
    assert not _loop("set_baseline", scalar=0.5)[0]

    errored, body = _loop("baseline_policy", policy="latest", **PERSON_DECLARATION)

    assert not errored, body
    assert _trailers(template_vault) == _block(PERSON_ON_MCP, "baseline-policy")


def test_a_switch_over_mcp_by_a_declared_person_records_that_person_on_an_autonomy_commit(
    vault_config: Path, template_vault: Path
) -> None:
    errored, body = _loop("autonomy", state="on", **PERSON_DECLARATION)

    assert not errored, body
    assert _trailers(template_vault) == _block(PERSON_ON_MCP, "autonomy")


@pytest.mark.parametrize(
    "loop_action", ["set_baseline", "baseline_policy", "run_once", "run_eval", "autonomy"]
)
def test_an_invalid_declaration_on_a_loop_action_is_refused_naming_the_value_with_no_commit(
    loop_action: str, vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    errored, body = _loop(loop_action, scalar=0.5, policy="latest", principal_kind="robot")

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before


@pytest.fixture
def runners_built(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[LoopRunner]]:
    """Record every runner a caller builds through the factory; every pass declines."""
    built: list[LoopRunner] = []
    real_build = core_loop.build_loop_runner

    def record(*args: Any, **kwargs: Any) -> LoopRunner:
        runner = real_build(*args, **kwargs)
        built.append(runner)
        return runner

    declined = SimpleNamespace(
        acted=False,
        decision=None,
        branch=None,
        sha=None,
        scalar=None,
        message="held",
        floors_verdict=None,
        evaluation_asked=False,
    )
    monkeypatch.setattr("knotica.mcp_server.tools_vault.build_loop_runner", record)
    monkeypatch.setattr("knotica.core.loop.build_loop_runner", record)
    monkeypatch.setattr(LoopRunner, "observe_default", lambda self, **_: declined)
    monkeypatch.setattr(LoopRunner, "poll_once", lambda self: declined)
    yield built


def _confirmed(loop_action: str, **extra: Any) -> None:
    errored, preview = _loop(loop_action, **extra)
    assert not errored, preview
    data = preview.get("data", preview)
    errored, ran = _loop(loop_action, confirm=data["confirm_nonce"], **extra)
    assert not errored, ran


@pytest.mark.parametrize("loop_action", ["run_once", "run_eval"])
@pytest.mark.parametrize(
    ("declaration", "expected"),
    [({}, OWNER_ON_MCP), (AGENT_DECLARATION, AGENT_ON_MCP)],
    ids=["undeclared", "declared agent"],
)
def test_a_billed_loop_pass_started_over_mcp_runs_as_the_caller_on_the_mcp_surface(
    loop_action: str,
    declaration: dict[str, str],
    expected: Principal,
    vault_config: Path,
    template_vault: Path,
    runners_built: list[LoopRunner],
    eval_principal_seen: dict[str, Any],
) -> None:
    _confirmed(loop_action, **declaration)

    (runner,) = runners_built[-1:]
    assert _evaluate_as_the_runner_would(runner, template_vault, eval_principal_seen) == expected


# --- the gate a source ingest submits to --------------------------------------------


@pytest.mark.parametrize(
    "principal", [OWNER_ON_MCP, AGENT_ON_MCP], ids=["undeclared", "declared agent"]
)
def test_the_gate_a_source_ingest_drives_runs_as_the_one_that_submitted_it(
    principal: Principal,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    eval_principal_seen: dict[str, Any],
) -> None:
    captured: list[LoopRunner] = []
    branch = f"loop/c/{TOPIC}/source-deadbeef"

    class SpyRunner(LoopRunner):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            captured.append(self)

        def poll_once(self) -> SimpleNamespace:
            return SimpleNamespace(acted=True, branch=branch, decision=None)

    monkeypatch.setattr(tools_source_ingest, "LoopRunner", SpyRunner)

    tools_source_ingest._run_gate(
        LocalFSStore(template_vault), template_vault, TOPIC, branch, principal=principal
    )

    (runner,) = captured
    assert _evaluate_as_the_runner_would(runner, template_vault, eval_principal_seen) == principal


def test_an_invalid_declaration_on_a_source_ingest_submit_is_refused_naming_the_value(
    vault_config: Path,
) -> None:
    errored, body = _call(
        "source_ingest_submit",
        {"topic": TOPIC, "suggestion_id": "sug-1", "mode": "apply", "principal_kind": "robot"},
    )

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]


# --- the service daemon -------------------------------------------------------------


def test_the_service_daemon_runs_every_pass_as_the_loop_itself(
    template_vault: Path, runners_built: list[LoopRunner], eval_principal_seen: dict[str, Any]
) -> None:
    _default_run_topic(template_vault, TOPIC)

    (runner,) = runners_built
    seen = _evaluate_as_the_runner_would(runner, template_vault, eval_principal_seen)
    assert seen == SCHEDULED_LOOP_PRINCIPAL


# --- the baseline probe -------------------------------------------------------------


def _probe(**extra: Any) -> tuple[bool, dict[str, Any]]:
    return _call("baseline_probe", {"topic": TOPIC, **extra})


def test_a_baseline_probe_without_a_declaration_records_the_owner(
    vault_config: Path, template_vault: Path
) -> None:
    errored, body = _probe()

    assert not errored, body
    assert _trailers(template_vault) == _block(OWNER_ON_MCP, "baseline-probe")


def test_a_declared_agent_is_recorded_on_its_own_baseline_probe(
    vault_config: Path, template_vault: Path
) -> None:
    errored, body = _probe(**AGENT_DECLARATION)

    assert not errored, body
    assert _trailers(template_vault) == _block(AGENT_ON_MCP, "baseline-probe")


def test_an_invalid_declaration_on_a_baseline_probe_is_refused_with_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    errored, body = _probe(principal_kind="robot")

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before


# --- deleting a compile branch over MCP ---------------------------------------------


def _compile_branch(vault: Path) -> str:
    populate_query_trainset(LocalFSStore(vault), vault, TOPIC)
    result = run_compile(
        LocalFSStore(vault),
        vault,
        TOPIC,
        use_mipro=False,
        optimize_fn=lambda s, t, train, **k: bootstrap_query_artifact(s, t, train, golden_n=20),
        compare_fn=lambda *a: (0.41, 0.72),
        principal=TEST_PRINCIPAL,
    )
    assert result.branch is not None
    return result.branch


def _delete(branch: str, **extra: Any) -> tuple[bool, dict[str, Any]]:
    return _call(
        "branches", {"action": "delete", "topic": TOPIC, "branch": branch, "mode": "apply", **extra}
    )


def test_a_branch_deleted_over_mcp_without_a_declaration_records_the_owner(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile_branch(template_vault)

    errored, body = _delete(branch)

    assert not errored, body
    assert _trailers(template_vault) == _block(OWNER_ON_MCP, "compile-state")


def test_a_declared_agent_is_recorded_on_its_own_branch_delete(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile_branch(template_vault)

    errored, body = _delete(branch, **AGENT_DECLARATION)

    assert not errored, body
    assert _trailers(template_vault) == _block(AGENT_ON_MCP, "compile-state")


def test_an_invalid_declaration_on_a_branch_delete_is_refused_with_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile_branch(template_vault)
    head = git_head_sha(template_vault)

    errored, body = _delete(branch, principal_kind="robot")

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_head_sha(template_vault) == head
