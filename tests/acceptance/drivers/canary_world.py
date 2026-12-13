"""A topic whose main scalar has a band in use, with a canary frozen beside it.

Bound to existing surfaces and to this step's canary acts. The stored source records the
canary's questions were written from are committed first, so they are in the vault at the
commit the main baseline is taken at, which is where a canary measurement runs by
default. Then a golden set is seeded, a first loop pass freezes the main baseline from
its reading, a main measurement is put into use as the main band (``drivers.bands``), and
the canary is frozen by hand in its documented layout (``drivers.canary_sets``). An armed
world also measures the canary and puts that measurement into use with ``mean``, so the
canary's band and baseline are in use and were taken at the main baseline's commit.
Every model is the scripted stand-in, and its ledger is emptied once a world is built, so
a scenario counts only the requests of what it does next.

Script values: the canary's repeats wobble with grades whose mean is ``CANARY_MEAN`` for
every question (or, shocked, move together), so a steady reading graded ``CANARY_MEAN``
sits on the canary's baseline and a reading graded ``FALLEN`` lies far below it. The main
questions are graded ``main_grade`` (``MAIN_GRADE`` unless a scenario chooses another).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from drivers.bands import Measurement, adopt_over_mcp, band_returned, measured_topic
from drivers.canary_acts import adopted, measured, reading_of
from drivers.canary_sets import (
    CommittedCanary,
    canary_questions,
    canary_records,
    commit_canary,
    commit_records,
)
from drivers.evaluations import (
    command_text,
    commit_unrelated_change,
    improve_loop,
    loop_pass,
    loop_state,
    metrics_lines,
)
from drivers.scripted_models import ScriptedModels, Usage, shocked, steady, wobbling

MAIN_GRADE = 0.9
CANARY_MEAN = 0.7
FALLEN = 0.0
CANARY_SIZE = 3


@dataclass(frozen=True)
class World:
    golden: list[str]
    canary: CommittedCanary
    main_generation: int
    main_commit: str
    main_grade: float
    main_measurement: Measurement

    @property
    def canary_texts(self) -> list[str]:
        return [question.question for question in self.canary.questions]


def canary_world(
    models: ScriptedModels,
    vault: Path,
    size: int = CANARY_SIZE,
    *,
    main_grade: float = MAIN_GRADE,
    main_baseline_from: str | None = None,
    records_before_baseline: int | None = None,
) -> World:
    """A banded topic (main band in use) with a canary of ``size`` questions frozen by hand.

    ``main_baseline_from`` ``mean`` makes the main baseline the mean of the main
    measurement's repeats; by default the first pass's reading stays the baseline.
    ``records_before_baseline`` stores only that many of the canary's records before the
    main baseline is taken, and the rest after it.
    """
    questions = canary_questions(size)
    early = len(questions) if records_before_baseline is None else records_before_baseline
    if early:
        commit_records(vault, canary_records(questions[:early]), "store the canary's records")
    golden, _, measurement = measured_topic(models, vault, pass_grade=main_grade)
    band = band_returned(
        adopt_over_mcp([measurement.measurement_id], baseline_from=main_baseline_from)
    )
    assert band.get("state") == "in_use", band
    if questions[early:]:
        commit_records(vault, canary_records(questions[early:]), "store more records")
    canary = commit_canary(vault, questions, with_records=False)
    newest = metrics_lines(vault)[-1]
    world = World(
        golden,
        canary,
        int(newest["generation"]),
        str(newest["corpus_ref"]).removeprefix("git:"),
        main_grade,
        measurement,
    )
    grade_canary(models, world, CANARY_MEAN)
    models.reset_ledger()
    return world


def grade_canary(models: ScriptedModels, world: World, grade: float) -> None:
    """From now on the main questions read steady at their grade and the canary's at ``grade``."""
    models.script = {
        **steady(world.golden, world.main_grade),
        **steady(world.canary_texts, grade),
    }


def repeat_canary(models: ScriptedModels, world: World, *, shock: bool = False) -> None:
    """The canary's grades move from one evaluation to the next (together, when shocked)."""
    script: dict[str, Any] = dict(steady(world.golden, world.main_grade))
    script.update(shocked(world.canary_texts) if shock else wobbling(world.canary_texts))
    models.script = script


def wobble_canary(models: ScriptedModels, world: World) -> None:
    repeat_canary(models, world)


def armed_world(
    models: ScriptedModels,
    vault: Path,
    size: int = CANARY_SIZE,
    *,
    main_grade: float = MAIN_GRADE,
    main_baseline_from: str | None = None,
    shock: bool = False,
) -> World:
    """A canary world whose canary band and baseline a person put into use from 5 repeats."""
    world = canary_world(
        models, vault, size, main_grade=main_grade, main_baseline_from=main_baseline_from
    )
    repeat_canary(models, world, shock=shock)
    record = measured(models, vault, 5)
    adopted(models, vault, [str(record["measurement_id"])])
    grade_canary(models, world, CANARY_MEAN)
    models.reset_ledger()
    return world


def look(models: ScriptedModels, world: World, vault: Path, grade: float, *flags: str) -> dict:
    """A confirmed canary evaluation graded ``grade`` that scored; the reading it committed."""
    grade_canary(models, world, grade)
    return reading_of(models, vault, *flags)


# ---------------------------------------------------------------------------
# The main side moving under the canary
# ---------------------------------------------------------------------------


def higher_generation(
    models: ScriptedModels,
    world: World,
    vault: Path,
    *,
    main_grade: float | None = None,
    answerer_usage: Usage | None = None,
) -> dict[str, Any]:
    """A loop pass after an unrelated commit; the main reading it recorded at a new commit.

    The pass grades the main questions ``main_grade`` (the world's by default) and, with
    ``answerer_usage``, its answers report that many tokens each.
    """
    before = len(metrics_lines(vault))
    commit_unrelated_change(vault, f"later-{before}")
    models.script = {
        **steady(world.golden, world.main_grade if main_grade is None else main_grade),
        **steady(world.canary_texts, CANARY_MEAN),
    }
    usage = models.answerer_usage
    if answerer_usage is not None:
        models.answerer_usage = answerer_usage
    try:
        run = loop_pass(models, vault, "--no-arena")
    finally:
        models.answerer_usage = usage
    lines = metrics_lines(vault)
    assert len(lines) == before + 1, f"the pass recorded no main reading:\n{command_text(run)}"
    return lines[-1]


def move_main_baseline(models: ScriptedModels, world: World, vault: Path) -> dict[str, Any]:
    """A new main reading at a new commit, then the main baseline re-frozen from it by a person."""
    newest = higher_generation(models, world, vault)
    run = improve_loop(models, vault, "--rebaseline", "latest")
    assert run.exit_code == 0, command_text(run)
    stored = str(loop_state(vault).get("baseline_corpus_ref"))
    assert world.main_commit not in stored, f"the main baseline did not move: {stored}"
    return newest


def configure(config: Path, table: str) -> None:
    """Append one table to the isolated configuration file."""
    with config.open("a", encoding="utf-8") as handle:
        handle.write(f"\n{table}\n")


def no_discovery_on_regression(config: Path) -> None:
    """A pass that reads a regression starts no gap discovery, which would call a model."""
    configure(config, "[gapfill]\ndiscover_on_regression = false")


def with_golden(world: World, golden: list[str]) -> World:
    return replace(world, golden=golden)
