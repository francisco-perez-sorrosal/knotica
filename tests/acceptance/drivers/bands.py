"""Measure a topic's noise, put measurements into use, and read the band back.

Bound to the names the specification fixes: ``improve eval --repeats`` with
``--confirm-usd`` on the command line; ``adopt_band`` of ``loop`` through the
``improve`` lane over MCP, with ``measurements``, ``baseline_from`` and the three
multiples; ``improve loop --adopt-band`` with ``--baseline-from`` and the three
multiple flags. The band is read back from ``wiki_status``. Every evaluation talks to
the model stand-in of ``drivers.scripted_models``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.entry_points import Declaration, McpResult, _data
from drivers.evaluations import (
    CliRun,
    command_text,
    golden_questions,
    improve_loop,
    loop_call,
    loop_pass,
    repeat_run,
    seed_golden_set,
    summary,
)
from drivers.noise_records import read_record
from drivers.scripted_models import ScriptedModels, steady, wobbling
from support.vault import run_git

#: A confirmed amount no scripted run comes near: the stand-in's requests cost cents.
GENEROUS_USD = "50"

DEFAULT_MULTIPLES = {"better": 2, "worse": 2, "alarm": 3}


@dataclass(frozen=True)
class Measurement:
    measurement_id: str
    record_path: str
    record: dict[str, Any]


def measure(models: ScriptedModels, vault: Path, repeats: int = 5, *extra: str) -> Measurement:
    """Record one measurement of ``repeats`` repeats, confirmed generously; it must succeed."""
    run = repeat_run(models, repeats, *extra, confirm_usd=GENEROUS_USD)
    assert run.exit_code == 0, f"the repeat run did not complete:\n{command_text(run)}"
    output = run.json()
    record_path = str(output["record_path"])
    return Measurement(str(output["measurement_id"]), record_path, read_record(vault, record_path))


# ---------------------------------------------------------------------------
# Putting measurements into use
# ---------------------------------------------------------------------------


def adopt_over_mcp(
    measurement_ids: Sequence[str],
    *,
    baseline_from: str | None = None,
    declaration: Declaration | None = None,
    **multiples: float,
) -> McpResult:
    """``adopt_band`` of ``loop``; ``multiples`` take ``better``, ``worse`` and ``alarm``."""
    arguments: dict[str, Any] = {
        "loop_action": "adopt_band",
        "measurements": ",".join(measurement_ids),
    }
    if baseline_from is not None:
        arguments["baseline_from"] = baseline_from
    for name, value in multiples.items():
        arguments[f"{name}_multiple"] = value
    result = loop_call(arguments, declaration)
    assert isinstance(result, McpResult)
    return result


def adopt_from_cli(
    models: ScriptedModels,
    vault: Path,
    measurement_ids: Sequence[str],
    *flags: str,
    declaration: Declaration | None = None,
) -> CliRun:
    """``improve loop --adopt-band <ids...>`` with any further flags."""
    return improve_loop(
        models, vault, "--adopt-band", *measurement_ids, *flags, declaration=declaration
    )


def band_returned(result: McpResult) -> dict[str, Any]:
    """The band an ``adopt_band`` call says is now in use."""
    assert not result.is_error, result.payload
    data = _data(result.payload)
    band = data.get("band", data)
    assert isinstance(band, dict), data
    return band


def error_of(result: McpResult) -> dict[str, Any]:
    if not result.is_error or not isinstance(result.payload, dict):
        return {}
    error = result.payload.get("error", {})
    return error if isinstance(error, dict) else {}


# ---------------------------------------------------------------------------
# Reading the gate back
# ---------------------------------------------------------------------------


def gate() -> dict[str, Any]:
    return dict(summary()["gate"])


def gate_band() -> dict[str, Any]:
    return dict(gate()["band"])


def standard_error(spread: float, baseline_runs: int = 1, reading_runs: int = 1) -> float:
    """The standard error of comparing a reading with a baseline, under a band of ``spread``."""
    return spread * math.sqrt(1 / reading_runs + 1 / baseline_runs)


def tracked_state(vault: Path) -> tuple[str, str]:
    """Every commit on any ref, and the working tree's status: what a refusal must not change."""
    return (
        run_git(vault, "rev-list", "--all"),
        run_git(vault, "status", "--porcelain", "--untracked-files=all"),
    )


# ---------------------------------------------------------------------------
# A topic with a band in use
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BandedTopic:
    """A topic whose first pass froze ``reading`` as its baseline, with a band of ``spread``."""

    questions: list[str]
    reading: float
    spread: float
    measurement: Measurement


def measured_topic(
    models: ScriptedModels, vault: Path, *, pass_grade: float = 0.9, repeats: int = 5
) -> tuple[list[str], float, Measurement]:
    """Seed a golden set, let a first pass freeze its reading, then measure the noise.

    The pass is graded steadily at ``pass_grade``; the repeats wobble. The script is left
    steady again, so a later pass on an unchanged corpus reads the same scalar.
    """
    questions = golden_questions()
    seed_golden_set(vault, questions)
    models.script = steady(questions, pass_grade)
    first = loop_pass(models, vault, "--no-arena")
    assert first.exit_code == 0, f"the first pass did not freeze a baseline:\n{command_text(first)}"
    reading = float(gate()["last_scalar"])
    models.script = wobbling(questions)
    measurement = measure(models, vault, repeats)
    models.script = steady(questions, pass_grade)
    return questions, reading, measurement


def banded_topic(models: ScriptedModels, vault: Path, **multiples: float) -> BandedTopic:
    """A measured topic whose measurement a person put into use, keeping the baseline."""
    questions, reading, measurement = measured_topic(models, vault)
    band = band_returned(adopt_over_mcp([measurement.measurement_id], **multiples))
    assert band.get("state") == "in_use", band
    return BandedTopic(questions, reading, float(band["spread"]), measurement)


def set_baseline_from_cli(models: ScriptedModels, vault: Path, scalar: float) -> CliRun:
    return improve_loop(models, vault, "--set-baseline", repr(scalar))


def golden_set_replaced(models: ScriptedModels, vault: Path, questions: Sequence[str]) -> list[str]:
    """Replace the topic's frozen golden set and commit it; nothing else is done.

    No pass re-freezes and nobody sets the baseline again: the golden set in force is
    simply no longer the one a band was measured on. The script now grades the new set.
    """
    revised = [f"{question} (revised)" for question in questions]
    seed_golden_set(vault, revised, "replace the golden set")
    models.script = steady(revised, 0.9)
    return revised


def take_band_out_of_use_over_mcp(
    declaration: Declaration | None = None, **extra: Any
) -> McpResult:
    """``adopt_band`` naming the single id ``none``, with any further arguments."""
    result = loop_call({"loop_action": "adopt_band", "measurements": "none", **extra}, declaration)
    assert isinstance(result, McpResult)
    return result
