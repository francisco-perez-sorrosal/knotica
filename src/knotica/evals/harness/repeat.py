"""The plan of a repeat run: what it would cost, when it is refused, when the next repeat may start.

A repeat run evaluates one topic K times cold, at one commit, to measure how much the
scalar moves between runs that should agree. It bills, so it is planned before it starts:
the plan names the commit, the two models, the per-repeat ceilings and an estimate of the
whole run's cost; the owner confirms an amount; the run starts no repeat that would take
the spend past that amount.

This module is the planning half and calls no model. ``plan_repeats`` gathers (the vault's
commit, the golden set's size, the topic's last evaluation) and hands plain values to the
pure estimate; ``decide_start`` turns a plan and an optional confirmed amount into a
preview, a refusal or a confirmation; ``Confirmed.allows_another_repeat`` is the rule that
stops a run. :data:`RepeatOutcome` is every way a run can end, for the command line to
report; it is a sum so that a caller must name each ending.

**The estimate.** When the topic's last evaluation used the same two models, its recorded
tokens repriced through the price table and multiplied by K; otherwise (no evaluation, other
models, nothing billed last time, a manifest that cannot be read) the per-repeat USD ceiling
times K -- the dearest a repeat can be, so the fallback never under-states the bill.

**Import stays cheap.** Nothing here imports ``dspy``; the module is loaded lazily by the
command line, never by the server.
"""

import json
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Literal

from knotica.core.metrics import BASELINE_PROBE_ARTIFACT_PREFIX, read_metrics_window
from knotica.evals import golden
from knotica.evals.config import HarnessConfig
from knotica.evals.harness.accounting import price_of
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore, VaultStore

EstimateBasis = Literal["last-evaluation", "ceiling"]
RefusalReason = Literal["unpriced-model", "below-estimate"]

#: A measurement needs two repeats to have a spread at all.
MIN_REPEATS = 2

_TOKENS_PER_PRICE_UNIT = 1_000_000

#: How far back to look for the topic's last evaluation among its metrics records.
_HISTORY_WINDOW = 100


@dataclass(frozen=True, slots=True)
class RepeatPlan:
    """What one repeat run would do and what it is expected to cost.

    ``commit`` is resolved once, here, and every repeat evaluates it, so the K repeats
    differ only by the models' own variation.
    """

    topic: str
    commit: str
    repeats: int
    questions: int
    judge_snapshot: str
    worker_snapshot: str
    max_usd: float
    max_total_tokens: int
    estimated_usd: float
    estimate_basis: EstimateBasis

    def __post_init__(self) -> None:
        if self.repeats < MIN_REPEATS:
            raise ValueError(
                f"a repeat run needs at least {MIN_REPEATS} repeats, got {self.repeats}"
            )

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.commit}"

    @property
    def per_repeat_usd(self) -> float:
        return self.estimated_usd / self.repeats


@dataclass(frozen=True, slots=True)
class Confirmed:
    """A plan and the amount, in USD, the owner agreed the run may spend."""

    plan: RepeatPlan
    confirmed_usd: float

    def allows_another_repeat(self, spent_usd: float) -> bool:
        """Whether a repeat started now, costing its estimate, would stay within the amount."""
        return spent_usd + self.plan.per_repeat_usd <= self.confirmed_usd


@dataclass(frozen=True, slots=True)
class Previewed:
    """No amount was confirmed: the plan is shown and nothing is billed."""

    plan: RepeatPlan


@dataclass(frozen=True, slots=True)
class Refused:
    """The run was not started, before any request. ``message`` names what was wrong."""

    reason: RefusalReason
    message: str


@dataclass(frozen=True, slots=True)
class RecordedMeasurement:
    """The record a run committed, and where it lies in the vault."""

    measurement_id: str
    record_path: str


@dataclass(frozen=True, slots=True)
class Completed:
    """Every repeat asked was kept and recorded."""

    plan: RepeatPlan
    spent_usd: float
    recorded: RecordedMeasurement


@dataclass(frozen=True, slots=True)
class Stopped:
    """The run ended before its last repeat; ``reason`` is the words the record carries.

    ``recorded`` is ``None`` when fewer than two repeats were kept, because a single
    repeat has no spread to record.
    """

    plan: RepeatPlan
    reason: str
    repeats_kept: int
    spent_usd: float
    recorded: RecordedMeasurement | None


RepeatOutcome = Previewed | Refused | Completed | Stopped


def plan_repeats(
    topic: str,
    *,
    source_root: str | PurePath,
    repeats: int,
    config: HarnessConfig,
    ref: str | None = None,
) -> RepeatPlan | Refused:
    """Plan ``repeats`` evaluations of ``topic``, or refuse because a model has no price.

    ``config`` carries the two models and the per-repeat ceilings, overrides already
    applied. ``ref`` defaults to the vault's ``HEAD``; the golden set and the last
    evaluation are read from the vault as it stands.

    Raises:
        GoldenSetMissingError: The topic has no golden set to evaluate.
        ValueError: ``repeats`` is below :data:`MIN_REPEATS`.
    """
    models = (config.judge_snapshot, config.worker_snapshot)
    if unpriced := _unpriced_models(models):
        return _refuse_unpriced(unpriced)

    root = Path(source_root)
    store = LocalFSStore(root)
    commit = VaultVcs(root).ref_sha(ref or "HEAD")
    questions = len(golden.load(store, topic))
    usd, basis = _estimate_usd(repeats, config, _last_evaluation_usage(store, topic, config))
    return RepeatPlan(
        topic=topic,
        commit=commit,
        repeats=repeats,
        questions=questions,
        judge_snapshot=config.judge_snapshot,
        worker_snapshot=config.worker_snapshot,
        max_usd=config.max_usd,
        max_total_tokens=config.max_total_tokens,
        estimated_usd=usd,
        estimate_basis=basis,
    )


def decide_start(plan: RepeatPlan, confirm_usd: float | None) -> Previewed | Refused | Confirmed:
    """What a plan and the owner's confirmed amount (if any) allow.

    No amount previews. An amount below the estimate is refused with both amounts named;
    an amount equal to it is accepted, so the figure a preview printed can be confirmed
    as it stands.
    """
    if confirm_usd is None:
        return Previewed(plan)
    if confirm_usd < plan.estimated_usd:
        return Refused(
            "below-estimate",
            f"the confirmed amount {_usd(confirm_usd)} is below the estimated cost "
            f"{_usd(plan.estimated_usd)} of {plan.repeats} repeats",
        )
    return Confirmed(plan, confirm_usd)


# --------------------------------------------------------------------------- #
# The estimate -- pure; everything it needs is a parameter.
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class _LastEvaluation:
    """What the topic's last evaluation billed, as its manifest recorded it."""

    judge_snapshot: str
    worker_snapshot: str
    tokens_by_snapshot: dict[str, tuple[int, int]]  # snapshot -> (input, output)


def _estimate_usd(
    repeats: int, config: HarnessConfig, last: _LastEvaluation | None
) -> tuple[float, EstimateBasis]:
    """The run's estimated cost and what it rests on (see the module docstring)."""
    if last is not None and _same_models(last, config):
        one_evaluation_usd = _repriced_usd(last)
        if one_evaluation_usd > 0:
            return repeats * one_evaluation_usd, "last-evaluation"
    return repeats * config.max_usd, "ceiling"


def _same_models(last: _LastEvaluation, config: HarnessConfig) -> bool:
    models = {config.judge_snapshot, config.worker_snapshot}
    return (
        last.judge_snapshot == config.judge_snapshot
        and last.worker_snapshot == config.worker_snapshot
        and set(last.tokens_by_snapshot) <= models
    )


def _repriced_usd(last: _LastEvaluation) -> float:
    """The cost of ``last``'s recorded tokens at today's prices."""
    total = 0.0
    for snapshot, (input_tokens, output_tokens) in last.tokens_by_snapshot.items():
        input_rate, output_rate = price_of(snapshot)
        total += (input_tokens * input_rate + output_tokens * output_rate) / _TOKENS_PER_PRICE_UNIT
    return total


def _unpriced_models(models: tuple[str, ...]) -> list[str]:
    unpriced: list[str] = []
    for model in dict.fromkeys(models):
        try:
            price_of(model)
        except ValueError:
            unpriced.append(model)
    return unpriced


def _refuse_unpriced(unpriced: list[str]) -> Refused:
    named = ", ".join(repr(model) for model in unpriced)
    return Refused(
        "unpriced-model",
        f"no price in the price table for the model {named}; "
        "a repeat run cannot be estimated without one",
    )


def _usd(amount: float) -> str:
    return f"${amount:.2f}" if amount >= 0.01 else f"${amount:.4f}"


# --------------------------------------------------------------------------- #
# Reading the topic's last evaluation off the vault -- the edge of the estimate.
# --------------------------------------------------------------------------- #


def _last_evaluation_usage(
    store: VaultStore, topic: str, config: HarnessConfig
) -> _LastEvaluation | None:
    """The newest evaluation's recorded usage, or ``None`` when there is nothing to reprice.

    Records that wrote no manifest (the cold-start probe, a promoted compile) are not
    evaluations and are passed over. A manifest that is absent or does not read as the
    harness writes it yields ``None``: the estimate then falls back to the ceiling, the
    dearer figure, rather than guessing.
    """
    window = read_metrics_window(store, topic, limit=_HISTORY_WINDOW)
    for record in reversed(window["records"]):
        ref = record.artifact_ref
        if ref is None or ref.startswith(BASELINE_PROBE_ARTIFACT_PREFIX):
            continue
        return _parse_manifest_usage(store, ref)
    return None


def _parse_manifest_usage(store: VaultStore, manifest_ref: str) -> _LastEvaluation | None:
    if not store.exists(manifest_ref):
        return None
    try:
        manifest = json.loads(store.read_text(manifest_ref))
        by_snapshot = manifest["token_usage"]["by_snapshot"]
        return _LastEvaluation(
            judge_snapshot=manifest["judge"]["snapshot"],
            worker_snapshot=manifest["worker"]["snapshot"],
            tokens_by_snapshot={
                snapshot: (int(usage["input_tokens"]), int(usage["output_tokens"]))
                for snapshot, usage in by_snapshot.items()
            },
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
