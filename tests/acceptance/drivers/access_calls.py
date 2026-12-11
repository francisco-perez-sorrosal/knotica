"""Call knotica's units with a declared principal and read what each call left behind.

Bound to surfaces that already exist: the MCP server (through the ``improve`` lane and
the flat tools), the command line, a vault's files and git refs, the isolated home's
configuration, and the dispatch-telemetry files ``KNOTICA_TELEMETRY_DIR`` points at.

Every call runs against the isolated home and config the scenario's fixtures set up, so
neither the owner's real vaults nor the real ``config.toml`` is ever read or written.
No call made here bills: the instrument units are local writes, and the loop pass runs
on the deterministic stand-in evaluation of ``drivers.entry_points``.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from knotica.core.lock import vault_lock

from drivers.entry_points import (
    PASSING_SCALAR,
    TOPIC,
    Declaration,
    McpClient,
    McpResult,
    _data,
    _fake_evaluate,
    run_cli,
)
from drivers.vault_history import commits_made_since, every_commit, principal_trailers
from support.dispatch import configure_default_vault, fresh_vault
from support.vault import run_git

# ---------------------------------------------------------------------------
# The instrument units, as each entry point offers them
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class McpUnit:
    """One unit reached through the ``improve`` lane: the arguments and the names it routes to."""

    arguments: dict[str, Any]
    routed_names: tuple[str, ...]


def instrument_mcp_units(topic: str = TOPIC) -> dict[str, McpUnit]:
    """Every instrument unit on the MCP surface, keyed by a readable label."""
    return {
        "datasets freeze": McpUnit(
            {"action": "datasets", "datasets_action": "freeze", "topic": topic},
            ("improve", "datasets", "freeze"),
        ),
        "golden save": McpUnit(
            {"action": "golden", "golden_action": "save", "topic": topic, "accepted_json": "[]"},
            ("improve", "golden", "save"),
        ),
        "loop set_baseline": McpUnit(
            {"action": "loop", "loop_action": "set_baseline", "topic": topic, "scalar": 0.5},
            ("improve", "loop", "set_baseline"),
        ),
        "loop rebaseline": McpUnit(
            {"action": "loop", "loop_action": "rebaseline", "topic": topic, "mode": "best"},
            ("improve", "loop", "rebaseline"),
        ),
        "loop baseline_policy": McpUnit(
            {
                "action": "loop",
                "loop_action": "baseline_policy",
                "topic": topic,
                "policy": "latest",
            },
            ("improve", "loop", "baseline_policy"),
        ),
    }


@dataclass(frozen=True)
class CliUnit:
    """One instrument command: its arguments and the words a refusal must name."""

    arguments: tuple[str, ...]
    named_words: tuple[str, ...]


def instrument_commands(topic: str = TOPIC) -> dict[str, CliUnit]:
    """Every instrument command and mode of the command line, keyed by a readable label."""
    loop = ("improve", "loop", "--topic", topic)
    return {
        "improve freeze": CliUnit(("improve", "freeze", "--topic", topic), ("improve freeze",)),
        "improve loop --set-baseline": CliUnit(
            (*loop, "--set-baseline", "0.50"), ("improve loop", "set-baseline")
        ),
        "improve loop --rebaseline": CliUnit(
            (*loop, "--rebaseline", "best"), ("improve loop", "rebaseline")
        ),
        "improve loop --baseline-policy": CliUnit(
            (*loop, "--baseline-policy", "latest"), ("improve loop", "baseline-policy")
        ),
        # A pass whose reading the caller supplies: the arena and the observer stay off,
        # so the pass touches nothing beyond the supplied reading if it is not refused.
        "improve loop --once --fake-scalar": CliUnit(
            (*loop, "--once", "--fake-scalar", "0.90", "--no-arena", "--no-observe"),
            ("improve loop", "fake-scalar"),
        ),
    }


def call_lane(unit: McpUnit, declaration: Declaration | None) -> McpResult:
    """Call one unit through the ``improve`` lane, as a host would."""
    return McpClient().call("improve", unit.arguments, declaration)


def call_tool(tool: str, arguments: dict[str, Any], declaration: Declaration | None) -> McpResult:
    return McpClient().call(tool, arguments, declaration)


def run_command(
    arguments: tuple[str, ...], declaration: Declaration | None
) -> subprocess.CompletedProcess[str]:
    """Run one command in a child process, with the declaration as flags when given."""
    flags: list[str] = []
    if declaration is not None and declaration.kind is not None:
        flags += ["--principal-kind", declaration.kind]
    if declaration is not None and declaration.principal_id is not None:
        flags += ["--principal-id", declaration.principal_id]
    return run_cli(*arguments, *flags)


def error_of(result: McpResult) -> dict[str, Any]:
    """The error object of a failed call, or an empty one when the call did not fail."""
    if not result.is_error or not isinstance(result.payload, dict):
        return {}
    error = result.payload.get("error", {})
    return error if isinstance(error, dict) else {}


# ---------------------------------------------------------------------------
# What a call left behind
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VaultState:
    """Everything a call could change in a vault: its files (ignored ones too), refs, worktrees."""

    files: dict[str, str]
    refs: str
    worktrees: str


def vault_state(vault: Path) -> VaultState:
    return VaultState(
        files=_file_digests(vault, skip_git=True),
        refs=run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
        worktrees=run_git(vault, "worktree", "list", "--porcelain"),
    )


def home_state(home: Path) -> dict[str, str]:
    """Every file under the isolated home, where ``config.toml`` and any other setting lives."""
    return _file_digests(home, skip_git=False)


def _file_digests(root: Path, *, skip_git: bool) -> dict[str, str]:
    digests: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if skip_git and relative.parts[0] == ".git":
            continue
        if path.is_file():
            digests[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def dispatch_outcomes(sink_dir: Path) -> list[str]:
    """The outcome of every dispatch record the telemetry sink holds, in write order."""
    outcomes: list[str] = []
    for day_file in sorted(sink_dir.glob("dispatch-*.jsonl")):
        for line in day_file.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record.get("event") == "dispatch":
                outcomes.append(str(record.get("outcome")))
    return outcomes


def vault_lock_held(vault: Path) -> AbstractContextManager[None]:
    """Hold the vault's mutation lock from outside, as a concurrent operation would."""
    return vault_lock(vault)


# ---------------------------------------------------------------------------
# A loop pass started by a call
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PassRun:
    """The errors a started pass returned and the operations of the commits it made."""

    errors: tuple[Any, ...]
    operations: tuple[str, ...]


FIRST_BASELINE = "first baseline of the topic"
HIGH_WATER_MARK = "new high-water mark under best"


def pass_on_a_fresh_vault(
    vault_seed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    declaration: Declaration | None,
    situation: str,
) -> PassRun:
    """Seed a new default vault into ``situation``, then start one pass declaring ``declaration``.

    ``FIRST_BASELINE``: the topic has no baseline yet, so the pass freezes its first one.
    ``HIGH_WATER_MARK``: the owner froze a baseline below what the pass measures, under
    ``best``, so the pass raises it.
    """
    label = f"{declaration.kind if declaration else 'undeclared'}-{len(situation)}"
    vault = fresh_vault(vault_seed, tmp_path, label)
    configure_default_vault(monkeypatch, tmp_path, label, vault)
    if situation == HIGH_WATER_MARK:
        _set_best_policy_below_the_next_measurement()
    return run_loop_pass_started_over_mcp_as(vault, declaration)


def published_parameters() -> dict[str, set[str]]:
    """Each published MCP tool mapped to the names of the parameters it publishes."""
    from support.dispatch import build_full_server, list_tools

    return {
        tool.name: set(tool.inputSchema.get("properties", {}))
        for tool in list_tools(build_full_server())
    }


def _set_best_policy_below_the_next_measurement() -> None:
    """As the owner: freeze a baseline below what the next pass measures, under ``best``."""
    client = McpClient()
    loop = {"action": "loop", "topic": TOPIC}
    frozen = client.call("improve", {**loop, "loop_action": "set_baseline", "scalar": 0.5})
    assert not frozen.is_error, frozen.payload
    policy = client.call("improve", {**loop, "loop_action": "baseline_policy", "policy": "best"})
    assert not policy.is_error, policy.payload


def run_loop_pass_started_over_mcp_as(vault: Path, declaration: Declaration | None) -> PassRun:
    """Start one confirmed ``run_once`` pass declaring ``declaration`` on both phases."""
    before = every_commit(vault)
    started = {"action": "loop", "loop_action": "run_once", "topic": TOPIC}
    client = McpClient()
    with patch("knotica.mcp_server.tools_vault.harness_evaluate", _fake_evaluate(PASSING_SCALAR)):
        preview = client.call("improve", started, declaration)
        if preview.is_error:
            return PassRun((preview.payload,), ())
        nonce = _data(preview.payload)["confirm_nonce"]
        ran = client.call("improve", {**started, "confirm": nonce}, declaration)
    operations = sorted(
        dict(principal_trailers(vault, sha)).get("Knotica-Operation", "")
        for sha in commits_made_since(vault, before)
    )
    return PassRun((ran.payload,) if ran.is_error else (), tuple(operations))
