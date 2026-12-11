"""Acceptance: measuring a topic's noise never moves the gate, the history or the loop.

A repeat run's evaluations are not readings: they add no line to the metrics history,
no per-generation manifest, nothing to the loop's state and no generation; no gate and
no re-freeze of the baseline reads them; and a loop pass that finds only the
measurement's commit since it last observed has nothing to evaluate. These scenarios
take a topic the loop has observed once, measure it, and read the vault and the status
from the outside.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.bands import gate, measure
from drivers.evaluations import (
    EVAL_RUNS_FOLDER,
    LOOP_STATE_FILE,
    METRICS_FILE,
    command_text,
    commit_unrelated_change,
    golden_questions,
    improve_loop,
    loop_pass,
    metrics_lines,
    seed_golden_set,
    tracked_tree,
)
from drivers.scripted_models import ScriptedModels, steady, wobbling

REPEATS = 5


@pytest.fixture
def observed_topic(vault_config: Path, template_vault: Path) -> ScriptedModels:
    """A topic whose first loop pass recorded a reading of a steady, modest grade."""
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models = ScriptedModels(steady(questions, 0.5))
    first = loop_pass(models, template_vault, "--no-arena")
    assert first.exit_code == 0, command_text(first)
    assert len(metrics_lines(template_vault)) == 1
    models.script = wobbling(questions)
    return models


def test_a_repeat_run_adds_nothing_to_the_metrics_history_the_manifests_or_the_loop_state(
    observed_topic: ScriptedModels, template_vault: Path
) -> None:
    watched = (METRICS_FILE, EVAL_RUNS_FOLDER, LOOP_STATE_FILE)
    before = {path: tracked_tree(template_vault, path) for path in watched}

    measure(observed_topic, template_vault, REPEATS)

    assert {path: tracked_tree(template_vault, path) for path in watched} == before


def test_the_gate_reads_the_last_recorded_scalar_after_a_measurement_that_scored_higher(
    observed_topic: ScriptedModels, template_vault: Path
) -> None:
    before = gate()

    measure(observed_topic, template_vault, REPEATS)

    after = gate()
    assert (after["state"], after["baseline"], after["last_scalar"]) == (
        before["state"],
        before["baseline"],
        before["last_scalar"],
    )
    assert after["baseline_unreachable"] == before["baseline_unreachable"]


def test_the_first_pass_after_a_repeat_run_records_the_generation_it_would_have_recorded_anyway(
    observed_topic: ScriptedModels, template_vault: Path
) -> None:
    measure(observed_topic, template_vault, REPEATS)
    commit_unrelated_change(template_vault, "after-the-measurement")

    second = loop_pass(observed_topic, template_vault, "--no-arena")

    assert second.exit_code in (0, 1), command_text(second)
    assert [line["generation"] for line in metrics_lines(template_vault)] == [1, 2]


def test_a_pass_that_finds_only_a_measurements_commit_since_it_last_observed_evaluates_nothing(
    observed_topic: ScriptedModels, template_vault: Path
) -> None:
    measure(observed_topic, template_vault, REPEATS)
    observed_topic.reset_ledger()

    loop_pass(observed_topic, template_vault, "--no-arena")

    assert observed_topic.total_requests() == 0, observed_topic.ledgers
    assert len(metrics_lines(template_vault)) == 1


@pytest.mark.parametrize("mode", ["best", "latest"])
def test_re_freezing_the_baseline_from_history_never_takes_a_measurements_scalar(
    mode: str, observed_topic: ScriptedModels, template_vault: Path
) -> None:
    recorded = metrics_lines(template_vault)[-1]["scalar"]
    measurement = measure(observed_topic, template_vault, REPEATS)
    assert max(float(run["scalar"]) for run in measurement.record["runs"]) > recorded, (
        "the measurement must score above the recorded reading for this scenario to bite"
    )

    refrozen = improve_loop(observed_topic, template_vault, "--rebaseline", mode)

    assert refrozen.exit_code == 0, command_text(refrozen)
    assert gate()["baseline"] == pytest.approx(recorded)
