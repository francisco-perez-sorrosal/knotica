"""The knotica vault command group: a vault's charter, the catalog and the coverage check.

The charter's two commands print the answer the ``vault`` tool gives, built by the same two
functions: ``--json`` prints that object and the text is read off it. A refusal prints its message
and ``To fix:`` on standard error and no document. Exit ``0`` an answer, ``1`` a refusal, ``2``
misuse, ``3`` no vault configured (or none by that name), ``6`` a principal lacking the class.
"""

from __future__ import annotations

import argparse
import json
import textwrap
from collections.abc import Mapping
from typing import Any

from knotica.cli import common
from knotica.core.errors import ErrorCode, KnoticaError, transport_safe

__all__ = ["add_charter_commands", "approval_lines", "charter_lines", "run_charter"]

_WIDTH = 80
_COMMIT_CHARS = 8
_CHARTER = "charter"
_APPROVE = "approve"
_FIELD_FLAGS = ("kind", "summary", "covers", "leaves_out", "owner_words")
_EXIT_OF_THE_CODE = {
    ErrorCode.NOT_CONFIGURED: common.EXIT_NOT_CONFIGURED,
    ErrorCode.ACCESS_DENIED: common.EXIT_ACCESS_DENIED,
}
_NEWER_NOTE = "written by a newer knotica: an approval is refused until that knotica approves it."


def add_charter_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``charter`` (the read) with its ``approve`` subcommand; returns ``charter``."""
    charter = subparsers.add_parser(
        _CHARTER,
        parents=[common.common_parent()],
        help="print a vault's charter, or draft and approve it (see `charter approve`)",
        description="Print a vault's charter: its kind, summary, covers and the owner's words.",
    )
    _shared_flags(charter, default=None)
    approve = charter.add_subparsers(dest="charter_command", metavar="<subcommand>").add_parser(
        _APPROVE,
        parents=[common.common_parent(nested=True)],
        help="draft a vault's charter, or approve it with --apply (a person's act)",
        description=(
            "Draft a vault's charter: a dry run writes nothing and says what is wrong and what "
            "would change; --apply commits it, and only a person may."
        ),
    )
    _shared_flags(approve, default=argparse.SUPPRESS)
    approve.add_argument("--kind", metavar="TEXT", help="subject, project or personal")
    approve.add_argument("--summary", metavar="TEXT", help="what the vault is for")
    approve.add_argument("--covers", action="append", metavar="TEXT", help="an area; repeat it")
    approve.add_argument("--leaves-out", action="append", metavar="TEXT", help="an area left out")
    approve.add_argument("--owner-words", metavar="TEXT", help="the owner's own sentences")
    approve.add_argument("--apply", action="store_true", help="commit it (default: off, dry run)")
    return charter


def _shared_flags(parser: argparse.ArgumentParser, *, default: Any) -> None:
    """``--vault`` and ``--json``; ``approve`` suppresses their defaults so ``charter``'s stand."""
    parser.add_argument("--vault", metavar="NAME", default=default, help="the vault (required)")
    parser.add_argument(
        "--json",
        action="store_true",
        default=False if default is None else default,
        help="print the tool's answer as one JSON document (default: off)",
    )


def run_charter(args: argparse.Namespace) -> int:
    """Print the charter, or run the approval; the refusal of either is the exit and its words."""
    from knotica.mcp_server.tools_dispatch_vault_catalog import (
        charter_payload,
        charter_read_payload,
    )

    console = common.console_from_args(args)
    approving = getattr(args, "charter_command", None) == _APPROVE
    if not args.vault:
        console.error("knotica vault charter: error: --vault is required")
        return common.EXIT_MISUSE
    try:
        if approving:
            mode = "apply" if args.apply else "dry-run"
            drafted = {f: v for f in _FIELD_FLAGS if (v := getattr(args, f, None)) is not None}
            answer = charter_payload(
                args.vault, mode, drafted or None, common.principal_from_args(args)
            )
        else:
            answer = charter_read_payload(args.vault)
    except KnoticaError as refusal:
        return _refused(console, refusal)
    _print(console, args.json, transport_safe(answer), approving)
    return common.EXIT_SUCCESS


def _refused(console: common.Console, refusal: KnoticaError) -> int:
    console.error(refusal.message)
    if refusal.fix:
        console.error(f"To fix: {refusal.fix}")
    return _EXIT_OF_THE_CODE.get(refusal.code, common.EXIT_ERROR)


def _print(
    console: common.Console, as_json: bool, answer: Mapping[str, Any], approving: bool
) -> None:
    if as_json:
        console.data(json.dumps(answer, indent=2, ensure_ascii=False))
        return
    lines = approval_lines(answer) if approving else charter_lines(answer)
    console.data("\n".join(lines))
    for warning in answer.get("warnings", ()):
        console.warn(f"warning: {warning['message']}")
    if answer.get("state") in ("absent", "unreadable"):
        console.warn(answer["note"])
    elif answer.get("newer"):
        console.warn(_NEWER_NOTE)


def charter_lines(answer: Mapping[str, Any]) -> list[str]:
    """The read's text: one line when there is nothing to read, else the charter in full."""
    match answer["state"]:
        case "absent":
            return [f"{answer['vault']}  no charter"]
        case "unreadable":
            return [f"{answer['vault']}  charter unreadable ({answer['reason']})"]
        case _:
            return _charter_text(answer["vault"], "set", answer)


def _charter_text(vault: str, word: str, fields: Mapping[str, Any]) -> list[str]:
    by = fields["approved_by"]
    return [
        f"{vault}  charter {word}  {fields['kind']}",
        f"approved {fields['approved_at']} by {by['kind']}:{by['id']}",
        *_wrap("summary     ", " " * 12, fields["summary"]),
        *_entries("covers      ", fields["covers"]),
        *_entries("leaves out  ", fields["leaves_out"]),
        "owner's words",
        *(w for line in fields["owner_words"].splitlines() for w in _wrap("  ", "  ", line)),
    ]


def _wrap(first: str, rest: str, text: str) -> list[str]:
    """``text`` wrapped at 80 columns, its first line led by ``first`` and the others by ``rest``."""
    return textwrap.wrap(text, _WIDTH, initial_indent=first, subsequent_indent=rest) or [
        first.rstrip()
    ]


def _entries(label: str, entries: list[str]) -> list[str]:
    if not entries:
        return [f"{label}(none)"]
    margin = " " * len(label)
    return [
        line
        for position, entry in enumerate(entries)
        for line in _wrap(f"{label if position == 0 else margin}- ", f"{margin}  ", entry)
    ]


def approval_lines(answer: Mapping[str, Any]) -> list[str]:
    """The approval's text: the problems and rules, or the draft and its changes, then the outcome."""
    lines: list[str] = []
    problems = answer["problems"]
    if problems:
        lines.append(f"problems ({len(problems)}):")
        for problem in problems:
            text = f"{problem['where']}: {problem['message']} To fix: {problem['fix']}"
            lines.extend(_wrap("- ", "  ", text))
        lines.append("rules:")
        for name, rule in answer["rules"].items():
            lines.extend(_wrap("  ", "    ", f"{name}: {rule}"))
    else:
        lines.extend(_charter_text(answer["vault"], "draft", answer["draft"]))
        lines.append(_changes_line(answer["changes"]))
    lines.append(_outcome(answer))
    return lines


def _changes_line(changes: Mapping[str, Any]) -> str:
    named = f" ({', '.join(changes['fields'])})" if changes["fields"] else ""
    return f"changes: {changes['state']}{named}"


def _outcome(answer: Mapping[str, Any]) -> str:
    if answer["mode"] == "dry-run":
        again = " Run again with --apply to approve." if answer["would_commit"] else ""
        return f"dry run: nothing written.{again}"
    if answer["committed"]:
        return f"approved: committed {answer['commit'][:_COMMIT_CHARS]}."
    return "approved: nothing changed, nothing committed."
