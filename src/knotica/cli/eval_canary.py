"""``knotica improve eval --canary`` -- the command-line flow of the acts on a topic's canary.

``--canary`` is the one flag that hands an evaluation to this module: ``improve eval`` first
asks :func:`canary_misuse` about every canary flag, then calls :func:`run` before it
resolves a vault or looks at any other flag, so a canary run can never fall through into
the golden bootstrap or the repeat measurement. The flags are registered here by
:func:`add_canary_flags`.

Three acts are this command's: generation (``--canary --bootstrap``), one look at the canary
(``--canary``) and a measurement of its noise (``--canary --repeats K``). Each plans what it
would do (a plan makes no request and writes nothing) inside the one sealed span, then prints,
through the one renderer (:func:`knotica.evals.canary.output.render`) and nothing else, the free
preview, the refusal or, with ``--confirm-usd`` at or above the estimate, what the act did. A
confirmed look or measurement is carried out by :func:`~knotica.evals.canary.look.run_evaluation`
or :func:`~knotica.evals.canary.measure.run_measurement`; the real client is built here, as a
generation builds its own. The metered-fallback warning an act raises is kept and written to
standard error once the span has closed. Anything raised inside the span, of any kind, becomes
a closed refusal and none of its text is printed.

Exit statuses: ``0`` a preview, a generation that reached its target, a look that scored and a
measurement that kept every repeat asked; ``7`` the topic has no frozen canary; ``1`` a run
that stopped short, for the amount, the records, a failed request or an interrupt (what it wrote
is kept, and ``Stopped: <reason>`` is on standard error; an interrupt before any candidate was
written is the refusal ``interrupted`` and writes nothing, and the house has no status of its own
for an interrupt), a look
that did not score, a measurement that stopped short, a canary that cannot be loaded, a source
record the measurement's commit lacks, a confirmed amount below the estimate, a ``--ref`` off
the default branch's line, a checked-out branch that is not the default, a vault that would not
ignore the two local files, a failure;
``2`` misuse, a ``--ref`` that names no commit, a document key that names no document, a model
the price table lacks; ``3`` not configured, or no credential for the model. A preview and
every refusal make no request and write nothing. Nothing of a candidate, a source, a model's
reply, an exception or the credential reaches either stream.

SIGINT, SIGTERM and SIGHUP during a confirmed look or measurement are the same interrupt: no new
request is made, the calls in flight are waited for (:data:`~knotica.evals.canary.scored.IN_FLIGHT_WAIT_SECONDS`
at most, and a second interrupt ends the wait), the look is recorded ``interrupted`` and its clone
removed. The libraries scoring a look leave worker threads running that the act cannot stop, so an
act that ends with a thread of its own still running (an interrupted one does) never opens its
channels again: its result is written straight to the process's own descriptors and the process
ends there.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import re
import signal
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import NoReturn, TypedDict, assert_never

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NO_CANARY,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    Console,
    principal_from_args,
    unconfigured,
)
from knotica.core.config import ConfigDiagnosis, ConfigState, ResolvedVault, diagnose
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import read_loop_state
from knotica.core.models_config import resolve_models_config
from knotica.core.principal import Principal
from knotica.core.records.canary import LookOutcome
from knotica.core.status_canary import metrics_canary
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.alarm_tables import LookStanding
from knotica.evals.canary.generate import Plan, UnknownRefError, plan_generation
from knotica.evals.canary.look import run_evaluation
from knotica.evals.canary.look_output import (
    CanaryBandView,
    EstimateBasis,
    JudgeWorker,
    LookOutput,
    LookPreview,
    LookRecorded,
    MeasurementPreview,
    MeasurementRecorded,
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
from knotica.evals.canary.output import (
    BranchName,
    GenerationDone,
    GenerationPreview,
    LocalPath,
    Refused,
    TopicName,
    refusal_for_failure,
    render,
    sheet_location,
)
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.scored import ActStop
from knotica.evals.canary.seal import CommitSha, Digest, Seed, StoppedBy
from knotica.evals.canary.staging import IGNORE_PATTERNS, IgnoreRuleError
from knotica.evals.canary.summary import ModelName, PrincipalId, PrincipalRef
from knotica.evals.canary.walk import run_generation
from knotica.evals.config import MAX_NUM_THREADS, HarnessConfig, harness_version
from knotica.evals.harness.repeat import MIN_REPEATS
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import AnthropicClient, MeteredApiKeyFallbackWarning
from knotica.store import LocalFSStore, VaultStore

__all__ = ["DEFAULT_SIZE", "add_canary_flags", "canary_misuse", "run"]

#: How many accepted questions a generation aims for when ``--size`` is not given.
DEFAULT_SIZE = 42

_HEX_DIGITS = re.compile(r"[0-9a-fA-F]+")

#: Flags that only generation takes, and the namespace attribute of each.
_GENERATION_ONLY = (
    ("--seed", "seed"),
    ("--size", "size"),
    ("--exclude-document", "exclude_document"),
)
#: Flags of the plain evaluation that no canary act takes: the canary runs on the models the
#: configuration names, so that no act is run on an instrument the others were not.
_NOT_WITH_CANARY = (
    ("--n-judge-samples", "n_judge_samples"),
    ("--judge-snapshot", "judge_snapshot"),
    ("--worker-snapshot", "worker_snapshot"),
)
#: Flags that bound what a look may spend and how it runs, and the namespace attribute of each:
#: a look takes them into its configuration, a generation is bounded by ``--confirm-usd`` alone.
_LOOK_CAPS = (
    ("--max-usd", "max_usd"),
    ("--max-total-tokens", "max_total_tokens"),
    ("--num-threads", "num_threads"),
)
#: The exit status of the refusals that are not a plain failure (exit 1): a misuse is 2, a
#: model the command cannot authenticate to is 3, a topic with no canary is 7.
_REFUSAL_EXIT = {
    RefusalReason.NO_CANARY: EXIT_NO_CANARY,
    RefusalReason.UNKNOWN_DOCUMENT: EXIT_MISUSE,
    RefusalReason.UNPRICED_MODEL: EXIT_MISUSE,
    RefusalReason.UNKNOWN_REF: EXIT_MISUSE,
    RefusalReason.NO_CREDENTIAL: EXIT_NOT_CONFIGURED,
}

#: The signals that end a process by default and a person sends to stop one: each is an interrupt.
_STOPPING_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
#: Said once on standard error when the wait for the calls in flight ran out: a count, never a text.
_UNAWAITED_LINE = (
    "{count} request(s) were still in flight when the wait for them ended; "
    "their cost, if any, is not in the record."
)

#: What an act ends in, each printed by the renderer.
_Outcome = GenerationPreview | GenerationDone | Refused | LookOutput


def add_canary_flags(parser: argparse.ArgumentParser) -> None:
    """Add the canary's flags to the evaluation's parser; with ``--canary`` unset, nothing changes."""
    parser.add_argument(
        "--canary",
        action="store_true",
        help=(
            "act on the topic's canary instead of its golden set (default: off, the plain "
            "evaluation of the golden set, which bills one evaluation of its questions). "
            "On the canary: with --bootstrap it generates the canary's candidate questions "
            "(billed per candidate, up to the amount confirmed); alone it evaluates the frozen "
            "canary once, one look at one commit (billed as one evaluation of its questions); "
            "with --repeats K it measures the canary's run-to-run noise, up to K looks (billed "
            "per look). Each previews its cost and bills nothing until --confirm-usd is given"
        ),
    )
    parser.add_argument(
        "--seed",
        type=_seed,
        metavar="HEX",
        help=(
            "with --canary --bootstrap: the seed that orders the records the generator is "
            "asked about, in hexadecimal digits (default: drawn at random when it runs; a "
            "preview says whether one was passed and never prints it)"
        ),
    )
    parser.add_argument(
        "--size",
        type=int,
        metavar="N",
        help=(
            "with --canary --bootstrap: how many accepted questions to generate, at least 1; "
            "it stops once the size and a quarter of it, rounded up, are accepted "
            f"(default: {DEFAULT_SIZE})"
        ),
    )
    parser.add_argument(
        "--exclude-document",
        nargs="+",
        metavar="KEY",
        help=(
            "with --canary --bootstrap: one or more document keys whose records the "
            "generator is never asked about (default: none)"
        ),
    )


def _seed(text: str) -> Seed:
    """A seed as typed: hexadecimal digits, kept as typed because the order depends on the text."""
    if _HEX_DIGITS.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("a seed is hexadecimal digits (0-9, a-f)")
    return Seed(text)


def canary_misuse(args: argparse.Namespace) -> str | None:
    """The first thing wrong with how the canary's flags are combined, or ``None``.

    Checked before any configuration or vault work, in this order, and each bills and
    writes nothing: both acts' flags with ``--canary``; a plain evaluation's model flag with
    it; a look's cap with a generation; a generation's flag without ``--canary --bootstrap``;
    a size below 1; a look's repeats or cap that is out of range; an amount that is not a
    positive number. A ``--confirm-usd`` with neither ``--repeats`` nor
    ``--canary`` is the repeat flow's refusal, unchanged.
    """
    if args.canary and args.repeats is not None and args.bootstrap:
        return (
            "--repeats and --bootstrap cannot both be used with --canary: "
            "each is a different act on the canary."
        )
    if args.canary and (flag := _first_given(args, _NOT_WITH_CANARY)) is not None:
        return f"{flag} cannot be used with --canary: a canary act runs on the models the configuration names."
    if args.canary and args.bootstrap and (flag := _first_given(args, _LOOK_CAPS)) is not None:
        return (
            f"{flag} cannot be used with --canary --bootstrap: it bounds a look, "
            "and --confirm-usd is the amount that bounds a generation."
        )
    if not (args.canary and args.bootstrap) and (flag := _first_given(args, _GENERATION_ONLY)):
        return f"{flag} needs --canary with --bootstrap: it shapes a canary's generation."
    if args.size is not None and args.size < 1:
        return f"--size must be at least 1 (got {args.size})."
    if args.canary and not args.bootstrap and (problem := _look_flags_misuse(args)) is not None:
        return problem
    if args.canary and args.confirm_usd is not None and not _is_positive(args.confirm_usd):
        return f"--confirm-usd must be a positive amount in USD (got {args.confirm_usd})."
    return None


def _first_given(args: argparse.Namespace, flags: tuple[tuple[str, str], ...]) -> str | None:
    return next((flag for flag, dest in flags if getattr(args, dest) is not None), None)


def _is_positive(amount: float) -> bool:
    return math.isfinite(amount) and amount > 0


def _look_flags_misuse(args: argparse.Namespace) -> str | None:
    """What is out of range in a look's or a measurement's own flags, before any configuration is read."""
    if args.repeats is not None and args.repeats < MIN_REPEATS:
        return f"--repeats must be at least {MIN_REPEATS}: one repeat has no spread (got {args.repeats})."
    if args.max_usd is not None and not _is_positive(args.max_usd):
        return f"--max-usd must be a positive amount in USD (got {args.max_usd})."
    if args.max_total_tokens is not None and args.max_total_tokens < 1:
        return f"--max-total-tokens must be at least 1 (got {args.max_total_tokens})."
    if args.num_threads is not None and not 1 <= args.num_threads <= MAX_NUM_THREADS:
        return f"--num-threads must be from 1 to {MAX_NUM_THREADS} (got {args.num_threads})."
    return None


def run(console: Console, args: argparse.Namespace) -> int:
    """Plan the act the flags name, carry it out if confirmed, and report what it let out."""
    diagnosis = diagnose()
    if diagnosis.vault is None:
        return _report_unconfigured(console, diagnosis)
    notices: list[str] = []
    stop = ActStop()
    threads_before = frozenset(threading.enumerate())
    with sealed_channels() as seal:
        outcome = _outcome(diagnosis.vault, args, principal_from_args(args), notices, stop)
        if _must_end_here(threads_before):
            there = replace(console, out=seal.stdout, err=seal.stderr)
            _show(there, outcome, notices, args.json, stop)
            seal.flush()
            _end_process(_exit_status(outcome))
    _show(console, outcome, notices, args.json, stop)
    return _exit_status(outcome)


def _show(
    console: Console, outcome: _Outcome, notices: list[str], as_json: bool, stop: ActStop
) -> None:
    """Write what an act ended in, through the one renderer, with the lines the span kept."""
    for notice in notices:
        console.warn(notice)
    printed = render(outcome, as_json)
    if printed.stdout:
        console.data(printed.stdout)
    if printed.stderr:
        console.error(printed.stderr)
    if stop.unawaited:
        console.error(_UNAWAITED_LINE.format(count=stop.unawaited))


def _must_end_here(threads_before: frozenset[threading.Thread]) -> bool:
    """Whether the act left a thread of its own running, so the process must end inside the sealed span.

    Such a thread outlives the span and writes where the streams then point (the scoring library
    leaves its workers running when it is interrupted, and does not wait for them), and a request
    that never answers would keep the process alive after its result was shown. With no thread
    left nothing can write after the span, and the act returns as any other does.
    """
    return any(
        thread not in threads_before and not thread.daemon for thread in threading.enumerate()
    )


def _end_process(status: int) -> NoReturn:
    """End the process with ``status``, without the interpreter's wait for the threads left running.

    Everything the act owed has been committed and written by now, and the span is still closed.
    """
    logging.shutdown()
    os._exit(status)


def _outcome(
    vault: ResolvedVault,
    args: argparse.Namespace,
    principal: Principal,
    notices: list[str],
    stop: ActStop,
) -> _Outcome:
    """Plan, and run when confirmed; a failure becomes a closed refusal. The caller holds the sealed span.

    ``notices`` collects the lines the span's own libraries raised that a person must still
    see (the metered fallback); they are filled even when the act then fails, and written
    only once the span has closed. The handler catches every ``BaseException``, a ``SystemExit``
    included: a failure's text may hold a question, and only its kind is read.
    """
    try:
        if args.bootstrap:
            return _generation_outcome(vault, args, principal, notices)
        return _look_outcome(vault, args, principal, notices, stop)
    except BaseException as failure:
        return refusal_for_failure(failure)


def _generation_outcome(
    vault: ResolvedVault, args: argparse.Namespace, principal: Principal, notices: list[str]
) -> GenerationPreview | GenerationDone | Refused:
    planned = _plan(vault, args)
    if not isinstance(planned, Plan):
        return planned
    if planned.confirmed_usd is None:
        return replace(planned.preview, unreadable_canary=planned.unreadable_canary)
    with _metered_fallback_noted(notices):
        return _generate(planned, vault, principal)


def _plan(vault: ResolvedVault, args: argparse.Namespace) -> Plan | Refused:
    try:
        return plan_generation(
            VaultVcs(vault.path),
            LocalFSStore(vault.path),
            topic=args.topic,
            ref=args.ref,
            seed=args.seed,
            size=DEFAULT_SIZE if args.size is None else args.size,
            excluded_documents=args.exclude_document or (),
            confirmed_usd=args.confirm_usd,
            judge_snapshot=resolve_models_config().judge,
        )
    except UnknownRefError:
        return Refused(reason=RefusalReason.UNKNOWN_REF)


# --- A look and a measurement ----------------------------------------------------------------


def _look_outcome(
    vault: ResolvedVault,
    args: argparse.Namespace,
    principal: Principal,
    notices: list[str],
    stop: ActStop,
) -> _Outcome:
    """Plan a look or a measurement from the flags; preview it, refuse it, or carry out what is confirmed."""
    config = _harness_config(args)
    store = LocalFSStore(vault.path)
    instrument = harness_version(JUDGE_PROMPT_HASH, config)
    try:
        planned = _plan_look(VaultVcs(vault.path), store, args, config, instrument)
    except UnknownRefError:
        return Refused(reason=RefusalReason.UNKNOWN_REF)
    if isinstance(planned, PlanRefusal):
        return _refused(planned, args.topic)
    decision = decide_start(planned, args.confirm_usd)
    match decision:
        case Previewed():
            return _preview(planned)
        case BelowEstimate(confirmed=confirmed_usd, estimate=estimate):
            return Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(confirmed_usd, estimate))
        case Confirmed():
            return _carry_out(decision, vault, config, principal, notices, stop)


def _harness_config(args: argparse.Namespace) -> HarnessConfig:
    """The configuration's models and ceilings, with the caps the person typed (values checked already)."""
    typed = {dest: getattr(args, dest) for _, dest in _LOOK_CAPS if getattr(args, dest) is not None}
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


def _refused(refusal: PlanRefusal, topic: str) -> Refused:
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
            return Refused(reason=RefusalReason.UNPRICED_MODEL, ids=(ModelName(refusal.models[0]),))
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


def _preview(plan: LookPlan | MeasurementPlan) -> LookPreview | MeasurementPreview:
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
    with _metered_fallback_noted(notices):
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
                return (
                    look if isinstance(look, Refused) else look.stood(_standing(vault, look.topic))
                )
            return run_measurement(
                confirmed,
                source_root=vault.path,
                client=client,
                config=config,
                principal=principal,
                stop=stop,
            )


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


def _standing(vault: ResolvedVault, topic: TopicName) -> LookStanding:
    """Where the topic's canary and alarm stand now that the look's record is committed.

    Read once, from the one report builder, after the act returned: the look's own decision is
    the record's, and this is what a read finds with that record in the vault.
    """
    store = LocalFSStore(vault.path)
    return LookStanding.of(metrics_canary(store, topic, read_loop_state(store, topic)))


def _generate(plan: Plan, vault: ResolvedVault, principal: Principal) -> GenerationDone | Refused:
    """Run a confirmed plan on the real client; what the walk cannot carry out becomes a closed refusal."""
    try:
        client = AnthropicClient()
        ran = run_generation(
            plan,
            client,
            vcs=VaultVcs(vault.path),
            store=LocalFSStore(vault.path),
            principal=PrincipalRef(kind=principal.kind, id=PrincipalId(principal.id)),
            generated_on=datetime.now(UTC).date(),
        )
    except KnoticaError as unauthenticated:
        if unauthenticated.code is not ErrorCode.NOT_CONFIGURED:
            raise
        return Refused(reason=RefusalReason.NO_CREDENTIAL)
    except IgnoreRuleError:
        return Refused(
            reason=RefusalReason.IGNORE_RULE,
            paths=tuple(LocalPath(pattern) for pattern in IGNORE_PATTERNS),
        )
    if isinstance(ran, Refused):
        return ran
    return GenerationDone(
        topic=ran.topic,
        summary=ran.summary,
        sheet=sheet_location(vault.path, ran.topic),
        confirmed_usd=ran.confirmed_usd,
        unreadable_canary=plan.unreadable_canary,
    )


@contextmanager
def _metered_fallback_noted(notices: list[str]) -> Iterator[None]:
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


def _exit_status(outcome: _Outcome) -> int:
    """``0`` for a preview and for a run that reached its target, ``1`` for any other way it ended.

    A refusal's status is its reason's. A look reached its target by scoring; a measurement by
    keeping every repeat it was asked for.
    """
    match outcome:
        case GenerationPreview() | LookPreview() | MeasurementPreview():
            return EXIT_SUCCESS
        case GenerationDone():
            return EXIT_SUCCESS if outcome.summary.stopped_by is StoppedBy.TARGET else EXIT_ERROR
        case LookRecorded():
            return EXIT_SUCCESS if outcome.outcome is LookOutcome.SCORED else EXIT_ERROR
        case MeasurementRecorded():
            return EXIT_SUCCESS if outcome.repeats == outcome.repeats_asked else EXIT_ERROR
        case Refused():
            return _REFUSAL_EXIT.get(outcome.reason, EXIT_ERROR)
        case _:
            assert_never(outcome)


def _report_unconfigured(console: Console, diagnosis: ConfigDiagnosis) -> int:
    """Non-READY config states all exit 3; render the state-specific remediation."""
    if diagnosis.state == ConfigState.UNCONFIGURED:
        return unconfigured(console)
    console.error(diagnosis.detail)
    if diagnosis.remediation:
        console.error(f"To fix: {diagnosis.remediation}")
    return EXIT_NOT_CONFIGURED
