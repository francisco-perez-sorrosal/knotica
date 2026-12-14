"""What a person signs: the summary of a staging file, and the body its digest is taken over.

A generation's end and the freeze's preview call :func:`summarise` with the same inputs and
print the same value; the freeze calls :func:`stored_body` for the text it stores. The digest
is the SHA-256 of that one function's result, so what is signed is what is written. The would-be
set is the first ``size`` accepted candidates in the selection order that the person did not
drop; the next accepted candidate takes a dropped member's place.

Pure: the writer's scrub arrives as an argument (the shape of ``core.scrub.scrub``) and who
stored each record as data the caller built from the vault's history. No text of a question, an
answer or a quote is held by what this module returns.
"""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from knotica.core.records import body_sha256
from knotica.evals.canary.output import _summary_object
from knotica.evals.canary.seal import (
    CandidateId,
    CanaryQuestion,
    CitationKey,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    canary_body,
)
from knotica.evals.canary.select import document_key_of
from knotica.evals.canary.staging import Accepted, Candidate, Dropped, StagingFile
from knotica.evals.canary.summary import Coverage, GenerationSummary, PrincipalRef, StoredBy

__all__ = [
    "Provenance",
    "Scrub",
    "StoredAt",
    "UnknownDropIdError",
    "generated",
    "stored_body",
    "summarise",
]

#: The shape of ``core.scrub.scrub``: the text redacted, and what was redacted.
Scrub = Callable[[str], tuple[str, Sequence[object]]]


@dataclass(frozen=True, kw_only=True)
class StoredAt:
    """Who stored one record, as its adding commit's trailers declare it, and on which day."""

    principal: PrincipalRef
    date: date


#: Every eligible record of the topic, as it stood at the commit drawn from.
Provenance = Mapping[CitationKey, StoredAt]


class UnknownDropIdError(ValueError):
    """A dropped id that no candidate has; ``ids`` holds them all, in the order given."""

    def __init__(self, ids: Sequence[CandidateId]) -> None:
        super().__init__("no candidate has the id " + ", ".join(ids))
        self.ids = tuple(ids)


@dataclass(frozen=True)
class _Outcome:
    """Where each candidate ended once the person's drops are applied."""

    kept: tuple[Candidate, ...]
    members: tuple[Candidate, ...]
    by_person: frozenset[CandidateId]


def summarise(
    staging: StagingFile,
    drops: Collection[CandidateId],
    provenance: Provenance,
    scrub: Scrub,
) -> GenerationSummary:
    """The summary of ``staging`` with ``drops`` applied; raises :class:`UnknownDropIdError`.

    An accepted candidate the person drops moves to ``dropped`` as ``person``; one the reviewer
    already dropped keeps its reason. A repeated id counts once. A candidate whose record is
    absent from ``provenance`` is a ``ValueError``: provenance covers every eligible record.
    """
    outcome = _outcome(staging, drops)
    members = [_question(candidate) for candidate in outcome.members]
    return GenerationSummary(
        principal=staging.principal,
        corpus_ref=staging.corpus_ref,
        seed=staging.seed,
        seed_drawn=staging.seed_drawn,
        size=staging.size,
        candidates=len(staging.candidates),
        accepted=len(outcome.kept),
        dropped=len(staging.candidates) - len(outcome.kept),
        by_reason=_by_reason(staging, outcome),
        coverage=_coverage(staging, outcome, provenance),
        excluded_documents=staging.excluded_documents,
        excluded_in_force=staging.excluded_in_force,
        flags={
            flag: tuple(c.candidate_id for c in outcome.kept if flag in c.flags) for flag in Flag
        },
        models=staging.models,
        stopped_by=staging.stopped_by,
        spent_usd=staging.spent_usd,
        scrubbed=_scrubbed(members, scrub),
        digest=Digest(body_sha256(_scrubbed_body(members, scrub))),
    )


def stored_body(staging: StagingFile, drops: Collection[CandidateId], scrub: Scrub) -> str:
    """The exact text the freeze stores for the would-be set: its body, then the writer's scrub.

    The one place the stored text is made: the digest of :func:`summarise` is taken over it, so a
    freeze that writes this text writes what the person signed.
    """
    members = [_question(candidate) for candidate in _outcome(staging, drops).members]
    return _scrubbed_body(members, scrub)


def generated(summary: GenerationSummary) -> dict[str, object]:
    """The manifest's ``generated``: the printed summary with each flag as its count of ids."""
    shape = _summary_object(summary, preview=False)
    del shape["schema_version"], shape["preview"]
    shape["flags"] = {flag.value: len(summary.flags[flag]) for flag in Flag}
    return shape


def _outcome(staging: StagingFile, drops: Collection[CandidateId]) -> _Outcome:
    dropped = frozenset(drops)
    held = {candidate.candidate_id for candidate in staging.candidates}
    unknown = [identifier for identifier in dict.fromkeys(drops) if identifier not in held]
    if unknown:
        raise UnknownDropIdError(unknown)
    accepted = [c for c in staging.candidates if isinstance(c.verdict, Accepted)]
    kept = tuple(c for c in accepted if c.candidate_id not in dropped)
    return _Outcome(
        kept=kept,
        members=kept[: staging.size],
        by_person=frozenset(c.candidate_id for c in accepted if c.candidate_id in dropped),
    )


def _question(candidate: Candidate) -> CanaryQuestion:
    return CanaryQuestion(
        id=candidate.candidate_id,
        question=candidate.question,
        reference_answer=candidate.reference_answer,
        citation_key=candidate.citation_key,
        support=candidate.support,
    )


def _scrubbed_body(members: Iterable[CanaryQuestion], scrub: Scrub) -> str:
    return scrub(canary_body(members))[0]


def _scrubbed(members: Iterable[CanaryQuestion], scrub: Scrub) -> int:
    """How many questions, answers and quotes of ``members`` the scrub would change."""
    texts = (
        text
        for member in members
        for text in (member.question, member.reference_answer, member.support)
    )
    return sum(scrub(text)[0] != text for text in texts)


def _by_reason(staging: StagingFile, outcome: _Outcome) -> dict[DropReason, int]:
    counts = Counter(_reason(c, outcome) for c in staging.candidates)
    return {reason: counts[reason] for reason in DropReason}


def _reason(candidate: Candidate, outcome: _Outcome) -> DropReason | None:
    """Why the candidate is out, or None when it is accepted and the person kept it."""
    if candidate.candidate_id in outcome.by_person:
        return DropReason.PERSON
    match candidate.verdict:
        case Dropped(reason=reason):
            return reason
        case Accepted():
            return None


def _coverage(
    staging: StagingFile, outcome: _Outcome, provenance: Provenance
) -> dict[DocumentKey, Coverage]:
    for candidate in staging.candidates:
        if candidate.citation_key not in provenance:
            raise ValueError(f"no provenance for the record {candidate.citation_key}")
    drawn = [document_key_of(candidate.citation_key) for candidate in staging.candidates]
    eligible = Counter(document_key_of(key) for key in provenance)
    candidates = Counter(drawn)
    accepted = Counter(document_key_of(c.citation_key) for c in outcome.kept)
    in_set = Counter(document_key_of(c.citation_key) for c in outcome.members)
    undrawn = sorted(set(eligible) - set(drawn))
    return {
        document: Coverage(
            eligible=eligible[document],
            candidates=candidates[document],
            accepted=accepted[document],
            in_set=in_set[document],
            stored_by=_stored_by(document, provenance),
        )
        for document in (*dict.fromkeys(drawn), *undrawn)
    }


def _stored_by(document: DocumentKey, provenance: Provenance) -> tuple[StoredBy, ...]:
    """Each principal and day that stored the document's records, by date, then kind and id."""
    stored = Counter(at for key, at in provenance.items() if document_key_of(key) == document)
    rows = (StoredBy(principal=at.principal, date=at.date, records=n) for at, n in stored.items())
    return tuple(
        sorted(rows, key=lambda row: (row.date, row.principal.kind, row.principal.id or ""))
    )
