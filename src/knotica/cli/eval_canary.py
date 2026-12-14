"""``knotica improve eval --canary`` -- the command-line flow of the acts on a topic's canary.

``--canary`` is the one flag that hands an evaluation to this module: ``improve eval`` first
asks :func:`canary_misuse` about every canary flag, then calls :func:`run` before it
resolves a vault or looks at any other flag, so a canary run can never fall through into
the golden bootstrap or the repeat measurement. The flags are registered here by
:func:`add_canary_flags`.

Only generation (``--canary --bootstrap``) is an act of this command so far. It plans what
it would do (:func:`knotica.evals.canary.generate.plan_generation`, which makes no request
and writes nothing) inside the one sealed span, then prints, through the one renderer
(:func:`knotica.evals.canary.output.render`) and nothing else, the free preview, the
refusal or, with ``--confirm-usd`` at or above the estimate, the run's summary. The run is
the walk of :func:`knotica.evals.canary.walk.run_generation` on the real client, built inside
the same span; the metered-fallback warning it raises is kept and written to standard error
once the span has closed. A ``--canary`` without ``--bootstrap`` is refused as misuse until
the canary has a second act.

Exit statuses of generation: ``0`` a preview, or a run that reached its target; ``1`` a run
that stopped short, for the amount, the records, a failed request or an interrupt (what it wrote
is kept, and ``Stopped: <reason>`` is on standard error; an interrupt before any candidate was
written is the refusal ``interrupted`` and writes nothing, and the house has no status of its own
for an interrupt), a
confirmed amount below the estimate, a ``--ref`` off the default branch's line, a checked-out
branch that is not the default, a vault that would not ignore the two local files, a failure;
``2`` misuse, a ``--ref`` that names no commit, a document key that names no document, a model
the price table lacks; ``3`` not configured, or no credential for the model. A preview and
every refusal make no request and write nothing. Nothing of a candidate, a source, a model's
reply, an exception or the credential reaches either stream.
"""

from __future__ import annotations

import argparse
import math
import re
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import assert_never

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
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
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.generate import Plan, UnknownRefError, plan_generation
from knotica.evals.canary.output import (
    GenerationDone,
    GenerationPreview,
    LocalPath,
    Refused,
    refusal_for_failure,
    render,
    sheet_location,
)
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import Seed, StoppedBy
from knotica.evals.canary.staging import IGNORE_PATTERNS, IgnoreRuleError
from knotica.evals.canary.summary import PrincipalId, PrincipalRef
from knotica.evals.canary.walk import run_generation
from knotica.evals.llm import AnthropicClient, MeteredApiKeyFallbackWarning
from knotica.store import LocalFSStore

__all__ = ["DEFAULT_SIZE", "add_canary_flags", "canary_misuse", "interim_refusal", "run"]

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
#: model the command cannot authenticate to is 3.
_REFUSAL_EXIT = {
    RefusalReason.UNKNOWN_DOCUMENT: EXIT_MISUSE,
    RefusalReason.UNPRICED_MODEL: EXIT_MISUSE,
    RefusalReason.UNKNOWN_REF: EXIT_MISUSE,
    RefusalReason.NO_CREDENTIAL: EXIT_NOT_CONFIGURED,
}

#: What a generation ends in, each printed by the renderer.
_Outcome = GenerationPreview | GenerationDone | Refused


def add_canary_flags(parser: argparse.ArgumentParser) -> None:
    """Add the canary's flags to the evaluation's parser; with ``--canary`` unset, nothing changes."""
    parser.add_argument(
        "--canary",
        action="store_true",
        help=(
            "act on the topic's canary instead of its golden set (default: off); "
            "see the reference for what each combination does"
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
    it; a generation's flag without ``--canary --bootstrap``; a size below 1; an amount
    that is not a positive number. A ``--confirm-usd`` with neither ``--repeats`` nor
    ``--canary`` is the repeat flow's refusal, unchanged.
    """
    if args.canary and args.repeats is not None and args.bootstrap:
        return (
            "--repeats and --bootstrap cannot both be used with --canary: "
            "each is a different act on the canary."
        )
    if args.canary and (flag := _first_given(args, _NOT_WITH_CANARY)) is not None:
        return f"{flag} cannot be used with --canary: a canary act runs on the models the configuration names."
    if not (args.canary and args.bootstrap) and (flag := _first_given(args, _GENERATION_ONLY)):
        return f"{flag} needs --canary with --bootstrap: it shapes a canary's generation."
    if args.size is not None and args.size < 1:
        return f"--size must be at least 1 (got {args.size})."
    if args.canary and args.confirm_usd is not None and not _is_positive(args.confirm_usd):
        return f"--confirm-usd must be a positive amount in USD (got {args.confirm_usd})."
    return None


def _first_given(args: argparse.Namespace, flags: tuple[tuple[str, str], ...]) -> str | None:
    return next((flag for flag, dest in flags if getattr(args, dest) is not None), None)


def _is_positive(amount: float) -> bool:
    return math.isfinite(amount) and amount > 0


def interim_refusal(args: argparse.Namespace) -> str | None:
    """Why a ``--canary`` run is refused as misuse, or ``None`` when it asks for a known act."""
    if not args.bootstrap:
        return (
            "--canary needs --bootstrap: generating a canary is the only act on it "
            "this command offers so far."
        )
    return None


def run(console: Console, args: argparse.Namespace) -> int:
    """Refuse an act the canary has not got, else plan the generation, run it if confirmed, and report."""
    if (problem := interim_refusal(args)) is not None:
        console.error(problem)
        return EXIT_MISUSE
    diagnosis = diagnose()
    if diagnosis.vault is None:
        return _report_unconfigured(console, diagnosis)
    notices: list[str] = []
    outcome = _outcome(diagnosis.vault, args, principal_from_args(args), notices)
    for notice in notices:
        console.warn(notice)
    printed = render(outcome, args.json)
    if printed.stdout:
        console.data(printed.stdout)
    if printed.stderr:
        console.error(printed.stderr)
    return _exit_status(outcome)


def _outcome(
    vault: ResolvedVault, args: argparse.Namespace, principal: Principal, notices: list[str]
) -> _Outcome:
    """Plan, and run when confirmed, inside the one sealed span; a failure in it becomes a closed refusal.

    ``notices`` collects the lines the span's own libraries raised that a person must still
    see (the metered fallback); they are filled even when the act then fails, and written
    only once the span has closed.
    """
    try:
        with sealed_channels():
            planned = _plan(vault, args)
            if not isinstance(planned, Plan):
                return planned
            if planned.confirmed_usd is None:
                return replace(planned.preview, unreadable_canary=planned.unreadable_canary)
            with _metered_fallback_noted(notices):
                return _generate(planned, vault, principal)
    except (Exception, KeyboardInterrupt) as failure:
        return refusal_for_failure(failure)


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
    """``0`` for a preview and for a run that reached its target, ``1`` for any other way it ended."""
    match outcome:
        case GenerationPreview():
            return EXIT_SUCCESS
        case GenerationDone():
            return EXIT_SUCCESS if outcome.summary.stopped_by is StoppedBy.TARGET else EXIT_ERROR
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
