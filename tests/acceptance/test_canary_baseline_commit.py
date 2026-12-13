"""Acceptance: the alarm is armed only while both baselines were taken at one commit.

A canary measurement runs by default at the commit the stored main baseline records,
and is refused, before any request, at a commit that lacks the stored source record of
one of the canary's questions. Putting the canary's band into use at another commit is
not refused and says what the alarm will read. When the main baseline later moves to
another commit, the topic's alarm reads ``unarmed`` before any further look, every later
look reads ``unarmed`` too, and a firing stands. These scenarios move the main baseline
by a person's re-freeze from history and read the reports and records from outside.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from drivers.bands import take_band_out_of_use_over_mcp
from drivers.canary_acts import (
    adopt,
    canary_report,
    evaluate,
    measure,
    measured,
    printed,
    record_at,
)
from drivers.canary_sets import head
from drivers.canary_world import (
    CANARY_MEAN,
    FALLEN,
    World,
    armed_world,
    canary_world,
    grade_canary,
    higher_generation,
    look,
    move_main_baseline,
    wobble_canary,
)
from drivers.evaluations import command_text
from drivers.noise_records import record_blob
from drivers.scripted_models import ScriptedModels
from drivers.vault_history import every_commit
from support.vault import run_git

BASELINE_COMMIT = ("unarmed", "main-baseline-commit")


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def armed(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return armed_world(models, template_vault)


def _alarm_of_topic() -> tuple[str, str | None]:
    alarm = canary_report()["alarm"]
    return (alarm["state"], alarm.get("reason"))


# ---------------------------------------------------------------------------
# Where the canary's baseline is measured
# ---------------------------------------------------------------------------


def test_a_canary_measurement_runs_by_default_at_the_commit_the_main_baseline_records(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    newer = higher_generation(models, world, template_vault)
    assert world.main_commit not in str(newer["corpus_ref"])
    wobble_canary(models, world)

    record = measured(models, template_vault, 5)

    assert record["corpus_ref"] == f"git:{world.main_commit}"


def _root_commit(vault: Path) -> str:
    return run_git(vault, "rev-list", "--max-parents=0", "HEAD").split()[0]


REFUSED_AT = [
    pytest.param(None, None, 2, id="default-commit-previewed"),
    pytest.param(None, "50", 2, id="default-commit-confirmed"),
    pytest.param("root", "50", 3, id="named-commit-confirmed"),
]


@pytest.mark.parametrize(("ref", "confirm_usd", "missing"), REFUSED_AT)
def test_a_canary_measurement_at_a_commit_lacking_a_record_is_refused_saying_how_many_not_which(
    ref: str | None,
    confirm_usd: str | None,
    missing: int,
    models: ScriptedModels,
    vault_config: Path,
    template_vault: Path,
) -> None:
    world = canary_world(models, template_vault, records_before_baseline=1)
    wobble_canary(models, world)
    flags = () if ref is None else ("--ref", _root_commit(template_vault))
    before = every_commit(template_vault)

    run = measure(models, 5, *flags, confirm_usd=confirm_usd)

    output = run.stdout + run.stderr
    assert run.exit_code == 1, command_text(run)
    assert re.search(rf"\b{missing}\b", output), command_text(run)
    assert [q.citation_key for q in world.canary.questions if q.citation_key in output] == []
    assert models.total_requests() == 0
    assert every_commit(template_vault) == before


def test_putting_the_canary_band_into_use_at_another_commit_is_not_refused_and_says_so(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = canary_world(models, template_vault)
    wobble_canary(models, world)
    record = measured(models, template_vault, 5, "--ref", head(template_vault))

    run = adopt(models, template_vault, [str(record["measurement_id"])], "--baseline-from", "mean")

    output = run.stdout + run.stderr
    assert run.exit_code == 0, command_text(run)
    assert "main-baseline-commit" in output and "unarmed" in output, command_text(run)
    assert canary_report()["band"]["state"] == "in_use"
    assert _alarm_of_topic() == BASELINE_COMMIT


# ---------------------------------------------------------------------------
# The main baseline moving after the canary's was taken
# ---------------------------------------------------------------------------


def test_after_the_main_baseline_moves_to_another_commit_a_look_is_unarmed(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    moved_to = move_main_baseline(models, armed, template_vault)

    record = look(models, armed, template_vault, FALLEN)

    assert record["paired_generation"] == moved_to["generation"]
    assert (record["alarm"]["state"], record["alarm"]["reason"]) == BASELINE_COMMIT


@pytest.mark.parametrize(
    "unpaired", [False, True], ids=["after-a-quiet-look", "after-an-unarmed-look"]
)
def test_a_move_of_the_main_baseline_reads_unarmed_before_any_further_look(
    unpaired: bool, models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    flags = ("--ref", head(template_vault)) if unpaired else ()
    before_move = look(models, armed, template_vault, CANARY_MEAN, *flags)
    assert before_move["alarm"]["state"] == ("unarmed" if unpaired else "quiet")

    move_main_baseline(models, armed, template_vault)

    assert _alarm_of_topic() == BASELINE_COMMIT


def test_a_firing_stands_through_a_move_of_the_main_baseline_and_its_record_is_unchanged(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    grade_canary(models, armed, FALLEN)
    fired = evaluate(models)
    path = str(printed(fired)["record_path"])
    reading_id = record_at(template_vault, fired)["reading_id"]
    blob = record_blob(template_vault, path)

    move_main_baseline(models, armed, template_vault)
    later = look(models, armed, template_vault, CANARY_MEAN)

    alarm = canary_report()["alarm"]
    assert (later["alarm"]["state"], later["alarm"]["reason"]) == BASELINE_COMMIT
    assert alarm["state"] == "fired" and reading_id in alarm["rests_on"], alarm
    assert record_blob(template_vault, path) == blob


def test_taking_the_main_band_out_of_use_reads_unarmed_before_any_further_look(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    quiet = look(models, armed, template_vault, CANARY_MEAN)
    assert quiet["alarm"]["state"] == "quiet"

    assert not take_band_out_of_use_over_mcp().is_error

    assert _alarm_of_topic() == ("unarmed", "main-no-band")


def test_a_firing_stands_when_the_main_band_is_taken_out_of_use(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    fired = look(models, armed, template_vault, FALLEN)
    assert fired["alarm"]["state"] == "fired"

    assert not take_band_out_of_use_over_mcp().is_error

    alarm = canary_report()["alarm"]
    assert alarm["state"] == "fired" and fired["reading_id"] in alarm["rests_on"], alarm


# ---------------------------------------------------------------------------
# What a firing rests on, and what never clears it
# ---------------------------------------------------------------------------


def test_a_fired_alarm_rests_on_the_reading_that_fired(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, FALLEN)

    alarm = canary_report()["alarm"]

    assert alarm["state"] == "fired" and record["reading_id"] in alarm["rests_on"], alarm


def test_a_quiet_alarm_rests_on_the_readings_paired_with_the_highest_generation(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    record = look(models, armed, template_vault, CANARY_MEAN)

    alarm = canary_report()["alarm"]

    assert alarm["state"] == "quiet" and record["reading_id"] in alarm["rests_on"], alarm


def test_a_repeat_measurement_never_clears_a_firing(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    look(models, armed, template_vault, FALLEN)
    grade_canary(models, armed, CANARY_MEAN)

    measured(models, template_vault, 5)

    assert canary_report()["alarm"]["state"] == "fired"
