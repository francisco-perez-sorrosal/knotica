"""The record of a verdict: one file for each verdict on a candidate, kept for good.

A record lies at ``<topic>/.knotica/verdicts/<id>.json`` on the default branch and holds the
verdict in the published shape, what decided it, who judged and when, and the candidate's fate.
The fate alone changes after the record is first written. The id is a digest of what decided the
verdict, so whoever asks for a verdict on the same things again finds the one already given.

The outcomes are kept as they were judged, never worked out again from the findings: a later
version of the rules must not change what an old record says.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StrictInt,
    model_validator,
)

from knotica.core.floors.verdict import Finding, Floor, Outcome, Verdict, document, replay_id
from knotica.core.principal import Principal
from knotica.core.vault_layout import VERDICT_RECORDS_FOLDER

__all__ = [
    "ComparedReason",
    "ComparedRefusal",
    "DecidedFrom",
    "Fate",
    "MergedFate",
    "SourceSubject",
    "Subject",
    "SwitchState",
    "UncomparedReason",
    "UncomparedRefusal",
    "VerdictRecord",
    "WaitingFate",
    "WorkSubject",
    "new_record",
    "verdict_record_path",
]

SCHEMA_VERSION = 1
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
    return f"{topic}/{VERDICT_RECORDS_FOLDER}/{verdict_id}.json"
