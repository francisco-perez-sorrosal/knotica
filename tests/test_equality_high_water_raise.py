"""The high-water raise under the baseline policy ``best``, at equality and under a band.

A pass that reads a scalar above its baseline raises the baseline to it under ``best``,
by the margin the band in use puts around the baseline, the alarm multiple of the
comparison's standard error. With no band that margin is zero: a reading equal to the
baseline does not raise it and one above does, as before the decision existed. With a
band in use a reading above the baseline but within the margin leaves it where it is.
Under ``latest`` nothing raises. A band that is stale changes nothing.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest
from support.baseline_moved import HARNESS, TOPIC, set_by_hand, stored_baseline
from support.bound import LoopRunner, seed_baseline_policy, wrap_harness_result
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

from knotica.core.band import Band
from knotica.core.loop_state import read_loop_state, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.evals.golden import golden_manifest_path
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

BASELINE = 0.60
GOLDEN = "a" * 64
SPREAD = 0.02
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# alarm multiple of three puts the margin at about 0.0849 above the baseline.
WITHIN_THE_MARGIN = BASELINE + 0.05
BEYOND_THE_MARGIN = BASELINE + 0.12

Policy = Literal["latest", "best"]


def _evaluating(scalar: float) -> Callable[..., object]:
    """An evaluation that commits its metrics on a clone and returns ``scalar``."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-high-water-")), ref
        )
        marker = clone.root / TOPIC / ".knotica" / "loop-eval-marker.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"scalar={scalar}\n", encoding="utf-8")
        run_git(clone.root, "add", "-A")
        run_git(clone.root, "commit", "-m", f"eval: record scalar {scalar}")
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-08T00:00:00Z",
            generation=1,
            harness_version=HARNESS,
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _band(golden: str = GOLDEN) -> Band:
    return Band(
        spread=SPREAD,
        repeats=5,
        questions=20,
        measurement_ids=("20261208T100000Z-aaaaaaaa",),
        harness_version=HARNESS,
        golden_manifest_sha=golden,
        adopted_at="2026-12-08T10:30:00Z",
        multiples={},
    )


def _put_a_band_in_use(vault: Path, *, golden_in_force: str = GOLDEN) -> None:
    """Freeze a golden set with the digest ``golden_in_force`` and adopt a band measured on ``GOLDEN``."""
    store = LocalFSStore(vault)
    with VaultTransaction(
        store,
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "freeze the golden set",
        principal=TEST_PRINCIPAL,
    ) as txn:
        txn.write(golden_manifest_path(TOPIC), json.dumps({"sha256": golden_in_force}))
    stored = read_loop_state(store, TOPIC)
    assert stored is not None
    write_loop_state(
        store,
        vault,
        stored.model_copy(update={"band": _band()}),
        operation=TransactionOperation.BAND_ADOPT,
        principal=TEST_PRINCIPAL,
    )


def _observe(vault: Path, reading: float) -> None:
    runner = LoopRunner(vault, TOPIC, evaluate=_evaluating(reading), arena_enabled=False)
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    (vault / TOPIC / "high-water-note.md").write_text("# note\n\nnew content\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: content the pass observes")
    runner.observe_default()


def _baseline_after_observing(
    vault: Path, reading: float, *, policy: Policy, banded: bool = False, golden: str = GOLDEN
) -> float | None:
    set_by_hand(vault, BASELINE)
    seed_baseline_policy(LocalFSStore(vault), vault, TOPIC, policy)
    if banded:
        _put_a_band_in_use(vault, golden_in_force=golden)
    _observe(vault, reading)
    return stored_baseline(vault)[0]


# --- with no band, at equality -------------------------------------------------------


def test_a_reading_equal_to_a_best_baseline_does_not_raise_it(template_vault: Path) -> None:
    assert _baseline_after_observing(template_vault, BASELINE, policy="best") == BASELINE


def test_a_reading_above_a_best_baseline_raises_it(template_vault: Path) -> None:
    raised = _baseline_after_observing(template_vault, BASELINE + 0.001, policy="best")

    assert raised == pytest.approx(BASELINE + 0.001)


def test_a_reading_above_a_latest_baseline_does_not_raise_it(template_vault: Path) -> None:
    assert _baseline_after_observing(template_vault, BEYOND_THE_MARGIN, policy="latest") == BASELINE


# --- under a band ------------------------------------------------------------------


def test_a_reading_above_a_best_baseline_but_within_the_band_does_not_raise_it(
    template_vault: Path,
) -> None:
    kept = _baseline_after_observing(template_vault, WITHIN_THE_MARGIN, policy="best", banded=True)

    assert kept == BASELINE


def test_a_reading_above_a_best_baseline_beyond_the_band_raises_it(template_vault: Path) -> None:
    raised = _baseline_after_observing(
        template_vault, BEYOND_THE_MARGIN, policy="best", banded=True
    )

    assert raised == pytest.approx(BEYOND_THE_MARGIN)


def test_a_band_measured_on_another_golden_set_applies_no_margin(template_vault: Path) -> None:
    raised = _baseline_after_observing(
        template_vault, WITHIN_THE_MARGIN, policy="best", banded=True, golden="b" * 64
    )

    assert raised == pytest.approx(WITHIN_THE_MARGIN)
