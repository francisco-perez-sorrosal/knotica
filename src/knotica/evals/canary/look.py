"""One look at the canary: the act ``improve eval --canary`` carries out once an amount is confirmed.

The command line plans, previews and refuses (:mod:`knotica.cli.eval_canary`); this function is
what a confirmed plan is handed to. The order is the contract:

1. a principal that is not a person is refused, and the canary in force is loaded and refused
   when it is not the one planned, both before any request;
2. the questions are answered and graded outside the vault's lock (:func:`score_canary`: the
   model calls take minutes), through an accounting client so every outcome, one that did not
   score included, carries what it was billed. The client starts no call once the act is
   stopped or the spend has reached the amount confirmed (or the per-run ceiling, whichever is
   less), and an interrupted look waits for the calls in flight before it is recorded;
3. the decision is read and made from what the vault stores (:mod:`.look_inputs`), and the
   record is assembled, still outside the lock;
4. the one writer commits the record, numbering the look inside the lock with a builder that
   only hands over the finished record;
5. what is returned is built from the committed record alone, so a score reaches the person only
   after the vault's history holds it. This module prints nothing.

It takes the model's client as an argument and never imports it, so a test's stand-in reaches it.
A look that cannot be committed returns the closed refusal and shows nothing of a score; the
requests it made were billed and are not recorded.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

from knotica.core.canary_alarm import LookInputs, ReadingFacts, decide_at_look, loss_figures
from knotica.core.errors import KnoticaError
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.record_canary import commit_reading
from knotica.core.principal import Principal
from knotica.core.records.canary import (
    AlarmDecision,
    CanaryReading,
    LossFigures,
    RecordPrincipal,
    ScoredReading,
    UnscoredReading,
    new_measurement_id,
)
from knotica.core.status_canary import main_evaluations
from knotica.evals.canary.look_inputs import paired_main, stored_facts
from knotica.evals.canary.look_output import CanaryBandView, LookRecorded
from knotica.evals.canary.look_plan import (
    Confirmed,
    LookPlan,
    canary_planned_for,
    paired_generation,
)
from knotica.evals.canary.output import Refused
from knotica.evals.canary.refusals import RefusalReason, commit_failure_of
from knotica.evals.canary.scored import (
    ActStop,
    CallGuard,
    LookResult,
    Scored,
    accounted,
    refuse_a_non_person,
    score_canary,
)
from knotica.evals.config import HarnessConfig
from knotica.evals.llm import LLMClient
from knotica.store import LocalFSStore, VaultStore

__all__ = ["run_evaluation"]


def run_evaluation(
    confirmed: Confirmed,
    *,
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    principal: Principal,
    stop: ActStop | None = None,
) -> LookRecorded | Refused:
    """Score the canary at the planned commit, commit one reading, and return what it recorded.

    ``stop`` is the act's stop, which whoever handles the interrupt and the signals sets (default:
    one nobody sets).
    """
    plan = confirmed.plan
    if not isinstance(plan, LookPlan):
        raise TypeError("a look is carried out from the plan of a look")
    if (refusal := refuse_a_non_person(TransactionOperation.CANARY_RECORD, principal)) is not None:
        return refusal
    store = LocalFSStore(source_root)
    questions = canary_planned_for(store, plan).questions
    guard = CallGuard(stop, ceiling_usd=min(confirmed.confirmed_usd, config.max_usd))
    scored = score_canary(
        questions,
        topic=plan.topic,
        source_root=source_root,
        commit=plan.commit,
        client=accounted(client, guard),
        config=config,
        guard=guard,
    )
    result, band = _result_of(store, plan, scored)
    reading_id = new_measurement_id(lambda: datetime.now(UTC), os.urandom)
    try:
        reading = commit_reading(
            store,
            source_root,
            topic=plan.topic,
            canary_manifest_sha=plan.canary_manifest_sha,
            reading_id=reading_id,
            build=lambda look: _reading(plan, scored, result, principal, reading_id, look),
            principal=principal,
        )
    except KnoticaError as failed:
        return Refused(reason=RefusalReason.COMMIT_FAILED, commit_failure=commit_failure_of(failed))
    return LookRecorded.from_record(reading, band)


def _result_of(
    store: VaultStore, plan: LookPlan, scored: LookResult
) -> tuple[ScoredReading | UnscoredReading, CanaryBandView | None]:
    """What the reading holds of the look, and the band the look was decided under (None if none)."""
    if isinstance(scored, Scored):
        return _decided(store, plan, scored)
    return UnscoredReading(outcome=scored.outcome), None


def _decided(
    store: VaultStore, plan: LookPlan, scored: Scored
) -> tuple[ScoredReading, CanaryBandView | None]:
    """Pair the look again, and decide it from what the vault stores now.

    The pairing is the plan's own function over the vault's whole history as it stands when the
    look is scored, so a main reading recorded since the preview is the one it is read beside.
    A line whose weights cannot be read pairs with nothing, and the reading records no pairing.
    """
    generation = paired_generation(
        main_evaluations(store, plan.topic), plan.commit, scored.harness_version
    )
    paired = (
        None
        if generation is None
        else paired_main(
            store,
            plan.topic,
            generation=generation,
            commit=plan.commit,
            instrument=scored.harness_version,
        )
    )
    stored = stored_facts(store, plan.topic, canary_manifest_sha=plan.canary_manifest_sha)
    alarm: AlarmDecision = decide_at_look(
        LookInputs(
            stored=stored,
            reading=ReadingFacts(
                scalar=scored.scalar,
                canary_manifest_sha=plan.canary_manifest_sha,
                harness_version=scored.harness_version,
                judge_samples=scored.judge_samples,
            ),
            paired=paired,
        )
    )
    loss: LossFigures | None = loss_figures(
        stored.canary_status, stored.canary_baseline, size=plan.questions
    )
    result = ScoredReading(
        scalar=scored.scalar,
        per_question=scored.per_question,
        paired_generation=None if paired is None else paired.generation,
        alarm=alarm,
        loss=loss,
    )
    return result, CanaryBandView.of(stored.canary_status)


def _reading(  # noqa: PLR0913 -- everything the record holds, handed over by the one caller
    plan: LookPlan,
    scored: LookResult,
    result: ScoredReading | UnscoredReading,
    principal: Principal,
    reading_id: str,
    look: int,
) -> CanaryReading:
    """Assemble the record from values already in hand: it runs inside the vault's lock."""
    return CanaryReading(
        reading_id=reading_id,
        topic=plan.topic,
        principal=RecordPrincipal.of(principal),
        corpus_ref=plan.corpus_ref,
        harness_version=scored.harness_version,
        judge_samples=scored.judge_samples,
        models=scored.models,
        tokens=scored.tokens,
        cost_usd=scored.cost_usd,
        canary_manifest_sha=plan.canary_manifest_sha,
        questions=plan.questions,
        look=look,
        result=result,
    )
