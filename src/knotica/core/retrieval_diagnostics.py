"""The retrieval diagnostic's vocabulary and the two parsers at its boundary.

A generation's evaluation leaves a manifest (what each question scored and which
pages the answer retrieved) and a golden set (which pages each question cites).
This module names what may be said about a question and a generation, and turns
the two raw inputs into precisely typed values once, so nothing past this edge
handles a raw dict or a line of text.

Pure by construction: the standard library and the one record parser the harness
already uses. No file, clock, git or vault is touched here, and nothing is
imported from the fault classifier -- it reads the same manifests with a
tolerant reader of its own, and the two are kept in agreement by a test, not by
shared code.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, get_args

from knotica.core.records import RecordParseError, parse_qa_jsonl

__all__ = [
    "CAUSES",
    "CAUSE_FOR_FAULT_CLASS",
    "OUTCOMES",
    "SKIP_REASONS",
    "Cause",
    "CitedPages",
    "Outcome",
    "ParsedEntry",
    "ParsedManifest",
    "SkipReason",
    "generation_of_folder",
    "parse_golden",
    "parse_manifest",
]

# --- the closed sets -------------------------------------------------------
# Each literal is paired with a tuple in declaration order, which is the order
# every rendering and every test iterates. A new member is a change to the
# specification, never a convenience.

Outcome = Literal[
    "full_marks",
    "missed_without_loss",
    "unclassified",
    "knowledge_absent",
    "not_retrieved",
    "synthesis_wrong",
]
Cause = Literal["unclassified", "knowledge_absent", "not_retrieved", "synthesis_wrong"]
SkipReason = Literal[
    "manifest_unreadable",
    "no_trace",
    "commit_unavailable",
    "golden_set_unavailable",
]

OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)
CAUSES: tuple[Cause, ...] = get_args(Cause)
SKIP_REASONS: tuple[SkipReason, ...] = get_args(SkipReason)

#: The one-way mapping from the fault classifier's classes to a cause. Keys are
#: the classifier's class names as plain text, so this module never imports it.
CAUSE_FOR_FAULT_CLASS: Mapping[str, Cause] = MappingProxyType(
    {
        "genuine_gap": "knowledge_absent",
        "retrieval_fault": "not_retrieved",
        "dilution": "not_retrieved",
        "generation_fault": "synthesis_wrong",
        "unclassified": "unclassified",
    }
)

#: Each question id's distinct cited pages, in the order of their first appearance.
CitedPages = Mapping[str, tuple[str, ...]]

# --- the parsed manifest ---------------------------------------------------

#: A manifest's trace is only present from this schema version on.
_MIN_TRACE_SCHEMA_VERSION = 2

#: ``corpus_ref`` names a commit as ``git:`` and exactly 40 or 64 lower-case hex
#: digits. The strict form also keeps a manifest value from reaching git's
#: argument list as an option.
_CORPUS_REF = re.compile(r"git:([0-9a-f]{40}|[0-9a-f]{64})")

#: ``gen-`` and a whole number in canonical decimal, so a number has one folder.
#: ``[0-9]`` and ``fullmatch``: ``\d`` accepts other scripts' digits and ``$`` a
#: trailing newline.
_GENERATION_FOLDER = re.compile(r"gen-(0|[1-9][0-9]*)")


@dataclass(frozen=True, kw_only=True)
class ParsedEntry:
    """One question of a manifest: its grades and the pages its answer retrieved."""

    id: str
    question: str
    qa_accuracy: float
    citation_validity: float
    trace: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ParsedManifest:
    """A manifest that can be read: entries in manifest order, the commit it names.

    ``corpus_ref`` is kept verbatim and ``commit`` is what it names. A
    ``dataset_sha256`` that is missing or not text is ``""``, a digest nothing
    equals, so the reader skips the generation when it checks the golden set.
    """

    corpus_ref: str
    commit: str
    dataset_sha256: str
    entries: tuple[ParsedEntry, ...]


def parse_manifest(raw: object) -> ParsedManifest | SkipReason:
    """Parse a decoded ``manifest.json``, or name the one reason it cannot be read.

    The reasons are checked in the order the specification lists them: every
    condition of ``manifest_unreadable`` over the whole manifest first, then
    ``no_trace``, then ``commit_unavailable``. A trace that is missing is never
    read as an empty one.
    """
    try:
        return _parse(raw)
    except _Refused as refusal:
        return refusal.reason


def parse_golden(text: str) -> CitedPages | None:
    """Each golden id's distinct cited pages in first-appearance order, or ``None``.

    ``None`` means a line is not a golden record. The parser is the one the
    harness and the golden loader use, so what is accepted here is what was
    scored. An id recorded twice keeps the pages of both, first appearance first.
    """
    try:
        records = parse_qa_jsonl(text)
    except RecordParseError:
        return None
    cited: dict[str, dict[str, None]] = {}
    for record in records:
        pages = cited.setdefault(record.id, {})
        pages.update(dict.fromkeys(record.pages_used))
    return {record_id: tuple(pages) for record_id, pages in cited.items()}


def generation_of_folder(name: str) -> int | None:
    """The generation a folder name stands for, or ``None`` when it is not one."""
    match = _GENERATION_FOLDER.fullmatch(name)
    return int(match.group(1)) if match else None


# --- parsing helpers -------------------------------------------------------


class _Refused(Exception):
    """A manifest that cannot be diagnosed; internal to this module's parse."""

    def __init__(self, reason: SkipReason) -> None:
        super().__init__(reason)
        self.reason = reason


def _parse(raw: object) -> ParsedManifest:
    if not isinstance(raw, dict):
        raise _Refused("manifest_unreadable")
    schema_version = _schema_version(raw)
    per_example = raw.get("per_example")
    if not isinstance(per_example, list):
        raise _Refused("manifest_unreadable")
    entries = _parse_entries(per_example)
    if schema_version is None or schema_version < _MIN_TRACE_SCHEMA_VERSION or None in entries:
        raise _Refused("no_trace")
    return _with_commit(raw, tuple(entry for entry in entries if entry is not None))


def _schema_version(manifest: Mapping[str, object]) -> int | None:
    """The schema version, ``None`` when absent; refused when not a whole number."""
    if "manifest_schema_version" not in manifest:
        return None
    version = manifest["manifest_schema_version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise _Refused("manifest_unreadable")
    return version


def _parse_entries(per_example: list[Any]) -> list[ParsedEntry | None]:
    """Every entry, ``None`` standing for one that lacks its trace.

    Every entry is judged before a missing trace is reported, because an
    unreadable entry anywhere outranks a missing trace elsewhere.
    """
    entries = [_parse_entry(item) for item in per_example]
    ids = [item["id"] for item in per_example]  # all are objects with a text id by now
    if len(ids) != len(set(ids)):
        raise _Refused("manifest_unreadable")
    return entries


def _parse_entry(item: object) -> ParsedEntry | None:
    if not isinstance(item, dict):
        raise _Refused("manifest_unreadable")
    entry_id = item.get("id")
    if not isinstance(entry_id, str):
        raise _Refused("manifest_unreadable")
    qa_accuracy = _grade(item.get("qa_accuracy"))
    citation_validity = _grade(item.get("citation_validity"))
    if "pages" not in item:
        return None
    question = item.get("question")
    return ParsedEntry(
        id=entry_id,
        question=question if isinstance(question, str) else "",
        qa_accuracy=qa_accuracy,
        citation_validity=citation_validity,
        trace=_trace(item["pages"]),
    )


def _grade(value: object) -> float:
    """A finite number from 0 to 1 as a float; refused for anything else.

    The range comparison is false for NaN and rejects infinity, and unlike
    ``math.isfinite`` it does not overflow on an integer too large for a float.
    """
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        raise _Refused("manifest_unreadable")
    return float(value)


def _trace(value: object) -> tuple[str, ...]:
    """The pages as a tuple of texts; refused unless a list holding only texts."""
    if not isinstance(value, list) or not all(isinstance(page, str) for page in value):
        raise _Refused("manifest_unreadable")
    return tuple(value)


def _with_commit(
    manifest: Mapping[str, object], entries: tuple[ParsedEntry, ...]
) -> ParsedManifest:
    corpus_ref = manifest.get("corpus_ref")
    match = _CORPUS_REF.fullmatch(corpus_ref) if isinstance(corpus_ref, str) else None
    if match is None or not isinstance(corpus_ref, str):
        raise _Refused("commit_unavailable")
    digest = manifest.get("dataset_sha256")
    return ParsedManifest(
        corpus_ref=corpus_ref,
        commit=match.group(1),
        dataset_sha256=digest if isinstance(digest, str) else "",
        entries=entries,
    )
