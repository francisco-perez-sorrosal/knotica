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
import threading
from dataclasses import replace
from datetime import UTC, datetime
from typing import NoReturn, assert_never

from knotica.cli.eval_canary_looks import LOOK_CAPS, look_outcome, metered_fallback_noted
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
from knotica.core.models_config import resolve_models_config
from knotica.core.principal import Principal
from knotica.core.records.canary import LookOutcome
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.generate import Plan, UnknownRefError, plan_generation
from knotica.evals.canary.look_output import (
    LookOutput,
    LookPreview,
    LookRecorded,
    MeasurementPreview,
    MeasurementRecorded,
)
from knotica.evals.canary.output import (
    GenerationDone,
    GenerationPreview,
    LocalPath,
    Refused,
    VaultName,
    VaultRef,
    refusal_for_failure,
    render,
    sheet_location,
)
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import Act, RefusalReason
from knotica.evals.canary.scored import ActStop
from knotica.evals.canary.seal import Seed, StoppedBy
from knotica.evals.canary.staging import IGNORE_PATTERNS, IgnoreRuleError
from knotica.evals.canary.summary import PrincipalId, PrincipalRef
from knotica.evals.canary.walk import run_generation
from knotica.evals.config import MAX_NUM_THREADS
from knotica.evals.harness.repeat import MIN_REPEATS
from knotica.evals.llm import AnthropicClient
from knotica.store import LocalFSStore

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
#: The exit status of the refusals that are not a plain failure (exit 1): a misuse is 2, a
#: model the command cannot authenticate to is 3, a topic with no canary is 7.
_REFUSAL_EXIT = {
    RefusalReason.NO_CANARY: EXIT_NO_CANARY,
    RefusalReason.UNKNOWN_DOCUMENT: EXIT_MISUSE,
    RefusalReason.UNPRICED_MODEL: EXIT_MISUSE,
    RefusalReason.UNKNOWN_REF: EXIT_MISUSE,
    RefusalReason.NO_CREDENTIAL: EXIT_NOT_CONFIGURED,
}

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
            "act on the topic's canary instead of its golden set. Without it, the plain "
            "evaluation of the golden set bills one evaluation of its questions (default: off). "
            "With it there are three billed acts, each previewing its cost and billing nothing "
            "until --confirm-usd covers its estimate: with --bootstrap it generates the "
            "canary's candidate questions (billed per candidate; --confirm-usd is its only "
            "bound; --seed, --size and --exclude-document apply); alone it takes one look, "
            "one evaluation of the frozen canary at one commit (billed once; --max-usd, "
            "--max-total-tokens and --num-threads apply); with --repeats K it measures the "
            "canary's noise, up to K looks (billed per look; the same caps apply). "
            "Putting measurements into use as the canary's band is another command, free: "
            "improve loop --adopt-band --canary"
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
    if args.canary and args.bootstrap and (flag := _first_given(args, LOOK_CAPS)) is not None:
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
    outcome: _Outcome
    try:
        if args.bootstrap:
            outcome = _generation_outcome(vault, args, principal, notices)
        else:
            outcome = look_outcome(vault, args, principal, notices, stop)
    except BaseException as failure:
        outcome = refusal_for_failure(failure, _act_of(args))
    return _naming(vault, outcome)


def _act_of(args: argparse.Namespace) -> Act:
    if args.bootstrap:
        return Act.GENERATION
    return Act.LOOK if args.repeats is None else Act.MEASUREMENT


def _naming(vault: ResolvedVault, outcome: _Outcome) -> _Outcome:
    """What an act ends in, with the vault it acted on named where its value has a place for it."""
    if isinstance(outcome, GenerationPreview | Refused):
        ref = VaultRef(name=VaultName(vault.name), path=LocalPath(str(vault.path)))
        return replace(outcome, vault=ref)
    return outcome


def _generation_outcome(
    vault: ResolvedVault, args: argparse.Namespace, principal: Principal, notices: list[str]
) -> GenerationPreview | GenerationDone | Refused:
    planned = _plan(vault, args)
    if not isinstance(planned, Plan):
        return planned
    if planned.confirmed_usd is None:
        return replace(planned.preview, unreadable_canary=planned.unreadable_canary)
    with metered_fallback_noted(notices):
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
