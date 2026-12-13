"""The retrieval diagnostic: its vocabulary, its boundary parsers and its answer.

A generation's evaluation leaves a manifest (what each question scored and which
pages the answer retrieved) and a golden set (which pages each question cites).
This module names what may be said about a question and a generation, turns the
two raw inputs into precisely typed values once, so nothing past this edge
handles a raw dict or a line of text, and derives every number it reports from
those values: a row's measures and outcome from its pages, a generation's
summary from its rows. Nothing derived is ever stored beside what it derives
from, so no two of them can disagree.

Pure by construction: the standard library and the one record parser the harness
already uses. No file, clock, git or vault is touched here, and nothing is
imported from the fault classifier -- it reads the same manifests with a
tolerant reader of its own, and the two are kept in agreement by a test, not by
shared code.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Set
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, ClassVar, Literal, assert_never, get_args

from knotica.core.records import RecordParseError, parse_qa_jsonl

__all__ = [
    "CAUSES",
    "CAUSE_FOR_FAULT_CLASS",
    "OUTCOMES",
    "SKIP_REASONS",
    "Answer",
    "Cause",
    "CitedPages",
    "Detail",
    "Diagnosed",
    "GenerationDiagnosis",
    "Measured",
    "Measures",
    "Outcome",
    "ParsedEntry",
    "ParsedManifest",
    "QuestionRow",
    "SkipReason",
    "Skipped",
    "Unmeasured",
    "Window",
    "diagnose_question",
    "generation_of_folder",
    "parse_golden",
    "parse_manifest",
    "render",
]

# --- the closed sets -------------------------------------------------------
# Each literal is paired with a tuple in declaration order, which is the order
# every rendering and every test iterates. A new member is a change to the
# specification, never a convenience. The order an outcome is decided in is a
# different one, and lives only in `QuestionRow.outcome`.

Outcome = Literal[
    "full_marks",
    "missed_without_loss",
    "knowledge_absent",
    "not_retrieved",
    "synthesis_wrong",
    "unclassified",
]
Cause = Literal["knowledge_absent", "not_retrieved", "synthesis_wrong", "unclassified"]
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

#: ``gen-`` and a whole number from 1 in canonical decimal, so a number has one folder;
#: knotica numbers generations from 1, so ``gen-0`` is none. ``[0-9]`` and
#: ``fullmatch``: ``\d`` accepts other scripts' digits and ``$`` a trailing newline.
_GENERATION_FOLDER = re.compile(r"gen-([1-9][0-9]*)")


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

    ``None`` means a line is not a golden record, or an id is recorded twice:
    which record was scored is then unknown, so the set is not read at all. The
    parser is the one the harness and the golden loader use, so what is accepted
    here is what was scored.
    """
    try:
        records = parse_qa_jsonl(text)
    except (RecordParseError, RecursionError):  # a line nested deeper than the parser reads
        return None
    cited = {record.id: tuple(dict.fromkeys(record.pages_used)) for record in records}
    if len(cited) != len(records):
        return None
    return cited


def generation_of_folder(name: str) -> int | None:
    """The generation a folder name stands for, or ``None`` when it is not one."""
    match = _GENERATION_FOLDER.fullmatch(name)
    return int(match.group(1)) if match else None


# --- a question's measures and outcome --------------------------------------


@dataclass(frozen=True)
class Unmeasured:
    """A question that cites no page, or whose id has no golden record: no numbers."""

    recall: ClassVar[None] = None
    rank: ClassVar[None] = None
    reciprocal_rank: ClassVar[None] = None


@dataclass(frozen=True, kw_only=True)
class Measured:
    """How many cited pages the trace holds, and the 1-based position of the first."""

    found: int
    cited: int
    rank: int | None

    def __post_init__(self) -> None:
        counts_hold = self.cited >= 1 and 0 <= self.found <= self.cited
        rank_holds = (
            self.rank is None if self.found == 0 else self.rank is not None and self.rank >= 1
        )
        if not (counts_hold and rank_holds):
            raise ValueError(f"impossible measure: {self!r}")

    @property
    def recall(self) -> float:
        return self.found / self.cited

    @property
    def reciprocal_rank(self) -> float:
        return 0.0 if self.rank is None else 1 / self.rank


Measures = Measured | Unmeasured


@dataclass(frozen=True, kw_only=True)
class QuestionRow:
    """A question, its distinct cited pages and the subsequence absent at its commit."""

    entry: ParsedEntry
    cited_pages: tuple[str, ...]
    absent_pages: tuple[str, ...]

    def __post_init__(self) -> None:
        remaining = iter(self.cited_pages)  # `in` consumes it, so order is checked too
        is_subsequence = all(page in remaining for page in self.absent_pages)
        if len(set(self.cited_pages)) != len(self.cited_pages) or not is_subsequence:
            raise ValueError(f"cited and absent pages disagree: {self!r}")

    @property
    def measures(self) -> Measures:
        if not self.cited_pages:
            return Unmeasured()
        trace = self.entry.trace
        cited = set(self.cited_pages)
        return Measured(
            found=len(cited.intersection(trace)),
            cited=len(cited),
            rank=next((n for n, page in enumerate(trace, start=1) if page in cited), None),
        )

    @property
    def outcome(self) -> Outcome:
        """The first outcome that applies, in the specification's order."""
        lost_marks = self.entry.qa_accuracy < 1 or self.entry.citation_validity < 1
        measures = self.measures
        match measures:
            case Unmeasured():
                return "unclassified" if lost_marks else "full_marks"
            case Measured():
                if not lost_marks:
                    return (
                        "full_marks" if measures.found == measures.cited else "missed_without_loss"
                    )
                if self.absent_pages == self.cited_pages:
                    return "knowledge_absent"
                return "synthesis_wrong" if measures.found else "not_retrieved"
            case _:
                assert_never(measures)


def diagnose_question(
    entry: ParsedEntry, cited_pages: CitedPages, present_pages: Set[str]
) -> QuestionRow:
    """A question's row; ``present_pages`` are the cited names that exist at the commit."""
    cited = cited_pages.get(entry.id, ())
    absent = tuple(page for page in cited if page not in present_pages)
    return QuestionRow(entry=entry, cited_pages=cited, absent_pages=absent)


# --- a generation and the answer --------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Skipped:
    """A generation that cannot be diagnosed, and the one reason why."""

    generation: int
    reason: SkipReason


@dataclass(frozen=True, kw_only=True)
class Diagnosed:
    """A diagnosed generation: one row per manifest entry, in the manifest's order."""

    generation: int
    manifest: ParsedManifest
    rows: tuple[QuestionRow, ...]

    def __post_init__(self) -> None:
        if tuple(row.entry for row in self.rows) != self.manifest.entries:
            raise ValueError("a diagnosed generation's rows must be its manifest's entries")

    @property
    def k(self) -> int:
        return max((len(row.entry.trace) for row in self.rows), default=0)

    @property
    def questions(self) -> int:
        return len(self.rows)

    @property
    def recall(self) -> float | None:
        return _mean([row.measures.recall for row in self.rows])

    @property
    def mean_reciprocal_rank(self) -> float | None:
        return _mean([row.measures.reciprocal_rank for row in self.rows])

    @property
    def causes(self) -> dict[Cause, int]:
        outcomes = [row.outcome for row in self.rows]
        return {cause: outcomes.count(cause) for cause in CAUSES}

    @property
    def lost_marks(self) -> int:
        return sum(self.causes.values())

    @property
    def shares(self) -> dict[Cause, float] | None:
        lost = self.lost_marks
        return {cause: count / lost for cause, count in self.causes.items()} if lost else None

    @property
    def missed_without_loss(self) -> int:
        return sum(row.outcome == "missed_without_loss" for row in self.rows)


GenerationDiagnosis = Diagnosed | Skipped


@dataclass(frozen=True, kw_only=True)
class Window:
    """Summaries of a topic's generations, ascending, and whether older ones exist."""

    topic: str
    entries: tuple[GenerationDiagnosis, ...]
    has_more: bool

    def __post_init__(self) -> None:
        generations = [entry.generation for entry in self.entries]
        if any(later <= earlier for earlier, later in zip(generations, generations[1:])):
            raise ValueError(f"a window's generations must be strictly ascending: {generations}")


@dataclass(frozen=True, kw_only=True)
class Detail:
    """One generation in full: its rows when diagnosed; never more to read."""

    topic: str
    entry: GenerationDiagnosis


Answer = Window | Detail


def render(answer: Answer) -> dict[str, object]:
    """The answer as both surfaces send it: what a reader decides on first, provenance last."""
    match answer:
        case Window():
            generations = [_render_summary(entry) for entry in answer.entries]
            has_more = answer.has_more
        case Detail():
            generations = [_render_detail(answer.entry)]
            has_more = False
        case _:
            assert_never(answer)
    return {"topic": answer.topic, "has_more": has_more, "generations": generations}


def _mean(values: list[float | None]) -> float | None:
    """The mean of the values that are known, ``None`` when none is."""
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def _render_summary(entry: GenerationDiagnosis) -> dict[str, object]:
    match entry:
        case Skipped():
            return {"generation": entry.generation, "status": "skipped", "reason": entry.reason}
        case Diagnosed():
            return {
                "generation": entry.generation,
                "status": "diagnosed",
                "questions": entry.questions,
                "lost_marks": entry.lost_marks,
                "causes": entry.causes,
                "shares": entry.shares,
                "missed_without_loss": entry.missed_without_loss,
                "recall": entry.recall,
                "mean_reciprocal_rank": entry.mean_reciprocal_rank,
                "k": entry.k,
                "corpus_ref": entry.manifest.corpus_ref,
                "dataset_sha256": entry.manifest.dataset_sha256,
            }
        case _:
            assert_never(entry)


def _render_detail(entry: GenerationDiagnosis) -> dict[str, object]:
    summary = _render_summary(entry)
    if isinstance(entry, Diagnosed):
        summary["per_question"] = [_render_row(row) for row in entry.rows]
    return summary


def _render_row(row: QuestionRow) -> dict[str, object]:
    """Page lists always render as lists; floats are sent unrounded."""
    measures = row.measures
    return {
        "id": row.entry.id,
        "outcome": row.outcome,
        "qa_accuracy": row.entry.qa_accuracy,
        "citation_validity": row.entry.citation_validity,
        "recall": measures.recall,
        "rank": measures.rank,
        "reciprocal_rank": measures.reciprocal_rank,
        "cited_pages": list(row.cited_pages),
        "absent_pages": list(row.absent_pages),
        "trace": list(row.entry.trace),
        "question": row.entry.question,
    }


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
