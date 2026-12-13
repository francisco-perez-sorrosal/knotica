"""Acceptance: where a canary evaluation looks by default, how it estimates, and what it leaves behind.

With no ``--ref`` a canary evaluation looks at the commit of the topic's newest main
reading on the current instrument, else at the vault's head. Its preview estimates from
the newest scored canary reading or kept repeat (``last-canary``), else from the topic's
newest main evaluation scaled to the canary's size (``last-evaluation-scaled``), else
from each call's ceiling. Whatever its outcome it leaves no clone and no response cache
in the temporary folder, where a main evaluation leaves both today.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

from drivers.canary_acts import evaluate, measure, measured, printed, reading_of, record_at
from drivers.canary_sets import canary_questions, commit_canary, head
from drivers.canary_world import CANARY_MEAN, canary_world, grade_canary, wobble_canary
from drivers.evaluations import command_text, golden_questions, seed_golden_set
from drivers.scripted_models import ScriptedModels, steady
from support.vault import run_git


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


def _canary_without_main_reading(models: ScriptedModels, vault: Path) -> None:
    seed_golden_set(vault, golden_questions())
    canary = commit_canary(vault, canary_questions(3))
    models.script = dict(steady([q.question for q in canary.questions], CANARY_MEAN))


def test_with_no_main_reading_a_canary_evaluation_looks_at_the_vaults_head(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    _canary_without_main_reading(models, template_vault)
    before = head(template_vault)

    record = reading_of(models, template_vault)

    assert record["corpus_ref"] == f"git:{before}"
    assert record["paired_generation"] is None


# ---------------------------------------------------------------------------
# What the preview estimates from
# ---------------------------------------------------------------------------


def _no_history(models: ScriptedModels, vault: Path) -> None:
    _canary_without_main_reading(models, vault)


def _main_history(models: ScriptedModels, vault: Path) -> None:
    canary_world(models, vault)


def _a_scored_look(models: ScriptedModels, vault: Path) -> None:
    canary_world(models, vault)
    reading_of(models, vault)


def _a_kept_repeat(models: ScriptedModels, vault: Path) -> None:
    world = canary_world(models, vault)
    wobble_canary(models, world)
    measured(models, vault, 5)
    grade_canary(models, world, CANARY_MEAN)


BASES: list[tuple[Callable[[ScriptedModels, Path], None], str]] = [
    (_no_history, "ceiling"),
    (_main_history, "last-evaluation-scaled"),
    (_a_scored_look, "last-canary"),
    (_a_kept_repeat, "last-canary"),
]


@pytest.mark.parametrize(
    ("history", "basis"), BASES, ids=lambda value: getattr(value, "__name__", value).strip("_")
)
def test_the_preview_estimates_from_the_newest_canary_look_else_the_main_evaluation_else_ceilings(
    history: Callable[[ScriptedModels, Path], None],
    basis: str,
    models: ScriptedModels,
    vault_config: Path,
    template_vault: Path,
) -> None:
    history(models, template_vault)
    models.reset_ledger()

    run = evaluate(models, confirm_usd=None)

    preview = printed(run)
    assert (preview["preview"], preview["estimate_basis"]) == (True, basis), preview
    assert models.total_requests() == 0


# ---------------------------------------------------------------------------
# What it leaves behind
# ---------------------------------------------------------------------------


def _answers_succeed(models: ScriptedModels) -> None:
    """Every request is answered."""


def _next_answer_fails(models: ScriptedModels) -> None:
    models.fail_on_answer = models.answer_requests() + 1


OUTCOMES = [
    pytest.param(_answers_succeed, (), "scored", id="scored"),
    pytest.param(_answers_succeed, ("--max-total-tokens", "1"), "ceiling", id="ceiling"),
    pytest.param(_next_answer_fails, (), "failed", id="failed"),
]


@pytest.mark.parametrize(("requests", "flags", "outcome"), OUTCOMES)
def test_a_canary_evaluation_leaves_no_clone_and_no_response_cache_in_the_temporary_folder(
    requests: Callable[[ScriptedModels], None],
    flags: tuple[str, ...],
    outcome: str,
    models: ScriptedModels,
    vault_config: Path,
    template_vault: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    canary_world(models, template_vault)
    requests(models)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))

    run = evaluate(models, *flags)

    assert record_at(template_vault, run)["outcome"] == outcome, command_text(run)
    assert sorted(p.name for p in temporary.iterdir()) == []


# ---------------------------------------------------------------------------
# Where a measurement may run
# ---------------------------------------------------------------------------


def _another_branch_checked_out(vault: Path) -> tuple[tuple[str, ...], str]:
    run_git(vault, "checkout", "-q", "-b", "elsewhere")
    return (), "elsewhere"


def _a_commit_off_the_default_line(vault: Path) -> tuple[tuple[str, ...], str]:
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-b", "side")
    run_git(vault, "commit", "-q", "--allow-empty", "-m", "a side commit")
    side = head(vault)
    run_git(vault, "checkout", "-q", default)
    run_git(vault, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    return ("--ref", side), side[:7]


@pytest.mark.parametrize("place", [_another_branch_checked_out, _a_commit_off_the_default_line])
def test_a_canary_measurement_is_refused_off_the_default_branch_or_its_line_naming_it(
    place: Callable[[Path], tuple[tuple[str, ...], str]],
    models: ScriptedModels,
    vault_config: Path,
    template_vault: Path,
) -> None:
    wobble_canary(models, canary_world(models, template_vault))
    flags, named = place(template_vault)

    run = measure(models, 5, *flags)

    assert run.exit_code == 1, command_text(run)
    assert named in run.stdout + run.stderr, command_text(run)
    assert models.total_requests() == 0
