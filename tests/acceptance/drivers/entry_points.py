"""Reach knotica through its entry points: the MCP server, the command line, the
dashboard, and a loop pass.

Mutating calls over MCP and commands on the command line, each with or without a
declared principal, the dashboard's page write, one hermetic loop pass (on the
service daemon's schedule, or started by a confirmed ``loop action=run_once``),
one candidate brought to a gate verdict, and every status and inbox surface.

The loop and gate drivers substitute the evaluation with a deterministic stand-in
over a real clone, so no run makes a billed model call.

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
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

from support.dispatch import (
    build_full_server,
    build_verb_server,
    call_tool,
    list_tools,
    payload_of,
)
from support.vault import run_git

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


def init_vault_from_cli(
    vault: Path, hermetic_path: Path, declaration: Declaration | None = None
) -> subprocess.CompletedProcess[str]:
    """Scaffold a new vault with ``knotica init``, every optional external tool inert."""
    args = ["init", "--yes", "--no-input", "--vault", str(vault)]
    if declaration is not None:
        args += _cli_declaration_arguments(declaration)
    return run_cli(*args, path=str(hermetic_path))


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
    """Run one pass of the background service's supervised loop, then return.

    ``supervise`` is the daemon's own entry point: one cycle runs one watch tick per
    watched topic (observe the default branch, then gate at most one candidate),
    which is what the service does on its schedule. The evaluation is a stand-in.
    """
    from knotica.service.manager import supervise

    with patch("knotica.core.loop.harness_evaluate", _fake_evaluate(PASSING_SCALAR)):
        supervise(max_cycles=1)


def run_loop_pass_started_over_mcp(vault: Path) -> None:
    """Start one loop pass with an undeclared ``loop action=run_once`` call, confirm it, return.

    The call is two-phase: the first request mints a confirmation nonce and spends
    nothing, the second carries it and runs the pass. The evaluation is a stand-in.
    """
    with patch("knotica.mcp_server.tools_vault.harness_evaluate", _fake_evaluate(PASSING_SCALAR)):
        _confirmed_run_once()


def drive_candidate_through_gate(vault: Path, verdict: str) -> str:
    """Bring one ingested gap-fill source to the gate through MCP; return its verdict's commit.

    The run is started by an undeclared ``source_ingest_submit`` request, which gates the
    candidate synchronously. ``verdict`` is ``kept`` (the candidate is merged into the
    default branch; the merge commit is returned) or ``rejected`` (the candidate is
    quarantined; the commit that records the refusal is returned). The evaluation is a
    stand-in whose scalar sits above or below the frozen baseline.
    """
    scalar = PASSING_SCALAR if verdict == "kept" else REGRESSING_SCALAR
    suggestion_id = _seed_approved_suggestion(vault)
    handle = _open_source_ingest(suggestion_id)
    _write_ingest_candidate(handle)
    _freeze_baseline_over_mcp()
    with (
        patch("knotica.mcp_server.tools_source_ingest.harness_evaluate", _fake_evaluate(scalar)),
        patch("knotica.evals.llm.AnthropicClient", lambda: object()),
        patch("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {}),
    ):
        result = call_tool(
            build_verb_server(),
            "source_ingest_submit",
            {"topic": TOPIC, "suggestion_id": suggestion_id, "mode": "apply"},
        )
    assert not getattr(result, "isError", False), payload_of(result)
    if verdict == "kept":
        return _git_stdout(vault, "rev-list", "--merges", "-1", "HEAD")
    return _git_stdout(vault, "log", "-1", "--format=%H", "--", _suggestions_file())


PASSING_SCALAR = 0.95
REGRESSING_SCALAR = 0.40
BASELINE_SCALAR = 0.80


def _confirmed_run_once() -> None:
    client = McpClient()
    started = {"action": "loop", "loop_action": "run_once", "topic": TOPIC}
    preview = client.call("improve", started)
    nonce = _data(preview.payload)["confirm_nonce"]
    ran = client.call("improve", {**started, "confirm": nonce})
    assert not ran.is_error, ran.payload


def _freeze_baseline_over_mcp() -> None:
    frozen = McpClient().call(
        "improve",
        {
            "action": "loop",
            "loop_action": "set_baseline",
            "topic": TOPIC,
            "scalar": BASELINE_SCALAR,
        },
    )
    assert not frozen.is_error, frozen.payload


def _data(payload: Any) -> dict[str, Any]:
    return payload["data"] if "data" in payload else payload


def _git_stdout(vault: Path, *args: str) -> str:
    return run_git(vault, *args).strip()


def _suggestions_file() -> str:
    from knotica.core.gapfill import suggestions_path

    return suggestions_path(TOPIC)


def _seed_approved_suggestion(vault: Path) -> str:
    """Land one suggested source for a gap on the default branch, and approve it over MCP."""
    from knotica.core import gapfill
    from knotica.core.records import GapEvidence, GapRecord
    from knotica.discovery.records import SourceCandidate

    gap = GapRecord(
        gap_id="gap-acceptance",
        topic=TOPIC,
        qa_id="golden-acceptance",
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-07-18T23:01:00Z",
        scalar_at_detection=0.9493,
        baseline_scalar=0.96,
        question="What is the retrieval augmentation story for the acceptance gap?",
        reference_pages=("agent-workflow-memory",),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=-0.5,
            qa_accuracy_delta=-0.5,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=4,
        ),
        manifest_ref="agentic-systems/.knotica/eval-runs/gen-5/manifest.json",
    )
    source = SourceCandidate(
        url="https://arxiv.org/abs/2409.07429",
        title="Agent Workflow Memory",
        snippet="We propose inducing reusable workflows from past experience...",
        source_provider="fake",
        doi="10.48550/arXiv.2409.07429",
        citation_count=12,
    )
    records = gapfill.build_suggestion_records(
        gap, [source], proposer_version=1, clock=lambda: "2026-07-19T00:00:00Z"
    )
    queue = vault / _suggestions_file()
    queue.parent.mkdir(parents=True, exist_ok=True)
    queue.write_text(
        "\n".join(record.to_json_line() for record in records) + "\n", encoding="utf-8"
    )
    run_git(vault, "add", _suggestions_file())
    run_git(vault, "commit", "-m", "seed one suggested source")
    suggestion_id = records[0].suggestion_id
    approved = call_tool(
        build_verb_server(),
        "suggestions_review",
        {"topic": TOPIC, "suggestion_id": suggestion_id, "action": "approve", "mode": "apply"},
    )
    assert not getattr(approved, "isError", False), payload_of(approved)
    return suggestion_id


def _open_source_ingest(suggestion_id: str) -> str:
    opened = call_tool(
        build_verb_server(),
        "source_ingest_open",
        {"topic": TOPIC, "suggestion_id": suggestion_id},
    )
    assert not getattr(opened, "isError", False), payload_of(opened)
    return str(_data(payload_of(opened))["candidate"])


def _write_ingest_candidate(handle: str) -> None:
    """Write the source and one page that cites it onto the ingest's own candidate context."""
    server = build_verb_server()
    citation_key = "yao2022react"
    stored = call_tool(
        server,
        "store_source",
        {
            "topic": TOPIC,
            "citation_key": citation_key,
            "title": "Agent Workflow Memory",
            "content": "The full text of the source.\n",
            "source_url": "https://arxiv.org/abs/2409.07429",
            "candidate": handle,
        },
    )
    assert not getattr(stored, "isError", False), payload_of(stored)
    written = call_tool(
        server,
        "write_page",
        {
            "topic": TOPIC,
            "page": "agent-workflow-memory",
            "content": page_content(TOPIC, "agent-workflow-memory"),
            "summary": "ingest agent workflow memory",
            "candidate": handle,
        },
    )
    assert not getattr(written, "isError", False), payload_of(written)


def _fake_evaluate(scalar: float) -> Callable[..., Any]:
    """A deterministic evaluation over a real clone: the scalar is fixed, no model is called."""
    from knotica.core.loop import wrap_harness_result
    from knotica.core.records import MetricsComponents, MetricsRecord
    from knotica.core.vcs import VaultVcs
    from knotica.evals.harness import EvalRunResult

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> Any:
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="knotica-acc-")), ref)
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-07-17T00:00:00Z",
            generation=1,
            harness_version="acceptance-fake",
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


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
