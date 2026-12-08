"""The refusal to freeze an unreachable baseline, at equality and under a band.

A proposed baseline is refused when the newest reading on its instrument is worse than it,
beyond the worse multiple of the comparison's standard error. With no band that margin is
zero: a baseline equal to the newest reading is allowed and one above it is refused, as it
was before the decision existed. With a band in use the margin is the band's, and it shrinks
as the baseline averages more runs. A band that is stale or absent changes nothing.

The first group goes through the two freeze entry points of the runner and holds at equality
whichever way the comparison is made; the second reads the refusal's decision directly.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from support.bound import LoopRunner
from support.vault import git_head_sha, run_git

from knotica.core.band import Band, InUse, NoBand, Stale
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import loop_state_path, refuse_unreachable
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.transaction import VaultTransaction
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-instrument"
GOLDEN = "a" * 64
NEWEST = 0.80
SPREAD = 0.02
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# worse multiple of two puts the margin at about 0.0566 below the baseline.
WITHIN_THE_MARGIN = NEWEST + 0.05
BEYOND_THE_MARGIN = NEWEST + 0.07
RUNNER = Principal("agent", "runner-under-test", "loop")


def _seed_metrics_history(vault: Path, scalars: list[float], harness: str = HARNESS) -> None:
    path = vault / TOPIC / ".knotica" / "metrics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        MetricsRecord(
            topic=TOPIC,
            timestamp=f"2026-07-18T00:0{generation}:00Z",
            generation=generation,
            harness_version=harness,
            scalar=scalar,
            components=MetricsComponents(
                qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
            ),
            n_examples=1,
            corpus_ref="git:seeded",
            artifact_ref=None,
        ).to_json_line()
        for generation, scalar in enumerate(scalars, start=1)
    ]
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: seed metrics history")


def _band(**overrides: Any) -> Band:
    return Band(
        **{
            "spread": SPREAD,
            "repeats": 5,
            "questions": 20,
            "measurement_ids": ("20261208T100000Z-aaaaaaaa",),
            "harness_version": HARNESS,
            "golden_manifest_sha": GOLDEN,
            "adopted_at": "2026-12-08T10:30:00Z",
            "multiples": {},
            **overrides,
        }
    )


def _put_the_band_in_use(vault: Path, band: Band) -> None:
    """Commit the golden set's manifest and a loop state holding ``band``, as a person left them."""
    store = LocalFSStore(vault)
    document = {"schema_version": 1, "topic": TOPIC, "band": band.model_dump(mode="json")}
    with VaultTransaction(
        store,
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "store a band",
        principal=RUNNER,
    ) as txn:
        txn.write(golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
        txn.write(loop_state_path(TOPIC), json.dumps(document))


@pytest.fixture
def runner(template_vault: Path) -> LoopRunner:
    _seed_metrics_history(template_vault, [0.60, NEWEST])
    return LoopRunner(template_vault, TOPIC, evaluate=lambda *_: None, arena_enabled=False)


# --- at equality, through the runner's two freeze entry points -----------------------


def test_a_baseline_equal_to_the_newest_reading_may_be_set(runner: LoopRunner) -> None:
    state = runner.set_baseline(NEWEST, harness_version=HARNESS)

    assert state.baseline_scalar == NEWEST


def test_a_baseline_above_the_newest_reading_is_refused_as_unreachable(runner: LoopRunner) -> None:
    with pytest.raises(KnoticaError, match="unreachable") as refused:
        runner.set_baseline(NEWEST + 0.001, harness_version=HARNESS)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT


def test_a_baseline_with_no_comparable_history_may_be_set(template_vault: Path) -> None:
    _seed_metrics_history(template_vault, [0.60], harness="some-other-instrument")
    runner = LoopRunner(template_vault, TOPIC, evaluate=lambda *_: None, arena_enabled=False)

    assert runner.set_baseline(0.99, harness_version=HARNESS).baseline_scalar == 0.99


def test_the_high_water_pick_equal_to_the_newest_reading_is_frozen(template_vault: Path) -> None:
    _seed_metrics_history(template_vault, [0.60, 0.70, NEWEST])
    runner = LoopRunner(template_vault, TOPIC, evaluate=lambda *_: None, arena_enabled=False)

    assert runner.rebaseline("best").baseline_scalar == NEWEST


def test_the_high_water_pick_above_the_newest_reading_is_refused_as_unreachable(
    template_vault: Path,
) -> None:
    _seed_metrics_history(template_vault, [0.60, 0.90, NEWEST])
    runner = LoopRunner(template_vault, TOPIC, evaluate=lambda *_: None, arena_enabled=False)

    with pytest.raises(KnoticaError, match="unreachable"):
        runner.rebaseline("best")


# --- under a band, through the runner ------------------------------------------------


def test_with_a_band_a_baseline_within_the_worse_multiple_above_the_newest_reading_may_be_set(
    template_vault: Path, runner: LoopRunner
) -> None:
    _put_the_band_in_use(template_vault, _band())

    state = runner.set_baseline(WITHIN_THE_MARGIN, harness_version=HARNESS)

    assert state.baseline_scalar == WITHIN_THE_MARGIN
    assert state.band == _band(), "freezing a baseline leaves the band as stored"


def test_with_a_band_a_baseline_beyond_the_worse_multiple_is_refused_and_nothing_is_written(
    template_vault: Path, runner: LoopRunner
) -> None:
    _put_the_band_in_use(template_vault, _band())
    before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError, match="unreachable"):
        runner.set_baseline(BEYOND_THE_MARGIN, harness_version=HARNESS)

    assert git_head_sha(template_vault) == before


def test_a_band_stored_for_another_golden_set_changes_nothing(
    template_vault: Path, runner: LoopRunner
) -> None:
    _put_the_band_in_use(template_vault, _band(golden_manifest_sha="b" * 64))

    with pytest.raises(KnoticaError, match="unreachable"):
        runner.set_baseline(WITHIN_THE_MARGIN, harness_version=HARNESS)


def test_the_high_water_pick_is_judged_under_the_band_in_use(
    template_vault: Path, runner: LoopRunner
) -> None:
    _seed_metrics_history(template_vault, [0.60, NEWEST + 0.05, NEWEST])
    _put_the_band_in_use(template_vault, _band())

    assert runner.rebaseline("best").baseline_scalar == NEWEST + 0.05


# --- the decision itself -------------------------------------------------------------


def _refuse(scalar: float, newest: float | None, *, runs: int = 1, status: Any = NoBand()) -> None:
    refuse_unreachable(scalar, newest, baseline_runs=runs, status=status)


def test_with_no_reading_to_compare_nothing_is_refused() -> None:
    _refuse(0.99, None, status=InUse(_band()))


@pytest.mark.parametrize("scalar", [math.nan, math.inf])
def test_a_baseline_that_is_not_a_finite_number_is_refused_even_under_a_band(
    scalar: float,
) -> None:
    with pytest.raises(KnoticaError, match="unreachable"):
        _refuse(scalar, NEWEST, status=InUse(_band(multiples={"worse": 10.0})))


def test_the_margin_shrinks_as_the_baseline_averages_more_runs() -> None:
    status = InUse(_band())

    _refuse(WITHIN_THE_MARGIN, NEWEST, runs=1, status=status)
    with pytest.raises(KnoticaError, match="unreachable"):
        _refuse(WITHIN_THE_MARGIN, NEWEST, runs=4, status=status)


def test_a_stale_band_leaves_the_margin_at_zero() -> None:
    with pytest.raises(KnoticaError, match="unreachable"):
        _refuse(WITHIN_THE_MARGIN, NEWEST, status=Stale(_band(), "instrument"))


def test_the_margin_is_the_worse_multiple_not_the_better_one() -> None:
    status = InUse(_band(multiples={"better": 0.0, "worse": 4.0}))

    _refuse(NEWEST + 0.10, NEWEST, status=status)
    with pytest.raises(KnoticaError, match="unreachable"):
        _refuse(NEWEST + 0.12, NEWEST, status=status)


def test_the_refusal_names_both_bars_and_the_way_out() -> None:
    with pytest.raises(KnoticaError) as refused:
        _refuse(0.95, NEWEST)

    assert "0.9500" in str(refused.value) and "0.8000" in str(refused.value)
    assert "latest" in refused.value.fix
