"""What the summary of ``wiki_status`` adds beside the gate and the loop: the band in use,
the gate's verdict, the baseline's run count and the topic's recorded measurements.

Driven through ``gather_wiki_status`` over a vault whose loop state, golden set, metrics
and measurement records are seeded the way their writers leave them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import run_git

from knotica.core.loop_state import loop_state_path
from knotica.core.metrics import append_metrics_record
from knotica.core.noise_stats import IndependenceCheck
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.record_noise import record_noise
from knotica.core.principal import Principal
from knotica.core.records import (
    MetricsComponents,
    MetricsRecord,
    NoiseMeasurement,
    NoiseQuestion,
    NoiseRun,
    NoiseScore,
)
from knotica.core.status import gather_wiki_status
from knotica.core.status_noise import RECORDED_MEASUREMENTS_LIMIT
from knotica.core.transaction import VaultTransaction
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-band-report"
GOLDEN = "a" * 64
CORPUS = "git:" + "1" * 40
BASELINE = 0.62
SPREAD = 0.012
STANDARD_ERROR = SPREAD * 2**0.5  # a one-run reading against a one-run baseline
MULTIPLES = {"better": 1.5, "worse": 2.5, "alarm": 4.0}
PERSON = Principal("human", "owner", "cli")
RUNNER = Principal("agent", "runner", "loop")
STORED_BAND: dict[str, Any] = {
    "spread": SPREAD,
    "repeats": 5,
    "questions": 3,
    "measurement_ids": ["20261208T100000Z-aaaa0001"],
    "harness_version": HARNESS,
    "golden_manifest_sha": GOLDEN,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": MULTIPLES,
}


def _commit_file(vault: Path, rel_path: str, text: str) -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    run_git(vault, "add", rel_path)
    run_git(vault, "commit", "-m", f"test: seed {rel_path}")


def _store_state(vault: Path, **fields: object) -> None:
    document = {
        "schema_version": 1,
        "topic": TOPIC,
        "baseline_policy": "best",
        "baseline_scalar": BASELINE,
        "baseline_harness_version": HARNESS,
        "baseline_golden_manifest_sha": GOLDEN,
        "updated_at": "2026-12-08T00:00:00Z",
        **fields,
    }
    with VaultTransaction(
        LocalFSStore(vault),
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "store",
        principal=RUNNER,
    ) as txn:
        txn.write(loop_state_path(TOPIC), json.dumps(document))


def _read(vault: Path, scalar: float) -> None:
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-08T00:00:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=3,
        corpus_ref=CORPUS,
        artifact_ref=None,
    )
    append_metrics_record(
        LocalFSStore(vault),
        vault,
        TOPIC,
        record,
        operation=TransactionOperation.EVAL_RECORD,
        title="seed a reading",
        principal=RUNNER,
    )


def _measurement(measurement_id: str, topic: str = TOPIC) -> NoiseMeasurement:
    scores = tuple(
        NoiseScore(qa_accuracy=0.8, citation_validity=1.0, quality=0.8, answer="a") for _ in (0, 1)
    )
    question = NoiseQuestion(
        id="golden-0000",
        scores=scores,
        flip_rate=0.0,
        accuracy_flip_rate=0.0,
        citation_flip_rate=0.0,
        answer_change_rate=0.0,
        regrade_flip_rate=0.0,
        variance_share=None,
    )
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=topic,
        corpus_ref=CORPUS,
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
        questions=1,
        repeats_asked=2,
        repeats=2,
        stopped_reason=None,
        runs=(NoiseRun(scalar=0.7, cost_usd=1.0), NoiseRun(scalar=0.72, cost_usd=1.0)),
        per_question=(question,),
        mean_scalar=0.71,
        pooled_spread=SPREAD,
        spread_of_runs=SPREAD,
        independence_check=IndependenceCheck.PASSED,
        spread=SPREAD,
        flip_rate=0.0,
        cost_usd=2.0,
    )


def _record(vault: Path, measurement_id: str) -> None:
    result = record_noise(
        LocalFSStore(vault), vault, _measurement(measurement_id), principal=PERSON
    )
    assert "error" not in result, result


def _id(day: int) -> str:
    return f"202612{day:02d}T100000Z-aaaa{day:04d}"


def _summary(vault: Path, topic: str = TOPIC) -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, topic=topic)


@pytest.fixture
def banded(template_vault: Path) -> Path:
    """The golden set in force and a one-run baseline with a band in use beside it."""
    switch_topic_on(template_vault, TOPIC)
    _commit_file(template_vault, golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    _store_state(template_vault, band=STORED_BAND)
    return template_vault


# --- the gate's verdict ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("reading", "verdict", "state"),
    [
        (BASELINE + 2 * STANDARD_ERROR, "better", "pass"),
        (BASELINE + 1 * STANDARD_ERROR, "within_noise", "pass"),
        (BASELINE - 1 * STANDARD_ERROR, "within_noise", "pass"),
        (BASELINE - 5 * STANDARD_ERROR, "worse", "fail"),
    ],
    ids=["beyond-better", "within-better", "within-alarm", "beyond-alarm"],
)
def test_the_gate_reports_the_decision_its_state_came_from(
    banded: Path, reading: float, verdict: str, state: str
) -> None:
    _read(banded, reading)

    gate = _summary(banded)["gate"]

    assert (gate["state"], gate["verdict"]) == (state, verdict)


def test_a_gate_with_no_baseline_reports_no_verdict_and_no_run_count(
    template_vault: Path,
) -> None:
    gate = _summary(template_vault)["gate"]

    assert (gate["state"], gate["verdict"], gate["baseline_runs"]) == ("unknown", None, None)


def test_a_gate_whose_baseline_is_of_another_instrument_reports_no_verdict(banded: Path) -> None:
    _store_state(banded, band=STORED_BAND, baseline_harness_version="another-instrument")
    _read(banded, BASELINE)

    gate = _summary(banded)["gate"]

    assert (gate["state"], gate["verdict"]) == ("unknown", None)


# --- the band and the run count --------------------------------------------------------


def test_the_gate_the_loop_and_the_row_carry_the_band_and_the_baselines_run_count(
    banded: Path,
) -> None:
    _store_state(banded, band=STORED_BAND, baseline_runs=7, baseline_measurements=[_id(8)])

    report = _summary(banded)

    assert report["gate"]["band"] == report["loop"]["band"] == report["topics"][0]["band"]
    assert report["gate"]["band"]["state"] == "in_use"
    assert (report["gate"]["baseline_runs"], report["loop"]["baseline_runs"]) == (7, 7)


def test_a_band_measured_on_another_golden_set_is_stale_in_every_report(banded: Path) -> None:
    _commit_file(banded, golden_manifest_path(TOPIC), json.dumps({"sha256": "b" * 64}))

    report = _summary(banded)

    bands = [report["gate"]["band"], report["loop"]["band"], report["topics"][0]["band"]]
    assert [(band["state"], band["reason"]) for band in bands] == [("stale", "golden set")] * 3


def test_a_topic_with_no_loop_state_reports_no_band(template_vault: Path) -> None:
    report = _summary(template_vault)

    assert report["topics"][0]["band"] == {"state": "none"}
    assert report["gate"]["band"] == {"state": "none"}


def test_a_summary_of_several_topics_leaves_the_gate_and_the_loop_without_a_band(
    banded: Path,
) -> None:
    _commit_file(banded, "other-topic/one.md", "# one\n")

    report = _summary(banded, topic="")

    assert len(report["topics"]) > 1
    for readout in (report["gate"], report["loop"]):
        assert (readout["band"], readout["baseline_runs"]) == (None, None)
    assert report["gate"]["verdict"] is None
    assert report["loop"]["recorded_measurements"] == []
    assert {row["topic"]: row["band"]["state"] for row in report["topics"]}[TOPIC] == "in_use"


# --- the recorded measurements ----------------------------------------------------------


def test_a_topic_with_no_measurements_lists_none(banded: Path) -> None:
    assert _summary(banded)["loop"]["recorded_measurements"] == []


def test_measurements_are_listed_newest_first_with_their_twelve_fields(banded: Path) -> None:
    for day in (3, 9, 5):
        _record(banded, _id(day))

    listed = _summary(banded)["loop"]["recorded_measurements"]

    assert [entry["measurement_id"] for entry in listed] == [_id(9), _id(5), _id(3)]
    assert len(listed[0]) == 12


def test_no_more_than_the_newest_ten_measurements_are_listed(banded: Path) -> None:
    days = range(1, RECORDED_MEASUREMENTS_LIMIT + 3)
    for day in days:
        _record(banded, _id(day))

    listed = _summary(banded)["loop"]["recorded_measurements"]

    assert [entry["measurement_id"] for entry in listed] == [_id(d) for d in reversed(days)][
        :RECORDED_MEASUREMENTS_LIMIT
    ]


def test_a_file_that_is_not_a_record_of_this_topic_is_skipped_and_the_rest_are_listed(
    banded: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _record(banded, _id(3))
    folder = f"{TOPIC}/.knotica/noise"
    _commit_file(banded, f"{folder}/{_id(9)}.json", "{not json")
    _commit_file(banded, f"{folder}/{_id(8)}.json", _measurement(_id(8), "other").to_json())
    _commit_file(banded, f"{folder}/{_id(7)}.json", _measurement(_id(6)).to_json())

    with caplog.at_level("WARNING"):
        listed = _summary(banded)["loop"]["recorded_measurements"]

    assert [entry["measurement_id"] for entry in listed] == [_id(3)]
    assert len(caplog.records) == 3
