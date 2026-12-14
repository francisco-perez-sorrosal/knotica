"""The canary's freeze: one commit of the set a person signed, then the local files go.

:func:`preview` is the summary the person signs, read from the staging file a generation
left. :func:`freeze` decides in this order and writes nothing until the last step. First, a
rerun: when the canary in force has the confirmed digest as its ``sha256`` and either no staging
file remains or the staged set's digest is the confirmed one, an earlier freeze committed and
stopped before its removal, so nothing is committed and whichever local files remain are
removed. Then a refusal, each a closed value that names counts, digests and ids and never a
text: no staging file, a staging file that does not parse, a ``--drop`` that names no candidate,
a set that cannot be stored as signed, a digest other than the staged set's, fewer accepted
candidates than the size, and a question equal, up to case and punctuation, to another of the
set, to a golden or trainset question or, when the freeze replaces a canary, to one of the
canary in force. Otherwise the freeze is ONE ``canary-freeze`` transaction that writes
``canary.jsonl`` and ``MANIFEST.json`` and appends its log entry; only after that commit are the
local files removed, so a stop between the two leaves a canary a rerun finishes.

The text stored, its ids and its digests are :mod:`~knotica.evals.canary.signing`'s: this
module computes none of them, so what is written is what the digest signed. The vault's
writer refuses the commit to a principal that is not a person, whatever called this. Nothing
here prints; a caller turns these typed values into output.
"""

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import PurePath
from typing import ClassVar, Literal, assert_never

from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import body_sha256
from knotica.core.records.qa import question_digest
from knotica.core.scrub import scrub as writers_scrub
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.output import (
    FreezeFinished,
    FreezePreview,
    Frozen,
    FrozenManifest,
    Act,
    Refused,
    RefusalReason,
    TopicName,
    falls_short,
)
from knotica.evals.canary.seal import (
    CandidateId,
    CanaryPresence,
    CanaryQuestion,
    CommitSha,
    Digest,
    NoCanary,
    OtherSet,
    OtherSets,
    canary_in_force,
    canary_manifest_path,
    canary_set_path,
    other_sets_held,
)
from knotica.evals.canary.seal import Frozen as FrozenCanary
from knotica.evals.canary.signing import (
    Provenance,
    Scrub,
    UnknownDropIdError,
    UnstorableSetError,
    generated,
    stored_body,
    stored_members,
    summarise,
)
from knotica.evals.canary.staging import StagingError, StagingFile, read_staging, remove_files
from knotica.evals.canary.summary import GenerationSummary
from knotica.store import VaultStore

__all__ = [
    "DigestDiffers",
    "EqualTo",
    "FewerAccepted",
    "FreezeRefusal",
    "FreezeRefusalReason",
    "NoStagingFile",
    "NotDisjoint",
    "StagingUnparseable",
    "UnknownDropIds",
    "Unstorable",
    "freeze",
    "preview",
    "refusal_value",
]

#: The manifest's ``source``: the set was written by a generation and signed by a person.
_MANIFEST_SOURCE: Literal["canary-generation"] = "canary-generation"
#: The manifest's ``split``; the loader refuses any other, which a test pins by loading what is written.
_SPLIT: Literal["canary"] = "canary"


# --- What a freeze refuses --------------------------------------------------------------


class FreezeRefusalReason(StrEnum):
    """Why a freeze or its preview stopped, before writing anything. Closed."""

    NO_STAGING_FILE = "no-staging-file"
    STAGING_UNPARSEABLE = "staging-unparseable"
    UNKNOWN_DROP_ID = "unknown-drop-id"
    UNSTORABLE_SET = "unstorable-set"
    DIGEST_DIFFERS = "digest-differs"
    FEWER_ACCEPTED_THAN_SIZE = "fewer-accepted-than-size"
    DISJOINTNESS = "disjointness"


class EqualTo(StrEnum):
    """What a staged question equals, in the order the freeze looks: its own set first."""

    ITSELF = "itself"
    GOLDEN = "golden"
    TRAINSET = "trainset"
    CANARY_IN_FORCE = "canary-in-force"


@dataclass(frozen=True)
class NoStagingFile:
    """No generation has left a staging file for this topic."""

    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.NO_STAGING_FILE


@dataclass(frozen=True)
class StagingUnparseable:
    """The staging file's ``line`` does not parse; nothing on it is held."""

    line: int
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.STAGING_UNPARSEABLE


@dataclass(frozen=True)
class UnknownDropIds:
    """``--drop`` ids that no candidate has, in the order given."""

    ids: tuple[CandidateId, ...]
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.UNKNOWN_DROP_ID


@dataclass(frozen=True)
class Unstorable:
    """The would-be set cannot be stored as signed (see ``signing.UnstorableSetError``)."""

    rescrubbed: bool
    repeated_questions: int
    repeated_ids: int
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.UNSTORABLE_SET


@dataclass(frozen=True)
class DigestDiffers:
    """The digest confirmed is not the one the staged set, with these drops, has."""

    confirmed: Digest
    staged: Digest
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.DIGEST_DIFFERS


@dataclass(frozen=True)
class FewerAccepted:
    """Fewer candidates are accepted, once the drops are applied, than the size asks for."""

    accepted: int
    size: int
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.FEWER_ACCEPTED_THAN_SIZE


@dataclass(frozen=True)
class NotDisjoint:
    """``count`` of the staged questions are equal to a question of ``equal_to``.

    ``candidates`` are the ids of those questions' candidates, which a person can drop by id; a
    question's text is never held. They are not part of what two refusals are compared by.
    """

    equal_to: EqualTo
    count: int
    candidates: tuple[CandidateId, ...] = field(default=(), compare=False)
    reason: ClassVar[FreezeRefusalReason] = FreezeRefusalReason.DISJOINTNESS

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError("a disjointness refusal counts at least one question")


FreezeRefusal = (
    NoStagingFile
    | StagingUnparseable
    | UnknownDropIds
    | Unstorable
    | DigestDiffers
    | FewerAccepted
    | NotDisjoint
)


# --- The two entry points ---------------------------------------------------------------


def preview(
    store: VaultStore,
    topic: str,
    drops: Collection[CandidateId],
    provenance: Provenance,
    *,
    scrub: Scrub = writers_scrub,
) -> FreezePreview | FreezeRefusal:
    """The summary a person signs for ``topic``'s staging file with ``drops`` applied; writes nothing.

    ``provenance`` is who stored every eligible record, as :func:`signing.summarise` takes it.
    The ``drops`` come back as the command line repeats them: each once, in the order given.
    ``blocked`` of the preview holds every reason the freeze would refuse this set for, from the
    function the freeze itself runs, so a command is offered only for a set that can be frozen.
    """
    staging = _read(store, topic)
    if not isinstance(staging, StagingFile):
        return staging
    try:
        summary = summarise(staging, drops, provenance, scrub)
    except (UnknownDropIdError, UnstorableSetError) as error:
        return _refusal_of(error)
    others = other_sets_held(store, topic)
    in_force = canary_in_force(store, topic, others)
    blocked = _refusals_of_members(_Signed(staging, tuple(drops), scrub), in_force, others)
    return FreezePreview(
        topic=TopicName(topic),
        summary=summary,
        drops=tuple(dict.fromkeys(drops)),
        blocked=tuple(refusal_value(refusal, topic, in_force) for refusal in blocked),
    )


def freeze(
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    *,
    confirmed: Digest,
    drops: Collection[CandidateId],
    provenance: Provenance,
    principal: Principal,
    today: date,
    scrub: Scrub = writers_scrub,
) -> Frozen | FreezeFinished | FreezeRefusal:
    """Freeze ``topic``'s staged set as the canary, if ``confirmed`` is the digest it would store.

    ``today`` is the manifest's version. Raises ``KnoticaError`` (``ACCESS_DENIED``) from the
    vault's writer for a ``principal`` that is not a person, before anything is written; the
    rerun commits nothing and so never reaches the writer. Everything else this module can say
    about the staged set is a returned refusal.
    """
    others = other_sets_held(store, topic)
    in_force = canary_in_force(store, topic, others)
    staging = _read(store, topic)
    if isinstance(staging, StagingUnparseable):
        return staging
    signed = None if isinstance(staging, NoStagingFile) else _Signed(staging, tuple(drops), scrub)
    finished = _finished(store, topic, in_force, confirmed, signed)
    if finished is not None:
        return finished
    if signed is None:
        return NoStagingFile()
    refusal = _refusal_before_commit(signed, in_force, others, confirmed)
    if refusal is not None:
        return refusal
    return _commit(store, vault_root, topic, signed, in_force, provenance, principal, today)


# --- The rerun, the refusals and the commit ---------------------------------------------


@dataclass(frozen=True)
class _Signed:
    """The staged set with the person's drops: the one thing a digest is taken over."""

    staging: StagingFile
    drops: tuple[CandidateId, ...]
    scrub: Scrub

    def digest(self) -> Digest | UnknownDropIds | Unstorable:
        try:
            return Digest(body_sha256(stored_body(self.staging, self.drops, self.scrub)))
        except (UnknownDropIdError, UnstorableSetError) as error:
            return _refusal_of(error)

    def members(self) -> tuple[CanaryQuestion, ...]:
        return stored_members(self.staging, self.drops, self.scrub)


def _finished(
    store: VaultStore,
    topic: str,
    in_force: CanaryPresence,
    confirmed: Digest,
    signed: _Signed | None,
) -> FreezeFinished | None:
    """The rerun of a freeze that committed and stopped before its removal, or None when it is not one."""
    manifest = _sealed_manifest(in_force, confirmed)
    if manifest is None or (signed is not None and signed.digest() != confirmed):
        return None
    return FreezeFinished(
        topic=TopicName(topic), manifest=manifest, removed=remove_files(store, topic)
    )


def _sealed_manifest(in_force: CanaryPresence, confirmed: Digest) -> FrozenManifest | None:
    """The in-force canary's manifest when its seal is the digest confirmed and a freeze wrote it."""
    if not isinstance(in_force, FrozenCanary) or in_force.manifest.sha256 != confirmed:
        return None
    manifest = in_force.manifest
    try:
        version = date.fromisoformat(manifest.version)
    except ValueError:
        return None
    if manifest.source != _MANIFEST_SOURCE:
        return None
    return FrozenManifest(
        sha256=Digest(manifest.sha256),
        version=version,
        source=_MANIFEST_SOURCE,
        split=_SPLIT,
        size=manifest.size,
    )


def _refusal_before_commit(
    signed: _Signed, in_force: CanaryPresence, others: OtherSets, confirmed: Digest
) -> FreezeRefusal | None:
    """The first reason, in the order the freeze states them, that the staged set is not frozen."""
    staged = signed.digest()
    if not isinstance(staged, str):
        return staged
    if staged != confirmed:
        return DigestDiffers(confirmed=confirmed, staged=staged)
    refusals = _refusals_of_members(signed, in_force, others)
    return refusals[0] if refusals else None


def _refusals_of_members(
    signed: _Signed, in_force: CanaryPresence, others: OtherSets
) -> tuple[FreezeRefusal, ...]:
    """Every reason, in the order the freeze states them, that the set these drops leave is refused.

    The one place that says it: the freeze commits only when it is empty, and the preview, which
    asks it too, offers a command to freeze the set only when it is. A set that cannot be read as
    signed (an unknown drop, one the writer cannot store) has no members to judge and is that
    refusal alone.
    """
    staged = signed.digest()
    if not isinstance(staged, str):
        return (staged,)
    members = signed.members()
    short = (
        (FewerAccepted(accepted=len(members), size=signed.staging.size),)
        if falls_short(len(members), signed.staging.size)
        else ()
    )
    return (*short, *_not_disjoint(members, in_force, others))


def _not_disjoint(
    members: Sequence[CanaryQuestion], in_force: CanaryPresence, others: OtherSets
) -> tuple[NotDisjoint, ...]:
    """Each set the staged questions equal, itself first, and which candidates do, judged by digests alone."""
    digests = [question_digest(member.question) for member in members]
    seen: set[Digest] = set()
    repeats: list[CandidateId] = []
    for member, digest in zip(members, digests, strict=True):
        if digest in seen:
            repeats.append(member.id)
        seen.add(digest)
    held_by_canary = (
        frozenset(in_force.manifest.question_digests)
        if isinstance(in_force, FrozenCanary)
        else frozenset[Digest]()
    )
    found = [NotDisjoint(EqualTo.ITSELF, len(repeats), tuple(repeats))] if repeats else []
    for equal_to, held in (
        (EqualTo.GOLDEN, others.golden),
        (EqualTo.TRAINSET, others.trainset),
        (EqualTo.CANARY_IN_FORCE, held_by_canary),
    ):
        equal = tuple(
            member.id for member, digest in zip(members, digests, strict=True) if digest in held
        )
        if equal:
            found.append(NotDisjoint(equal_to, len(equal), equal))
    return tuple(found)


def _commit(
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    signed: _Signed,
    in_force: CanaryPresence,
    provenance: Provenance,
    principal: Principal,
    today: date,
) -> Frozen:
    """Write the two files and the log entry in one commit, then remove the local files."""
    members = signed.members()
    body = stored_body(signed.staging, signed.drops, signed.scrub)
    digest = Digest(body_sha256(body))
    summary = summarise(signed.staging, signed.drops, provenance, signed.scrub)
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.CANARY_FREEZE,
        topic,
        _title(len(members), digest),
        principal=principal,
    ) as transaction:
        transaction.write(canary_set_path(topic), body)
        transaction.write(
            canary_manifest_path(topic), _manifest_text(digest, today, members, summary)
        )
    removed = remove_files(store, topic)
    return Frozen(
        topic=TopicName(topic),
        n_frozen=len(members),
        commit=CommitSha(transaction.result.commit_sha),
        manifest=FrozenManifest(
            sha256=digest,
            version=today,
            source=_MANIFEST_SOURCE,
            split=_SPLIT,
            size=len(members),
        ),
        replaced_sha256=_replaced(in_force),
        removed=removed,
    )


def _title(size: int, digest: Digest) -> str:
    """The commit subject's and the log entry's title: the size and the digest, nothing of a question."""
    noun = "question" if size == 1 else "questions"
    return f"freeze canary: {size} {noun}, digest {digest}"


def _manifest_text(
    digest: Digest, today: date, members: Sequence[CanaryQuestion], summary: GenerationSummary
) -> str:
    """``MANIFEST.json``: the five fields, the digests of the stored questions and the summary signed."""
    payload = {
        "sha256": digest,
        "version": today.isoformat(),
        "source": _MANIFEST_SOURCE,
        "split": _SPLIT,
        "size": len(members),
        "question_digests": sorted(question_digest(member.question) for member in members),
        "generated": generated(summary),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _replaced(in_force: CanaryPresence) -> Digest | None:
    """The seal of the canary this freeze replaces, when its manifest can be read."""
    manifest = None if isinstance(in_force, NoCanary) else in_force.manifest
    return None if manifest is None else Digest(manifest.sha256)


def _read(store: VaultStore, topic: str) -> StagingFile | NoStagingFile | StagingUnparseable:
    try:
        staging = read_staging(store, topic)
    except StagingError as error:
        return StagingUnparseable(line=error.line_number)
    return NoStagingFile() if staging is None else staging


def _refusal_of(error: UnknownDropIdError | UnstorableSetError) -> UnknownDropIds | Unstorable:
    if isinstance(error, UnknownDropIdError):
        return UnknownDropIds(ids=error.ids)
    return Unstorable(
        rescrubbed=error.rescrubbed,
        repeated_questions=error.repeated_questions,
        repeated_ids=error.repeated_ids,
    )


def refusal_value(refusal: FreezeRefusal, topic: str, in_force: CanaryPresence) -> Refused:
    """The closed value the renderer words, for one reason the freeze or its preview found."""
    named = TopicName(topic)
    match refusal:
        case NoStagingFile():
            held = _sealed_by(in_force) if isinstance(in_force, FrozenCanary) else ()
            return Refused(reason=RefusalReason.NO_STAGING_FILE, topic=named, ids=held)
        case StagingUnparseable(line=line):
            return Refused(reason=RefusalReason.STAGING_UNPARSEABLE, topic=named, counts=(line,))
        case UnknownDropIds(ids=ids):
            return Refused(reason=RefusalReason.UNKNOWN_DROP_ID, ids=ids)
        case Unstorable():
            return Refused(reason=RefusalReason.UNSTORABLE_SET, act=Act.FREEZE)
        case DigestDiffers(confirmed=confirmed, staged=staged):
            return Refused(reason=RefusalReason.DIGEST_DIFFERS, ids=(confirmed, staged))
        case FewerAccepted(accepted=accepted, size=size):
            return Refused(reason=RefusalReason.FEWER_ACCEPTED_THAN_SIZE, counts=(accepted, size))
        case NotDisjoint(equal_to=EqualTo.CANARY_IN_FORCE, count=count, candidates=ids):
            return Refused(
                reason=RefusalReason.DISJOINTNESS,
                ids=_sealed_by(in_force),
                counts=(count,),
                candidates=ids,
            )
        case NotDisjoint(equal_to=equal_to, count=count, candidates=ids):
            return Refused(
                reason=RefusalReason.DISJOINTNESS,
                other_set=OtherSet(equal_to.value),
                counts=(count,),
                candidates=ids,
            )
        case _:
            assert_never(refusal)


def _sealed_by(in_force: CanaryPresence) -> tuple[Digest, ...]:
    """The seal of the canary in force, when its manifest can be read; none when it cannot."""
    manifest = None if isinstance(in_force, NoCanary) else in_force.manifest
    return () if manifest is None else (Digest(manifest.sha256),)
