"""``knotica improve diagnose``: the two tables a person reads the diagnostic through.

Both tables are pure functions over the answer ``retrieval_diagnostics.render``
produces -- the very object ``--json`` prints -- so a table cannot say what the
JSON does not. They read no vault, run no process and consult no environment:
the terminal's width is the caller's to resolve and pass in.

Output is plain text whatever the terminal: the words carry every meaning, and
nothing here ever writes an escape sequence, including one that arrives inside a
manifest's question or id.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from knotica.cli.common import truncate
from knotica.core.retrieval_diagnostics import CAUSES, OUTCOMES, SkipReason

__all__ = [
    "SKIP_GLOSS",
    "render_detail_table",
    "render_window_table",
]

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
            line = f"{line}  {truncate(_plain(row['question']), room)}"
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
