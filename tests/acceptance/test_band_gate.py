"""Acceptance: with a band in use, the gate, the loop and the baseline's guards decide in noise units.

Every comparison of a scalar with a baseline answers better, worse or within noise:
with no band, by today's zero margin; with a band in use, by a multiple of the
comparison's standard error, the band times the square root of one over each side's
run count. These scenarios build a topic whose first pass froze its reading and
whose measured band a person put into use, set the baseline by hand a chosen number of
standard errors from that reading, and read the status and the loop's state back.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.bands import (
    BandedTopic,
    banded_topic,
    golden_set_replaced,
    gate,
    gate_band,
    set_baseline_from_cli,
    standard_error,
)
from drivers.evaluations import (
    command_text,
    commit_unrelated_change,
    default_branch_commits_since,
    golden_questions,
    head,
    improve_loop,
    loop_pass,
    loop_state,
    seed_golden_set,
    set_baseline_over_mcp,
)
from drivers.scripted_models import ScriptedModels, steady
from drivers.vault_history import principal_trailers


@pytest.fixture
def models(vault_config: Path) -> ScriptedModels:
    return ScriptedModels({})


def _baseline_at(topic: BandedTopic, errors: float) -> float:
    """A baseline ``errors`` standard errors above the reading (below it when negative)."""
    return topic.reading + errors * standard_error(topic.spread)


# ---------------------------------------------------------------------------
# The status gate and its finding
# ---------------------------------------------------------------------------


def test_with_a_band_a_last_scalar_within_noise_below_the_baseline_passes_the_gate(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    set_baseline_over_mcp(_baseline_at(topic, 1.5))

    status = gate()

    assert (status["state"], status["verdict"]) == ("pass", "within_noise")


def test_with_a_band_the_unreachable_finding_stays_silent_within_the_worse_multiple(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    set_baseline_over_mcp(_baseline_at(topic, 1.5))

    assert gate()["baseline_unreachable"] is None


def test_with_a_band_a_last_scalar_beyond_the_alarm_multiple_below_the_baseline_fails_the_gate(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault, worse=10)
    set_baseline_over_mcp(_baseline_at(topic, 4))

    status = gate()

    assert (status["state"], status["verdict"]) == ("fail", "worse")
    assert status["baseline_unreachable"] is None, "four errors is within a worse multiple of ten"


def test_with_a_band_a_last_scalar_beyond_the_better_multiple_above_the_baseline_is_better(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    set_baseline_over_mcp(_baseline_at(topic, -2.5))

    status = gate()

    assert (status["state"], status["verdict"]) == ("pass", "better")


def test_with_a_band_a_last_scalar_within_the_better_multiple_above_the_baseline_is_within_noise(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    set_baseline_over_mcp(_baseline_at(topic, -1.5))

    assert gate()["verdict"] == "within_noise"


# ---------------------------------------------------------------------------
# The refusal to freeze an unreachable baseline
# ---------------------------------------------------------------------------


def test_with_a_band_a_baseline_within_the_worse_multiple_above_the_newest_reading_may_be_set(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    wanted = _baseline_at(topic, 1.5)

    run = set_baseline_from_cli(models, template_vault, wanted)

    assert run.exit_code == 0, command_text(run)
    assert gate()["baseline"] == pytest.approx(wanted)


def test_with_a_band_a_baseline_beyond_the_worse_multiple_above_the_newest_reading_is_refused(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    before = head(template_vault)

    run = set_baseline_from_cli(models, template_vault, _baseline_at(topic, 2.5))

    assert run.exit_code == 1, command_text(run)
    assert head(template_vault) == before
    assert gate()["baseline"] == pytest.approx(topic.reading)


# ---------------------------------------------------------------------------
# The loop's verdict and its high-water raise
# ---------------------------------------------------------------------------


def test_with_a_band_a_pass_reading_within_noise_below_the_baseline_holds_with_no_gap_and_no_race(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    baseline = _baseline_at(topic, 1.5)
    set_baseline_over_mcp(baseline)
    since = commit_unrelated_change(template_vault, "something-new")

    second = loop_pass(models, template_vault)

    reading = float(gate()["last_scalar"])
    assert 0 < baseline - reading < 3 * standard_error(topic.spread), (
        "the second pass must read within the alarm multiple below the baseline"
    )
    assert second.exit_code == 0, command_text(second)
    state = loop_state(template_vault)
    assert (state["stage"], state["last_decision"]) == ("passed", "pass")
    operations = {
        dict(principal_trailers(template_vault, sha)).get("Knotica-Operation")
        for sha in default_branch_commits_since(template_vault, since)
    }
    assert operations & {"gap-record", "arena-state"} == set(), operations


def test_without_a_band_a_pass_reading_below_the_baseline_regresses(
    models: ScriptedModels, template_vault: Path
) -> None:
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models.script = steady(questions, 0.9)
    assert loop_pass(models, template_vault, "--no-arena").exit_code == 0
    models.script = steady(questions, 0.85)
    commit_unrelated_change(template_vault, "something-new")

    second = loop_pass(models, template_vault, "--no-arena")

    assert second.exit_code == 1, command_text(second)
    state = loop_state(template_vault)
    assert (state["stage"], state["last_decision"]) == ("failed", "fail")


def test_with_a_band_a_reading_within_noise_above_a_best_baseline_does_not_raise_it(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    assert improve_loop(models, template_vault, "--baseline-policy", "best").exit_code == 0
    # Two and a half errors above the baseline is beyond the better multiple but within
    # the alarm multiple, which is the one the raise uses.
    baseline = _baseline_at(topic, -2.5)
    set_baseline_over_mcp(baseline)
    commit_unrelated_change(template_vault, "something-new")

    loop_pass(models, template_vault, "--no-arena")

    assert gate()["baseline"] == pytest.approx(baseline)


def test_without_a_band_a_higher_reading_raises_a_best_baseline(
    models: ScriptedModels, template_vault: Path
) -> None:
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models.script = steady(questions, 0.8)
    assert loop_pass(models, template_vault, "--no-arena").exit_code == 0
    assert improve_loop(models, template_vault, "--baseline-policy", "best").exit_code == 0
    models.script = steady(questions, 0.9)
    commit_unrelated_change(template_vault, "something-new")

    loop_pass(models, template_vault, "--no-arena")

    status = gate()
    assert status["baseline"] == pytest.approx(status["last_scalar"])


# ---------------------------------------------------------------------------
# With no band, today's zero margin
# ---------------------------------------------------------------------------


@pytest.fixture
def observed(models: ScriptedModels, template_vault: Path) -> list[str]:
    """A topic whose first pass froze its own reading as the baseline; no band in use."""
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models.script = steady(questions, 0.9)
    first = loop_pass(models, template_vault, "--no-arena")
    assert first.exit_code == 0, command_text(first)
    return questions


def test_without_a_band_a_last_scalar_equal_to_its_baseline_passes_as_within_noise(
    observed: list[str],
) -> None:
    status = gate()

    assert (status["state"], status["verdict"], status["baseline_runs"]) == (
        "pass",
        "within_noise",
        1,
    )


def test_without_a_band_a_last_scalar_below_its_baseline_fails_as_worse(
    observed: list[str], models: ScriptedModels, template_vault: Path
) -> None:
    models.script = steady(observed, 0.89)
    commit_unrelated_change(template_vault, "something-new")
    loop_pass(models, template_vault, "--no-arena")

    status = gate()

    assert (status["state"], status["verdict"]) == ("fail", "worse")


def test_without_a_band_a_last_scalar_above_a_hand_set_baseline_is_better_against_a_one_run_baseline(
    observed: list[str],
) -> None:
    set_baseline_over_mcp(0.1)

    status = gate()

    assert (status["state"], status["verdict"], status["baseline_runs"]) == ("pass", "better", 1)


def test_re_freezing_the_baseline_at_the_highest_reading_sets_a_one_run_baseline(
    observed: list[str], models: ScriptedModels, template_vault: Path
) -> None:
    # The highest reading is also the newest: a baseline above the newest reading is
    # refused as unreachable, with a band or without one.
    models.script = steady(observed, 1.0)
    commit_unrelated_change(template_vault, "something-new")
    loop_pass(models, template_vault, "--no-arena")
    highest = float(gate()["last_scalar"])
    set_baseline_over_mcp(0.1)

    refrozen = improve_loop(models, template_vault, "--rebaseline", "best")

    assert refrozen.exit_code == 0, command_text(refrozen)
    status = gate()
    assert (status["baseline"], status["baseline_runs"]) == (pytest.approx(highest), 1)


# ---------------------------------------------------------------------------
# A band measured on another golden set is stale and not applied
# ---------------------------------------------------------------------------


def test_a_band_measured_on_a_golden_set_since_replaced_is_stale_at_once_naming_the_golden_set(
    models: ScriptedModels, template_vault: Path
) -> None:
    topic = banded_topic(models, template_vault)
    golden_set_replaced(models, template_vault, topic.questions)

    band = gate_band()

    assert band["state"] == "stale"
    assert "golden" in str(band["reason"]), band
