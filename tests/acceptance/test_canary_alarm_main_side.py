"""Acceptance: the alarm's main side compares answers, and the reasons a look on it stays unarmed.

The alarm fires when the canary falls beyond its noise while the main set's answers rose
or held. Its main side compares the answer quality of the main reading paired with the
look against the main baseline's, under the main band's spread in answer-quality units,
each number derived from records every evaluation and measurement already stores: a
metrics line's two grades, the evaluation line that holds a one-run baseline, or the
kept repeats of the measurements a mean baseline was taken from. A change to the main
scalar that leaves the answers as they were neither fires nor silences it. These
scenarios move the main side under an armed canary and read what each look recorded.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drivers.bands import gate_band, golden_set_replaced
from drivers.canary_acts import canary_report
from drivers.canary_sets import commit_paths_removed
from drivers.canary_world import (
    FALLEN,
    World,
    armed_world,
    configure,
    higher_generation,
    look,
    no_discovery_on_regression,
    with_golden,
)
from drivers.evaluations import LOOP_STATE_FILE, loop_state, metrics_lines
from drivers.scripted_models import ANSWERER_MODEL, ScriptedModels, Usage

#: The weight answer quality carries in the main scalar.
QUALITY_WEIGHT = 0.85

#: Tokens per answer far past the topic's frozen budget, so the main scalar's cost factor
#: falls to its floor while the answers and their grades stay as they were.
COSTLY_ANSWERS = Usage(4_000, 2_000)


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def armed(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return armed_world(models, template_vault)


def answer_quality(line: dict[str, Any]) -> float:
    """A metrics line's answer quality, from the means of its two grades."""
    components = line["components"]
    return 0.7 * float(components["qa_accuracy"]) + 0.3 * float(components["citation_validity"])


def mean_quality_of_repeats(record: dict[str, Any]) -> float:
    """The mean over a measurement's kept repeats of each repeat's mean question quality."""
    by_repeat = zip(*(question["scores"] for question in record["per_question"]), strict=True)
    means = [sum(float(s["quality"]) for s in scores) / len(scores) for scores in by_repeat]
    return sum(means) / len(means)


def unarmed_reason(record: dict[str, Any]) -> tuple[str, str]:
    return (record["alarm"]["state"], record["alarm"].get("reason"))


# ---------------------------------------------------------------------------
# What a decided look records
# ---------------------------------------------------------------------------


def test_a_fired_look_records_both_sides_and_the_commit_both_baselines_were_taken_at(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, FALLEN)

    alarm, report = record["alarm"], canary_report()
    assert alarm["state"] == "fired", alarm
    assert armed.main_commit in str(alarm["baseline_corpus_ref"]), alarm
    assert alarm["adopted_at"] == report["band"]["adopted_at"]
    assert (alarm["scalar"], alarm["verdict"]) == (record["scalar"], "worse")
    assert alarm["baseline"] == pytest.approx(report["baseline"])
    assert (alarm["baseline_runs"], alarm["spread"]) == (5, report["band"]["spread"])
    assert {"generation", "answer_quality", "baseline", "baseline_runs", "spread", "verdict",
            "word"} <= set(alarm["main"]), alarm["main"]  # fmt: skip


# ---------------------------------------------------------------------------
# The main side's three numbers, and its word
# ---------------------------------------------------------------------------


@pytest.fixture
def main_fell(
    models: ScriptedModels, armed: World, vault_config: Path, template_vault: Path
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A canary look paired with a later main reading whose answers were all graded zero."""
    no_discovery_on_regression(vault_config)
    baseline_line = metrics_lines(template_vault)[-1]
    paired_line = higher_generation(models, armed, template_vault, main_grade=0.0)
    record = look(models, armed, template_vault, FALLEN)
    assert record["paired_generation"] == paired_line["generation"], record
    return record, paired_line, baseline_line


def test_the_main_side_takes_its_three_numbers_from_the_stored_records(
    main_fell: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    record, paired_line, baseline_line = main_fell

    main = record["alarm"]["main"]
    assert main["answer_quality"] == pytest.approx(answer_quality(paired_line))
    assert main["baseline"] == pytest.approx(answer_quality(baseline_line))
    assert main["baseline_runs"] == 1
    assert main["spread"] == pytest.approx(float(gate_band()["spread"]) / QUALITY_WEIGHT)


def test_a_look_whose_main_answers_fell_beyond_the_main_band_is_quiet_and_says_fell(
    main_fell: tuple[dict[str, Any], dict[str, Any], dict[str, Any]],
) -> None:
    record, _, _ = main_fell

    alarm = record["alarm"]
    assert (alarm["state"], alarm["main"]["verdict"], alarm["main"]["word"]) == (
        "quiet",
        "worse",
        "fell",
    )


def test_a_look_that_falls_while_the_main_answers_rose_fires_and_says_rose(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = armed_world(models, template_vault, main_grade=0.3)
    higher_generation(models, world, template_vault, main_grade=1.0)

    record = look(models, world, template_vault, FALLEN)

    alarm = record["alarm"]
    assert (alarm["state"], alarm["main"]["verdict"], alarm["main"]["word"]) == (
        "fired",
        "better",
        "rose",
    )


def test_a_main_scalar_lowered_by_token_cost_alone_leaves_the_main_side_held_and_the_alarm_fires(
    models: ScriptedModels, armed: World, vault_config: Path, template_vault: Path
) -> None:
    no_discovery_on_regression(vault_config)
    baseline_line = metrics_lines(template_vault)[-1]
    costly = higher_generation(models, armed, template_vault, answerer_usage=COSTLY_ANSWERS)
    assert float(costly["scalar"]) < float(baseline_line["scalar"]) / 2, (costly, baseline_line)

    record = look(models, armed, template_vault, FALLEN)

    main = record["alarm"]["main"]
    assert (record["alarm"]["state"], main["word"]) == ("fired", "held"), record["alarm"]
    assert main["answer_quality"] == pytest.approx(main["baseline"])


def test_a_mean_main_baseline_is_compared_as_the_mean_quality_of_its_kept_repeats(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = armed_world(models, template_vault, main_baseline_from="mean")

    record = look(models, world, template_vault, FALLEN)

    main = record["alarm"]["main"]
    assert main["baseline"] == pytest.approx(mean_quality_of_repeats(world.main_measurement.record))
    assert main["baseline_runs"] == len(world.main_measurement.record["runs"])


# ---------------------------------------------------------------------------
# A look the main side cannot decide
# ---------------------------------------------------------------------------


def test_a_look_on_another_instrument_than_the_canary_baseline_is_unarmed_reading_mismatch(
    models: ScriptedModels, armed: World, vault_config: Path, template_vault: Path
) -> None:
    configure(vault_config, f'[models]\njudge = "{ANSWERER_MODEL}"')

    record = look(models, armed, template_vault, FALLEN)

    assert unarmed_reason(record) == ("unarmed", "reading-mismatch")


def test_a_look_on_a_topic_whose_stored_main_baseline_is_gone_is_unarmed_main_no_baseline(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    commit_paths_removed(template_vault, LOOP_STATE_FILE, message="remove the loop state by hand")

    record = look(models, armed, template_vault, FALLEN)

    assert unarmed_reason(record) == ("unarmed", "main-no-baseline")


def test_a_look_paired_with_a_main_reading_on_another_golden_set_is_unarmed_main_baseline_mismatch(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    revised = golden_set_replaced(models, template_vault, armed.golden)
    higher_generation(models, with_golden(armed, revised), template_vault)
    assert armed.main_commit in str(loop_state(template_vault).get("baseline_corpus_ref"))

    record = look(models, armed, template_vault, FALLEN)

    assert unarmed_reason(record) == ("unarmed", "main-baseline-mismatch")


def test_a_look_whose_mean_main_baseline_has_lost_a_measurement_record_is_unarmed(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = armed_world(models, template_vault, main_baseline_from="mean")
    commit_paths_removed(template_vault, world.main_measurement.record_path)

    record = look(models, world, template_vault, FALLEN)

    assert unarmed_reason(record) == ("unarmed", "main-no-baseline-quality")
