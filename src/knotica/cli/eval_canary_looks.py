"""A look and a measurement of the canary, on the command line: planned, previewed, refused or carried out.

:func:`~knotica.cli.eval_canary.run` hands an act that is not a generation to :func:`look_outcome`,
which plans a look (``--canary``) or a measurement (``--canary --repeats K``) inside the sealed
span its caller holds, decides from the amount confirmed whether to preview, refuse or start it,
and carries out what is confirmed on the real client: a look through
:func:`~knotica.evals.canary.look.run_evaluation`, a measurement through
:func:`~knotica.evals.canary.measure.run_measurement`. What an act ends in is handed back as a
closed value; the one renderer prints it. SIGINT, SIGTERM and SIGHUP during a confirmed act are
one interrupt that sets the act's stop (see :func:`_stopped_by_signals`).
"""

from __future__ import annotations

import argparse
import signal
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import NoReturn, TypedDict, assert_never

from knotica.core.config import ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import read_loop_state
from knotica.core.models_config import resolve_models_config
from knotica.core.principal import Principal
from knotica.core.records.canary import LookOutcome
from knotica.core.status_canary import metrics_canary
from knotica.core.canary_looks import read_measurements
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.alarm_tables import VaultRef, LookStanding
from knotica.evals.canary.generate import UnknownRefError
from knotica.evals.canary.look import run_evaluation
from knotica.evals.canary.look_output import (
    CanaryBandView,
    CeilingMet,
    EstimateBasis,
    JudgeWorker,
    LookOutput,
    LookPreview,
    LookRecorded,
    MeasurementPreview,
    MeasurementRecorded,
    RecordId,
)
from knotica.evals.canary.look_plan import (
    BelowEstimate,
    BranchNotDefault,
    CanaryUnloadable,
    CommitOffLine,
    Confirmed,
    LookPlan,
    MeasurementPlan,
    NoFrozenCanary,
    PlanRefusal,
    Previewed,
    RecordsMissing,
    Unpriced,
    decide_start,
    plan_look,
    plan_measurement,
)
from knotica.evals.canary.measure import run_measurement
from knotica.evals.canary.output import BranchName, LocalPath, Refused, TopicName, VaultName
from knotica.evals.canary.refusals import Act, RefusalReason
from knotica.evals.canary.scored import ActStop
from knotica.evals.canary.seal import CommitSha, Digest
from knotica.evals.canary.summary import ModelName
from knotica.evals.config import HarnessConfig, harness_version
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import AnthropicClient, MeteredApiKeyFallbackWarning
from knotica.store import LocalFSStore, VaultStore

__all__ = ["LOOK_CAPS", "look_outcome", "metered_fallback_noted"]

#: Flags that bound what a look may spend and how it runs, and the namespace attribute of each:
#: a look takes them into its configuration, a generation is bounded by ``--confirm-usd`` alone.
LOOK_CAPS = (
    ("--max-usd", "max_usd"),
    ("--max-total-tokens", "max_total_tokens"),
    ("--num-threads", "num_threads"),
)

#: The signals that end a process by default and a person sends to stop one: each is an interrupt.
_STOPPING_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def look_outcome(
    vault: ResolvedVault,
    args: argparse.Namespace,
    principal: Principal,
    notices: list[str],
    stop: ActStop,
) -> LookOutput | Refused:
    """Plan a look or a measurement from the flags; preview it, refuse it, or carry out what is confirmed."""
    config = _harness_config(args)
    store = LocalFSStore(vault.path)
    instrument = harness_version(JUDGE_PROMPT_HASH, config)
    try:
        planned = _plan_look(VaultVcs(vault.path), store, args, config, instrument)
    except UnknownRefError:
        return Refused(reason=RefusalReason.UNKNOWN_REF)
    if isinstance(planned, PlanRefusal):
        return _refused(planned, args.topic, _act_of(args))
    decision = decide_start(planned, args.confirm_usd)
    match decision:
        case Previewed():
            return _preview(planned, vault)
        case BelowEstimate(confirmed=confirmed_usd, estimate=estimate):
            return Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(confirmed_usd, estimate))
        case Confirmed():
            return _carry_out(decision, vault, config, principal, notices, stop)


def _harness_config(args: argparse.Namespace) -> HarnessConfig:
    """The configuration's models and ceilings, with the caps the person typed (values checked already)."""
    typed = {dest: getattr(args, dest) for _, dest in LOOK_CAPS if getattr(args, dest) is not None}
    base = resolve_models_config().to_harness_base()
    return base.with_overrides(**typed) if typed else base


def _plan_look(
    vcs: VaultVcs,
    store: VaultStore,
    args: argparse.Namespace,
    config: HarnessConfig,
    instrument: str,
) -> LookPlan | MeasurementPlan | PlanRefusal:
    if args.repeats is None:
        return plan_look(
            vcs, store, topic=args.topic, ref=args.ref, config=config, instrument=instrument
        )
    return plan_measurement(
        vcs,
        store,
        topic=args.topic,
        ref=args.ref,
        repeats=args.repeats,
        config=config,
        instrument=instrument,
    )


def _act_of(args: argparse.Namespace) -> Act:
    return Act.LOOK if args.repeats is None else Act.MEASUREMENT


def _refused(refusal: PlanRefusal, topic: str, act: Act) -> Refused:
    """A plan's refusal as the closed value that names it: ids, counts and a reason, never a key."""
    named = TopicName(topic)
    match refusal:
        case NoFrozenCanary():
            return Refused(reason=RefusalReason.NO_CANARY, topic=named)
        case CanaryUnloadable():
            return Refused(
                reason=RefusalReason.CANARY_UNLOADABLE,
                topic=named,
                unloadable=refusal.reason,
                other_set=refusal.other_set,
                counts=() if refusal.count is None else (refusal.count,),
            )
        case BranchNotDefault():
            branches = (BranchName(refusal.branch), BranchName(refusal.default))
            return Refused(reason=RefusalReason.BRANCH_NOT_DEFAULT, ids=branches)
        case CommitOffLine():
            ids = (refusal.commit, BranchName(refusal.default))
            return Refused(reason=RefusalReason.COMMIT_OFF_LINE, ids=ids)
        case Unpriced():
            return Refused(
                reason=RefusalReason.UNPRICED_MODEL, ids=(ModelName(refusal.models[0]),), act=act
            )
        case RecordsMissing():
            counts = (refusal.missing, refusal.size)
            return Refused(
                reason=RefusalReason.RECORDS_MISSING, ids=(refusal.commit,), counts=counts
            )
        case _:
            assert_never(refusal)


class _Shown(TypedDict):
    """What both previews show of a plan."""

    topic: TopicName
    commit: CommitSha
    questions: int
    looks: int
    models: JudgeWorker
    max_usd: float
    max_total_tokens: int
    estimated_usd: float
    estimate_basis: EstimateBasis
    vault: VaultRef


def _preview(
    plan: LookPlan | MeasurementPlan, vault: ResolvedVault
) -> LookPreview | MeasurementPreview:
    """What a person confirms an amount against: the plan's own commit, reason and band."""
    shown = _Shown(
        topic=TopicName(plan.topic),
        commit=plan.commit,
        questions=plan.questions,
        looks=plan.looks,
        models=JudgeWorker(
            judge=ModelName(plan.models.judge), worker=ModelName(plan.models.worker)
        ),
        max_usd=plan.max_usd,
        max_total_tokens=plan.max_total_tokens,
        estimated_usd=plan.estimated_usd,
        estimate_basis=plan.estimate.basis,
        vault=VaultRef(name=VaultName(vault.name), path=LocalPath(str(vault.path))),
    )
    match plan:
        case LookPlan():
            return LookPreview(
                **shown,
                why=plan.why,
                canary_sha=Digest(plan.canary_manifest_sha),
                paired=plan.paired,
                band=CanaryBandView.of(plan.band),
            )
        case MeasurementPlan():
            return MeasurementPreview(**shown, why=plan.why, repeats_asked=plan.repeats_asked)


def _carry_out(  # noqa: PLR0913 -- what one confirmed act is handed
    confirmed: Confirmed,
    vault: ResolvedVault,
    config: HarnessConfig,
    principal: Principal,
    notices: list[str],
    stop: ActStop,
) -> LookRecorded | MeasurementRecorded | Refused:
    """Build the real client and hand the confirmed plan to the act that carries it out."""
    with metered_fallback_noted(notices):
        try:
            client = AnthropicClient()
        except KnoticaError as unauthenticated:
            if unauthenticated.code is not ErrorCode.NOT_CONFIGURED:
                raise
            return Refused(reason=RefusalReason.NO_CREDENTIAL)
        with _stopped_by_signals(stop):
            if isinstance(confirmed.plan, LookPlan):
                look = run_evaluation(
                    confirmed,
                    source_root=vault.path,
                    client=client,
                    config=config,
                    principal=principal,
                    stop=stop,
                )
                if isinstance(look, Refused):
                    return look
                return _told_of(look, confirmed, config).stood(_standing(vault, look.topic))
            done = run_measurement(
                confirmed,
                source_root=vault.path,
                client=client,
                config=config,
                principal=principal,
                stop=stop,
            )
            if isinstance(done, Refused):
                return done
            return done.after(_earlier_measurement(vault, done))


@contextmanager
def _stopped_by_signals(stop: ActStop) -> Iterator[None]:
    """For the act's span, make each signal that would end the process an interrupt: set ``stop``, then raise.

    The stop is set in the handler itself, before anything else runs, so that no thread starts a
    request in the time it takes the interrupt to reach the act. A signal the process was told to
    ignore (``nohup``, a background job) stays ignored, and the handlers are put back on the way
    out. Signals reach the main thread only, so anywhere else this does nothing.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stopping(signum: int, frame: object) -> NoReturn:
        stop.set()
        raise KeyboardInterrupt

    before = {number: signal.getsignal(number) for number in _STOPPING_SIGNALS}
    handled = [n for n, was in before.items() if was is not None and was is not signal.SIG_IGN]
    for number in handled:
        signal.signal(number, stopping)
    try:
        yield
    finally:
        for number in handled:
            signal.signal(number, before[number])


def _told_of(look: LookRecorded, confirmed: Confirmed, config: HarnessConfig) -> LookRecorded:
    """A look recorded ``ceiling``, with the limit its recorded spend reached."""
    if look.outcome is not LookOutcome.CEILING:
        return look
    return look.passed(
        CeilingMet.of(
            look.cost_usd,
            max_usd=config.max_usd,
            confirmed_usd=confirmed.confirmed_usd,
            max_total_tokens=config.max_total_tokens,
        )
    )


def _earlier_measurement(vault: ResolvedVault, done: MeasurementRecorded) -> RecordId | None:
    """The newest other measurement of this canary set at this commit, on this instrument, that kept a repeat."""
    kept = read_measurements(LocalFSStore(vault.path), done.topic)
    this = next((m for m in kept if m.measurement_id == done.measurement_id), None)
    if this is None:
        return None
    shared = (this.canary_manifest_sha, this.corpus_ref, this.harness_version, this.judge_samples)
    same = [
        RecordId(m.measurement_id)
        for m in kept
        if m is not this
        and m.repeats > 0
        and (m.canary_manifest_sha, m.corpus_ref, m.harness_version, m.judge_samples) == shared
    ]
    return max(same, default=None)


def _standing(vault: ResolvedVault, topic: TopicName) -> LookStanding:
    """Where the topic's canary and alarm stand now that the look's record is committed.

    Read once, from the one report builder, after the act returned: the look's own decision is
    the record's, and this is what a read finds with that record in the vault.
    """
    store = LocalFSStore(vault.path)
    return LookStanding.of(metrics_canary(store, topic, read_loop_state(store, topic)))


@contextmanager
def metered_fallback_noted(notices: list[str]) -> Iterator[None]:
    """Keep the library's metered-API-key fallback warning as the ``WARNING:`` line the command prints.

    The span ignores warnings and closes standard error, so the line is recorded here, inside
    it, and written by the caller after it. Kept even when the wrapped call fails: the metered
    credential was already chosen, so the person must still see it. The warning's text names
    the two variables and never a credential's value.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", MeteredApiKeyFallbackWarning)
        try:
            yield
        finally:
            notices.extend(
                f"WARNING: {entry.message}"
                for entry in caught
                if issubclass(entry.category, MeteredApiKeyFallbackWarning)
            )
