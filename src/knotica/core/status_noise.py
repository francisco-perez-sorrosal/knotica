"""How ``wiki_status`` reads a topic's measured scalar against its gate baseline.

Two pure readers pulled out of :mod:`knotica.core.status`, which both of its
per-topic views call: the best-effort scalar the gate readout compares against,
and the finding that names a bar the default branch's own corpus cannot clear.
Neither reads a file, a clock or a lock; they take what the caller already read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from knotica.core.band import band_status, comparison_for
from knotica.core.comparison import Member, decide, passes
from knotica.core.compile_state import CompileState
from knotica.core.loop_state import LoopState

if TYPE_CHECKING:
    from knotica.core.status import TopicStatus


def _baseline_unreachable(
    topic: str,
    last_eval: dict[str, Any] | None,
    state: LoopState | None,
    golden_in_force: str | None,
) -> dict[str, Any] | None:
    """A bar the default branch's own corpus cannot clear -- always a misconfiguration.

    When the baseline sits above the default branch's *measured* scalar, nothing
    can pass the gate: not a candidate under test, not a perfect source, not an
    arena variant. Every refusal's diff then blames the content being evaluated
    for a shortfall the bar created, and ``gate.state: "fail"`` describes the
    topic rather than anything submitted to it -- which is exactly why this has
    to be said out loud rather than left to be inferred from two numbers.

    Read from the newest metrics record only, never from ``state.last_scalar``:
    a refusal writes the *candidate's* scalar there (see
    ``source_gate._record_refusal_state``), so the fallback chain
    :func:`_last_known_scalar` walks would report a perfectly healthy topic as
    unreachable for as long as its last candidate happened to score low.

    The newest reading is worse than the baseline when it falls below it by more than the
    worse multiple of the comparison's standard error under the band in use: with no band
    that margin is zero, so an equal baseline stays silent. A band applies only when it was
    measured on ``golden_in_force`` (read by the caller, never taken from the band) and on
    the baseline's instrument; a stale band, or an unreadable golden set, applies none.

    Two conditions withhold the finding rather than assert it:

    * **Cross-instrument.** Mirrors :func:`~knotica.core.loop_state.compute_gate`
      -- scalars from different harness versions are not orderable, so a
      mismatch is unknown, not unreachable.
    * **Probe anchors.** A ``baseline-probe`` record carries ``n_examples: 0``
      and measures nothing; ranking a real baseline against it is meaningless.
    """
    if state is None or state.baseline_scalar is None or last_eval is None:
        return None
    if not int(last_eval.get("n_examples") or 0):
        return None
    harness = last_eval.get("harness_version")
    if state.baseline_harness_version and harness and harness != state.baseline_harness_version:
        return None
    baseline = float(state.baseline_scalar)
    measured = float(last_eval["scalar"])
    comparison = comparison_for(
        Member.UNREACHABLE_BASELINE_FINDING,
        reading=measured,
        reference=baseline,
        reference_runs=state.baseline_runs,
        status=band_status(state.band, state.baseline_harness_version, golden_in_force),
    )
    if not passes(Member.UNREACHABLE_BASELINE_FINDING, decide(comparison)):
        return None
    return {
        "baseline": baseline,
        "last_scalar": measured,
        "generation": last_eval.get("generation"),
        "message": (
            f"gate baseline {baseline:.4f} exceeds the default branch's own scalar "
            f"{measured:.4f}, so no candidate and no arena variant can pass the gate"
        ),
        "fix": (
            f"Lower the bar to what the corpus actually measures: "
            f"`improve action=loop loop_action=rebaseline mode=latest topic={topic}`."
        ),
    }


def _last_known_scalar(
    row: TopicStatus,
    state: LoopState | None,
    compile_state: CompileState | None,
) -> float | None:
    """Best-effort scalar for gate readout when no baseline is frozen yet."""
    if row.last_eval is not None:
        return float(row.last_eval["scalar"])
    if state is not None and state.last_scalar is not None:
        return float(state.last_scalar)
    if compile_state is not None and compile_state.scalar_after is not None:
        return float(compile_state.scalar_after)
    if row.compiled is not None and row.compiled.get("scalar") is not None:
        return float(row.compiled["scalar"])
    if compile_state is not None and compile_state.scalar_before is not None:
        return float(compile_state.scalar_before)
    return None
