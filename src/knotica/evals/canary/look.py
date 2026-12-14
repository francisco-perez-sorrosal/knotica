"""One look at the canary: the act ``improve eval --canary`` carries out once an amount is confirmed.

The command line plans, previews and refuses (:mod:`knotica.cli.eval_canary`); this function is
what a confirmed plan is handed to. The order is the contract:

1. the canary in force is loaded, and refused before any request when it is not the one planned;
2. the questions are answered and graded outside the vault's lock (:func:`score_canary`: the
   model calls take minutes), through an accounting client so every outcome, one that did not
   score included, carries what it was billed;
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
from typing import Any

from knotica.core.canary_alarm import LookInputs, ReadingFacts, decide_at_look, loss_figures
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import eval_records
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
from knotica.evals.canary.load import load
from knotica.evals.canary.look_inputs import paired_main, stored_facts
from knotica.evals.canary.look_output import CanaryBandView, LookRecorded
from knotica.evals.canary.look_plan import Confirmed, LookPlan, paired_generation
from knotica.evals.canary.output import Refused
from knotica.evals.canary.refusals import CommitFailure, RefusalReason
from knotica.evals.canary.scored import LookResult, Scored, score_canary
from knotica.evals.canary.seal import other_sets_held
from knotica.evals.config import HarnessConfig
from knotica.evals.harness.accounting import UsageAccountingClient
from knotica.evals.llm import LLMClient, LLMIncompleteResponseError, Message
from knotica.store import LocalFSStore, VaultStore

__all__ = ["accounted", "run_evaluation"]

#: What the writer's refusals read as when a person is told why a look was not recorded; any
#: other cause is the vault refusing the record itself.
_COMMIT_FAILURES = {
    ErrorCode.LOCK_BUSY: CommitFailure.LOCK_BUSY,
    ErrorCode.ACCESS_DENIED: CommitFailure.ACCESS_DENIED,
    ErrorCode.GIT_ERROR: CommitFailure.GIT_ERROR,
}


class _BillingEveryReply(UsageAccountingClient):
    """The accounting client, counting a reply the API billed though the client would not hand it over.

    A reply cut at its maximum or refused is paid for, and the client reports it as an error that
    carries the usage; the plain accounting client totals only the replies it is handed, so a look
    that failed on such a reply would record less than it was billed.
    """

    def complete(  # noqa: PLR0913 -- the client protocol's own signature
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Any:
        try:
            return super().complete(
                snapshot=snapshot,
                system=system,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_schema=json_schema,
            )
        except LLMIncompleteResponseError as unfinished:
            self._count_billed(snapshot, unfinished)
            raise

    def _count_billed(self, snapshot: str, unfinished: LLMIncompleteResponseError) -> None:
        usage = unfinished.usage
        if usage is None:
            return
        with self._usage_lock:
            totals = self._by_snapshot.setdefault(snapshot, [0, 0])
            totals[0] += usage.input_tokens or 0
            totals[1] += usage.output_tokens or 0


def accounted(client: LLMClient) -> UsageAccountingClient:
    """``client`` behind the accounting proxy every look reads its tokens and cost from."""
    return _BillingEveryReply(client)


def run_evaluation(
    confirmed: Confirmed,
    *,
    source_root: Path,
    client: LLMClient,
    config: HarnessConfig,
    principal: Principal,
) -> LookRecorded | Refused:
    """Score the canary at the planned commit, commit one reading, and return what it recorded."""
    plan = confirmed.plan
    if not isinstance(plan, LookPlan):
        raise TypeError("a look is carried out from the plan of a look")
    store = LocalFSStore(source_root)
    questions = _questions_of_the_plan(store, plan)
    scored = score_canary(
        questions,
        topic=plan.topic,
        source_root=source_root,
        commit=plan.commit,
        client=accounted(client),
        config=config,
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
        failure = _COMMIT_FAILURES.get(failed.code, CommitFailure.REFUSED)
        return Refused(reason=RefusalReason.COMMIT_FAILED, commit_failure=failure)
    return LookRecorded.from_record(reading, band)


def _questions_of_the_plan(store: VaultStore, plan: LookPlan) -> tuple[Any, ...]:
    """The canary's questions, or a refusal to look at a set that is not the one planned for."""
    canary = load(store, plan.topic, other_sets_held(store, plan.topic))
    if canary.manifest.sha256 != plan.canary_manifest_sha:
        raise ValueError("the canary in force is no longer the one this look was planned for")
    return canary.questions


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

    The pairing is the plan's own function over the vault's history as it stands when the look
    is scored, so a main reading recorded since the preview is the one it is read beside.
    """
    generation = paired_generation(
        eval_records(store, plan.topic), plan.commit, scored.harness_version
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
        paired_generation=generation,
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
