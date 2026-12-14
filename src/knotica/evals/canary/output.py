"""Everything a canary act lets out of its process: sealed channels and closed output values.

A canary act reads source records and asks a model about them, so its libraries log, warn
and print text that must never reach a terminal, a log or a file. Two things hold that by
construction, not by a list of loggers:

* :func:`sealed_channels` is one span for the whole act: logging disabled above every
  level, warnings ignored, the standard output and error (the Python streams and the two
  descriptors a child process inherits) sent to a sink, each restored exactly on every
  exit, a return, an exception or an interrupt.
* The act's result is one of the closed values below, whose fields are numbers, bools,
  closed literals, closed sets and the newtypes of :data:`IDENTIFIERS`, never a bare
  ``str`` (a census test fails on one). A failure inside the span reaches the output only as
  :func:`refusal_for_failure`'s closed reason, never as its text.

What the span cannot close, as the specification states it: the routes the caller's
environment controls (the model endpoint's address, proxy settings, a key log file, the
temporary folder), a log handler installed by the interpreter's start-up files, a debugger
or tracer attached to the process, a later library version and the terminal's own record of
what was printed. The span touches no environment variable. The newtypes are held by the
type checker and the census; the closed sets and a refusal's reason, when a value is built.
"""

import logging
import os
import sys
import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, NewType, TextIO

from knotica.evals.canary.seal import (
    SHEET_FILENAME,
    STAGING_FILENAME,
    CandidateId,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    OtherSet,
    Seed,
    StoppedBy,
)

# --- The seal ---------------------------------------------------------------------

_STANDARD_STREAM_DESCRIPTORS = (1, 2)
# `logging.disable` silences a level and every one below it; a level above any record's
# is what silences a custom one too.
_ABOVE_EVERY_LEVEL = sys.maxsize


@contextmanager
def sealed_channels() -> Iterator[None]:
    """Close every channel a library could print or log through, for the whole act.

    The streams are outermost, so they are released last. Nothing here catches: a failure
    propagates and the act's adapter maps it with :func:`refusal_for_failure`.
    """
    with _streams_to_sink(), _logging_closed(), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


@contextmanager
def _logging_closed() -> Iterator[None]:
    previous = logging.root.manager.disable
    logging.disable(_ABOVE_EVERY_LEVEL)
    try:
        yield
    finally:
        logging.disable(previous)


@contextmanager
def _streams_to_sink() -> Iterator[None]:
    # Flushed first, so text written before the span stays before it.
    sys.stdout.flush()
    sys.stderr.flush()
    with open(os.devnull, "w", encoding="utf-8") as sink:
        with _descriptors_on(sink.fileno()), _python_streams_on(sink):
            yield


@contextmanager
def _descriptors_on(target: int) -> Iterator[None]:
    """Point the two standard descriptors, which a child process inherits, at ``target``."""
    saved = {descriptor: os.dup(descriptor) for descriptor in _STANDARD_STREAM_DESCRIPTORS}
    try:
        for descriptor in saved:
            os.dup2(target, descriptor)
        yield
    finally:
        for descriptor, copy in saved.items():
            os.dup2(copy, descriptor)
            os.close(copy)


@contextmanager
def _python_streams_on(sink: TextIO) -> Iterator[None]:
    saved = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = sink
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved


# --- Identifiers ------------------------------------------------------------------

#: A model snapshot's name, as the configuration and the price table spell it.
ModelName = NewType("ModelName", str)
#: A topic's name, as the person typed it on the command line.
TopicName = NewType("TopicName", str)
#: A git branch's name.
BranchName = NewType("BranchName", str)
#: A principal's id, as a commit's trailer or the configuration spells it.
PrincipalId = NewType("PrincipalId", str)
#: A path in the vault, or on the person's disk, that an act names.
LocalPath = NewType("LocalPath", str)

#: Every string a closed value may hold, and the only ones: a field of any other string
#: type fails the census, so adding a newtype here is the one deliberate way to let a new
#: kind of string out.
IDENTIFIERS: frozenset[object] = frozenset(
    {
        CandidateId,
        CitationKey,
        CommitSha,
        Digest,
        DocumentKey,
        Seed,
        ModelName,
        TopicName,
        BranchName,
        PrincipalId,
        LocalPath,
    }
)

#: What a refusal's ``ids`` may name.
Identifier = CandidateId | DocumentKey | Digest | CommitSha | ModelName | BranchName


class LocalFile(StrEnum):
    """The two files of a generation that git ignores: the only names a freeze removes."""

    STAGING = STAGING_FILENAME
    SHEET = SHEET_FILENAME


# --- The summary a person signs ---------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PrincipalRef:
    """Who acted; ``unknown`` and no id when a commit carries no complete trailer block."""

    kind: Literal["human", "agent", "gate", "policy", "unknown"]
    id: PrincipalId | None

    def __post_init__(self) -> None:
        if self.kind == "unknown" and self.id is not None:
            raise ValueError("an unknown principal has no id")
        if self.kind != "unknown" and self.id is None:
            raise ValueError(f"a principal of kind {self.kind} needs an id")


@dataclass(frozen=True, kw_only=True)
class StoredBy:
    """Who stored a document's records, on which day, and how many of them."""

    principal: PrincipalRef
    date: date
    records: int


@dataclass(frozen=True, kw_only=True)
class Coverage:
    """What one document gave the generation."""

    eligible: int
    candidates: int
    accepted: int
    in_set: int
    stored_by: tuple[StoredBy, ...]


@dataclass(frozen=True, kw_only=True)
class InForce:
    """The canary in force whose records a generation left out of its draw."""

    sha256: Digest
    records: int


@dataclass(frozen=True, kw_only=True)
class ModelPair:
    """The two models of a generation."""

    generator: ModelName
    reviewer: ModelName


@dataclass(frozen=True, kw_only=True)
class GenerationSummary:
    """What a person signs: counts, coverage, flags by id and the digest, and no question's text.

    Every drop reason and every flag name is present, with zero when none applies, so a
    reader never infers zero from absence; the mappings are read-only once built.
    """

    principal: PrincipalRef
    corpus_ref: CommitSha
    seed: Seed
    seed_drawn: bool
    size: int
    candidates: int
    accepted: int
    dropped: int
    by_reason: Mapping[DropReason, int]
    coverage: Mapping[DocumentKey, Coverage]
    excluded_documents: tuple[DocumentKey, ...]
    excluded_in_force: InForce | None
    flags: Mapping[Flag, tuple[CandidateId, ...]]
    models: ModelPair
    stopped_by: StoppedBy
    spent_usd: float
    scrubbed: int
    digest: Digest

    def __post_init__(self) -> None:
        if set(self.by_reason) != set(DropReason):
            raise ValueError("a summary holds every drop reason, zero included")
        if set(self.flags) != set(Flag):
            raise ValueError("a summary holds every flag, zero included")
        for name in ("by_reason", "coverage", "flags"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


# --- Generation and the freeze ----------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Ceilings:
    """The most output tokens each kind of call may ask for."""

    generator: int
    criteria_review: int
    overlap_review: int


@dataclass(frozen=True, kw_only=True)
class Estimate:
    """What a generation would cost at its ceilings, which is all a preview can know."""

    candidates_priced: int
    usd: float
    basis: Literal["ceiling"]


@dataclass(frozen=True, kw_only=True)
class GenerationPreview:
    """A generation's free preview: what would be drawn from and what it would cost."""

    topic: TopicName
    corpus_ref: CommitSha
    size: int
    target: int
    seed_drawn: bool
    excluded_documents: tuple[DocumentKey, ...]
    eligible_records: int
    eligible_documents: int
    models: ModelPair
    ceilings: Ceilings
    estimate: Estimate


@dataclass(frozen=True, kw_only=True)
class GenerationDone:
    """A confirmed generation's end: its summary and where its review sheet lies."""

    topic: TopicName
    summary: GenerationSummary
    sheet: LocalPath


@dataclass(frozen=True, kw_only=True)
class FreezePreview:
    """The summary a person signs, and the ``--drop`` ids the command that freezes it repeats."""

    topic: TopicName
    summary: GenerationSummary
    drops: tuple[CandidateId, ...]


@dataclass(frozen=True, kw_only=True)
class FrozenManifest:
    """The five fields every frozen set's manifest carries."""

    sha256: Digest
    version: date
    source: Literal["canary-generation"]
    split: Literal["canary"]
    size: int


@dataclass(frozen=True, kw_only=True)
class Frozen:
    """A freeze that made its commit (not the loaded canary of the same name in ``seal``)."""

    topic: TopicName
    n_frozen: int
    commit: CommitSha
    manifest: FrozenManifest
    replaced_sha256: Digest | None
    removed: tuple[LocalFile, ...]


@dataclass(frozen=True, kw_only=True)
class FreezeFinished:
    """A rerun that committed nothing and only removed the local files a stop had left."""

    topic: TopicName
    in_force_sha256: Digest
    removed: tuple[LocalFile, ...]


# --- Refusals and failures --------------------------------------------------------


class RefusalReason(StrEnum):
    """Why an act stopped before or instead of its work; each has its own fixed wording."""

    BELOW_ESTIMATE = "below-estimate"
    UNPRICED_MODEL = "unpriced-model"
    UNKNOWN_DOCUMENT = "unknown-document"
    COMMIT_OFF_LINE = "commit-off-line"
    BRANCH_NOT_DEFAULT = "branch-not-default"
    NO_STAGING_FILE = "no-staging-file"
    DIGEST_DIFFERS = "digest-differs"
    FEWER_ACCEPTED_THAN_SIZE = "fewer-accepted-than-size"
    DISJOINTNESS = "disjointness"
    UNKNOWN_DROP_ID = "unknown-drop-id"
    STAGING_UNPARSEABLE = "staging-unparseable"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, kw_only=True)
class Refused:
    """A refusal: a closed reason and only numbers, identifiers and paths to name it with.

    The wording is the renderer's, composed from the reason; no field takes a message, so
    an exception's text has nowhere to go. ``usd`` holds amounts (the one typed and the
    one estimated), ``counts`` positions and sizes, ``other_set`` the set a disjointness
    refusal names.
    """

    reason: RefusalReason
    counts: tuple[int, ...] = ()
    usd: tuple[float, ...] = ()
    ids: tuple[Identifier, ...] = ()
    paths: tuple[LocalPath, ...] = ()
    other_set: OtherSet | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reason, RefusalReason):
            raise TypeError("a refusal's reason is a closed reason, never text")


def refusal_for_failure(failure: BaseException) -> Refused:
    """Map any failure inside the span to a closed reason, reading its kind and nothing else.

    ``str(failure)`` is never called: a model's reply, a record's text or a question can
    sit in an exception's message, and this is the only way a failure becomes output.
    """
    if isinstance(failure, KeyboardInterrupt):
        return Refused(reason=RefusalReason.INTERRUPTED)
    return Refused(reason=RefusalReason.FAILED)
