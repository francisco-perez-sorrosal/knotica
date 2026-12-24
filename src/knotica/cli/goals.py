"""``knotica improve goals`` and ``knotica improve goals check``: a topic's goals on the command line.

``goals`` prints what ``improve action=goals goals_action=read`` answers, as a table (or, with
``--json``, as that answer). ``goals check`` is the billed act, the owner's own capped run of the
checks: without ``--confirm-usd`` it previews, which asks no model and writes nothing, and prints
the command that would run it; with an amount at or above the estimate it checks each goal named
(or every failing one) in priority order, one commit apiece, and starts no check that what is left
of the amount does not cover at its estimate. The confirmation is the flag: the amount is what
bounds the bill.

Exit statuses: ``0`` read, previewed, or every requested check ran and was recorded whatever its
verdict; ``1`` a topic the vault does not hold, a goals record that cannot be read, a goal that is
not current, an amount below the estimate, or a run that stopped short; ``2`` misuse, or a query
model the price table does not price (no amount could cap it); ``3`` no vault configured or no
credential; ``6`` the declared principal is not granted the command's class (the edge answers that,
before this module is entered).
"""

from __future__ import annotations

import argparse
import json
import math
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from knotica.cli import common
from knotica.cli import goals_tables as tables
from knotica.core.config import ResolvedVault, diagnose
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.check import Asked, CheckQuote, CheckResult, Failed, quote_check
from knotica.core.goals.check_run import RunOutcome, run_checks
from knotica.core.goals.project import evidence_dict, summary_dict
from knotica.core.goals.record import Evidence
from knotica.core.goals.read import LIMIT_MAX, goals_summary, read_goals, read_goals_files
from knotica.core.models_config import resolve_models_config
from knotica.core.operations.goals_record import Recorded
from knotica.core.page import TopicNotFoundError
from knotica.core.vcs import VaultVcs
from knotica.evals.usd_text import confirmable_usd, money, typed_usd
from knotica.store import LocalFSStore, VaultStore

__all__ = ["configure", "run"]

_GOALS = "goals"
_CHECK = "check"
SCHEMA_VERSION = 1
#: The amount a preview asks to be confirmed: the estimate and a quarter, since a real request
#: can cost more than the figure a quote is made from.
_CONFIRM_MARGIN = 1.25
#: Money is compared to the micro-dollar, the precision a preview prints and a quote is made at.
_MONEY_DECIMALS = 6

_GOALS_DESCRIPTION = """\
Print a topic's goals: its pass rate, its charter and a table of its current goals in priority
order. Read-only: nothing is written and no model is called. With `check`, ask the wiki the
goals' questions and record each verdict: a preview unless --confirm-usd is given."""
_CHECK_DESCRIPTION = """\
Check goals: ask the wiki each goal's question through `query` and record the verdict, one commit
per goal. THIS BILLS. Without --confirm-usd it only previews, asks no model and writes nothing,
and prints the command that would run it. With an amount at or above the estimate it checks the
named goals (--goal, repeatable) or every failing goal (--failing) in priority order, and starts
no request once what it has spent reaches the amount."""
_UNREADABLE_FIX = (
    "It was changed outside knotica. Ask the owner to restore it from the vault's history; until "
    "then goals read as unreadable and cannot be checked or changed."
)
_NOT_RECORDED_WORDS = "the goal was retired, or checked by another call, while this answer was made"


def _clock() -> datetime:
    """The time of a verdict; the one clock this module reads, a seam the tests replace."""
    return datetime.now(UTC)


# --- the parsers -------------------------------------------------------------------------------


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``goals`` (with its ``check`` subcommand); returns ``goals``."""
    goals = subparsers.add_parser(
        _GOALS,
        parents=[common.common_parent()],
        help="print a topic's goals and pass rate, or check them (see `goals check`)",
        description=_GOALS_DESCRIPTION,
    )
    _add_shared_flags(goals)
    goals.add_argument("--failing", action="store_true", help="only the goals that fail now")
    goals.add_argument("--passing", action="store_true", help="only the goals that pass now")
    check = goals.add_subparsers(dest="goals_command", metavar="<subcommand>").add_parser(
        _CHECK,
        parents=[common.common_parent(nested=True)],
        help="check goals against the wiki: a preview unless --confirm-usd (BILLED)",
        description=_CHECK_DESCRIPTION,
    )
    _add_shared_flags(check, default=argparse.SUPPRESS)
    check.add_argument(
        "--goal",
        action="append",
        metavar="ID",
        default=argparse.SUPPRESS,
        help="a goal to check, such as g-001; repeat it to check several",
    )
    check.add_argument(
        "--failing",
        action="store_true",
        default=argparse.SUPPRESS,
        help="check every goal that fails now (exactly one of --goal and --failing)",
    )
    check.add_argument(
        "--confirm-usd",
        type=float,
        metavar="USD",
        help=(
            "the most the run may spend, at least the preview's estimate; a check starts only "
            "while what is left covers its estimate and is then finished, so the bill can pass "
            "the amount by what the last check cost above its estimate (default: none, "
            "preview only)"
        ),
    )
    return goals


def _add_shared_flags(parser: argparse.ArgumentParser, *, default: Any = None) -> None:
    """``--topic``, ``--vault`` and ``--json``; ``check`` suppresses their defaults, as ``hot write`` does."""
    parser.add_argument("--topic", metavar="NAME", default=default, help="the topic (required)")
    parser.add_argument(
        "--vault",
        metavar="NAME",
        default=default,
        help="a configured vault's name (default: the configured default vault)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False if default is None else default,
        help="print one JSON document on standard output (default: off, a table)",
    )


# --- the entry -----------------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    """Refuse a misuse, resolve the vault, then print the goals or plan and carry out a check."""
    console = common.console_from_args(args)
    checking = getattr(args, "goals_command", None) == _CHECK
    problem = _misuse_of(args, checking=checking)
    if problem is not None:
        return _misuse(console, problem, checking=checking)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return common.vault_not_ready(console, diagnosis, named=args.vault is not None)
    store = LocalFSStore(diagnosis.vault.path)
    try:
        if checking:
            return _check(console, args, store, diagnosis.vault)
        return _print_goals(console, args, store)
    except TopicNotFoundError as error:
        console.error(str(error))
        return common.EXIT_ERROR
    except KnoticaError as error:
        return _refused(console, error)


def _misuse_of(args: argparse.Namespace, *, checking: bool) -> str | None:
    """What is wrong with the flags, found before any vault is read."""
    if not args.topic:
        return "--topic is required"
    if not checking:
        return (
            "--failing and --passing cannot be used together"
            if args.failing and args.passing
            else None
        )
    if args.passing:
        return "--passing is a flag of `improve goals`, not of `check`; use --failing or --goal"
    goals = getattr(args, "goal", None)
    if bool(goals) == bool(getattr(args, "failing", False)):
        return "name the goals to check: exactly one of --goal ID (repeatable) and --failing"
    amount = args.confirm_usd
    if amount is not None and not (math.isfinite(amount) and amount > 0):
        return f"--confirm-usd must be a positive amount in US dollars, got {amount}"
    return None


# --- improve goals ---------------------------------------------------------------------------


def _print_goals(console: common.Console, args: argparse.Namespace, store: VaultStore) -> int:
    which = "failing" if args.failing else "passing" if args.passing else "all"
    answer = _read(store, args.topic, which)
    if args.json:
        console.data(_dumps({**answer, **_lane_position()}))
    else:
        for line in tables.goals_lines(answer, common.columns(wide=False)):
            console.data(line)
    if "next" in answer:
        console.info(str(answer["next"]))
    return _unreadable_or_ok(console, answer)


def _read(store: VaultStore, topic: str, which: str) -> dict[str, Any]:
    """The whole list in one call (``goals.read`` at its largest page)."""
    return cast(dict[str, Any], read_goals(store, topic, which=which, limit=LIMIT_MAX, cursor=""))


def _lane_position() -> dict[str, Any]:
    """The ``next_stage`` block the tool adds to a goals answer, so ``--json`` is that answer whole."""
    from knotica.mcp_server.lane_next import next_stage

    block = next_stage("improve", _GOALS)
    return {} if block is None else {"next_stage": block}


def _unreadable_or_ok(console: common.Console, answer: dict[str, Any]) -> int:
    state = answer["goals"]
    if state["state"] != "unreadable":
        return common.EXIT_SUCCESS
    reason = str(state["reason"]).replace("_", " ")
    console.error(f"The goals record of {answer['topic']} cannot be read ({reason}).")
    console.error(f"To fix: {_UNREADABLE_FIX}")
    return common.EXIT_ERROR


# --- improve goals check: the plan ---------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    """The checks a command would make: where, which goals, at what model and what price."""

    vault: ResolvedVault
    named: bool
    topic: str
    quotes: tuple[CheckQuote, ...]
    estimate_usd: float
    failing: bool

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(quote.goal_id for quote in self.quotes)

    def command(self) -> str:
        """The command that confirms this plan, with its vault and the amount to confirm."""
        selection = (
            ["--failing"] if self.failing else [w for gid in self.ids for w in ("--goal", gid)]
        )
        amount = typed_usd(float(confirmable_usd(self.estimate_usd * _CONFIRM_MARGIN)))
        words = ["knotica", "improve", "goals", "check", "--topic", self.topic, *selection]
        return shlex.join([*words, "--vault", self.vault.name, "--confirm-usd", amount])

    def vault_words(self) -> str:
        how = "named by --vault" if self.named else "the configured default"
        return f"{self.vault.name} ({self.vault.path}, {how})"


def _check(
    console: common.Console, args: argparse.Namespace, store: VaultStore, vault: ResolvedVault
) -> int:
    answer = _read(store, args.topic, "all")
    if answer["goals"]["state"] == "unreadable":
        return _unreadable_or_ok(console, answer)
    items: Sequence[dict[str, Any]] = answer["items"]
    ids = _goals_to_check(args, items)
    models = resolve_models_config()
    vcs = VaultVcs(vault.path)
    quotes = tuple(quote_check(store, vcs, args.topic, goal, models=models) for goal in ids)
    prices = [quote.estimated_usd for quote in quotes]
    if not quotes:
        console.info(f"{args.topic} has no failing goal to check.")
        return common.EXIT_SUCCESS
    if any(price is None for price in prices):
        return _unpriced(console, quotes[0].model)
    estimate = round(sum(price for price in prices if price is not None), _MONEY_DECIMALS)
    plan = _Plan(vault, args.vault is not None, args.topic, quotes, estimate, bool(args.failing))
    if args.confirm_usd is None:
        return _preview(console, args, plan, answer["goals"])
    if round(args.confirm_usd, _MONEY_DECIMALS) < estimate:
        return _below_estimate(console, args.confirm_usd, plan)
    return _run(console, args, store, plan)


def _goals_to_check(args: argparse.Namespace, items: Sequence[dict[str, Any]]) -> list[str]:
    """The ids to check, in priority order; a named goal that is not current is kept, to be refused."""
    if args.failing:
        return [item["id"] for item in items if not item["passes"]]
    rank = {item["id"]: place for place, item in enumerate(items)}
    return sorted(dict.fromkeys(args.goal), key=lambda goal: rank.get(goal, -1))


def _unpriced(console: common.Console, model: str) -> int:
    return _misuse(
        console,
        f"the query model {model} is not in the price table, so no amount can cap a check of it; "
        "set [models].query in the configuration to a model the table prices",
        checking=True,
    )


def _preview(
    console: common.Console, args: argparse.Namespace, plan: _Plan, goals: dict[str, Any]
) -> int:
    if args.json:
        console.data(_dumps(_document(plan, goals=goals, confirm_usd=None, outcome=None)))
        return common.EXIT_SUCCESS
    for line in tables.preview_lines(
        vault=plan.vault_words(),
        topic=plan.topic,
        quotes=plan.quotes,
        estimate_usd=plan.estimate_usd,
        command=plan.command(),
    ):
        console.data(line)
    return common.EXIT_SUCCESS


def _below_estimate(console: common.Console, amount: float, plan: _Plan) -> int:
    console.error(
        f"${money(amount)} is below the estimate of ${money(plan.estimate_usd)} for "
        f"{len(plan.quotes)} checks; nothing was asked."
    )
    console.error(f"To fix: confirm the estimate or more. This confirms it: {plan.command()}")
    return common.EXIT_ERROR


# --- improve goals check: a run ------------------------------------------------------------------


def _run(console: common.Console, args: argparse.Namespace, store: VaultStore, plan: _Plan) -> int:
    # Imported here, not at module level: the model client is built only when a run is confirmed,
    # as every billed path does, so a lean start never loads it and a test's fake is never captured.
    from knotica.evals.llm import AnthropicClient

    outcome = run_checks(
        store,
        plan.vault.path,
        plan.topic,
        plan.ids,
        confirm_usd=args.confirm_usd,
        llm_client=AnthropicClient(),
        clock=_clock,
        principal=common.principal_from_args(args),
    )
    goals = summary_dict(goals_summary(read_goals_files(store, plan.topic)))
    if args.json:
        console.data(
            _dumps(_document(plan, goals=goals, confirm_usd=args.confirm_usd, outcome=outcome))
        )
    else:
        _print_run(console, plan, outcome, goals, args.confirm_usd)
    return common.EXIT_ERROR if outcome.stopped else common.EXIT_SUCCESS


def _print_run(
    console: common.Console,
    plan: _Plan,
    outcome: RunOutcome,
    goals: dict[str, Any],
    confirm_usd: float,
) -> None:
    must_cite: dict[str, Sequence[str]] = {quote.goal_id: quote.must_cite for quote in plan.quotes}
    for goal_id, result in zip(plan.ids, outcome.checks, strict=False):
        console.data(_line(goal_id, result, must_cite[goal_id]))
    recorded = _recorded_ids(plan, outcome)
    console.data(
        tables.run_summary(
            checked=len(recorded),
            wanted=len(plan.ids),
            spent_usd=outcome.spent_usd,
            confirm_usd=confirm_usd,
            topic=plan.topic,
            rate=tables.summary_words(goals),
        )
    )
    if outcome.stopped is not None:
        left = ", ".join(goal for goal in plan.ids if goal not in recorded)
        console.error(f"Stopped: {tables.stop_words(outcome.stopped)}. Not checked: {left}.")
        if outcome.stopped == "amount_reached":
            console.error("To fix: run the rest again with a higher --confirm-usd.")


def _recorded_ids(plan: _Plan, outcome: RunOutcome) -> list[str]:
    return [
        goal_id
        for goal_id, result in zip(plan.ids, outcome.checks, strict=False)
        if isinstance(result, Asked) and isinstance(result.result, Recorded)
    ]


def _line(goal_id: str, result: CheckResult, must_cite: Sequence[str]) -> str:
    """The line one goal's check prints: its verdict and why, or why it was not checked."""
    match result:
        case Asked(result=Recorded() as recorded):
            return tables.check_line(
                goal_id, recorded.evidence.verdict, _detail(recorded, must_cite), recorded.commit
            )
        case Asked():
            return f"{goal_id}  not recorded  {_NOT_RECORDED_WORDS}"
        case Failed(error=error, fix=fix):
            return f"{goal_id}  not checked  {error.message} {fix}"


def _detail(recorded: Recorded, must_cite: Sequence[str]) -> str:
    """What the verdict rested on, then what it did to the goal."""
    evidence = recorded.evidence
    if evidence.verdict == "pass":
        parts = [f"cited {', '.join(evidence.matched)}"]
    else:
        parts = ["; ".join(tables.reason_words(r, must_cite) for r in evidence.reasons)]
    if recorded.effect in ("closed", "reopened"):
        parts.append(recorded.effect)
    if recorded.sibling == "answered":
        parts.append("sibling offered")
    elif recorded.sibling == "not_answered":
        parts.append("sibling not answered")
    return "; ".join(parts)


# --- --json -----------------------------------------------------------------------------------------


_EVIDENCE_KEYS = (
    "verdict",
    "reasons",
    "cited",
    "matched",
    "unresolved",
    "model",
    "runner",
    "asked_at_commit",
    "requested_by",
)


def _document(
    plan: _Plan, *, goals: dict[str, Any], confirm_usd: float | None, outcome: RunOutcome | None
) -> dict[str, Any]:
    first = plan.quotes[0]
    return {
        "schema_version": SCHEMA_VERSION,
        "preview": outcome is None,
        "topic": plan.topic,
        "vault": {
            "name": plan.vault.name,
            "path": str(plan.vault.path),
            "chosen_by": "flag" if plan.named else "default",
        },
        "goals_to_check": list(plan.ids),
        "model": first.model,
        "runner": first.runner,
        "queries": sum(quote.queries for quote in plan.quotes),
        "estimated_usd": plan.estimate_usd,
        "confirm_usd": confirm_usd,
        "checks": [] if outcome is None else _entries(plan, outcome),
        "spent_usd": 0.0 if outcome is None else outcome.spent_usd,
        "stopped": None if outcome is None else outcome.stopped,
        "goals": goals,
    }


def _entries(plan: _Plan, outcome: RunOutcome) -> list[dict[str, Any]]:
    return [
        {"goal_id": goal_id, **_entry(result)}
        for goal_id, result in zip(plan.ids, outcome.checks, strict=False)
    ]


def _entry(result: CheckResult) -> dict[str, Any]:
    match result:
        case Asked(result=Recorded() as recorded):
            return {
                **_evidence_fields(recorded.evidence),
                "effect": recorded.effect,
                "sibling_proposed": recorded.sibling_proposed,
                "commit": recorded.commit,
            }
        case Asked(result=not_recorded):
            return {
                **_evidence_fields(not_recorded.evidence),
                "effect": "not_recorded",
                "sibling_proposed": False,
                "commit": None,
            }
        case Failed(error=error, fix=fix):
            return {"effect": "not_checked", "message": error.message, "fix": fix}


def _evidence_fields(evidence: Evidence) -> dict[str, Any]:
    shown = evidence_dict(evidence)
    return {key: shown[key] for key in _EVIDENCE_KEYS}


def _dumps(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2)


# --- shared --------------------------------------------------------------------------------------


def _misuse(console: common.Console, message: str, *, checking: bool) -> int:
    command = "improve goals check" if checking else "improve goals"
    console.error(f"knotica {command}: error: {message}")
    return common.EXIT_MISUSE


def _refused(console: common.Console, error: KnoticaError) -> int:
    console.error(error.message)
    if error.fix:
        console.error(f"To fix: {error.fix}")
    return (
        common.EXIT_NOT_CONFIGURED if error.code is ErrorCode.NOT_CONFIGURED else common.EXIT_ERROR
    )
