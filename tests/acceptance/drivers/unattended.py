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

The seams below the entry points are bound to the interfaces of the design and import
production only when called, so a file collects whatever has landed and a seam whose
production symbol is missing raises the import or attribute error naming it: the build's
format level (the module attribute ``knotica.core.format_level.FORMAT_LEVEL``), the code's
fingerprint (``knotica.core.code_freshness.fingerprint_of``), the daemon's unit rendered by
the service manager's own renderers, the single write path asked for an unattended commit or
merge, the writers only a person may use, and the two failures an apply can meet.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import tempfile
import threading
import time as real_time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers.control_center import error_code, topic_row, wiki_status
from drivers.entry_points import (
    PASSING_SCALAR,
    TOPIC,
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
# Seams bound to the interfaces the design fixes
#
# Production is imported inside each seam, never at the top of the module, so the
# acceptance files collect whatever has landed; a seam whose production symbol is not
# there yet raises the import or attribute error naming it.
# ---------------------------------------------------------------------------


@contextmanager
def build_at_format_level(level: int) -> Iterator[None]:
    """While active, the running build declares ``level`` as its format level.

    The writer floor reads the module attribute when it decides, so the attribute is what
    is replaced.
    """
    with patch("knotica.core.format_level.FORMAT_LEVEL", level):
        yield


def the_builds_format_level() -> int:
    from knotica.core import format_level

    return int(format_level.FORMAT_LEVEL)


@contextmanager
def fingerprints_read_as(sequence: Sequence[str | BaseException]) -> Iterator[None]:
    """While active, each reading of the code's fingerprint takes the next of ``sequence``.

    The first is the one taken at start; an exception stands for files that cannot be
    read, which the reading answers as ``None``. A reading past the end of ``sequence`` is
    a failed test, not a repeat of the last. Callers must look ``fingerprint_of`` up on
    its module when they read, as the replacement is the module's attribute.
    """
    remaining = list(sequence)

    def next_reading(_package_dir: Path | None = None) -> Any:
        assert remaining, f"the code's fingerprint was read more than {len(sequence)} times"
        reading = remaining.pop(0)
        return None if isinstance(reading, BaseException) else reading

    with patch("knotica.core.code_freshness.fingerprint_of", next_reading):
        yield


def rendered_units() -> dict[str, str]:
    """The unit the daemon installs, as text, for ``launchd`` and for ``systemd``.

    Rendered by the service manager's own renderers; nothing is installed or registered.
    """
    from knotica.service import manager

    spec = manager.ServiceSpec(vault_name="acceptance", vault_path=Path("/acceptance/vault"))
    home = Path("/acceptance/home")
    return {
        name: manager.detect_platform(name).render_unit(spec, home=home)
        for name in ("launchd", "systemd")
    }


@contextmanager
def band_restoring_fails() -> Iterator[None]:
    """While active, the repair's call that restores the band fails with an error."""
    from knotica.core.errors import ErrorCode, KnoticaError

    failure = KnoticaError(ErrorCode.GIT_ERROR, "the band could not be restored (injected)")
    with patch("knotica.core.operations.unattended_repair.adopt_band", side_effect=failure):
        yield


@contextmanager
def bundles_written_corrupt() -> Iterator[None]:
    """While active, each bundle ``create_bundle`` writes is cut to half its bytes."""
    from knotica.core.vcs import VaultVcs

    create_bundle = VaultVcs.create_bundle

    def create_then_cut(self: Any, dest: Path, *args: Any, **kwargs: Any) -> None:
        create_bundle(self, dest, *args, **kwargs)
        written = Path(dest).read_bytes()
        Path(dest).write_bytes(written[: len(written) // 2])

    with patch.object(VaultVcs, "create_bundle", create_then_cut):
        yield


def unattended_commit_below_the_entry_points(vault: Path, topic: str, path: str) -> str | None:
    """Commit a change of ``path`` for ``topic`` on the default branch, recorded on the
    surface ``loop``, at the single write path, as a pass's own write does.

    Answers the refusal's error code, or ``None`` when the commit was made.
    """
    from knotica.core.errors import KnoticaError
    from knotica.core.operation_classes import TransactionOperation
    from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL
    from knotica.core.transaction import VaultTransaction
    from knotica.store.local import LocalFSStore

    try:
        with VaultTransaction(
            LocalFSStore(vault),
            vault,
            TransactionOperation.LOOP_STATE,
            topic,
            "An unattended page",
            principal=SCHEDULED_LOOP_PRINCIPAL,
        ) as transaction:
            transaction.write(path, "Written by a pass with nobody at the keyboard.\n")
    except KnoticaError as refused:
        return str(refused.code.value)
    return None


def unattended_merge_below_the_entry_points(vault: Path, topic: str, path: str) -> str | None:
    """Merge a loop branch that adds one page at ``path``, for ``topic`` and recorded on the
    surface ``loop``, inside the mutation span a pass takes, as a pass's own merge is.

    The branch is made for the call without touching the work tree or the index, and is
    gone when the call returns. Answers the refusal's error code, or ``None``.
    """
    from knotica.core.autonomy import Acting
    from knotica.core.errors import KnoticaError
    from knotica.core.operation_classes import MergeOperation
    from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL
    from knotica.core.transaction import vault_mutation_span
    from knotica.core.vcs import VaultVcs

    branch = "loop/c/unattended-merge"
    _branch_adding_a_page(vault, branch, path)
    try:
        with vault_mutation_span(vault, acting=Acting(SCHEDULED_LOOP_PRINCIPAL, topic)):
            VaultVcs(vault).merge_branch(
                branch, principal=SCHEDULED_LOOP_PRINCIPAL, operation=MergeOperation.LOOP_PROMOTE
            )
    except KnoticaError as refused:
        return str(refused.code.value)
    finally:
        run_git(vault, "update-ref", "-d", f"refs/heads/{branch}")
    return None


def _branch_adding_a_page(vault: Path, branch: str, path: str) -> None:
    """``branch``: ``HEAD`` plus one page, built in a throwaway index."""
    with tempfile.TemporaryDirectory() as scratch:
        env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_INDEX_FILE": str(Path(scratch) / "index"),
            "GIT_AUTHOR_NAME": "acceptance",
            "GIT_AUTHOR_EMAIL": "acceptance@example.invalid",
            "GIT_COMMITTER_NAME": "acceptance",
            "GIT_COMMITTER_EMAIL": "acceptance@example.invalid",
        }

        def git(*args: str, stdin: str | None = None) -> str:
            done = subprocess.run(
                ["git", "-C", str(vault), *args],
                input=stdin, capture_output=True, text=True, check=True, env=env,
            )  # fmt: skip
            return done.stdout.strip()

        git("read-tree", "HEAD")
        blob = git("hash-object", "-w", "--stdin", stdin="A page a loop branch brings.\n")
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        commit = git("commit-tree", git("write-tree"), "-p", "HEAD", "-m", "loop: add a page")
        git("update-ref", f"refs/heads/{branch}", commit)


def person_only_writers_called_as(declaration: Declaration, vault: Path) -> dict[str, str]:
    """Each writer only a person may use, called below every entry point as ``declaration``;
    the error code each answered (``NOT_REFUSED`` when it went ahead), keyed ``autonomy``,
    ``move_branch`` and ``revert``.

    A writer is called when its key is first read, so a test that asks for one writer
    does not need the others to exist yet.
    """
    from knotica.core.principal import parse_declaration

    principal = parse_declaration(
        declaration.kind or "", declaration.principal_id or "", surface=declaration.surface or "mcp"
    )
    callers = {
        "autonomy": lambda: _call_switch_autonomy(vault, principal),
        "move_branch": lambda: _call_move_branch(vault, principal),
        "revert": lambda: _call_revert(vault, principal),
    }
    return _AnsweredWhenAsked(callers)


class _AnsweredWhenAsked(dict[str, str]):
    """The error code each writer answered, got by calling the writer at the first read."""

    def __init__(self, callers: dict[str, Callable[[], None]]) -> None:
        super().__init__()
        self._callers = callers

    def __missing__(self, writer: str) -> str:
        from knotica.core.errors import KnoticaError

        try:
            self._callers[writer]()
            answered = "NOT_REFUSED"
        except KnoticaError as refused:
            answered = str(refused.code.value)
        self[writer] = answered
        return answered


def _call_switch_autonomy(vault: Path, principal: Any) -> None:
    from knotica.core.operations.switch_autonomy import switch_autonomy
    from knotica.store.local import LocalFSStore

    switch_autonomy(LocalFSStore(vault), vault, topic=TOPIC, state="on", principal=principal)


def _call_move_branch(vault: Path, principal: Any) -> None:
    from knotica.core.vcs import VaultVcs

    vcs = VaultVcs(vault)
    head = run_git(vault, "rev-parse", "HEAD").strip()
    parent = run_git(vault, "rev-parse", "--verify", "-q", "HEAD~1").strip() or head
    vcs.move_branch(vcs.default_branch(), expected_head=head, to=parent, principal=principal)


def _call_revert(vault: Path, principal: Any) -> None:
    from knotica.core.operations import unattended_repair
    from knotica.store.local import LocalFSStore

    head = run_git(vault, "rev-parse", "HEAD").strip()
    unattended_repair.revert(
        LocalFSStore(vault), vault, restore={}, base=head, principal=principal
    )  # fmt: skip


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
