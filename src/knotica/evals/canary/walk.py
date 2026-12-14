"""Walking a plan: ask the model about each record in turn, screen what it wrote, stop at the right place.

:func:`run_generation` takes a confirmed :class:`~knotica.evals.canary.generate.Plan` and a
client and goes through the plan's selection order one record, and so one candidate, at a time
(no threads). A candidate is three calls at most: the generator, which is shown the one record;
the criteria review, shown the candidate and its record; and, when that passes, the overlap
review, shown the candidate's question and answer and the golden and trainset questions. Between
them the deterministic checks run: a question equal in normalised text to an earlier candidate's
or to one a set holds is dropped before any review, and every other check only flags. Every call
goes to the judge's model, through the one client, in the one shape :mod:`prompts` builds.

The owner pays for the run, so the amount confirmed is a ceiling and not a hope: before a candidate
is started, the tokens every call so far reported plus that candidate's three calls at their
ceilings are priced once, and a candidate whose price would pass the amount is not started (the
walk stops with ``confirmed-amount``). Tokens are summed whole and priced once, by the plan's one
pricing function, so the sum is exact. A call that raises counts nothing it did not report, which
is why a raise ends the walk instead of going on.

A call that raises, or a person who interrupts, ends the walk at once and starts no further call;
the candidates written so far are kept in the two local files, with ``failed`` or ``interrupted``
as what stopped it and the spend the returned calls reported. Every generator reply paid for is
counted: one that leaves no row (outside its format, or a candidate an earlier one repeats exactly)
is counted in the staging file's header and kept nowhere else. Equal text is judged on the text as
the writer will store it, so two candidates the scrub makes one are one candidate.

Nothing that is a candidate's, a record's or an exception's text leaves this module except in the
two local files: the result is the summary (numbers, identifiers and closed values), a failure of
the client is the closed reason ``failed`` and nothing of what it said, and the staging file and
the sheet are written last, through the staging module, once the walk has ended. The date the sheet
shows and the principal that ran the generation are passed in: nothing here reads a clock.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date

from knotica.core.records.qa import question_digest
from knotica.core.scrub import scrub as writers_scrub
from knotica.core.vault_layout import SOURCES_DIR
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import AddedRecord
from knotica.evals.canary import prompts
from knotica.evals.canary.checks import equal_text, flags_for
from knotica.evals.canary.generate import Plan, Tokens, candidate_tokens, sources_at, usd_of
from knotica.evals.canary.output import Refused, TopicName
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import (
    CitationKey,
    CommitSha,
    Digest,
    DropReason,
    StoppedBy,
    canary_id,
)
from knotica.evals.canary.select import select_order, source_record
from knotica.evals.canary.sheet import render_sheet
from knotica.evals.canary.signing import (
    Provenance,
    Scrub,
    StoredAt,
    UnstorableSetError,
    summarise,
)
from knotica.evals.canary.staging import (
    Accepted,
    Candidate,
    CandidateVerdict,
    Dropped,
    StagingFile,
    Unrowed,
    ensure_ignored,
    render_staging,
    write_files,
)
from knotica.evals.canary.summary import GenerationSummary, InForce, PrincipalId, PrincipalRef
from knotica.evals.llm import LLMClient, TokenUsage
from knotica.store import VaultStore

__all__ = ["GenerationRun", "run_generation", "staged_provenance"]


@dataclass(frozen=True, kw_only=True)
class GenerationRun:
    """What a finished generation returns: its summary and the amount confirmed, and no text."""

    topic: TopicName
    summary: GenerationSummary
    confirmed_usd: float


class _CallFailed(Exception):
    """A call to the client raised. It carries nothing: what the client said never gets this far."""


class _Session:
    """One client, one model, and the tokens every call so far reported.

    The only mutable thing in the walk: the ledger the spend rule reads before each candidate.
    """

    def __init__(self, client: LLMClient, snapshot: str) -> None:
        self._client = client
        self._snapshot = snapshot
        self.tokens = Tokens(0, 0)

    def reply(self, request: prompts.Request) -> str:
        """The text the model answered to ``request``; :class:`_CallFailed` when the client raised."""
        try:
            completion = self._client.complete(
                snapshot=self._snapshot,
                system=request.system,
                messages=[request.message],
                temperature=0.0,
                max_tokens=request.max_tokens,
                json_schema=request.json_schema,
            )
        except Exception:
            raise _CallFailed from None
        self.tokens += _reported(completion.usage)
        return completion.text


def run_generation(
    plan: Plan,
    client: LLMClient,
    *,
    vcs: VaultVcs,
    store: VaultStore,
    principal: PrincipalRef,
    generated_on: date,
    scrub: Scrub = writers_scrub,
) -> GenerationRun | Refused:
    """Run a confirmed ``plan`` to its end and leave the staging file and the review sheet.

    ``vcs`` is read for who stored each drawn record, ``store`` is where the two local files go,
    ``principal`` is who ran the generation and ``scrub`` the vault writer's own. A call that
    raises, or an interrupt, ends the walk where it stands: with at least one candidate written
    the files are left as for any other end (``failed`` or ``interrupted``) and the run returned;
    with none, a raise is the ``failed`` refusal and an interrupt is left to the caller, and
    nothing is written. The history that could not be read is a ``failed`` refusal before any
    request, and a set the writer's scrub would still change is its own refusal, written nowhere.
    A plan with no confirmed amount is a preview and a ``ValueError``; the ignore rule failing is
    an :class:`~knotica.evals.canary.staging.IgnoreRuleError`, before the first request.
    """
    confirmed = plan.confirmed_usd
    if confirmed is None:
        raise ValueError(
            "a plan with no confirmed amount is a preview, and a preview makes no call"
        )
    if plan.models.generator != plan.models.reviewer:
        raise ValueError("the walk prices every call at one model: the generator is the reviewer")
    try:
        provenance = _provenance(vcs, plan.topic, plan.selection.corpus_ref, plan.selection.order)
    except (GitError, ValueError):
        return Refused(reason=RefusalReason.FAILED)
    ensure_ignored(store, plan.topic)
    session = _Session(client, plan.models.generator)
    ledger = _walk(plan, session, confirmed, scrub)
    if not ledger.rows and ledger.stopped is StoppedBy.FAILED:
        return Refused(reason=RefusalReason.FAILED)
    if not ledger.rows and ledger.stopped is StoppedBy.INTERRUPTED:
        raise KeyboardInterrupt
    staging = _staging(plan, principal, ledger, session.tokens)
    try:
        summary = summarise(staging, (), provenance, scrub)
    except UnstorableSetError:
        return Refused(reason=RefusalReason.UNSTORABLE_SET)
    staging = replace(staging, scrubbed=summary.scrubbed)
    sheet = render_sheet(
        staging, summary, topic=plan.topic, generated_on=generated_on, confirmed_usd=confirmed
    )
    write_files(store, plan.topic, render_staging(staging), sheet)
    return GenerationRun(topic=plan.topic, summary=summary, confirmed_usd=confirmed)


# --- The walk ---------------------------------------------------------------------------------


@dataclass
class _Ledger:
    """What the walk has written down so far, and what ended it: rows, a count of replies with none."""

    rows: list[Candidate] = field(default_factory=list)
    unrowed: Unrowed = Unrowed()
    stopped: StoppedBy = StoppedBy.RECORDS_EXHAUSTED

    @property
    def accepted(self) -> int:
        return sum(isinstance(row.verdict, Accepted) for row in self.rows)

    def note(self, outcome: Candidate | DropReason) -> None:
        """Keep a candidate as a row, or count a reply that leaves none."""
        if isinstance(outcome, Candidate):
            self.rows.append(outcome)
        elif outcome is DropReason.UNPARSEABLE:
            self.unrowed = replace(self.unrowed, unparseable=self.unrowed.unparseable + 1)
        else:
            self.unrowed = replace(self.unrowed, equal_text=self.unrowed.equal_text + 1)


def _walk(plan: Plan, session: _Session, confirmed_usd: float, scrub: Scrub) -> _Ledger:
    """Ask about the records in order; the ledger holds what was written and what ended the walk.

    A call that raised or an interrupt ends it here, whatever the candidate in hand had reached:
    that candidate is not written and no further call is made.
    """
    ledger = _Ledger()
    try:
        ledger.stopped = _ask_in_order(plan, session, confirmed_usd, scrub, ledger)
    except _CallFailed:
        ledger.stopped = StoppedBy.FAILED
    except KeyboardInterrupt:
        ledger.stopped = StoppedBy.INTERRUPTED
    return ledger


def _ask_in_order(
    plan: Plan, session: _Session, confirmed_usd: float, scrub: Scrub, ledger: _Ledger
) -> StoppedBy:
    """Walk the selection order into ``ledger`` and say where the walk came to an end."""
    for key in plan.selection.order:
        if ledger.accepted >= plan.target:
            return StoppedBy.TARGET
        if _would_pass(plan, session, key, confirmed_usd):
            return StoppedBy.CONFIRMED_AMOUNT
        ledger.note(_screen(plan, session, key, ledger.rows, scrub))
    return StoppedBy.TARGET if ledger.accepted >= plan.target else StoppedBy.RECORDS_EXHAUSTED


def _would_pass(plan: Plan, session: _Session, key: CitationKey, confirmed_usd: float) -> bool:
    """Whether the spend so far and this record's three calls at their ceilings pass the amount."""
    ceiling = session.tokens + candidate_tokens(plan.texts[key], plan.held_questions)
    return usd_of(plan.models.generator, ceiling) > confirmed_usd


def _screen(
    plan: Plan, session: _Session, key: CitationKey, earlier: Sequence[Candidate], scrub: Scrub
) -> Candidate | DropReason:
    """The candidate ``key``'s record gives, or the reason a reply leaves no row to keep of it.

    A reply outside the generator's format has no question to carry (``unparseable``), and a
    candidate whose question and answer an earlier one has word for word would have its id twice
    (``equal-text``); the file holds neither. Both calls were made and paid for, and are counted.
    """
    text = plan.texts[key]
    drafted = prompts.parse_candidate(session.reply(prompts.generator_request(text)))
    if isinstance(drafted, prompts.Unparseable):
        return DropReason.UNPARSEABLE
    identifier = canary_id(drafted.question, drafted.reference_answer)
    if any(candidate.candidate_id == identifier for candidate in earlier):
        return DropReason.EQUAL_TEXT
    return Candidate(
        candidate_id=identifier,
        question=drafted.question,
        reference_answer=drafted.reference_answer,
        support=drafted.support,
        citation_key=key,
        verdict=_verdict(plan, session, drafted, text, earlier, scrub),
        flags=flags_for(
            question=drafted.question,
            answer=drafted.reference_answer,
            support=drafted.support,
            record_text=text,
            compared_with=[*plan.held_questions, *(candidate.question for candidate in earlier)],
        ),
    )


def _verdict(
    plan: Plan,
    session: _Session,
    drafted: prompts.Candidate,
    record_text: str,
    earlier: Sequence[Candidate],
    scrub: Scrub,
) -> CandidateVerdict:
    """The candidate's fate: equal text before any review, then the criteria and the overlap review.

    Text is equal as it will be stored, after the writer's scrub: two questions the scrub makes one
    are one, so no two members of the set can meet with one id at the end.
    """
    held: frozenset[Digest] = plan.held_digests | {
        _stored_digest(c.question, scrub) for c in earlier
    }
    if equal_text(scrub(drafted.question)[0], held):
        return Dropped(DropReason.EQUAL_TEXT)
    criteria = _reviewed(session.reply(prompts.criteria_review_request(drafted, record_text)))
    if not isinstance(criteria, Accepted):
        return criteria
    overlap = prompts.overlap_review_request(
        drafted.question, drafted.reference_answer, plan.held_questions
    )
    return _reviewed(session.reply(overlap))


def _stored_digest(question: str, scrub: Scrub) -> Digest:
    return question_digest(scrub(question)[0])


def _reviewed(reply: str) -> CandidateVerdict:
    """A reviewer's reply as the candidate's verdict; a reply outside the closed set is ``unparseable``."""
    match prompts.parse_verdict(reply):
        case prompts.Accepted():
            return Accepted()
        case prompts.Dropped(reason=reason):
            return Dropped(reason)
        case prompts.Unparseable():
            return Dropped(DropReason.UNPARSEABLE)


def _reported(usage: TokenUsage) -> Tokens:
    """Tokens in (cached ones too: they are priced, so counting them errs high) and out."""
    return Tokens(
        usage.input_tokens + usage.cache_read_tokens + usage.cache_creation_tokens,
        usage.output_tokens,
    )


# --- What is left behind -------------------------------------------------------------------------


def _staging(plan: Plan, principal: PrincipalRef, ledger: _Ledger, spent: Tokens) -> StagingFile:
    """The staging file of a finished walk; its ``scrubbed`` is set once the summary has counted it."""
    selection = plan.selection
    left_out = selection.excluded_in_force
    return StagingFile(
        principal=principal,
        corpus_ref=selection.corpus_ref,
        seed=selection.seed,
        seed_drawn=selection.seed_drawn,
        size=plan.size,
        models=plan.models,
        stopped_by=ledger.stopped,
        spent_usd=usd_of(plan.models.generator, spent),
        excluded_documents=selection.excluded_documents,
        excluded_in_force=(
            None
            if left_out is None
            else InForce(sha256=Digest(left_out.sha256), records=left_out.records)
        ),
        scrubbed=0,
        candidates=tuple(ledger.rows),
        unrowed=ledger.unrowed,
        left_out_keys=tuple(sorted(plan.in_force_keys)),
    )


def staged_provenance(vcs: VaultVcs, topic: str, staging: StagingFile) -> Provenance:
    """Who stored each record a generation could draw, redrawn as the staged generation drew them.

    The selection is the stored sources as they stood at the staged commit, with the staged seed
    and the documents and the records of the canary in force that the generation left out, so a
    replacement's coverage counts what generation's did. Raises what :func:`_provenance` does.
    """
    stored = sources_at(vcs, staging.corpus_ref, topic)
    order = select_order(
        (source_record(key, text) for key, text in stored.items()),
        staging.seed,
        excluded_documents=staging.excluded_documents,
        in_force_keys=staging.left_out_keys,
    )
    return _provenance(vcs, topic, staging.corpus_ref, order)


def _provenance(
    vcs: VaultVcs, topic: str, corpus_ref: CommitSha, order: Sequence[CitationKey]
) -> Provenance:
    """Who stored each drawn record, from the commit that added it: ``unknown`` without a trailer block."""
    folder = f"{SOURCES_DIR}/{topic}"
    added = {record.path: record for record in vcs.records_added(corpus_ref, folder)}
    stored: dict[CitationKey, StoredAt] = {}
    for key in order:
        record = added.get(f"{folder}/{key}.md")
        if record is None:
            raise ValueError("a drawn record has no commit that stored it")
        stored[key] = _stored_at(record)
    return stored


def _stored_at(record: AddedRecord) -> StoredAt:
    who = record.principal
    ref = (
        PrincipalRef(kind="unknown", id=None)
        if who is None
        else PrincipalRef(kind=who.kind, id=PrincipalId(who.id))
    )
    return StoredAt(principal=ref, date=date.fromisoformat(record.date))
