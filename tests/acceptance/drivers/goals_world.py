"""Reach a topic's goals, its hot layer and its progress journal, and stand in for the model
a goal check asks.

Bound to the names the specification fixes: the ``improve`` lane's verbs ``goals``, ``hot``
and ``progress``, each with its own action argument (``goals_action``, ``hot_action``,
``progress_action``), every call naming ``topic`` and ``vault`` explicitly; and the commands
``knotica improve goals``, ``goals check``, ``hot``, ``hot write`` and ``progress``, run as a
child with the test's own home and configuration. Until the verbs exist, the lane refuses
every call as an unknown action, and the refusal names what is missing.

A check answers through the path ``query`` answers through, so its model is the client that
path builds. While ``model_replaced`` is active every binding of the real client in
knotica's loaded modules builds the stand-in the scenario passes (a ``FakeLLMClient``, or one
of the failing clients below), a credential placeholder stands in for the real one, and no
connection to a network address can be opened.

The scratch vault is the template vault the fixtures build (topic ``agentic-systems``, one
stored source ``wang2024awm``), configured as the default vault under the name ``main``.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from drivers.control_center import knotica_from_cli
from drivers.entry_points import Declaration, McpClient, McpResult, _data
from drivers.evaluations import CliRun
from drivers.scripted_models import _credential_placeholder, _network_refused, _patched_clients
from support.vault import run_git

TOPIC = "agentic-systems"
VAULT = "main"
STORED_SOURCE = "wang2024awm"

GOALS_RECORD = f"{TOPIC}/.knotica/goals.json"
CHARTER_RECORD = f"{TOPIC}/.knotica/charter.json"
HOT_LAYER = f"{TOPIC}/.knotica/HOT.md"
PROGRESS_JOURNAL = f"{TOPIC}/.knotica/progress.md"

GOAL_ID = re.compile(r"^g-\d{3,}$")

AN_AGENT = Declaration("agent", "night-run")
A_GATE = Declaration("gate", "some-gate")
A_POLICY = Declaration("policy", "some-policy")
A_PERSON = Declaration("human", "the-owner")

# ---------------------------------------------------------------------------
# The lane's three verbs over MCP
# ---------------------------------------------------------------------------


def call(
    verb: str, action: str, declaration: Declaration | None = None, **arguments: Any
) -> McpResult:
    """``improve action=<verb> <verb>_action=<action>`` with ``topic`` and ``vault`` explicit."""
    request = {"action": verb, f"{verb}_action": action, "topic": TOPIC, "vault": VAULT}
    request.update(arguments)
    return McpClient().call("improve", request, declaration)


def answer(result: McpResult) -> dict[str, Any]:
    """The answer of a call that must succeed."""
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


def refusal(result: McpResult) -> dict[str, Any]:
    """The error a refused call answered, or an empty mapping when it was not refused."""
    if not result.is_error or not isinstance(result.payload, dict):
        return {}
    error = result.payload.get("error", {})
    return error if isinstance(error, dict) else {}


def store_sources(*keys: str) -> None:
    """Store each source in the topic through ``store_source``, as a person's ingest does."""
    client = McpClient()
    for key in keys:
        stored = client.store_source(TOPIC, key)
        assert not stored.is_error, stored.payload


# ---------------------------------------------------------------------------
# Drafting and approving
# ---------------------------------------------------------------------------


def a_charter(**overrides: Any) -> dict[str, Any]:
    charter: dict[str, Any] = {
        "summary": "What agents keep between sessions, and how they find it again.",
        "covers": ["workflow memory", "retrieval of past sessions"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }
    charter.update(overrides)
    return charter


def a_goal(
    number: int, must_cite: Sequence[str] = (STORED_SOURCE,), **overrides: Any
) -> dict[str, Any]:
    """A new goal (no ``id``) whose question and sibling are distinct one-line texts."""
    goal: dict[str, Any] = {
        "question": f"What does the stored source say about workflow item {number}?",
        "must_cite": list(must_cite),
        "sibling": f"Which method does workflow item {number} rely on, per its source?",
    }
    goal.update(overrides)
    return goal


def kept(goal_id: str, drafted: dict[str, Any]) -> dict[str, Any]:
    """An existing goal kept as drafted: its ``id`` and its texts unchanged."""
    return {"id": goal_id, **{key: drafted[key] for key in ("question", "must_cite", "sibling")}}


def charter_call(
    mode: str,
    *,
    goal_list: Sequence[dict[str, Any]] | None = None,
    charter: dict[str, Any] | None = None,
    retire: Sequence[str] | None = None,
    declaration: Declaration | None = None,
) -> McpResult:
    arguments: dict[str, Any] = {"mode": mode}
    if charter is not None:
        arguments["charter"] = charter
    if goal_list is not None:
        arguments["goal_list"] = list(goal_list)
    if retire is not None:
        arguments["retire"] = list(retire)
    return call("goals", "charter", declaration, **arguments)


def approve(
    goal_list: Sequence[dict[str, Any]],
    *,
    charter: dict[str, Any] | None = None,
    retire: Sequence[str] = (),
    declaration: Declaration | None = None,
) -> dict[str, Any]:
    """Apply a charter and goal list that must commit; the first approval needs a charter."""
    applied = answer(
        charter_call(
            "apply", goal_list=goal_list, charter=charter, retire=retire, declaration=declaration
        )
    )
    assert applied.get("committed") is True, applied
    return applied


def first_approval(count: int) -> dict[str, dict[str, Any]]:
    """Approve ``count`` new goals with a charter; each minted id mapped to its draft."""
    drafts = [a_goal(number) for number in range(1, count + 1)]
    approve(drafts, charter=a_charter())
    items = read_goals()["items"]
    return {item["id"]: draft for item, draft in zip(items, drafts, strict=True)}


def problem_kinds(answered: dict[str, Any]) -> list[str]:
    return [problem["kind"] for problem in answered["problems"]]


def goal_number(drafted_id: str) -> str:
    """The ``g-NNN`` a dry-run shows for a goal, however it marks a goal not yet minted."""
    found = re.search(r"g-\d{3,}", drafted_id)
    assert found is not None, drafted_id
    return found.group(0)


# ---------------------------------------------------------------------------
# Reading and checking
# ---------------------------------------------------------------------------


def read_goals(**arguments: Any) -> dict[str, Any]:
    arguments.setdefault("limit", 50)
    return answer(call("goals", "read", **arguments))


def items_by_id(read: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in read["items"]}


def preview(goal_id: str, declaration: Declaration | None = None) -> McpResult:
    return call("goals", "check", declaration, goal_id=goal_id)


def confirm(goal_id: str, nonce: str, declaration: Declaration | None = None) -> McpResult:
    return call("goals", "check", declaration, goal_id=goal_id, confirm=nonce)


def check(goal_id: str, declaration: Declaration | None = None) -> dict[str, Any]:
    """Preview a check, then confirm it with the preview's nonce; the confirmed answer."""
    previewed = answer(preview(goal_id, declaration))
    return answer(confirm(goal_id, previewed["confirm_nonce"], declaration))


# ---------------------------------------------------------------------------
# The model a check asks
# ---------------------------------------------------------------------------


def completion(text: str, citations: Sequence[str], output_tokens: int = 60) -> Any:
    """What the answer path's model returns: an answer, the keys it cites, the usage it reports.

    A large ``output_tokens`` makes a request cost far more than any preview estimated.
    """
    from knotica.evals.llm import Completion, TokenUsage

    body = json.dumps({"answer": text, "citations": list(citations)})
    return Completion(text=body, usage=TokenUsage(input_tokens=120, output_tokens=output_tokens))


def citing(*keys: str) -> Any:
    return completion(f"An answer that cites {', '.join(keys) or 'nothing'}.", keys)


@dataclass
class FailingModel:
    """A client that must never be used: every request raises, and is counted."""

    requests: int = 0

    def complete(self, **_request: Any) -> Any:
        self.requests += 1
        raise AssertionError("a model request was made where none may be")


@dataclass
class FailsAt:
    """Answers through ``inner`` until the ``at``-th request (1-based), which raises ``error``."""

    inner: Any
    at: int
    error: BaseException = field(default_factory=lambda: RuntimeError("the request failed"))
    requests: int = 0

    def complete(self, **request: Any) -> Any:
        self.requests += 1
        if self.requests == self.at:
            raise self.error
        return self.inner.complete(**request)


@dataclass
class CompetesWhileAsked:
    """Answers through ``inner``; at its first request, before answering, lets another caller
    run ``compete`` (a call through the production route) to its end, then answers.

    The competing call runs on its own thread, as another caller's would: it needs nothing of
    the call in flight, and a check that made it wait (holding the vault's lock while its model
    answers) shows here as ``failure`` after ``timeout_s``, never as a hang. ``competed`` holds
    what ``compete`` returned.
    """

    inner: Any
    compete: Callable[[], Any]
    timeout_s: float = 120.0
    competed: Any = None
    failure: str | None = None
    started: bool = False

    def complete(self, **request: Any) -> Any:
        if not self.started:
            self.started = True
            self._let_the_other_caller_run()
        return self.inner.complete(**request)

    def _let_the_other_caller_run(self) -> None:
        def _run() -> None:
            try:
                self.competed = self.compete()
            except BaseException as error:  # reported by the scenario, not swallowed
                self.failure = f"the competing call raised {error!r}"

        other = threading.Thread(target=_run, name="competing-caller", daemon=True)
        other.start()
        other.join(self.timeout_s)
        if other.is_alive():
            self.failure = "the competing call could not finish while the check's model answered"


@contextmanager
def model_replaced(client: Any) -> Iterator[Any]:
    """Every model client knotica builds while active is ``client``; no network is reachable."""
    import sys

    import knotica.core.query_engine  # noqa: F401  the answer path's binding
    import knotica.mcp_server.server  # noqa: F401  every tool module the server loads
    from knotica.evals import llm

    real_client = llm.AnthropicClient
    targets = [
        name
        for name, module in list(sys.modules.items())
        if name.startswith("knotica") and getattr(module, "AnthropicClient", None) is real_client
    ]
    with _patched_clients(targets, client), _credential_placeholder(), _network_refused():  # type: ignore[arg-type]
        yield client


def asked_questions(fake: Any) -> list[str]:
    """The text of each request a ``FakeLLMClient`` received, system prompt and messages."""
    return [
        "\n".join([call.system, *(str(getattr(m, "content", m)) for m in call.messages)])
        for call in fake.calls
    ]


# ---------------------------------------------------------------------------
# The vault from outside
# ---------------------------------------------------------------------------


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()


def commits_after(vault: Path, before: str) -> list[str]:
    """Commits on the default branch after ``before``, oldest first."""
    return run_git(vault, "rev-list", "--reverse", f"{before}..HEAD").split()


def trailers(vault: Path, sha: str) -> dict[str, str]:
    """The commit's Knotica trailers as a mapping."""
    from drivers.vault_history import principal_trailers

    return dict(principal_trailers(vault, sha))


def changed_paths(vault: Path, sha: str) -> set[str]:
    listed = run_git(vault, "show", "--no-renames", "--name-only", "--format=", sha)
    return {line for line in listed.splitlines() if line}


def stored_bytes(vault: Path, relative: str) -> bytes | None:
    path = vault / relative
    return path.read_bytes() if path.is_file() else None


def commit_file_by_hand(vault: Path, relative: str, content: bytes) -> str:
    """A person's own commit of ``content`` at ``relative``, outside knotica."""
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    run_git(vault, "add", "--", relative)
    run_git(vault, "commit", "-q", "-m", f"by hand: {relative}")
    return head(vault)


def goal_entries(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The goals of a stored goals record: the one list of objects each holding a ``g-NNN`` id.

    The record's layout is the design's; this reads it by the one thing the specification
    fixes about a goal, its ``id``, so a scenario never names the list's key.
    """
    lists = [
        value
        for value in record.values()
        if isinstance(value, list)
        and value
        and all(isinstance(g, dict) and GOAL_ID.match(str(g.get("id", ""))) for g in value)
    ]
    assert len(lists) == 1, f"expected one list of goals in the record, found {len(lists)}"
    return lists[0]


def edit_goals_record_by_hand(vault: Path, edit: Any) -> None:
    """Load the stored goals record, let ``edit`` change the parsed object, commit it by hand."""
    record = json.loads((vault / GOALS_RECORD).read_text(encoding="utf-8"))
    edit(record)
    commit_file_by_hand(vault, GOALS_RECORD, json.dumps(record, indent=2).encode("utf-8"))


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def improve_cli(*args: str) -> CliRun:
    """``knotica improve <args>`` in a child with the test's home and configuration."""
    return knotica_from_cli("improve", *args)


def improve_in_process(*args: str) -> CliRun:
    """``knotica improve <args>`` through the command line's entry function, in this process.

    Used where the run asks a model, so ``model_replaced`` reaches the client it builds. The
    home and configuration are the test's own: the fixtures set them in this process's
    environment. A parser refusal (``SystemExit``) is the exit status it carries.
    """
    from knotica.cli import main

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(["improve", *args])
        except SystemExit as exit_:
            code = exit_.code if isinstance(exit_.code, int) else 2
    return CliRun(code, out.getvalue(), err.getvalue())


# ---------------------------------------------------------------------------
# The pre-canary goal set
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Membership:
    first_commit: dict[str, str]  # each key's first commit on the default branch's line
    pre_canary: dict[str, bool]  # each goal's membership


def pre_canary_membership(
    vault: Path, topic: str, cut: str, goals: dict[str, list[str]]
) -> Membership:
    """Run the pre-canary command on ``vault``, ``topic``, the ``cut`` commit and ``goals``.

    The command is ``scripts/goals_pre_canary.py`` with ``--json``, run in a child that
    inherits the test's home and configuration. ``goals`` maps a goal id to its ``must_cite``
    keys. A key with no commit on the default branch's history is left out of
    ``first_commit``. No scenario names the command; they all reach it through here.
    """
    script = Path(__file__).resolve().parents[3] / "scripts" / "goals_pre_canary.py"
    argv = [sys.executable, str(script), "--vault-path", str(vault), "--topic", topic]
    argv += ["--cut", cut, "--json"]
    for goal_id, keys in goals.items():
        argv += ["--goal", f"{goal_id}={','.join(keys)}"]
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise AssertionError(
            f"the pre-canary command exited {done.returncode}: {done.stderr.strip()}"
        )
    answer = json.loads(done.stdout)
    return Membership(
        first_commit={key: sha for key, sha in answer["keys"].items() if sha is not None},
        pre_canary=dict(answer["goals"]),
    )
