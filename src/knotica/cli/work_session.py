"""``knotica improve session``: a working session's three acts on the command line.

The bare group is ``begin``: it prints a topic's recommendation and eight bearings, reads
nothing but the vault and writes nothing. ``claim`` takes a work item as a branch with its own
copy of the vault, and ``end`` appends the session's one journal entry and publishes the claim
or keeps it open; both preview what they would do and write only with ``--apply``. Each prints
what ``improve action=session session_action=<act>`` answers for the same topic and caller,
because both call the one function in ``core/session``; with ``--json`` that answer is the one
document on standard output (with the lane's ``next_stage`` for ``claim`` and ``end``, none for
``begin``, which advances no stage), and without it the text forms below.

The text form of ``begin`` is 80 columns of states spelled as words. A list line is cut at the
column edge with an ellipsis, never wrapped; the recommendation's question and the hot layer are
printed whole. Under refused work stand why it was refused, its verdict's id and each failed
floor with the findings the answer holds; under work at the gate, its verdict's outcome and id.
Entry bodies, the ok checks and full shas are left to ``--json`` and the commands named beside
them. Text a person or an agent wrote reaches the terminal only with its control characters
written out as escapes, and a list line holds it on one line. ``end``'s time is the command
line's own clock (``session_layer._clock``), read when the command runs.

Exit statuses: ``0`` answered, previewed or done (a topic with nothing to recommend, failing
checks and an ``end`` preview that lists the conditions of an unclean exit included), ``1`` a
refusal from the vault (an unknown topic, a held item, an unclean exit, an outcome the claim does
not allow), ``2`` misuse (no topic, a missing argument, an outcome that is neither ``publish`` nor
``keep_open``, a malformed principal declaration), ``3`` no vault configured, ``6`` the declared
principal is not granted the act's class (the edge answers that, before this module is entered).
A refusal prints its message and ``To fix:`` on standard error and no document, under ``--json``
too; a note (a published work awaiting the gate, a file no merge may bring in) goes to standard
error and never to the document's stream.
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

from knotica.cli import common, session_layer
from knotica.core.config import diagnose
from knotica.core.errors import KnoticaError
from knotica.core.principal import Principal
from knotica.core.session.work_item import Outcome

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

_BEGIN = "begin"
_CLAIM = "claim"
_END = "end"

_DESCRIPTION = """\
Begin a working session: print the topic's bearings and the one recommended work item.
Read-only, no model, nothing billed. `claim` takes a work item as a branch to write on;
`end` appends the session's journal entry and publishes or keeps the claim.

EXAMPLES
  knotica improve session --topic build-journal
  knotica improve session claim --topic build-journal --work-item g-002 --apply
  knotica improve session end --topic build-journal --work-item g-002 \\
      --claim-outcome publish --entry-title "..." --entry-body "..." """
_CLAIM_DESCRIPTION = """\
Claim a work item: make its branch, with a copy of the vault of its own to write on, and print
the branch's name (the candidate that write_page takes). Without --apply nothing is written.
No model is asked and nothing is billed.

EXAMPLES
  knotica improve session claim --topic build-journal --work-item g-002
  knotica improve session claim --topic build-journal --work-item g-002 --apply"""
_END_DESCRIPTION = """\
End the session: append one journal entry in one commit and, when --work-item has an open
claim, publish it to the gate or keep it open as --claim-outcome says. Without --apply
nothing is written, and the conditions that would refuse the end are listed.

EXAMPLES
  knotica improve session end --topic build-journal --entry-title "..." --entry-body "..."
  knotica improve session end --topic build-journal --work-item g-002 \\
      --claim-outcome publish --entry-title "..." --entry-body "..." --apply"""


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``session`` (the bare group is ``begin``) with ``claim`` and ``end``; returns it."""
    session = subparsers.add_parser(
        _SESSION,
        parents=[common.common_parent()],
        help="work a topic in a session: begin, claim a work item, end",
        description=_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_shared_flags(session)
    acts = session.add_subparsers(dest="session_command", metavar="{claim,end}")
    _configure_claim(acts)
    _configure_end(acts)
    return session


def _configure_claim(acts: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    claim = acts.add_parser(
        _CLAIM,
        parents=[common.common_parent(nested=True)],
        help="take a work item as a branch to write on (a preview unless --apply)",
        description=_CLAIM_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_shared_flags(claim, default=argparse.SUPPRESS)
    claim.add_argument(
        "--work-item",
        metavar="NAME",
        required=True,
        help="the item to claim: a goal's or gap's id, or a name of up to 64 letters, digits "
        "and . _ / -",
    )
    _add_apply(claim, "make the claim and its copy")


def _configure_end(acts: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    end = acts.add_parser(
        _END,
        parents=[common.common_parent(nested=True)],
        help="end the session: one journal entry, and the claim published or kept open",
        description=_END_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_shared_flags(end, default=argparse.SUPPRESS)
    end.add_argument(
        "--entry-title",
        metavar="TEXT",
        required=True,
        help="one line naming what this session did",
    )
    end.add_argument(
        "--entry-body", metavar="TEXT", required=True, help="what happened, in the entry's body"
    )
    end.add_argument(
        "--work-item",
        metavar="NAME",
        default="",
        help="the item the session worked on; its open claim is ended too (default: none)",
    )
    end.add_argument(
        "--claim-outcome",
        choices=[outcome.value for outcome in Outcome],
        default=None,
        help="what to do with --work-item's open claim: publish hands its commits to the gate "
        "(a claim with none is removed), keep_open leaves it for a later session (default: none; "
        "required when the item has an open claim)",
    )
    _add_apply(end, "append the entry and end the claim")


def _add_apply(parser: argparse.ArgumentParser, what: str) -> None:
    parser.add_argument(
        "--apply",
        action="store_true",
        help=f"{what} (default: off, a preview that writes nothing)",
    )


def _add_shared_flags(parser: argparse.ArgumentParser, *, default: Any = None) -> None:
    """``--topic``, ``--vault`` and ``--json``; a nested act suppresses their defaults so a flag typed before it survives."""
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
        help="print one JSON document on standard output (default: off, the text)",
    )


def run(args: argparse.Namespace) -> int:
    """Refuse a misuse, resolve the vault, then do the act the command names."""
    console = common.console_from_args(args)
    if not args.topic:
        console.error("knotica improve: error: --topic is required")
        return common.EXIT_MISUSE
    principal = common.principal_from_args(args)
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return common.vault_not_ready(console, diagnosis, named=args.vault is not None)
    act = _ACTS[getattr(args, "session_command", None) or _BEGIN]
    try:
        return act(console, args, diagnosis.vault.path, principal)
    except KnoticaError as error:
        console.error(error.message)
        if error.fix:
            console.error(f"To fix: {error.fix}")
        return common.EXIT_ERROR


# ---------------------------------------------------------------------------
# The three acts
# ---------------------------------------------------------------------------


def _begin(console: common.Console, args: argparse.Namespace, path: Path, who: Principal) -> int:
    answer = _read_bearings(path, args.topic, who)
    if args.json:
        # A read moves no stage: the lane attaches no next_stage to begin, so none is added here.
        console.data(json.dumps(answer, ensure_ascii=False, indent=2))
        return common.EXIT_SUCCESS
    console.data(render_bearings(answer, who, args.vault or ""))
    console.info(f"entry bodies: knotica improve progress --topic {shlex.quote(answer['topic'])}")
    return common.EXIT_SUCCESS


def _claim(console: common.Console, args: argparse.Namespace, path: Path, _who: Principal) -> int:
    """The core claim makes no commit, so it takes no principal: who asked is not read."""
    from knotica.core.session.claim import claim
    from knotica.core.vcs import VaultVcs
    from knotica.store import LocalFSStore

    answer = claim(LocalFSStore(path), path, args.topic, args.work_item, mode=_mode(args))
    _say_notes(console, answer["notes"])
    if args.json:
        console.data(session_layer.document(answer, _SESSION))
    else:
        console.data(_claim_text(answer, VaultVcs(path).default_branch(), args.vault or ""))
    return common.EXIT_SUCCESS


def _end(console: common.Console, args: argparse.Namespace, path: Path, who: Principal) -> int:
    from knotica.core.session.end import end
    from knotica.core.vcs import VaultVcs
    from knotica.store import LocalFSStore

    answer = end(
        LocalFSStore(path),
        path,
        args.topic,
        args.entry_title,
        args.entry_body,
        args.work_item,
        Outcome(args.claim_outcome) if args.claim_outcome else None,
        mode=_mode(args),
        # Read at the call, so the one clock this layer's commands read stays one seam.
        clock=session_layer._clock,  # noqa: SLF001
        principal=who,
    )
    for warning in answer.get("warnings", ()):
        console.warn(warning["message"])
    _say_notes(console, answer["notes"])
    if args.json:
        console.data(session_layer.document(answer, _SESSION))
    else:
        console.data(_end_text(answer, VaultVcs(path).default_branch()))
    return common.EXIT_SUCCESS


_ACTS = {_BEGIN: _begin, _CLAIM: _claim, _END: _end}


def _mode(args: argparse.Namespace) -> str:
    return "apply" if args.apply else "dry-run"


def _read_bearings(vault_path: Path, topic: str, principal: Principal) -> dict[str, Any]:
    """The assembler's answer; imported here so a command that never begins a session loads none of it."""
    from knotica.core.session import bearings
    from knotica.core.vcs import VaultVcs
    from knotica.store import LocalFSStore

    return bearings.assemble(LocalFSStore(vault_path), VaultVcs(vault_path), topic, principal)


def _say_notes(console: common.Console, notes: list[Mapping[str, Any]]) -> None:
    """Each note on standard error, with the way out when it has one; never in the document's stream."""
    for note in notes:
        console.warn(session_layer.visible(f"note: {note['message']}"))
        if note.get("fix"):
            console.warn(session_layer.visible(f"  fix: {note['fix']}"))


# ---------------------------------------------------------------------------
# The text of claim and end
# ---------------------------------------------------------------------------


def _claim_text(answer: Mapping[str, Any], default_branch: str, vault: str) -> str:
    topic, item, candidate = answer["topic"], answer["work_item"], answer["candidate"]
    origin = (
        f"refused work {answer['restored_from']}" if answer["restored_from"] else default_branch
    )
    where = f"candidate {candidate}, from {origin} at {answer['base_commit'][:7]}."
    if answer["mode"] == "dry-run":
        return "\n".join(
            [
                *_wrapped(f"Would claim {item} on {topic}: {where}", "", "  "),
                "Nothing written; add --apply to claim it.",
            ]
        )
    return "\n".join(
        [
            *_wrapped(f"Claimed {item} on {topic}: {where}", "", "  "),
            *_wrapped(
                f"Write pages on it with write_page candidate={candidate}; end the session with",
                "",
                "  ",
            ),
            f"  {_command('end', topic, item, vault)} ...",
        ]
    )


def _end_text(answer: Mapping[str, Any], default_branch: str) -> str:
    previewing = answer["mode"] == "dry-run"
    entry = answer["entry"]
    lines = _unclean_lines(answer["unclean"])
    if previewing:
        lines += _wrapped(
            f"Would append entry {entry['id']} and commit it on {default_branch}.", "", "  "
        )
    else:
        lines += _wrapped(
            f"Ended the session on {answer['topic']}: entry {entry['id']}, "
            f"commit {answer['commit'][:7]} on {default_branch}.",
            "",
            "  ",
        )
    lines += _claim_lines(answer["claim"], previewing)
    if previewing:
        lines += [session_layer.entry_block(entry), "Nothing written."]
    return "\n".join(lines)


def _unclean_lines(unclean: list[Mapping[str, Any]]) -> list[str]:
    """The conditions that would refuse an apply, first, each with its way out."""
    if not unclean:
        return []
    many = len(unclean) > 1
    lines = [
        f"--apply would refuse: {len(unclean)} condition{'s' if many else ''} of an unclean "
        f"exit {'hold' if many else 'holds'}."
    ]
    for found in unclean:
        name = found["condition"]
        lines += _wrapped(f"{name}  {found['message']}", "  ", " " * (len(name) + 4))
        lines += _wrapped(f"fix: {found['fix']}", "    ", "      ")
    return lines


def _claim_lines(claim: Mapping[str, Any], previewing: bool) -> list[str]:
    """What became of the claim (or would), in one sentence; nothing when the end named none."""
    if claim["result"] == "none":
        return []
    item, count = claim["work_item"], _commits(claim["commits"])
    match claim["result"]:
        case "published":
            verb = "Would publish" if previewing else "Published"
            held = f"{item}'s claim ({count})" if previewing else f"{item} ({count})"
            sentence = (
                f"{verb} {held} as {claim['published_branch']}; the gate judges it at its next run."
            )
        case "removed":
            sentence = (
                f"Would remove {item}'s claim; it holds no commit."
                if previewing
                else f"Removed {item}'s claim; it held no commit."
            )
        case _:
            sentence = (
                f"{'Would keep' if previewing else 'Kept'} {item}'s claim open on "
                f"{claim['candidate']} ({count}); the next begin recommends it first."
            )
    return _wrapped(sentence, "", "  ")


def _commits(count: int) -> str:
    return f"{count} commit{'' if count == 1 else 's'}"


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
    row = _row(f"{head}last {_when(item['last_commit_at'])}{note}  {item['branch']}")
    return [row, *_floors_lines(kind, item)]


def _floors_lines(kind: str, item: Mapping[str, Any]) -> list[str]:
    """What the floors said of a published or refused item, under its row; nothing unjudged."""
    verdict = item.get("floors_verdict")
    if verdict is None:
        return []
    if kind == "awaiting_gate":
        return [_row(f"{_CONTINUATION}floors {_words(verdict['outcome'])}  {verdict['id']}")]
    lines = [
        _row(f"{_CONTINUATION}reason: {_words(item['refusal_reason'])}"),
        _row(f"{_CONTINUATION}verdict {verdict['id']}"),
    ]
    for failure in verdict["failures"]:
        lines += _failure_lines(failure)
    return lines


def _failure_lines(failure: Mapping[str, Any]) -> list[str]:
    total, findings = failure["total_count"], failure["findings"]
    cut = f", first {len(findings)} shown" if total > len(findings) else ""
    count = f"{total} finding{'s' if total != 1 else ''}{cut}"
    lines = [_row(f"{_CONTINUATION}{_words(failure['floor'])}: {count}")]
    for finding in findings:
        lines.append(_row(f"{_CONTINUATION}  {finding['page'] or '(no single page)'}"))
        lines.append(_row(f"{_CONTINUATION}    {finding['about']}"))
        lines.append(_row(f"{_CONTINUATION}    {finding['reason']}"))
    return lines


def _words(value: str) -> str:
    """A value of a closed set as a person reads it."""
    return value.replace("_", " ")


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
    text = session_layer.visible(hot["hot_text"]).rstrip("\n")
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
    return common.truncate(session_layer.visible(_one_line(text)), _WIDTH)


def _wrapped(text: str, first: str, rest: str) -> list[str]:
    """``text`` whole, wrapped to the column edge, its control characters escaped."""
    return textwrap.wrap(
        session_layer.visible(_one_line(text)),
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
