"""Reach the session protocol's three acts (``begin``, the claim, ``end``) and read their answers.

Scenarios speak the specification's words; this module turns them into calls and back.

Every act is called as the other drivers call their units: on the tool surface, through the
``improve`` lane's ``session`` action, and on the command line, through ``improve session``
(``begin``) and its ``claim`` and ``end`` commands, with the test's own home and configuration.
A reply that is the lane's refusal of an action it does not publish is not an answer of the act
and fails the scenario saying so, so that a scenario expecting a refusal is not met by it. How an
answer is read lives in ``drivers.session_answers``, whose names this module re-exports.

Also here: the injected clock (the tool surface's seam, and the same two seams replaced in a
command-line child), a test policy granting only ``read``, the spelling of the two outcomes, the
plugin's two commands, a claim's copy found through git's worktree list, and the worlds built
through the acts: a claim, a commit made by hand on it, published and refused work.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, get_args
from unittest.mock import patch

from drivers.entry_points import (
    BASELINE_SCALAR,
    McpClient,
    McpResult,
    _cli_declaration_arguments,
    _confirmed_run_once,
    _data,
    _fake_evaluate,
    _freeze_baseline_over_mcp,
    page_content,
)
from drivers.session_answers import (
    BEARINGS as BEARINGS,
    PERSONS_CHECKS as PERSONS_CHECKS,
    Reply as Reply,
    answer_naming_no_surface as answer_naming_no_surface,
    bearings_answered as bearings_answered,
    budget as budget,
    EVALUATION_FAILED as EVALUATION_FAILED,
    REFUSED_BY_THE_GATE as REFUSED_BY_THE_GATE,
    copy_named as copy_named,
    ended as ended,
    failing_goals as failing_goals,
    flight_counts as flight_counts,
    handle as handle,
    health as health,
    hot_bearing as hot_bearing,
    in_flight as in_flight,
    open_gaps as open_gaps,
    progress_tail as progress_tail,
    recent_commits as recent_commits,
    recommendation as recommendation,
    refusal as refusal,
    refusal_causes as refusal_causes,
    started_from as started_from,
    unclean_conditions as unclean_conditions,
)
from drivers.session_world import TOPIC, VAULT
from support.vault import run_git

MCP, CLI = "mcp", "cli"
DRY_RUN, APPLY = "dry-run", "apply"
PUBLISH, KEEP_OPEN = "publish", "keep open"
BEGIN, CLAIM, END = "begin", "claim", "end"

#: What the stand-in reads for the work a pass judges (the baseline, frozen at 0.80, is what
#: the default branch reads).
NOT_WORSE, WORSE = 0.95, 0.40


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
        return _published(act, _mcp_reply(McpClient().call(tool, request, declaration)))
    if "outcome" in arguments:
        arguments = {**arguments, "outcome": spelled(arguments["outcome"])}
    argv = [*_cli_argv(act, arguments), "--json"]
    if declaration is not None:
        argv += _cli_declaration_arguments(declaration)
    return _cli_reply(_published_on_the_command_line(act, _run(argv)))


def _mcp_request(act: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The published tool and the request that carry ``act`` with these arguments: the
    ``improve`` lane's ``session`` action, whose own argument ``session_action`` names the act.
    Every argument keeps its name but the outcome, which the tool takes as ``claim_outcome``."""
    request: dict[str, Any] = {"action": "session", "session_action": act}
    for name, value in arguments.items():
        request["claim_outcome" if name == "outcome" else name] = value
    return "improve", request


#: The command-line flag each argument of an act is typed with.
_FLAGS = {
    "topic": "--topic",
    "vault": "--vault",
    "work_item": "--work-item",
    "entry_title": "--entry-title",
    "entry_body": "--entry-body",
    "outcome": "--claim-outcome",
}


def _cli_argv(act: str, arguments: dict[str, Any]) -> list[str]:
    """The command line's words for ``act`` with these arguments, without ``--json``:
    ``begin`` is the group ``improve session`` itself, the claim and ``end`` its two commands;
    a dry run is what no ``--apply`` asks for."""
    argv = ["improve", "session", *([] if act == BEGIN else [act])]
    for name, value in arguments.items():
        if name == "mode":
            argv += ["--apply"] if value == APPLY else []
        else:
            argv += [_FLAGS[name], value]
    return argv


def _published(act: str, reply: Reply) -> Reply:
    """``reply``, unless it is the lane's refusal of an action it does not publish. That is no
    answer of the act: a scenario that expects a refusal must not be met by it."""
    if reply.code == "INVALID_ARGUMENT" and "action must be one of" in reply.message:
        if "got 'session'" in reply.message:
            raise AssertionError(
                f"the improve lane does not publish the act '{act}': {reply.message}"
            )
    return reply


def _published_on_the_command_line(
    act: str, run: subprocess.CompletedProcess[str]
) -> subprocess.CompletedProcess[str]:
    """``run``, unless the parser refused the command itself: there is no such command yet."""
    missing = [name for name in ("session", act) if f"invalid choice: '{name}'" in run.stderr]
    if run.returncode == 2 and missing:
        raise AssertionError(f"the command line has no command for the act '{act}': {run.stderr}")
    return run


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


_CLOCKED_CHILD = """
import sys
from datetime import datetime
now = datetime.fromisoformat(sys.argv[1])
import knotica.cli.session_layer as command_line
import knotica.mcp_server.tools_dispatch_session as handlers
command_line._clock = handlers._clock = lambda: now
from knotica.cli import main
sys.exit(main(sys.argv[2:]))
"""

#: The instant the acts read as the time now (ISO 8601, UTC) inside ``clock_at``, or None.
_CLOCK: ContextVar[str | None] = ContextVar("session_protocol_clock", default=None)


def _command(args: Sequence[str]) -> list[str]:
    instant = _CLOCK.get()
    if instant is not None:  # a child cannot be patched from here: it patches its own clocks
        return [sys.executable, "-c", _CLOCKED_CHILD, instant, *args]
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
# The outcomes, the claim's copy, the overview row, the clock, the policy and the commands
# ---------------------------------------------------------------------------


_SPELLING = {PUBLISH: "publish", KEEP_OPEN: "keep_open"}


def spelled(outcome: str) -> str:
    """How the surfaces spell ``PUBLISH`` or ``KEEP_OPEN``: the value ``end`` takes and the
    words its refusals and the plugin's end command use."""
    return _SPELLING[outcome]


def claim_copy(vault: Path, branch: str) -> Path:
    """The claim's own copy of the vault: the worktree of the vault checked out on ``branch``.

    Every open claim has one, and it is a worktree of the vault: the claim's answer names where
    it lies (``copy_named``), and git's own list is where a test finds it."""
    listing = run_git(vault, "worktree", "list", "--porcelain").split("\n\n")
    for block in listing:
        lines = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        if lines.get("branch") == f"refs/heads/{branch}":
            return Path(lines["worktree"])
    raise AssertionError(
        f"no worktree of the vault is on {branch}: the claim has no copy of its own"
    )


@contextmanager
def clock_at(instant: str) -> Iterator[None]:
    """A context in which the acts read ``instant`` (ISO 8601, UTC) as the time now.

    The tool surface runs in this process and reads the time through the session layer's seam,
    ``tools_dispatch_session._clock``; a command-line child is started with that seam and the
    command line's own (``cli.session_layer._clock``) both replaced."""
    now = datetime.fromisoformat(instant)
    token = _CLOCK.set(instant)
    try:
        with patch("knotica.mcp_server.tools_dispatch_session._clock", lambda: now):
            yield
    finally:
        _CLOCK.reset(token)


@contextmanager
def policy_granting_only_read() -> Iterator[None]:
    """A context in which the tool surface's access decision uses a test policy granting every
    kind of principal only ``read``, as a test hands one to the server builder. The command
    line runs in a child and takes none."""
    from knotica.core.access import Policy
    from knotica.core.principal import PrincipalKind
    from knotica.mcp_server import server as server_module

    only_read = Policy({kind: frozenset({"read"}) for kind in get_args(PrincipalKind)})
    build = server_module.build_server

    def _build_with_only_read(policy: Policy = only_read) -> Any:
        return build(policy)

    with patch.object(server_module, "build_server", _build_with_only_read):
        yield


def plugin_commands() -> tuple[Path, Path]:
    """The plugin's command that starts a session and the one that ends it."""
    commands = Path(__file__).resolve().parents[3] / "commands"
    return commands / "begin.md", commands / "end.md"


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
    return "candidate"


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


def _stand_in(scalar: float) -> Callable[[str, Path, str | None], Any]:
    """The deterministic evaluation of one pass; no model is called.

    The vault's checked-out commit (what the pass's observe step reads) holds the frozen
    baseline; every other commit (the work the gate judges) reads ``scalar``. Every reading is
    taken under the instrument a baseline frozen now records, the build's own, so the gate
    compares the work's reading with the baseline and the observe step sees no new instrument.
    """
    from knotica.core.gate_inputs import current_harness_version

    instrument = current_harness_version()
    work, default = _fake_evaluate(scalar), _fake_evaluate(BASELINE_SCALAR)

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> Any:
        checked_out = run_git(source_root, "rev-parse", "HEAD").strip()
        evaluated = run_git(source_root, "rev-parse", ref or "HEAD").strip()
        outcome = (default if evaluated == checked_out else work)(topic, source_root, ref)
        return outcome if instrument is None else replace(outcome, harness_version=instrument)

    return _evaluate


def gate_pass(scalar: float) -> list[str | None]:
    """One person's loop pass (``loop action=run_once``, confirmed) whose evaluations are the
    deterministic stand-in, the work it judges reading ``scalar``; the refs it was asked to
    evaluate."""
    asked: list[str | None] = []
    stand_in = _stand_in(scalar)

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


def gate_pass_failing_on(vault: Path, commit: str) -> list[str]:
    """One person's loop pass whose evaluation raises when asked about ``commit`` and answers
    as the stand-in otherwise, work reading not worse; the commits it was asked to evaluate,
    resolved.

    ``_confirmed_run_once`` asserts that the pass answered a result, not an error."""
    asked: list[str] = []
    stand_in = _stand_in(NOT_WORSE)

    def _failing(topic: str, source_root: Path, ref: str | None) -> Any:
        resolved = run_git(vault, "rev-parse", ref or "HEAD").strip()
        asked.append(resolved)
        if resolved == commit:
            raise RuntimeError("the evaluation of the published work failed")
        return stand_in(topic, source_root, ref)

    with ExitStack() as stack:
        for seam in (
            "knotica.core.loop.harness_evaluate",
            "knotica.mcp_server.tools_vault.harness_evaluate",
        ):
            stack.enter_context(patch(seam, _failing))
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


#: A child that builds the full server, says it is ready, waits for the word to go, then makes
#: one call of the tool surface and prints the result as one JSON line.
_TOOL_CHILD = """
import json, sys
sys.path.insert(0, sys.argv[1])
from support.dispatch import build_full_server, call_tool, payload_of
server = build_full_server()
print("ready", flush=True)
sys.stdin.readline()
result = call_tool(server, sys.argv[2], json.loads(sys.argv[3]))
print(json.dumps({"is_error": bool(getattr(result, "isError", False)),
                  "payload": payload_of(result)}))
"""


def claims_from_two_processes(item: str) -> list[Reply]:
    """Two claims of ``item`` with apply, each made through the tool surface by its own process,
    the two released at the same moment once both are ready.

    Each child inherits this process's environment, which is the test's own home and
    configuration (the fixtures set them), so it reaches the test's vault and no other."""
    arguments = {"topic": TOPIC, "vault": VAULT, "work_item": item, "mode": APPLY}
    tool, request = _mcp_request(CLAIM, arguments)
    tests = str(Path(__file__).resolve().parents[2])
    command = [sys.executable, "-c", _TOOL_CHILD, tests, tool, json.dumps(request)]
    env = {**os.environ, "NO_COLOR": "1"}
    with ExitStack() as stack:
        errors = [stack.enter_context(tempfile.TemporaryFile("w+")) for _ in range(2)]
        children = [
            subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=error,
                text=True,
                env=env,
            )
            for error in errors
        ]
        for child, error in zip(children, errors, strict=True):
            assert child.stdout is not None and child.stdout.readline().strip() == "ready", (
                _child_errors(error)
            )
        for child in children:  # the word to go, to both, before either is waited on
            assert child.stdin is not None
            child.stdin.write("go\n")
            child.stdin.flush()
        return [_tool_child_reply(c, e) for c, e in zip(children, errors, strict=True)]


def _tool_child_reply(child: subprocess.Popen[str], error: Any) -> Reply:
    out, _ = child.communicate(timeout=180)
    assert child.returncode == 0 and out.strip(), _child_errors(error)
    result = json.loads(out.strip().splitlines()[-1])
    return _published(CLAIM, _mcp_reply(McpResult(result["is_error"], result["payload"])))


def _child_errors(error: Any) -> str:
    error.seek(0)
    return f"the child process failed: {error.read()}"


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
    done = _published_on_the_command_line(BEGIN, done)
    marker = done.stderr.rsplit("LOADED ", 1)
    loaded = json.loads(marker[1].splitlines()[0]) if len(marker) == 2 else ["unknown"]
    stderr = marker[0]
    return _cli_reply(
        subprocess.CompletedProcess(done.args, done.returncode, done.stdout, stderr)
    ), loaded


def default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
