"""How ``wiki_status`` reads a topic's measured scalar against its gate baseline.

Pulled out of :mod:`knotica.core.status`, which both of its per-topic views call: the
best-effort scalar the gate readout compares against, the finding that names a bar the
default branch's own corpus cannot clear, and what the summary adds beside the gate and
the loop -- the band in use, the gate's verdict, the baseline's run count and the
topic's recorded measurements. Only :func:`recorded_measurements` reads a file; the rest
take what the caller already read.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from knotica.core.band import band_status, render_band
from knotica.core.comparison import Member, passes
from knotica.core.compile_state import CompileState
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.loop_state import LoopState, read_loop_state, verdict_against
from knotica.core.records.noise import NoiseMeasurement
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER

if TYPE_CHECKING:
    from knotica.core.status import TopicStatus
    from knotica.store import VaultStore

__all__ = ["band_of", "banded_readouts"]

_LOGGER = logging.getLogger(__name__)

#: How many of a topic's newest measurements the summary lists.
RECORDED_MEASUREMENTS_LIMIT = 10
_RECORD_SUFFIX = ".json"


def band_of(state: LoopState | None, golden_in_force: str | None) -> dict[str, object]:
    """The ``band`` object of a topic's report: its band as the golden set in force and the
    baseline's instrument leave it (``{"state": "none"}`` when it has no loop state)."""
    if state is None:
        return render_band(band_status(None, None, golden_in_force))
    return render_band(band_status(state.band, state.baseline_harness_version, golden_in_force))


def banded_readouts(
    store: VaultStore,
    vault_path: Path,
    topics: list[TopicStatus],
    gate: dict[str, Any],
    loop: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The summary's ``gate`` and ``loop`` with the band, the baseline's run count, the
    gate's verdict and the recorded measurements added.

    A summary of several topics has no single band, baseline or measurements to show: the
    band is null, the verdict and the run count null, and no measurement is listed.
    """
    if len(topics) != 1:
        return (
            _gate_report(gate, None, band=None, golden_in_force=None),
            _loop_report(loop, None, band=None, measurements=[]),
        )
    row = topics[0]
    state = read_loop_state(store, row.topic)
    return (
        _gate_report(
            gate, state, band=row.band, golden_in_force=read_golden_manifest_sha(store, row.topic)
        ),
        _loop_report(
            loop,
            state,
            band=row.band,
            measurements=_recorded_measurements(store, vault_path, row.topic),
        ),
    )


def _gate_report(
    gate: dict[str, Any],
    state: LoopState | None,
    *,
    band: dict[str, object] | None,
    golden_in_force: str | None,
) -> dict[str, Any]:
    """``gate`` with the status gate's verdict, the baseline's run count and the band.

    The verdict is the decision the gate's state came from, shown whole: ``better`` when
    the last scalar is beyond the better multiple above the baseline. It is null while the
    gate is ``unknown``, which compared nothing. ``band`` is null for a summary of several
    topics, which has no single band to show.
    """
    return {
        **gate,
        "verdict": _gate_verdict(gate, state, golden_in_force),
        "baseline_runs": _baseline_runs(state),
        "band": band,
    }


def _loop_report(
    loop: dict[str, Any],
    state: LoopState | None,
    *,
    band: dict[str, object] | None,
    measurements: list[dict[str, object]],
) -> dict[str, Any]:
    """``loop`` with the baseline's run count, the band and the recorded measurements."""
    return {
        **loop,
        "baseline_runs": _baseline_runs(state),
        "band": band,
        "recorded_measurements": measurements,
    }


def _recorded_measurements(
    store: VaultStore, vault_path: Path, topic: str
) -> list[dict[str, object]]:
    """The summaries of ``topic``'s newest recorded measurements, newest first.

    A record's id begins with the UTC instant, to the second, it was recorded; two records
    of one second (only a scripted run makes them) are told apart by when their files were
    written. A file that is not a readable record of this topic is skipped with a warning: a
    summary of the whole vault does not fail on one bad record.
    """
    folder = f"{topic}/{NOISE_RECORDS_FOLDER}"
    if not store.exists(folder):
        return []
    names = sorted(
        (name for name in store.list_dir(folder) if name.endswith(_RECORD_SUFFIX)),
        key=lambda name: _recorded_order(vault_path / folder / name),
        reverse=True,
    )
    listed: list[dict[str, object]] = []
    for name in names:
        record = _read_record(store, topic, f"{folder}/{name}")
        if record is not None:
            listed.append(record.summary())
        if len(listed) == RECORDED_MEASUREMENTS_LIMIT:
            break
    return listed


def _recorded_order(path: Path) -> tuple[str, int]:
    """The instant in the id, then the time the file was written (0 when it cannot be read)."""
    try:
        written = path.stat().st_mtime_ns
    except OSError:
        written = 0
    return path.name.split("-", 1)[0], written


def _read_record(store: VaultStore, topic: str, path: str) -> NoiseMeasurement | None:
    try:
        record = NoiseMeasurement.from_json(store.read_text(path))
    except (ValueError, OSError) as unreadable:
        _LOGGER.warning("measurement record %s is unreadable: %s", path, unreadable)
        return None
    if record.topic != topic or not path.endswith(f"/{record.measurement_id}{_RECORD_SUFFIX}"):
        _LOGGER.warning("%s is not the record of a measurement of topic %s", path, topic)
        return None
    return record


def _gate_verdict(
    gate: dict[str, Any], state: LoopState | None, golden_in_force: str | None
) -> str | None:
    if state is None or gate["state"] == "unknown":
        return None
    return verdict_against(
        Member.STATUS_GATE,
        state,
        reading=float(gate["last_scalar"]),
        reference=float(gate["baseline"]),
        golden_in_force=golden_in_force,
    ).value


def _baseline_runs(state: LoopState | None) -> int | None:
    """The runs the baseline averages; null while there is no baseline to count them of."""
    if state is None or state.baseline_scalar is None:
        return None
    return state.baseline_runs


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
    verdict = verdict_against(
        Member.UNREACHABLE_BASELINE_FINDING,
        state,
        reading=measured,
        reference=baseline,
        golden_in_force=golden_in_force,
    )
    if not passes(Member.UNREACHABLE_BASELINE_FINDING, verdict):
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
