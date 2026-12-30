"""Bring candidates to the gate on the floors' vault, and see what the gate did with them.

Bound at the base: work is claimed, committed on the claim's copy and published through the
session's three acts; a source candidate is opened, written and submitted through the existing
units; a pass is a person's loop run. Every evaluation is the deterministic stand-in of
``drivers.session_protocol``, which calls no model, bills nothing and counts what it is asked.
What the gate records and answers about the floors is read by ``drivers.floors_shown``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from importlib import import_module
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers.entry_points import (
    McpClient,
    McpResult,
    _data,
    _open_source_ingest,
    _seed_approved_suggestion,
)
from drivers.evaluations import EVAL_RUNS_FOLDER, METRICS_FILE, CliRun, run_knotica
from drivers.floors_world import Edit, head, plant
from drivers.scripted_models import ScriptedModels
from drivers.session_protocol import (
    APPLY,
    PUBLISH,
    _stand_in,
    claim_copy,
    claimed,
    end,
    ended,
)
from drivers.session_world import TOPIC, VAULT
from support.dispatch import build_verb_server, call_tool, payload_of
from support.vault import run_git

#: Every module that binds the evaluation by name. Each is imported before it is replaced, so
#: that none is first imported while a stand-in is in place and keeps it afterwards.
_BINDS_THE_EVALUATION = (
    "knotica.core.loop",
    "knotica.core.loop_factory",
    "knotica.cli.loop",
    "knotica.mcp_server.tools_vault",
    "knotica.mcp_server.tools_source_ingest",
)


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """A candidate that waits for the gate: its branch, its newest commit and all of them."""

    branch: str
    tip: str
    commits: tuple[str, ...]
    named: str  # the work item, or the suggestion's id


def _candidate(vault: Path, branch: str, named: str) -> Candidate:
    commits = tuple(run_git(vault, "rev-list", f"HEAD..{branch}").split())
    return Candidate(branch, run_git(vault, "rev-parse", branch).strip(), commits, named)


def work_candidate(vault: Path, item: str, *edits: Edit) -> Candidate:
    """Claim ``item``, commit each edit on the claim's copy, and end it with publish."""
    branch = claimed(item)
    copy = claim_copy(vault, branch)
    for number, edit in enumerate(edits, start=1):
        plant(copy, edit, f"work {number} of {item}")
    reply = end(work_item=item, outcome=PUBLISH, mode=APPLY)
    assert not reply.refused, reply.text
    published = ended(reply).published_branch
    assert published is not None, reply.text
    return _candidate(vault, published, item)


def opened_source(vault: Path) -> str:
    """One approved suggestion with its ingest session open; the suggestion's id."""
    suggestion = _seed_approved_suggestion(vault)
    _open_source_ingest(suggestion)
    return suggestion


def source_session(vault: Path) -> str:
    """The branch of the topic's one open ingest session, private until it is submitted."""
    (branch,) = kept_under(vault, "loop/wip/")
    return branch


def source_candidate(vault: Path, *edits: Edit) -> Candidate:
    """An open ingest session whose copy holds each edit as one commit, not submitted yet."""
    suggestion = opened_source(vault)
    branch = source_session(vault)
    copy = claim_copy(vault, branch)
    for number, edit in enumerate(edits, start=1):
        plant(copy, edit, f"ingest {number}")
    return _candidate(vault, branch, suggestion)


def candidate_of_the_third_kind(
    vault: Path, edit: Edit, name: str = "a-prompt-change"
) -> Candidate:
    """A candidate whose name is neither published work's nor a source's."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    branch = f"loop/c/{TOPIC}/{name}"
    run_git(vault, "checkout", "-q", "-b", branch)
    plant(vault, edit, "a prompt candidate")
    run_git(vault, "checkout", "-q", default)
    return _candidate(vault, branch, name)


# ---------------------------------------------------------------------------
# Passes and submissions, over the stand-in evaluation
# ---------------------------------------------------------------------------


@dataclass
class Asked:
    """What the stand-in evaluation was asked: each commit, and where the default branch was."""

    commits: list[str] = field(default_factory=list)
    default_tip_then: dict[str, str] = field(default_factory=dict)
    generations: list[int] = field(default_factory=list)  # filled when it leaves its files

    def times(self, commit: str) -> int:
        return self.commits.count(commit)


@contextmanager
def evaluations(
    vault: Path,
    scalar: float,
    *,
    failing_on: str | None = None,
    meanwhile: Callable[[], object] | None = None,
    leaves_files: bool = False,
) -> Iterator[Asked]:
    """While active, every evaluation is the stand-in: a candidate reads ``scalar`` and the
    default branch the frozen baseline; asked about ``failing_on``, it raises.

    ``meanwhile`` is what happens to the vault during the first evaluation of a candidate. With
    ``leaves_files`` each evaluation commits, on its own clone, the files a real one writes."""
    asked = Asked()
    answer = _stand_in(scalar)
    still_to_happen = [meanwhile] if meanwhile is not None else []

    def evaluate(topic: str, source_root: Path, ref: str | None, **_options: Any) -> Any:
        commit = run_git(source_root, "rev-parse", ref or "HEAD").strip()
        asked.commits.append(commit)
        asked.default_tip_then.setdefault(commit, head(vault))
        if commit == failing_on:
            raise RuntimeError("the evaluation of the candidate failed")
        of_a_candidate = commit != head(vault)
        outcome = answer(topic, source_root, ref)
        if leaves_files:
            asked.generations.append(_leave_the_evaluations_files(outcome.clone_root))
            outcome = replace(outcome, generation=asked.generations[-1])
        if of_a_candidate and still_to_happen:
            _by_someone_else(still_to_happen.pop())
        return outcome

    modules = [import_module(name) for name in _BINDS_THE_EVALUATION]
    with ExitStack() as stack:
        for module in modules:
            stack.enter_context(patch.object(module, "harness_evaluate", evaluate))
        stack.enter_context(patch("knotica.evals.llm.AnthropicClient", lambda: object()))
        stack.enter_context(
            patch("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {})
        )
        yield asked


def _by_someone_else(act: Callable[[], object]) -> None:
    """Run ``act`` to its end in a thread of its own, as another process would: a tool call starts
    an event loop, and the pass that evaluates may already run inside one."""
    with ThreadPoolExecutor(max_workers=1) as another:
        another.submit(act).result()


def _leave_the_evaluations_files(clone: Path) -> int:
    """One commit of a line of the metrics file and a manifest of its own folder, numbered as
    the documented layout numbers them: one more than the newest line; that number."""
    metrics = clone / METRICS_FILE
    lines = metrics.read_text(encoding="utf-8").splitlines() if metrics.is_file() else []
    generation = 1 + max((json.loads(line)["generation"] for line in lines), default=-1)
    judged = head(clone)
    manifest = clone / EVAL_RUNS_FOLDER / f"gen-{generation}" / "manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"corpus_ref": f"git:{judged}"}) + "\n", encoding="utf-8")
    line = json.dumps({"generation": generation, "corpus_ref": f"git:{judged}"})
    metrics.write_text("\n".join([*lines, line]) + "\n", encoding="utf-8")
    run_git(clone, "add", "-A", "-f", "--", METRICS_FILE, EVAL_RUNS_FOLDER)
    run_git(clone, "commit", "-q", "-m", f"an evaluation, generation {generation}")
    return generation


def loop_run_answered() -> McpResult:
    """One person's loop run (``loop action=run_once``, confirmed), whatever it answers."""
    client = McpClient()
    request = {"action": "loop", "loop_action": "run_once", "topic": TOPIC}
    preview = client.call("improve", request)
    assert not preview.is_error, preview.payload
    return client.call("improve", {**request, "confirm": _data(preview.payload)["confirm_nonce"]})


def loop_run() -> dict[str, Any]:
    """One person's loop run, which must answer a result; the pass's answer."""
    ran = loop_run_answered()
    assert not ran.is_error, f"the pass answered an error, not a result: {ran.payload}"
    return dict(_data(ran.payload))


def gate_only_run(vault: Path, *flags: str) -> CliRun:
    """One person's loop run from the command line that gates a candidate and observes nothing,
    so it neither needs a frozen baseline nor freezes one. A candidate that failed the gate
    ends it with a status above zero, as at the base."""
    args = ["improve", "loop", "--topic", TOPIC, "--vault", str(vault), "--once", "--no-observe"]
    return run_knotica(ScriptedModels({}), *args, *flags)


def submit(suggestion: str) -> dict[str, Any]:
    """``source_ingest_submit`` with apply, by a person; its answer."""
    return _fill("source_ingest_submit", suggestion_id=suggestion, mode="apply")


def reopen(suggestion: str) -> dict[str, Any]:
    """``source_ingest_open`` of a suggestion whose candidate was refused; its answer."""
    return _fill("source_ingest_open", suggestion_id=suggestion)


def suggestion_as_read(suggestion: str) -> dict[str, Any]:
    """The suggestion's entry as ``suggestions_read`` answers it, a merged source's included.

    The view ``all`` leaves out the suggestions that ended, so those are asked for by name.
    """
    listed = [
        one
        for status in ("all", "ingested")
        for one in _fill("suggestions_read", status=status)["suggestions"]
    ]
    (found,) = [one for one in listed if one["suggestion_id"] == suggestion]
    return dict(found)


def _fill(verb: str, **arguments: Any) -> dict[str, Any]:
    result = call_tool(build_verb_server(), verb, {"topic": TOPIC, "vault": VAULT, **arguments})
    assert not getattr(result, "isError", False), payload_of(result)
    return dict(_data(payload_of(result)))


# ---------------------------------------------------------------------------
# What is left in git
# ---------------------------------------------------------------------------


def kept_under(vault: Path, prefix: str) -> dict[str, str]:
    """Each branch under ``prefix`` with its newest commit."""
    listed = run_git(
        vault, "for-each-ref", "--format=%(refname:short) %(objectname)", f"refs/heads/{prefix}"
    )
    return dict(line.split(" ", 1) for line in listed.splitlines())


def is_merged(vault: Path, commit: str) -> bool:
    return commit in run_git(vault, "rev-list", "HEAD").split()


def merge_that_brought(vault: Path, commit: str) -> str:
    """The merge commit of the default branch's own line whose second parent is ``commit``."""
    for line in run_git(vault, "rev-list", "--first-parent", "--parents", "HEAD").splitlines():
        sha, *parents = line.split()
        if commit in parents[1:]:
            return sha
    raise AssertionError(f"no merge on the default branch's own line brought in {commit}")


def arena_state(vault: Path) -> bytes | None:
    from knotica.core.arena import arena_state_path

    path = vault / arena_state_path(TOPIC)
    return path.read_bytes() if path.is_file() else None


def in_another_checkout(vault: Path, act: Callable[[], Any]) -> Any:
    """``act`` while the vault's checkout is on another branch, then back on the default."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-B", "elsewhere")
    try:
        return act()
    finally:
        run_git(vault, "checkout", "-q", default)
