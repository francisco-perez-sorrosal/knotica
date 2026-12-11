"""The compile's acceptance, at equality and beyond it.

A compile is accepted only when its compiled score beats the baseline's. Both are word-overlap
scores of at most twenty questions, not the evaluation scalar, so no band ever applies to them:
a compiled score equal to the baseline is rejected, one below it is rejected, one above it is
accepted however small the gain, and a band in use on the topic changes none of that. A score
that is not a finite number never beats anything, whichever side holds it.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from support.bands import put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import compile_status_payload, run_compile
from support.trainset import populate_query_trainset

from knotica.core.compile_run import CompileResult
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.programs.query import bootstrap_query_artifact
from knotica.store import LocalFSStore

BASELINE = 0.50
REFUSED = "compiled_not_better"


def _compiled(vault: Path, baseline: float, compiled: float) -> CompileResult:
    """Run a compile whose post-evaluation reads ``baseline`` and ``compiled``."""
    store = LocalFSStore(vault)
    populate_query_trainset(store, vault, TOPIC)

    def optimize(store_arg, topic, train, **kwargs):  # type: ignore[no-untyped-def]
        return bootstrap_query_artifact(store_arg, topic, train, golden_n=20)

    return run_compile(
        store,
        vault,
        TOPIC,
        use_mipro=False,
        optimize_fn=optimize,
        compare_fn=lambda *args: (baseline, compiled),
    )


def _refused(vault: Path, baseline: float, compiled: float) -> str:
    """The error the failed marker records when the compile refuses these scores."""
    with pytest.raises(KnoticaError) as raised:
        _compiled(vault, baseline, compiled)
    assert raised.value.code is ErrorCode.NOT_CONFIGURED
    state = compile_status_payload(LocalFSStore(vault), TOPIC)
    assert state["stage"] == "failed"
    return str(state["error"])


# --- at equality, below and above ------------------------------------------------------


def test_a_compiled_score_equal_to_the_baseline_is_rejected(template_vault: Path) -> None:
    assert _refused(template_vault, BASELINE, BASELINE) == REFUSED


def test_a_compiled_score_below_the_baseline_is_rejected(template_vault: Path) -> None:
    assert _refused(template_vault, BASELINE, BASELINE - 0.001) == REFUSED


def test_a_compiled_score_above_the_baseline_is_accepted(template_vault: Path) -> None:
    result = _compiled(template_vault, BASELINE, BASELINE + 0.05)

    assert (result.stage, result.scalar_before, result.scalar_after) == (
        "completed",
        BASELINE,
        BASELINE + 0.05,
    )


def test_a_band_in_use_on_the_topic_neither_widens_nor_narrows_the_compile_acceptance(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    assert _compiled(template_vault, BASELINE, BASELINE + 0.001).stage == "completed"


# --- a score that is not a finite number ---------------------------------------------------


@pytest.mark.parametrize(
    ("baseline", "compiled"),
    [
        (BASELINE, math.nan),
        (math.nan, BASELINE),
        (BASELINE, math.inf),
        (-math.inf, BASELINE),
    ],
    ids=["compiled-nan", "baseline-nan", "compiled-infinite", "baseline-infinite"],
)
def test_a_score_that_is_not_a_finite_number_is_rejected_whichever_side_holds_it(
    template_vault: Path, baseline: float, compiled: float
) -> None:
    assert _refused(template_vault, baseline, compiled) == REFUSED
