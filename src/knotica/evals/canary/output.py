"""What a canary act lets out of its process: the act's closed output values and their one renderer.

A canary act's result is one of the closed values below, printed by :func:`render` and by
nothing else (its layouts are :mod:`knotica.evals.canary.tables`', its refusals'
sentences :mod:`knotica.evals.canary.refusals`'), whose fields are numbers, bools, closed literals, closed sets and the newtypes of :data:`IDENTIFIERS`, never a bare
``str`` (a census test fails on one). A failure inside the act's span reaches the output
only as :func:`refusal_for_failure`'s closed reason, never as its text. The span itself,
which closes logging, warnings and both standard streams for the whole act, is
:func:`knotica.evals.canary.quiet.sealed_channels`; the summary a person signs, one of the
values a result holds, is built from the types of :mod:`knotica.evals.canary.summary`.

What the span cannot close is stated in ``quiet``. The newtypes are held by the type
checker and the census; the closed sets and a refusal's reason, when a value is built.
"""

import json
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Literal, NamedTuple, NewType, assert_never

from knotica.evals.canary.refusals import RefusalReason, check_names, refusal, unreadable_notice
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
    UnloadableReason,
    sheet_path,
)
from knotica.evals.canary.tables import (
    freeze_command,
    freeze_preview,
    freeze_rerun,
    freeze_run,
    generation_preview,
    generation_run,
    git_ref,
)
from knotica.evals.canary.summary import (
    GenerationSummary,
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
)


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
    ref_named: bool
    size: int
    target: int
    seed_drawn: bool
    excluded_documents: tuple[DocumentKey, ...]
    eligible_records: int
    eligible_documents: int
    models: ModelPair
    ceilings: Ceilings
    estimate: Estimate
    unreadable_canary: UnloadableReason | None = None


@dataclass(frozen=True, kw_only=True)
class GenerationDone:
    """A confirmed generation's end: its summary, where its review sheet lies and the amount confirmed."""

    topic: TopicName
    summary: GenerationSummary
    sheet: LocalPath
    confirmed_usd: float
    unreadable_canary: UnloadableReason | None = None


def sheet_location(vault_root: Path, topic: TopicName) -> LocalPath:
    """Where a topic's review sheet lies on this disk, as the person is told."""
    return LocalPath(str(vault_root / sheet_path(topic)))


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
    manifest: FrozenManifest
    removed: tuple[LocalFile, ...]


# --- Refusals and failures --------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Refused:
    """A refusal: a closed reason and only numbers, identifiers and paths to name it with.

    The wording is ``refusals``', composed from the reason; no field takes a message, so an
    exception's text has nowhere to go. ``usd`` holds amounts (the one typed and the
    one estimated), ``counts`` positions and sizes, ``other_set`` the set a disjointness
    refusal names, ``unloadable`` why the canary in force cannot be read. ``ids`` are named
    in the order the reason's sentence names them, and a value that does not hold what its
    reason's sentence names is refused when it is built, never when it is printed.
    """

    reason: RefusalReason
    topic: TopicName | None = None
    counts: tuple[int, ...] = ()
    usd: tuple[float, ...] = ()
    ids: tuple[Identifier, ...] = ()
    paths: tuple[LocalPath, ...] = ()
    other_set: OtherSet | None = None
    unloadable: UnloadableReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reason, RefusalReason):
            raise TypeError("a refusal's reason is a closed reason, never text")
        check_names(self)


def refusal_for_failure(failure: BaseException) -> Refused:
    """Map any failure inside the span to a closed reason, reading its kind and nothing else.

    ``str(failure)`` is never called: a model's reply, a record's text or a question can
    sit in an exception's message, and this is the only way a failure becomes output.
    """
    if isinstance(failure, KeyboardInterrupt):
        return Refused(reason=RefusalReason.INTERRUPTED)
    return Refused(reason=RefusalReason.FAILED)


# --- The one renderer ---------------------------------------------------------------------

#: What an act's result may be, and so what :func:`render` accepts.
ActOutput = GenerationPreview | GenerationDone | FreezePreview | Frozen | FreezeFinished | Refused
#: The schema version every ``--json`` object of a canary act carries.
JSON_SCHEMA_VERSION = 1


class Printed(NamedTuple):
    """What an act prints: data for standard output, messages for standard error.

    No trailing newline on either; an empty string is nothing to print.
    """

    stdout: str
    stderr: str


def render(value: ActOutput, as_json: bool) -> Printed:
    """Everything a canary act prints, from one closed value: a table, or one JSON object with ``--json``.

    A refusal is a message and goes to standard error either way; data goes to standard
    output. Nothing here reads a model, a vault or a command line.
    """
    match value:
        case GenerationPreview():
            document = _preview_object(value)
            notice = unreadable_notice(value.unreadable_canary)
            return Printed(_data(document, generation_preview(value), as_json), notice)
        case GenerationDone():
            document = {
                **_summary_object(value.summary, preview=False),
                "sheet_path": value.sheet,
            }
            table = generation_run(value)
            return Printed(_data(document, table, as_json), _run_notes(value))
        case FreezePreview():
            document = {
                **_summary_object(value.summary, preview=True),
                "confirm": freeze_command(value),
            }
            return Printed(_data(document, freeze_preview(value), as_json), "")
        case Frozen():
            return Printed(_data(_freeze_object(value), freeze_run(value), as_json), "")
        case FreezeFinished():
            return Printed(_data(_freeze_object(value), freeze_rerun(value), as_json), "")
        case Refused():
            return Printed("", refusal(value))
        case _:
            assert_never(value)


def _run_notes(done: GenerationDone) -> str:
    """What a run says on standard error: a canary left unread, then why it stopped short, if it did."""
    stopped = done.summary.stopped_by
    stop = "" if stopped is StoppedBy.TARGET else f"Stopped: {stopped}"
    return "\n".join(line for line in (unreadable_notice(done.unreadable_canary), stop) if line)


def _data(document: dict[str, object], table: str, as_json: bool) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) if as_json else table


def _preview_object(preview: GenerationPreview) -> dict[str, object]:
    ceilings = preview.ceilings
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": True,
        "topic": preview.topic,
        "corpus_ref": git_ref(preview.corpus_ref),
        "size": preview.size,
        "target": preview.target,
        "seed_drawn": preview.seed_drawn,
        "excluded_documents": list(preview.excluded_documents),
        "eligible_records": preview.eligible_records,
        "eligible_documents": preview.eligible_documents,
        "models": _models(preview.models),
        "max_output_tokens": {
            "generator": ceilings.generator,
            "criteria_review": ceilings.criteria_review,
            "overlap_review": ceilings.overlap_review,
        },
        "candidates_priced": preview.estimate.candidates_priced,
        "estimated_usd": preview.estimate.usd,
        "estimate_basis": preview.estimate.basis,
    }


def _freeze_object(done: Frozen | FreezeFinished) -> dict[str, object]:
    """C-4's one object: a freeze that committed, or the rerun that only removed what a stop left."""
    commit: CommitSha | None
    replaced: Digest | None
    match done:
        case Frozen():
            committed, n_frozen, commit, replaced = (
                True,
                done.n_frozen,
                done.commit,
                done.replaced_sha256,
            )
        case FreezeFinished():
            committed, n_frozen, commit, replaced = False, done.manifest.size, None, None
    manifest = done.manifest
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": False,
        "topic": done.topic,
        "committed": committed,
        "n_frozen": n_frozen,
        "commit_sha": commit,
        "manifest": {
            "sha256": manifest.sha256,
            "version": manifest.version.isoformat(),
            "source": manifest.source,
            "split": manifest.split,
            "size": manifest.size,
        },
        "replaced_sha256": replaced,
        "removed": list(done.removed),
    }


def _models(models: ModelPair) -> dict[str, str]:
    return {"generator": models.generator, "reviewer": models.reviewer}


def _principal(ref: PrincipalRef) -> dict[str, str | None]:
    return {"kind": ref.kind, "id": ref.id}


def _summary_object(summary: GenerationSummary, *, preview: bool) -> dict[str, object]:
    """The summary a person signs, in the order and the names the contract fixes."""
    held = summary.excluded_in_force
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": preview,
        "principal": _principal(summary.principal),
        "corpus_ref": git_ref(summary.corpus_ref),
        "seed": summary.seed,
        "seed_drawn": summary.seed_drawn,
        "size": summary.size,
        "candidates": summary.candidates,
        "accepted": summary.accepted,
        "dropped": summary.dropped,
        "by_reason": {reason.value: summary.by_reason[reason] for reason in DropReason},
        "coverage": {
            key: {
                "eligible": entry.eligible,
                "candidates": entry.candidates,
                "accepted": entry.accepted,
                "in_set": entry.in_set,
                "stored_by": [
                    {
                        "principal": _principal(stored.principal),
                        "date": stored.date.isoformat(),
                        "records": stored.records,
                    }
                    for stored in entry.stored_by
                ],
            }
            for key, entry in summary.coverage.items()
        },
        "excluded_documents": list(summary.excluded_documents),
        "excluded_in_force": None
        if held is None
        else {"sha256": held.sha256, "records": held.records},
        "flags": {flag.value: list(summary.flags[flag]) for flag in Flag},
        "models": _models(summary.models),
        "stopped_by": summary.stopped_by.value,
        "spent_usd": summary.spent_usd,
        "scrubbed": summary.scrubbed,
        "digest": summary.digest,
    }
