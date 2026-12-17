"""Reach the surfaces that hold unattended writers to a person's switch.

Bound to the names the specification fixes. The switch is ``loop`` with ``action``
``autonomy`` and ``state``, reached through the ``improve`` lane as every other action of
``loop`` is (``loop_action`` names the act there), and ``knotica improve loop --autonomy``
on the command line. A topic's switch is its ``.knotica/autonomy.json``; a vault's writer
floor is ``.knotica/format.json`` at its root. The plan is ``vault_health`` with ``action``
``unattended`` (``plan_id`` applies it) and ``knotica tend doctor unattended`` (``--apply``).
A topic's ``autonomy`` is read on the overview's topic row, on the topic's status
(``wiki_status view=summary``) and in ``knotica service status --json``.

The daemon is driven through ``knotica.service.manager.supervise`` and its existing seams
(``run_topic``, ``sleep``, ``max_cycles``); the watcher through ``knotica improve loop`` with
no mode flag, its ticks bounded by replacing the clock it sleeps on. Every evaluation is the
deterministic stand-in of ``drivers.entry_points`` and every model client the zero-network
one of ``drivers.scripted_models``.

Three surfaces have no designed seam yet. Each stays unbound, raising
``UnboundDriverError`` with the assumption's words, until a binding step connects it: the
build's format level as a test sets and reads it, the fingerprint a long-running writer
reads of its code, and the daemon's unit rendered without installing it. So does a seam
that makes one apply's action fail or its bundle not verify.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time as real_time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers import UnboundDriverError
from drivers.control_center import error_code, topic_row, wiki_status
from drivers.entry_points import (
    PASSING_SCALAR,
    Declaration,
    McpClient,
    McpResult,
    _data,
    _fake_evaluate,
)
from drivers.evaluations import CliRun, golden_questions, run_knotica
from drivers.scripted_models import ScriptedModels, models_replaced, steady
from support.vault import run_git

AUTONOMY_RECORD = ".knotica/autonomy.json"
FORMAT_RECORD = ".knotica/format.json"
RESTART_STATUS = 75
PERSON = Declaration("human", "owner")


def graded_models() -> ScriptedModels:
    """The zero-network stand-in, answering the seeded golden questions steadily."""
    return ScriptedModels(steady(golden_questions(), 0.9))


AN_AGENT = Declaration("agent", "agent-acceptance")
NOT_PEOPLE = [Declaration("agent", "agent-acceptance"), Declaration("gate", "gate-acceptance"),
              Declaration("policy", "policy-acceptance")]  # fmt: skip


def autonomy_path(topic: str) -> str:
    return f"{topic}/{AUTONOMY_RECORD}"


# ---------------------------------------------------------------------------
# The switch: the person's act, and a stored record a test writes as input
# ---------------------------------------------------------------------------


def switch_over_mcp(
    topic: str, state: str, vault: str = "", declaration: Declaration | None = None
) -> McpResult:
    arguments: dict[str, Any] = {
        "action": "loop",
        "loop_action": "autonomy",
        "topic": topic,
        "state": state,
    }
    if vault:
        arguments["vault"] = vault
    return McpClient().call("improve", arguments, declaration)


def switch_from_cli(
    vault: Path, topic: str, state: str, declaration: Declaration | None = None
) -> CliRun:
    args = ["improve", "loop", "--topic", topic, "--vault", str(vault), "--autonomy", state]
    return run_knotica(ScriptedModels({}), *args, declaration=declaration)


def switched(topic: str, state: str, vault: str = "") -> None:
    """A person's switch over MCP, which must succeed."""
    result = switch_over_mcp(topic, state, vault, PERSON)
    assert not result.is_error, f"the person's switch of {topic} to {state} failed: {result}"


def store_autonomy_text(vault: Path, topic: str, text: str) -> str:
    """Commit ``text`` as the topic's stored switch, by hand (no trailer block)."""
    path = vault / autonomy_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    run_git(vault, "add", "--", autonomy_path(topic))
    run_git(vault, "commit", "-q", "-m", f"store the switch of {topic} by hand")
    return run_git(vault, "rev-parse", "HEAD").strip()


def store_autonomy(vault: Path, topic: str, record: dict[str, Any]) -> str:
    return store_autonomy_text(vault, topic, json.dumps(record))


def autonomy_record_at_head(vault: Path, topic: str) -> dict[str, Any] | None:
    return json_at_head(vault, autonomy_path(topic))


def json_at_head(vault: Path, path: str) -> dict[str, Any] | None:
    listed = run_git(vault, "ls-tree", "--name-only", "HEAD", "--", path).strip()
    if not listed:
        return None
    return dict(json.loads(run_git(vault, "show", f"HEAD:{path}")))


# ---------------------------------------------------------------------------
# Reading a topic's autonomy on each surface that shows it
# ---------------------------------------------------------------------------


def autonomy_on_overview(vault_name: str, topic: str) -> Any:
    row = topic_row(vault_name, topic)
    assert "autonomy" in row, f"the overview's row of {topic} holds no autonomy: {sorted(row)}"
    return row["autonomy"]


def autonomy_in_topic_status(topic: str, vault_name: str = "") -> Any:
    result = wiki_status("summary", vault=vault_name, topic=topic)
    assert not result.is_error, result.payload
    answer = _data(result.payload)
    assert "autonomy" in answer, f"the status of {topic} holds no autonomy: {sorted(answer)}"
    return answer["autonomy"]


def service_status() -> dict[str, Any]:
    run = run_knotica(ScriptedModels({}), "service", "status", "--json")
    assert run.exit_code == 0, f"service status failed: {run.stderr}"
    return dict(json.loads(run.stdout))


def autonomy_in_service_status(vault_name: str, topic: str) -> Any:
    """The daemon's status entry of ``topic`` in ``vault_name`` (an entry naming no vault
    is taken as the default's, as the base's entries are)."""
    entries = [
        entry
        for entry in service_status().get("topics", [])
        if entry.get("topic") == topic and entry.get("vault", vault_name) == vault_name
    ]
    assert len(entries) == 1, f"the daemon's status lists {topic} of {vault_name} {len(entries)}x"
    assert "autonomy" in entries[0], f"the daemon's status of {topic} holds no autonomy"
    return entries[0]["autonomy"]


def readings(vault_name: str, topic: str) -> dict[str, Any]:
    """The topic's autonomy as each read surface answers it."""
    return {
        "overview": autonomy_on_overview(vault_name, topic),
        "topic status": autonomy_in_topic_status(topic, vault_name),
        "service status": autonomy_in_service_status(vault_name, topic),
    }


# ---------------------------------------------------------------------------
# The daemon
# ---------------------------------------------------------------------------


@dataclass
class Cycles:
    """What a bounded run of the daemon did: the ticks it gave, and the model requests."""

    ticks: list[tuple[Path, str]]
    model_requests: int
    exit_status: int | None = None


def daemon_cycles(
    cycles: int,
    *,
    fake_tick: bool,
    between: Callable[[int], None] | None = None,
    evaluate: Callable[..., Any] | None = None,
) -> Cycles:
    """Run the daemon's own loop for ``cycles`` cycles, calling ``between(n)`` after cycle n.

    With ``fake_tick`` each tick is only noted. Otherwise the real tick runs, its
    evaluation the stand-in (``evaluate``, by default one that passes); ticks are noted
    by wrapping it. A process end (``SystemExit``) is kept as ``exit_status``.
    """
    from knotica.service import manager

    noted: list[tuple[Path, str]] = []
    slept: list[float] = []
    real_tick = manager._default_run_topic

    def tick(vault_root: Path, topic: str) -> None:
        noted.append((Path(vault_root).resolve(), topic))
        if not fake_tick:
            real_tick(vault_root, topic)

    def sleep(_seconds: float) -> None:
        slept.append(_seconds)
        if between is not None:
            between(len(slept))

    models = graded_models()
    evaluation = evaluate if evaluate is not None else _fake_evaluate(PASSING_SCALAR)
    outcome = Cycles(noted, 0)
    with (
        models_replaced(models),
        patch("knotica.core.loop.harness_evaluate", evaluation),
        patch.object(manager, "_default_run_topic", tick),
    ):
        try:
            manager.supervise(max_cycles=cycles, sleep=sleep)
        except SystemExit as ended:
            outcome.exit_status = int(ended.code) if isinstance(ended.code, int) else 1
    outcome.model_requests = sum(ledger.requests for ledger in models.ledgers.values())
    return outcome


def runner_reads_alive(vault: Path, topic: str) -> bool:
    from knotica.core.loop_heartbeat import read_runner_liveness

    return bool(read_runner_liveness(vault, topic).get("alive"))


class WaitingEvaluation:
    """A stand-in evaluation that waits for the test before it answers a passing scalar."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self._answer = _fake_evaluate(PASSING_SCALAR)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.entered.set()
        self.release.wait(timeout=60)
        return self._answer(*args, **kwargs)


# ---------------------------------------------------------------------------
# The watcher
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Watched:
    run: CliRun
    ticks_slept: int


def watch(
    vault: Path,
    topic: str,
    ticks: int,
    *,
    between: Callable[[int], None] | None = None,
) -> Watched:
    """``knotica improve loop`` with no mode flag, for at most ``ticks`` sleeps between ticks.

    After the n-th sleep ``between(n)`` runs; after the last the watcher is interrupted as a
    person's Ctrl-C would. A watcher that ends on its own has slept fewer times.
    """
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        if between is not None:
            between(len(slept))
        if len(slept) >= ticks:
            raise KeyboardInterrupt

    clock = _ClockSleepingOn(sleep)
    args = ["improve", "loop", "--topic", topic, "--vault", str(vault), "--interval", "0.2"]
    with (
        patch("knotica.cli.loop.time", clock),
        patch("knotica.core.loop.harness_evaluate", _fake_evaluate(PASSING_SCALAR)),
    ):
        run = run_knotica(graded_models(), *args)
    return Watched(run, len(slept))


class _ClockSleepingOn:
    """The ``time`` module with its ``sleep`` replaced; everything else is the real one."""

    def __init__(self, sleep: Callable[[float], None]) -> None:
        self.sleep = sleep

    def __getattr__(self, name: str) -> Any:
        return getattr(real_time, name)


def one_pass(vault: Path, topic: str) -> CliRun:
    """``knotica improve loop --once`` over the stand-in evaluation."""
    args = ["improve", "loop", "--topic", topic, "--vault", str(vault), "--once", "--no-arena"]
    with patch("knotica.core.loop.harness_evaluate", _fake_evaluate(PASSING_SCALAR)):
        return run_knotica(graded_models(), *args)


# ---------------------------------------------------------------------------
# Seams no design has named yet
# ---------------------------------------------------------------------------


@contextmanager
def build_at_format_level(level: int) -> Iterator[None]:
    """While active, the running build declares ``level`` as its format level."""
    raise UnboundDriverError(
        "a test can make the running build declare a chosen format level, "
        "so a build above or below a vault's writer floor can be stood in for"
    )
    yield  # pragma: no cover


def the_builds_format_level() -> int:
    raise UnboundDriverError("the build's format level can be read as a whole number")


@contextmanager
def fingerprints_read_as(sequence: Sequence[str | BaseException]) -> Iterator[None]:
    """While active, each reading of the code's fingerprint takes the next of ``sequence``.

    The first is the one taken at start; an exception stands for files that cannot be read.
    """
    raise UnboundDriverError(
        "the fingerprint a long-running writer takes of its code at start and at the top "
        "of each cycle comes from a source a test can replace"
    )
    yield  # pragma: no cover


def rendered_units() -> dict[str, str]:
    """The unit the daemon installs, as text, for ``launchd`` and for ``systemd``."""
    raise UnboundDriverError(
        "the unit the daemon installs can be rendered as text for each service manager "
        "without installing it"
    )


@contextmanager
def band_restoring_fails() -> Iterator[None]:
    raise UnboundDriverError("a test can make an apply's band restoration fail with an error")
    yield  # pragma: no cover


@contextmanager
def bundles_written_corrupt() -> Iterator[None]:
    raise UnboundDriverError(
        "a test can corrupt the bundle an apply writes before the apply verifies it"
    )
    yield  # pragma: no cover


def unattended_commit_below_the_entry_points(vault: Path, topic: str, path: str) -> None:
    """Commit a change of ``path`` for ``topic`` on the default branch, recorded on the
    surface ``loop``, at the single write path, as a pass's own write does."""
    raise UnboundDriverError(
        "the single write path can be asked for a commit for a topic recorded on the "
        "surface loop, as a pass's own write is"
    )


def unattended_merge_below_the_entry_points(vault: Path, topic: str, branch: str) -> None:
    raise UnboundDriverError(
        "the single write path can be asked to merge one of a topic's loop branches "
        "recorded on the surface loop, as a pass's own merge is"
    )


def person_only_writers_called_as(declaration: Declaration, vault: Path) -> dict[str, str]:
    """Each writer only a person may use, called below every entry point as ``declaration``;
    the error code each answered, keyed by the writer's name."""
    raise UnboundDriverError(
        "the switch's writer, the branch move and the revert's writer can each be called "
        "below every entry point with a principal a test chooses"
    )


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


#: ``vault_health`` is published only as an action of the ``tend`` lane (the house's route,
#: as ``loop`` is reached through ``improve``); the verb's own ``action`` is named there.
PLAN_ROUTE = {"action": "vault_health", "vault_health_action": "unattended"}


def preview_over_mcp(vault_name: str, declaration: Declaration | None = None) -> McpResult:
    return McpClient().call("tend", {**PLAN_ROUTE, "vault": vault_name}, declaration)


def apply_over_mcp(
    vault_name: str, plan_id: str, declaration: Declaration | None = None
) -> McpResult:
    arguments = {**PLAN_ROUTE, "vault": vault_name, "plan_id": plan_id}
    return McpClient().call("tend", arguments, declaration)


def plan(vault_name: str) -> dict[str, Any]:
    result = preview_over_mcp(vault_name)
    assert not result.is_error, f"the preview failed: {result.payload}"
    return dict(_data(result.payload))


def applied(vault_name: str, plan_id: str) -> dict[str, Any]:
    result = apply_over_mcp(vault_name, plan_id, PERSON)
    assert not result.is_error, f"the person's apply failed: {result.payload}"
    return dict(_data(result.payload))


def preview_from_cli(vault_name: str, *flags: str) -> CliRun:
    args = ["tend", "doctor", "unattended", "--vault", vault_name, *flags]
    return run_knotica(ScriptedModels({}), *args)


def apply_from_cli(vault_name: str, plan_id: str, declaration: Declaration | None = None) -> CliRun:
    args = ["tend", "doctor", "unattended", "--vault", vault_name, "--apply", plan_id]
    return run_knotica(ScriptedModels({}), *args, declaration=declaration)


def action_kinds(answer: dict[str, Any]) -> list[str]:
    return [action["kind"] for action in answer.get("actions", [])]


def left_kinds(answer: dict[str, Any]) -> list[tuple[str, str]]:
    return [(entry["topic"], entry["kind"]) for entry in answer.get("left", [])]


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------


def rows_of(kind: str, vault_name: str = "main") -> dict[str, dict[str, Any]]:
    """Each topic's row of ``kind`` on the attention view, keyed by topic."""
    result = wiki_status("attention", vault=vault_name)
    assert not result.is_error, result.payload
    found: dict[str, dict[str, Any]] = {}
    for row in _data(result.payload)["topics"]:
        for signal in row.get("signals", []):
            if signal["kind"] == kind:
                found[row["topic"]] = signal
    return found


def refused_with(result: McpResult) -> str | None:
    return error_code(result)


@contextlib.contextmanager
def files_opened_under(folder_name: str) -> Iterator[list[str]]:
    """Every path this process opens, while active, that passes through a folder named
    ``folder_name``. An audit hook sees ``open`` from Python and from ``os.open`` alike."""
    seen: list[str] = []
    _OpenWatch.listeners.append((folder_name, seen))
    _OpenWatch.install()
    try:
        yield seen
    finally:
        _OpenWatch.listeners.remove((folder_name, seen))


class _OpenWatch:
    """One audit hook for the session (a hook cannot be removed), idle with no listener."""

    listeners: list[tuple[str, list[str]]] = []
    installed = False

    @classmethod
    def install(cls) -> None:
        import sys

        if not cls.installed:
            sys.addaudithook(cls._hook)
            cls.installed = True

    @classmethod
    def _hook(cls, event: str, args: tuple[Any, ...]) -> None:
        if event != "open" or not cls.listeners or not args:
            return
        name = args[0]
        if not isinstance(name, (str, bytes, Path)):
            return
        parts = Path(name.decode() if isinstance(name, bytes) else name).parts
        for folder_name, seen in cls.listeners:
            if folder_name in parts:
                seen.append(str(name))
