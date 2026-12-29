"""The record of a verdict: one file for each verdict on a candidate, kept for good.

A record lies at ``<topic>/.knotica/verdicts/<id>.json`` on the default branch and holds the
verdict in the published shape, what decided it, who judged and when, and the candidate's fate.
The fate alone changes after the record is first written. The id is a digest of what decided the
verdict, so whoever asks for a verdict on the same things again finds the one already given.

The outcomes are kept as they were judged, never worked out again from the findings: a later
version of the rules must not change what an old record says.

The readers take what the default branch's tip holds, never the checkout, in one listing of the
tree and one batch of files, however many topics are asked for. A file in a record's place that is
no record is never passed by: a commit's verdict is refused beside one, a list names it, and a
topic that holds one has no counts. Git's own failure is a ``GitError``, never an empty answer.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal, NamedTuple

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StrictInt,
    ValidationError,
    model_validator,
)

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.verdict import Finding, Floor, Outcome, Verdict, document, replay_id
from knotica.core.principal import Principal
from knotica.core.vault_layout import VERDICT_RECORDS_FOLDER

if TYPE_CHECKING:
    from knotica.core.vcs import VaultVcs

__all__ = [
    "ComparedReason",
    "ComparedRefusal",
    "DecidedFrom",
    "Fate",
    "MergedFate",
    "SourceSubject",
    "Subject",
    "SwitchState",
    "TopicVerdicts",
    "UncomparedReason",
    "UncomparedRefusal",
    "UnreadableRecord",
    "VerdictRecord",
    "WaitingFate",
    "WorkSubject",
    "misplaced",
    "new_record",
    "read_verdicts",
    "record_unreadable",
    "verdict_by_id",
    "verdict_for_commit",
    "verdict_record_path",
]

SCHEMA_VERSION = 1
_RECORD_SUFFIX = ".json"
_DIGEST_CHARS_IN_AN_ID = 8

#: The state of a topic's floors' switch.
SwitchState = Literal["on", "off"]

#: Why a candidate is refused once its reading was compared with the baseline, and why one is
#: refused with nothing compared. Together they are ``gate_inputs.RefusalReason``.
ComparedReason = Literal[
    "worse", "merge_guarded", "merge_conflicted", "floors_failed", "suggestion_not_approved"
]
UncomparedReason = Literal[
    "floors_failed",
    "evaluation_failed",
    "suggestion_not_approved",
    "merge_guarded",
    "merge_conflicted",
]

_Commit = Annotated[str, Field(pattern=r"^([0-9a-f]{40}|[0-9a-f]{64})$")]
_Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Named = Annotated[str, Field(min_length=1)]


@dataclass(frozen=True)
class DecidedFrom:
    """Everything a verdict follows from: when one of these differs, so may the verdict."""

    commit: str
    wiki_digest: str
    rules_version: int
    switch: SwitchState

    def record_id(self, topic: str) -> str:
        decided = "\0".join((self.commit, self.wiki_digest, str(self.rules_version), self.switch))
        digest = hashlib.sha256(decided.encode()).hexdigest()
        return f"{replay_id(topic, self.commit)}.{digest[:_DIGEST_CHARS_IN_AN_ID]}"


class _Stored(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, allow_inf_nan=False)


# --- what was judged --------------------------------------------------------------------------------


class WorkSubject(_Stored):
    kind: Literal["work"]
    work_item: _Named


class SourceSubject(_Stored):
    kind: Literal["source"]
    suggestion_id: _Named


Subject = WorkSubject | SourceSubject


# --- what became of the candidate -------------------------------------------------------------------


class WaitingFate(_Stored):
    state: Literal["waiting"]


class MergedFate(_Stored):
    state: Literal["merged"]
    scalar: float
    baseline_scalar: float


class ComparedRefusal(_Stored):
    state: Literal["refused"]
    refusal_reason: ComparedReason
    kept_at: _Named
    scalar: float
    baseline_scalar: float


class UncomparedRefusal(_Stored):
    state: Literal["refused"]
    refusal_reason: UncomparedReason
    kept_at: _Named
    scalar: None = None
    baseline_scalar: None = None


Fate = WaitingFate | MergedFate | ComparedRefusal | UncomparedRefusal


# --- the verdict, in the published shape ------------------------------------------------------------


class _FloorShown(_Stored):
    outcome: Outcome
    examined: NonNegativeInt
    findings: tuple[Finding, ...]

    @model_validator(mode="after")
    def _a_failure_is_shown(self) -> _FloorShown:
        found = any(finding.outcome is Outcome.FAILED for finding in self.findings)
        if found != (self.outcome is Outcome.FAILED):
            raise ValueError("a floor fails exactly when one of its findings does")
        return self


class _FloorsShown(_Stored):
    traceability: _FloorShown
    quotations: _FloorShown
    structure: _FloorShown
    source_preservation: _FloorShown


class _PageSizeShown(_Stored):
    page: str
    before_bytes: int | None
    after_bytes: int | None
    lost_share: float
    marked: bool


class _TopicSideShown(_Stored):
    pages_bytes: int
    sources_bytes: int
    ratio: float | None


class _TopicSizeShown(_Stored):
    before: _TopicSideShown | None
    after: _TopicSideShown | None


class _VerdictShown(_Stored):
    topic: _Named
    commit: _Commit
    base: _Commit
    outcome: Outcome
    reason: str
    floors: _FloorsShown
    page_sizes: tuple[_PageSizeShown, ...]
    topic_size: _TopicSizeShown
    not_judged: tuple[str, ...]
    shrink_threshold: float
    rules_version: PositiveInt

    def of(self, floor: Floor) -> _FloorShown:
        shown: _FloorShown = getattr(self.floors, floor.value)
        return shown

    @model_validator(mode="after")
    def _a_failure_names_its_floor(self) -> _VerdictShown:
        found = any(self.of(floor).outcome is Outcome.FAILED for floor in Floor)
        if found != (self.outcome is Outcome.FAILED):
            raise ValueError("a verdict fails exactly when one of its floors does")
        return self


# --- the record -------------------------------------------------------------------------------------


class VerdictRecord(_Stored):
    """One verdict on a candidate as stored. ``verdict.commit`` is the candidate's own commit and
    ``verdict.base`` the default branch's commit it was judged against."""

    schema_version: Annotated[StrictInt, Field(ge=SCHEMA_VERSION, le=SCHEMA_VERSION)]
    id: str
    subject: Annotated[Subject, Field(discriminator="kind")]
    branch: _Named
    wiki_digest: _Sha256
    switch: SwitchState
    build: _Named
    judged_at: AwareDatetime
    judged_by: Principal
    verdict: _VerdictShown
    fate: Fate

    @property
    def decided_from(self) -> DecidedFrom:
        return DecidedFrom(
            self.verdict.commit, self.wiki_digest, self.verdict.rules_version, self.switch
        )

    @property
    def failed_floors(self) -> tuple[Floor, ...]:
        """The floors that failed, in the floors' order."""
        return tuple(floor for floor in Floor if self.verdict.of(floor).outcome is Outcome.FAILED)

    @model_validator(mode="after")
    def _is_named_by_what_decided_it(self) -> VerdictRecord:
        if self.id != self.decided_from.record_id(self.verdict.topic):
            raise ValueError(f"{self.id!r} is not the id of what decided the verdict")
        return self


def new_record(  # noqa: PLR0913 -- the facts of one judgement, each named by the caller
    verdict: Verdict,
    subject: Subject,
    *,
    branch: str,
    wiki_digest: str,
    switch: SwitchState,
    build: str,
    judged_at: datetime,
    judged_by: Principal,
) -> VerdictRecord:
    """The record of ``verdict`` on a candidate that waits.

    ``verdict`` names the candidate's own commit, never a trial merge's. ``judged_by`` is the
    run's principal, whoever commits the record.
    """
    shown = document(verdict)
    del shown["id"]  # a replayed verdict's: the record has its own
    decided = DecidedFrom(verdict.commit, wiki_digest, verdict.rules_version, switch)
    return VerdictRecord(
        schema_version=SCHEMA_VERSION,
        id=decided.record_id(verdict.topic),
        subject=subject,
        branch=branch,
        wiki_digest=wiki_digest,
        switch=switch,
        build=build,
        judged_at=judged_at.astimezone(UTC),
        judged_by=judged_by,
        verdict=_VerdictShown.model_validate_json(json.dumps(shown)),
        fate=WaitingFate(state="waiting"),
    )


def verdict_record_path(topic: str, verdict_id: str) -> str:
    """The vault-relative path of the record ``verdict_id`` of ``topic``."""
    return f"{topic}/{VERDICT_RECORDS_FOLDER}/{verdict_id}{_RECORD_SUFFIX}"


# --- read at the default branch's tip ----------------------------------------------------------------


@dataclass(frozen=True)
class UnreadableRecord:
    """A file in a record's place that this build cannot read as that record."""

    path: str
    reason: str


@dataclass(frozen=True)
class TopicVerdicts:
    """What a topic's folder of verdicts holds: the records, newest first, and what is none."""

    records: tuple[VerdictRecord, ...]
    unreadable: tuple[UnreadableRecord, ...]

    @property
    def by_outcome(self) -> dict[Outcome, int] | None:
        """How many verdicts came to each outcome; ``None``, unknown, beside an unreadable one."""
        if self.unreadable:
            return None
        counted = Counter(record.verdict.outcome for record in self.records)
        return {outcome: counted[outcome] for outcome in Outcome}


def read_verdicts(vcs: VaultVcs, topics: Iterable[str]) -> dict[str, TopicVerdicts]:
    """Every verdict kept on the candidates of each of ``topics``."""
    return _read_where(vcs, topics, lambda _verdict_id: True)


def verdict_by_id(vcs: VaultVcs, topic: str, verdict_id: str) -> VerdictRecord | None:
    """The verdict of that id, or ``None``; ``RECORD_UNREADABLE`` when its file is no record."""
    found = _read_where(vcs, [topic], lambda stored_id: stored_id == verdict_id)[topic]
    return next(iter(_all_readable(found)), None)


def verdict_for_commit(vcs: VaultVcs, topic: str, commit: str) -> VerdictRecord | None:
    """The newest verdict on the candidate ``commit`` (its whole id), or ``None``.

    ``RECORD_UNREADABLE`` when a file named for the commit is no record: it may be the newest.
    """
    named_for_it = f"{replay_id(topic, commit)}."
    found = _read_where(vcs, [topic], lambda stored_id: stored_id.startswith(named_for_it))[topic]
    return next((one for one in _all_readable(found) if one.verdict.commit == commit), None)


def misplaced(record: VerdictRecord, path: str) -> UnreadableRecord | None:
    """What is wrong with ``record`` when it was read at ``path`` and is another verdict's."""
    if verdict_record_path(record.verdict.topic, record.id) == path:
        return None
    return UnreadableRecord(path, f"it holds the verdict {record.id}")


def record_unreadable(record: UnreadableRecord) -> KnoticaError:
    """The one refusal for a record that cannot be read. It never says to remove the file:
    a verdict that is gone would be given again, and one that failed might be missed."""
    return KnoticaError(
        ErrorCode.RECORD_UNREADABLE,
        f"The record of a verdict at {record.path} cannot be read: {record.reason}.",
        fix=f"Restore {record.path} from the vault's history, commit it on the default branch"
        " and call again.",
    )


def _all_readable(found: TopicVerdicts) -> tuple[VerdictRecord, ...]:
    if found.unreadable:
        raise record_unreadable(found.unreadable[0])
    return found.records


def _read_where(
    vcs: VaultVcs, topics: Iterable[str], wanted: Callable[[str], bool]
) -> dict[str, TopicVerdicts]:
    """What each topic keeps under the ids that are ``wanted``."""
    entries = vcs.tree_entries(vcs.ref_sha(vcs.default_ref()))
    asked = dict.fromkeys(topics)
    stored = {
        place: entry
        for path, entry in entries.items()
        if (place := _record_place(path)) and place.topic in asked and wanted(place.verdict_id)
    }
    contents = vcs.read_objects(
        entry.object_id for entry in stored.values() if entry.kind == "file"
    )
    read = [
        (place.topic, _parsed(place, contents.get(entry.object_id)))
        for place, entry in stored.items()
    ]
    return {topic: _in_order(one for its, one in read if its == topic) for topic in asked}


class _Place(NamedTuple):
    topic: str
    verdict_id: str


def _record_place(path: str) -> _Place | None:
    """Which verdict's record belongs at ``path``, or ``None`` when no record does."""
    topic, _, below = path.partition("/")
    folder, _, name = below.rpartition("/")
    if folder != VERDICT_RECORDS_FOLDER or not name.endswith(_RECORD_SUFFIX):
        return None
    return _Place(topic, name.removesuffix(_RECORD_SUFFIX))


def _parsed(place: _Place, content: bytes | None) -> VerdictRecord | UnreadableRecord:
    path = verdict_record_path(*place)
    if content is None:
        return UnreadableRecord(path, "it is a link, or git has lost it")
    try:
        record = VerdictRecord.model_validate_json(content)
    except ValidationError as error:
        fault = error.errors(include_input=False, include_url=False, include_context=False)[0]
        where = ".".join(map(str, fault["loc"])) or "the file"
        return UnreadableRecord(path, f"{where} is not as this build reads it ({fault['type']})")
    return misplaced(record, path) or record


def _in_order(found: Iterable[VerdictRecord | UnreadableRecord]) -> TopicVerdicts:
    every = tuple(found)
    records = [one for one in every if isinstance(one, VerdictRecord)]
    return TopicVerdicts(
        tuple(sorted(records, key=lambda record: (record.judged_at, record.id), reverse=True)),
        tuple(one for one in every if isinstance(one, UnreadableRecord)),
    )
