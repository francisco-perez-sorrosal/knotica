"""``knotica improve eval --repeats K`` -- the command-line flow of a repeat run.

A repeat run evaluates one topic K times cold, at one commit, to measure how much the
scalar moves between runs that should agree. It bills, so this module is the one place the
command line decides what such a run may do: it refuses a misused flag before anything is
planned, previews the cost when no amount was confirmed, runs only a confirmed plan, and
turns every way the run can end into one output and one exit status.

``improve eval`` calls :func:`run` with the parsed namespace once it sees
:func:`requested`; this module registers no flag of its own. All of the planning and the
running is :mod:`knotica.evals.harness.repeat`; here is only the validation, the
rendering, and the mapping from :data:`~knotica.evals.harness.repeat.RepeatOutcome` to a
status.

Exit statuses (documented interface -- scripts branch on these):

* ``0`` a preview (no ``--confirm-usd``), or a run that kept every repeat it was asked for
  and recorded the measurement.
* ``1`` the run stopped before its last repeat (the confirmed amount, a per-run ceiling or a
  failed request), a ``--confirm-usd`` below the estimated cost, or an operational failure.
* ``2`` misuse -- ``--repeats`` below 2, ``--repeats`` with ``--bootstrap``,
  ``--confirm-usd`` without ``--repeats`` or not a positive amount -- or a model the price
  table does not price. Nothing was billed and nothing was written.
* ``3`` / ``5`` as for a single evaluation: not configured, no golden set.

A preview and a refusal make no request to a model and write nothing.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import assert_never

from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NO_GOLDEN_SET,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    Console,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.vcs import GitError
from knotica.evals.config import HarnessConfig
from knotica.evals.golden import GoldenSetError, GoldenSetMissingError
from knotica.evals.harness import EvalHarnessError
from knotica.evals.harness.repeat import (
    MIN_REPEATS,
    Completed,
    Confirmed,
    Previewed,
    RecordedMeasurement,
    RefusalReason,
    Refused,
    RepeatOutcome,
    RepeatPlan,
    Stopped,
    decide_start,
    plan_repeats,
    run_repeats,
)

__all__ = ["REPEATS_JSON_SCHEMA_VERSION", "requested", "run"]

#: Stable version of the ``--json`` object of a repeat run (consumers branch on this).
REPEATS_JSON_SCHEMA_VERSION = 1

#: Decimals of the amount a preview prints, rounded up so it can be confirmed as printed.
_CONFIRMABLE_DECIMALS = 6

#: A breach or a failed request ends a repeat without a cost figure, so the spend a
#: run that dropped one reports counts the repeats it kept and nothing it dropped.
_SPEND_LEAVES_OUT_DROPPED = (
    "The spend shown counts the repeats that were kept only: a repeat dropped for "
    "breaching a ceiling or failing carries no cost figure, so it is not in it."
)


def requested(args: argparse.Namespace) -> bool:
    """Whether the command line asks for the repeat mode (either of its two flags)."""
    return args.repeats is not None or args.confirm_usd is not None


def run(
    console: Console,
    vault_path: Path,
    args: argparse.Namespace,
    principal: Principal,
    config: HarnessConfig,
) -> int:
    """Refuse a misuse, or plan the run and report how it ended; the exit status.

    ``config`` is the harness config with the command's overrides already applied: it
    prices the plan and holds each repeat to the per-run ceilings the owner sees.
    """
    if (problem := _misuse(args)) is not None:
        console.error(problem)
        return EXIT_MISUSE
    try:
        outcome = _outcome(args, vault_path, principal, config)
    except (KnoticaError, GitError) as failure:
        _emit_failure(console, failure)
        return _failure_status(failure)
    return _report(console, args.json, outcome)


def _misuse(args: argparse.Namespace) -> str | None:
    """What is wrong with the repeat flags, or ``None`` when they are used as intended."""
    repeats, confirm_usd = args.repeats, args.confirm_usd
    if repeats is None:
        return "--confirm-usd needs --repeats: it confirms what a repeat run may spend."
    if repeats < MIN_REPEATS:
        return (
            f"--repeats must be at least {MIN_REPEATS}: one repeat has no spread (got {repeats})."
        )
    if args.bootstrap:
        return "--repeats cannot be combined with --bootstrap: they are different commands."
    if confirm_usd is not None and not (math.isfinite(confirm_usd) and confirm_usd > 0):
        return f"--confirm-usd must be a positive amount in USD (got {confirm_usd})."
    return None


def _outcome(
    args: argparse.Namespace, vault_path: Path, principal: Principal, config: HarnessConfig
) -> RepeatOutcome:
    """Plan the run and carry it as far as the confirmed amount (if any) allows."""
    planned = plan_repeats(
        args.topic, source_root=vault_path, repeats=args.repeats, config=config, ref=args.ref
    )
    if isinstance(planned, Refused):
        return planned
    decision = decide_start(planned, args.confirm_usd)
    if isinstance(decision, Confirmed):
        return run_repeats(decision, source_root=vault_path, config=config, principal=principal)
    return decision


def _report(console: Console, as_json: bool, outcome: RepeatOutcome) -> int:
    """Print how the run ended and return its exit status: the one place that maps them."""
    match outcome:
        case Previewed(plan=plan):
            _emit(console, as_json, _preview_payload(plan), _preview_lines(plan))
            return EXIT_SUCCESS
        case Refused(reason=reason, message=message):
            console.error(message)
            console.error(f"To fix: {_REFUSAL_FIX[reason]}")
            return _refusal_status(reason)
        case Completed(plan=plan, spent_usd=spent_usd, recorded=recorded):
            _emit_run(console, as_json, plan, plan.repeats, spent_usd, None, recorded)
            return EXIT_SUCCESS
        case Stopped(
            plan=plan,
            reason=reason,
            repeats_kept=kept,
            spent_usd=spent_usd,
            recorded=recorded,
            dropped=dropped,
        ):
            _emit_run(console, as_json, plan, kept, spent_usd, reason, recorded, dropped)
            console.error(f"Stopped: {reason}")
            if dropped:
                console.error(_SPEND_LEAVES_OUT_DROPPED)
            return EXIT_ERROR
        case _:
            assert_never(outcome)


_REFUSAL_FIX: dict[RefusalReason, str] = {
    "unpriced-model": (
        "pin a model the price table lists (--judge-snapshot, --worker-snapshot); "
        "a run cannot be estimated without a price."
    ),
    "below-estimate": (
        "run without --confirm-usd to see the preview, then confirm at least its estimated cost."
    ),
}


def _refusal_status(reason: RefusalReason) -> int:
    match reason:
        case "unpriced-model":
            return EXIT_MISUSE
        case "below-estimate":
            return EXIT_ERROR
        case _:
            assert_never(reason)


def _failure_status(failure: KnoticaError | GitError) -> int:
    """The status a failure shares with a single evaluation's (``improve eval`` without ``--repeats``)."""
    if isinstance(failure, GoldenSetMissingError):
        return EXIT_NO_GOLDEN_SET
    if isinstance(failure, GoldenSetError | EvalHarnessError):
        return EXIT_ERROR
    if isinstance(failure, KnoticaError) and failure.code is ErrorCode.NOT_CONFIGURED:
        return EXIT_NOT_CONFIGURED
    return EXIT_ERROR


def _emit_failure(console: Console, failure: KnoticaError | GitError) -> None:
    if isinstance(failure, KnoticaError):
        console.error(failure.message)
        if failure.fix:
            console.error(f"To fix: {failure.fix}")
    else:
        console.error(str(failure))


# --------------------------------------------------------------------------- #
# Rendering -- a table by default, one JSON object with --json.
# --------------------------------------------------------------------------- #


def _emit(console: Console, as_json: bool, payload: dict[str, object], lines: list[str]) -> None:
    if as_json:
        console.data(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for line in lines:
            console.data(line)


def _preview_payload(plan: RepeatPlan) -> dict[str, object]:
    return {
        "schema_version": REPEATS_JSON_SCHEMA_VERSION,
        "preview": True,
        "topic": plan.topic,
        "corpus_ref": plan.corpus_ref,
        "questions": plan.questions,
        "repeats_asked": plan.repeats,
        "judge_snapshot": plan.judge_snapshot,
        "worker_snapshot": plan.worker_snapshot,
        "max_usd": plan.max_usd,
        "max_total_tokens": plan.max_total_tokens,
        "estimated_usd": plan.estimated_usd,
        "estimate_basis": plan.estimate_basis,
    }


def _preview_lines(plan: RepeatPlan) -> list[str]:
    confirmable = _confirmable_usd(plan.estimated_usd)
    return [
        f"knotica eval --repeats    topic: {plan.topic}    (preview)",
        "",
        f"  corpus             {plan.corpus_ref}",
        f"  questions          {plan.questions}",
        f"  repeats asked      {plan.repeats}",
        f"  judge              {plan.judge_snapshot}",
        f"  worker             {plan.worker_snapshot}",
        f"  ceiling per repeat ${plan.max_usd} and {plan.max_total_tokens} tokens",
        f"  estimated cost     ${confirmable}    (basis: {plan.estimate_basis})",
        "",
        "  Preview only: no model was called and nothing was written.",
        f"  To run it, repeat the command with --confirm-usd {confirmable} (or more).",
    ]


def _confirmable_usd(estimated_usd: float) -> str:
    """The estimate rounded up, so that a person typing the printed amount is not refused."""
    scale = 10**_CONFIRMABLE_DECIMALS
    units = math.ceil(estimated_usd * scale)
    while float(f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}") < estimated_usd:
        units += 1
    return f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}"


def _emit_run(
    console: Console,
    as_json: bool,
    plan: RepeatPlan,
    repeats_kept: int,
    spent_usd: float,
    stopped_reason: str | None,
    recorded: RecordedMeasurement | None,
    dropped: bool = False,
) -> None:
    payload: dict[str, object] = {
        "schema_version": REPEATS_JSON_SCHEMA_VERSION,
        "preview": False,
        "topic": plan.topic,
        "corpus_ref": plan.corpus_ref,
        "repeats_asked": plan.repeats,
        "repeats": repeats_kept,
        "stopped_reason": stopped_reason,
        "cost_usd": spent_usd,
        "measurement_id": recorded.measurement_id if recorded else None,
        "record_path": recorded.record_path if recorded else None,
    }
    lines = [
        f"knotica eval --repeats    topic: {plan.topic}",
        "",
        f"  corpus             {plan.corpus_ref}",
        f"  repeats            {repeats_kept} kept of {plan.repeats} asked",
        f"  spent              ${spent_usd:.4f}",
        *_recorded_lines(recorded),
    ]
    if stopped_reason is not None:
        lines += ["", f"  stopped            {stopped_reason}"]
        if dropped:
            lines.append(f"  {_SPEND_LEAVES_OUT_DROPPED}")
    _emit(console, as_json, payload, lines)


def _recorded_lines(recorded: RecordedMeasurement | None) -> list[str]:
    if recorded is None:
        return [f"  recorded           nothing: fewer than {MIN_REPEATS} repeats were kept"]
    return [
        f"  measurement id     {recorded.measurement_id}",
        f"  record path        {recorded.record_path}",
    ]
