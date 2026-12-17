"""``knotica loop`` CLI: baseline freeze, one-tick observe, heartbeat liveness."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import main
from knotica.core import code_freshness
from knotica.core.autonomy import autonomy_path
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_heartbeat import (
    clear_heartbeat,
    read_runner_liveness,
    write_heartbeat,
)
from knotica.core.loop_state import read_loop_state
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.store import LocalFSStore
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
PERSON = Principal("human", "owner", "cli")


def _switch(vault: Path, state: str) -> None:
    """A person's switch of the topic, made the way the command makes it."""
    switch_autonomy(LocalFSStore(vault), vault, topic=TOPIC, state=state, principal=PERSON)


@pytest.fixture
def switched_on(template_vault: Path) -> Path:
    """The vault whose topic a person switched on: the watcher may work on it."""
    _switch(template_vault, "on")
    return template_vault


class LoopOnlyTime:
    """Stands in for the ``time`` module as ``knotica.cli.loop`` alone sees it.

    Replacing ``sleep`` on the shared ``time`` module also catches sleeps made by
    other code: ``subprocess`` polls a child with ``time.sleep`` while it waits
    under a timeout. Each of those then counted as a watcher tick, so a slow git
    call could end a watch before it observed. Replacing the loop module's own
    reference keeps the fake to the watcher's sleep.
    """

    def __init__(self, sleep: Callable[[float], None]) -> None:
        self.sleep = sleep

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def test_set_baseline_then_once_observes_and_gates(template_vault: Path, capsys) -> None:
    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--set-baseline",
                "0.50",
            ]
        )
        == 0
    )

    exit_code = main(
        [
            "loop",
            "--topic",
            TOPIC,
            "--vault",
            str(template_vault),
            "--once",
            "--no-arena",
            "--fake-scalar",
            "0.60",
        ]
    )
    assert exit_code == 0
    out = capsys.readouterr().out
    # A manual freeze now records the *current* instrument rather than nulling
    # it, and the `--fake-scalar` seam reports a harness label of its own -- so
    # the observation legitimately reads as an instrument change and re-freezes,
    # which is the designed handling, not a gate failure.
    assert "baseline re-frozen" in out

    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert state.last_scalar == 0.60


def test_once_without_baseline_auto_freezes(template_vault: Path, capsys) -> None:
    exit_code = main(
        [
            "loop",
            "--topic",
            TOPIC,
            "--vault",
            str(template_vault),
            "--once",
            "--no-arena",
            "--fake-scalar",
            "0.44",
        ]
    )
    assert exit_code == 0
    assert "auto-froze baseline" in capsys.readouterr().out

    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert state.baseline_scalar == 0.44


def test_heartbeat_roundtrip_and_staleness(tmp_path: Path) -> None:
    dead = read_runner_liveness(tmp_path, TOPIC)
    assert dead["alive"] is False

    write_heartbeat(tmp_path, TOPIC, interval_seconds=2.0)
    live = read_runner_liveness(tmp_path, TOPIC)
    assert live["alive"] is True
    assert live["interval_seconds"] == 2.0
    assert live["pid"] is not None

    stale_moment = datetime.now(UTC) + timedelta(seconds=60)
    stale = read_runner_liveness(tmp_path, TOPIC, now=stale_moment)
    assert stale["alive"] is False

    clear_heartbeat(tmp_path, TOPIC)
    assert read_runner_liveness(tmp_path, TOPIC)["alive"] is False


def test_progress_roundtrip_and_staleness(tmp_path: Path) -> None:
    from knotica.core.loop_progress import clear_progress, read_progress, write_progress

    assert read_progress(tmp_path, TOPIC) is None

    write_progress(tmp_path, TOPIC, phase="evaluating", current=7, total=25, detail="q7?")
    progress = read_progress(tmp_path, TOPIC)
    assert progress is not None
    assert (progress["phase"], progress["current"], progress["total"]) == ("evaluating", 7, 25)

    clear_progress(tmp_path, TOPIC)
    assert read_progress(tmp_path, TOPIC) is None


def test_watcher_resolves_the_arena_scorer_from_config_not_a_hardcode(
    template_vault: Path, monkeypatch
) -> None:
    """The dashboard's scorer switch writes `[loop] arena_scorer`; the CLI
    watcher must let the factory resolve it. It once passed the heuristic
    explicitly, which outranks config -- so the switch could never reach it."""
    import argparse

    from knotica.core import arena_eval, loop_cadence_config
    from knotica.cli.loop import _build_runner

    sentinel_info = object()

    def fake_eval_scorer(store, topic, *, num_threads, principal=None):  # noqa: ANN001, ANN202
        return (lambda _topic, _root, _body: 0.9), sentinel_info

    monkeypatch.setattr(arena_eval, "build_eval_scorer", fake_eval_scorer)
    monkeypatch.setattr(
        loop_cadence_config,
        "resolve_loop_cadence_config",
        lambda: loop_cadence_config.LoopCadenceConfig(
            eval_min_interval_hours=1.0,
            eval_window="7d",
            eval_num_threads=4,
            arena_scorer="eval",
        ),
    )

    args = argparse.Namespace(
        topic=TOPIC,
        eval_threads=None,
        fake_scalar=None,
        branch_prefix="loop/c",
        push=None,
        no_arena=False,
        arena_variants=None,
        once=True,
        observe_quiet=0.0,
    )
    runner = _build_runner(args, template_vault)

    assert runner._arena_scorer_info is sentinel_info, (
        "the watcher must reach the config-resolved eval scorer, not a hardcoded heuristic"
    )


@pytest.mark.usefixtures("switched_on")
def test_watch_mode_keeps_one_runner_while_the_loop_config_is_unchanged(
    template_vault: Path, monkeypatch
) -> None:
    """A steady-state watcher must not rebuild: the runner holds the observe
    debounce in memory, and rebuilding resets it every tick."""
    import knotica.cli.loop as loop_cli

    builds = {"n": 0}
    real_build = loop_cli._build_runner

    def counting_build(args, vault):  # noqa: ANN001, ANN202
        builds["n"] += 1
        return real_build(args, vault)

    ticks = {"n": 0}

    def fake_sleep(_seconds):  # noqa: ANN001, ANN202
        ticks["n"] += 1
        if ticks["n"] >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "_build_runner", counting_build)
    monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(fake_sleep))
    monkeypatch.setattr(loop_cli, "_tick", lambda runner, observe: False)

    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--no-observe",
                "--interval",
                "0",
            ]
        )
        == 0
    )
    assert builds["n"] == 1, "an unchanged [loop] table is no reason to rebuild"


@pytest.mark.usefixtures("switched_on")
def test_watch_mode_rebuilds_when_the_loop_config_changes(
    template_vault: Path, monkeypatch
) -> None:
    """The rebuild's actual purpose: a scorer switched from the dashboard
    reaches the very next tick without a restart."""
    import knotica.cli.loop as loop_cli
    from knotica.core.loop_cadence_config import LoopCadenceConfig

    builds = {"n": 0}
    real_build = loop_cli._build_runner

    def counting_build(args, vault):  # noqa: ANN001, ANN202
        builds["n"] += 1
        return real_build(args, vault)

    resolves = {"n": 0}

    def changing_config():  # noqa: ANN202
        resolves["n"] += 1
        return LoopCadenceConfig(eval_num_threads=1 + resolves["n"])

    ticks = {"n": 0}

    def fake_sleep(_seconds):  # noqa: ANN001, ANN202
        ticks["n"] += 1
        if ticks["n"] >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "_build_runner", counting_build)
    monkeypatch.setattr(loop_cli, "resolve_loop_cadence_config", changing_config)
    monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(fake_sleep))
    monkeypatch.setattr(loop_cli, "_tick", lambda runner, observe: False)

    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--no-observe",
                "--interval",
                "0",
            ]
        )
        == 0
    )
    # One build at startup, then one per tick that saw a changed table (the
    # first refresh only records the digest the startup build already used).
    assert builds["n"] >= 2, "a changed [loop] table must reach the next tick"


@pytest.mark.usefixtures("switched_on")
def test_a_transient_config_error_does_not_kill_the_watcher(
    template_vault: Path, monkeypatch, capsys
) -> None:
    """An unusable `[loop]` value must log and retry, not terminate an
    unattended watcher that was healthy a second ago."""
    import knotica.cli.loop as loop_cli
    from knotica.core.errors import ErrorCode, KnoticaError

    def broken_config():  # noqa: ANN202
        raise KnoticaError(
            ErrorCode.NOT_CONFIGURED, "[loop] eval_window is not valid", fix="fix it"
        )

    ticks = {"n": 0}

    def fake_sleep(_seconds):  # noqa: ANN001, ANN202
        ticks["n"] += 1
        if ticks["n"] >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "resolve_loop_cadence_config", broken_config)
    monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(fake_sleep))
    monkeypatch.setattr(loop_cli, "_tick", lambda runner, observe: False)

    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--no-observe",
                "--interval",
                "0",
            ]
        )
        == 0
    )
    assert ticks["n"] >= 3, "the watcher kept ticking on its already-built runner"
    assert "config unusable" in capsys.readouterr().err


@pytest.mark.usefixtures("switched_on")
def test_watch_mode_observes_once_the_quiet_window_elapses(
    template_vault: Path, monkeypatch
) -> None:
    """Three real ticks, a stable HEAD, a fake clock: the observe leg must
    actually fire.

    This is the assertion the rebuild-count test was standing in for. With the
    runner rebuilt per tick, `_pending_head` was `None` every time, so
    `observe_default` returned "observation settling" forever and the leg
    `loop --watch` exists to run never fired again at any interval.
    """
    import knotica.cli.loop as loop_cli

    now = {"t": 0.0}
    real_build = loop_cli._build_runner

    def clocked_build(args, vault):  # noqa: ANN001, ANN202
        runner = real_build(args, vault)
        runner._clock = lambda: now["t"]
        return runner

    ticks = {"n": 0}

    def fake_sleep(_seconds):  # noqa: ANN001, ANN202
        ticks["n"] += 1
        now["t"] += 60.0
        if ticks["n"] >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "_build_runner", clocked_build)
    monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(fake_sleep))

    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--no-arena",
                "--fake-scalar",
                "0.61",
                "--interval",
                "0",
                "--observe-quiet",
                "1",
            ]
        )
        == 0
    )

    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None, "the watcher never observed"
    assert state.last_scalar == 0.61, "a later tick must proceed, not decline forever"


@pytest.mark.usefixtures("switched_on")
def test_watch_mode_observes_even_when_a_library_sleeps_during_a_tick(
    template_vault: Path, monkeypatch
) -> None:
    """A sleep made by other code during a tick is not a watcher tick.

    The standard library sleeps on the shared ``time`` module: ``subprocess`` polls
    a child with ``time.sleep`` while it waits under a timeout. Here the runner's
    clock makes such a sleep on every read, which stands in for a slow git call.
    The watcher must still reach its observation.
    """
    import knotica.cli.loop as loop_cli

    now = {"t": 0.0}
    real_build = loop_cli._build_runner

    def clock_that_sleeps_like_a_library() -> float:
        time.sleep(0)
        return now["t"]

    def clocked_build(args, vault):  # noqa: ANN001, ANN202
        runner = real_build(args, vault)
        runner._clock = clock_that_sleeps_like_a_library
        return runner

    ticks = {"n": 0}

    def fake_sleep(_seconds):  # noqa: ANN001, ANN202
        ticks["n"] += 1
        now["t"] += 60.0
        if ticks["n"] >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "_build_runner", clocked_build)
    monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(fake_sleep))

    assert (
        main(
            [
                "loop",
                "--topic",
                TOPIC,
                "--vault",
                str(template_vault),
                "--no-arena",
                "--fake-scalar",
                "0.61",
                "--interval",
                "0",
                "--observe-quiet",
                "1",
            ]
        )
        == 0
    )

    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None, "the watcher never observed"
    assert state.last_scalar == 0.61, "a library's sleep must not end the watch early"
    assert ticks["n"] == 3, "only the watcher's own sleeps count as ticks"


# ---------------------------------------------------------------------------
# The switch on the command line
# ---------------------------------------------------------------------------


def _loop(vault: Path, *flags: str, topic: str = TOPIC) -> list[str]:
    return ["improve", "loop", "--topic", topic, "--vault", str(vault), *flags]


def _said(capsys: pytest.CaptureFixture[str]) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def _stored_switch(vault: Path) -> str:
    return (vault / autonomy_path(TOPIC)).read_text(encoding="utf-8")


def test_a_persons_switch_on_makes_one_commit_and_says_the_next_cycle_and_the_bill(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git_commit_count(template_vault)

    assert main(_loop(template_vault, "--autonomy", "on")) == 0

    said = _said(capsys)
    assert git_commit_count(template_vault) == before + 1
    assert '"on"' in _stored_switch(template_vault)
    assert TOPIC in said and "next cycle" in said and "bill" in said, said


def test_a_switch_off_says_no_unattended_work_touches_the_topic(
    switched_on: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(_loop(switched_on, "--autonomy", "off")) == 0

    said = _said(capsys)
    assert '"off"' in _stored_switch(switched_on)
    assert "off" in said and "cycle" not in said, said


def test_a_switch_to_the_state_a_topic_already_reads_makes_no_commit(
    switched_on: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git_commit_count(switched_on)

    assert main(_loop(switched_on, "--autonomy", "on")) == 0

    assert git_commit_count(switched_on) == before
    assert "already reads" in _said(capsys)


@pytest.mark.parametrize(
    "stored",
    ['{ "schema_version": 1, "state": ', '{"schema_version": 2, "state": "on"}'],
    ids=["not-json", "unknown-schema-version"],
)
def test_a_switch_over_a_record_that_cannot_be_read_exits_1_and_leaves_its_bytes(
    stored: str, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    record = template_vault / autonomy_path(TOPIC)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(stored, encoding="utf-8")
    run_git(template_vault, "add", "--", autonomy_path(TOPIC))
    run_git(template_vault, "commit", "-q", "-m", "store the switch by hand")
    before = (git_commit_count(template_vault), stored)

    assert main(_loop(template_vault, "--autonomy", "on")) == 1

    assert "RECORD_UNREADABLE" in _said(capsys)
    assert (git_commit_count(template_vault), _stored_switch(template_vault)) == before


def test_a_switch_of_a_topic_the_vault_does_not_hold_exits_1_naming_the_code(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(_loop(template_vault, "--autonomy", "on", topic="no-such-topic")) == 1

    assert "TOPIC_NOT_FOUND" in _said(capsys)


def test_a_switch_the_operation_refuses_as_access_denied_exits_6_with_its_fix(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuses(*_args: object, **_kwargs: object) -> None:
        raise KnoticaError(ErrorCode.ACCESS_DENIED, "not a person's call", fix="ask a person")

    monkeypatch.setattr("knotica.cli.loop.switch_autonomy", refuses)

    assert main(_loop(template_vault, "--autonomy", "on")) == 6

    assert "knotica loop: ACCESS_DENIED: not a person's call ask a person" in _said(capsys)


def test_a_switch_builds_no_runner_and_takes_no_eval_flag_with_it(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("knotica.cli.loop._build_runner", lambda *a: pytest.fail("built"))

    assert main(_loop(template_vault, "--autonomy", "off")) == 0

    for other_mode in ("--once", "--mark-observed"):
        with pytest.raises(SystemExit) as misuse:
            main(_loop(template_vault, "--autonomy", "on", other_mode))
        assert misuse.value.code == 2
    with pytest.raises(SystemExit) as misuse:
        main(_loop(template_vault, "--autonomy", "maybe"))
    assert misuse.value.code == 2


# ---------------------------------------------------------------------------
# A refusal at the entry of a one-call mode is a line and an exit status, not a traceback
# ---------------------------------------------------------------------------

REFUSAL = KnoticaError(
    ErrorCode.WRITER_FLOOR, "the vault needs a newer build", fix="Update knotica."
)
ONE_CALL_MODES = [
    pytest.param(("--once",), "knotica.cli.loop._tick", id="once"),
    pytest.param(("--set-baseline", "0.5"), "knotica.core.loop.LoopRunner.set_baseline", id="set"),
    pytest.param(
        ("--baseline-policy", "best"),
        "knotica.core.loop.LoopRunner.set_baseline_policy",
        id="policy",
    ),
    pytest.param(
        ("--rebaseline", "best"), "knotica.core.loop.LoopRunner.rebaseline", id="rebaseline"
    ),
    pytest.param(("--mark-observed",), "knotica.core.loop.LoopRunner.mark_observed", id="observed"),
]


@pytest.mark.parametrize(("flags", "refused_call"), ONE_CALL_MODES)
def test_a_refusal_at_the_entry_of_a_one_call_mode_says_its_code_and_fix_and_exits_1(
    flags: tuple[str, ...],
    refused_call: str,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def refuses(*_args: object, **_kwargs: object) -> None:
        raise REFUSAL

    monkeypatch.setattr(refused_call, refuses)

    assert main(_loop(template_vault, *flags)) == 1

    err = capsys.readouterr().err
    assert "knotica loop: WRITER_FLOOR: the vault needs a newer build Update knotica." in err
    assert "Traceback" not in err


def test_an_error_that_is_not_knoticas_still_escapes_a_one_call_mode(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def breaks(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("a defect")

    monkeypatch.setattr("knotica.cli.loop._tick", breaks)

    with pytest.raises(RuntimeError):
        main(_loop(template_vault, "--once"))


# ---------------------------------------------------------------------------
# The watcher is held to the switch and to the code on disk
# ---------------------------------------------------------------------------


class _Watch:
    """One watcher run: how it ended, what it slept between, and the ticks it made."""

    def __init__(self, vault: Path, monkeypatch: pytest.MonkeyPatch, *, max_sleeps: int) -> None:
        import knotica.cli.loop as loop_cli

        self.slept = 0
        self.ticks = 0
        self.between: Callable[[int], None] = lambda _n: None

        def sleep(_seconds: float) -> None:
            self.slept += 1
            self.between(self.slept)
            if self.slept >= max_sleeps:
                raise KeyboardInterrupt

        def tick(_runner: object, observe: bool) -> bool:
            self.ticks += 1
            return False

        monkeypatch.setattr(loop_cli, "time", LoopOnlyTime(sleep))
        monkeypatch.setattr(loop_cli, "_tick", tick)
        self.vault = vault

    def run(self) -> int:
        return main(_loop(self.vault, "--no-observe", "--interval", "0"))


def _fingerprints(monkeypatch: pytest.MonkeyPatch, *readings: str) -> None:
    remaining = list(readings)

    def read(_package_dir: Path) -> str:
        assert remaining, f"the code was fingerprinted more than {len(readings)} times"
        return remaining.pop(0)

    monkeypatch.setattr(code_freshness, "fingerprint_of", read)


def test_the_watcher_on_a_topic_switched_off_ends_at_once_with_one_line_and_no_heartbeat(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git_commit_count(template_vault)
    watch = _Watch(template_vault, monkeypatch, max_sleeps=3)

    assert watch.run() == 1

    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1, lines
    assert TOPIC in lines[0]
    assert (
        f"knotica improve loop --topic {TOPIC} --vault {template_vault} --autonomy on" in lines[0]
    )
    assert (watch.slept, watch.ticks) == (0, 0)
    assert git_commit_count(template_vault) == before
    assert not read_runner_liveness(template_vault, TOPIC)["alive"]
    assert not (template_vault / ".knotica" / "locks").exists()


def test_the_watcher_on_a_topic_whose_switch_cannot_be_read_ends_as_on_an_off_one(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record = template_vault / autonomy_path(TOPIC)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text('{"schema_version": 1, "state": ', encoding="utf-8")
    run_git(template_vault, "add", "--", autonomy_path(TOPIC))
    run_git(template_vault, "commit", "-q", "-m", "store the switch by hand")
    watch = _Watch(template_vault, monkeypatch, max_sleeps=3)

    assert watch.run() == 1

    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert (watch.slept, watch.ticks) == (0, 0)


def test_the_watcher_on_a_vault_whose_switch_cannot_be_read_at_all_ends_with_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    watch = _Watch(tmp_path, monkeypatch, max_sleeps=3)

    assert watch.run() == 1

    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert (watch.slept, watch.ticks) == (0, 0)


def test_a_topic_switched_off_between_two_ticks_ends_the_watcher_at_the_next_one(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    watch = _Watch(switched_on, monkeypatch, max_sleeps=5)
    watch.between = lambda n: _switch(switched_on, "off") if n == 1 else None

    assert watch.run() == 1

    assert (watch.slept, watch.ticks) == (1, 1)
    assert "--autonomy on" in capsys.readouterr().err
    assert not read_runner_liveness(switched_on, TOPIC)["alive"]


def test_the_watcher_ends_with_75_when_the_same_changed_code_is_read_at_two_ticks_in_a_row(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fingerprints(monkeypatch, "start", "start", "new", "new")
    watch = _Watch(switched_on, monkeypatch, max_sleeps=9)

    assert watch.run() == code_freshness.CODE_CHANGED_EXIT_STATUS

    err = capsys.readouterr().err
    assert (watch.slept, watch.ticks) == (2, 2), "it ended inside a tick or a tick late"
    assert "start the watcher again" in err
    assert not read_runner_liveness(switched_on, TOPIC)["alive"]


@pytest.mark.parametrize(("raised", "ends"), [(REFUSAL, True), (RuntimeError("a defect"), False)])
def test_a_refusal_in_the_watchers_tick_ends_it_cleanly_and_a_defect_escapes(
    raised: Exception,
    ends: bool,
    switched_on: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    watch = _Watch(switched_on, monkeypatch, max_sleeps=5)

    def raises(_runner: object, observe: bool) -> bool:
        raise raised

    monkeypatch.setattr("knotica.cli.loop._tick", raises)
    if not ends:
        with pytest.raises(RuntimeError):
            watch.run()
        return

    assert watch.run() == 1

    err = capsys.readouterr().err
    assert "WRITER_FLOOR: the vault needs a newer build" in err
    assert "Traceback" not in err
    assert watch.slept == 0
    assert not read_runner_liveness(switched_on, TOPIC)["alive"]


def test_the_watcher_goes_on_when_a_changed_reading_is_not_repeated(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fingerprints(monkeypatch, "start", "start", "new", "start", "start")
    watch = _Watch(switched_on, monkeypatch, max_sleeps=4)

    assert watch.run() == 0
    assert watch.ticks == 4


def test_the_watcher_probes_the_code_before_it_reads_the_switch(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fingerprints(monkeypatch, "start", "new", "new")
    watch = _Watch(switched_on, monkeypatch, max_sleeps=5)
    watch.between = lambda n: _switch(switched_on, "off") if n == 1 else None

    assert watch.run() == code_freshness.CODE_CHANGED_EXIT_STATUS


def test_one_pass_runs_on_a_topic_switched_off_and_never_reads_the_code(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(code_freshness, "fingerprint_of", lambda _dir: pytest.fail("read"))

    assert main(_loop(template_vault, "--once", "--no-arena", "--fake-scalar", "0.6")) == 0
