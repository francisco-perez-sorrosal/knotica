"""The canary's names, its closed sets and its question line.

The canary is a second frozen set per topic, kept in ``<topic>/.knotica/canary/``
apart from the golden set's ``datasets`` folder. This module is the one place its
folder and file names are spelled and the one place its closed sets are declared;
it holds no behaviour that reads a vault. Standard library, the records package and
the vault layout only, so importing the package never loads the evaluation extra.

A question is one line of ``canary.jsonl`` whose ``id`` is a hash of its own text,
so a line edited by hand after the freeze stops saying what it said.
:func:`parse_canary_line` is the only way to build a :class:`CanaryQuestion` and
refuses a line whose id disagrees -- naming the line and none of its text.

Whether a canary is in force is :func:`canary_in_force`'s answer: it reads the
manifest, hashes the bytes of ``canary.jsonl`` and opens no line of it as a question,
so a report may call it. Only the canary's own acts, through ``load``, parse one.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import NewType

from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import body_sha256, parse_qa_jsonl
from knotica.core.records.qa import Digest, question_digest
from knotica.core.vault_layout import CANARY_DIR
from knotica.evals.golden.contract import golden_dataset_path
from knotica.evals.golden.manifest import CANARY_SPLIT, SetManifest, read_set_manifest
from knotica.store import VaultStore

__all__ = [
    "CANARY_ID_PREFIX",
    "CanaryLineError",
    "CanaryManifest",
    "CanaryPresence",
    "CanaryQuestion",
    "CandidateId",
    "CitationKey",
    "CommitSha",
    "Digest",
    "DocumentKey",
    "DropReason",
    "Flag",
    "Frozen",
    "NoCanary",
    "OtherSet",
    "OtherSets",
    "Seed",
    "StoppedBy",
    "Unloadable",
    "UnloadableReason",
    "Verdict",
    "canary_body",
    "canary_folder",
    "canary_id",
    "canary_in_force",
    "canary_manifest_path",
    "canary_set_path",
    "canary_state_path",
    "digests_held",
    "other_sets_held",
    "parse_canary_manifest",
    "parse_canary_line",
    "render_canary_line",
    "sheet_path",
    "staging_path",
]

# --- Names ------------------------------------------------------------------------

#: A topic's machine folder; every topic holds its own.
_MACHINE_DIR = ".knotica"
CANARY_FILENAME = "canary.jsonl"
MANIFEST_FILENAME = "MANIFEST.json"
STATE_FILENAME = "state.json"
#: The two local files a generation writes and a freeze removes; git ignores both.
STAGING_FILENAME = "canary.staging.jsonl"
SHEET_FILENAME = "canary.review.md"


def canary_folder(topic: str) -> str:
    """Vault-relative path of ``topic``'s canary folder."""
    return f"{topic}/{_MACHINE_DIR}/{CANARY_DIR}"


def canary_set_path(topic: str) -> str:
    """Vault-relative path of the frozen questions."""
    return f"{canary_folder(topic)}/{CANARY_FILENAME}"


def canary_manifest_path(topic: str) -> str:
    """Vault-relative path of the frozen set's manifest."""
    return f"{canary_folder(topic)}/{MANIFEST_FILENAME}"


def canary_state_path(topic: str) -> str:
    """Vault-relative path of the canary's band and baseline."""
    return f"{canary_folder(topic)}/{STATE_FILENAME}"


def staging_path(topic: str) -> str:
    """Vault-relative path of the candidates a generation wrote and no one has frozen."""
    return f"{canary_folder(topic)}/{STAGING_FILENAME}"


def sheet_path(topic: str) -> str:
    """Vault-relative path of the sheet a person reads the candidates from."""
    return f"{canary_folder(topic)}/{SHEET_FILENAME}"


# --- Closed sets ------------------------------------------------------------------
# Declared once, in the order the documentation lists them; a value outside a set is
# a parse failure at the edge that read it, never a string carried inward.


class UnloadableReason(StrEnum):
    """Why a canary that is present cannot be used, in the order the check applies them."""

    MANIFEST = "manifest"
    SEAL = "seal"
    EQUAL_TEXT = "equal-text"


class OtherSet(StrEnum):
    """Which set an ``equal-text`` unloadable canary clashes with: itself, or another set."""

    ITSELF = "itself"
    GOLDEN = "golden"
    TRAINSET = "trainset"


class Verdict(StrEnum):
    """A candidate's end: kept for the person, or dropped for a reason."""

    ACCEPT = "accept"
    DROP = "drop"


class DropReason(StrEnum):
    """Why a candidate was dropped: the reviewer's six, then the act's own three."""

    NOT_GROUNDED = "not-grounded"
    NOT_STANDALONE = "not-standalone"
    ANSWER_IN_QUESTION = "answer-in-question"
    LIVING_COUNT = "living-count"
    TRIVIAL = "trivial"
    OVERLAP = "overlap"
    UNPARSEABLE = "unparseable"
    EQUAL_TEXT = "equal-text"
    PERSON = "person"


class Flag(StrEnum):
    """What a deterministic check says about a candidate it never drops."""

    QUOTE_NOT_FOUND = "quote-not-found"
    REFERS_TO_DOCUMENT = "refers-to-document"
    ANSWER_IN_QUESTION = "answer-in-question"
    COPIED_WORDING = "copied-wording"
    NEAR_DUPLICATE = "near-duplicate"


class StoppedBy(StrEnum):
    """What ended a generation."""

    TARGET = "target"
    CONFIRMED_AMOUNT = "confirmed-amount"
    RECORDS_EXHAUSTED = "records-exhausted"


# --- Newtypes ---------------------------------------------------------------------

#: A 32-hex-digit seed: drawn from the system's source of randomness, or passed.
Seed = NewType("Seed", str)
#: A full 40-hex-digit commit id, built only from what git resolved.
CommitSha = NewType("CommitSha", str)
#: The stored source record a question was written from.
CitationKey = NewType("CitationKey", str)
#: The stored document a record belongs to: its key up to its first section segment.
DocumentKey = NewType("DocumentKey", str)
#: The id a candidate's text would get as a canary question.
CandidateId = NewType("CandidateId", str)


# --- The question line ------------------------------------------------------------

CANARY_ID_PREFIX = "canary-"
_ID_HEX_DIGITS = 16
_FIELDS = ("id", "question", "reference_answer", "citation_key", "support")


class CanaryLineError(ValueError):
    """A line of ``canary.jsonl`` is not a question it vouches for.

    Carries the line's 1-based number and the unloadable reason; its message names
    the line and never the text on it.
    """

    reason = UnloadableReason.SEAL

    def __init__(self, line_number: int) -> None:
        super().__init__(f"canary.jsonl line {line_number} is not a question matching its id")
        self.line_number = line_number


@dataclass(frozen=True, kw_only=True)
class CanaryQuestion:
    """One frozen question. ``id`` is a hash of ``question`` and ``reference_answer``.

    Built only by :func:`parse_canary_line`, which enforces that invariant.
    """

    id: CandidateId
    question: str
    reference_answer: str
    citation_key: CitationKey
    support: str


def canary_id(question: str, reference_answer: str) -> CandidateId:
    """``canary-`` and the first 16 hex digits of SHA-256 of the question, a NUL, the answer."""
    digest = hashlib.sha256(f"{question}\0{reference_answer}".encode()).hexdigest()
    return CandidateId(f"{CANARY_ID_PREFIX}{digest[:_ID_HEX_DIGITS]}")


def parse_canary_line(line: str, number: int) -> CanaryQuestion:
    """The question on line ``number``, or :class:`CanaryLineError` if it is not one.

    Any shape defect and an id that is not the text's own are the same refusal: the
    line is not what was frozen.
    """
    fields = _line_fields(line, number)
    question = CanaryQuestion(
        id=CandidateId(fields["id"]),
        question=fields["question"],
        reference_answer=fields["reference_answer"],
        citation_key=CitationKey(fields["citation_key"]),
        support=fields["support"],
    )
    if question.id != canary_id(question.question, question.reference_answer):
        raise CanaryLineError(number)
    return question


def render_canary_line(question: CanaryQuestion) -> str:
    """The question as one JSON line, fields in the documented order, no newline."""
    return json.dumps(
        {
            "id": question.id,
            "question": question.question,
            "reference_answer": question.reference_answer,
            "citation_key": question.citation_key,
            "support": question.support,
        },
        ensure_ascii=False,
    )


def canary_body(questions: Iterable[CanaryQuestion]) -> str:
    """The exact text of ``canary.jsonl`` for these questions, before the writer's scrub."""
    return "".join(f"{render_canary_line(question)}\n" for question in questions)


def _line_fields(line: str, number: int) -> dict[str, str]:
    """The five fields of a line as non-empty strings; unknown fields are dropped."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        raise CanaryLineError(number) from None
    if not isinstance(data, dict):
        raise CanaryLineError(number)
    fields: dict[str, str] = {}
    for name in _FIELDS:
        value = data.get(name)
        if not isinstance(value, str) or not value:
            raise CanaryLineError(number)
        fields[name] = value
    return fields


# --- The manifest and whether a canary is in force ----------------------------------


@dataclass(frozen=True, kw_only=True)
class CanaryManifest:
    """The canary's ``MANIFEST.json``: the five fields every set carries, its digests, its summary.

    ``question_digests`` is kept as the file has it, duplicates and order included:
    repeats are a state to report (``equal-text``) and an order that is not sorted is a
    hand edit the loader refuses, so neither is smoothed away here. ``generated`` is the
    summary the person signed, as the JSON object it is.
    """

    sha256: str
    version: str
    source: str
    size: int
    question_digests: tuple[Digest, ...]
    generated: Mapping[str, object]


@dataclass(frozen=True)
class NoCanary:
    """The canary folder holds neither ``MANIFEST.json`` nor ``canary.jsonl``."""


@dataclass(frozen=True, kw_only=True)
class Frozen:
    """A readable canary manifest and a set whose hash is the manifest's.

    ``body_sha256`` is the hash of the set's bytes as read, equal to ``manifest.sha256``.
    """

    manifest: CanaryManifest
    body_sha256: str


@dataclass(frozen=True, kw_only=True)
class Unloadable:
    """A canary that is present and cannot be used, with the first reason that holds.

    ``manifest`` is None exactly when the reason is ``manifest``; ``other_set`` and
    ``count`` are set exactly when it is ``equal-text``. Both rules are checked here,
    where the value is built.
    """

    reason: UnloadableReason
    manifest: CanaryManifest | None
    other_set: OtherSet | None
    count: int | None

    def __post_init__(self) -> None:
        if (self.manifest is None) != (self.reason is UnloadableReason.MANIFEST):
            raise ValueError("an unloadable canary has no manifest exactly when it is `manifest`")
        if self.reason is UnloadableReason.EQUAL_TEXT:
            if self.other_set is None or self.count is None or self.count < 1:
                raise ValueError("an unloadable canary names a set and a count when `equal-text`")
        elif self.other_set is not None or self.count is not None:
            raise ValueError("an unloadable canary names no set and no count unless `equal-text`")


CanaryPresence = NoCanary | Frozen | Unloadable


@dataclass(frozen=True)
class OtherSets:
    """The normalised question digests of the two sets a canary must stay disjoint from."""

    golden: frozenset[Digest]
    trainset: frozenset[Digest]


_MANIFEST_DIGESTS = "question_digests"
_MANIFEST_GENERATED = "generated"


def parse_canary_manifest(text: str) -> CanaryManifest | None:
    """The manifest ``text`` holds, or None when it is not a canary manifest.

    A manifest that is not JSON, not an object, lacks a field a canary manifest carries, has one
    of the wrong type or declares a split other than ``canary`` is the one refusal
    ``manifest``; which of those it was is of no use to a caller and is not reported.
    """
    read = read_set_manifest(text, split=CANARY_SPLIT)
    if not isinstance(read, SetManifest):
        return None
    digests = read.extra.get(_MANIFEST_DIGESTS)
    generated = read.extra.get(_MANIFEST_GENERATED)
    if not (isinstance(digests, list) and all(isinstance(item, str) for item in digests)):
        return None
    if not isinstance(generated, dict):
        return None
    return CanaryManifest(
        sha256=read.sha256,
        version=read.version,
        source=read.source,
        size=read.size,
        question_digests=tuple(Digest(item) for item in digests),
        generated=MappingProxyType(generated),
    )


def canary_in_force(store: VaultStore, topic: str, others: OtherSets) -> CanaryPresence:
    """Whether ``topic``'s canary is in force, decided without parsing one question.

    ``NoCanary`` when the folder holds neither ``MANIFEST.json`` nor ``canary.jsonl``,
    whatever else is in it. Otherwise the first reason that holds, in this order:
    ``manifest`` (the manifest is missing, unreadable or not a canary manifest), ``seal``
    (the set is missing, unreadable or its hash is not the manifest's) and ``equal-text``
    (two digests are equal, or one equals a digest ``others`` holds). Nothing a refusal
    carries is text of the set.
    """
    if not (store.exists(canary_manifest_path(topic)) or store.exists(canary_set_path(topic))):
        return NoCanary()
    manifest = _read_manifest(store, topic)
    if manifest is None:
        return Unloadable(
            reason=UnloadableReason.MANIFEST, manifest=None, other_set=None, count=None
        )
    body = _read_text(store, canary_set_path(topic))
    body_hash = None if body is None else body_sha256(body)
    if body_hash != manifest.sha256:
        return Unloadable(
            reason=UnloadableReason.SEAL, manifest=manifest, other_set=None, count=None
        )
    clash = _first_clash(manifest.question_digests, others)
    if clash is not None:
        other_set, count = clash
        return Unloadable(
            reason=UnloadableReason.EQUAL_TEXT, manifest=manifest, other_set=other_set, count=count
        )
    return Frozen(manifest=manifest, body_sha256=body_hash)


def digests_held(store: VaultStore, topic: str) -> frozenset[Digest]:
    """The question digests the canary's manifest holds: what the other sets' writers refuse.

    The manifest alone is read, whatever the set's seal: a canary whose set was damaged
    still keeps its questions out of the other sets. None when the manifest is absent, is
    unreadable or is not a canary's.
    """
    manifest = _read_manifest(store, topic)
    return frozenset() if manifest is None else frozenset(manifest.question_digests)


def other_sets_held(store: VaultStore, topic: str) -> OtherSets:
    """The normalised digests of the golden set's and the trainset's questions."""
    return OtherSets(
        golden=_question_digests_of(store, golden_dataset_path(topic)),
        trainset=_question_digests_of(store, qa_dataset_path(topic)),
    )


def _read_manifest(store: VaultStore, topic: str) -> CanaryManifest | None:
    text = _read_text(store, canary_manifest_path(topic))
    return None if text is None else parse_canary_manifest(text)


def _read_text(store: VaultStore, path: str) -> str | None:
    """The file's text, or None when it is missing or cannot be read as UTF-8."""
    try:
        return store.read_text(path)
    except (OSError, UnicodeDecodeError):
        return None


def _question_digests_of(store: VaultStore, path: str) -> frozenset[Digest]:
    if not store.exists(path):
        return frozenset()
    return frozenset(
        question_digest(record.query) for record in parse_qa_jsonl(store.read_text(path))
    )


def _first_clash(digests: tuple[Digest, ...], others: OtherSets) -> tuple[OtherSet, int] | None:
    """The first set the digests clash with, in the order itself, golden, trainset, and how many.

    A count is of distinct digests: the ones that repeat within the canary, or the
    canary's own that the other set also holds.
    """
    distinct = set(digests)
    repeated = len(digests) - len(distinct)
    if repeated:
        return OtherSet.ITSELF, repeated
    for other_set, held in ((OtherSet.GOLDEN, others.golden), (OtherSet.TRAINSET, others.trainset)):
        shared = len(distinct & held)
        if shared:
            return other_set, shared
    return None
