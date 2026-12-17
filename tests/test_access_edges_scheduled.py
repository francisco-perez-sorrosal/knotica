"""The scheduled pass: decided afresh at each tick, by the service's tick and the watcher's.

A policy that withholds the operate class refuses the tick in one line and builds no runner,
while the schedule itself goes on; the next tick decides again.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pytest

import knotica.cli.loop as loop_cli
import knotica.service.manager as service_manager
from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"

WITHHOLDING_THE_PASS = Policy(
    {"human": frozenset(CLASSES), "policy": frozenset(CLASSES) - {"operate"}}
)


@pytest.fixture
def switched_on(template_vault: Path) -> Path:
    """A vault whose topic a person switched on: the watcher may tick on it."""
    switch_autonomy(
        LocalFSStore(template_vault),
        template_vault,
        topic=TOPIC,
        state="on",
        principal=Principal("human", "owner", "cli"),
    )
    return template_vault


class _IdleRunner:
    """A loop runner that observes nothing and has no candidate to gate."""

    def observe_default(self) -> Any:
        return type("Idle", (), {"acted": False})()

    poll_once = observe_default


@pytest.fixture
def built_runners(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The loop's runner factory made to note each build and hand back an idle runner."""
    builds: list[dict[str, Any]] = []

    def _build(*args: Any, **kwargs: Any) -> _IdleRunner:
        builds.append(kwargs)
        return _IdleRunner()

    monkeypatch.setattr("knotica.core.loop.build_loop_runner", _build)
    return builds


def test_the_service_tick_a_policy_withholds_prints_one_line_and_builds_no_runner_then_decides_again(
    template_vault: Path,
    built_runners: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    for _ in range(2):
        service_manager._default_run_topic(template_vault, TOPIC, policy=WITHHOLDING_THE_PASS)

    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 2, lines
    assert all(word in line for line in lines for word in ("loop pass", "operate", "policy"))
    assert built_runners == []

    service_manager._default_run_topic(template_vault, TOPIC)
    assert len(built_runners) == 1, "the next tick decides afresh, under the shipped policy"
    assert capsys.readouterr().err == ""


def _watch_for(
    ticks: int,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    policy: Policy | None = None,
) -> list[str]:
    """Run the watcher for ``ticks`` iterations; return what each tick did to the runner."""
    ran: list[str] = []
    slept: list[float] = []

    def _sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) >= ticks:
            raise KeyboardInterrupt

    clock = type("Clock", (), {"sleep": staticmethod(_sleep)})
    monkeypatch.setattr(loop_cli, "time", clock)
    monkeypatch.setattr(loop_cli, "_tick", lambda runner, observe: ran.append("tick") or False)
    monkeypatch.setattr(loop_cli, "_refresh_runner", lambda runner, cadence, *_: (runner, cadence))
    args = argparse.Namespace(interval=0.2, topic=TOPIC, no_observe=False, no_arena=False)
    kwargs = {} if policy is None else {"policy": policy}
    watching = loop_cli._watch(_IdleRunner(), args, vault, **kwargs)  # type: ignore[arg-type]
    assert watching == 0
    return ran


def test_the_watcher_tick_a_policy_withholds_prints_one_line_and_skips_the_tick_while_the_schedule_goes_on(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran = _watch_for(3, switched_on, monkeypatch, policy=WITHHOLDING_THE_PASS)

    assert ran == [], "a refused tick must not touch the runner"
    refusals = [line for line in capsys.readouterr().err.splitlines() if "loop pass" in line]
    assert len(refusals) == 3, "each tick decides afresh and prints its own line"
    assert all(word in refusals[0] for word in ("operate", "policy"))


def test_the_watcher_runs_every_tick_under_the_shipped_policy(
    switched_on: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _watch_for(3, switched_on, monkeypatch) == ["tick", "tick", "tick"]
    assert "loop pass" not in capsys.readouterr().err
