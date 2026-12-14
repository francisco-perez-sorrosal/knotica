"""What one canary look is expected to cost, and what the figure rests on.

The plan's estimate, apart from the plan: the newest canary look repriced at today's rates (a
measurement stands for the mean of its kept repeats), else the newest main evaluation scaled to
the canary's size, else the per-run ceiling. Pure over what the caller read (the vault is read
only for a main evaluation's manifest) and it makes no request. Only the last of the three is a
ceiling: the first two are what a look is expected to cost, which is why a preview asks the owner
to confirm an amount with room above them.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from knotica.core.canary_looks import newest_scored_look
from knotica.core.metrics import BASELINE_PROBE_ARTIFACT_PREFIX
from knotica.core.records import MetricsRecord
from knotica.core.records.canary import CanaryReading, LookModels
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.evals.canary.generate import Tokens, usd_of
from knotica.evals.config import HarnessConfig
from knotica.evals.harness.repeat import parse_manifest_usage
from knotica.store import VaultStore

__all__ = ["EstimateBasis", "LookEstimate", "estimate_look"]

EstimateBasis = Literal["last-canary", "last-evaluation-scaled", "ceiling"]


@dataclass(frozen=True, kw_only=True)
class LookEstimate:
    """What one look is expected to cost and what the figure rests on."""

    per_look_usd: float
    basis: EstimateBasis


def estimate_look(  # noqa: PLR0913 -- everything the figure rests on, read once by the plan
    store: VaultStore,
    evaluations: Sequence[MetricsRecord],
    config: HarnessConfig,
    models: LookModels,
    *,
    canary_manifest_sha: str,
    questions: int,
    readings: Sequence[CanaryReading],
    measurements: Sequence[CanaryMeasurement],
) -> LookEstimate:
    """One look's cost: the last canary look repriced, else a main evaluation scaled, else the ceiling."""
    last = newest_scored_look(readings, measurements, canary_manifest_sha, models)
    rows = [] if last is None else [(e.model, e.input_tokens, e.output_tokens) for e in last.tokens]
    if repriced := _repriced(rows, models):
        return LookEstimate(per_look_usd=repriced, basis="last-canary")
    if scaled := _scaled_evaluation(store, evaluations, models, questions):
        return LookEstimate(per_look_usd=scaled, basis="last-evaluation-scaled")
    return LookEstimate(per_look_usd=config.max_usd, basis="ceiling")


def _scaled_evaluation(
    store: VaultStore, evaluations: Sequence[MetricsRecord], models: LookModels, questions: int
) -> float | None:
    """The newest main evaluation's usage repriced and scaled to ``questions``, or None.

    Only the newest evaluation that wrote a manifest counts, and only when it ran on the two
    models in use: an older one is not what the instrument does now.
    """
    written = [
        record
        for record in evaluations
        if record.artifact_ref
        and not record.artifact_ref.startswith(BASELINE_PROBE_ARTIFACT_PREFIX)
    ]
    usage = parse_manifest_usage(store, written[-1].artifact_ref or "") if written else None
    if usage is None or (usage.judge_snapshot, usage.worker_snapshot) != (
        models.judge,
        models.worker,
    ):
        return None
    rows = [(name, tokens[0], tokens[1]) for name, tokens in usage.tokens_by_snapshot.items()]
    repriced = _repriced(rows, models)
    return None if repriced is None else repriced * (questions / written[-1].n_examples)


def _repriced(usage: Sequence[tuple[str, int, int]], models: LookModels) -> float | None:
    """What ``usage`` (model, tokens in, tokens out) costs at today's rates; None if a model is not in use."""
    if any(model not in (models.judge, models.worker) for model, _, _ in usage):
        return None
    return sum(
        usd_of(model, Tokens(tokens_in, tokens_out)) for model, tokens_in, tokens_out in usage
    )
