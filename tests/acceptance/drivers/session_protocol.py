"""Reach the session protocol's three acts (``begin``, the claim, ``end``) and read their answers.

Scenarios speak the specification's words; this module turns them into calls and back.

Unbound until a driver-binding step connects it to the designed interface:

- where each act sits on the tool surface (its tool, lane or action) and on the command line
  (its command group and flags), and the names its arguments take there;
- how an answer of ``begin`` holds each of its eight bearings and its one recommendation;
- how an answer of the claim holds its handle, and an answer of ``end`` its entry, its commit,
  the claim's fate, the conditions of an unclean exit and their notes;
- where an answer of the claim names the claim's own copy, and the refused work it started from;
- how the surfaces spell the two outcomes, publish and keep open;
- the name of ``read_page``'s optional argument that takes a claim's handle;
- the injected clock, and a test policy granting only ``read``;
- the overview row's three numbers of work in flight;
- the plugin's two new commands.

Each unbound piece raises ``UnboundDriverError`` with the words of the assumption it stands
for. A claim's copy is found through git's worktree list, as an ingest session's is at the
base; a copy that is not a worktree leaves that to the binding step. Everything else here is bound: the MCP server and the command line are called as the
other drivers call them, with the test's own home and configuration, and a commit made by
hand on a claim goes through git alone.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers import UnboundDriverError
from drivers.entry_points import (
    McpClient,
    McpResult,
    _cli_declaration_arguments,
    _confirmed_run_once,
    _data,
    _fake_evaluate,
    _freeze_baseline_over_mcp,
    page_content,
)
from drivers.session_world import TOPIC, VAULT
from support.vault import run_git

MCP, CLI = "mcp", "cli"
DRY_RUN, APPLY = "dry-run", "apply"
PUBLISH, KEEP_OPEN = "publish", "keep open"
BEGIN, CLAIM, END = "begin", "claim", "end"

#: The eight bearings, in the specification's order.
BEARINGS = ("progress", "commits", "goals", "gaps", "hot", "budget", "health", "in_flight")
#: The checks of the health check whose act is a person's, by their place in the list.
PERSONS_CHECKS = frozenset({4, 9, 10, 11, 12})
#: The evaluation scalars the gate's stand-in answers (the baseline is frozen at 0.80).
NOT_WORSE, WORSE = 0.95, 0.40


@dataclass(frozen=True)
class Reply:
    """One act's answer on either surface: refused or not, its code, its words, its body."""

    refused: bool
    code: str | None
    message: str
    answer: dict[str, Any]
    text: str


# ---------------------------------------------------------------------------
# The three acts
# ---------------------------------------------------------------------------


def begin(
    *, topic: str = TOPIC, vault: str = VAULT, declaration: Any = None, surface: str = MCP
) -> Reply:
    return _act(BEGIN, {"topic": topic, "vault": vault}, declaration, surface)


def claim(
    item: str,
    *,
    mode: str = DRY_RUN,
    topic: str = TOPIC,
    vault: str = VAULT,
    declaration: Any = None,
    surface: str = MCP,
) -> Reply:
    arguments = {"topic": topic, "vault": vault, "work_item": item, "mode": mode}
    return _act(CLAIM, arguments, declaration, surface)


def end(
    *,
    title: str = "A session",
    body: str = "What the session did.\nNeeded beyond the bearings: none",
    work_item: str | None = None,
    outcome: str | None = None,
    mode: str = DRY_RUN,
    topic: str = TOPIC,
    vault: str = VAULT,
    declaration: Any = None,
    surface: str = MCP,
) -> Reply:
    """``outcome`` is ``PUBLISH``, ``KEEP_OPEN`` or ``None`` (not given)."""
    arguments: dict[str, Any] = {
        "topic": topic,
        "vault": vault,
        "entry_title": title,
        "entry_body": body,
        "mode": mode,
    }
    if work_item is not None:
        arguments["work_item"] = work_item
    if outcome is not None:
        arguments["outcome"] = outcome
    return _act(END, arguments, declaration, surface)


def _act(act: str, arguments: dict[str, Any], declaration: Any, surface: str) -> Reply:
    if surface == MCP:
        if "outcome" in arguments:
            arguments = {**arguments, "outcome": spelled(arguments["outcome"])}
        tool, request = _mcp_request(act, arguments)
        return _mcp_reply(McpClient().call(tool, request, declaration))
    if "outcome" in arguments:
        arguments = {**arguments, "outcome": spelled(arguments["outcome"])}
    argv = [*_cli_argv(act, arguments), "--json"]
    if declaration is not None:
        argv += _cli_declaration_arguments(declaration)
    return _cli_reply(_run(argv))


def _mcp_request(act: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The published tool and the request that carry ``act`` with these arguments."""
    raise UnboundDriverError(
        f"the act '{act}' is an action under a published tool that exists at the base; "
        "its tool, its action's name, and its arguments' names (topic, vault, mode, the entry's "
        "title and body, the work-item name and the outcome) are the design's"
    )


def _cli_argv(act: str, arguments: dict[str, Any]) -> list[str]:
    """The command line's words for ``act`` with these arguments, without ``--json``."""
    raise UnboundDriverError(
        f"the act '{act}' has a command-line form under a top-level command that exists at the "
        "base, taking the same arguments as its tool; its command and flags are the design's"
    )


def _mcp_reply(result: McpResult) -> Reply:
    payload = result.payload if isinstance(result.payload, dict) else {}
    text = json.dumps(result.payload, ensure_ascii=False, sort_keys=True)
    if result.is_error:
        error = payload.get("error", {}) if isinstance(payload.get("error"), dict) else {}
        return Reply(True, error.get("code"), str(error.get("message", "")), payload, text)
    return Reply(False, None, "", dict(_data(payload)), text)


def _cli_reply(run: subprocess.CompletedProcess[str]) -> Reply:
    text = run.stdout + run.stderr
    try:
        payload = json.loads(run.stdout) if run.stdout.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    if run.returncode != 0:
        error = payload.get("error", {}) if isinstance(payload.get("error"), dict) else {}
        message = str(error.get("message", "")) or run.stderr
        return Reply(True, error.get("code"), message, payload, text)
    return Reply(False, None, "", dict(_data(payload)) if payload else {}, text)


def _command(args: Sequence[str]) -> list[str]:
    console = Path(sys.executable).with_name("knotica")
    if console.exists():
        return [str(console), *args]
    return [
        sys.executable,
        "-c",
        "import sys; from knotica.cli import main; sys.exit(main())",
        *args,
    ]


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """``knotica <argv>`` in a child that inherits the test's home and configuration."""
    env = {**os.environ, "NO_COLOR": "1"}
    return subprocess.run(_command(argv), capture_output=True, text=True, env=env, timeout=180)


# ---------------------------------------------------------------------------
# Reading an answer of ``begin``
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CommitLine:
    sha: str
    at: str
    subject: str
    principal: tuple[str, str] | None  # (kind, id), or None when the commit names no principal


@dataclass(frozen=True)
class Commits:
    state: str  # "present" or "unreadable"
    items: list[CommitLine]
    reason: str | None = None


@dataclass(frozen=True)
class GoalLine:
    goal_id: str
    rank: int
    question: str
    checks_run: int
    last_verdict: str | None
    last_at: str | None


@dataclass(frozen=True)
class Goals:
    state: str  # absent | none_approved | counted | unreadable
    passing: int | None
    total: int | None
    failing: int | None
    items: list[GoalLine]
    words: str  # every word the bearing says, for what it tells the caller to do
    reason: str | None = None


@dataclass(frozen=True)
class GapLine:
    gap_id: str
    origin: str
    question: str
    detected_at: str


@dataclass(frozen=True)
class Gaps:
    open_by_origin: dict[str, int]  # measured, reported, retracted
    open_total: int
    answered_in_vault: int
    items: list[GapLine]


@dataclass(frozen=True)
class Budget:
    state: str  # "not tracked"
    words: str
    ceilings: dict[str, float]  # "tokens" and "usd"
    labels: dict[str, str]  # each ceiling's label, by the same keys


@dataclass(frozen=True)
class Check:
    ok: bool
    count: int | None
    cleared_by: str  # "anyone" or "person"
    fix: str


@dataclass(frozen=True)
class FlightLine:
    work_item: str
    branch: str
    commits: int | None = None  # an open claim's count of commits
    first_principal: tuple[str, str] | None = None  # (kind, id) of its first commit
    newest_at: str | None = None


@dataclass(frozen=True)
class Flight:
    open_claims: list[FlightLine]
    published: list[FlightLine]
    refused: list[FlightLine]
    totals: dict[str, int] = field(default_factory=dict)  # "open", "published", "refused"


@dataclass(frozen=True)
class Recommendation:
    kind: str  # "claim", "check", "goal", "gap" or "nothing"
    work_item: str | None
    check: int | None  # the check's place in the health check's list, for kind "check"
    reason: str
    judged_for: str  # the principal kind it was judged for


def bearings_answered(reply: Reply) -> set[str]:
    """Which of ``BEARINGS`` the answer holds as a field of its own."""
    raise UnboundDriverError(
        "an answer of begin holds each of its eight bearings as a field: the progress tail, "
        "the recent commits, the failing goals, the open gaps, the hot layer, the budget, the "
        "quick health check and the work in flight; their names are the design's"
    )


def progress_tail(reply: Reply) -> dict[str, Any]:
    raise UnboundDriverError("begin's progress tail is a field holding progress.read's answer")


def hot_bearing(reply: Reply) -> dict[str, Any]:
    raise UnboundDriverError("begin's hot layer is a field holding hot.read's answer")


def recent_commits(reply: Reply) -> Commits:
    raise UnboundDriverError(
        "begin's recent commits list each commit's id, time, subject and principal"
    )


def failing_goals(reply: Reply) -> Goals:
    raise UnboundDriverError(
        "begin's failing goals give the goals state, its counts and the listed failing goals"
    )


def open_gaps(reply: Reply) -> Gaps:
    raise UnboundDriverError("begin's open gaps count by origin and list gaps in a fixed order")


def budget(reply: Reply) -> Budget:
    raise UnboundDriverError(
        "begin's budget is a stated state, not tracked, giving one evaluation run's ceilings"
    )


def health(reply: Reply) -> list[Check]:
    raise UnboundDriverError(
        "begin's quick health check lists its twelve checks in the specification's order"
    )


def in_flight(reply: Reply) -> Flight:
    raise UnboundDriverError(
        "begin's work in flight lists open claims, published work and refused work"
    )


def recommendation(reply: Reply) -> Recommendation:
    raise UnboundDriverError(
        "begin's one recommendation names its kind, its work item or check, a line of reason "
        "and the principal kind it was judged for"
    )


# ---------------------------------------------------------------------------
# Reading an answer of the claim and of ``end``
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Note:
    files: list[str]
    fix: str


@dataclass(frozen=True)
class Ended:
    entry: dict[str, Any] | None  # the entry appended, or the one a dry run would append
    commit: str | None
    claim: str | None  # "published", "removed", "kept open", or None
    published_branch: str | None
    conditions: dict[int, str]  # in a dry run: each condition of the unclean exit, with its fix
    notes: list[Note]


def spelled(outcome: str) -> str:
    """How the surfaces spell ``PUBLISH`` or ``KEEP_OPEN``: the value ``end`` takes and the
    words its refusals and the plugin's end command use."""
    raise UnboundDriverError(
        f"the outcome '{outcome}' has one spelling on the surfaces; it is the design's"
    )


def copy_named(reply: Reply) -> Path:
    """Where an answer of the claim says the claim's own copy lies."""
    raise UnboundDriverError("an answer of the claim names where the claim's own copy lies")


def started_from(reply: Reply) -> str | None:
    """The branch of the refused work an answer of the claim says it started from, or None
    when it says it started from no refused work."""
    raise UnboundDriverError(
        "an answer of the claim names the refused work it started from, or says none"
    )


def handle(reply: Reply) -> str:
    raise UnboundDriverError("an answer of the claim holds its handle, the claim's branch name")


def ended(reply: Reply) -> Ended:
    raise UnboundDriverError(
        "an answer of end holds the entry, the commit, what became of the claim (with a "
        "published branch's new name), the conditions of an unclean exit and its notes"
    )


def unclean_conditions(reply: Reply) -> dict[int, str]:
    """The conditions an unclean exit's refusal names, by their number, each with its fix."""
    raise UnboundDriverError(
        "a refusal of an unclean exit names each condition that holds, with its fix"
    )


def claim_copy(vault: Path, branch: str) -> Path:
    """The claim's own copy of the vault: the worktree of the vault checked out on ``branch``.

    Every open claim has one. A copy that is not a worktree of the vault (a clone, say) leaves
    this to the binding step, which reads it from where the claim's answer names it."""
    listing = run_git(vault, "worktree", "list", "--porcelain").split("\n\n")
    for block in listing:
        lines = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        if lines.get("branch") == f"refs/heads/{branch}":
            return Path(lines["worktree"])
    raise UnboundDriverError(
        f"the claim's copy is a worktree of the vault on its branch; none is on {branch}"
    )


def flight_counts(row: dict[str, Any]) -> tuple[int, int, int]:
    """An overview topic row's open claims, published work and refused work."""
    raise UnboundDriverError(
        "the overview's topic row answers three numbers: open claims, published work "
        "awaiting the gate and refused work awaiting rework; their fields are the design's"
    )


def clock_at(instant: str) -> Any:
    """A context in which the acts read ``instant`` (ISO 8601, UTC) as the time now."""
    raise UnboundDriverError(
        "the acts read the time through a clock a test can inject; no time library is added"
    )


def policy_granting_only_read() -> Any:
    """A context in which the access decision uses a test policy granting every kind only
    ``read``."""
    raise UnboundDriverError(
        "the access decision can be given a test policy that grants every principal kind only "
        "the read class, for the length of one call"
    )


def plugin_commands() -> tuple[Path, Path]:
    """The plugin's command that starts a session and the one that ends it."""
    raise UnboundDriverError(
        "the plugin gains two commands under commands/: one starting a session through "
        "begin, one ending it through end; their file names are the design's"
    )


# ---------------------------------------------------------------------------
# Claims, published and refused work, built through the acts
# ---------------------------------------------------------------------------


def claimed(item: str, declaration: Any = None) -> str:
    """Claim ``item`` with apply; its handle."""
    reply = claim(item, mode=APPLY, declaration=declaration)
    assert not reply.refused, reply.text
    return handle(reply)


def commit_on_claim(
    vault: Path,
    branch: str,
    relative: str,
    *,
    at: str,
    trailers: Sequence[tuple[str, str]] = (),
    content: bytes | None = None,
) -> str:
    """A commit by hand in the claim's own copy, dated ``at``; the copy is left clean."""
    body = content if content is not None else f"{relative} at {at}\n".encode()
    message = f"by hand: {relative}" + (
        "\n\n" + "\n".join(f"{k}: {v}" for k, v in trailers) if trailers else ""
    )
    copy = claim_copy(vault, branch)
    (copy / relative).parent.mkdir(parents=True, exist_ok=True)
    (copy / relative).write_bytes(body)
    _git(copy, "add", "--", relative)
    _git(copy, "commit", "-q", "-m", message, dated=at)
    return _git(copy, "rev-parse", "HEAD").strip()


def _commit_on_branch(
    vault: Path, branch: str, relative: str, body: bytes, message: str, at: str
) -> str:
    parent = _git(vault, "rev-parse", f"refs/heads/{branch}").strip()
    blob = _git(vault, "hash-object", "-w", "--stdin", given=body).strip()
    with tempfile.TemporaryDirectory() as scratch:
        index = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        _git(vault, "read-tree", parent, extra=index)
        _git(
            vault, "update-index", "--add", "--cacheinfo", f"100644,{blob},{relative}", extra=index
        )
        tree = _git(vault, "write-tree", extra=index).strip()
    made = _git(vault, "commit-tree", tree, "-p", parent, "-m", message, dated=at).strip()
    _git(vault, "update-ref", f"refs/heads/{branch}", made, parent)
    return made


def _git(
    repo: Path,
    *args: str,
    given: bytes | None = None,
    dated: str | None = None,
    extra: dict[str, str] | None = None,
) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    env |= {"GIT_AUTHOR_NAME": "a person", "GIT_AUTHOR_EMAIL": "person@knotica.invalid"}
    env |= {"GIT_COMMITTER_NAME": "a person", "GIT_COMMITTER_EMAIL": "person@knotica.invalid"}
    if dated is not None:
        env |= {"GIT_AUTHOR_DATE": dated, "GIT_COMMITTER_DATE": dated}
    env |= extra or {}
    done = subprocess.run(
        ["git", "-C", str(repo), *args], input=given, capture_output=True, env=env, check=False
    )
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    return done.stdout.decode()


def write_on(branch: str, page: str, declaration: Any = None) -> McpResult:
    """``write_page`` of one page of the topic with ``candidate`` naming ``branch``."""
    arguments = {
        "topic": TOPIC,
        "page": page,
        "content": page_content(TOPIC, page),
        "summary": f"write {page}",
        "candidate": branch,
        "vault": VAULT,
    }
    return McpClient().call("write_page", arguments, declaration)


def read_page(page: str, handle: str | None = None) -> McpResult:
    """``read_page`` of one page of the topic; given ``handle``, read where that handle names."""
    arguments: dict[str, Any] = {"topic": TOPIC, "page": page, "vault": VAULT}
    if handle is not None:
        arguments[_read_page_handle_argument()] = handle
    return McpClient().call("read_page", arguments)


def _read_page_handle_argument() -> str:
    raise UnboundDriverError("read_page gains one optional argument, a claim's handle")


def store_on(branch: str, citation_key: str) -> McpResult:
    """``store_source`` of one source of the topic with ``candidate`` naming ``branch`` ("" for
    none)."""
    arguments = {
        "topic": TOPIC,
        "citation_key": citation_key,
        "title": f"Source {citation_key}",
        "content": f"The full text of {citation_key}.\n",
        "source_url": f"https://example.org/{citation_key}",
        "candidate": branch,
        "vault": VAULT,
    }
    return McpClient().call("store_source", arguments)


def ingest_session(vault: Path) -> str:
    """An open ingest session of the topic, through the existing acts; its handle."""
    from drivers.entry_points import _open_source_ingest, _seed_approved_suggestion

    return _open_source_ingest(_seed_approved_suggestion(vault))


def published(
    vault: Path, item: str, *, commits: int = 1, at: str = "2026-11-20T10:00:00+00:00"
) -> str:
    """Claim ``item``, commit ``commits`` pages on it by hand, end it with publish; the
    published branch's name."""
    branch = claimed(item)
    for n in range(1, commits + 1):
        commit_on_claim(vault, branch, f"{TOPIC}/{item.replace('/', '-')}-{n}.md", at=at)
    reply = end(work_item=item, outcome=PUBLISH, mode=APPLY)
    assert not reply.refused, reply.text
    result = ended(reply)
    assert result.claim == "published" and result.published_branch, result
    return result.published_branch


def frozen_baseline() -> None:
    """The topic's baseline frozen at 0.80 by a person, through the existing loop action."""
    _freeze_baseline_over_mcp()


def gate_pass(scalar: float) -> list[str | None]:
    """One person's loop pass (``loop action=run_once``, confirmed) whose every evaluation is
    the deterministic stand-in answering ``scalar``; the refs it was asked to evaluate."""
    asked: list[str | None] = []
    stand_in = _fake_evaluate(scalar)

    def _recorded(topic: str, source_root: Path, ref: str | None) -> Any:
        asked.append(ref)
        return stand_in(topic, source_root, ref)

    with ExitStack() as stack:
        for seam in (
            "knotica.core.loop.harness_evaluate",
            "knotica.mcp_server.tools_vault.harness_evaluate",
        ):
            stack.enter_context(patch(seam, _recorded))
        _confirmed_run_once()
    return asked


def refused_work(vault: Path, item: str) -> str:
    """Published work the gate refused: its kept branch's name, as begin lists it."""
    published(vault, item)
    frozen_baseline()
    gate_pass(WORSE)
    (kept,) = [line for line in in_flight(begin()).refused if line.work_item == item]
    return kept.branch  # how kept work is named is the design's; begin's listing gives it


# ---------------------------------------------------------------------------
# Two processes, and the lean installation
# ---------------------------------------------------------------------------


def claims_from_two_processes(item: str) -> list[Reply]:
    """Two claims of ``item`` with apply, from two command-line processes started together."""
    argv = [*_cli_argv(CLAIM, {"topic": TOPIC, "vault": VAULT, "work_item": item, "mode": APPLY})]
    env = {**os.environ, "NO_COLOR": "1"}
    children = [
        subprocess.Popen(
            _command([*argv, "--json"]),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for _ in range(2)
    ]
    replies = []
    for child in children:
        out, err = child.communicate(timeout=180)
        replies.append(
            _cli_reply(subprocess.CompletedProcess(child.args, child.returncode, out, err))
        )
    return replies


HEAVY_PACKAGES = ("anthropic", "dspy", "litellm")

_LEAN_CHILD = """
import importlib.abc, json, sys
heavy = set(json.loads(sys.argv[1]))
class _Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in heavy:
            raise ImportError(f"{name} is not installed on the lean installation")
        return None
sys.meta_path.insert(0, _Refuse())
from knotica.cli import main
code = main(sys.argv[2:])
loaded = sorted(heavy & {n.split('.')[0] for n in sys.modules})
print("\\nLOADED " + json.dumps(loaded), file=sys.stderr)
sys.exit(code)
"""


def begin_on_the_lean_installation() -> tuple[Reply, list[str]]:
    """``begin`` on the command line in a child where no package of the ``evals`` extra can
    be imported; its reply and the heavy packages it loaded."""
    argv = [*_cli_argv(BEGIN, {"topic": TOPIC, "vault": VAULT}), "--json"]
    env = {**os.environ, "NO_COLOR": "1"}
    done = subprocess.run(
        [sys.executable, "-c", _LEAN_CHILD, json.dumps(HEAVY_PACKAGES), *argv],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    marker = done.stderr.rsplit("LOADED ", 1)
    loaded = json.loads(marker[1].splitlines()[0]) if len(marker) == 2 else ["unknown"]
    stderr = marker[0]
    return _cli_reply(
        subprocess.CompletedProcess(done.args, done.returncode, done.stdout, stderr)
    ), loaded


def default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
