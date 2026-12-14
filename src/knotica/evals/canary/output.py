"""What a canary act lets out of its process: the act's closed output values.

A canary act's result is one of the closed values below, whose fields are numbers, bools,
closed literals, closed sets and the newtypes of :data:`IDENTIFIERS`, never a bare
``str`` (a census test fails on one). A failure inside the act's span reaches the output
only as :func:`refusal_for_failure`'s closed reason, never as its text. The span itself,
which closes logging, warnings and both standard streams for the whole act, is
:func:`knotica.evals.canary.quiet.sealed_channels`; the summary a person signs, one of the
values a result holds, is built from the types of :mod:`knotica.evals.canary.summary`.

What the span cannot close is stated in ``quiet``. The newtypes are held by the type
checker and the census; the closed sets and a refusal's reason, when a value is built.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal, NewType

from knotica.evals.canary.seal import (
    SHEET_FILENAME,
    STAGING_FILENAME,
    CandidateId,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    OtherSet,
    Seed,
)
from knotica.evals.canary.summary import GenerationSummary, ModelName, ModelPair, PrincipalId


# --- Identifiers ------------------------------------------------------------------

#: A topic's name, as the person typed it on the command line.
TopicName = NewType("TopicName", str)
#: A git branch's name.
BranchName = NewType("BranchName", str)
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
