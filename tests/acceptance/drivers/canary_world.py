"""A topic whose main scalar has a band in use, with a canary frozen beside it.

Bound to existing surfaces and to this step's canary acts: a first loop pass freezes the
main baseline, a main measurement is put into use as the main band (``drivers.bands``),
then a canary is frozen by hand in its documented layout (``drivers.canary_sets``). An
armed world also measures the canary and puts that measurement into use with ``mean``,
so the canary's band and baseline are in use. Every model is the scripted stand-in.

Script values: the canary's repeats wobble with grades whose mean is ``CANARY_MEAN`` for
every question, so a steady reading graded ``CANARY_MEAN`` sits on the canary's baseline
and a reading graded ``FALLEN`` lies far below it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from drivers.bands import banded_topic
from drivers.canary_acts import adopted, measured
from drivers.canary_sets import CommittedCanary, canary_questions, commit_canary
from drivers.evaluations import metrics_lines
from drivers.scripted_models import ScriptedModels, Step, steady, wobbling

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

    @property
    def canary_texts(self) -> list[str]:
        return [question.question for question in self.canary.questions]


def canary_world(models: ScriptedModels, vault: Path, size: int = CANARY_SIZE) -> World:
    """A banded topic (main band in use) with a canary of ``size`` questions frozen by hand."""
    banded = banded_topic(models, vault)
    canary = commit_canary(vault, canary_questions(size))
    newest = metrics_lines(vault)[-1]
    world = World(
        banded.questions,
        canary,
        int(newest["generation"]),
        str(newest["corpus_ref"]).removeprefix("git:"),
    )
    grade_canary(models, world, CANARY_MEAN)
    return world


def grade_canary(models: ScriptedModels, world: World, grade: float) -> None:
    """From now on the main questions read steady at their grade and the canary's at ``grade``."""
    models.script = {**steady(world.golden, MAIN_GRADE), **steady(world.canary_texts, grade)}


def wobble_canary(models: ScriptedModels, world: World) -> None:
    script: dict[str, tuple[Step, ...]] = dict(steady(world.golden, MAIN_GRADE))  # type: ignore[arg-type]
    script.update(wobbling(world.canary_texts))  # type: ignore[arg-type]
    models.script = script


def armed_world(models: ScriptedModels, vault: Path, size: int = CANARY_SIZE) -> World:
    """A canary world whose canary band and baseline a person put into use from 5 repeats."""
    world = canary_world(models, vault, size)
    wobble_canary(models, world)
    record = measured(models, vault, 5)
    adopted(models, vault, [str(record["measurement_id"])])
    grade_canary(models, world, CANARY_MEAN)
    return world
