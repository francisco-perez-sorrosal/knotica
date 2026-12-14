"""What a canary act lets out of its process: the act's closed output values and their one renderer.

A canary act's result is one of the closed values below, a look's
(:mod:`~knotica.evals.canary.look_output`) or an adoption's
(:mod:`~knotica.evals.canary.alarm_tables`), printed by :func:`render` and by nothing else
(layouts in ``tables``, ``look_tables`` and ``alarm_tables``, sentences in
:mod:`~knotica.evals.canary.refusals`), whose fields are numbers, bools, closed literals, closed
sets and the newtypes of :data:`IDENTIFIERS`, never a bare ``str`` (a census test fails on one).
A failure inside the act's span reaches the output only as :func:`refusal_for_failure`'s closed
reason, never as its text. The span itself, which closes logging, warnings and both standard
streams for the whole act, is :func:`knotica.evals.canary.quiet.sealed_channels`; the summary a
person signs is built from the types of :mod:`knotica.evals.canary.summary`.
"""

import json
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Literal, NamedTuple

import knotica.evals.canary.alarm_tables as alarm_tables
from knotica.evals.canary.alarm_tables import VaultRef as VaultRef
from knotica.evals.canary.look_output import JSON_SCHEMA_VERSION, LOOK_IDENTIFIERS, LookOutput
from knotica.evals.canary.look_tables import look_printed, unawaited_note as unawaited_note

# Names spelled ``as`` themselves are re-exported: other modules import them from here.
from knotica.evals.canary.refusals import (
    Act as Act,
    BranchName as BranchName,
    CanaryChanged,
    CommitFailure,
    LocalPath as LocalPath,
    RefusalReason as RefusalReason,
    TopicName as TopicName,
    VaultName as VaultName,
    check_names,
    freeze_obstacle,
    refusal,
    run_notes,
    unreadable_notice,
)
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
    UnloadableReason,
    sheet_path,
)
from knotica.evals.canary.tables import (
    freeze_command,
    freeze_preview,
    freeze_rerun,
    falls_short as falls_short,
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
        VaultName,
        *LOOK_IDENTIFIERS,
        alarm_tables.Sentence,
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
    vault: VaultRef | None = None


@dataclass(frozen=True, kw_only=True)
class GenerationDone:
    """A confirmed generation's end: its summary, where its review sheet lies and the amount confirmed."""

    topic: TopicName
    summary: GenerationSummary
    sheet: LocalPath
    confirmed_usd: float
    unreadable_canary: UnloadableReason | None = None
    vault: VaultRef | None = None


def sheet_location(vault_root: Path, topic: TopicName) -> LocalPath:
    """Where a topic's review sheet lies on this disk, as the person is told."""
    return LocalPath(str(vault_root / sheet_path(topic)))


@dataclass(frozen=True, kw_only=True)
class FreezePreview:
    """The summary a person signs, and the ``--drop`` ids the command that freezes it repeats.

    ``blocked`` holds every reason the freeze would refuse this set, in the order it states
    them; with any, there is no command that freezes it, and the preview prints none.
    """

    topic: TopicName
    summary: GenerationSummary
    drops: tuple[CandidateId, ...]
    blocked: tuple["Refused", ...] = ()
    vault: VaultRef | None = None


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
    vault: VaultRef | None = None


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
    refusal names, ``unloadable`` why the canary in force cannot be read, ``commit_failure``
    why the vault would not take a look's record, ``candidates`` the staged candidates a
    disjointness refusal counts (to drop by id), ``act`` the act the few sentences that differ
    by act are for, ``vault`` the vault the act ran on. ``ids`` are named in the order the reason's
    sentence names them, and a value that does not hold what its reason's sentence names is
    refused when it is built, never when it is printed.
    """

    reason: RefusalReason
    topic: TopicName | None = None
    counts: tuple[int, ...] = ()
    usd: tuple[float, ...] = ()
    ids: tuple[Identifier, ...] = ()
    paths: tuple[LocalPath, ...] = ()
    other_set: OtherSet | None = None
    unloadable: UnloadableReason | None = None
    commit_failure: CommitFailure | None = None
    candidates: tuple[CandidateId, ...] = ()
    act: Act | None = None
    vault: VaultRef | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reason, RefusalReason):
            raise TypeError("a refusal's reason is a closed reason, never text")
        check_names(self)


def refusal_for_failure(failure: BaseException, act: Act | None = None) -> Refused:
    """Map any failure inside the span to a closed reason, reading its kind and nothing else.

    ``str(failure)`` is never called: a model's reply, a record's text or a question can
    sit in an exception's message, and this is the only way a failure becomes output.
    """
    if isinstance(failure, KeyboardInterrupt):
        return Refused(reason=RefusalReason.INTERRUPTED)
    if isinstance(failure, CanaryChanged):
        return Refused(reason=RefusalReason.CANARY_CHANGED)
    return Refused(reason=RefusalReason.FAILED, act=act)


# --- The one renderer ---------------------------------------------------------------------

_GenerationOutput = GenerationPreview | GenerationDone | FreezePreview | Frozen | FreezeFinished
#: What an act's result may be, and so what :func:`render` accepts.
ActOutput = _GenerationOutput | Refused | LookOutput | alarm_tables.AdoptionOutput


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
    if isinstance(value, alarm_tables.ADOPTION_VALUES):
        return Printed("", alarm_tables.adoption_printed(value))
    match value:
        case GenerationPreview():
            document = {**_preview_object(value), **_vault_object(value.vault)}
            notice = unreadable_notice(value.unreadable_canary)
            return Printed(_data(document, generation_preview(value), as_json), notice)
        case GenerationDone():
            document = {
                **summary_object(value.summary, preview=False),
                "sheet_path": value.sheet,
                **_vault_object(value.vault),
            }
            return Printed(_data(document, generation_run(value), as_json), run_notes(value))
        case FreezePreview():
            document = {
                **summary_object(value.summary, preview=True),
                "confirm": None if value.blocked else freeze_command(value),
                "would_refuse": [blocked.reason.value for blocked in value.blocked],
                **_vault_object(value.vault),
            }
            table = freeze_preview(value, [freeze_obstacle(blocked) for blocked in value.blocked])
            return Printed(_data(document, table, as_json), "")
        case Frozen():
            return Printed(_data(_freeze_object(value), freeze_run(value), as_json), "")
        case FreezeFinished():
            return Printed(_data(_freeze_object(value), freeze_rerun(value), as_json), "")
        case Refused():
            return Printed("", refusal(value))
        case _:
            return Printed(*look_printed(value, as_json))


def _data(document: dict[str, object], table: str, as_json: bool) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) if as_json else table


def _vault_object(vault: VaultRef | None) -> dict[str, object]:
    """The vault a preview was made on, as one additive key; none when the caller did not say."""
    if vault is None:
        return {}
    return {"vault": {"name": vault.name, "path": vault.path, "chosen_by": vault.chosen_by}}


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


def summary_object(summary: GenerationSummary, *, preview: bool) -> dict[str, object]:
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
