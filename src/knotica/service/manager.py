"""OS-service-manager install / uninstall / status for the loop watcher daemon.

The self-improvement loop (observe -> gate -> heal) becomes an automatically
supervised background service so the user never starts an auxiliary process by
hand. This module owns the *lifecycle* only; loop semantics are unchanged --
the daemon is the same headless watcher, running on a clone, flock-guarded, one
commit per mutating op.

Two platform generators sit behind one interface:

* **launchd** (macOS) -- the live-verified target. A LaunchAgent plist under
  ``~/Library/LaunchAgents`` with ``RunAtLoad`` + ``KeepAlive`` for
  supervision/restart.
* **systemd** (Linux) -- code-complete but **untested**: a ``--user`` unit under
  ``~/.config/systemd/user``. Flagged untested here and via ``status().verified``
  so surfaces can warn.

Design contract -- **one supervised process working on the topics a person
switched on, in every configured vault**: the daemon reads the configuration's
catalog and each topic's switch (:func:`configured_topics`) *fresh on every
supervision cycle*, never a set baked into the unit file at install time. A
topic switched on after install is picked up on the next cycle without
reinstalling the service; a topic that reads off gets no tick at all, and the
configured default vault is read nowhere in the loop.

The daemon also ends when its code changes on disk: it takes the code's
fingerprint once at start, probes it at the top of each cycle (never inside a
tick) and exits with status 75 when the same changed fingerprint is read twice
in a row, which both service managers restart as installed.

Liveness follows the existing heartbeat convention: :func:`status` reports each
topic's runner liveness via :func:`knotica.core.loop_heartbeat.read_runner_liveness`,
the same ``.knotica/locks/`` signal ``wiki_status`` already exposes -- no new
liveness mechanism.

Zero-burden bar: install is declarative (write unit + register); uninstall is
strictly symmetrical (deregister + remove unit), tolerant of a
not-currently-installed state, so it never leaves a zombie behind.
"""

from __future__ import annotations

import importlib.resources
import logging
import os
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any, NoReturn

from knotica.core import code_freshness
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, decide
from knotica.core.autonomy import AutonomyReading, On, read_switches
from knotica.core.capabilities import SCHEDULED_PASS
from knotica.core.code_freshness import (
    CODE_CHANGED_EXIT_STATUS,
    CodeChanged,
    CodeFingerprint,
    CodeWatch,
)
from knotica.core.config import (
    CatalogEntry,
    ConfigProblem,
    VaultProblem,
    diagnose,
    vault_catalog,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_heartbeat import read_runner_liveness
from knotica.core.overview_read import READ_FAILURES
from knotica.core.topics import Unlistable, is_topic, topic_listing
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

__all__ = [
    "SERVICE_LABEL",
    "SYSTEMD_UNIT_NAME",
    "ConfiguredTopic",
    "InstallPlan",
    "ServiceSpec",
    "ServiceStatus",
    "UninstallPlan",
    "build_spec",
    "configured_topics",
    "current_code_fingerprint",
    "daemon_argv",
    "detect_platform",
    "install",
    "resolve_watched_topics",
    "status",
    "supervise",
    "uninstall",
]

_LOGGER = logging.getLogger(__name__)

#: launchd LaunchAgent label / systemd unit stem. One service supervises the
#: whole configured vault, so a single fixed identity is correct.
SERVICE_LABEL = "com.knotica.loop"
SYSTEMD_UNIT_NAME = "knotica-loop.service"

#: Default seconds between supervision cycles (one pass over all configured
#: topics). Observation evals are cache-cheap on unchanged content.
DEFAULT_SUPERVISION_INTERVAL_SECONDS = 30.0

#: How much of a code fingerprint the daemon's one line of log shows: enough to tell two apart.
_FINGERPRINT_CHARACTERS = 12

#: Subprocess runner seam -- tests inject a fake so no real ``launchctl`` /
#: ``systemctl`` is ever invoked in CI.
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def daemon_argv() -> tuple[str, ...]:
    """The argv the installed unit runs: the self-contained daemon entry.

    ``python -m knotica.service`` invokes :func:`supervise`, which resolves the
    watched-topic set from config on every cycle. The interpreter is bound at
    install time (stable), but the topic set is never baked in.
    """
    return (sys.executable, "-m", "knotica.service")


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    """What to install: the vault the daemon supervises and the argv it runs.

    ``vault_path`` is the unit's working directory and label context only -- the
    daemon still resolves topics from config fresh at runtime, so the path is not
    a frozen topic set.
    """

    vault_name: str
    vault_path: Path
    exec_argv: tuple[str, ...] = field(default_factory=daemon_argv)


@dataclass(frozen=True, slots=True)
class InstallPlan:
    """Declarative description of an install -- returned verbatim on ``dry_run``.

    ``performed`` is False for a dry run (nothing was written or registered) and
    True once the unit file was written and the register command ran.
    """

    platform: str
    verified: bool
    unit_path: Path
    unit_content: str
    register_command: tuple[str, ...]
    performed: bool


@dataclass(frozen=True, slots=True)
class UninstallPlan:
    """Declarative description of an uninstall -- the symmetric counterpart."""

    platform: str
    unit_path: Path
    deregister_command: tuple[str, ...]
    unit_existed: bool
    performed: bool


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    """Install + liveness readout. ``verified`` flags the untested systemd path."""

    platform: str
    verified: bool
    installed: bool
    unit_path: Path
    topics: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class ConfiguredTopic:
    """A topic of a configured vault, with its switch as read at the vault's default branch's tip."""

    vault: str
    root: Path
    topic: str
    autonomy: AutonomyReading


class _Platform(ABC):
    """One OS service manager: where the unit lives and how to (de)register it."""

    name: str
    verified: bool

    @abstractmethod
    def unit_path(self, home: Path) -> Path:
        """Absolute path of the unit file under ``home``."""

    @abstractmethod
    def render_unit(self, spec: ServiceSpec, *, home: Path) -> str:
        """Render the unit file content for ``spec``."""

    def log_dir(self, home: Path) -> Path | None:
        """Directory the unit's log paths live in, or ``None`` (journal-only).

        ``install()`` creates it before registering: launchd does not create
        parent directories for ``StandardOutPath``/``StandardErrorPath`` and
        silently discards output when they are missing.
        """
        return None

    @abstractmethod
    def register_command(self, unit_path: Path) -> tuple[str, ...]:
        """Command that loads/enables the unit after it is written."""

    @abstractmethod
    def deregister_command(self, unit_path: Path) -> tuple[str, ...]:
        """Command that unloads/disables the unit before it is removed."""


class _Launchd(_Platform):
    """macOS LaunchAgent (live-verified). ``RunAtLoad`` + ``KeepAlive``."""

    name = "launchd"
    verified = True

    def unit_path(self, home: Path) -> Path:
        return home / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"

    def log_dir(self, home: Path) -> Path:
        return home / "Library" / "Logs" / "knotica"

    def render_unit(self, spec: ServiceSpec, *, home: Path) -> str:
        log_dir = self.log_dir(home)
        program_arguments = "\n".join(
            f"      <string>{_xml_escape(arg)}</string>" for arg in spec.exec_argv
        )
        return _load_template("launchd.plist.template").substitute(
            label=SERVICE_LABEL,
            program_arguments=program_arguments,
            working_directory=str(spec.vault_path),
            stdout_path=str(log_dir / "loop.out.log"),
            stderr_path=str(log_dir / "loop.err.log"),
        )

    def register_command(self, unit_path: Path) -> tuple[str, ...]:
        return ("launchctl", "bootstrap", f"gui/{os.getuid()}", str(unit_path))

    def deregister_command(self, unit_path: Path) -> tuple[str, ...]:
        return ("launchctl", "bootout", f"gui/{os.getuid()}/{SERVICE_LABEL}")


class _Systemd(_Platform):
    """Linux systemd --user unit. Code-complete but UNTESTED on live systemd."""

    name = "systemd"
    verified = False

    def unit_path(self, home: Path) -> Path:
        return home / ".config" / "systemd" / "user" / SYSTEMD_UNIT_NAME

    def render_unit(self, spec: ServiceSpec, *, home: Path) -> str:
        exec_start = " ".join(spec.exec_argv)
        return _load_template("systemd.service.template").substitute(
            exec_start=exec_start,
            working_directory=str(spec.vault_path),
        )

    def register_command(self, unit_path: Path) -> tuple[str, ...]:
        return ("systemctl", "--user", "enable", "--now", SYSTEMD_UNIT_NAME)

    def deregister_command(self, unit_path: Path) -> tuple[str, ...]:
        return ("systemctl", "--user", "disable", "--now", SYSTEMD_UNIT_NAME)


def detect_platform(platform_name: str | None = None) -> _Platform:
    """Return the platform generator for this OS (or an explicit override).

    Raises :class:`KnoticaError` for an unsupported platform -- the loop service
    ships launchd + systemd only.
    """
    name = platform_name or sys.platform
    if name in ("darwin", "launchd"):
        return _Launchd()
    if name in ("linux", "systemd") or name.startswith("linux"):
        return _Systemd()
    raise KnoticaError(
        code=ErrorCode.INVALID_ARGUMENT,
        message=f"No loop service manager for platform {name!r}.",
        fix="The loop service supports macOS (launchd) and Linux (systemd) only.",
    )


def _home(home: Path | None) -> Path:
    """Resolve the target home directory (explicit override wins -- a test seam)."""
    return home if home is not None else Path.home()


def build_spec(
    vault: str | None = None,
    *,
    config_path: str | os.PathLike[str] | None = None,
    exec_argv: tuple[str, ...] | None = None,
) -> ServiceSpec:
    """Resolve the vault to supervise and assemble the install spec.

    Raises :class:`KnoticaError` (``NOT_CONFIGURED``) when no ready vault
    resolves -- there is nothing to supervise, so install must not proceed.
    """
    diagnosis = diagnose(vault=vault, config_path=config_path)
    if diagnosis.vault is None:
        raise KnoticaError(
            code=ErrorCode.NOT_CONFIGURED,
            message=diagnosis.detail,
            fix=diagnosis.remediation,
        )
    return ServiceSpec(
        vault_name=diagnosis.vault.name,
        vault_path=diagnosis.vault.path,
        exec_argv=exec_argv if exec_argv is not None else daemon_argv(),
    )


def install(
    spec: ServiceSpec,
    *,
    dry_run: bool = False,
    home: Path | None = None,
    platform: _Platform | None = None,
    runner: Runner | None = None,
) -> InstallPlan:
    """Write the unit file and register it. Idempotent: re-install overwrites.

    On ``dry_run`` nothing is written or run -- the returned plan shows exactly
    what *would* happen (unit path, rendered content, register command).
    """
    target = _home(home)
    plat = platform or detect_platform()
    unit_path = plat.unit_path(target)
    content = plat.render_unit(spec, home=target)
    register = plat.register_command(unit_path)
    if dry_run:
        return _install_plan(plat, unit_path, content, register, performed=False)

    # Resolved at call time (never a def-time default) so test monkeypatches
    # of subprocess.run always take effect -- a frozen default could silently
    # reach the real service manager.
    run = runner if runner is not None else subprocess.run
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    log_dir = plat.log_dir(target)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
    unit_path.write_text(content, encoding="utf-8")
    run(register, check=True, capture_output=True, text=True)
    return _install_plan(plat, unit_path, content, register, performed=True)


def uninstall(
    *,
    dry_run: bool = False,
    home: Path | None = None,
    platform: _Platform | None = None,
    runner: Runner | None = None,
) -> UninstallPlan:
    """Deregister and remove the unit -- the strict symmetric inverse of install.

    Idempotent and zombie-free: a not-currently-installed service is a clean
    no-op (deregister failures are tolerated -- the unit may already be
    unloaded), and the unit file is removed if present.
    """
    target = _home(home)
    plat = platform or detect_platform()
    unit_path = plat.unit_path(target)
    deregister = plat.deregister_command(unit_path)
    existed = unit_path.exists()
    if dry_run:
        return _uninstall_plan(plat, unit_path, deregister, existed, performed=False)

    # Deregister first (reverse of install's write-then-register); tolerate a
    # not-loaded unit -- uninstall must never fail because the service was
    # already stopped. Runner resolved at call time, never as a def-time
    # default (a frozen default would bypass test monkeypatches).
    run = runner if runner is not None else subprocess.run
    run(deregister, check=False, capture_output=True, text=True)
    unit_path.unlink(missing_ok=True)
    return _uninstall_plan(plat, unit_path, deregister, existed, performed=True)


def status(
    *,
    vault: str | None = None,
    config_path: str | os.PathLike[str] | None = None,
    home: Path | None = None,
    platform: _Platform | None = None,
) -> ServiceStatus:
    """Report install state + each configured topic's autonomy and runner liveness.

    Every topic of every vault it can read is listed (``vault`` narrows that to one by
    name), each with its switch as ``on`` or ``off``. No service-manager call is made
    here: ``installed`` is unit-file presence, and liveness comes from the
    ``.knotica/locks/`` heartbeat -- so status is always safe to call, no mocking needed.
    """
    target = _home(home)
    plat = platform or detect_platform()
    unit_path = plat.unit_path(target)
    topics = [
        {
            "vault": item.vault,
            "topic": item.topic,
            "autonomy": "on" if isinstance(item.autonomy, On) else "off",
            **read_runner_liveness(item.root, item.topic),
        }
        for item in configured_topics(config_path)
        if vault is None or item.vault == vault
    ]
    return ServiceStatus(
        platform=plat.name,
        verified=plat.verified,
        installed=unit_path.exists(),
        unit_path=unit_path,
        topics=topics,
    )


def configured_topics(
    config_path: str | os.PathLike[str] | None = None,
) -> tuple[ConfiguredTopic, ...]:
    """Every topic of every configured vault with its switch, read fresh from the catalog.

    The catalog is read once; each vault is then listed and its topics' switches read in one
    batch at the default branch's tip. A vault whose root or listing cannot be read is skipped
    with a warning and the others are read; the configured default is read nowhere. Empty when
    the configuration itself cannot be read: the daemon then idles until it can.
    """
    catalog = vault_catalog(config_path)
    if isinstance(catalog, ConfigProblem):
        return ()
    return tuple(item for entry in catalog.entries for item in _topics_of(entry))


def _topics_of(entry: CatalogEntry) -> list[ConfiguredTopic]:
    """``entry``'s topics with their switches; none, with a warning, for a vault not read."""
    if entry.root is None or entry.problem is not None:
        reason = entry.problem or VaultProblem.NO_PATH
        _LOGGER.warning("service: vault %r is skipped: %s", entry.name, reason.detail)
        return []
    try:
        names = [
            name
            for name in topic_listing(LocalFSStore(entry.root))
            if not isinstance(name, Unlistable)
        ]
        vcs = VaultVcs(entry.root)
        readings = read_switches(vcs, vcs.default_branch(), names)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "service: vault %r is skipped, its topics could not be read (%s)",
            entry.name,
            type(failure).__name__,
        )
        return []
    return [ConfiguredTopic(entry.name, entry.root, name, readings[name]) for name in names]


def resolve_watched_topics(
    vault: str | None = None,
    *,
    config_path: str | os.PathLike[str] | None = None,
) -> tuple[str, ...]:
    """The topics of one vault, resolved fresh from config, whatever their switch reads.

    Neither the daemon nor ``status`` uses it any more (:func:`configured_topics` does,
    over every vault, with each topic's switch); it stays for callers of the package's
    public surface.

    Reads ``config.toml`` fresh (no cache) and enumerates topic directories from
    the resolved vault. Returns ``()`` when no vault resolves -- the daemon then
    idles until config becomes valid, rather than crashing.
    """
    diagnosis = diagnose(vault=vault, config_path=config_path)
    if diagnosis.vault is None:
        return ()
    store = LocalFSStore(diagnosis.vault.path)
    return tuple(name for name in sorted(store.list_dir("")) if is_topic(store, name))


def current_code_fingerprint() -> CodeFingerprint | None:
    """The fingerprint of the package this process imported, read now.

    ``None`` when the tree cannot be read. The reader is looked up on its module at each
    call, so a test that replaces it there is heard.
    """
    return code_freshness.fingerprint_of(code_freshness.PACKAGE_DIR)


def supervise(
    *,
    config_path: str | os.PathLike[str] | None = None,
    interval_seconds: float = DEFAULT_SUPERVISION_INTERVAL_SECONDS,
    run_topic: Callable[[Path, str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_cycles: int | None = None,
    fingerprint: Callable[[], CodeFingerprint | None] | None = None,
    started: CodeFingerprint | None = None,
) -> None:
    """The supervised process: work on every topic switched on, in every vault, forever.

    Each cycle first probes the code's fingerprint: the same changed one read at the top of
    two cycles in a row ends the process with status 75 (never inside a tick), so a
    supervisor starts it again on the code now on disk. It then reads the catalog and the
    switches afresh and runs one watch tick per topic reading ``on``; a topic that reads
    ``off`` gets nothing. ``started`` is the fingerprint taken before the process's first lazy
    import (read here when absent). ``run_topic``, ``sleep``, ``max_cycles`` and
    ``fingerprint`` are injection seams: tests drive a bounded number of cycles with a fake
    tick and never touch a real vault.
    """
    tick = run_topic if run_topic is not None else _default_run_topic
    read_code = fingerprint if fingerprint is not None else current_code_fingerprint
    code = CodeWatch(started if started is not None else read_code())
    cycle = 0
    while max_cycles is None or cycle < max_cycles:
        changed = code.probe(read_code())
        if changed is not None:
            _end_for_changed_code(changed)
        for item in configured_topics(config_path):
            if isinstance(item.autonomy, On):
                _tick_or_say_refused(tick, item)
        cycle += 1
        if max_cycles is None or cycle < max_cycles:
            sleep(max(0.2, interval_seconds))


def _tick_or_say_refused(tick: Callable[[Path, str], None], item: ConfiguredTopic) -> None:
    """Run ``item``'s tick; a refusal is one line saying where and why, and the topic is skipped.

    The next topic and the next cycle go on: a refusal (a build below the vault's floor, a
    record that cannot be read, a switch turned off mid-cycle) must not end the daemon, whose
    only end is a change of its code. Any error that is not knotica's is a defect and escapes.
    """
    try:
        tick(item.root, item.topic)
    except KnoticaError as refusal:
        print(
            f"knotica loop daemon: vault {item.vault!r} topic {item.topic!r} refused this cycle:"
            f" {refusal.code}: {refusal.message} {refusal.fix}",
            file=sys.stderr,
        )


def _end_for_changed_code(changed: CodeChanged) -> NoReturn:
    """Say so on one line of standard error and end the process with the restart status."""
    start = changed.start[:_FINGERPRINT_CHARACTERS]
    now = changed.now[:_FINGERPRINT_CHARACTERS]
    print(
        f"knotica loop daemon: the code on disk changed since it started (fingerprint {start},"
        f" now {now}); ending with status {CODE_CHANGED_EXIT_STATUS} for the service manager"
        " to start it again.",
        file=sys.stderr,
    )
    sys.exit(CODE_CHANGED_EXIT_STATUS)


def _default_run_topic(vault_root: Path, topic: str, *, policy: Policy = SHIPPED_POLICY) -> None:
    """One live watch tick for a topic: beat, observe the default branch, poll.

    The tick is decided afresh each time: a refusal prints one line and skips this
    tick only, the schedule continuing. ``policy`` exists so a test can put another
    in force; the supervised process never passes one.

    Imports the loop machinery lazily -- the install/status control path never
    pays for it, and the heavy dependency loads only in the running daemon.
    """
    from knotica.core.gapfill_config import resolve_gapfill_config
    from knotica.core.loop import build_loop_runner, harness_evaluate
    from knotica.core.loop_state import LoopDecision
    from knotica.core.loop_heartbeat import write_heartbeat
    from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL

    write_heartbeat(vault_root, topic, interval_seconds=DEFAULT_SUPERVISION_INTERVAL_SECONDS)
    refusal = decide(
        AccessRequest(SCHEDULED_PASS, SCHEDULED_LOOP_PRINCIPAL, str(vault_root), topic), policy
    )
    if refusal is not None:
        print(refusal.command_line(), file=sys.stderr)
        return
    runner = build_loop_runner(
        vault_root,
        topic,
        evaluate=harness_evaluate,
        gapfill_config=resolve_gapfill_config(),
        principal=SCHEDULED_LOOP_PRINCIPAL,
    )
    observed = runner.observe_default()
    if observed.acted:
        print(observed.message, file=sys.stderr)
    candidate = runner.poll_once()
    if candidate.acted and candidate.decision is LoopDecision.fail:
        print(candidate.message, file=sys.stderr)


def _install_plan(
    plat: _Platform,
    unit_path: Path,
    content: str,
    register: tuple[str, ...],
    *,
    performed: bool,
) -> InstallPlan:
    return InstallPlan(
        platform=plat.name,
        verified=plat.verified,
        unit_path=unit_path,
        unit_content=content,
        register_command=register,
        performed=performed,
    )


def _uninstall_plan(
    plat: _Platform,
    unit_path: Path,
    deregister: tuple[str, ...],
    existed: bool,
    *,
    performed: bool,
) -> UninstallPlan:
    return UninstallPlan(
        platform=plat.name,
        unit_path=unit_path,
        deregister_command=deregister,
        unit_existed=existed,
        performed=performed,
    )


def _load_template(name: str) -> Template:
    resource = importlib.resources.files("knotica.service.templates") / name
    return Template(resource.read_text(encoding="utf-8"))


def _xml_escape(value: str) -> str:
    """Escape the five XML predefined entities for plist ``<string>`` content."""
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )
