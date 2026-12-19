"""Behavior of ``knotica.core.operations.adopt_band``: a person's act on a topic's band.

Putting measurements into use pools their repeats, recomputes the spread from the kept
scores and sets the band, its multiples and, with ``mean``, the baseline, in one
``band-adopt`` commit. Naming ``none`` takes the band out of use and leaves the baseline and
its policy as stored. Every refusal writes nothing and names its reason. These tests drive
the operation against a real vault, with records committed by the real ``noise-record``
operation and a golden set and metrics history committed in front of it.
"""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import git_head_sha, run_git

from knotica.core.errors import ErrorCode
from knotica.core.loop_state import (
    LoopState,
    baseline_identity,
    loop_state_path,
    read_loop_state,
)
from knotica.core.metrics import append_metrics_record
from knotica.core.noise_stats import IndependenceCheck
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.adopt_band import adopt_band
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
from knotica.core.transaction import VaultTransaction
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-adopt-band"
GOLDEN = "a" * 64
CORPUS = "git:" + "1" * 40
STORED_SCALAR = 0.62
PERSON = Principal("human", "owner", "cli")
RUNNER = Principal("agent", "runner", "loop")
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

FIRST_ID = "20261208T100000Z-aaaa0001"
SECOND_ID = "20261209T100000Z-aaaa0002"
FIRST_SCALARS = (0.70, 0.72, 0.68)
FIRST_QUALITIES = ((0.8, 0.9, 0.7), (0.6, 0.6, 0.7), (0.9, 0.8, 0.9))
SECOND_SCALARS = (0.71, 0.69)
SECOND_QUALITIES = ((0.85, 0.75), (0.65, 0.6), (0.9, 0.85))
#: What a record says of itself; never what the adoption may use.
RECORDED_SUMMARY = 0.999
POOLED_REPEATS = len(FIRST_SCALARS) + len(SECOND_SCALARS)
POOLED_MEAN = statistics.fmean(FIRST_SCALARS + SECOND_SCALARS)
FAR_BELOW_THE_MEAN = 0.30

STORED_BAND: dict[str, Any] = {
    "spread": 0.012,
    "repeats": 5,
    "questions": 3,
    "measurement_ids": [FIRST_ID],
    "harness_version": HARNESS,
    "golden_manifest_sha": GOLDEN,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": {"better": 1.5, "worse": 2.5, "alarm": 4.0},
}


# --- the vault in front of the act ----------------------------------------------------


def _measurement(
    measurement_id: str,
    scalars: tuple[float, ...],
    qualities: tuple[tuple[float, ...], ...],
    **shared: str,
) -> NoiseMeasurement:
    """A record of ``qualities[question][repeat]``; its own summary deliberately wrong."""
    questions = tuple(
        NoiseQuestion(
            id=f"golden-{index:04d}",
            scores=tuple(
                NoiseScore(qa_accuracy=q, citation_validity=1.0, quality=q, answer="a") for q in row
            ),
            flip_rate=0.0,
            accuracy_flip_rate=0.0,
            citation_flip_rate=0.0,
            answer_change_rate=0.0,
            regrade_flip_rate=0.0,
            variance_share=None,
        )
        for index, row in enumerate(qualities)
    )
    fields: dict[str, Any] = {
        "corpus_ref": CORPUS,
        "harness_version": HARNESS,
        "golden_manifest_sha": GOLDEN,
        **shared,
    }
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=TOPIC,
        questions=len(questions),
        repeats_asked=len(scalars),
        repeats=len(scalars),
        stopped_reason=None,
        runs=tuple(NoiseRun(scalar=s, cost_usd=1.0) for s in scalars),
        per_question=questions,
        mean_scalar=RECORDED_SUMMARY,
        pooled_spread=RECORDED_SUMMARY,
        spread_of_runs=RECORDED_SUMMARY,
        independence_check=IndependenceCheck.PASSED,
        spread=RECORDED_SUMMARY,
        flip_rate=0.0,
        cost_usd=float(len(scalars)),
        **fields,
    )


def _record(vault: Path, record: NoiseMeasurement) -> None:
    result = record_noise(LocalFSStore(vault), vault, record, principal=PERSON)
    assert "error" not in result, result


def _commit_file(vault: Path, rel_path: str, text: str) -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    run_git(vault, "add", rel_path)
    run_git(vault, "commit", "-m", f"test: seed {rel_path}")


def _store_state(vault: Path, **overrides: object) -> LoopState:
    """Commit a one-run baseline under policy ``best``, as the runner left it."""
    document = {
        "schema_version": 1,
        "topic": TOPIC,
        "baseline_policy": "best",
        "baseline_scalar": STORED_SCALAR,
        "baseline_harness_version": HARNESS,
        "baseline_corpus_ref": "git:stored",
        "baseline_golden_manifest_sha": GOLDEN,
        "last_error": "stored",
        "cursors": {"loop/c/one": "0" * 40},
        "updated_at": "2026-12-08T00:00:00Z",
        **overrides,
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
    return _stored(vault)


def _stored(vault: Path) -> LoopState:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None, "the stored loop state must stay readable"
    return state


def _newest_reading(vault: Path, scalar: float) -> None:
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


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """The golden set in force, two measurements of it and a stored one-run baseline."""
    switch_topic_on(template_vault, TOPIC)
    _commit_file(template_vault, golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    _record(template_vault, _measurement(FIRST_ID, FIRST_SCALARS, FIRST_QUALITIES))
    _record(template_vault, _measurement(SECOND_ID, SECOND_SCALARS, SECOND_QUALITIES))
    _store_state(template_vault)
    return template_vault


def _adopt(vault: Path, *ids: str, **options: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {"principal": PERSON, "now": NOW, **options}
    return adopt_band(LocalFSStore(vault), vault, topic=TOPIC, ids=ids, **arguments)


def _refusal(result: dict[str, Any]) -> str:
    assert result.get("error", {}).get("code") == ErrorCode.INVALID_ARGUMENT.value, result
    return str(result["error"]["message"])


def _commit_count(vault: Path) -> int:
    return int(run_git(vault, "rev-list", "--count", "HEAD").strip())


# --- what a measurement must be to be put into use ------------------------------------


def test_an_id_naming_no_measurement_is_refused_and_writes_nothing(vault: Path) -> None:
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, "20261210T000000Z-deadbeef"))

    assert "'20261210T000000Z-deadbeef' names no measurement" in message
    assert git_head_sha(vault) == head


def test_an_id_that_reaches_a_record_by_another_name_names_no_measurement(vault: Path) -> None:
    head = git_head_sha(vault)
    by_another_name = f"../noise/{FIRST_ID}"

    message = _refusal(_adopt(vault, by_another_name, SECOND_ID))

    assert f"'{by_another_name}' names no measurement" in message
    assert git_head_sha(vault) == head


def test_a_record_of_another_topic_under_this_topics_name_names_no_measurement(
    vault: Path,
) -> None:
    stray = "20261210T000000Z-cccc0003"
    of_another_topic = replace(
        _measurement(stray, FIRST_SCALARS, FIRST_QUALITIES), topic="another-topic"
    )
    _commit_file(vault, f"{TOPIC}/.knotica/noise/{stray}.json", of_another_topic.to_json())
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, stray, SECOND_ID))

    assert f"'{stray}' names no measurement of topic '{TOPIC}'" in message
    assert git_head_sha(vault) == head


def test_an_unreadable_record_is_refused_naming_it(vault: Path) -> None:
    broken = "20261210T000000Z-bbbb0003"
    _commit_file(vault, f"{TOPIC}/.knotica/noise/{broken}.json", "{not json")
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, broken))

    assert f"the record of measurement '{broken}' is unreadable" in message
    assert git_head_sha(vault) == head


def test_naming_no_measurement_is_refused(vault: Path) -> None:
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault))

    assert "no measurement was named" in message
    assert git_head_sha(vault) == head


def test_naming_one_measurement_twice_is_refused(vault: Path) -> None:
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID, FIRST_ID))

    assert "name one measurement twice" in message
    assert git_head_sha(vault) == head


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("corpus_ref", "git:" + "2" * 40),
        ("harness_version", "another-instrument"),
        ("golden_manifest_sha", "b" * 64),
    ],
)
def test_measurements_that_differ_in_how_they_were_taken_are_refused(
    vault: Path, field: str, other: str
) -> None:
    third = "20261210T100000Z-aaaa0003"
    _record(vault, _measurement(third, SECOND_SCALARS, SECOND_QUALITIES, **{field: other}))
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, third))

    assert f"the measurements differ in {field}" in message
    assert git_head_sha(vault) == head


def test_measurements_at_different_commits_are_refused_naming_both_commits_and_the_way_out(
    vault: Path,
) -> None:
    later = "20261210T100000Z-aaaa0003"
    other = "git:" + "2" * 40
    _record(vault, _measurement(later, SECOND_SCALARS, SECOND_QUALITIES, corpus_ref=other))

    message = _refusal(_adopt(vault, FIRST_ID, later))

    assert (CORPUS in message, other in message) == (True, True)
    assert "corpus" in message
    assert f"improve eval --repeats K --ref {CORPUS.removeprefix('git:')}" in message


def test_fewer_than_five_repeats_in_all_are_refused(vault: Path) -> None:
    third = "20261210T100000Z-aaaa0003"
    _record(vault, _measurement(third, SECOND_SCALARS, SECOND_QUALITIES))
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, SECOND_ID, third))

    assert "hold 4 repeats in all, fewer than the 5" in message
    assert git_head_sha(vault) == head


def test_a_pooled_spread_of_zero_is_refused(vault: Path) -> None:
    still = "20261210T100000Z-aaaa0003"
    _record(vault, _measurement(still, (0.7,) * 5, ((0.8,) * 5, (0.6,) * 5, (0.9,) * 5)))
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, still))

    assert "the pooled spread is zero" in message
    assert git_head_sha(vault) == head


@pytest.mark.parametrize("multiple", [-0.5, 10.5, math.nan])
def test_a_multiple_outside_zero_to_ten_is_refused(vault: Path, multiple: float) -> None:
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID, multiples={"worse": multiple}))

    assert "a multiple must be a number from 0 to 10" in message
    assert git_head_sha(vault) == head


def test_measurements_of_a_golden_set_no_longer_in_force_are_refused(vault: Path) -> None:
    _commit_file(vault, golden_manifest_path(TOPIC), json.dumps({"sha256": "c" * 64}))
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID))

    assert f"golden set {GOLDEN} is not the one in force" in message
    assert git_head_sha(vault) == head


def test_keeping_a_baseline_the_topic_does_not_have_is_refused(vault: Path) -> None:
    _store_state(vault, baseline_scalar=None, baseline_harness_version=None)
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID))

    assert f"topic '{TOPIC}' has no baseline to keep" in message
    assert git_head_sha(vault) == head


def test_keeping_a_baseline_set_under_another_instrument_is_refused(vault: Path) -> None:
    _store_state(vault, baseline_harness_version="another-instrument")
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID))

    assert "the baseline was set under instrument another-instrument" in message
    assert git_head_sha(vault) == head


def test_a_mean_the_newest_reading_falls_far_below_is_refused_as_unreachable(
    vault: Path,
) -> None:
    _newest_reading(vault, FAR_BELOW_THE_MEAN)
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, FIRST_ID, SECOND_ID, baseline_from="mean"))

    assert f"refusing to freeze baseline {POOLED_MEAN:.4f}" in message
    assert git_head_sha(vault) == head


def test_an_adoption_by_a_principal_that_is_not_a_person_is_refused_by_the_writer(
    vault: Path,
) -> None:
    head = git_head_sha(vault)

    result = _adopt(vault, FIRST_ID, SECOND_ID, principal=RUNNER)

    assert result["error"]["code"] == ErrorCode.ACCESS_DENIED.value
    assert git_head_sha(vault) == head


# --- what putting measurements into use sets ------------------------------------------


def test_an_adoption_is_one_band_adopt_commit_returning_the_band_in_use(vault: Path) -> None:
    commits = _commit_count(vault)

    result = _adopt(vault, SECOND_ID, FIRST_ID)

    assert _commit_count(vault) == commits + 1
    trailer = "--format=%(trailers:key=Knotica-Operation,valueonly)"
    assert run_git(vault, "log", "-1", trailer).strip() == "band-adopt"
    assert result["band"]["state"] == "in_use"
    assert result["band"]["measurements"] == [FIRST_ID, SECOND_ID]
    assert result["band"]["adopted_at"] == "2026-12-09T12:00:00Z"


def test_two_measurements_pool_to_the_spread_recomputed_from_their_kept_scores(
    vault: Path,
) -> None:
    pooled_rows = [a + b for a, b in zip(FIRST_QUALITIES, SECOND_QUALITIES, strict=True)]
    variances = [statistics.variance(row) for row in pooled_rows]
    expected = 0.85 * math.sqrt(math.fsum(variances)) / len(pooled_rows)

    _adopt(vault, FIRST_ID, SECOND_ID)

    band = _stored(vault).band
    assert band is not None
    assert band.spread == pytest.approx(expected)
    assert (band.repeats, band.questions) == (POOLED_REPEATS, len(pooled_rows))


def test_keeping_the_baseline_changes_no_other_field_but_the_time(vault: Path) -> None:
    stored = _stored(vault)

    _adopt(vault, FIRST_ID, SECOND_ID, baseline_from="keep")

    after = _stored(vault)
    assert after.band is not None
    unchanged = {"band", "updated_at"}
    assert after.model_dump(exclude=unchanged) == stored.model_dump(exclude=unchanged)


def test_keeping_a_mean_baseline_keeps_its_run_count_and_its_measurements(banded: Path) -> None:
    _adopt(banded, FIRST_ID, SECOND_ID, baseline_from="keep")

    after = _stored(banded)
    assert (after.baseline_runs, after.baseline_measurements) == (7, (FIRST_ID, SECOND_ID))


def test_a_mean_sets_the_baseline_its_run_count_and_its_measurements(vault: Path) -> None:
    _adopt(vault, SECOND_ID, FIRST_ID, baseline_from="mean")

    after = _stored(vault)
    assert after.baseline_scalar == pytest.approx(POOLED_MEAN)
    assert (after.baseline_runs, after.baseline_measurements) == (
        POOLED_REPEATS,
        (FIRST_ID, SECOND_ID),
    )
    assert (
        after.baseline_harness_version,
        after.baseline_corpus_ref,
        after.baseline_golden_manifest_sha,
    ) == (HARNESS, CORPUS, GOLDEN)
    assert after.baseline_policy == "best"


def test_a_mean_the_newest_reading_reaches_is_set(vault: Path) -> None:
    _newest_reading(vault, POOLED_MEAN)

    result = _adopt(vault, FIRST_ID, SECOND_ID, baseline_from="mean")

    assert result["band"]["state"] == "in_use"
    assert _stored(vault).baseline_scalar == pytest.approx(POOLED_MEAN)


def test_a_mean_needs_no_stored_baseline(vault: Path) -> None:
    _store_state(vault, baseline_scalar=None, baseline_harness_version=None)

    _adopt(vault, FIRST_ID, SECOND_ID, baseline_from="mean")

    assert _stored(vault).baseline_runs == POOLED_REPEATS


def test_a_given_multiple_is_set_and_an_absent_one_keeps_the_topics(vault: Path) -> None:
    _store_state(vault, band=STORED_BAND)

    _adopt(vault, FIRST_ID, SECOND_ID, multiples={"better": 1.0})

    band = _stored(vault).band
    assert band is not None
    assert band.multiples.model_dump() == {"better": 1.0, "worse": 2.5, "alarm": 4.0}


def test_an_absent_multiple_takes_its_default_when_the_topic_has_no_band(vault: Path) -> None:
    _adopt(vault, FIRST_ID, SECOND_ID, multiples={"alarm": 5.0})

    band = _stored(vault).band
    assert band is not None
    assert band.multiples.model_dump() == {"better": 2.0, "worse": 2.0, "alarm": 5.0}


# --- taking the band out of use -------------------------------------------------------


@pytest.fixture
def banded(vault: Path) -> Path:
    """A topic whose band is in use beside a mean baseline of seven runs."""
    _store_state(
        vault,
        band=STORED_BAND,
        baseline_runs=7,
        baseline_measurements=[FIRST_ID, SECOND_ID],
    )
    return vault


@pytest.mark.parametrize(
    ("ids", "options", "reason"),
    [
        (("none", FIRST_ID), {}, "names no measurement besides it"),
        (("none",), {"baseline_from": "mean"}, "cannot take baseline_from 'mean'"),
        (("none",), {"multiples": {"better": 1.0}}, "so it takes none"),
    ],
    ids=["with-an-id", "with-mean", "with-a-multiple"],
)
def test_the_off_form_with_anything_beside_it_is_refused(
    banded: Path, ids: tuple[str, ...], options: dict[str, Any], reason: str
) -> None:
    head = git_head_sha(banded)

    message = _refusal(_adopt(banded, *ids, **options))

    assert reason in message
    assert git_head_sha(banded) == head


def test_the_off_form_on_a_topic_with_no_band_is_refused(vault: Path) -> None:
    head = git_head_sha(vault)

    message = _refusal(_adopt(vault, "none"))

    assert f"topic '{TOPIC}' has no band to take out of use" in message
    assert git_head_sha(vault) == head


def test_the_off_form_removes_the_band_and_leaves_the_baseline_its_runs_and_policy(
    banded: Path,
) -> None:
    stored = _stored(banded)
    commits = _commit_count(banded)

    result = _adopt(banded, "none")

    after = _stored(banded)
    assert (after.band, result["band"]) == (None, {"state": "none"})
    assert baseline_identity(after) == baseline_identity(stored)
    assert (after.baseline_policy, after.baseline_runs) == ("best", 7)
    assert _commit_count(banded) == commits + 1
