"""Acceptance: a person puts measurements into use, in one recorded act, or is told why not.

Putting one or more measurements into use sets the topic's band (their pooled spread),
its three multiples and, when asked for the mean, the baseline, in one ``band-adopt``
commit that changes nothing else. A request that does not meet what a band must rest
on is refused, writing nothing and naming the reason. These scenarios measure a topic
against scripted models, act over MCP and on the command line, and read the band back
through ``wiki_status``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from drivers.bands import (
    DEFAULT_MULTIPLES,
    Measurement,
    adopt_from_cli,
    adopt_over_mcp,
    band_returned,
    golden_set_replaced,
    take_band_out_of_use_over_mcp,
    error_of,
    gate,
    gate_band,
    measure,
    measured_topic,
    tracked_state,
)
from drivers.evaluations import (
    EVAL_RUNS_FOLDER,
    METRICS_FILE,
    command_text,
    commit_unrelated_change,
    default_branch_commits_since,
    files_changed_by,
    golden_questions,
    head,
    improve_loop,
    loop_pass,
    loop_state,
    seed_golden_set,
    tracked_tree,
)
from drivers.noise_records import spread_of
from drivers.scripted_models import ScriptedModels, steady, wobbling
from drivers.vault_history import principal, principal_trailers

LOG_FILE = "log.md"


@pytest.fixture
def models(vault_config: Path) -> ScriptedModels:
    return ScriptedModels({})


# ---------------------------------------------------------------------------
# One act, one commit
# ---------------------------------------------------------------------------


def test_a_person_puts_a_measurement_into_use_over_mcp_in_one_band_adopt_commit(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    before = head(template_vault)

    result = adopt_over_mcp([measurement.measurement_id])

    assert not result.is_error, result.payload
    (commit,) = default_branch_commits_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal(
        "human", "owner", "mcp", "band-adopt"
    )
    changed = set(files_changed_by(template_vault, commit)) - {LOG_FILE}
    untouched = {METRICS_FILE, measurement.record_path}
    assert changed and changed & untouched == set(), changed
    assert not any(path.startswith(EVAL_RUNS_FOLDER) for path in changed), changed


def test_the_band_put_into_use_is_the_measurements_spread_with_its_provenance_and_default_multiples(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    record = measurement.record

    band = band_returned(adopt_over_mcp([measurement.measurement_id]))

    assert band["state"] == "in_use"
    assert float(band["spread"]) == pytest.approx(float(record["spread"]))
    assert (band["repeats"], band["questions"]) == (record["repeats"], record["questions"])
    assert list(band["measurements"]) == [measurement.measurement_id]
    assert band["harness_version"] == record["harness_version"]
    assert band["golden_manifest_sha"] == record["golden_manifest_sha"]
    assert band["adopted_at"]
    assert band["multiples"] == DEFAULT_MULTIPLES


def test_keeping_the_baseline_changes_no_other_field_of_the_loops_state(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    before = loop_state(template_vault)

    adopt_over_mcp([measurement.measurement_id])

    after = loop_state(template_vault)
    kept = {key: value for key, value in before.items() if key != "updated_at"}
    assert {key: after.get(key) for key in kept} == kept


def test_putting_a_measurement_into_use_from_the_command_line_sets_the_same_band(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    before = head(template_vault)

    run = adopt_from_cli(models, template_vault, [measurement.measurement_id])

    assert run.exit_code == 0, command_text(run)
    (commit,) = default_branch_commits_since(template_vault, before)
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == "band-adopt"
    band = gate_band()
    assert band["state"] == "in_use"
    assert float(band["spread"]) == pytest.approx(float(measurement.record["spread"]))
    assert band["multiples"] == DEFAULT_MULTIPLES


def test_putting_the_mean_into_use_sets_the_baseline_to_the_mean_of_the_pooled_repeats(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    runs = [float(run["scalar"]) for run in measurement.record["runs"]]

    band_returned(adopt_over_mcp([measurement.measurement_id], baseline_from="mean"))

    status = gate()
    assert float(status["baseline"]) == pytest.approx(sum(runs) / len(runs))
    assert status["baseline_runs"] == len(runs)


def _commit_measured(measurement: Measurement) -> str:
    """The commit a measurement was taken at, as its record names it."""
    return str(measurement.record["corpus_ref"]).removeprefix("git:")


def test_two_measurements_put_into_use_together_pool_their_repeats(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, first = measured_topic(models, template_vault, repeats=3)
    models.script = wobbling(golden_questions())
    # The first measurement's own record moved the vault's head, so the second names the
    # commit the first was taken at: measurements pool only when taken at one commit.
    second = measure(models, template_vault, 3, "--ref", _commit_measured(first))

    band = band_returned(adopt_over_mcp([first.measurement_id, second.measurement_id]))

    assert band["repeats"] == 6
    assert sorted(band["measurements"]) == sorted([first.measurement_id, second.measurement_id])
    assert float(band["spread"]) == pytest.approx(
        spread_of([first.record, second.record]).spread, abs=1e-9
    )


def test_a_multiple_given_is_set_and_one_not_given_keeps_the_value_the_topic_has(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    band_returned(adopt_over_mcp([measurement.measurement_id], better=1.5))

    band = band_returned(adopt_over_mcp([measurement.measurement_id], alarm=4))

    assert band["multiples"] == {"better": 1.5, "worse": 2, "alarm": 4}


def test_the_multiples_given_on_the_command_line_are_the_ones_reported(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)

    run = adopt_from_cli(
        models,
        template_vault,
        [measurement.measurement_id],
        "--better-multiple",
        "2.5",
        "--worse-multiple",
        "1",
        "--alarm-multiple",
        "3.5",
    )

    assert run.exit_code == 0, command_text(run)
    assert gate_band()["multiples"] == {"better": 2.5, "worse": 1, "alarm": 3.5}


# ---------------------------------------------------------------------------
# What a band must rest on
# ---------------------------------------------------------------------------


def _unknown_id(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    measured_topic(models, vault)
    return {"ids": ["no-such-measurement"], "words": ["no-such-measurement"]}


def _too_few_repeats(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    _, _, measurement = measured_topic(models, vault, repeats=4)
    return {"ids": [measurement.measurement_id], "words": ["5", "repeats"]}


def _no_movement(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    questions, _, _ = measured_topic(models, vault, repeats=2)
    models.script = steady(questions, 0.8)
    measurement = measure(models, vault, 5)
    return {"ids": [measurement.measurement_id], "words": ["spread"]}


def _multiple_above_ten(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    _, _, measurement = measured_topic(models, vault)
    return {"ids": [measurement.measurement_id], "words": ["better"], "multiples": {"better": 11}}


def _negative_multiple(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    _, _, measurement = measured_topic(models, vault)
    return {"ids": [measurement.measurement_id], "words": ["alarm"], "multiples": {"alarm": -0.5}}


def _no_baseline_to_keep(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    questions = golden_questions()
    seed_golden_set(vault, questions)
    models.script = wobbling(questions)
    measurement = measure(models, vault, 5)
    return {"ids": [measurement.measurement_id], "words": ["baseline"]}


def _measured_on_a_golden_set_no_longer_in_force(
    models: ScriptedModels, vault: Path
) -> dict[str, Any]:
    questions, _, measurement = measured_topic(models, vault)
    golden_set_replaced(models, vault, questions)
    return {"ids": [measurement.measurement_id], "words": ["golden"]}


def _mean_measured_on_a_golden_set_no_longer_in_force(
    models: ScriptedModels, vault: Path
) -> dict[str, Any]:
    case = _measured_on_a_golden_set_no_longer_in_force(models, vault)
    return {**case, "baseline_from": "mean"}


def _measured_at_two_commits(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    _, _, first = measured_topic(models, vault, repeats=3)
    commit_unrelated_change(vault, "between-the-measurements")
    models.script = wobbling(golden_questions())
    second = measure(models, vault, 3)
    return {"ids": [first.measurement_id, second.measurement_id], "words": ["corpus"]}


def _unreachable_mean(models: ScriptedModels, vault: Path) -> dict[str, Any]:
    # The newest reading is far below what the repeats averaged.
    _, _, measurement = measured_topic(models, vault, pass_grade=0.2)
    return {
        "ids": [measurement.measurement_id],
        "words": ["unreachable"],
        "baseline_from": "mean",
    }


REFUSALS = [
    pytest.param(_unknown_id, id="an-id-naming-no-measurement"),
    pytest.param(_too_few_repeats, id="fewer-than-five-repeats"),
    pytest.param(_no_movement, id="a-spread-of-zero"),
    pytest.param(_multiple_above_ten, id="a-multiple-above-ten"),
    pytest.param(_negative_multiple, id="a-negative-multiple"),
    pytest.param(_no_baseline_to_keep, id="keeping-a-baseline-the-topic-does-not-have"),
    pytest.param(
        _measured_on_a_golden_set_no_longer_in_force,
        id="keeping-the-baseline-with-a-measurement-of-a-replaced-golden-set",
    ),
    pytest.param(
        _mean_measured_on_a_golden_set_no_longer_in_force,
        id="the-mean-of-a-measurement-of-a-replaced-golden-set",
    ),
    pytest.param(_measured_at_two_commits, id="measurements-of-two-commits"),
    pytest.param(_unreachable_mean, id="a-mean-the-newest-reading-cannot-reach"),
]


@pytest.mark.parametrize("situation", REFUSALS)
def test_a_request_a_band_cannot_rest_on_is_refused_over_mcp_naming_why_and_writing_nothing(
    situation: Callable[[ScriptedModels, Path], dict[str, Any]],
    models: ScriptedModels,
    template_vault: Path,
) -> None:
    case = situation(models, template_vault)
    before = tracked_state(template_vault)

    result = adopt_over_mcp(
        case["ids"], baseline_from=case.get("baseline_from"), **case.get("multiples", {})
    )

    error = error_of(result)
    assert error.get("code") == "INVALID_ARGUMENT", result.payload
    message = str(error.get("message", ""))
    assert [word for word in case["words"] if word not in message] == [], message
    assert tracked_state(template_vault) == before


@pytest.mark.parametrize("situation", REFUSALS[:3])
def test_a_request_a_band_cannot_rest_on_exits_1_on_the_command_line_writing_nothing(
    situation: Callable[[ScriptedModels, Path], dict[str, Any]],
    models: ScriptedModels,
    template_vault: Path,
) -> None:
    case = situation(models, template_vault)
    before = tracked_state(template_vault)

    run = adopt_from_cli(models, template_vault, case["ids"])

    assert run.exit_code == 1, command_text(run)
    assert [word for word in case["words"] if word not in run.stderr] == [], run.stderr
    assert tracked_state(template_vault) == before


@pytest.mark.parametrize(
    "flags",
    [
        pytest.param(("--baseline-from", "mean"), id="baseline-from"),
        pytest.param(("--better-multiple", "2"), id="better-multiple"),
        pytest.param(("--worse-multiple", "2"), id="worse-multiple"),
        pytest.param(("--alarm-multiple", "3"), id="alarm-multiple"),
    ],
)
def test_a_flag_of_the_adoption_without_the_adoption_exits_2_writing_nothing(
    flags: tuple[str, ...], models: ScriptedModels, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    run = improve_loop(models, template_vault, "--set-baseline", "0.5", *flags)

    assert run.exit_code == 2, command_text(run)
    assert tracked_state(template_vault) == before


def test_the_adoption_cannot_be_combined_with_another_mode_of_improve_loop(
    models: ScriptedModels, template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    run = improve_loop(models, template_vault, "--adopt-band", "some-measurement", "--once")

    assert run.exit_code == 2, command_text(run)
    assert tracked_state(template_vault) == before
    assert models.total_requests() == 0


# ---------------------------------------------------------------------------
# What keeps the band, and what an adoption's commit asks of the loop
# ---------------------------------------------------------------------------


def test_a_record_of_the_loops_state_without_a_reading_keeps_a_mean_baseline_its_runs_and_the_band(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    band_returned(adopt_over_mcp([measurement.measurement_id], baseline_from="mean", worse=3))
    before = (gate()["baseline"], gate()["baseline_runs"], gate_band())

    marked = improve_loop(models, template_vault, "--mark-observed")

    assert marked.exit_code == 0, command_text(marked)
    assert (gate()["baseline"], gate()["baseline_runs"], gate_band()) == before


def test_a_pass_that_finds_only_an_adoptions_commit_since_it_last_observed_evaluates_nothing(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, measurement = measured_topic(models, template_vault)
    band_returned(adopt_over_mcp([measurement.measurement_id]))
    metrics_before = tracked_tree(template_vault, METRICS_FILE)
    models.reset_ledger()

    loop_pass(models, template_vault, "--no-arena")

    assert models.total_requests() == 0, models.ledgers
    assert tracked_tree(template_vault, METRICS_FILE) == metrics_before


# ---------------------------------------------------------------------------
# Taking a band out of use
# ---------------------------------------------------------------------------


@pytest.fixture
def band_on_a_mean_under_best(models: ScriptedModels, template_vault: Path) -> dict[str, Any]:
    """A topic under the policy best whose baseline is the mean of a band put into use."""
    _, _, measurement = measured_topic(models, template_vault)
    assert improve_loop(models, template_vault, "--baseline-policy", "best").exit_code == 0
    band_returned(adopt_over_mcp([measurement.measurement_id], baseline_from="mean"))
    state = loop_state(template_vault)
    return {key: value for key, value in state.items() if key.startswith("baseline")}


def test_naming_none_over_mcp_takes_the_band_out_of_use_in_one_band_adopt_commit(
    band_on_a_mean_under_best: dict[str, Any], template_vault: Path
) -> None:
    before = head(template_vault)

    result = take_band_out_of_use_over_mcp()

    assert not result.is_error, result.payload
    (commit,) = default_branch_commits_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal(
        "human", "owner", "mcp", "band-adopt"
    )
    assert gate_band() == {"state": "none"}


def test_taking_the_band_out_of_use_leaves_the_baseline_its_run_count_and_its_policy(
    band_on_a_mean_under_best: dict[str, Any], template_vault: Path
) -> None:
    runs_before = gate()["baseline_runs"]

    take_band_out_of_use_over_mcp()

    state = loop_state(template_vault)
    kept = {key: value for key, value in state.items() if key.startswith("baseline")}
    assert kept == band_on_a_mean_under_best
    assert (gate()["baseline_runs"], state["baseline_policy"]) == (runs_before, "best")


def test_naming_none_on_the_command_line_takes_the_band_out_of_use(
    band_on_a_mean_under_best: dict[str, Any], models: ScriptedModels, template_vault: Path
) -> None:
    run = adopt_from_cli(models, template_vault, ["none"])

    assert run.exit_code == 0, command_text(run)
    assert gate_band() == {"state": "none"}


OFF_FORM_MISUSE = [
    pytest.param({"measurements": "none,another-measurement"}, id="none-with-another-id"),
    pytest.param({"baseline_from": "mean"}, id="none-with-the-mean"),
    pytest.param({"better_multiple": 2}, id="none-with-a-multiple"),
]


@pytest.mark.parametrize("extra", OFF_FORM_MISUSE)
def test_taking_the_band_out_of_use_with_anything_else_is_refused_over_mcp_writing_nothing(
    extra: dict[str, Any], band_on_a_mean_under_best: dict[str, Any], template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    error = error_of(take_band_out_of_use_over_mcp(**extra))

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert tracked_state(template_vault) == before


@pytest.mark.parametrize(
    "flags",
    [
        pytest.param(("none", "another-measurement"), id="none-with-another-id"),
        pytest.param(("none", "--baseline-from", "mean"), id="none-with-the-mean"),
        pytest.param(("none", "--alarm-multiple", "3"), id="none-with-a-multiple"),
    ],
)
def test_taking_the_band_out_of_use_with_anything_else_exits_2_on_the_command_line(
    flags: tuple[str, ...],
    band_on_a_mean_under_best: dict[str, Any],
    models: ScriptedModels,
    template_vault: Path,
) -> None:
    before = tracked_state(template_vault)

    run = improve_loop(models, template_vault, "--adopt-band", *flags)

    assert run.exit_code == 2, command_text(run)
    assert tracked_state(template_vault) == before


def test_taking_a_band_out_of_use_when_there_is_none_is_refused_writing_nothing(
    models: ScriptedModels, template_vault: Path
) -> None:
    measured_topic(models, template_vault)
    before = tracked_state(template_vault)

    error = error_of(take_band_out_of_use_over_mcp())
    run = adopt_from_cli(models, template_vault, ["none"])

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert run.exit_code == 1, command_text(run)
    assert tracked_state(template_vault) == before
