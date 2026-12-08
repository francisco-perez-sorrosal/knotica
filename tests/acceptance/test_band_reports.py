"""Acceptance: wherever the scalar or the gate is reported, its band is reported beside it.

The summary of ``wiki_status`` (which ``knotica status --json`` prints), ``metrics_read``
and ``improve eval`` carry the topic's band: its state and, when one was ever put into
use, its spread, provenance and multiples. A topic with no band says so and never shows
a band of zero. The summary of one topic lists its recorded measurements. The status
table and ``home``, which report no scalar, stay as they are.

The loop state in ``fixtures/loop_state_before_the_band.json`` was written by knotica at
commit ee0c98c, before bands existed; ``{head}`` stands for the vault's own commit.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from drivers.bands import BandedTopic, banded_topic, measure, measured_topic
from drivers.entry_points import TOPIC, McpClient, run_cli
from drivers.evaluations import (
    LOOP_STATE_FILE,
    command_text,
    eval_table,
    golden_questions,
    head,
    loop_pass,
    metrics_read,
    ordinary_eval,
    seed_golden_set,
    summary,
)
from drivers.scripted_models import ScriptedModels, steady, wobbling
from support.vault import run_git

FIXTURES = Path(__file__).parent / "fixtures"
NO_BAND = {"state": "none"}
BAND_FIELDS = {
    "state",
    "spread",
    "repeats",
    "questions",
    "measurements",
    "harness_version",
    "golden_manifest_sha",
    "adopted_at",
    "multiples",
}
LISTED_MEASUREMENT_FIELDS = {
    "measurement_id",
    "recorded_at",
    "corpus_ref",
    "harness_version",
    "golden_manifest_sha",
    "questions",
    "repeats_asked",
    "repeats",
    "stopped_reason",
    "spread",
    "mean_scalar",
    "cost_usd",
}


@pytest.fixture
def models(vault_config: Path) -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def observed(models: ScriptedModels, template_vault: Path) -> list[str]:
    """A topic the loop observed once, with no band ever put into use."""
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models.script = steady(questions, 0.9)
    first = loop_pass(models, template_vault, "--no-arena")
    assert first.exit_code == 0, command_text(first)
    return questions


@pytest.fixture
def banded(models: ScriptedModels, template_vault: Path) -> BandedTopic:
    return banded_topic(models, template_vault)


# ---------------------------------------------------------------------------
# The summary of wiki_status
# ---------------------------------------------------------------------------


def test_with_no_band_the_gate_the_loop_and_the_topics_row_say_so_and_show_no_spread(
    observed: list[str],
) -> None:
    report = summary()

    bands = [report["gate"]["band"], report["loop"]["band"], report["topics"][0]["band"]]
    assert bands == [NO_BAND, NO_BAND, NO_BAND]


def test_with_a_band_in_use_the_gate_the_loop_and_the_topics_row_report_the_same_band(
    banded: BandedTopic,
) -> None:
    report = summary()

    gate_band = report["gate"]["band"]
    assert set(gate_band) == BAND_FIELDS
    assert gate_band["state"] == "in_use"
    assert float(gate_band["spread"]) == pytest.approx(banded.spread)
    assert set(gate_band["multiples"]) == {"better", "worse", "alarm"}
    assert report["loop"]["band"] == gate_band
    assert report["topics"][0]["band"] == gate_band


def test_the_summary_reports_the_baselines_run_count_in_the_gate_and_the_loop(
    observed: list[str],
) -> None:
    report = summary()

    assert (report["gate"]["baseline_runs"], report["loop"]["baseline_runs"]) == (1, 1)


def test_a_gate_whose_state_is_unknown_reports_no_verdict(vault_config: Path) -> None:
    status = summary()["gate"]

    assert status["state"] == "unknown"
    assert "verdict" in status and status["verdict"] is None


def test_a_summary_of_several_topics_puts_a_band_in_each_topic_row_and_none_in_the_gate_or_loop(
    banded: BandedTopic,
) -> None:
    created = McpClient().call("learn", {"action": "create_topic", "topic": "second-topic"})
    assert not created.is_error, created.payload

    report = summary(None)

    assert (report["gate"]["band"], report["loop"]["band"]) == (None, None)
    rows = {row["topic"]: row["band"]["state"] for row in report["topics"]}
    assert rows == {TOPIC: "in_use", "second-topic": "none"}


def test_status_json_prints_the_band_of_the_summary(
    banded: BandedTopic, isolated_home: Path
) -> None:
    completed = run_cli("status", "--json")

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["gate"]["band"]["state"] == "in_use"


# ---------------------------------------------------------------------------
# metrics_read and improve eval
# ---------------------------------------------------------------------------


def test_metrics_read_reports_the_band_in_use_at_its_top_level(banded: BandedTopic) -> None:
    band = metrics_read()["band"]

    assert band["state"] == "in_use"
    assert float(band["spread"]) == pytest.approx(banded.spread)


def test_metrics_read_says_no_band_is_in_use_at_its_top_level(observed: list[str]) -> None:
    assert metrics_read()["band"] == NO_BAND


def test_the_eval_json_carries_the_band_in_use(banded: BandedTopic, models: ScriptedModels) -> None:
    run = ordinary_eval(models)

    assert run.exit_code == 0, command_text(run)
    band = run.json()["band"]
    assert band["state"] == "in_use"
    assert float(band["spread"]) == pytest.approx(banded.spread)


def test_the_eval_table_prints_the_scalar_plus_or_minus_the_band_to_four_decimals(
    banded: BandedTopic, models: ScriptedModels
) -> None:
    scalar = ordinary_eval(models).json()["scalar"]

    table = eval_table(models)

    assert table.exit_code == 0, command_text(table)
    assert f"{scalar:.4f} ± {banded.spread:.4f}" in table.stdout, table.stdout


def test_the_eval_table_says_when_no_band_was_ever_put_into_use(
    observed: list[str], models: ScriptedModels
) -> None:
    table = eval_table(models)

    assert table.exit_code == 0, command_text(table)
    assert re.search(r"\d\.\d+ \(no band in use\)", table.stdout), table.stdout


def test_the_eval_table_says_when_the_band_put_into_use_is_stale(
    banded: BandedTopic, models: ScriptedModels, template_vault: Path
) -> None:
    revised = [f"{question} (revised)" for question in banded.questions]
    seed_golden_set(template_vault, revised, "replace the golden set")
    models.script = steady(revised, 0.9)
    assert loop_pass(models, template_vault, "--no-arena").exit_code == 0

    table = eval_table(models)

    assert table.exit_code == 0, command_text(table)
    assert re.search(r"\d\.\d+ \(no band in use: the adopted band is stale\)", table.stdout), (
        table.stdout
    )


# ---------------------------------------------------------------------------
# The surfaces that report no scalar
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", [("status",), ("home",)])
def test_the_status_table_and_home_still_show_no_scalar_and_no_band(
    command: tuple[str, ...], banded: BandedTopic, isolated_home: Path
) -> None:
    completed = run_cli(*command)

    assert completed.returncode == 0, completed.stderr
    assert "±" not in completed.stdout
    assert "no band in use" not in completed.stdout


# ---------------------------------------------------------------------------
# Recorded measurements, readable through tools
# ---------------------------------------------------------------------------


def test_the_summary_of_one_topic_lists_its_measurements_newest_first(
    models: ScriptedModels, template_vault: Path
) -> None:
    _, _, older = measured_topic(models, template_vault)
    models.script = wobbling(golden_questions())
    newer = measure(models, template_vault, 2)

    listed = summary()["loop"]["recorded_measurements"]

    assert [entry["measurement_id"] for entry in listed] == [
        newer.measurement_id,
        older.measurement_id,
    ]
    assert set(listed[0]) == LISTED_MEASUREMENT_FIELDS
    assert listed[0]["repeats"] == 2 and listed[1]["repeats"] == 5


def test_the_summary_lists_at_most_ten_measurements(
    models: ScriptedModels, template_vault: Path
) -> None:
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    models.script = wobbling(questions)
    taken = [measure(models, template_vault, 2).measurement_id for _ in range(11)]

    listed = summary()["loop"]["recorded_measurements"]

    assert [entry["measurement_id"] for entry in listed] == taken[::-1][:10]


def test_a_summary_of_several_topics_lists_no_measurements(
    models: ScriptedModels, template_vault: Path
) -> None:
    measured_topic(models, template_vault)
    created = McpClient().call("learn", {"action": "create_topic", "topic": "second-topic"})
    assert not created.is_error, created.payload

    assert summary(None)["loop"]["recorded_measurements"] == []


def test_a_topic_never_measured_lists_no_measurements(observed: list[str]) -> None:
    assert summary()["loop"]["recorded_measurements"] == []


# ---------------------------------------------------------------------------
# A loop state written before bands existed
# ---------------------------------------------------------------------------


def test_a_loop_state_written_before_bands_existed_still_reads_as_a_one_run_baseline_with_no_band(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    written = (FIXTURES / "loop_state_before_the_band.json").read_text(encoding="utf-8")
    state_file = template_vault / LOOP_STATE_FILE
    state_file.write_text(written.replace("{head}", head(template_vault)), encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "-m", "a loop state written before bands existed")

    status = summary()["gate"]

    assert status["baseline"] == pytest.approx(0.7818333333333333)
    assert (status["baseline_runs"], status["band"]) == (1, NO_BAND)
