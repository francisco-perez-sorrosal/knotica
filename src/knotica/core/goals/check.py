"""One goal's check: what it is quoted at, and how it is asked and recorded.

``quote_check`` prices a check before anything bills: the model and the runner that would
answer, how many queries a close takes and what the price table says they cost. It builds no
client and makes no request.

``ask_and_record`` is the billed half. It asks the goal's question through the path ``query``
answers by, at the vault's head, with the model and runner the quote named, and at a goal's
first pass asks its sibling too. It hands the answers to the one verdict writer, which decides
and records them; this module never sets a verdict or a goal's state. A request that fails
before there is a verdict makes no commit (``Failed``). Whoever wants the check owns its
confirmation, its client and its clock: both functions take them as arguments.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.read import read_goals_files
from knotica.core.goals.record import (
    Absent,
    Closed,
    CommitId,
    Current,
    Evidence,
    Goal,
    GoalId,
    NeverClosed,
    NotAnswered,
    Retired,
    Runner,
    Unreadable,
)
from knotica.core.goals.source_names import stored_names_at
from knotica.core.goals.verdict import decide
from knotica.core.models_config import ModelsConfig
from knotica.core.operations.goals_record import (
    AnswerGiven,
    CheckOutcome,
    Clock,
    NotRecorded,
    Recorded,
    record_goal_verdict,
)
from knotica.core.principal import Principal
from knotica.core.query_engine import answer_question, runner_kind, select_runner
from knotica.core.topics import require_topic
from knotica.core.vcs import GitError, VaultVcs
from knotica.evals.harness.accounting import price_of
from knotica.evals.llm import LLMClient
from knotica.evals.runner import BaselineRunner
from knotica.store import VaultStore

__all__ = [
    "ESTIMATE_INPUT_TOKENS",
    "ESTIMATE_OUTPUT_TOKENS",
    "Asked",
    "CheckQuote",
    "CheckResult",
    "Failed",
    "QuotedState",
    "ask_and_record",
    "quote_check",
]

#: The fixed size of one query for the price estimate: $0.06 at the shipped query model. It is
#: an assumption a topic with larger pages outgrows, set a little above the first measured run
#: (15 queries of one topic on 2026-12-24 averaged $0.057; the size it replaced, 15,000 input
#: tokens, priced them two fifths too low). How the measured cost splits between input and
#: output was not recorded: the output size is kept and the input size carries the rest.
ESTIMATE_INPUT_TOKENS = 25_000
ESTIMATE_OUTPUT_TOKENS = 1_000
_TOKENS_PER_PRICE_UNIT = 1_000_000
_ESTIMATE_DECIMALS = 6
_DATE_LENGTH = len("2026-12-17")

EstimateBasis = Literal["price_table", "unpriced"]


# --- what a check is quoted at, and what it comes to ---------------------------------------


@dataclass(frozen=True)
class QuotedState:
    """What a quote promised: the check asks with this model and runner, as this many were run."""

    model: str
    runner: Runner
    checks_run: int


@dataclass(frozen=True)
class CheckQuote:
    """A goal as a preview shows it, and the price of checking it; it never holds the sibling."""

    goal_id: GoalId
    question: str
    must_cite: tuple[str, ...]
    passes: bool
    last_check: Evidence | None
    checks_run: int
    model: str
    runner: Runner
    queries: Literal[1, 2]
    estimated_usd: float | None
    estimate_basis: EstimateBasis

    @property
    def state(self) -> QuotedState:
        return QuotedState(self.model, self.runner, self.checks_run)


@dataclass(frozen=True)
class Asked:
    """A check that was asked: ``answer`` is the full text, the record keeps a capped copy."""

    answer: str
    result: Recorded | NotRecorded


@dataclass(frozen=True)
class Failed:
    """No verdict was reached and nothing was written; ``fix`` says so."""

    error: KnoticaError
    fix: str


CheckResult = Asked | Failed

_NOTHING_RECORDED = "Nothing was recorded."


def quote_check(
    store: VaultStore, vcs: VaultVcs, topic: str, goal_id: str, *, models: ModelsConfig
) -> CheckQuote:
    """Price one check of a current goal.

    Raises:
        TopicNotFoundError: The vault holds no such topic.
        KnoticaError: ``GOAL_NOT_FOUND`` (no such goal, or no goals), ``INVALID_ARGUMENT`` (a
            retired goal, or a vault off its default branch, where no check could be recorded)
            or ``INVALID_FRONTMATTER`` (a goals record that is unreadable or a newer build's).
    """
    name = require_topic(store, topic)
    goal = _current_goal(store, name, goal_id)
    _refuse_off_default_branch(vcs)
    queries: Literal[1, 2] = 1 if isinstance(goal.check.closure, Closed) else 2
    estimated_usd, basis = _estimate(models.query, queries)
    return CheckQuote(
        goal_id=goal.id,
        question=goal.question,
        must_cite=goal.must_cite,
        passes=goal.check.passes,
        last_check=goal.check.last_check,
        checks_run=goal.check.checks_run,
        model=models.query,
        runner=runner_kind(store, name),
        queries=queries,
        estimated_usd=estimated_usd,
        estimate_basis=basis,
    )


def ask_and_record(  # noqa: PLR0913 -- the check's whole input: where, which, what, how, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    goal_id: str,
    *,
    expected: QuotedState,
    llm_client: LLMClient,
    clock: Clock,
    principal: Principal,
) -> CheckResult:
    """Ask the goal's question (and at a first pass its sibling's) and record the verdict.

    The model and runner are the quote's: a runner that moved since is ``Failed`` before a
    request is made. Whether the goal is still the one quoted (not retired, not checked
    since) is the caller's to confirm first; one that moved while the answer was made comes
    back as ``NotRecorded`` inside ``Asked``. A failure of the goal's own request, or of a read
    before the verdict, comes back as ``Failed``; the sibling's request failing does not.

    Raises:
        TopicNotFoundError, KnoticaError: as ``quote_check``, before any request; and the
            writer's own refusals (a busy lock, a failed commit) after the requests were made.
    """
    name = require_topic(store, topic)
    vcs = VaultVcs(vault_root)
    goal = _current_goal(store, name, goal_id)
    _refuse_off_default_branch(vcs)
    if runner_kind(store, name) != expected.runner:
        return _failed(
            KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"The way {name} answers questions changed since this check was quoted.",
                fix="Ask for the check again to see its new price.",
            )
        )
    try:
        head = CommitId(vcs.head_sha())
        runner = select_runner(store, name, llm_client=llm_client, worker_snapshot=expected.model)
        given = _answer(store, name, goal.question, runner, head, expected)
        first_pass = _passes_first_time(goal, given, stored_names_at(vcs, head, name))
    except KnoticaError as error:
        return _failed(error)
    except GitError as unreadable:
        return _failed(
            KnoticaError(
                ErrorCode.GIT_ERROR,
                f"The history of {PurePath(vault_root).name} could not be read.",
            ),
            cause=unreadable,
        )
    sibling = _ask_sibling(store, name, goal, runner, head, expected) if first_pass else None
    recorded = record_goal_verdict(
        store,
        vault_root,
        name,
        goal_id,
        CheckOutcome(given, sibling),
        expected_checks_run=expected.checks_run,
        clock=clock,
        requested_by=principal,
    )
    return Asked(given.answer, recorded)


# --- the requests ------------------------------------------------------------------------------


def _answer(  # noqa: PLR0913 -- one request's whole input
    store: VaultStore,
    topic: str,
    question: str,
    runner: BaselineRunner,
    head: CommitId,
    expected: QuotedState,
) -> AnswerGiven:
    result = answer_question(store, topic, question, runner=runner, worker_snapshot=expected.model)
    return AnswerGiven(
        asked_at_commit=head,
        model=expected.model,
        runner=expected.runner,
        answer=result.answer,
        cited=tuple(result.citations),
        pages_used=tuple(result.pages_used),
    )


def _ask_sibling(  # noqa: PLR0913 -- one request's whole input
    store: VaultStore,
    topic: str,
    goal: Goal,
    runner: BaselineRunner,
    head: CommitId,
    expected: QuotedState,
) -> AnswerGiven | NotAnswered:
    """The sibling answered as the goal was; a failed request leaves the goal's close standing."""
    try:
        return _answer(store, topic, goal.sibling, runner, head, expected)
    except KnoticaError:
        return NotAnswered()


def _passes_first_time(goal: Goal, given: AnswerGiven, stored_names: frozenset[str]) -> bool:
    """Whether this answer closes a goal that was never closed, which is when its sibling is asked."""
    if not isinstance(goal.check.closure, NeverClosed):
        return False
    return decide(given.cited, goal.must_cite, stored_names).verdict == "pass"


def _failed(error: KnoticaError, *, cause: BaseException | None = None) -> Failed:
    fix = f"{error.fix} {_NOTHING_RECORDED}"
    if cause is not None:
        error.__cause__ = cause
    return Failed(error, fix)


def _estimate(model: str, queries: int) -> tuple[float | None, EstimateBasis]:
    try:
        per_million_in, per_million_out = price_of(model)
    except ValueError:
        return None, "unpriced"
    per_query = (
        ESTIMATE_INPUT_TOKENS * per_million_in + ESTIMATE_OUTPUT_TOKENS * per_million_out
    ) / _TOKENS_PER_PRICE_UNIT
    return round(queries * per_query, _ESTIMATE_DECIMALS), "price_table"


# --- the goal a check is about -----------------------------------------------------------------


def _current_goal(store: VaultStore, topic: str, goal_id: str) -> Goal:
    """The current goal ``goal_id``; any other state of the record or the id refuses."""
    record = read_goals_files(store, topic).goals
    if isinstance(record, Unreadable):
        raise KnoticaError(
            ErrorCode.INVALID_FRONTMATTER,
            f"The goals record of {topic} cannot be read ({record.reason.replace('_', ' ')}).",
            fix=(
                "It was changed outside knotica. Ask the owner to restore it from the vault's"
                " history; until then goals read as unreadable and cannot be checked or changed."
            ),
        )
    if isinstance(record, Absent):
        raise KnoticaError(
            ErrorCode.GOAL_NOT_FOUND,
            f"{topic} has no goals yet.",
            fix=(
                "Draft and approve them with the owner first: /knotica:charter, or improve"
                " action=goals goals_action=charter mode=dry-run."
            ),
        )
    if not record.writable:
        raise KnoticaError(
            ErrorCode.INVALID_FRONTMATTER,
            f"A newer knotica wrote the goals record of {topic} (schema version"
            f" {record.schema_version}); this build reads it but does not write it.",
            fix="Update the knotica plugin, then call again.",
        )
    goal = next((held for held in record.goals if held.id == goal_id), None)
    if goal is None:
        raise KnoticaError(ErrorCode.GOAL_NOT_FOUND, f"{topic} has no goal {goal_id}.")
    if isinstance(goal.life, Retired):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"{goal.id} was retired on {goal.life.at[:_DATE_LENGTH]}; only current goals are"
            " checked.",
            fix="Pick a current goal id: improve action=goals goals_action=read.",
        )
    assert isinstance(goal.life, Current)
    return goal


def _refuse_off_default_branch(vcs: VaultVcs) -> None:
    """Refuse a vault whose default branch is not the one checked out: a verdict lands there or nowhere."""
    default = vcs.default_branch()
    checked_out = vcs.current_branch()
    if checked_out == default:
        return
    standing = "a detached head" if checked_out is None else f"{checked_out} checked out"
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{vcs.root.name} has {standing}, not its default branch {default}.",
        fix=f"Check out {default} in the vault and call again.",
    )
