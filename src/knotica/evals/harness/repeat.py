"""The plan of a repeat run: what it would cost, when it is refused, when the next repeat may start.

A repeat run evaluates one topic K times cold, at one commit, to measure how much the
scalar moves between runs that should agree. It bills, so it is planned before it starts:
the plan names the commit, the two models, the per-repeat ceilings and an estimate of the
whole run's cost; the owner confirms an amount; the run starts no repeat that would take
the spend past that amount.

The planning half calls no model. ``plan_repeats`` gathers (the vault's commit, the golden
set's size, the topic's last evaluation) and hands plain values to the pure estimate;
``decide_start`` turns a plan and an optional confirmed amount into a preview, a refusal or
a confirmation; ``Confirmed.allows_another_repeat`` is the rule that stops a run.
:data:`RepeatOutcome` is every way a run can end, for the command line to report; it is a
sum so that a caller must name each ending.

The running half is :func:`run_repeats`: K cold evaluations at the one planned commit, each
with a cache of its own that starts empty so no answer, grade or token count is carried
from another repeat or from disk. It keeps what each repeat scored, releases the clone the
repeat made, and stops at the confirmed amount, at a per-run ceiling or at a failed request.
Two or more kept repeats become one record, committed once through ``record_noise``;
fewer record nothing, because one repeat has no spread. The run writes neither
``metrics.jsonl``, nor an eval-run manifest, nor the loop state: its one write is the record.

**The estimate.** When the topic's last evaluation used the same two models, its recorded
tokens repriced through the price table and multiplied by K; otherwise (no evaluation, other
models, nothing billed last time, a manifest that cannot be read) the per-repeat USD ceiling
times K -- the dearest a repeat can be, so the fallback never under-states the bill.

**Import stays cheap.** Nothing here imports ``dspy``; the module is loaded lazily by the
command line, never by the server.
"""

import json
import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Any, Literal, NamedTuple, cast

from knotica.core import noise_stats
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.metrics import BASELINE_PROBE_ARTIFACT_PREFIX, read_metrics_window
from knotica.core.noise_stats import RepeatScores
from knotica.core.operations.record_noise import record_noise
from knotica.core.principal import Principal
from knotica.core.records import (
    NoiseMeasurement,
    NoiseQuestion,
    NoiseRun,
    NoiseScore,
    new_measurement_id,
)
from knotica.core.vcs import VaultVcs
from knotica.evals import golden
from knotica.evals.cache import ResponseCache
from knotica.evals.config import HarnessConfig
from knotica.evals.harness.accounting import price_of
from knotica.evals.harness.errors import EvalRunError, SpendCeilingExceededError
from knotica.evals.harness.run import ExampleAnswer, discard_run_clone, run_eval
from knotica.evals.llm import LLMClient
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
    repeat has no spread to record. ``dropped`` says a repeat was started and thrown away
    (it breached a ceiling or failed), so its cost is not in ``spent_usd``; a run stopped
    before starting a repeat dropped none.
    """

    plan: RepeatPlan
    reason: str
    repeats_kept: int
    spent_usd: float
    recorded: RecordedMeasurement | None
    dropped: bool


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
# Running the repeats -- the one place this module bills.
# --------------------------------------------------------------------------- #


def run_repeats(
    confirmed: Confirmed,
    *,
    source_root: str | PurePath,
    config: HarnessConfig,
    principal: Principal,
    llm_client: LLMClient | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    random_bytes: Callable[[int], bytes] = secrets.token_bytes,
) -> Completed | Stopped:
    """Run the planned repeats one after another and record what was kept.

    ``config`` is the one the plan was made from, so each repeat holds the per-run
    ceilings the owner saw. ``llm_client`` ``None`` uses the real client; tests inject a
    fake. ``clock`` and ``random_bytes`` make the record's id.

    Raises:
        KnoticaError: The record could not be committed, after the repeats were paid for.
    """
    plan = confirmed.plan
    kept, stop = _keep_repeats(
        confirmed,
        lambda: _evaluate_once(plan, source_root, config, principal, llm_client),
    )
    spent_usd = math.fsum(repeat.cost_usd for repeat in kept)
    stop_reason = stop.reason if stop is not None else None
    recorded = None
    if len(kept) >= MIN_REPEATS:
        measurement = _measurement(plan, kept, stop_reason, new_measurement_id(clock, random_bytes))
        recorded = _commit(source_root, measurement, principal)
    if stop_reason is None and recorded is not None:
        return Completed(plan, spent_usd, recorded)
    dropped = stop is not None and stop.dropped
    return Stopped(
        plan, stop_reason or "no repeat was kept", len(kept), spent_usd, recorded, dropped
    )


@dataclass(frozen=True, slots=True)
class _KeptRepeat:
    """What one repeat leaves once its clone is gone."""

    scalar: float
    cost_usd: float
    answers: tuple[ExampleAnswer, ...]
    harness_version: str
    golden_dataset_sha: str


class _Stop(NamedTuple):
    """Why a run ended before its last repeat, and whether a repeat was thrown away."""

    reason: str
    dropped: bool


def _keep_repeats(
    confirmed: Confirmed, evaluate_once: Callable[[], _KeptRepeat]
) -> tuple[list[_KeptRepeat], _Stop | None]:
    """The repeats kept, and why the run ended before its last one (``None``: it did not).

    A repeat that breached a per-run ceiling or failed is dropped, never kept, and ends the
    run: the next would meet the same instrument.
    """
    kept: list[_KeptRepeat] = []
    while len(kept) < confirmed.plan.repeats:
        spent = math.fsum(repeat.cost_usd for repeat in kept)
        number = len(kept) + 1
        if not confirmed.allows_another_repeat(spent):
            return kept, _Stop(
                f"repeat {number} was not started: {_usd(spent)} spent plus one repeat's "
                f"estimate {_usd(confirmed.plan.per_repeat_usd)} would pass the confirmed "
                f"amount {_usd(confirmed.confirmed_usd)}",
                dropped=False,
            )
        try:
            kept.append(evaluate_once())
        except SpendCeilingExceededError as breach:
            return kept, _Stop(
                f"repeat {number} breached a per-run ceiling and was dropped: {breach.message}",
                dropped=True,
            )
        except EvalRunError as failed:
            return kept, _Stop(
                f"repeat {number} failed and was dropped: {failed.message}", dropped=True
            )
    return kept, None


def _evaluate_once(
    plan: RepeatPlan,
    source_root: str | PurePath,
    config: HarnessConfig,
    principal: Principal,
    llm_client: LLMClient | None,
) -> _KeptRepeat:
    """One cold evaluation of the planned commit; its clone is released whatever happens next."""
    result = run_eval(
        plan.topic,
        source_root=source_root,
        ref=plan.commit,
        llm_client=llm_client,
        config=config,
        cache=ResponseCache(),
        principal=principal,
    )
    try:
        manifest = _read_run_manifest(result.clone_root, result.record.artifact_ref)
        return _KeptRepeat(
            scalar=result.record.scalar,
            cost_usd=float(manifest["cost_usd"]),
            answers=result.answers,
            harness_version=result.record.harness_version,
            golden_dataset_sha=str(manifest["dataset_sha256"]),
        )
    finally:
        discard_run_clone(result)


def _read_run_manifest(clone_root: Path, artifact_ref: str | None) -> dict[str, Any]:
    if artifact_ref is None:
        raise ValueError("an evaluation that wrote no manifest has no cost to keep")
    return cast(dict[str, Any], json.loads(LocalFSStore(clone_root).read_text(artifact_ref)))


# --------------------------------------------------------------------------- #
# From the kept repeats to the record -- pure, through ``noise_stats``.
# --------------------------------------------------------------------------- #


def _measurement(
    plan: RepeatPlan,
    kept: list[_KeptRepeat],
    stopped_reason: str | None,
    measurement_id: str,
) -> NoiseMeasurement:
    """The record of ``kept``: its scores as they were, its statistics recomputable from them."""
    by_question = _answers_by_question(kept)
    qualities = tuple(tuple(a.quality for a in answers) for answers in by_question)
    summary = noise_stats.summarize(
        RepeatScores(scalars=tuple(r.scalar for r in kept), qualities=qualities)
    )
    shares = noise_stats.variance_shares(qualities)
    per_question = tuple(
        _noise_question(answers, share) for answers, share in zip(by_question, shares, strict=True)
    )
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=plan.topic,
        corpus_ref=plan.corpus_ref,
        harness_version=kept[0].harness_version,
        golden_manifest_sha=kept[0].golden_dataset_sha,
        questions=len(per_question),
        repeats_asked=plan.repeats,
        repeats=len(kept),
        stopped_reason=stopped_reason,
        runs=tuple(NoiseRun(scalar=r.scalar, cost_usd=r.cost_usd) for r in kept),
        per_question=per_question,
        mean_scalar=summary.mean_scalar,
        pooled_spread=summary.pooled_spread,
        spread_of_runs=summary.spread_of_runs,
        independence_check=summary.independence_check,
        spread=summary.spread,
        flip_rate=noise_stats.topic_flip_rate([q.flip_rate for q in per_question]),
        cost_usd=math.fsum(r.cost_usd for r in kept),
    )


def _answers_by_question(kept: list[_KeptRepeat]) -> list[tuple[ExampleAnswer, ...]]:
    """Each question's answers across the repeats, in the golden set's order."""
    ids = [answer.id for answer in kept[0].answers]
    if any([answer.id for answer in repeat.answers] != ids for repeat in kept):
        raise ValueError("the repeats did not evaluate the same questions in the same order")
    return [tuple(repeat.answers[index] for repeat in kept) for index in range(len(ids))]


def _noise_question(
    answers: tuple[ExampleAnswer, ...], variance_share: float | None
) -> NoiseQuestion:
    texts = [a.answer for a in answers]
    accuracies = [a.qa_accuracy for a in answers]
    return NoiseQuestion(
        id=answers[0].id,
        scores=tuple(
            NoiseScore(
                qa_accuracy=a.qa_accuracy,
                citation_validity=a.citation_validity,
                quality=a.quality,
                answer=a.answer,
            )
            for a in answers
        ),
        flip_rate=noise_stats.flip_rate([a.quality for a in answers]),
        accuracy_flip_rate=noise_stats.accuracy_flip_rate(accuracies),
        citation_flip_rate=noise_stats.citation_flip_rate([a.citation_validity for a in answers]),
        answer_change_rate=noise_stats.answer_change_rate(texts),
        regrade_flip_rate=noise_stats.regrade_flip_rate(texts, accuracies),
        variance_share=variance_share,
    )


def _commit(
    source_root: str | PurePath, measurement: NoiseMeasurement, principal: Principal
) -> RecordedMeasurement:
    """Write the record on the live vault, or raise what the operation refused with."""
    result = record_noise(
        LocalFSStore(Path(source_root)), source_root, measurement, principal=principal
    )
    if "error" in result:
        refusal = cast(dict[str, Any], result["error"])
        raise KnoticaError(ErrorCode(refusal["code"]), refusal["message"], fix=refusal["fix"])
    return RecordedMeasurement(measurement.measurement_id, measurement.record_path)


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
