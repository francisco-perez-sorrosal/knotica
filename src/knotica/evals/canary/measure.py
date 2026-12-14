"""A measurement of the canary's noise: the act ``improve eval --canary --repeats K`` carries out.

The command line plans, previews and refuses (:mod:`knotica.cli.eval_canary`); this function is
what a confirmed plan is handed to. It looks at the frozen canary up to the number of times
asked, every look scored from nothing (its own cache, its own clone, its own accounting client,
so nothing is shared between repeats and each one's cost is its own), and commits one record of
what it did, through the vault's one writer, before it returns anything to be shown.

Money comes first: no repeat starts when what the run has spent plus one repeat's estimate
would pass the amount confirmed, and a repeat starts no call once its own spend has reached the
amount left (or the per-run ceiling, whichever is less). A repeat that breaches a ceiling, fails
or is interrupted ends the run, since the next would meet the same instrument; the repeats
before it are kept. A principal that is not a person is refused before any request. Every
repeat that made a request is a look and is listed in the record whatever its outcome; only the
scored ones are kept and pooled, and the summary and the rates exist from two kept repeats on.

The record holds scores and the digest of each answer, never an answer: the rates that need the
answers are decided by equal digests. The act prints and logs nothing and returns only what
:meth:`MeasurementRecorded.from_record` reads from the committed record. It takes the model's
client as an argument and never imports it, so a test's stand-in reaches it.
"""

import math
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from knotica.core import noise_stats
from knotica.core.errors import KnoticaError
from knotica.core.noise_stats import RepeatScores
from knotica.core.operations.record_canary import commit_measurement
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import new_measurement_id
from knotica.core.records.canary import LookOutcome, ModelTokens, QuestionScore, RecordPrincipal
from knotica.core.records.canary_measurement import (
    CanaryMeasurement,
    CanaryQuestionScores,
    CanaryRun,
    CanaryScore,
    MeasurementSummary,
    QuestionRates,
    StopReason,
)
from knotica.evals.canary.look_output import MeasurementRecorded
from knotica.evals.canary.look_plan import Confirmed, MeasurementPlan, canary_planned_for
from knotica.evals.canary.output import Refused
from knotica.evals.canary.refusals import RefusalReason, commit_failure_of
from knotica.evals.canary.scored import (
    ActStop,
    CallGuard,
    LookResult,
    Scored,
    Unscored,
    accounted,
    refuse_a_non_person,
    score_canary,
)
from knotica.evals.canary.seal import CanaryQuestion
from knotica.evals.config import HarnessConfig
from knotica.evals.llm import LLMClient
from knotica.store import LocalFSStore

#: The canary's scalar is the mean quality alone, so quality carries all of it in the pooled spread.
CANARY_QUALITY_WEIGHT = 1.0

_STOPPED_BY = {
    LookOutcome.CEILING: StopReason.CEILING,
    LookOutcome.FAILED: StopReason.FAILED,
    LookOutcome.INTERRUPTED: StopReason.INTERRUPTED,
}
#: A kept repeat's grades of one question, and the digest of the answer that earned them.
_Cell = tuple[QuestionScore, str]


def run_measurement(
    confirmed: Confirmed,
    *,
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    principal: Principal,
    stop: ActStop | None = None,
) -> MeasurementRecorded | Refused:
    """Look up to the confirmed number of times at the planned commit, commit one record, and return it.

    ``stop`` is the act's stop, which whoever handles the interrupt and the signals sets (default:
    one nobody sets); the repeat it stops is the last.
    """
    plan = confirmed.plan
    if not isinstance(plan, MeasurementPlan):
        raise TypeError("a measurement is run from a measurement's plan")
    not_a_person = refuse_a_non_person(TransactionOperation.CANARY_NOISE_RECORD, principal)
    if not_a_person is not None:
        return not_a_person
    store = LocalFSStore(source_root)
    canary = canary_planned_for(store, plan)
    results, stopped = _look_repeatedly(
        confirmed, plan, canary.questions, source_root, client, config, stop or ActStop()
    )
    if not results:
        return Refused(
            reason=RefusalReason.BELOW_ESTIMATE,
            usd=(confirmed.confirmed_usd, plan.estimate.per_look_usd),
        )
    measurement_id = new_measurement_id(lambda: datetime.now(UTC), secrets.token_bytes)
    try:
        record = commit_measurement(
            store,
            source_root,
            topic=plan.topic,
            canary_manifest_sha=canary.manifest.sha256,
            measurement_id=measurement_id,
            build=lambda first_look: _measurement(
                plan,
                canary.manifest.sha256,
                canary.questions,
                results,
                stopped,
                principal,
                first_look,
                measurement_id,
            ),
            principal=principal,
        )
    except KnoticaError as refusal:
        return Refused(
            reason=RefusalReason.COMMIT_FAILED, commit_failure=commit_failure_of(refusal.code)
        )
    return MeasurementRecorded.from_record(record)


# --- The looks: the only place this module bills -------------------------------------------


def _look_repeatedly(  # noqa: PLR0913 -- what one look needs, and what the run is bounded by
    confirmed: Confirmed,
    plan: MeasurementPlan,
    questions: Sequence[CanaryQuestion],
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    stop: ActStop,
) -> tuple[list[LookResult], StopReason | None]:
    """The looks that were made, and why the run ended before its last one (None: it did not)."""
    results: list[LookResult] = []
    for _ in range(plan.repeats_asked):
        spent = math.fsum(each.cost_usd for each in results)
        if not confirmed.allows_another_repeat(spent):
            return results, StopReason.CONFIRMED_AMOUNT
        guard = CallGuard(stop, ceiling_usd=min(confirmed.confirmed_usd - spent, config.max_usd))
        result = score_canary(
            questions,
            topic=plan.topic,
            source_root=source_root,
            commit=plan.commit,
            client=accounted(client, guard),
            config=config,
            guard=guard,
        )
        results.append(result)
        if isinstance(result, Unscored):
            return results, _STOPPED_BY[result.outcome]
    return results, None


# --- From the looks to the record: pure ------------------------------------------------------


def _measurement(  # noqa: PLR0913 -- the record's whole input, gathered by the act
    plan: MeasurementPlan,
    canary_manifest_sha: str,
    questions: Sequence[CanaryQuestion],
    results: Sequence[LookResult],
    stopped: StopReason | None,
    principal: Principal,
    first_look: int,
    measurement_id: str,
) -> CanaryMeasurement:
    """The record of ``results``, numbered from ``first_look``; its statistics recomputable from it."""
    kept = [result for result in results if isinstance(result, Scored)]
    per_question = _per_question(questions, kept)
    summary = _summary(kept, per_question)
    first = results[0]
    return CanaryMeasurement(
        measurement_id=measurement_id,
        topic=plan.topic,
        principal=RecordPrincipal.of(principal),
        corpus_ref=plan.corpus_ref,
        harness_version=first.harness_version,
        judge_samples=first.judge_samples,
        models=first.models,
        tokens=_tokens(results),
        canary_manifest_sha=canary_manifest_sha,
        questions=len(questions),
        repeats_asked=plan.repeats_asked,
        repeats=len(kept),
        stopped_reason=stopped,
        runs=tuple(_run(first_look + at, result) for at, result in enumerate(results)),
        per_question=per_question,
        summary=summary,
        cost_usd=math.fsum(result.cost_usd for result in results),
    )


def _run(look: int, result: LookResult) -> CanaryRun:
    if isinstance(result, Scored):
        return CanaryRun(
            look=look, outcome=LookOutcome.SCORED, cost_usd=result.cost_usd, scalar=result.scalar
        )
    return CanaryRun(look=look, outcome=result.outcome, cost_usd=result.cost_usd, scalar=None)


def _tokens(results: Sequence[LookResult]) -> tuple[ModelTokens, ...]:
    """Every look's tokens added up by model, in the order the record keeps them."""
    totals: dict[str, tuple[int, int]] = {}
    for result in results:
        for used in result.tokens:
            before_in, before_out = totals.get(used.model, (0, 0))
            totals[used.model] = (before_in + used.input_tokens, before_out + used.output_tokens)
    return tuple(
        ModelTokens(model=model, input_tokens=tokens_in, output_tokens=tokens_out)
        for model, (tokens_in, tokens_out) in sorted(totals.items())
    )


def _per_question(
    questions: Sequence[CanaryQuestion], kept: Sequence[Scored]
) -> tuple[CanaryQuestionScores, ...]:
    """Each question's score in every kept repeat, in the set's order, with its rates from two repeats on."""
    cells: dict[str, list[_Cell]] = {question.id: [] for question in questions}
    for repeat in kept:
        for row, digest in zip(repeat.per_question, repeat.answer_sha256, strict=True):
            cells[row.id].append((row, digest))
    shares = _variance_shares(list(cells.values()))
    return tuple(
        CanaryQuestionScores(
            id=question_id,
            scores=tuple(
                CanaryScore(
                    qa_accuracy=row.qa_accuracy,
                    citation_validity=row.citation_validity,
                    quality=row.quality,
                    answer_sha256=digest,
                )
                for row, digest in column
            ),
            rates=_rates(column, share) if len(column) >= noise_stats.MIN_REPEATS else None,
        )
        for (question_id, column), share in zip(cells.items(), shares, strict=True)
    )


def _variance_shares(columns: Sequence[Sequence[_Cell]]) -> list[float | None]:
    if not columns or len(columns[0]) < noise_stats.MIN_REPEATS:
        return [None] * len(columns)
    return noise_stats.variance_shares(_qualities(columns))


def _qualities(columns: Sequence[Sequence[_Cell]]) -> tuple[tuple[float, ...], ...]:
    return tuple(tuple(row.quality for row, _ in column) for column in columns)


def _rates(column: Sequence[_Cell], variance_share: float | None) -> QuestionRates:
    """How one question moved over the pairs of kept repeats; answers are told apart by digest."""
    digests = [digest for _, digest in column]
    accuracies = [row.qa_accuracy for row, _ in column]
    return QuestionRates(
        flip_rate=noise_stats.flip_rate([row.quality for row, _ in column]),
        accuracy_flip_rate=noise_stats.accuracy_flip_rate(accuracies),
        citation_flip_rate=noise_stats.citation_flip_rate(
            [row.citation_validity for row, _ in column]
        ),
        answer_change_rate=noise_stats.answer_change_rate(digests),
        regrade_flip_rate=noise_stats.regrade_flip_rate(digests, accuracies),
        variance_share=variance_share,
    )


def _summary(
    kept: Sequence[Scored], per_question: Sequence[CanaryQuestionScores]
) -> MeasurementSummary | None:
    """The pooled numbers, which exist from two kept repeats on and are never a zero below."""
    if len(kept) < noise_stats.MIN_REPEATS:
        return None
    qualities = tuple(tuple(score.quality for score in row.scores) for row in per_question)
    spread = noise_stats.summarize(
        RepeatScores(scalars=tuple(repeat.scalar for repeat in kept), qualities=qualities),
        weight=CANARY_QUALITY_WEIGHT,
    )
    return MeasurementSummary(
        mean_scalar=spread.mean_scalar,
        pooled_spread=spread.pooled_spread,
        spread_of_runs=spread.spread_of_runs,
        independence_check=spread.independence_check,
        spread=spread.spread,
        flip_rate=noise_stats.topic_flip_rate(
            [row.rates.flip_rate for row in per_question if row.rates is not None]
        ),
    )
