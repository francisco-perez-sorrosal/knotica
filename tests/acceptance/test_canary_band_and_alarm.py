"""Acceptance: the canary's band put into use by a person, the alarm, and where both are reported.

A person measures the canary and puts that measurement into use with ``--adopt-band ...
--canary``; the canary's band and baseline then arm the alarm, which fires when a look's
canary scalar falls beyond its noise while the answers of the main reading paired with it
rose or held against the main baseline's.
These scenarios build a topic whose main band is in use and whose canary is frozen beside
it, take looks graded by a script, and read the decision each look recorded and what every
report says of the topic's alarm.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from drivers.bands import gate_band, take_band_out_of_use_over_mcp
from drivers.canary_acts import (
    adopt,
    attention_alarm,
    canary_report,
    evaluate,
    measured,
    metrics_canary,
    reading_of,
)
from drivers.canary_sets import CANARY_STATE, head, json_at_head, tree_ids
from drivers.canary_world import (
    CANARY_MEAN,
    FALLEN,
    World,
    armed_world,
    canary_world,
    grade_canary,
    higher_generation,
    look,
    wobble_canary,
)
from drivers.evaluations import (
    LOOP_STATE_FILE,
    command_text,
    golden_questions,
    run_knotica,
    seed_golden_set,
)
from drivers.scripted_models import ScriptedModels
from drivers.vault_history import principal_trailers

#: The one-sided normal quantile of probability 0.8 the detectable loss adds to the multiple.
Z_POWER = 0.8416

LOSS_FIELDS = [
    "detectable_loss",
    "detectable_loss_questions",
    "detectable_loss_upper",
    "detectable_loss_upper_questions",
]


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def armed(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return armed_world(models, template_vault)


# ---------------------------------------------------------------------------
# Putting the canary's band and baseline into use
# ---------------------------------------------------------------------------


def test_adopting_canary_measurements_with_mean_sets_the_canary_band_and_baseline_and_nothing_main(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    wobble_canary(models, world)
    record = measured(models, template_vault, 5)
    main_band, loop_state = gate_band(), tree_ids(template_vault, LOOP_STATE_FILE)

    run = adopt(models, template_vault, [str(record["measurement_id"])], "--baseline-from", "mean")

    scalars = [float(r["scalar"]) for r in record["runs"]]
    report = canary_report()
    commit = head(template_vault)
    assert run.exit_code == 0, command_text(run)
    assert report["band"]["state"] == "in_use"
    assert report["baseline"] == pytest.approx(sum(scalars) / len(scalars))
    assert report["baseline_runs"] == 5
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == "band-adopt"
    assert json_at_head(template_vault, CANARY_STATE)
    assert (gate_band(), tree_ids(template_vault, LOOP_STATE_FILE)) == (main_band, loop_state)


def test_adopting_a_main_measurement_as_the_canarys_is_refused_writing_nothing(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    canary_world(models, template_vault)
    main_id = str(gate_band()["measurements"][0])
    before = head(template_vault)

    run = adopt(models, template_vault, [main_id], "--baseline-from", "mean")

    assert run.exit_code == 1, command_text(run)
    assert head(template_vault) == before


def test_keep_is_refused_while_the_canary_has_no_baseline(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    wobble_canary(models, world)
    record = measured(models, template_vault, 5)

    run = adopt(models, template_vault, [str(record["measurement_id"])], "--baseline-from", "keep")

    assert run.exit_code == 1, command_text(run)


def test_canary_on_improve_loop_without_adopt_band_exits_2(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())

    run = run_knotica(
        models, "improve", "loop", "--topic", "agentic-systems", "--vault", str(template_vault),
        "--once", "--canary",
    )  # fmt: skip

    output = run.stdout + run.stderr
    assert run.exit_code == 2 and "unrecognized arguments" not in output, command_text(run)


# ---------------------------------------------------------------------------
# The decision each look records
# ---------------------------------------------------------------------------


def test_a_look_that_falls_beyond_the_canarys_noise_while_the_main_sets_answers_held_fires(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, FALLEN)

    alarm = record["alarm"]
    assert alarm["state"] == "fired", alarm
    assert alarm["main"]["word"] == "held"
    assert alarm["main"]["generation"] == armed.main_generation


def test_a_decided_look_records_how_many_standard_errors_each_side_moved(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    alarm = look(models, armed, template_vault, FALLEN)["alarm"]
    main = alarm["main"]

    canary_error = alarm["spread"] * math.sqrt(1 + 1 / alarm["baseline_runs"])
    main_error = main["spread"] * math.sqrt(1 + 1 / main["baseline_runs"])
    assert alarm["standard_errors"] < 0, "a fall is recorded as a negative count"
    assert alarm["standard_errors"] == pytest.approx(
        (alarm["scalar"] - alarm["baseline"]) / canary_error, rel=1e-6
    )
    assert main["standard_errors"] == pytest.approx(
        (main["answer_quality"] - main["baseline"]) / main_error, rel=1e-6, abs=1e-9
    )


def test_a_look_on_the_canarys_baseline_is_quiet(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, CANARY_MEAN)

    assert record["alarm"]["state"] == "quiet", record["alarm"]


def test_the_detectable_loss_follows_the_alarm_multiple_the_spread_and_the_baseline_runs(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, CANARY_MEAN)

    band = canary_report()["band"]
    multiple = float(band["multiples"]["alarm"])
    expected = (multiple + Z_POWER) * float(band["spread"]) * math.sqrt(1 + 1 / 5)
    assert record["detectable_loss"] == pytest.approx(expected)
    assert record["detectable_loss_questions"] == pytest.approx(expected * len(armed.canary_texts))


def test_a_scored_look_also_records_the_conservative_loss_in_scalar_and_in_questions(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, CANARY_MEAN)

    upper = record["detectable_loss_upper"]
    assert isinstance(upper, float) and upper > 0, record
    assert record["detectable_loss_upper_questions"] == pytest.approx(
        upper * len(armed.canary_texts)
    )


def test_without_a_canary_band_a_look_is_unarmed_with_no_band_and_records_no_loss_figure(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    canary_world(models, template_vault)

    record = reading_of(models, template_vault)

    assert (record["alarm"]["state"], record["alarm"]["reason"]) == ("unarmed", "no-band")
    assert [record[key] for key in LOSS_FIELDS] == [None] * 4, record


def test_a_look_where_no_main_reading_was_taken_is_unarmed_and_unpaired(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, FALLEN, "--ref", head(template_vault))

    assert record["paired_generation"] is None
    assert (record["alarm"]["state"], record["alarm"]["reason"]) == ("unarmed", "unpaired")


def test_with_the_main_band_out_of_use_a_look_is_unarmed_main_no_band(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    assert not take_band_out_of_use_over_mcp().is_error

    record = look(models, armed, template_vault, FALLEN)

    assert (record["alarm"]["state"], record["alarm"]["reason"]) == ("unarmed", "main-no-band")


# ---------------------------------------------------------------------------
# The topic's alarm, read from the recorded decisions
# ---------------------------------------------------------------------------


def test_a_firing_stands_after_a_quiet_look_paired_with_the_same_generation(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    look(models, armed, template_vault, CANARY_MEAN)

    assert canary_report()["alarm"]["state"] == "fired"


def test_a_firing_gives_way_to_a_quiet_look_paired_with_a_higher_main_generation(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    higher_generation(models, armed, template_vault)
    later = look(models, armed, template_vault, CANARY_MEAN)

    assert later["paired_generation"] > armed.main_generation
    assert canary_report()["alarm"]["state"] == "quiet"


def test_a_firing_stands_after_an_unpaired_look(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    look(models, armed, template_vault, CANARY_MEAN, "--ref", head(template_vault))

    assert canary_report()["alarm"]["state"] == "fired"


def test_a_new_adoption_of_the_canary_band_ends_a_firing(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    wobble_canary(models, armed)
    again = measured(models, template_vault, 5)
    assert (
        adopt(
            models, template_vault, [str(again["measurement_id"])], "--baseline-from", "mean"
        ).exit_code
        == 0
    )

    alarm = canary_report()["alarm"]

    assert (alarm["state"], alarm["reason"]) == ("unarmed", "no-reading")


def test_a_quiet_alarm_followed_by_an_unarmed_look_reads_unarmed_with_that_looks_reason(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, CANARY_MEAN)
    look(models, armed, template_vault, CANARY_MEAN, "--ref", head(template_vault))

    alarm = canary_report()["alarm"]

    assert (alarm["state"], alarm["reason"]) == ("unarmed", "unpaired")


def test_a_fired_alarm_reaches_the_attention_view_saying_the_main_answers_held_and_lists_each_look(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    evaluate(models, "--max-total-tokens", "1")

    row = attention_alarm()
    readings = metrics_canary()["readings"]

    assert row is not None and row != "absent" and row["message"], row
    assert "held" in row["message"], row["message"]
    assert [reading["outcome"] for reading in readings] == ["scored", "ceiling"]
    assert metrics_canary()["looks"] == len(readings) + 5


def test_a_quiet_alarm_puts_nothing_in_the_attention_view(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, CANARY_MEAN)

    assert attention_alarm() is None


def test_the_table_of_a_canary_evaluation_prints_the_scalar_with_its_band_to_four_decimals(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    grade_canary(models, armed, CANARY_MEAN)

    run = run_knotica(
        models, "improve", "eval", "--topic", "agentic-systems", "--canary", "--confirm-usd", "50",
        "--no-color",
    )  # fmt: skip

    spread = float(canary_report()["band"]["spread"])
    assert f"± {spread:.4f}" in run.stdout + run.stderr, command_text(run)
