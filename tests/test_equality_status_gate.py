"""The status gate's state, at equality and under a band.

``wiki_status.gate`` says ``pass`` when the topic's last scalar is not worse than its baseline,
beyond the alarm multiple of the comparison's standard error. With no band that margin is zero:
a scalar equal to the baseline passes and one below it fails, as before the decision existed.
With a band in use the margin is the band's, and a reading below the baseline but within it
still passes. A band that is stale, or that cannot be told to apply (the golden set in force is
unknown), changes nothing. No baseline, or another instrument under it, is ``unknown``.
"""

from __future__ import annotations

import json
from pathlib import Path

from support.bound import append_metrics_record, write_loop_state
from support.principal import TEST_PRINCIPAL

from knotica.core.band import Band
from knotica.core.loop_state import LoopState, compute_gate, empty_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.status import gather_wiki_status
from knotica.core.transaction import VaultTransaction
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-instrument"
GOLDEN = "a" * 64
BASELINE = 0.60
SPREAD = 0.02
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# alarm multiple of three puts the margin at about 0.0849 below the baseline.
WITHIN_THE_MARGIN = BASELINE - 0.05
BEYOND_THE_MARGIN = BASELINE - 0.12


def _band() -> Band:
    return Band(
        spread=SPREAD,
        repeats=5,
        questions=20,
        measurement_ids=("20261208T100000Z-aaaaaaaa",),
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
        adopted_at="2026-12-08T10:30:00Z",
        multiples={},
    )


def _state(*, band: Band | None = None, harness: str | None = HARNESS) -> LoopState:
    return LoopState(
        topic=TOPIC, baseline_scalar=BASELINE, baseline_harness_version=harness, band=band
    )


# --- with no band, at equality -------------------------------------------------------


def test_a_scalar_equal_to_the_baseline_passes() -> None:
    gate = compute_gate(
        _state(), last_scalar=BASELINE, last_harness_version=HARNESS, golden_in_force=GOLDEN
    )

    assert gate == {"state": "pass", "baseline": BASELINE, "last_scalar": BASELINE}


def test_a_scalar_below_the_baseline_fails() -> None:
    gate = compute_gate(
        _state(), last_scalar=BASELINE - 0.001, last_harness_version=HARNESS, golden_in_force=GOLDEN
    )

    assert gate["state"] == "fail"


def test_a_scalar_above_the_baseline_passes() -> None:
    gate = compute_gate(
        _state(), last_scalar=BASELINE + 0.001, last_harness_version=HARNESS, golden_in_force=GOLDEN
    )

    assert gate["state"] == "pass"


def test_no_baseline_is_unknown() -> None:
    gate = compute_gate(
        empty_loop_state(TOPIC),
        last_scalar=BASELINE,
        last_harness_version=HARNESS,
        golden_in_force=GOLDEN,
    )

    assert gate == {"state": "unknown", "baseline": None, "last_scalar": BASELINE}


def test_another_instrument_under_the_scalar_is_unknown() -> None:
    gate = compute_gate(
        _state(), last_scalar=BASELINE, last_harness_version="another", golden_in_force=GOLDEN
    )

    assert gate["state"] == "unknown"


# --- under a band ------------------------------------------------------------------


def test_a_scalar_below_the_baseline_but_within_the_band_passes() -> None:
    gate = compute_gate(
        _state(band=_band()),
        last_scalar=WITHIN_THE_MARGIN,
        last_harness_version=HARNESS,
        golden_in_force=GOLDEN,
    )

    assert gate["state"] == "pass"


def test_a_scalar_below_the_baseline_beyond_the_band_fails() -> None:
    gate = compute_gate(
        _state(band=_band()),
        last_scalar=BEYOND_THE_MARGIN,
        last_harness_version=HARNESS,
        golden_in_force=GOLDEN,
    )

    assert gate["state"] == "fail"


def test_a_band_measured_on_another_golden_set_applies_no_margin() -> None:
    gate = compute_gate(
        _state(band=_band()),
        last_scalar=WITHIN_THE_MARGIN,
        last_harness_version=HARNESS,
        golden_in_force="b" * 64,
    )

    assert gate["state"] == "fail"


def test_an_unreadable_golden_set_applies_no_margin() -> None:
    gate = compute_gate(
        _state(band=_band()),
        last_scalar=WITHIN_THE_MARGIN,
        last_harness_version=HARNESS,
        golden_in_force=None,
    )

    assert gate["state"] == "fail"


# --- through wiki_status, which reads the golden set in force in the same call -----------


def _put_the_band_in_use(vault: Path, scalar: float) -> LocalFSStore:
    store = LocalFSStore(vault)
    with VaultTransaction(
        store,
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "freeze the golden set",
        principal=TEST_PRINCIPAL,
    ) as txn:
        txn.write(golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-08T11:00:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=20,
        corpus_ref="git:" + "b" * 40,
        artifact_ref=None,
    )
    append_metrics_record(store, vault, TOPIC, record, operation="loop", title="seed metrics")
    write_loop_state(
        store,
        vault,
        _state(band=_band()),
        operation=TransactionOperation.BAND_ADOPT,
        principal=TEST_PRINCIPAL,
    )
    return store


def test_the_status_payload_applies_the_band_of_the_golden_set_in_force(
    template_vault: Path,
) -> None:
    store = _put_the_band_in_use(template_vault, WITHIN_THE_MARGIN)

    payload = gather_wiki_status(store, template_vault, topic=TOPIC)

    assert payload["gate"]["state"] == "pass"


def test_the_status_payload_applies_no_margin_once_the_golden_set_is_gone(
    template_vault: Path,
) -> None:
    store = _put_the_band_in_use(template_vault, WITHIN_THE_MARGIN)
    with VaultTransaction(
        store,
        template_vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "lose the golden set",
        principal=TEST_PRINCIPAL,
    ) as txn:
        txn.write(golden_manifest_path(TOPIC), "not json")

    payload = gather_wiki_status(store, template_vault, topic=TOPIC)

    assert payload["gate"]["state"] == "fail"
