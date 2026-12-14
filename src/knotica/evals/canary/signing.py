"""What a person signs: the summary of a staging file, and the body its digest is taken over.

A generation's end and the freeze's preview call :func:`summarise` with the same inputs and
print the same value; the freeze writes the lines of :func:`stored_members` as the text of
:func:`stored_body`. The digest is the SHA-256 of that one function's result, so what is signed
is what is written. The would-be set is the first ``size`` accepted candidates in the selection
order that the person did not drop; the next accepted candidate takes a dropped member's place.

What is stored is each question, answer and quote after the writer's scrub, under the id of
that text: a candidate's id in the staging file is the id of the text before the scrub, which is
how a person drops it, and it differs from the stored one only where the scrub changed the text.

Pure: the writer's scrub arrives as an argument (the shape of ``core.scrub.scrub``) and who
stored each record as data the caller built from the vault's history. No text of a question, an
answer or a quote is held by what this module returns.
"""

from collections import Counter
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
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
    canary_id,
)
from knotica.evals.canary.select import document_key_of
from knotica.evals.canary.staging import Accepted, Candidate, Dropped, StagingFile
from knotica.evals.canary.summary import Coverage, GenerationSummary, PrincipalRef, StoredBy

__all__ = [
    "Outcome",
    "Provenance",
    "Scrub",
    "StoredAt",
    "UnknownDropIdError",
    "UnstorableSetError",
    "generated",
    "outcome_of",
    "stored_body",
    "stored_members",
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


class UnstorableSetError(ValueError):
    """The would-be set cannot be stored as signed; the fields hold counts, never a text.

    ``rescrubbed``: the writer's scrub still changes the body (a pattern across fields, or one
    that matches an id). ``repeated_questions`` and ``repeated_ids``: members beyond the first
    that share a question text or an id once each text is scrubbed.
    """

    def __init__(self, *, rescrubbed: bool, repeated_questions: int, repeated_ids: int) -> None:
        super().__init__(
            "the set cannot be stored as signed: "
            f"scrub changes the body again: {'yes' if rescrubbed else 'no'}, "
            f"questions repeated: {repeated_questions}, ids repeated: {repeated_ids}"
        )
        self.rescrubbed = rescrubbed
        self.repeated_questions = repeated_questions
        self.repeated_ids = repeated_ids


@dataclass(frozen=True)
class Outcome:
    """Where each candidate ended once the person's drops are applied.

    ``kept`` are the accepted candidates the person did not drop, in the selection order:
    ``members`` are the first ``size`` of them, ``spares`` the rest.
    """

    kept: tuple[Candidate, ...]
    members: tuple[Candidate, ...]
    by_person: frozenset[CandidateId]

    @property
    def spares(self) -> tuple[Candidate, ...]:
        return self.kept[len(self.members) :]


def summarise(
    staging: StagingFile,
    drops: Collection[CandidateId],
    provenance: Provenance,
    scrub: Scrub,
) -> GenerationSummary:
    """The summary of ``staging`` with ``drops`` applied.

    Raises :class:`UnknownDropIdError`, and :class:`UnstorableSetError` for a set that cannot be
    stored as signed.

    An accepted candidate the person drops moves to ``dropped`` as ``person``; one the reviewer
    already dropped keeps its reason. A repeated id counts once. Every reply the generator was
    paid for is a candidate: the ones that left no row (the header's counts) are in ``candidates``,
    ``dropped`` and ``by_reason``, and in no document's coverage. A candidate whose record is
    absent from ``provenance`` is a ``ValueError``: provenance covers every eligible record.
    """
    outcome = outcome_of(staging, drops)
    candidates = len(staging.candidates) + staging.unrowed.total
    return GenerationSummary(
        principal=staging.principal,
        corpus_ref=staging.corpus_ref,
        seed=staging.seed,
        seed_drawn=staging.seed_drawn,
        size=staging.size,
        candidates=candidates,
        accepted=len(outcome.kept),
        dropped=candidates - len(outcome.kept),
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
        scrubbed=_scrubbed(outcome.members, scrub),
        digest=Digest(body_sha256(_stored_body(outcome.members, scrub))),
    )


def stored_members(
    staging: StagingFile, drops: Collection[CandidateId], scrub: Scrub
) -> tuple[CanaryQuestion, ...]:
    """The would-be set as it is stored: each text scrubbed, each id the hash of the text kept.

    The freeze writes these lines and takes ``question_digests`` from these questions; nothing
    else computes either.
    """
    return _stored_members(outcome_of(staging, drops).members, scrub)


def stored_body(staging: StagingFile, drops: Collection[CandidateId], scrub: Scrub) -> str:
    """The exact text the freeze stores for the would-be set: the stored members, one line each.

    The one place the stored text is made: the digest of :func:`summarise` is taken over it, so a
    freeze that writes this text writes what the person signed. Raises
    :class:`UnstorableSetError` where the writer's scrub would still change this text, or two
    members would share a question text or an id.
    """
    return _stored_body(outcome_of(staging, drops).members, scrub)


def generated(summary: GenerationSummary) -> dict[str, object]:
    """The manifest's ``generated``: the printed summary with each flag as its count of ids."""
    shape = _summary_object(summary, preview=False)
    del shape["schema_version"], shape["preview"]
    shape["flags"] = {flag.value: len(summary.flags[flag]) for flag in Flag}
    return shape


def outcome_of(staging: StagingFile, drops: Collection[CandidateId]) -> Outcome:
    dropped = frozenset(drops)
    held = {candidate.candidate_id for candidate in staging.candidates}
    unknown = [identifier for identifier in dict.fromkeys(drops) if identifier not in held]
    if unknown:
        raise UnknownDropIdError(unknown)
    accepted = [c for c in staging.candidates if isinstance(c.verdict, Accepted)]
    kept = tuple(c for c in accepted if c.candidate_id not in dropped)
    return Outcome(
        kept=kept,
        members=kept[: staging.size],
        by_person=frozenset(c.candidate_id for c in accepted if c.candidate_id in dropped),
    )


def _stored_members(candidates: Iterable[Candidate], scrub: Scrub) -> tuple[CanaryQuestion, ...]:
    return tuple(_stored(candidate, scrub) for candidate in candidates)


def _stored(candidate: Candidate, scrub: Scrub) -> CanaryQuestion:
    question = scrub(candidate.question)[0]
    reference_answer = scrub(candidate.reference_answer)[0]
    return CanaryQuestion(
        id=canary_id(question, reference_answer),
        question=question,
        reference_answer=reference_answer,
        citation_key=candidate.citation_key,
        support=scrub(candidate.support)[0],
    )


def _stored_body(candidates: Iterable[Candidate], scrub: Scrub) -> str:
    members = _stored_members(candidates, scrub)
    body = canary_body(members)
    rescrubbed = scrub(body)[0] != body
    repeated_questions = _repeats(member.question for member in members)
    repeated_ids = _repeats(member.id for member in members)
    if rescrubbed or repeated_questions or repeated_ids:
        raise UnstorableSetError(
            rescrubbed=rescrubbed,
            repeated_questions=repeated_questions,
            repeated_ids=repeated_ids,
        )
    return body


def _repeats(values: Iterable[Hashable]) -> int:
    """How many of ``values`` repeat an earlier one."""
    held = list(values)
    return len(held) - len(set(held))


def _scrubbed(candidates: Iterable[Candidate], scrub: Scrub) -> int:
    """How many questions, answers and quotes of ``candidates`` the scrub changes."""
    texts = (
        text
        for candidate in candidates
        for text in (candidate.question, candidate.reference_answer, candidate.support)
    )
    return sum(scrub(text)[0] != text for text in texts)


def _by_reason(staging: StagingFile, outcome: Outcome) -> dict[DropReason, int]:
    counts = Counter(_reason(c, outcome) for c in staging.candidates)
    counts[DropReason.UNPARSEABLE] += staging.unrowed.unparseable
    counts[DropReason.EQUAL_TEXT] += staging.unrowed.equal_text
    return {reason: counts[reason] for reason in DropReason}


def _reason(candidate: Candidate, outcome: Outcome) -> DropReason | None:
    """Why the candidate is out, or None when it is accepted and the person kept it."""
    if candidate.candidate_id in outcome.by_person:
        return DropReason.PERSON
    match candidate.verdict:
        case Dropped(reason=reason):
            return reason
        case Accepted():
            return None


def _coverage(
    staging: StagingFile, outcome: Outcome, provenance: Provenance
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
