"""Run the replay over a vault's history and read what it answers.

The replay is a command of the command line that writes nothing and any principal may run. It
runs here in this process, through the command line's own entry function, with the model client
replaced by the stand-in of ``drivers.scripted_models``: no request can leave, and each one that
is tried is counted. ``replay_argv`` is the one place that spells the command and its flags.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.entry_points import Declaration
from drivers.evaluations import CliRun, run_knotica
from drivers.floors_answers import Replay, Verdict, read_replays
from drivers.floors_world import Edit, head, plant
from drivers.scripted_models import ScriptedModels
from drivers.session_protocol import HEAVY_PACKAGES, _LEAN_CHILD
from drivers.session_world import TOPIC, VAULT


def replay_argv(
    *, topic: str | None, vault: str | None, seed: str | None, as_json: bool
) -> list[str]:
    """The words after ``knotica`` that ask for a replay of ``vault`` (``None``: the configured
    default) for ``topic`` (``None``: every topic), drawing an audit list with ``seed``."""
    argv = ["improve", "floors", "replay"]
    for flag, value in (("--topic", topic), ("--vault", vault), ("--seed", seed)):
        if value is not None:
            argv += [flag, value]
    if as_json:
        argv.append("--json")
    return argv


@dataclass(frozen=True)
class Ran:
    run: CliRun
    model_requests: int


def run_replay(
    *,
    topic: str | None = TOPIC,
    vault: str | None = VAULT,
    seed: str | None = None,
    as_json: bool = True,
    declaration: Declaration | None = None,
) -> Ran:
    models = ScriptedModels({})
    argv = replay_argv(topic=topic, vault=vault, seed=seed, as_json=as_json)
    run = run_knotica(models, *argv, declaration=declaration)
    return Ran(run, sum(ledger.requests for ledger in models.ledgers.values()))


def replayed(*, topic: str = TOPIC, vault: str = VAULT, seed: str | None = None) -> Replay:
    """The replay of one topic, which must complete with status 0."""
    ran = run_replay(topic=topic, vault=vault, seed=seed)
    return read_replays(_completed(ran.run))[topic]


def replayed_with_no_topic(*, vault: str = VAULT) -> dict[str, Replay]:
    """The replay of a vault with no topic named: one for each topic it covers."""
    return read_replays(_completed(run_replay(topic=None, vault=vault).run))


def printed(*, topic: str | None = TOPIC, vault: str = VAULT, seed: str | None = None) -> str:
    """What the replay prints for a person, which must complete with status 0."""
    run = run_replay(topic=topic, vault=vault, seed=seed, as_json=False).run
    assert run.exit_code == 0, f"the replay ended with {run.exit_code}: {run.stderr}"
    return run.stdout


def _completed(run: CliRun) -> dict[str, Any]:
    assert run.exit_code == 0, f"the replay ended with {run.exit_code}: {run.stdout}{run.stderr}"
    return dict(json.loads(run.stdout))


def verdict_of(vault: Path, edit: Edit, *, topic: str = TOPIC) -> Verdict:
    """Plant ``edit`` as one commit on the default branch; the verdict the replay gives it."""
    commit = plant(vault, edit)
    return replayed(topic=topic).of(commit)


def verdict_at_the_tip(vault: Path, *, topic: str = TOPIC) -> Verdict:
    return replayed(topic=topic).of(head(vault))


def replay_unit() -> str:
    """The replay's name in the census of the reference: ``cli: <command>``."""
    argv = replay_argv(topic=None, vault=None, seed=None, as_json=False)
    return "cli: " + " ".join(argv)


def replay_on_the_lean_installation() -> tuple[int, str, list[str]]:
    """The replay in a child where no package of the ``evals`` extra can be imported: its exit
    status, what it printed, and the heavy packages it loaded."""
    argv = replay_argv(topic=TOPIC, vault=VAULT, seed=None, as_json=True)
    done = subprocess.run(
        [sys.executable, "-c", _LEAN_CHILD, json.dumps(HEAVY_PACKAGES), *argv],
        capture_output=True,
        text=True,
        env={**os.environ, "NO_COLOR": "1"},
        timeout=180,
    )
    marker = done.stderr.rsplit("LOADED ", 1)
    loaded = json.loads(marker[1].splitlines()[0]) if len(marker) == 2 else ["unknown"]
    return done.returncode, done.stdout, loaded
