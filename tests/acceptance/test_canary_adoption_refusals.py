"""Acceptance: each adoption of the canary's band that is refused, and how, writing nothing.

Putting canary measurements into use pools their kept repeats as one measurement, so
they must share one commit, one instrument and the canary set in force; it needs five
kept repeats in all, a spread above zero and multiples from 0 to 10, and ``keep`` needs
a canary baseline on the measurements' set and instrument. Taking the band out of use
with ``none`` takes nothing else, and needs a band to take. Only a person may do either.
Each refusal leaves every ref and the working tree as they were.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from drivers.bands import tracked_state
from drivers.canary_acts import adopt, measured
from drivers.canary_sets import canary_questions, commit_canary, head
from drivers.canary_world import (
    CANARY_MEAN,
    armed_world,
    canary_world,
    configure,
    grade_canary,
    wobble_canary,
)
from drivers.entry_points import Declaration
from drivers.evaluations import command_text
from drivers.scripted_models import ANSWERER_MODEL, ScriptedModels, wobbling


@dataclass(frozen=True)
class Attempt:
    """What a scenario then asks to put into use, and how."""

    measurement_ids: list[str]
    flags: tuple[str, ...] = ()
    declaration: Declaration | None = None


Setup = Callable[[ScriptedModels, Path, Path], Attempt]


def _measured_id(models: ScriptedModels, vault: Path, *flags: str, repeats: int = 5) -> str:
    return str(measured(models, vault, repeats, *flags)["measurement_id"])


def _wobbling_world(models: ScriptedModels, vault: Path) -> None:
    wobble_canary(models, canary_world(models, vault))


def _measurements_at_two_commits(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    _wobbling_world(models, vault)
    first = _measured_id(models, vault)
    second = _measured_id(models, vault, "--ref", head(vault))
    return Attempt([first, second], ("--baseline-from", "mean"))


def _measurements_on_two_instruments(models: ScriptedModels, vault: Path, config: Path) -> Attempt:
    _wobbling_world(models, vault)
    first = _measured_id(models, vault)
    configure(config, f'[models]\njudge = "{ANSWERER_MODEL}"')
    second = _measured_id(models, vault)
    return Attempt([first, second], ("--baseline-from", "mean"))


def _fewer_than_five_kept_repeats(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    _wobbling_world(models, vault)
    return Attempt([_measured_id(models, vault, repeats=4)], ("--baseline-from", "mean"))


def _a_pooled_spread_of_zero(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    grade_canary(models, canary_world(models, vault), CANARY_MEAN)
    return Attempt([_measured_id(models, vault)], ("--baseline-from", "mean"))


def _a_multiple_above_ten(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    _wobbling_world(models, vault)
    flags = ("--baseline-from", "mean", "--alarm-multiple", "11")
    return Attempt([_measured_id(models, vault)], flags)


def _measurements_on_a_set_no_longer_in_force(
    models: ScriptedModels, vault: Path, _: Path
) -> Attempt:
    _wobbling_world(models, vault)
    measurement_id = _measured_id(models, vault)
    commit_canary(vault, canary_questions(3, "b"), message="freeze another canary")
    return Attempt([measurement_id], ("--baseline-from", "mean"))


def _keep_with_a_baseline_on_another_set(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    armed_world(models, vault)
    replacement = commit_canary(vault, canary_questions(3, "b"), message="freeze another canary")
    models.script = dict(wobbling([q.question for q in replacement.questions]))
    measurement_id = _measured_id(models, vault, "--ref", head(vault))
    return Attempt([measurement_id], ("--baseline-from", "keep"))


def _none_with_a_measurement_id(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    wobble_canary(models, armed_world(models, vault))
    return Attempt(["none", _measured_id(models, vault)])


def _none_with_mean(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    armed_world(models, vault)
    return Attempt(["none"], ("--baseline-from", "mean"))


def _none_with_a_multiple(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    armed_world(models, vault)
    return Attempt(["none"], ("--alarm-multiple", "2"))


def _none_with_no_band_in_use(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
    canary_world(models, vault)
    return Attempt(["none"])


def _declared_by(kind: str) -> Setup:
    def setup(models: ScriptedModels, vault: Path, _: Path) -> Attempt:
        _wobbling_world(models, vault)
        flags = ("--baseline-from", "mean")
        return Attempt([_measured_id(models, vault)], flags, Declaration(kind, f"{kind}-1"))

    setup.__name__ = f"_declared_{kind}"
    return setup


REFUSALS: list[tuple[Setup, int]] = [
    (_measurements_at_two_commits, 1),
    (_measurements_on_two_instruments, 1),
    (_fewer_than_five_kept_repeats, 1),
    (_a_pooled_spread_of_zero, 1),
    (_a_multiple_above_ten, 1),
    (_measurements_on_a_set_no_longer_in_force, 1),
    (_keep_with_a_baseline_on_another_set, 1),
    (_none_with_a_measurement_id, 2),
    (_none_with_mean, 2),
    (_none_with_a_multiple, 2),
    (_none_with_no_band_in_use, 1),
    (_declared_by("agent"), 6),
    (_declared_by("gate"), 6),
    (_declared_by("policy"), 6),
]


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.mark.parametrize(
    ("setup", "status"), REFUSALS, ids=lambda value: getattr(value, "__name__", str(value))
)
def test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing(
    setup: Setup,
    status: int,
    models: ScriptedModels,
    vault_config: Path,
    template_vault: Path,
) -> None:
    attempt = setup(models, template_vault, vault_config)
    before = tracked_state(template_vault)

    run = adopt(
        models, template_vault, attempt.measurement_ids, *attempt.flags,
        declaration=attempt.declaration,
    )  # fmt: skip

    assert run.exit_code == status, command_text(run)
    assert "unrecognized arguments" not in run.stdout + run.stderr, command_text(run)
    assert tracked_state(template_vault) == before
