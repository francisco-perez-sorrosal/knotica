"""Reach knotica through its entry points: the MCP server, the command line, the
dashboard, and a loop pass.

Bound today: mutating calls over MCP and commands on the command line, each with
or without a declared principal, the dashboard's page write, and every status and
inbox surface. Unbound until a binding step: how a loop pass or a gate verdict is
run without a billed model call.

Every call runs against the isolated home and config the scenario's fixtures set
up (``vault_config``/``isolated_home``), so neither the owner's real vaults nor
the real ``config.toml`` is ever read or written.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers import UnboundDriverError
from support.dispatch import build_full_server, call_tool, list_tools, payload_of

TOPIC = "agentic-systems"


@dataclass(frozen=True)
class Declaration:
    """A principal a request declares; ``None`` means the field is not declared."""

    kind: str | None
    principal_id: str | None = None
    surface: str | None = None


@dataclass(frozen=True)
class McpResult:
    is_error: bool
    payload: Any


@dataclass(frozen=True)
class SurfaceOutput:
    """What a status or inbox surface returned: its exit status and its body."""

    exit_code: int
    body: Any


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------


class McpClient:
    """One MCP server instance, called once per request, as a host would."""

    def __init__(self) -> None:
        self._server = build_full_server()

    def call(
        self, tool: str, arguments: dict[str, Any], declaration: Declaration | None = None
    ) -> McpResult:
        if declaration is not None:
            arguments = {**arguments, **_mcp_declaration_arguments(declaration)}
        result = call_tool(self._server, tool, arguments)
        return McpResult(bool(getattr(result, "isError", False)), payload_of(result))

    def write_page(
        self, topic: str, page: str, summary: str, declaration: Declaration | None = None
    ) -> McpResult:
        arguments = {
            "topic": topic,
            "page": page,
            "content": page_content(topic, page),
            "summary": summary,
        }
        return self.call("write_page", arguments, declaration)

    def store_source(
        self, topic: str, citation_key: str, declaration: Declaration | None = None
    ) -> McpResult:
        arguments = {
            "topic": topic,
            "citation_key": citation_key,
            "title": f"Source {citation_key}",
            "content": f"The full text of {citation_key}.\n",
            "source_url": f"https://example.org/{citation_key}",
        }
        return self.call("store_source", arguments, declaration)

    def create_topic(self, topic: str, declaration: Declaration | None = None) -> McpResult:
        return self.call("learn", {"action": "create_topic", "topic": topic}, declaration)

    def curate_example(self, topic: str, query: str) -> McpResult:
        arguments = {"topic": topic, "query": query, "answer": "An answer.", "verdict": "good"}
        return self.call("curate_example", arguments)

    def declaration_descriptions(self) -> dict[str, list[str]]:
        """Each published tool that takes a declaration, mapped to the descriptions of it."""
        descriptions: dict[str, list[str]] = {}
        for tool in list_tools(self._server):
            properties = tool.inputSchema.get("properties", {})
            texts = [
                properties[name].get("description", "")
                for name in DECLARATION_PARAMETERS
                if name in properties
            ]
            if texts:
                descriptions[tool.name] = texts
        return descriptions


DECLARATION_PARAMETERS = ("principal_kind", "principal_id", "principal_surface")


def _mcp_declaration_arguments(declaration: Declaration) -> dict[str, Any]:
    """A declaration as tool arguments: an undeclared field stays out, an empty one is sent."""
    arguments: dict[str, Any] = {}
    if declaration.kind is not None:
        arguments["principal_kind"] = declaration.kind
    if declaration.principal_id is not None:
        arguments["principal_id"] = declaration.principal_id
    if declaration.surface is not None:
        arguments["principal_surface"] = declaration.surface
    return arguments


def page_content(topic: str, page: str) -> str:
    """A page whose frontmatter satisfies the vault constitution."""
    title = page.replace("-", " ").title()
    return (
        "---\n"
        "type: concept\n"
        f"topic: {topic}\n"
        "created: 2026-07-03\n"
        "updated: 2026-07-03\n"
        "confidence: high\n"
        "sources: [yao2022react]\n"
        "status: active\n"
        "tags: [acceptance]\n"
        "---\n\n"
        f"# {title}\n\nA page written by an acceptance scenario.\n"
    )


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def run_cli(*args: str, path: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run ``knotica <args>`` in a child process that inherits the isolated home."""
    env = {**os.environ, "NO_COLOR": "1"}
    if path is not None:
        env["PATH"] = path
    console = Path(sys.executable).with_name("knotica")
    command = (
        [str(console), *args]
        if console.exists()
        else [sys.executable, "-c", "import sys; from knotica.cli import main; sys.exit(main())"]
        + list(args)
    )
    return subprocess.run(command, capture_output=True, text=True, env=env, timeout=180)


def freeze_baseline_from_cli(
    vault: Path, scalar: str, declaration: Declaration | None = None
) -> subprocess.CompletedProcess[str]:
    """Re-baseline the topic from the command line: a human decision that commits."""
    args = ["improve", "loop", "--topic", TOPIC, "--vault", str(vault), "--set-baseline", scalar]
    if declaration is not None:
        args += _cli_declaration_arguments(declaration)
    return run_cli(*args)


def _cli_declaration_arguments(declaration: Declaration) -> list[str]:
    """A declaration as flags: an undeclared field adds none, an empty id is a separate empty argument."""
    flags: list[str] = []
    if declaration.kind is not None:
        flags += ["--principal-kind", declaration.kind]
    if declaration.principal_id is not None:
        flags += ["--principal-id", declaration.principal_id]
    return flags


def set_baseline_policy_from_cli(vault: Path, policy: str) -> subprocess.CompletedProcess[str]:
    """Change the topic's baseline policy from the command line: a human decision."""
    return run_cli(
        "improve", "loop", "--topic", TOPIC, "--vault", str(vault), "--baseline-policy", policy
    )


DECLARATION_FLAGS = ("--principal-kind", "--principal-id")


def cli_declaration_help(command: tuple[str, ...]) -> list[str]:
    """The help text of each declaration flag of a mutating command, wrapped lines joined."""
    help_output = run_cli(*command, "--help").stdout
    entries: list[list[str]] = []
    for line in help_output.splitlines():
        if re.match(r"^  -", line):
            invocation, _, inline_help = line.strip().partition("  ")
            entries.append([invocation, inline_help.strip()])
        elif entries and entries[-1] and line.startswith("   "):
            entries[-1].append(line.strip())
        else:
            entries.append([])
    return [
        " ".join(part for part in entry[1:] if part)
        for entry in entries
        if entry and entry[0].startswith(DECLARATION_FLAGS)
    ]


def init_vault_from_cli(vault: Path, hermetic_path: Path) -> subprocess.CompletedProcess[str]:
    """Scaffold a new vault with ``knotica init``, every optional external tool inert."""
    return run_cli("init", "--yes", "--no-input", "--vault", str(vault), path=str(hermetic_path))


# ---------------------------------------------------------------------------
# Dashboard and loop
# ---------------------------------------------------------------------------


def write_page_from_dashboard(vault: Path, topic: str, page: str, summary: str) -> None:
    """Write a page as the dashboard's tool client does: an MCP call declaring only its surface.

    The write lands in the configured default vault, which the scenario's fixtures
    make ``vault``.
    """
    McpClient().write_page(topic, page, summary, Declaration(None, surface="dashboard"))


def run_scheduled_loop_pass(vault: Path) -> None:
    raise UnboundDriverError(
        "unbound: a way to run one loop pass on its own schedule, as the background "
        "service or a watch run does, that makes at least one commit in the vault "
        f"without a billed model call, is not designed yet (vault {vault})"
    )


def run_loop_pass_started_over_mcp(vault: Path) -> None:
    raise UnboundDriverError(
        "unbound: a way to start one loop pass with a single undeclared MCP call, "
        "making at least one commit in the vault without a billed model call, is not "
        f"designed yet (vault {vault})"
    )


def drive_candidate_through_gate(vault: Path, verdict: str) -> str:
    raise UnboundDriverError(
        "unbound: a way to start a run with an undeclared MCP request that brings one "
        "candidate to the gate and returns the commit the gate's verdict makes (a kept "
        "candidate merged into the default branch, or the record of a rejected one), "
        f"without a billed model call, is not designed yet (wanted verdict {verdict!r})"
    )


# ---------------------------------------------------------------------------
# Status and inbox surfaces
# ---------------------------------------------------------------------------

STATUS_JSON = "knotica status --json"
STATUS_TABLE = "knotica status"
STATUS_NUDGE = "knotica status --nudge"
HOME = "knotica home"
WIKI_STATUS_SUMMARY = "wiki_status view=summary"
WIKI_STATUS_ATTENTION = "wiki_status view=attention"


def read_surface(surface: str) -> SurfaceOutput:
    """Gather a status or inbox surface for the configured default vault."""
    if surface == WIKI_STATUS_SUMMARY:
        return _wiki_status("summary")
    if surface == WIKI_STATUS_ATTENTION:
        return _wiki_status("attention")
    completed = run_cli(*surface.split()[1:])
    return SurfaceOutput(completed.returncode, _json_or_text(surface, completed.stdout))


def _wiki_status(view: str) -> SurfaceOutput:
    result = McpClient().call("wiki_status", {"view": view})
    return SurfaceOutput(1 if result.is_error else 0, result.payload)


def _json_or_text(surface: str, stdout: str) -> Any:
    return json.loads(stdout) if surface == STATUS_JSON else stdout
