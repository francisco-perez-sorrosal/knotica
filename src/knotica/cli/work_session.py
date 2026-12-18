"""``knotica improve session``: a working session's bearings on the command line.

The bare group is ``begin``: it prints a topic's recommendation and eight bearings, reads
nothing but the vault and writes nothing. It prints what ``improve action=session
session_action=begin`` answers for the same topic and caller, because both call the one
assembler in ``core/session``; with ``--json`` that answer is the one document on standard
output, with no ``next_stage`` (a read moves no stage), and without it the text form below.

The text form is 80 columns of states spelled as words. A list line is cut at the column edge
with an ellipsis, never wrapped; the recommendation's question and the hot layer are printed
whole. Entry bodies, the ok checks and full shas are left to ``--json`` and the commands named
beside them. Text a person or an agent wrote reaches the terminal only with its control
characters written out as escapes, and a list line holds it on one line.

Exit statuses: ``0`` answered (a topic with nothing to recommend and failing checks included),
``1`` a topic the vault does not hold, ``2`` misuse (no topic, a malformed principal
declaration), ``3`` no vault configured, ``6`` the declared principal is not granted the read
class (the edge answers that, before this module is entered). A refusal prints its message and
``To fix:`` on standard error and no document, under ``--json`` too.
"""

from __future__ import annotations

import argparse
import json
import shlex
import textwrap
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from knotica.cli import common
from knotica.cli.session_layer import _visible
from knotica.core.config import diagnose
from knotica.core.errors import KnoticaError
from knotica.core.principal import Principal

__all__ = ["configure", "render_bearings", "run"]

_SESSION = "session"
_WIDTH = 80
_LABEL_WIDTH = 11
_CONTINUATION = " " * _LABEL_WIDTH
_WHOM = {"human": "a person", "agent": "an agent", "gate": "the gate", "policy": "a policy"}
_CLEARED_BY_WORDS = {"anyone": "anyone", "human": "person"}
_REASON_WORDS = {"not_utf8": "not UTF-8"}
_NO_GOAL_LIST = "no goal list; approving one is a person's act (/knotica:charter)"
_NO_APPROVED_GOAL = "no approved goal; approving one is a person's act (/knotica:charter)"
_NEVER_CHECKED = "never checked"
_KINDS_OF_WORK = {
    "open_claims": "claimed",
    "awaiting_gate": "at the gate",
    "awaiting_rework": "refused",
}
_ROW_LABELS = {"open_claims": "claimed", "awaiting_gate": "at gate", "awaiting_rework": "refused"}

_DESCRIPTION = """\
Begin a working session: print the topic's bearings and the one recommended work item.
Read-only, no model, nothing billed.

EXAMPLES
  knotica improve session --topic build-journal
  knotica improve session --topic build-journal --json"""


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``session``, the bare group that is ``begin``; returns it."""
    session = subparsers.add_parser(
        _SESSION,
        parents=[common.common_parent()],
        help="begin a working session: the topic's bearings and one recommended work item",
        description=_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    session.add_argument("--topic", metavar="NAME", default=None, help="the topic (required)")
    session.add_argument(
        "--vault",
        metavar="NAME",
        default=None,
        help="a configured vault's name (default: the configured default vault)",
    )
    session.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="print one JSON document on standard output (default: off, the text)",
    )
    return session


def run(args: argparse.Namespace) -> int:
    """Refuse a misuse, resolve the vault, then print the bearings."""
    console = common.console_from_args(args)
    if not args.topic:
        console.error("knotica improve: error: --topic is required")
        return common.EXIT_MISUSE
    principal = common.principal_from_args(args)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return common.vault_not_ready(console, diagnosis, named=args.vault is not None)
    try:
        answer = _read_bearings(diagnosis.vault.path, args.topic, principal)
    except KnoticaError as error:
        console.error(error.message)
        if error.fix:
            console.error(f"To fix: {error.fix}")
        return common.EXIT_ERROR
    if args.json:
        console.data(json.dumps(answer, ensure_ascii=False, indent=2))
        return common.EXIT_SUCCESS
    console.data(render_bearings(answer, principal, args.vault or ""))
    console.info(f"entry bodies: knotica improve progress --topic {shlex.quote(answer['topic'])}")
    return common.EXIT_SUCCESS


def _read_bearings(vault_path: Path, topic: str, principal: Principal) -> dict[str, Any]:
    """The assembler's answer; imported here so a command that never begins a session loads none of it."""
    from knotica.core.session import bearings
    from knotica.core.vcs import VaultVcs
    from knotica.store import LocalFSStore

    return bearings.assemble(LocalFSStore(vault_path), VaultVcs(vault_path), topic, principal)


# ---------------------------------------------------------------------------
# The text form
# ---------------------------------------------------------------------------


def render_bearings(answer: Mapping[str, Any], principal: Principal, vault: str) -> str:
    """The text form of ``begin``'s answer, a pure function of the answer and who asked.

    ``vault`` is the name the person passed with ``--vault`` (empty for the default vault); the
    commands the text suggests carry it so they act where the bearings were read.
    """
    topic = answer["topic"]
    bearings = answer["bearings"]
    title = f"{topic}: bearings for {_WHOM[principal.kind]} ({principal.id})"
    sections = [
        _row(title),
        *_next_lines(answer, vault),
        "",
        *_flight_lines(bearings["work_in_flight"]),
        *_health_lines(bearings["health"]),
        *_goals_lines(bearings["goals"]),
        *_gaps_lines(bearings["gaps"]),
        *_hot_lines(bearings["hot"]),
        *_journal_lines(bearings["progress"]),
        *_commit_lines(bearings["commits"], topic),
        *_budget_lines(bearings["budget"]),
    ]
    return "\n".join(sections)


def _next_lines(answer: Mapping[str, Any], vault: str) -> list[str]:
    """The recommendation, then the exact command that acts on it."""
    recommendation = answer["recommendation"]
    kind = recommendation["kind"]
    topic = answer["topic"]
    item = recommendation.get("work_item", "")
    label = {
        "open_claim": f"open claim {item}",
        "check": f"check {recommendation.get('check', '')}",
        "goal": f"goal {item}",
        "gap": f"gap {item}",
        "nothing": "nothing",
    }[kind]
    lines = ["", *_wrapped(f"Next ({label}): {recommendation['why']}", "", "  ")]
    if kind in ("goal", "gap"):
        lines += _wrapped(recommendation["question"], "  ", "  ")
        if recommendation.get("must_cite"):
            lines.append(_row(f"  must cite: {', '.join(recommendation['must_cite'])}"))
        lines += _claim_command(topic, item, vault)
    elif kind == "open_claim":
        lines += _wrapped(
            f"Write on candidate {recommendation['candidate']}, or end it:", "  ", "  "
        )
        lines.append(f"    {_command('end', topic, item, vault)} ...")
    elif kind == "check":
        lines += _wrapped(f"fix: {_fix_of(answer, recommendation['check'])}", "  ", "    ")
    return lines


def _claim_command(topic: str, item: str, vault: str) -> list[str]:
    head = _command("claim", topic, None, vault)
    return [f"  To claim it: {head} \\", f"    --work-item {shlex.quote(item)} --apply"]


def _command(act: str, topic: str, item: str | None, vault: str) -> str:
    words = ["knotica improve session", act, "--topic", shlex.quote(topic)]
    if vault:
        words += ["--vault", shlex.quote(vault)]
    if item is not None:
        words += ["--work-item", shlex.quote(item)]
    return " ".join(words)


def _fix_of(answer: Mapping[str, Any], check: str) -> str:
    checks = answer["bearings"]["health"].get("checks", ())
    return next((c["fix"] for c in checks if c["check"] == check and "fix" in c), "")


def _flight_lines(flight: Mapping[str, Any]) -> list[str]:
    if flight["state"] == "unreadable":
        return [_unreadable("In flight", flight)]
    totals = {kind: flight[kind]["total_count"] for kind in _KINDS_OF_WORK}
    headline = (
        f"{totals['open_claims']} claimed, {totals['awaiting_gate']} at the gate, "
        f"{totals['awaiting_rework']} refused"
    )
    lines = [_section("In flight", headline)]
    for kind, words in _KINDS_OF_WORK.items():
        listed = flight[kind]
        lines += [line for item in listed["items"] for line in _flight_item(kind, item)]
        left = listed["total_count"] - len(listed["items"])
        if left:
            lines.append(f"  {left} more {words} not shown")
    return lines


def _flight_item(kind: str, item: Mapping[str, Any]) -> list[str]:
    head = f"  {_ROW_LABELS[kind]:<7}  {item['work_item']}  "
    if kind == "open_claims":
        return [
            _row(head + _claim_facts(item)),
            _row(f"{_CONTINUATION}candidate {item['candidate']}"),
        ]
    note = "  (evaluation failed)" if item.get("reason") == "evaluation_failed" else ""
    return [_row(f"{head}last {_when(item['last_commit_at'])}{note}  {item['branch']}")]


def _claim_facts(claim: Mapping[str, Any]) -> str:
    commits = claim["commits"]
    if not commits:
        return "no commit yet"
    holder = claim["holder"]
    who = "" if holder is None else f", {holder['kind']}:{holder['id']}"
    return (
        f"{commits} commit{'s' if commits > 1 else ''}{who}, last {_when(claim['last_commit_at'])}"
    )


def _health_lines(health: Mapping[str, Any]) -> list[str]:
    if health["state"] == "unreadable":
        return [_unreadable("Health", health)]
    checks = health["checks"]
    failing = [check for check in checks if check["state"] == "failing"]
    lines = [_section("Health", f"{len(failing)} of {len(checks)} failing")]
    width = max((len(check["check"]) for check in failing), default=0)
    for check in failing:
        who = _CLEARED_BY_WORDS[check["cleared_by"]]
        lines.append(_row(f"  {check['check']:<{width}}  {who}  {check['message']}"))
        lines.append(_row(f"    fix: {check['fix']}"))
    return [*lines, f"  {len(checks) - len(failing)} ok"]


def _goals_lines(goals: Mapping[str, Any]) -> list[str]:
    match goals["state"]:
        case "absent":
            return [_section("Goals", _NO_GOAL_LIST)]
        case "none_approved":
            return [_section("Goals", _NO_APPROVED_GOAL)]
        case "unreadable":
            return [_unreadable("Goals", goals)]
    shown = " (first {})".format(len(goals["items"])) if goals["has_more"] else ""
    lines = [
        _section(
            "Goals",
            f"{goals['passing']} of {goals['total']} passing, {goals['failing']} failing{shown}",
        )
    ]
    checks = [_last_check(item) for item in goals["items"]]
    id_width = max((len(item["id"]) for item in goals["items"]), default=0)
    check_width = max((len(words) for words in checks), default=0)
    for item, words in zip(goals["items"], checks, strict=True):
        prefix = f"{item['rank']:>4}  {item['id']:<{id_width}}  {words:<{check_width}}  "
        lines.append(_row(prefix + item["question"]))
    return lines


def _last_check(goal: Mapping[str, Any]) -> str:
    last = goal["last_check"]
    return _NEVER_CHECKED if last is None else f"{last['verdict']}, {_when(last['at'])}"


def _gaps_lines(gaps: Mapping[str, Any]) -> list[str]:
    match gaps["state"]:
        case "unreadable":
            return [_unreadable("Gaps", gaps)]
        case "absent":
            return [_section("Gaps", "absent")]
    headline = (
        f"{gaps['open_total']} open: {gaps['measured']} measured, {gaps['reported']} reported, "
        f"{gaps['retracted']} retracted; {gaps['answered_in_vault']} answered in vault"
    )
    origin_width = max((len(item["origin"]) for item in gaps["items"]), default=0)
    return [
        _section("Gaps", headline),
        *(
            _row(
                f"  {item['gap_id']}  {item['origin']:<{origin_width}}  "
                f"{item['detected_at'][:10]}  {item['question']}"
            )
            for item in gaps["items"]
        ),
    ]


def _hot_lines(hot: Mapping[str, Any]) -> list[str]:
    match hot["state"]:
        case "absent":
            return [_section("Hot layer", "absent")]
        case "unreadable":
            return [_unreadable("Hot layer", hot)]
    headline = f"{hot['bytes']:,} of {hot['limit_bytes']:,} bytes"
    if hot["over_limit"]:
        headline += "; over the cap, shown cut at it"
    elif hot["over_soft_limit"]:
        headline += f"; past {hot['soft_limit_bytes']:,}, near the cap"
    stamp = hot["written"]
    if stamp is not None:
        who = stamp["principal"]
        headline += f", written {_when(stamp['at'])} by {who['kind']}:{who['id']}"
    text = _visible(hot["hot_text"]).rstrip("\n")
    return [_section("Hot layer", headline), *(f"  {line}" for line in text.splitlines())]


def _journal_lines(journal: Mapping[str, Any]) -> list[str]:
    match journal["state"]:
        case "absent":
            return [_section("Journal", "absent")]
        case "unreadable":
            return [_unreadable("Journal", journal)]
    entries = journal["entries"]
    headline = (
        f"{len(entries)} newest of {journal['total_count']} entries" if entries else "no entries"
    )
    return [
        _section("Journal", headline),
        *(_row(_entry_line(entry)) for entry in entries),
    ]


def _entry_line(entry: Mapping[str, Any]) -> str:
    who = entry["principal"]
    item = f"   [{entry['work_item']}]" if entry["work_item"] else ""
    return f"  {_when(entry['at'])}  {who['kind']}:{who['id']}  {entry['title']}{item}"


def _commit_lines(commits: Mapping[str, Any], topic: str) -> list[str]:
    if commits["state"] == "unreadable":
        return [_unreadable("Commits", commits)]
    more = "; older ones are not shown" if commits["has_more"] else ""
    return [
        _section("Commits", f"{len(commits['items'])} newest that touch {topic}{more}"),
        *(_row(_commit_line(commit)) for commit in commits["items"]),
    ]


def _commit_line(commit: Mapping[str, Any]) -> str:
    who = commit["principal"]
    by = "" if who is None else f"  {who['kind']}:{who['id']}"
    return f"  {commit['commit'][:7]}  {_when(commit['at'])}{by}  {commit['subject']}"


def _budget_lines(budget: Mapping[str, Any]) -> list[str]:
    ceiling = budget["ceilings"][0]
    text = (
        f"not tracked; one evaluation run may spend at most {ceiling['max_tokens']:,} tokens "
        f"or ${ceiling['max_usd']:.2f}"
    )
    return _wrapped(f"{'Budget':<{_LABEL_WIDTH}}{text}", "", _CONTINUATION)


# ---------------------------------------------------------------------------
# Shared pieces of a line
# ---------------------------------------------------------------------------


def _section(label: str, headline: str) -> str:
    return _row(f"{label:<{_LABEL_WIDTH}}{headline}")


def _unreadable(label: str, bearing: Mapping[str, Any]) -> str:
    reason = bearing["reason"]
    return _section(label, f"unreadable ({_REASON_WORDS.get(reason, reason)})")


def _row(text: str) -> str:
    """``text`` on one line, its control characters escaped, cut at the column edge with an ellipsis."""
    return common.truncate(_visible(_one_line(text)), _WIDTH)


def _wrapped(text: str, first: str, rest: str) -> list[str]:
    """``text`` whole, wrapped to the column edge, its control characters escaped."""
    return textwrap.wrap(
        _visible(_one_line(text)),
        width=_WIDTH,
        initial_indent=first,
        subsequent_indent=rest,
        break_long_words=False,
        break_on_hyphens=False,
    )


def _one_line(text: str) -> str:
    """``text`` with each line break and tab a single space, so one answer is one row and a column holds."""
    return "".join(" " if char.isspace() else char for char in text)


def _when(stamp: str) -> str:
    """An answer's ISO time as the text form shows it: ``2026-12-16 22:41Z``."""
    return datetime.fromisoformat(stamp).astimezone(UTC).strftime("%Y-%m-%d %H:%MZ")
