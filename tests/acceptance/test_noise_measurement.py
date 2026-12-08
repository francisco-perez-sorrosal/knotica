"""Acceptance: a repeat run measures a topic's run-to-run noise and records it in the vault.

Asked for K repeats, ``improve eval`` evaluates the topic K times at one commit, each
time answering and grading every question afresh, and commits one record of what it
measured. These scenarios run it against scripted models that report every request
they receive, then read the record back from the vault's default branch and hold what
it reports to the specification's own rules, recomputed from the scores it keeps.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from drivers.bands import GENEROUS_USD, measure
from drivers.entry_points import TOPIC, Declaration
from drivers.evaluations import (
    TOPIC_FOLDER,
    command_text,
    default_branch_commits_since,
    files_changed_by,
    golden_questions,
    head,
    ordinary_eval,
    repeat_run,
    seed_golden_set,
)
from drivers.noise_records import (
    independence_margin,
    rates_of,
    read_record,
    record_blob,
    spread_of,
    topic_flip_rate,
)
from drivers.scripted_models import (
    ANSWERER_MODEL,
    JUDGE_MODEL,
    ScriptedModels,
    shocked,
    wobbling,
)
from drivers.vault_history import principal, principal_trailers
from support.vault import run_git

REPEATS = 5
LOG_FILE = "log.md"


@pytest.fixture
def questions(vault_config: Path, template_vault: Path) -> list[str]:
    """A topic with a frozen golden set of three questions on the configured vault."""
    asked = golden_questions()
    seed_golden_set(template_vault, asked)
    return asked


# ---------------------------------------------------------------------------
# Every repeat is a cold evaluation
# ---------------------------------------------------------------------------


def test_a_repeat_run_answers_and_grades_every_question_afresh_even_after_the_same_commit_was_evaluated(
    questions: list[str],
) -> None:
    models = ScriptedModels(wobbling(questions))
    assert ordinary_eval(models).exit_code == 0
    answers_per_evaluation = models.requests_to(ANSWERER_MODEL)
    grades_per_evaluation = models.requests_to(JUDGE_MODEL)
    assert answers_per_evaluation == len(questions), models.ledgers
    models.reset_ledger()

    run = repeat_run(models, REPEATS, confirm_usd=GENEROUS_USD)

    assert run.exit_code == 0, command_text(run)
    assert models.requests_to(ANSWERER_MODEL) == REPEATS * answers_per_evaluation
    assert models.requests_to(JUDGE_MODEL) == REPEATS * grades_per_evaluation


def test_a_repeat_run_keeps_every_questions_grade_and_answer_text_from_every_repeat(
    questions: list[str], template_vault: Path
) -> None:
    script = wobbling(questions)
    models = ScriptedModels(script)

    record = measure(models, template_vault, REPEATS).record

    kept = {
        question["id"]: [(s["qa_accuracy"], s["answer"]) for s in question["scores"]]
        for question in record["per_question"]
    }
    scripted = {
        f"golden-{index:04d}": [(step.grade, step.answer) for step in script[question]][:REPEATS]
        for index, question in enumerate(questions)
    }
    assert kept == scripted


def test_each_repeat_of_a_question_carries_its_accuracy_citation_validity_quality_and_answer(
    questions: list[str], template_vault: Path
) -> None:
    record = measure(ScriptedModels(wobbling(questions)), template_vault, REPEATS).record

    fields = {
        tuple(sorted(score)) for question in record["per_question"] for score in question["scores"]
    }
    repeats_kept = {len(question["scores"]) for question in record["per_question"]}
    assert fields == {("answer", "citation_validity", "qa_accuracy", "quality")}
    assert repeats_kept == {REPEATS}


def test_each_repeats_cost_is_what_its_requests_cost_at_the_list_prices_of_the_pinned_models(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))

    record = measure(models, template_vault, REPEATS).record

    expected_per_repeat = models.priced_usd() / REPEATS
    costs = [float(run["cost_usd"]) for run in record["runs"]]
    assert costs == pytest.approx([expected_per_repeat] * REPEATS, rel=1e-6)
    assert float(record["cost_usd"]) == pytest.approx(models.priced_usd(), rel=1e-6)


# ---------------------------------------------------------------------------
# One record, committed to the default branch
# ---------------------------------------------------------------------------


def test_a_repeat_run_commits_one_noise_record_in_the_topics_machine_folder_by_the_owner(
    questions: list[str], template_vault: Path
) -> None:
    before = head(template_vault)

    measurement = measure(ScriptedModels(wobbling(questions)), template_vault, REPEATS)

    (commit,) = default_branch_commits_since(template_vault, before)
    path = measurement.record_path
    assert principal_trailers(template_vault, commit) == principal(
        "human", "owner", "cli", "noise-record"
    )
    assert set(files_changed_by(template_vault, commit)) - {LOG_FILE} == {path}
    assert path.startswith(f"{TOPIC_FOLDER}/"), path
    assert not path.endswith("metrics.jsonl") and "/eval-runs/" not in path, path


def test_the_record_names_its_measurement_topic_commit_instrument_and_repeats(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    evaluated = ordinary_eval(models)
    assert evaluated.exit_code == 0, command_text(evaluated)
    instrument = evaluated.json()["harness_version"]
    measured_commit = head(template_vault)

    measurement = measure(models, template_vault, REPEATS)

    record = measurement.record
    assert record["measurement_id"] == measurement.measurement_id
    assert record["topic"] == TOPIC
    assert record["corpus_ref"] == f"git:{measured_commit}"
    assert record["harness_version"] == instrument
    assert isinstance(record["golden_manifest_sha"], str) and record["golden_manifest_sha"]
    assert (record["questions"], record["repeats_asked"], record["repeats"]) == (
        3,
        REPEATS,
        REPEATS,
    )
    assert record["stopped_reason"] is None
    assert len(record["runs"]) == REPEATS
    assert float(record["cost_usd"]) == pytest.approx(
        sum(float(r["cost_usd"]) for r in record["runs"])
    )


def test_a_repeat_run_declared_by_an_agent_is_not_refused_and_its_record_names_the_agent(
    questions: list[str], template_vault: Path
) -> None:
    before = head(template_vault)

    run = repeat_run(
        ScriptedModels(wobbling(questions)),
        REPEATS,
        confirm_usd=GENEROUS_USD,
        declaration=Declaration("agent", "noise-meter"),
    )

    assert run.exit_code == 0, command_text(run)
    (commit,) = default_branch_commits_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal(
        "agent", "noise-meter", "cli", "noise-record"
    )


def test_a_later_repeat_run_records_a_new_measurement_and_never_rewrites_an_earlier_one(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    first = measure(models, template_vault, REPEATS)
    first_blob = record_blob(template_vault, first.record_path)

    second = measure(models, template_vault, REPEATS)

    assert second.measurement_id != first.measurement_id
    assert second.record_path != first.record_path
    assert record_blob(template_vault, first.record_path) == first_blob
    history = run_git(template_vault, "log", "--format=%H", "--", first.record_path).split()
    assert len(history) == 1, "the earlier record must have been committed once and never again"


def test_a_repeat_run_leaves_no_clone_of_the_vault_behind(
    questions: list[str], template_vault: Path
) -> None:
    clones_before = _git_repositories_under(Path(tempfile.gettempdir()))
    worktrees_before = _worktree_paths(template_vault)

    measure(ScriptedModels(wobbling(questions)), template_vault, REPEATS)

    assert _git_repositories_under(Path(tempfile.gettempdir())) - clones_before == set()
    assert _worktree_paths(template_vault) == worktrees_before


def _git_repositories_under(root: Path) -> set[Path]:
    return {head_file.parent.parent for head_file in root.glob("**/.git/HEAD")}


def _worktree_paths(vault: Path) -> list[str]:
    """Where the vault's worktrees are; each one's head is left out, since the record's commit moves it."""
    listing = run_git(vault, "worktree", "list", "--porcelain")
    return [line for line in listing.splitlines() if line.startswith("worktree ")]


# ---------------------------------------------------------------------------
# What the record reports, recomputed from what it keeps
# ---------------------------------------------------------------------------

SCRIPTS = [
    pytest.param(wobbling, "passed", id="questions-moving-out-of-step"),
    pytest.param(shocked, "failed", id="a-shock-shared-by-every-question"),
]


@pytest.mark.parametrize(("script", "check"), SCRIPTS)
def test_the_spread_a_record_reports_is_the_one_its_kept_scores_give(
    script: object, check: str, questions: list[str], template_vault: Path
) -> None:
    record = measure(ScriptedModels(script(questions)), template_vault, REPEATS).record  # type: ignore[operator]

    expected = spread_of([record])
    assert abs(independence_margin([record]) - 1) > 0.05, (
        "the scripted scores sit on the check's limit"
    )
    assert expected.independence_check == check, "the script does not reach the intended check"
    assert record["independence_check"] == check
    assert float(record["mean_scalar"]) == pytest.approx(expected.mean_scalar, abs=1e-9)
    assert float(record["pooled_spread"]) == pytest.approx(expected.pooled_spread, abs=1e-9)
    assert float(record["spread_of_runs"]) == pytest.approx(expected.spread_of_runs, abs=1e-9)
    assert float(record["spread"]) == pytest.approx(expected.spread, abs=1e-9)


def test_each_questions_flip_rates_and_variance_share_are_the_ones_its_kept_scores_give(
    questions: list[str], template_vault: Path
) -> None:
    record = measure(ScriptedModels(wobbling(questions)), template_vault, REPEATS).record

    expected = rates_of(record)
    reported = {
        str(question["id"]): (
            question["flip_rate"],
            question["accuracy_flip_rate"],
            question["citation_flip_rate"],
            question["answer_change_rate"],
            question["regrade_flip_rate"],
            question["variance_share"],
        )
        for question in record["per_question"]
    }
    assert reported == {
        question: pytest.approx(
            (
                rates.flip_rate,
                rates.accuracy_flip_rate,
                rates.citation_flip_rate,
                rates.answer_change_rate,
                rates.regrade_flip_rate,
                rates.variance_share,
            ),
            abs=1e-9,
        )
        for question, rates in expected.items()
    }
    assert float(record["flip_rate"]) == pytest.approx(topic_flip_rate(record), abs=1e-9)


def test_a_question_whose_answer_never_changes_shows_its_moves_as_regrades(
    questions: list[str], template_vault: Path
) -> None:
    # The scripted second question keeps one answer text while its grade moves.
    record = measure(ScriptedModels(wobbling(questions)), template_vault, REPEATS).record

    second = next(q for q in record["per_question"] if q["id"] == "golden-0001")
    assert second["answer_change_rate"] == 0
    assert second["regrade_flip_rate"] == pytest.approx(second["accuracy_flip_rate"])
    assert second["regrade_flip_rate"] > 0


def test_the_record_is_read_from_the_path_the_command_names(
    questions: list[str], template_vault: Path
) -> None:
    run = repeat_run(ScriptedModels(wobbling(questions)), REPEATS, confirm_usd=GENEROUS_USD)

    assert run.exit_code == 0, command_text(run)
    output = run.json()
    assert (
        read_record(template_vault, str(output["record_path"]))["measurement_id"]
        == output["measurement_id"]
    )
