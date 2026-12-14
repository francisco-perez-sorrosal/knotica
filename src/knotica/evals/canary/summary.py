"""The types of the summary a person signs: counts, coverage, flags by id and the digest.

Types only: what computes a summary builds one of these, and the act's output values hold
one. Every field is a number, a bool, a date, a closed literal, a closed set or an
identifier newtype, never a bare ``str``, so a question's text has nowhere to sit; the
census test of ``output`` reads this module with that one. This module imports only the
seal, so it loads nothing of the ``evals`` extra.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Literal, NewType

from knotica.evals.canary.seal import (
    CandidateId,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
)

#: A model snapshot's name, as the configuration and the price table spell it.
ModelName = NewType("ModelName", str)
#: A principal's id, as a commit's trailer or the configuration spells it.
PrincipalId = NewType("PrincipalId", str)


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
