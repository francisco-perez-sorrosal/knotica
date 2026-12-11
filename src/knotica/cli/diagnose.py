"""``knotica improve diagnose``: why each golden question lost marks, read-only.

The command reads what ``improve action=diagnostics_read`` answers for the same
topic, vault, generation and limit, and prints it as ``--json`` or as one of two
tables. Exit statuses: ``0`` answered (a skipped generation included), ``1`` a
topic the vault does not hold (or a name that cannot be a topic's) or a generation
``eval-runs`` holds no entry for, ``2`` a flag out of its range or ``--generation`` with
``--limit``, ``3`` no vault configured.

Both tables are pure functions over the answer ``retrieval_diagnostics.render``
produces -- the very object ``--json`` prints -- so a table cannot say what the
JSON does not; the terminal's width is resolved by ``run`` and passed in. Output is
plain text whatever the terminal: nothing here ever writes an escape sequence,
including one that arrives inside a manifest's question or id.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from knotica.cli import common
from knotica.core.config import ConfigState, diagnose
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import TopicNotFoundError
from knotica.core.retrieval_diagnostics import CAUSES, OUTCOMES, SkipReason, render
from knotica.core.retrieval_diagnostics_read import (
    DEFAULT_DIAGNOSTICS_LIMIT,
    MAX_DIAGNOSTICS_LIMIT,
    RefusedArgument,
    read_diagnostics,
    refused_argument,
)
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

__all__ = ["SKIP_GLOSS", "configure", "render_detail_table", "render_window_table", "run"]

_PROG = "knotica improve diagnose"
_DESCRIPTION = """\
Say why each golden question of a recorded evaluation lost marks: the knowledge was absent
at the evaluated commit, the cited page was not retrieved, or it was retrieved and the
answer was still wrong. Read-only: no commit, no file written, no model called, nothing billed."""
_EXAMPLES = """\
examples:
  knotica improve diagnose --topic decision-making
  knotica improve diagnose --topic decision-making --generation 23
  knotica improve diagnose --topic decision-making --limit 10 --json"""

#: Each misuse in the command's own words, naming its flags; ``run`` fills the values in.
_MISUSE: Mapping[RefusedArgument, str] = MappingProxyType(
    {
        "limit": f"--limit must be a whole number from 1 to {MAX_DIAGNOSTICS_LIMIT}, got {{limit}}",
        "generation": "--generation must be a whole number of 1 or more, got {generation}",
        "generation_and_limit": "--generation and --limit cannot be used together: "
        "--generation reads one generation, --limit sizes a window",
    }
)
_UNKNOWN_TOPIC_FIX = "pass a topic the vault holds; knotica status lists them."
_NO_GENERATION_FIX = (
    "run knotica improve diagnose --topic {topic} without --generation "
    "to list the recorded generations."
)


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``diagnose``; ``--generation`` and ``--limit`` stay ``None`` when not passed."""
    parser = subparsers.add_parser(
        "diagnose",
        parents=[common.common_parent(nested=True)],
        help="say why each golden question lost marks, generation by generation (read-only)",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--topic", metavar="NAME", required=True, help="the topic to diagnose")
    parser.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    parser.add_argument(
        "--generation",
        type=int,
        metavar="N",
        help="one recorded generation in detail, one line per question "
        "(default: none, a window of generations)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        metavar="N",
        help=f"how many of the newest generations to list, 1 to {MAX_DIAGNOSTICS_LIMIT} "
        f"(default: {DEFAULT_DIAGNOSTICS_LIMIT}); not with --generation",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the answer as one JSON object on standard output (default: off, a table)",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    """Refuse a misuse, resolve the vault, then print the answer or say why there is none."""
    console = common.console_from_args(args)
    refused = refused_argument(args.generation, args.limit)
    if refused is not None:
        text = _MISUSE[refused].format(limit=args.limit, generation=args.generation)
        console.error(f"{_PROG}: error: {text}")
        return common.EXIT_MISUSE
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        if diagnosis.state == ConfigState.UNCONFIGURED:
            return common.unconfigured(console)
        return _fail(console, diagnosis.detail, diagnosis.remediation, common.EXIT_NOT_CONFIGURED)
    path = diagnosis.vault.path
    limit = DEFAULT_DIAGNOSTICS_LIMIT if args.limit is None else args.limit
    try:
        answer = read_diagnostics(
            LocalFSStore(path), VaultVcs(path), args.topic, generation=args.generation, limit=limit
        )
    except TopicNotFoundError as error:
        return _fail(console, str(error), _UNKNOWN_TOPIC_FIX, common.EXIT_ERROR)
    except KnoticaError as error:
        # The reader's one documented refusal is a generation with no entry.
        no_folder = error.code is ErrorCode.INVALID_ARGUMENT
        fix = _NO_GENERATION_FIX.format(topic=args.topic) if no_folder else error.fix
        return _fail(console, error.message, fix, common.EXIT_ERROR)
    rendered = render(answer)
    if args.json:
        _print(console, json.dumps(rendered, ensure_ascii=False, indent=2))
    elif args.generation is None:
        _print(console, render_window_table(rendered))
    else:
        _print(console, render_detail_table(rendered, common.columns(False)))
    return common.EXIT_SUCCESS


def _print(console: common.Console, text: str) -> None:
    """The answer on standard output, with any character no stream can encode as its escape.

    Inside the JSON a lone surrogate becomes its ``\\udXXX`` escape, which is valid JSON
    for the same character, so the output still parses to the answer MCP gives.
    """
    console.data(text.encode("utf-8", "backslashreplace").decode("utf-8"))


def _fail(console: common.Console, message: str, fix: str, exit_code: int) -> int:
    """A failure on standard error, as the house writes one: the message, then its fix."""
    console.error(message)
    if fix:
        console.error(f"To fix: {fix}")
    return exit_code


#: What each skip reason means in a reader's words; one text for both tables.
SKIP_GLOSS: Mapping[SkipReason, str] = MappingProxyType(
    {
        "manifest_unreadable": "its manifest cannot be read",
        "no_trace": "its manifest holds no retrieval trace",
        "commit_unavailable": "its commit is not in this vault",
        "golden_set_unavailable": "its golden set cannot be read",
    }
)

# --- the window table --------------------------------------------------------

#: Right-aligned widths of the cells after the generation number, in column order.
_WINDOW_WIDTHS = (9, 6, 5, 4, 6, 7, 5, 7, 6)
_WINDOW_LABELS = (
    "questions",
    "recall",
    "mrr",
    "lost",
    "absent",
    "not-ret",
    "synth",
    "unclass",
    "missed",
)
_GENERATION_WIDTH = 4
_NEW_GOLDEN_SET_MARK = "*"

_NO_EVALUATION = "no evaluation recorded for this topic. Record one with:"
_WINDOW_KEY = (
    "  * scored on a different golden set than the diagnosed generation above it.",
    "  lost: answer or citation score below 1, split by cause into absent",
    "  (knowledge_absent), not-ret, synth, unclass. missed: missed_without_loss.",
    "  About 1 question in 5 changes score between unchanged runs.",
)
_OLDER_EXIST = "  older generations exist beyond this window; read one with --generation N"


def render_window_table(answer: Mapping[str, Any]) -> str:
    """One line per generation, oldest first, 79 columns wide in every terminal."""
    topic = _plain(answer["topic"])
    generations: Sequence[Mapping[str, Any]] = answer["generations"]
    if not generations:
        return "\n".join(
            [_header(topic), "", _NO_EVALUATION, f"  knotica improve eval --topic {topic}"]
        )
    lines = [_header(topic), "", _window_line("gen", " ", _WINDOW_LABELS)]
    lines += _window_rows(generations)
    lines += ["", *_WINDOW_KEY]
    if answer["has_more"]:
        lines.append(_OLDER_EXIST)
    return "\n".join(lines)


def _window_rows(generations: Sequence[Mapping[str, Any]]) -> list[str]:
    """A row per entry; a ``*`` marks a golden set that differs from the last diagnosed one."""
    lines: list[str] = []
    previous_digest: str | None = None
    for entry in generations:
        number = str(entry["generation"])
        if entry["status"] == "skipped":
            lines.append(_skipped_line(number, entry["reason"], gloss_first=True))
            continue
        digest = entry["dataset_sha256"]
        changed = previous_digest is not None and digest != previous_digest
        lines.append(_window_line(number, _NEW_GOLDEN_SET_MARK if changed else " ", _cells(entry)))
        previous_digest = digest
    return lines


def _cells(entry: Mapping[str, Any]) -> tuple[str, ...]:
    causes = entry["causes"]
    return (
        str(entry["questions"]),
        _fixed(entry["recall"]),
        _fixed(entry["mean_reciprocal_rank"]),
        str(entry["lost_marks"]),
        *(str(causes[cause]) for cause in CAUSES),
        str(entry["missed_without_loss"]),
    )


def _window_line(number: str, mark: str, cells: Sequence[str]) -> str:
    body = "  ".join(cell.rjust(width) for cell, width in zip(cells, _WINDOW_WIDTHS, strict=True))
    return f"  {number:>{_GENERATION_WIDTH}}{mark} {body}"


def _skipped_line(number: str, reason: SkipReason, *, gloss_first: bool) -> str:
    """A window row names its generation; a detail table's header already has."""
    said = f"skipped: {reason} — {SKIP_GLOSS[reason]}"
    return f"  {number:>{_GENERATION_WIDTH}}  {said}" if gloss_first else f"  {said}"


# --- the detail table --------------------------------------------------------

#: The terminal width from which each question line also carries its text.
_QUESTION_COLUMN_MIN_TERMINAL = 100
#: A question cut to fewer characters than this says nothing, so the column is dropped.
_QUESTION_MIN_ROOM = 10
_ID_MIN_WIDTH = 23
_OUTCOME_WIDTH = max(len(outcome) for outcome in OUTCOMES)
_DETAIL_LABELS = ("id", "recall", "rank", "qa", "cite", "outcome")
#: Widths of the numeric cells between the id and the outcome.
_DETAIL_NUMBER_WIDTHS = (6, 4, 5, 5)
_DIGEST_PREFIX = 12


def render_detail_table(answer: Mapping[str, Any], width: int) -> str:
    """One generation: its summary, then a line per question in the manifest's order.

    ``width`` is the terminal's; a question's text joins each line only from
    ``_QUESTION_COLUMN_MIN_TERMINAL`` columns and is cut to fit, so a line never wraps.
    """
    entry: Mapping[str, Any] = answer["generations"][0]
    header = f"{_header(_plain(answer['topic']))}    generation: {entry['generation']}"
    if entry["status"] == "skipped":
        return "\n".join([header, _skipped_line("", entry["reason"], gloss_first=False)])
    lines = [header, "", *_summary_lines(entry), ""]
    lines += _question_lines(entry["per_question"], width)
    return "\n".join(lines)


def _summary_lines(entry: Mapping[str, Any]) -> list[str]:
    causes = entry["causes"]
    return [
        f"  questions {entry['questions']}   lost {entry['lost_marks']}"
        f"   missed_without_loss {entry['missed_without_loss']}",
        f"  recall {_fixed(entry['recall'])}   mrr {_fixed(entry['mean_reciprocal_rank'])}"
        f"   k {entry['k']}",
        "  " + "  ".join(f"{cause} {causes[cause]}" for cause in CAUSES),
        f"  corpus {_abbreviated(entry['corpus_ref'], 'git')}"
        f"   golden set {_abbreviated(entry['dataset_sha256'], 'sha256')}",
    ]


def _question_lines(rows: Sequence[Mapping[str, Any]], width: int) -> list[str]:
    """The column line and a line per question; the id column is as wide as its longest id."""
    ids = [_plain(row["id"]) for row in rows]
    id_width = max(_ID_MIN_WIDTH, *(len(text) for text in ids))
    labelled = _detail_line(_DETAIL_LABELS, id_width)
    room = width - 1 - len(labelled) - len("  ")
    with_question = width >= _QUESTION_COLUMN_MIN_TERMINAL and room >= _QUESTION_MIN_ROOM
    lines = [f"{labelled}  question" if with_question else labelled.rstrip()]
    for row, row_id in zip(rows, ids, strict=True):
        line = _detail_line(_detail_cells(row, row_id), id_width)
        if with_question:
            line = f"{line}  {common.truncate(_plain(row['question']), room)}"
        lines.append(line.rstrip())
    return lines


def _detail_cells(row: Mapping[str, Any], row_id: str) -> tuple[str, ...]:
    return (
        row_id,
        _fixed(row["recall"]),
        "-" if row["rank"] is None else str(row["rank"]),
        _fixed(row["qa_accuracy"]),
        _fixed(row["citation_validity"]),
        row["outcome"],
    )


def _detail_line(cells: Sequence[str], id_width: int) -> str:
    identifier, *numbers, outcome = cells
    body = "  ".join(cell.rjust(w) for cell, w in zip(numbers, _DETAIL_NUMBER_WIDTHS, strict=True))
    return f"  {identifier:<{id_width}}  {body}  {outcome:<{_OUTCOME_WIDTH}}"


# --- shared ------------------------------------------------------------------


def _header(topic: str) -> str:
    return f"knotica improve diagnose    topic: {topic}"


def _fixed(value: float | None) -> str:
    """Three decimals, or ``-`` for a number the answer holds as null."""
    return "-" if value is None else f"{value:.3f}"


def _abbreviated(digest: str, scheme: str) -> str:
    """A digest as the house abbreviates one: its scheme and the first 12 hex digits."""
    return f"{scheme}:{_plain(digest).removeprefix(f'{scheme}:')[:_DIGEST_PREFIX]}"


def _plain(text: str) -> str:
    """The text with every control character (an escape included) turned into a space."""
    return "".join(char if char.isprintable() else " " for char in text)
