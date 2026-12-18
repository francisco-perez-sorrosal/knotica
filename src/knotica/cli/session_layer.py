"""``knotica improve hot`` and ``knotica improve progress``: the session layer on the command line.

``hot`` prints a topic's hot layer, the text to standard output and its size to standard error, so
the text pipes cleanly. ``hot write --from PATH`` previews a rewrite of the layer and writes it
only with ``--apply``; an empty file removes the layer, and ``--from -`` reads standard input as a
file is read. ``progress`` prints the journal's newest entries. The commands print what
``improve action=hot`` and ``improve action=progress`` answer for the same topic, and the write
goes through the same writer, so the two surfaces cannot disagree. With ``--json`` each prints that
answer, with the lane's ``next_stage`` block, as one document and nothing else on standard output.

Exit statuses: ``0`` answered or written (a preview and a layer or journal that does not exist
included), ``1`` a topic the vault does not hold, a layer or journal that is not text, or a write
the writer refuses, ``2`` misuse (no topic, a ``--from`` source that cannot be read as text, a
``--limit`` outside its range), ``3`` no vault configured, ``6`` the declared principal is not
granted the command's class (the edge answers that, before this module is entered).

Text a person or an agent wrote reaches a terminal only with its control characters written out
as escapes, so a layer or an entry cannot move the cursor or redraw the screen; a JSON document
escapes them itself. A refusal prints its message on standard error and no document, under
``--json`` too.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from knotica.cli import common
from knotica.core.config import diagnose
from knotica.core.errors import KnoticaError
from knotica.core.hot_layer import HARD_LIMIT_BYTES
from knotica.core.operations.hot_write import write_hot
from knotica.core.progress_journal import PAGE_DEFAULT, PAGE_MAX, PAGE_MIN
from knotica.store import LocalFSStore

__all__ = ["configure", "document", "entry_block", "run", "visible"]

_HOT = "hot"
_PROGRESS = "progress"
_WRITE = "write"
_STDIN = "-"

_KEPT_CONTROLS = frozenset("\n\t")
_UNREADABLE_WORDS = {"not_utf8": "it is not UTF-8 text", "read_failed": "it cannot be read"}
_UNREADABLE_FIX = (
    "remove it with an empty file: knotica improve hot write --topic {topic} --from <empty file> "
    "--apply."
)

_HOT_DESCRIPTION = """\
Print a topic's hot layer: the short note every session reads. The text goes to standard output
and its size to standard error. With `write --from PATH` the file (or standard input, for `-`)
becomes the layer, previewed unless --apply is given; an empty file removes it."""
_PROGRESS_DESCRIPTION = """\
Print a topic's progress journal, newest entry first: when, who, the title, the work item and the
body. Read-only: nothing is written and no model is called."""


def _clock() -> datetime:
    """The time of a write; the one clock this module reads, a seam the tests replace."""
    return datetime.now(UTC)


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``hot`` (with its ``write`` subcommand) and ``progress``; returns ``hot``."""
    hot = subparsers.add_parser(
        _HOT,
        parents=[common.common_parent()],
        help="print a topic's hot layer, or rewrite it (see `hot write`)",
        description=_HOT_DESCRIPTION,
    )
    _add_shared_flags(hot)
    write = hot.add_subparsers(dest="hot_command", metavar="<subcommand>").add_parser(
        _WRITE,
        parents=[common.common_parent(nested=True)],
        help="rewrite a topic's hot layer from a file or standard input (a preview unless --apply)",
        description=(
            "Replace the topic's hot layer with the text of the file at PATH (`-` reads standard input), "
            f"secret-scrubbed and measured against the {HARD_LIMIT_BYTES:,}-byte cap. Without "
            "--apply nothing is written. An empty file removes the layer."
        ),
    )
    _add_shared_flags(write, default=argparse.SUPPRESS)
    write.add_argument(
        "--from",
        dest="source",
        metavar="PATH",
        required=True,
        help=f"the UTF-8 text file that becomes the layer; {_STDIN} reads standard input",
    )
    write.add_argument(
        "--apply",
        action="store_true",
        help="write the layer in one commit (default: off, a preview that writes nothing)",
    )
    progress = subparsers.add_parser(
        _PROGRESS,
        parents=[common.common_parent()],
        help="print a topic's progress journal, newest entry first",
        description=_PROGRESS_DESCRIPTION,
    )
    _add_shared_flags(progress)
    progress.add_argument(
        "--limit",
        type=int,
        metavar="N",
        default=PAGE_DEFAULT,
        help=f"how many of the newest entries to print, {PAGE_MIN} to {PAGE_MAX} "
        f"(default: {PAGE_DEFAULT})",
    )
    return hot


def _add_shared_flags(parser: argparse.ArgumentParser, *, default: Any = None) -> None:
    """``--topic``, ``--vault`` and ``--json``; ``write`` suppresses their defaults so a flag typed before it survives."""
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
    """Refuse a misuse, resolve the vault, then print, preview or write."""
    console = common.console_from_args(args)
    command = args.improve_command
    if not args.topic:
        return _misuse(console, "--topic is required")
    if command == _PROGRESS and not PAGE_MIN <= args.limit <= PAGE_MAX:
        return _misuse(console, f"--limit must be a whole number from {PAGE_MIN} to {PAGE_MAX}")
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return common.vault_not_ready(console, diagnosis, named=args.vault is not None)
    path = diagnosis.vault.path
    try:
        if command == _PROGRESS:
            return _print_progress(console, args, path)
        if getattr(args, "hot_command", None) == _WRITE:
            return _write_hot(console, args, path)
        return _print_hot(console, args, path)
    except KnoticaError as error:
        return _refused(console, error)


# ---------------------------------------------------------------------------
# hot
# ---------------------------------------------------------------------------


def _print_hot(console: common.Console, args: argparse.Namespace, path: Path) -> int:
    from knotica.mcp_server.tools_dispatch_session import hot_read_answer

    answer = hot_read_answer(LocalFSStore(path), args.topic)
    topic = answer["topic"]
    if args.json:
        console.data(document(answer, _HOT))
    match answer["state"]:
        case "absent":
            console.info(f"{topic} has no hot layer.")
        case "unreadable":
            console.error(
                f"{topic}'s hot layer is unreadable: {_UNREADABLE_WORDS[answer['reason']]}."
            )
            console.error(f"To fix: {_UNREADABLE_FIX.format(topic=topic)}")
            return common.EXIT_ERROR
        case _ if args.json:
            console.info(_size_line(answer))
        case _:
            console.out.write(visible(answer["hot_text"]))
            console.info(_size_line(answer))
    return common.EXIT_SUCCESS


def _size_line(answer: dict[str, Any]) -> str:
    line = f"hot layer of {answer['topic']}: {answer['bytes']:,} of {answer['limit_bytes']:,} bytes"
    if answer["over_limit"]:
        line += "; over the cap, shown cut at it"
    elif answer["over_soft_limit"]:
        line += f"; past {answer['soft_limit_bytes']:,}, near the cap"
    stamp = answer["written"]
    if stamp is not None:
        who = stamp["principal"]
        line += f"; written {stamp['at']} by {who['kind']}:{who['id']}"
    return line


def _write_hot(console: common.Console, args: argparse.Namespace, path: Path) -> int:
    try:
        text = _read_source(args.source)
    except (OSError, UnicodeDecodeError) as unreadable:
        return _misuse(console, f"--from {args.source} cannot be read as UTF-8 text ({unreadable})")
    answer = write_hot(
        LocalFSStore(path),
        path,
        args.topic,
        text,
        mode="apply" if args.apply else "dry-run",
        clock=_clock,
        principal=common.principal_from_args(args),
    )
    for warning in answer.get("warnings", ()):
        console.warn(warning["message"])
    console.data(document(answer, _HOT) if args.json else _write_line(answer))
    return common.EXIT_SUCCESS


def _read_source(source: str) -> str:
    """The text of ``source``, a file or (for ``-``) standard input: its bytes, decoded as UTF-8."""
    raw = sys.stdin.buffer.read() if source == _STDIN else Path(source).read_bytes()
    return raw.decode("utf-8")


def _write_line(answer: dict[str, Any]) -> str:
    topic = answer["topic"]
    removal = answer["bytes"] == 0
    if answer["mode"] == "apply":
        if not answer["committed"]:
            return f"{topic}'s hot layer already reads this; nothing committed."
        done = f"Removed {topic}'s hot layer" if removal else _wrote(answer)
        return f"{done}: commit {answer['commit'][:7]}."
    if answer["bytes"] > answer["limit_bytes"]:
        return (
            f"{answer['bytes']:,} bytes is over the {answer['limit_bytes']:,}-byte cap; "
            "--apply would refuse it. Nothing written."
        )
    if not answer["would_change"]:
        return f"{topic}'s hot layer already reads this; --apply would commit nothing."
    would = f"remove {topic}'s hot layer" if removal else _wrote(answer, "write")
    return f"Would {would}. Nothing written; add --apply to write it."


def _wrote(answer: dict[str, Any], verb: str = "Wrote") -> str:
    measure = f"{answer['bytes']:,} of {answer['limit_bytes']:,} bytes"
    return f"{verb} {measure} to {answer['topic']}'s hot layer"


# ---------------------------------------------------------------------------
# progress
# ---------------------------------------------------------------------------


def _print_progress(console: common.Console, args: argparse.Namespace, path: Path) -> int:
    from knotica.mcp_server.tools_dispatch_session import progress_read_answer

    answer = progress_read_answer(LocalFSStore(path), args.topic, args.limit, "")
    topic = answer["topic"]
    if args.json:
        console.data(document(answer, _PROGRESS))
    match answer["state"]:
        case "absent":
            console.info(f"{topic} has no progress journal.")
        case "unreadable":
            console.error(
                f"{topic}'s progress journal is unreadable: {_UNREADABLE_WORDS[answer['reason']]}."
            )
            return common.EXIT_ERROR
        case _:
            if not args.json:
                console.data("\n\n".join(entry_block(entry) for entry in answer["entries"]))
            _say_what_is_left_out(console, answer)
    return common.EXIT_SUCCESS


def entry_block(entry: dict[str, Any]) -> str:
    who = entry["principal"]
    lines = [f"{entry['at']}  {who['kind']}:{who['id']}  {entry['title']}"]
    if entry["work_item"]:
        lines.append(f"  work item: {entry['work_item']}")
    lines.extend(f"  {line}" for line in entry["body"].splitlines())
    return visible("\n".join(lines))


def _say_what_is_left_out(console: common.Console, answer: dict[str, Any]) -> None:
    left = answer["total_count"] - len(answer["entries"])
    if left:
        console.info(
            f"{left} more entries not shown; --limit shows up to {PAGE_MAX}, "
            "and the journal file holds them all."
        )
    if answer["skipped"]:
        console.info(
            f"{answer['skipped']} stretches of text in the journal are no entry and are not shown."
        )


# ---------------------------------------------------------------------------
# shared
# ---------------------------------------------------------------------------


def document(answer: dict[str, Any], verb: str) -> str:
    """``answer`` as the tool gives it: the verb's answer plus the lane's ``next_stage`` block."""
    from knotica.mcp_server.lane_next import next_stage

    block = next_stage("improve", verb)
    shown = answer if block is None else {**answer, "next_stage": block}
    return json.dumps(shown, ensure_ascii=False, indent=2)


def visible(text: str) -> str:
    """``text`` with each control character but the line break and the tab written as ``\\xNN``.

    A CRLF pair is a line break, as a layer an editor saved with CRLF holds it. A lone carriage
    return is escaped: on a terminal it would overwrite the line before it.
    """
    return "".join(
        f"\\x{ord(char):02x}"
        if char not in _KEPT_CONTROLS and unicodedata.category(char) == "Cc"
        else char
        for char in text.replace("\r\n", "\n")
    )


def _misuse(console: common.Console, message: str) -> int:
    console.error(f"knotica improve: error: {message}")
    return common.EXIT_MISUSE


def _refused(console: common.Console, error: KnoticaError) -> int:
    console.error(error.message)
    if error.fix:
        console.error(f"To fix: {error.fix}")
    return common.EXIT_ERROR
