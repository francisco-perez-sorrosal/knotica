"""``knotica improve eval --canary`` -- the command-line flow of the acts on a topic's canary.

``--canary`` is the one flag that hands an evaluation to this module: ``improve eval`` first
asks :func:`canary_misuse` about every canary flag, then calls :func:`run` before it
resolves a vault or looks at any other flag, so a canary run can never fall through into
the golden bootstrap or the repeat measurement. The flags are registered here by
:func:`add_canary_flags`.

Only generation (``--canary --bootstrap``) is an act of this command so far. It plans what
it would do (:func:`knotica.evals.canary.generate.plan_generation`, which makes no request
and writes nothing) inside the one sealed span, then prints, through the one renderer
(:func:`knotica.evals.canary.output.render`) and nothing else, the free preview or the
refusal. A confirmed amount that covers the estimate waits for the walk: it stops at the
stub path of ``main`` (exit 1). A ``--canary`` without ``--bootstrap`` is refused as misuse
until the canary has a second act.

Exit statuses of generation: ``0`` a preview; ``1`` a confirmed amount below the estimate,
a ``--ref`` off the default branch's line, a checked-out branch that is not the default, a
failure; ``2`` misuse, a ``--ref`` that names no commit, a document key that names no
document, a model the price table lacks; ``3`` not configured. A preview and every refusal
make no request and write nothing.
"""

from __future__ import annotations

import argparse
import math
import re
from typing import assert_never

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    Console,
    unconfigured,
)
from knotica.core.config import ConfigDiagnosis, ConfigState, ResolvedVault, diagnose
from knotica.core.models_config import resolve_models_config
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.generate import Plan, UnknownRefError, plan_generation
from knotica.evals.canary.output import Printed, Refused, refusal_for_failure, render
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import Seed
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
#: The refusals that are a misuse of the command (exit 2); every other one exits 1.
_MISUSE_REASONS = frozenset({RefusalReason.UNKNOWN_DOCUMENT, RefusalReason.UNPRICED_MODEL})

#: What a generation's planning ends in: a plan, a refusal, or a ``--ref`` that names no commit.
_Outcome = Plan | Refused | UnknownRefError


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
    """Refuse an act the canary has not got, else plan the generation and report; the exit status."""
    if (problem := interim_refusal(args)) is not None:
        console.error(problem)
        return EXIT_MISUSE
    diagnosis = diagnose()
    if diagnosis.vault is None:
        return _report_unconfigured(console, diagnosis)
    return _report(console, args.json, _outcome(diagnosis.vault, args))


def _outcome(vault: ResolvedVault, args: argparse.Namespace) -> _Outcome:
    """Plan the generation inside the one sealed span; a failure in it becomes a closed refusal."""
    try:
        with sealed_channels():
            return _plan(vault, args)
    except (Exception, KeyboardInterrupt) as failure:
        return refusal_for_failure(failure)


def _plan(vault: ResolvedVault, args: argparse.Namespace) -> _Outcome:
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
    except UnknownRefError as unknown:
        return unknown


def _report(console: Console, as_json: bool, outcome: _Outcome) -> int:
    """Print what the plan came to, through the renderer, and map it to an exit status."""
    match outcome:
        case UnknownRefError():
            console.error(f"knotica: {outcome}")
            console.error("To fix: name a commit of the vault with --ref, or leave it out.")
            return EXIT_MISUSE
        case Refused():
            _print(console, render(outcome, as_json))
            return EXIT_MISUSE if outcome.reason in _MISUSE_REASONS else EXIT_ERROR
        case Plan(confirmed_usd=None):
            _print(console, render(outcome.preview, as_json))
            return EXIT_SUCCESS
        case Plan():
            raise NotImplementedError(
                "generating a canary (improve eval --canary --bootstrap --confirm-usd) "
                "is not built yet"
            )
        case _:
            assert_never(outcome)


def _print(console: Console, printed: Printed) -> None:
    if printed.stdout:
        console.data(printed.stdout)
    if printed.stderr:
        console.error(printed.stderr)


def _report_unconfigured(console: Console, diagnosis: ConfigDiagnosis) -> int:
    """Non-READY config states all exit 3; render the state-specific remediation."""
    if diagnosis.state == ConfigState.UNCONFIGURED:
        return unconfigured(console)
    console.error(diagnosis.detail)
    if diagnosis.remediation:
        console.error(f"To fix: {diagnosis.remediation}")
    return EXIT_NOT_CONFIGURED
