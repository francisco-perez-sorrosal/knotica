"""The loop's observation verdict, at equality and under a band.

A pass holds its baseline when its reading is not worse than it, beyond the alarm multiple of
the comparison's standard error. With no band that margin is zero: a reading equal to the
baseline holds and one below it regresses, as before the decision existed. With a band in use
the margin is the band's, and a reading below the baseline but within it still holds, files no
gap and starts no race. A band that is stale changes nothing. A re-freeze after the instrument
changed is never a regression, and with no baseline the pass holds.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from support.baseline_moved import HARNESS, TOPIC, clear_by_hand, set_by_hand, stored_baseline
from support.bound import LoopDecision, LoopRunner, wrap_harness_result
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

from knotica.core.band import Band
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import LoopStage, read_loop_state, write_loop_state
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
# alarm multiple of three puts the margin at about 0.0849 below the baseline.
WITHIN_THE_MARGIN = BASELINE - 0.05
BEYOND_THE_MARGIN = BASELINE - 0.12


def _evaluating(scalar: float, *, harness_version: str = HARNESS) -> Callable[..., object]:
    """An evaluation that commits its metrics on a clone and returns ``scalar``."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-loop-verdict-")), ref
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
            harness_version=harness_version,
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


def _observe(
    vault: Path, reading: float, *, harness_version: str = HARNESS, auto_baseline: bool = True
) -> LoopCycleResult:
    runner = LoopRunner(
        vault,
        TOPIC,
        evaluate=_evaluating(reading, harness_version=harness_version),
        arena_enabled=False,
    )
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    (vault / TOPIC / "loop-verdict-note.md").write_text("# note\n\nnew content\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: content the pass observes")
    return runner.observe_default(auto_baseline=auto_baseline)


def _observed_against_a_baseline(
    vault: Path, reading: float, *, banded: bool = False, golden: str = GOLDEN
) -> LoopCycleResult:
    set_by_hand(vault, BASELINE)
    if banded:
        _put_a_band_in_use(vault, golden_in_force=golden)
    return _observe(vault, reading)


def _stage(vault: Path) -> LoopStage:
    stored = read_loop_state(LocalFSStore(vault), TOPIC)
    assert stored is not None
    return stored.stage


# --- with no band, at equality -------------------------------------------------------


def test_a_reading_equal_to_the_baseline_holds(template_vault: Path) -> None:
    result = _observed_against_a_baseline(template_vault, BASELINE)

    assert result.decision is LoopDecision.pass_
    assert _stage(template_vault) is LoopStage.passed


def test_a_reading_below_the_baseline_regresses(template_vault: Path) -> None:
    result = _observed_against_a_baseline(template_vault, BASELINE - 0.001)

    assert result.decision is LoopDecision.fail
    assert _stage(template_vault) is LoopStage.failed


def test_a_re_freeze_after_an_instrument_change_is_never_a_regression(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE, harness_version="harness-old")

    result = _observe(template_vault, BASELINE - 0.3, harness_version="harness-new")

    assert result.decision is LoopDecision.pass_
    assert stored_baseline(template_vault) == (pytest.approx(BASELINE - 0.3), "harness-new")


def test_a_pass_with_no_baseline_holds_without_taking_one(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    clear_by_hand(template_vault)

    result = _observe(template_vault, 0.3, auto_baseline=False)

    assert result.decision is LoopDecision.pass_
    assert stored_baseline(template_vault)[0] is None


# --- under a band ------------------------------------------------------------------


def test_a_reading_below_the_baseline_but_within_the_band_holds(template_vault: Path) -> None:
    result = _observed_against_a_baseline(template_vault, WITHIN_THE_MARGIN, banded=True)

    assert result.decision is LoopDecision.pass_
    assert _stage(template_vault) is LoopStage.passed


def test_a_reading_below_the_baseline_beyond_the_band_regresses(template_vault: Path) -> None:
    result = _observed_against_a_baseline(template_vault, BEYOND_THE_MARGIN, banded=True)

    assert result.decision is LoopDecision.fail
    assert _stage(template_vault) is LoopStage.failed


def test_a_band_measured_on_another_golden_set_applies_no_margin(template_vault: Path) -> None:
    result = _observed_against_a_baseline(
        template_vault, WITHIN_THE_MARGIN, banded=True, golden="b" * 64
    )

    assert result.decision is LoopDecision.fail
