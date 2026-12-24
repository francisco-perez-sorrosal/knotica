"""The knotica vault command group: a vault's charter, the catalog and the coverage check.

Each command prints the answer the ``vault`` tool gives, built by the same functions: ``--json``
prints that object and the text is read off it. A refusal prints its message and ``To fix:`` on
standard error and no document. Exit ``0`` an answer, ``1`` a refusal, ``2`` misuse or a question
that cannot be asked, ``3`` no vault configured (or none by that name), ``6`` a principal lacking
the class. ``catalog`` with no catalog registered offers to create one: it asks at a terminal as
``knotica init`` asks, creates with ``--yes``, and otherwise prints the offer and exits ``2``.
``coverage`` answers, whatever the verdict (or no catalog), with exit ``0``. The bare group prints
its five commands and writes nothing.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import textwrap
from collections.abc import Mapping
from typing import Any

from knotica.cli import common
from knotica.core.errors import ErrorCode, KnoticaError, transport_safe
from knotica.core.principal import Principal

__all__ = [
    "add_catalog_command",
    "add_charter_commands",
    "add_coverage_command",
    "approval_lines",
    "catalog_lines",
    "charter_lines",
    "configure",
    "coverage_lines",
    "run",
    "run_catalog",
    "run_charter",
    "run_coverage",
]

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
_CATALOG = "catalog"
_CREATE = "create"
_NAME_COLUMN = 18
_CHARTER_COLUMN = 14
_REPOSITORY_COLUMN = 38
_COLUMN_GAP = 2
_CHARTER_WORDS = {"absent": "no charter", "unreadable": "unreadable"}
_CHANGES = (("added", "would add"), ("changed", "would change"), ("removed", "would remove"))
_YES = ("y", "yes")
_CREATING = "knotica vault catalog create --name {name} --path {path}"
_NO_NAME_OR_FOLDER = (
    "knotica vault catalog: error: the build takes no --name and no --path; it builds the"
    " registered catalog. To create one: knotica vault catalog create --name NAME --path PATH."
)
_CANNOT_ASK = (
    "knotica vault catalog asks a person before it creates the catalog, and cannot ask here:"
    " nothing was written."
)
_NOTHING_CREATED = "The catalog was not created; nothing was written."
_COVERAGE = "coverage"
_BUILD_COMMAND = "knotica vault catalog --apply"
_ENTRY_PREFIX = "  {level:<6} {score:7.4f}  share {share:.4f}  "
_NOT_CONFIGURED_MARK = " (not configured)"
_NOT_READ_MARK = " (not read: {reason})"
_REPORT_TITLE = "ready gap report (filed only on a person's go-ahead, with gap_report):"
_REPORT_LABEL_COLUMN = 10
_NOT_BUILT = "none is built on this machine."
# The check's next act for a vault it names without saying it covers the question.
_SEARCH_FIRST = "search_first"
_COMMAND_COLUMN = 38
_GROUP_COMMANDS = (
    ("charter --vault NAME", "print a vault's charter"),
    ("charter approve --vault NAME", "draft a charter; --apply approves it"),
    ("catalog", "build the catalog; --apply commits it"),
    ("catalog create --name NAME --path PATH", "create the catalog"),
    ("coverage QUESTION", "which vault covers a question"),
)


def add_charter_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser], *, nested: bool = False
) -> argparse.ArgumentParser:
    """Register ``charter`` (the read) with its ``approve`` subcommand; returns ``charter``.

    ``nested`` is true under the ``vault`` group, so a flag typed before the command is kept.
    """
    charter = subparsers.add_parser(
        _CHARTER,
        parents=[common.common_parent(nested=nested)],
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
        _print_json(console, answer)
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


def _wrap(first: str, rest: str, text: str, *, whole_names: bool = False) -> list[str]:
    """``text`` wrapped at 80 columns, its first line led by ``first`` and the others by ``rest``.

    With ``whole_names`` a line breaks between words alone, so a name a reader copies is never
    split at its hyphen."""
    return textwrap.wrap(
        text,
        _WIDTH,
        initial_indent=first,
        subsequent_indent=rest,
        break_on_hyphens=not whole_names,
    ) or [first.rstrip()]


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


def add_catalog_command(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser], *, nested: bool = False
) -> argparse.ArgumentParser:
    """Register ``catalog``: the build, or the offer to create the catalog when none is registered."""
    catalog = subparsers.add_parser(
        _CATALOG,
        parents=[common.common_parent(nested=nested)],
        help="build the catalog of the configured vaults, or offer to create it",
        description=(
            "Build the catalog: a dry run writes nothing and says what would change; --apply "
            "commits it. With no catalog registered it offers to create one, asking at a terminal."
        ),
    )
    catalog.add_argument("--apply", action="store_true", help="build it (default: off, dry run)")
    catalog.add_argument(
        "--yes",
        action="store_true",
        help="with no catalog, create it with the proposed name and folder, asking nothing",
    )
    catalog.add_argument(
        "--json", action="store_true", help="print the tool's answer as one JSON document"
    )
    # Hidden and refused by the run: a name or a folder given here is this command's misuse,
    # never read as a subcommand's name by the parser.
    catalog.add_argument("--name", dest="given_name", help=argparse.SUPPRESS)
    catalog.add_argument("--path", dest="given_path", help=argparse.SUPPRESS)
    _add_create_command(catalog.add_subparsers(dest="catalog_command", metavar="<subcommand>"))
    return catalog


def _add_create_command(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``create``: a dry run unless ``--apply``. Its ``--apply`` and ``--json`` suppress their
    defaults so the ones typed before the subcommand stand, as ``charter approve``'s do."""
    create = subparsers.add_parser(
        _CREATE,
        parents=[common.common_parent(nested=True)],
        help="create the catalog and register it, or --apply to do it (a person's act)",
        description=(
            "Create the catalog: a dry run writes nothing and says what would be made; --apply "
            "makes the folder with its first build in one commit and registers it. Only a person may."
        ),
    )
    create.add_argument("--name", required=True, metavar="NAME", help="the catalog's vault name")
    create.add_argument(
        "--path", required=True, metavar="PATH", help="a folder that does not exist"
    )
    create.add_argument(
        "--apply", action="store_true", default=argparse.SUPPRESS, help="create it (default: off)"
    )
    create.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print the tool's answer as one JSON document",
    )


def run_catalog(args: argparse.Namespace) -> int:
    """Print the build's answer; with no catalog registered, ask, create, or print the offer."""
    from knotica.mcp_server.tools_dispatch_vault_catalog import catalog_build_payload

    console = common.console_from_args(args)
    principal = common.principal_from_args(args)
    if getattr(args, "catalog_command", None) == _CREATE:
        return _run_create(console, args, principal)
    if args.given_name is not None or args.given_path is not None:
        console.error(_NO_NAME_OR_FOLDER)
        return common.EXIT_MISUSE
    try:
        answer = transport_safe(
            catalog_build_payload("", "", "apply" if args.apply else "dry-run", principal)
        )
        if answer.get("state") == "no_catalog":
            return _offered(console, args, answer, principal)
    except KnoticaError as refusal:
        return _refused(console, refusal)
    if args.json:
        _print_json(console, answer)
    else:
        console.data("\n".join(catalog_lines(answer)))
    return common.EXIT_SUCCESS


def _offered(
    console: common.Console,
    args: argparse.Namespace,
    answer: Mapping[str, Any],
    principal: Principal,
) -> int:
    """Create with ``--yes``; ask only at a terminal, as ``knotica init`` asks; else print it."""
    proposed = answer["offer"]["proposed"]
    if args.yes:
        return _create(console, args.json, proposed["name"], proposed["path"], principal)
    interactive = not args.yes and not args.no_input and sys.stdin.isatty()
    if args.json or not interactive:
        return _offer_printed(console, args.json, answer)
    return _asked(console, answer["offer"], principal)


def _offer_printed(console: common.Console, as_json: bool, answer: Mapping[str, Any]) -> int:
    offer = answer["offer"]
    proposed = offer["proposed"]
    if as_json:
        _print_json(console, answer)
    else:
        console.data("\n".join([answer["message"], *_offer_lines(offer)]))
    console.error(_CANNOT_ASK)
    creating = _CREATING.format(
        name=shlex.quote(proposed["name"]), path=shlex.quote(proposed["path"])
    )
    console.error(f"To create it: {creating}")
    return common.EXIT_MISUSE


def _offer_lines(offer: Mapping[str, Any]) -> list[str]:
    proposed = offer["proposed"]
    return [
        offer["question"],
        f"  name    {proposed['name']}",
        f"  folder  {proposed['path']}",
        offer["note"],
    ]


def _asked(console: common.Console, offer: Mapping[str, Any], principal: Principal) -> int:
    """The four questions; anything but yes, or the end of input, at any of them writes nothing."""
    proposed = offer["proposed"]
    try:
        if not _confirmed(console, offer["question"]):
            return _nothing_created(console)
        name = _ask(console, "Name", proposed["name"])
        path = _ask(console, "Folder", proposed["path"])
        _create(console, False, name, path, principal, "dry-run")
        if not _confirmed(console, "Create it?"):
            return _nothing_created(console)
    except EOFError:
        return _nothing_created(console)
    return _create(console, False, name, path, principal)


def _ask(console: common.Console, label: str, default: str) -> str:
    """One question on standard error, as ``knotica init`` asks; an empty answer takes ``default``."""
    print(f"{label} [{default}]: ", end="", file=console.err, flush=True)
    return input().strip() or default


def _confirmed(console: common.Console, question: str) -> bool:
    return _ask(console, f"{question} (y/n)", "n").lower() in _YES


def _nothing_created(console: common.Console) -> int:
    console.info(_NOTHING_CREATED)
    return common.EXIT_SUCCESS


def _run_create(console: common.Console, args: argparse.Namespace, principal: Principal) -> int:
    """``catalog create``: a dry run, or with ``--apply`` the creation; a refusal is its exit."""
    try:
        return _create(
            console,
            args.json,
            args.name,
            args.path,
            principal,
            "apply" if args.apply else "dry-run",
        )
    except KnoticaError as refusal:
        return _refused(console, refusal)


def _create(
    console: common.Console,
    as_json: bool,
    name: str,
    path: str,
    principal: Principal,
    mode: str = "apply",
) -> int:
    """Create the catalog as ``principal``, or say what that would do; the creation is one commit."""
    from knotica.mcp_server.tools_dispatch_vault_catalog import catalog_create_payload

    answer = transport_safe(catalog_create_payload(name, path, mode, principal))
    if as_json:
        _print_json(console, answer)
    else:
        console.data(answer["message"] if mode == "dry-run" else _created_line(answer))
    return common.EXIT_SUCCESS


def _created_line(answer: Mapping[str, Any]) -> str:
    return (
        f"created the catalog at {answer['path']}, registered as {answer['name']}; first build"
        f" {answer['commit'][:_COMMIT_CHARS]} lists {len(answer['build']['vaults'])} vaults."
    )


def catalog_lines(answer: Mapping[str, Any]) -> list[str]:
    """The build's text: its title, what is uncommitted and what changes, a line a vault, next."""
    applied = answer["mode"] == "apply"
    changes = answer["changes"]
    lines = [f"catalog {answer['catalog']}  {_build_outcome(answer)}"]
    if answer["uncommitted"]:
        lines.append(f"uncommitted: {', '.join(answer['uncommitted'])}")
    lines += [
        f"{done if applied else would}: {', '.join(changes[done])}"
        for done, would in _CHANGES
        if changes[done]
    ]
    lines += [_vault_line(vault) for vault in answer["vaults"]]
    if not applied and answer["would_commit"]:
        lines.append("run again with --apply to build")
    return lines


def _build_outcome(answer: Mapping[str, Any]) -> str:
    if answer["mode"] == "dry-run":
        return "dry run, nothing written"
    if answer["committed"]:
        return f"built {answer['commit'][:_COMMIT_CHARS]}"
    return "nothing changed, nothing committed"


def _vault_line(vault: Mapping[str, Any]) -> str:
    """``<name><charter><repository><n> topics`` in columns, or the name and why it is unread."""
    name = common.truncate(vault["name"], _NAME_COLUMN - 1).ljust(_NAME_COLUMN)
    if vault["status"] == "unavailable":
        return f"{name}unavailable ({vault['reason']})"
    charter = vault["kind"] if vault["charter"] == "set" else _CHARTER_WORDS[vault["charter"]]
    repository = _cut_in_the_middle(vault["repository"] or "-", _REPOSITORY_COLUMN - _COLUMN_GAP)
    count = len(vault["topics"])
    return (
        f"{name}{charter:{_CHARTER_COLUMN}}{repository:{_REPOSITORY_COLUMN}}"
        f"{count} topic{'' if count == 1 else 's'}"
    )


def _cut_in_the_middle(text: str, width: int) -> str:
    """``text`` within ``width``, cut in the middle so a repository keeps its host and its name."""
    if len(text) <= width:
        return text
    head = width // 2
    return f"{text[:head]}…{text[len(text) - (width - head - 1) :]}"


def _print_json(console: common.Console, answer: Mapping[str, Any]) -> None:
    console.data(json.dumps(answer, indent=2, ensure_ascii=False))


def add_coverage_command(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser], *, nested: bool = False
) -> argparse.ArgumentParser:
    """Register ``coverage``: which vault and topic cover a question; a read, nothing is written."""
    coverage = subparsers.add_parser(
        _COVERAGE,
        parents=[common.common_parent(nested=nested)],
        help="which vault and topic cover a question (read-only)",
        description="Say which vault and topic the catalog says cover a question, and when none "
        "does, the gap report ready to file. Nothing is written and no model is asked.",
    )
    coverage.add_argument(
        "question", metavar="QUESTION", help="the question, 1 to 1,000 characters"
    )
    coverage.add_argument("--json", action="store_true", help="print the tool's answer as JSON")
    return coverage


def run_coverage(args: argparse.Namespace) -> int:
    """Print the check's answer, whatever its verdict, or with no catalog where to look instead."""
    from knotica.mcp_server.tools_dispatch_vault_catalog import coverage_payload

    console = common.console_from_args(args)
    try:
        answer = transport_safe(coverage_payload(args.question))
    except KnoticaError as refusal:
        return _refused(console, refusal)
    if args.json:
        _print_json(console, answer)
    else:
        console.data("\n".join(coverage_lines(answer)))
    return common.EXIT_SUCCESS


def coverage_lines(answer: Mapping[str, Any]) -> list[str]:
    """The check's text: verdict, entries, thresholds, the catalog, then where to open, or where to
    search first and the report."""
    if answer["state"] == "no_catalog":
        return _no_catalog_lines(answer)
    sentence = answer["message"]
    if answer["verdict"] == "uncovered":
        sentence = sentence[0].lower() + sentence[1:]
    lines = _wrap("", "  ", f"{answer['verdict'].replace('_', ' ')}: {sentence}")
    lines += [_entry_line(entry) for entry in answer["entries"]]
    if answer["further_entries"]:
        lines.append(f"  and {answer['further_entries']} more, covering or close")
    share, close = answer["thresholds"]["cover_share"], answer["thresholds"]["close"]
    lines.append(
        f"thresholds: covers from a share of {share:.4f}, close from a score of {close:.4f}"
    )
    lines += _catalog_lines(answer["catalog"])
    if answer["verdict"] == "covered":
        found = answer["covered_by"]
        opened = f"next: open {found['vault']}: vault={found['vault']} topic={found['topic']}"
        lines += _wrap("", "  ", opened, whole_names=True)
    else:
        if answer["next"]["act"] == _SEARCH_FIRST:
            vault = answer["home"] or answer["nearest"]
            lines += _wrap("", "  ", f"next: search first: vault={vault}", whole_names=True)
        lines += _report_lines(answer["gap_report"])
    return lines


def _entry_line(entry: Mapping[str, Any]) -> str:
    """``  <level> <score>  share <share>  <vault> / <topic>``, then what holds of the entry's
    vault: that this machine does not configure it, and why the build could not read it. The name
    is cut to keep the line within 80 columns."""
    prefix = _ENTRY_PREFIX.format(level=entry["level"], score=entry["score"], share=entry["share"])
    name = entry["vault"] if entry["topic"] is None else f"{entry['vault']} / {entry['topic']}"
    marks = "" if entry["configured"] else _NOT_CONFIGURED_MARK
    if entry["unread_reason"] is not None:
        marks += _NOT_READ_MARK.format(reason=entry["unread_reason"])
    return prefix + common.truncate(name, _WIDTH - len(prefix) - len(marks)) + marks


def _catalog_lines(catalog: Mapping[str, Any]) -> list[str]:
    """The catalog's line, then what a build would refresh or restore, wrapped at 80 columns."""
    title = f"catalog {catalog['name']}: {catalog['state'].replace('_', ' ')}"
    if catalog["built_at"]:
        title += f", built {catalog['built_at'][:10]} {catalog['commit'][:_COMMIT_CHARS]}"
    clauses = [
        f"{label}: {', '.join(names)}"
        for label, names in (
            ("listed at an older commit", catalog["listed_older"]),
            ("not listed", catalog["not_listed"]),
            ("no longer configured", catalog["no_longer_configured"]),
        )
        if names
    ]
    said = ["; ".join(clauses) + "."] if clauses else []
    if catalog["changed_by_hand"]:
        said.append("Changed by hand since its newest build.")
    if said:
        said.append(f"A build {'refreshes them' if clauses else 'restores it'}: {_BUILD_COMMAND}")
    titled = _wrap("", "  ", title, whole_names=True)
    return [*titled, *_wrap("  ", "  ", " ".join(said))] if said else titled


def _report_lines(report: Mapping[str, Any]) -> list[str]:
    """The ready gap report: its four fields, a vault or topic nothing is close to as ``(none)``."""
    fields = {key: report[key] or "(none)" for key in ("vault", "topic", "question", "reason")}
    return [
        _REPORT_TITLE,
        *(
            line
            for label, value in fields.items()
            for line in _wrap(f"  {label:<{_REPORT_LABEL_COLUMN}}", " " * 12, value)
        ),
    ]


def _no_catalog_lines(answer: Mapping[str, Any]) -> list[str]:
    """With no catalog: why, the offer to create one, and where to look instead."""
    said = _NOT_BUILT if answer["reason"] == "not_built" else f"{answer['catalog']} cannot be read."
    offer = _offer_lines(answer["offer"]) if "offer" in answer else []
    lines = [f"no catalog: {said}", *offer, answer["next"]["message"]]
    return [w for line in lines for w in ([line] if line.startswith("  ") else _wrap("", "", line))]


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``vault`` and its commands; the group alone prints the five it holds."""
    group = subparsers.add_parser(
        "vault",
        parents=[common.common_parent()],
        help="a vault's charter, the catalog of the vaults, and which vault covers a question",
        description="A vault's charter, the catalog of the vaults and the coverage check.",
    )
    commands = group.add_subparsers(dest="vault_command", metavar="<command>")
    for add in (add_charter_commands, add_catalog_command, add_coverage_command):
        add(commands, nested=True)
    return group


def run(args: argparse.Namespace) -> int:
    """Run the chosen command; the bare group prints its commands and writes nothing."""
    chosen = {_CHARTER: run_charter, _CATALOG: run_catalog, _COVERAGE: run_coverage}.get(
        getattr(args, "vault_command", None) or ""
    )
    if chosen is not None:
        return chosen(args)
    lines = ["knotica vault <command>"]
    lines += [f"  {command:<{_COMMAND_COLUMN}}  {what}" for command, what in _GROUP_COMMANDS]
    common.console_from_args(args).data("\n".join(lines))
    return common.EXIT_SUCCESS
