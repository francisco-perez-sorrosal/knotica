"""Acceptance: a person's look at the canary, the record each look leaves, and what it never touches.

``improve eval --canary`` evaluates the frozen canary on the main evaluation's instrument at
the commit of the newest main reading, commits one reading whatever its outcome, and
writes nothing a main reader reads. ``--repeats`` measures the canary's noise into the
canary's own folder. These scenarios freeze a canary by hand beside a topic whose main
band is in use, run each act against scripted models, and read the vault from outside.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.canary_acts import evaluate, measure, measured, printed, reading_of, record_at
from drivers.canary_sets import (
    MEASUREMENTS_FOLDER,
    NOISE_FOLDER,
    READINGS_FOLDER,
    append_trainset_row,
    at_head,
    canary_body,
    canary_questions,
    commit_canary,
    everything_text,
    head,
    terms_found,
    tree_ids,
    write_canary_files,
)
from drivers.canary_world import World, canary_world, wobble_canary
from drivers.evaluations import (
    EVAL_RUNS_FOLDER,
    LOOP_STATE_FILE,
    METRICS_FILE,
    command_text,
    golden_questions,
    seed_golden_set,
)
from drivers.scripted_models import ANSWERER_MODEL, ScriptedModels
from drivers.vault_history import every_commit, principal_trailers
from support.vault import run_git

READING_FIELDS = {
    "reading_id", "topic", "principal", "recorded_at", "corpus_ref", "harness_version",
    "judge_samples", "models", "tokens", "cost_usd", "canary_manifest_sha", "questions",
    "outcome", "look", "scalar", "per_question", "paired_generation", "alarm",
    "detectable_loss", "detectable_loss_questions", "detectable_loss_upper",
    "detectable_loss_upper_questions",
}  # fmt: skip


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def world(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return canary_world(models, template_vault)


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------


def test_a_scored_reading_records_its_fields_its_look_and_its_pairing_with_the_newest_main_reading(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    run = evaluate(models)

    record = record_at(template_vault, run)
    commit = head(template_vault)
    assert run.exit_code == 0, command_text(run)
    assert READING_FIELDS <= set(record), sorted(record)
    assert (record["outcome"], record["look"]) == ("scored", 1)
    assert record["corpus_ref"] == f"git:{world.main_commit}"
    assert record["paired_generation"] == world.main_generation
    assert record["canary_manifest_sha"] == world.canary.sha256
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == "canary-record"
    assert str(printed(run)["record_path"]).startswith(READINGS_FOLDER)


def test_the_canary_scalar_is_the_mean_quality_of_its_questions_with_nothing_else_per_question(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    record = reading_of(models, template_vault)

    qualities = [float(row["quality"]) for row in record["per_question"]]
    assert record["scalar"] == pytest.approx(sum(qualities) / len(qualities))
    assert {tuple(sorted(row)) for row in record["per_question"]} == {
        ("citation_validity", "id", "qa_accuracy", "quality")
    }
    assert terms_found(everything_text(record), world.canary.questions) == []


def test_each_look_answers_and_grades_every_question_afresh_and_counts_one_more_look(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    reading_of(models, template_vault)
    models.reset_ledger()

    second = reading_of(models, template_vault)

    assert models.requests_to(ANSWERER_MODEL) == len(world.canary.questions)
    assert second["look"] == 2


def test_a_canary_evaluation_writes_no_main_record_and_leaves_main_files_as_they_were(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    watched = [METRICS_FILE, EVAL_RUNS_FOLDER, NOISE_FOLDER, LOOP_STATE_FILE]
    before = [tree_ids(template_vault, path) for path in watched]

    reading_of(models, template_vault)

    assert [tree_ids(template_vault, path) for path in watched] == before


def test_without_confirm_usd_the_evaluation_previews_its_pairing_for_free(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    run = evaluate(models, confirm_usd=None)

    preview = printed(run)
    assert (preview["preview"], preview["paired"]) == (True, world.main_generation)
    assert models.total_requests() == 0
    assert every_commit(template_vault) == before


def test_the_evaluation_is_refused_before_any_request_when_the_default_branch_is_not_checked_out(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "elsewhere")

    run = evaluate(models)

    assert run.exit_code == 1, command_text(run)
    assert "elsewhere" in run.stdout + run.stderr
    assert models.total_requests() == 0


def test_a_commit_reachable_only_through_a_merges_second_parent_is_refused_naming_it(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    default = run_git(template_vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(template_vault, "checkout", "-q", "-b", "side")
    run_git(template_vault, "commit", "-q", "--allow-empty", "-m", "a side commit")
    second_parent = head(template_vault)
    run_git(template_vault, "checkout", "-q", default)
    run_git(template_vault, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    run = evaluate(models, "--ref", second_parent)

    assert run.exit_code == 1, command_text(run)
    assert second_parent[:7] in run.stdout + run.stderr
    assert models.total_requests() == 0


# ---------------------------------------------------------------------------
# Outcomes other than scored
# ---------------------------------------------------------------------------


def test_a_reading_that_breaches_a_ceiling_is_recorded_unscored_and_prints_no_score(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    run = evaluate(models, "--max-total-tokens", "1")

    record = record_at(template_vault, run)
    assert run.exit_code == 1, command_text(run)
    assert (record["outcome"], record["scalar"], record["look"]) == ("ceiling", None, 1)
    assert "Average Metric" not in run.stdout + run.stderr
    assert '"scalar": 0' not in run.stdout


def test_a_reading_whose_request_fails_is_recorded_as_failed_and_counted(
    world: World, template_vault: Path
) -> None:
    failing = ScriptedModels({}, fail_on_answer=1)
    from drivers.canary_world import grade_canary

    grade_canary(failing, world, 0.7)
    run = evaluate(failing)

    record = record_at(template_vault, run)
    assert run.exit_code == 1, command_text(run)
    assert (record["outcome"], record["per_question"], record["look"]) == ("failed", None, 1)


# ---------------------------------------------------------------------------
# A topic with no canary, or one that cannot be loaded
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("repeats", [None, 5], ids=["evaluation", "measurement"])
def test_a_canary_act_on_a_topic_with_no_canary_exits_7(
    repeats: int | None, vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    models = ScriptedModels({})

    run = evaluate(models) if repeats is None else measure(models, repeats)

    assert run.exit_code == 7, command_text(run)
    assert models.total_requests() == 0


def _split_held_out(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions, split="held_out")
    return "manifest"


def _file_edited(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions)
    write_canary_files(vault, canary_body(questions[:2]), None)
    run_git(vault, "commit", "-q", "-am", "edit the canary by hand")
    return "seal"


def _trainset_row_equal(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions)
    append_trainset_row(vault, questions[0].question.upper())
    return "equal-text"


DAMAGE = [
    pytest.param(_split_held_out, id="manifest-of-another-split"),
    pytest.param(_file_edited, id="file-no-longer-matches"),
    pytest.param(_trainset_row_equal, id="trainset-row-equal"),
]


@pytest.mark.parametrize("damage", DAMAGE)
def test_an_unloadable_canary_refuses_its_evaluation_with_exit_1_naming_the_reason(
    damage, vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    reason = damage(template_vault)
    models = ScriptedModels({})

    run = evaluate(models)

    assert run.exit_code == 1, command_text(run)
    assert reason in run.stdout + run.stderr
    assert models.total_requests() == 0


# ---------------------------------------------------------------------------
# The canary's repeat measurement
# ---------------------------------------------------------------------------


def test_a_canary_measurement_records_in_the_canary_folder_with_answer_digests_and_every_look(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    wobble_canary(models, world)
    noise_before = tree_ids(template_vault, NOISE_FOLDER)

    record = measured(models, template_vault, 5)

    commit = head(template_vault)
    scores = [score for row in record["per_question"] for score in row["scores"]]
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == (
        "canary-noise-record"
    )
    assert tree_ids(template_vault, NOISE_FOLDER) == noise_before
    assert at_head(template_vault, MEASUREMENTS_FOLDER) is not None or tree_ids(
        template_vault, MEASUREMENTS_FOLDER
    )
    assert all("answer_sha256" in score and "answer" not in score for score in scores)
    assert [(run["look"], run["outcome"]) for run in record["runs"]] == [
        (look, "scored") for look in range(1, 6)
    ]
    assert record["canary_manifest_sha"] == world.canary.sha256


def test_the_canary_measurements_pooled_spread_weighs_quality_at_1(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    wobble_canary(models, world)

    record = measured(models, template_vault, 5)

    variances = []
    for row in record["per_question"]:
        values = [float(score["quality"]) for score in row["scores"]]
        mean = sum(values) / len(values)
        variances.append(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    expected = sum(variances) ** 0.5 / len(variances)
    assert record["pooled_spread"] == pytest.approx(expected)


def test_a_measurement_stopped_after_one_repeat_is_still_recorded_and_exits_1(
    world: World, template_vault: Path
) -> None:
    failing = ScriptedModels({}, fail_on_answer=len(world.canary.questions) + 1)
    wobble_canary(failing, world)
    before = every_commit(template_vault)

    run = measure(failing, 5)

    record = record_at(template_vault, run)
    assert run.exit_code == 1, command_text(run)
    assert len(every_commit(template_vault) - before) == 1
    assert [r["outcome"] for r in record["runs"]] == ["scored", "failed"]
    assert record["repeats"] == 1


def test_the_metadata_tree_lists_a_canary_folder_by_its_name_with_no_entry_inside_it(
    models: ScriptedModels, world: World, template_vault: Path
) -> None:
    from drivers.entry_points import McpClient

    result = McpClient().call(
        "tend", {"action": "vault_health", "vault_health_action": "metadata_tree"}
    )

    text = everything_text(result.payload)
    assert "canary" in text
    assert "canary.jsonl" not in text and "readings" not in text
