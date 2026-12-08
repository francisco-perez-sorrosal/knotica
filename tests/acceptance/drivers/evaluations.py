"""Run evaluations, loop passes and the status reads that report them, offline.

Bound to surfaces that already exist: the command line (run in-process, so the model
stand-in of ``drivers.scripted_models`` reaches the evaluation), the MCP server's
``wiki_status`` and ``improve`` lane, and the vault's files and git history as any
git user reads them. Every scenario runs against the isolated home and the
``vault_config`` fixture's vault, so no real vault or configuration is touched, and
every evaluation talks to the stand-in, so nothing bills.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.entry_points import TOPIC, Declaration, McpClient, _data
from drivers.scripted_models import ScriptedModels, models_replaced
from support.vault import run_git

TOPIC_FOLDER = f"{TOPIC}/.knotica"
METRICS_FILE = f"{TOPIC_FOLDER}/metrics.jsonl"
LOOP_STATE_FILE = f"{TOPIC_FOLDER}/loop-state.json"
EVAL_RUNS_FOLDER = f"{TOPIC_FOLDER}/eval-runs"


@dataclass(frozen=True)
class CliRun:
    """One command's exit status and what it printed."""

    exit_code: int
    stdout: str
    stderr: str

    def json(self) -> dict[str, Any]:
        """The one JSON object the command printed on standard output."""
        return dict(json.loads(self.stdout))


# ---------------------------------------------------------------------------
# A topic to evaluate
# ---------------------------------------------------------------------------


def golden_questions(count: int = 3) -> list[str]:
    """Distinct golden questions; each names its own index, so no two overlap as text."""
    return [
        f"What does the wiki say about workflow memory, case {index}?" for index in range(count)
    ]


def seed_golden_set(
    vault: Path, questions: Sequence[str], message: str = "seed a frozen golden set"
) -> str:
    """Commit a frozen held-out golden set for the topic, in the vault's documented layout."""
    datasets = vault / TOPIC_FOLDER / "datasets"
    datasets.mkdir(parents=True, exist_ok=True)
    golden_text = "".join(
        _golden_record(index, question) + "\n" for index, question in enumerate(questions)
    )
    (datasets / "golden.jsonl").write_text(golden_text, encoding="utf-8")
    manifest = {
        "sha256": hashlib.sha256(golden_text.encode("utf-8")).hexdigest(),
        "version": "2026-12-07",
        "source": "synthetic",
        "split": "held_out",
        "size": len(questions),
    }
    (datasets / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", message)
    return head(vault)


def _golden_record(index: int, question: str) -> str:
    """One held-out golden record, in the vault's ``golden.jsonl`` line format."""
    from knotica.core.records import QARecord

    return QARecord(
        id=f"golden-{index:04d}",
        topic=TOPIC,
        created="2026-12-07",
        query=question,
        pages_used=("agent-workflow-memory",),
        answer="Reusable task strategies persisted and reused across episodes.",
        citations=("wang2024awm",),
        verdict="good",
        corrected_answer=None,
        source="curate_example",
        model="test-worker-snapshot-00000000",
    ).to_json_line()


def commit_unrelated_change(vault: Path, name: str) -> str:
    """A commit on the default branch that touches no topic page, so a pass has something new."""
    (vault / f"{name}.txt").write_text(f"{name}\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", f"note {name}")
    return head(vault)


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


# ---------------------------------------------------------------------------
# The command line, in-process
# ---------------------------------------------------------------------------


def run_knotica(
    models: ScriptedModels, *args: str, declaration: Declaration | None = None
) -> CliRun:
    """Run ``knotica <args>`` in this process with the model stand-in in place."""
    from knotica.cli import main

    flags: list[str] = []
    if declaration is not None and declaration.kind is not None:
        flags += ["--principal-kind", declaration.kind]
    if declaration is not None and declaration.principal_id is not None:
        flags += ["--principal-id", declaration.principal_id]
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        models_replaced(models),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            exit_code = main([*args, *flags])
        except SystemExit as exited:
            exit_code = int(exited.code) if isinstance(exited.code, int) else 2
    return CliRun(int(exit_code or 0), stdout.getvalue(), stderr.getvalue())


def ordinary_eval(models: ScriptedModels, *extra: str) -> CliRun:
    """``improve eval`` once, as today, with its JSON."""
    return run_knotica(models, "improve", "eval", "--topic", TOPIC, "--json", *extra)


def eval_table(models: ScriptedModels) -> CliRun:
    """``improve eval`` once, printing its table."""
    return run_knotica(models, "improve", "eval", "--topic", TOPIC, "--no-color")


def repeat_run(
    models: ScriptedModels,
    repeats: int | str,
    *extra: str,
    confirm_usd: str | None = None,
    declaration: Declaration | None = None,
) -> CliRun:
    """``improve eval --repeats K`` with its JSON, confirmed when ``confirm_usd`` is given."""
    args = ["improve", "eval", "--topic", TOPIC, "--json", "--repeats", str(repeats), *extra]
    if confirm_usd is not None:
        args += ["--confirm-usd", confirm_usd]
    return run_knotica(models, *args, declaration=declaration)


def loop_pass(models: ScriptedModels, vault: Path, *flags: str) -> CliRun:
    """One loop pass started from the command line: observe the default branch, then exit."""
    return run_knotica(
        models, "improve", "loop", "--topic", TOPIC, "--vault", str(vault), "--once", *flags
    )


def improve_loop(
    models: ScriptedModels, vault: Path, *flags: str, declaration: Declaration | None = None
) -> CliRun:
    """``improve loop`` with a mode flag (no pass is run unless the mode is ``--once``)."""
    return run_knotica(
        models,
        "improve",
        "loop",
        "--topic",
        TOPIC,
        "--vault",
        str(vault),
        *flags,
        declaration=declaration,
    )


def command_text(run: CliRun) -> str:
    return f"exit {run.exit_code}\nstdout: {run.stdout}\nstderr: {run.stderr}"


def quoted(args: Sequence[str]) -> str:
    return shlex.join(args)


# ---------------------------------------------------------------------------
# Over MCP
# ---------------------------------------------------------------------------


def summary(topic: str | None = TOPIC) -> dict[str, Any]:
    """``wiki_status view=summary``, for one topic or (``None``) for the whole vault."""
    arguments: dict[str, Any] = {"view": "summary"}
    if topic is not None:
        arguments["topic"] = topic
    result = McpClient().call("wiki_status", arguments)
    assert not result.is_error, result.payload
    return _data(result.payload)


def metrics_read() -> dict[str, Any]:
    result = McpClient().call("improve", {"action": "metrics_read", "topic": TOPIC})
    assert not result.is_error, result.payload
    return _data(result.payload)


def loop_call(arguments: dict[str, Any], declaration: Declaration | None = None) -> Any:
    """One ``loop`` action through the ``improve`` lane."""
    return McpClient().call("improve", {"action": "loop", "topic": TOPIC, **arguments}, declaration)


def set_baseline_over_mcp(scalar: float) -> None:
    result = loop_call({"loop_action": "set_baseline", "scalar": scalar})
    assert not result.is_error, result.payload


# ---------------------------------------------------------------------------
# The vault, read from the outside
# ---------------------------------------------------------------------------


def file_at_head(vault: Path, path: str) -> str | None:
    """A file's content on the default branch, or ``None`` when it is not there."""
    listed = run_git(vault, "ls-tree", "--name-only", "HEAD", "--", path).strip()
    return run_git(vault, "show", f"HEAD:{path}") if listed else None


def metrics_lines(vault: Path) -> list[dict[str, Any]]:
    text = file_at_head(vault, METRICS_FILE) or ""
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def loop_state(vault: Path) -> dict[str, Any]:
    text = file_at_head(vault, LOOP_STATE_FILE)
    return dict(json.loads(text)) if text else {}


def tracked_tree(vault: Path, folder: str) -> str:
    """The object ids of everything tracked under ``folder`` on the default branch."""
    return run_git(vault, "ls-tree", "-r", "HEAD", "--", folder)


def files_changed_by(vault: Path, sha: str) -> list[str]:
    return run_git(vault, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha).split()


def default_branch_commits_since(vault: Path, sha: str) -> list[str]:
    """Commits on the default branch after ``sha``, oldest first."""
    return run_git(vault, "rev-list", "--reverse", f"{sha}..HEAD").split()
