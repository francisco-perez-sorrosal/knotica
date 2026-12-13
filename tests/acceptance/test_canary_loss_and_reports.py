"""Acceptance: the conservative loss figure a look records and shows, and what each report prints.

A scored look with the canary's band and baseline in use records two loss figures: the
central one, from the band's spread, and the conservative one, from the band's one-sided
95% upper bound stored when the band was put into use. That bound is the same for the
same measurements on every adoption, and, when the independence check over the pooled
repeats failed, it is the spread of runs' chi-square bound. The one loss figure a report
or a canary act's output shows is the conservative one. These scenarios also read the
canary's lines in the tables, the one-topic summary's measurements and the nudge.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from drivers.canary_acts import (
    NO_MODEL,
    adopted,
    attention_alarm,
    canary_report,
    evaluate,
    measured,
    metrics_canary,
    printed,
    record_at,
)
from drivers.canary_sets import canary_questions, commit_canary
from drivers.canary_world import (
    CANARY_MEAN,
    FALLEN,
    World,
    armed_world,
    canary_world,
    grade_canary,
    look,
    repeat_canary,
)
from drivers.entry_points import TOPIC
from drivers.evaluations import command_text, eval_table, run_knotica
from drivers.scripted_models import ScriptedModels, steady

#: The one-sided normal quantile of probability 0.8 the loss figures add to the multiple.
Z_POWER = 0.8416

#: The 5th percentile of the chi-square distribution with 4 degrees of freedom (5 repeats).
CHI_SQUARE_5TH_4 = 0.710723

CENTRAL = {"detectable_loss", "detectable_loss_questions"}


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def armed(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return armed_world(models, template_vault)


def keys_in(value: Any) -> set[str]:
    """Every key of every object nested in ``value``."""
    if isinstance(value, dict):
        return set(value).union(*(keys_in(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(keys_in(item) for item in value))
    return set()


def _canary_table(models: ScriptedModels) -> str:
    run = run_knotica(
        models, "improve", "eval", "--topic", TOPIC, "--canary", "--confirm-usd", "50",
        "--no-color",
    )  # fmt: skip
    return run.stdout + run.stderr


# ---------------------------------------------------------------------------
# The conservative figure, as recorded
# ---------------------------------------------------------------------------


def test_when_the_independence_check_failed_the_conservative_loss_uses_the_chi_square_bound(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    repeat_canary(models, world, shock=True)
    measurement = measured(models, template_vault, 5)
    assert measurement["independence_check"] == "failed", measurement["independence_check"]
    adopted(models, template_vault, [str(measurement["measurement_id"])])

    record = look(models, world, template_vault, CANARY_MEAN)

    band = canary_report()["band"]
    upper_spread = float(band["spread"]) * math.sqrt(4 / CHI_SQUARE_5TH_4)
    expected = (float(band["multiples"]["alarm"]) + Z_POWER) * upper_spread * math.sqrt(1.2)
    assert record["detectable_loss_upper"] == pytest.approx(expected, rel=1e-4)


def test_the_same_measurements_give_the_same_conservative_loss_on_every_adoption(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    repeat_canary(models, world)
    measurement_id = str(measured(models, template_vault, 5)["measurement_id"])
    adopted(models, template_vault, [measurement_id])
    first = look(models, world, template_vault, CANARY_MEAN)["detectable_loss_upper"]

    adopted(models, template_vault, [measurement_id])
    again = look(models, world, template_vault, CANARY_MEAN)["detectable_loss_upper"]

    assert isinstance(first, float)
    assert again == pytest.approx(first, rel=1e-12)


# ---------------------------------------------------------------------------
# The one figure shown
# ---------------------------------------------------------------------------


def test_a_canary_evaluation_prints_the_conservative_loss_and_never_the_central_one(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    grade_canary(models, armed, CANARY_MEAN)

    run = evaluate(models)

    output = printed(run)
    record = record_at(template_vault, run)
    assert output["detectable_loss_upper"] == pytest.approx(record["detectable_loss_upper"])
    assert keys_in(output) & CENTRAL == set(), command_text(run)


def test_metrics_read_lists_each_reading_with_its_conservative_loss_and_never_the_central_one(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, CANARY_MEAN)

    canary = metrics_canary()

    assert [r["detectable_loss_upper"] for r in canary["readings"]] == [
        pytest.approx(record["detectable_loss_upper"])
    ]
    assert keys_in(canary) & CENTRAL == set(), canary


def test_neither_the_summary_nor_the_attention_view_shows_the_central_loss(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)

    shown = [canary_report(), attention_alarm()]

    assert shown[1] not in (None, "absent"), shown
    assert keys_in(shown) & CENTRAL == set(), shown


# ---------------------------------------------------------------------------
# The canary's lines in the tables, its measurements and the nudge
# ---------------------------------------------------------------------------


def test_the_canary_table_says_no_canary_band_is_in_use_when_none_was_put_into_use(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    canary_world(models, template_vault)

    assert "(no canary band in use)" in _canary_table(models)


def test_the_canary_table_says_the_adopted_band_is_stale_after_a_new_freeze(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    replacement = commit_canary(template_vault, canary_questions(3, "b"), message="freeze anew")
    models.script = dict(steady([q.question for q in replacement.questions], CANARY_MEAN))

    assert "(no canary band in use: the adopted band is stale)" in _canary_table(models)


def test_the_table_of_an_ordinary_evaluation_adds_a_line_with_the_canary_scalar_and_its_band(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, CANARY_MEAN)
    spread = float(canary_report()["band"]["spread"])

    run = eval_table(models)

    lines = (run.stdout + run.stderr).splitlines()
    canary_lines = [line for line in lines if "anary" in line and f"± {spread:.4f}" in line]
    assert len(canary_lines) == 1, command_text(run)


def test_the_summary_of_one_topic_lists_the_canarys_recorded_measurements(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    recorded = canary_report()["recorded_measurements"]

    assert len(recorded) == 1, recorded
    assert recorded[0]["canary_manifest_sha"] == armed.canary.sha256
    assert "principal" in recorded[0] and "golden_manifest_sha" not in recorded[0], recorded


def test_the_nudge_counts_a_fired_alarm_among_topics_whose_main_answers_held(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)

    run = run_knotica(NO_MODEL, "status", "--nudge")

    assert run.exit_code == 0, command_text(run)
    assert "held" in run.stdout, command_text(run)
