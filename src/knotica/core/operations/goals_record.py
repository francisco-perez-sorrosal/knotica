"""``goals_record`` -- the one writer of a topic's ``goals.json`` and ``charter.json``.

Two acts change these records and this module is where both are made:

* ``approve_goals`` drafts, and with ``mode`` ``apply`` writes, the charter and the goal list
  together. A dry-run reads the records and the topic's stored source names, takes no lock and
  writes nothing; an apply is one ``goals-approve`` commit, a decision only a person may make
  (the transaction refuses any other principal whoever calls here).
* ``record_goal_verdict`` writes what one check found. It is the only route by which a goal's
  ``passes``, ``closed_at``, counters or ``last_check`` ever move: the rule (``goals.verdict``)
  decides the move, this module applies it, and no parameter of either function can set one of
  those fields. The commit is a record made by the ``goal-check`` gate whoever asked.

Both writers read the records again inside the transaction's lock, refuse one that is
unreadable or written by a newer build (``INVALID_FRONTMATTER``) and refuse a vault that does
not have its default branch checked out, so a record lands on the default branch or nowhere.
A commit's title is a count or an id, never a goal's text: the title lands in ``log.md``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any

from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.goals.approval import RULES, ApprovalRequest, Draft, Mode, parse_request
from knotica.core.goals.approval import approve as draft_approval
from knotica.core.goals.project import GoalsSummary, summary_dict
from knotica.core.goals.read import GoalsFiles, goals_summary, read_goals_files
from knotica.core.goals.record import (
    Absent,
    Answered,
    Charter,
    Closed,
    CommitId,
    Current,
    Evidence,
    Goal,
    GoalId,
    GoalsRecord,
    Malformed,
    NotAnswered,
    Runner,
    Unreadable,
    UtcSecond,
    charter_path,
    goal_number,
    goals_path,
    parse_goal_id,
    render_charter,
    render_goals,
)
from knotica.core.goals.source_names import stored_names_at
from knotica.core.goals.verdict import Decision, Effect, advance, cap_answer
from knotica.core.operation_classes import TransactionOperation
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.topics import require_topic
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = [
    "GATE_ID",
    "AnswerGiven",
    "CheckOutcome",
    "Clock",
    "NotRecorded",
    "Recorded",
    "approve_goals",
    "record_goal_verdict",
]

#: The id of the gate that signs every verdict commit, whoever asked for the check.
GATE_ID = "goal-check"

type Clock = Callable[[], datetime]

_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
#: The commit a record's source names are read at: the head, on the default branch.
_HEAD = "HEAD"
_NEW_MARK = " (new)"


# --- what a check hands over, and what it gets back ---------------------------------------


@dataclass(frozen=True)
class AnswerGiven:
    """One model answer and what the verdict rule made of it; the writer dates and caps it."""

    asked_at_commit: CommitId
    model: str
    runner: Runner
    answer: str
    cited: tuple[str, ...]
    pages_used: tuple[str, ...]
    decision: Decision


@dataclass(frozen=True)
class CheckOutcome:
    """The goal's answer and, at a goal's first pass only, the sibling's (or its failure)."""

    goal: AnswerGiven
    sibling: AnswerGiven | NotAnswered | None


@dataclass(frozen=True)
class Recorded:
    """The check is in the record; ``sibling_proposed`` is true when its sibling was answered."""

    evidence: Evidence
    effect: Effect
    sibling_proposed: bool
    goals: GoalsSummary
    commit: str


@dataclass(frozen=True)
class NotRecorded:
    """The goal was retired, or checked by another call, while this answer was being made."""

    evidence: Evidence


# --- the approval ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Stored:
    goals: GoalsRecord | None
    charter: Charter | None


def approve_goals(  # noqa: PLR0913 -- the writer's whole input: where, which, what, how, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    raw_request: Mapping[str, object],
    *,
    mode: Mode,
    clock: Clock,
    principal: Principal,
) -> dict[str, Any]:
    """Draft an approval of the charter and goal list, and with ``mode`` ``apply`` commit it.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose records are approved.
        raw_request: ``charter``, ``goal_list`` and ``retire``, as the caller sent them.
        mode: ``dry-run`` (reads, writes nothing, takes no lock) or ``apply``.
        clock: The time of the call; stamps a new charter and a retirement.
        principal: Who acts; an apply is refused for any kind but a person.

    Returns:
        The success envelope: ``topic``, ``mode``, ``problems``, ``rules``, ``draft``,
        ``changes``, ``goals_after`` and ``would_commit``; an apply adds ``committed`` and
        ``commit`` (``None`` when nothing changed).

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for a request of the wrong shape, an apply with
            problems or off the default branch; ``TOPIC_NOT_FOUND``; ``INVALID_FRONTMATTER``
            for an unreadable record or one a newer build wrote; ``ACCESS_DENIED`` for an apply
            by a principal that is not a person. Nothing is written in any of these cases.
    """
    request = parse_request({**raw_request, "mode": mode})
    name = _existing_topic(store, topic)
    now = _utc_second(clock())
    vcs = VaultVcs(vault_root)
    stored = _stored(store, name)
    draft = _draft(stored, vcs, name, request, now, principal)
    if request.mode == "dry-run":
        return ok(_answer(name, "dry-run", stored, draft))
    return _apply(store, vault_root, name, request, now, principal, _count(draft, stored))


def _apply(  # noqa: PLR0913 -- one apply's whole input, kept together
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    request: ApprovalRequest,
    now: UtcSecond,
    principal: Principal,
    expected_count: int,
) -> dict[str, Any]:
    vcs = VaultVcs(vault_root)
    # The title is fixed before the lock, so its count is the one this call read first; the
    # re-read under the lock must agree with it or the title would not say what was written.
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.GOALS_APPROVE,
        topic,
        f"approve {expected_count} goals",
        principal=principal,
    ) as txn:
        stored = _stored(store, topic)
        _refuse_off_default_branch(vcs, vault_root)
        draft = _draft(stored, vcs, topic, request, now, principal)
        _refuse_problems(draft)
        _refuse_a_moved_count(draft, stored, expected_count)
        assert draft.record is not None and draft.charter is not None  # no problems stand
        txn.write(goals_path(topic), render_goals(draft.record))
        txn.write(charter_path(topic), render_charter(draft.charter))
    result = txn.result
    answered = _answer(topic, "apply", stored, draft)
    answered.update(committed=result.changed, commit=result.commit_sha if result.changed else None)
    return ok(answered, result.warnings())


def _draft(
    stored: _Stored,
    vcs: VaultVcs,
    topic: str,
    request: ApprovalRequest,
    now: UtcSecond,
    principal: Principal,
) -> Draft:
    names = stored_names_at(vcs, _HEAD, topic)
    return draft_approval(stored.goals, stored.charter, request, names, now, principal)


def _stored(store: VaultStore, topic: str) -> _Stored:
    files = read_goals_files(store, topic)
    return _Stored(
        goals=_writable(files.goals, "goals", topic),
        charter=_writable(files.charter, "charter", topic),
    )


def _writable[R: (GoalsRecord, Charter)](
    read: R | Absent | Unreadable, what: str, topic: str
) -> R | None:
    """The record as stored, ``None`` when there is none; a record that may not be rewritten raises."""
    if isinstance(read, Absent):
        return None
    if isinstance(read, Unreadable):
        raise KnoticaError(
            ErrorCode.INVALID_FRONTMATTER,
            f"The {what} record of {topic} cannot be read ({read.reason.replace('_', ' ')}).",
            fix=(
                "It was changed outside knotica. Ask the owner to restore it from the vault's"
                " history; until then goals read as unreadable and cannot be checked or changed."
            ),
        )
    if not read.writable:
        raise KnoticaError(
            ErrorCode.INVALID_FRONTMATTER,
            f"A newer knotica wrote the {what} record of {topic} (schema version"
            f" {read.schema_version}); this build reads it but does not write it.",
            fix="Update the knotica plugin, then call again.",
        )
    return read


def _refuse_problems(draft: Draft) -> None:
    if not draft.problems:
        return
    count = len(draft.problems)
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{count} problem{'s' if count != 1 else ''}; the first: {draft.problems[0].message}",
        fix="Run mode=dry-run and correct every listed problem.",
    )


def _refuse_a_moved_count(draft: Draft, stored: _Stored, expected: int) -> None:
    if _count(draft, stored) != expected:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "The goals changed while this approval was being made, so its commit would not"
            " say what it wrote.",
            fix="Run mode=dry-run again and apply what it shows.",
        )


def _count(draft: Draft, stored: _Stored) -> int:
    """How many goals are current once the draft is written (as stored, while problems stand)."""
    return len(_current(draft.record if draft.record is not None else stored.goals))


def _current(record: GoalsRecord | None) -> list[Goal]:
    if record is None:
        return []
    return [goal for goal in record.goals if isinstance(goal.life, Current)]


# --- the approval's answer --------------------------------------------------------------------


def _answer(topic: str, mode: Mode, stored: _Stored, draft: Draft) -> dict[str, Any]:
    """The dry-run's fields; what a draft with problems cannot show reads as stored."""
    charter = draft.charter if draft.charter is not None else stored.charter
    record = draft.record if draft.record is not None else stored.goals
    first_new = 1 if stored.goals is None else stored.goals.next_id
    return {
        "topic": topic,
        "mode": mode,
        "problems": [
            {"kind": p.kind, "where": p.where, "message": p.message, "fix": p.fix}
            for p in draft.problems
        ],
        "rules": dict(RULES),
        "draft": {
            "charter": None if charter is None else _charter_words(charter),
            "goal_list": [
                _draft_goal(goal, first_new, mark_new=mode == "dry-run")
                for goal in _current(record)
            ],
        },
        "changes": {
            "added": list(draft.changes.added),
            "kept": list(draft.changes.kept),
            "retired": list(draft.changes.retired),
            "reordered": draft.changes.reordered,
        },
        "goals_after": summary_dict(draft.goals_after),
        "would_commit": draft.would_change,
    }


def _charter_words(charter: Charter) -> dict[str, Any]:
    return {
        "summary": charter.summary,
        "covers": list(charter.covers),
        "leaves_out": list(charter.leaves_out),
        "owner_words": charter.owner_words,
    }


def _draft_goal(goal: Goal, first_new: int, *, mark_new: bool) -> dict[str, Any]:
    """A goal as drafted; a stored goal's sibling is shown only once the goal has closed."""
    is_new = goal_number(goal.id) >= first_new
    entry: dict[str, Any] = {
        "id": f"{goal.id}{_NEW_MARK}" if is_new and mark_new else goal.id,
        "question": goal.question,
        "must_cite": list(goal.must_cite),
    }
    if is_new or isinstance(goal.check.closure, Closed):
        entry["sibling"] = goal.sibling
    return entry


# --- the verdict ----------------------------------------------------------------------------


def record_goal_verdict(  # noqa: PLR0913 -- the writer's whole input: where, which, what, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    goal_id: str,
    outcome: CheckOutcome,
    *,
    expected_checks_run: int,
    clock: Clock,
    requested_by: Principal,
) -> Recorded | NotRecorded:
    """Record one check's verdict on a goal, as the ``goal-check`` gate, in one commit.

    The record is read again under the lock: the verdict is written only when the goal is
    still current and has been checked ``expected_checks_run`` times, the count the check saw
    when it asked. Otherwise nothing is committed and the evidence comes back as ``NotRecorded``.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for a goal id of no goal's shape or a vault off its
            default branch (the answer was made and nothing was recorded), ``TOPIC_NOT_FOUND``,
            ``INVALID_FRONTMATTER`` for a record that is unreadable or from a newer build.
        ValueError: A sibling is given at any check but a goal's first pass, or missing there;
            or the clock gave a time with no zone.
    """
    name = _existing_topic(store, topic)
    wanted = _goal_id(goal_id)
    at = _utc_second(clock())
    evidence = _evidence(outcome.goal, at, requested_by)
    sibling = _sibling(outcome.sibling, at, requested_by)
    vcs = VaultVcs(vault_root)
    gate = Principal("gate", GATE_ID, requested_by.surface)
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.GOAL_VERDICT,
        name,
        f"verdict {wanted} {evidence.verdict}",
        principal=gate,
    ) as txn:
        record = _stored(store, name).goals
        _refuse_off_default_branch(vcs, vault_root, consequence=_ANSWER_LOST)
        goal = _goal_still_awaiting(record, wanted, expected_checks_run)
        if record is None or goal is None:
            return NotRecorded(evidence)
        state, effect = advance(goal.check, evidence, sibling)
        after = _with_goal(record, replace(goal, check=state))
        txn.write(goals_path(name), render_goals(after))
    summary = goals_summary(GoalsFiles(goals=after, charter=Absent()))
    return Recorded(evidence, effect, isinstance(sibling, Answered), summary, txn.result.commit_sha)


def _goal_still_awaiting(record: GoalsRecord | None, goal_id: GoalId, checked: int) -> Goal | None:
    """The current goal ``goal_id`` if it has been checked ``checked`` times, else ``None``."""
    for goal in _current(record):
        if goal.id == goal_id and goal.check.checks_run == checked:
            return goal
    return None


def _with_goal(record: GoalsRecord, changed: Goal) -> GoalsRecord:
    goals = tuple(changed if goal.id == changed.id else goal for goal in record.goals)
    return replace(record, goals=goals)


def _evidence(given: AnswerGiven, at: UtcSecond, requested_by: Principal) -> Evidence:
    text, truncated = cap_answer(given.answer)
    return Evidence(
        at=at,
        asked_at_commit=given.asked_at_commit,
        requested_by=requested_by,
        model=given.model,
        runner=given.runner,
        answer=text,
        answer_truncated=truncated,
        cited=given.cited,
        pages_used=given.pages_used,
        unresolved=given.decision.unresolved,
        matched=given.decision.matched,
        verdict=given.decision.verdict,
        reasons=given.decision.reasons,
    )


def _sibling(
    given: AnswerGiven | NotAnswered | None, at: UtcSecond, requested_by: Principal
) -> Answered | NotAnswered | None:
    if given is None or isinstance(given, NotAnswered):
        return given
    return Answered(_evidence(given, at, requested_by))


def _goal_id(raw: str) -> GoalId:
    try:
        return parse_goal_id(raw)
    except Malformed as bad:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"record_goal_verdict failed because {bad}.",
            fix="Pass the id of a goal, such as g-001.",
        ) from bad


# --- shared edges ---------------------------------------------------------------------------

_ANSWER_LOST = " The check's requests were made; nothing was recorded."


def _existing_topic(store: VaultStore, topic: str) -> str:
    try:
        return require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"No topic named '{topic}' exists.",
            fix="Call wiki_status(view='scope') to see the topics this vault holds.",
        ) from missing


def _utc_second(moment: datetime) -> UtcSecond:
    if moment.tzinfo is None:
        raise ValueError("the clock must give a time that carries its zone")
    return UtcSecond(moment.astimezone(UTC).strftime(_UTC_FORMAT))


def _refuse_off_default_branch(
    vcs: VaultVcs, vault_root: str | PurePath, *, consequence: str = ""
) -> None:
    """Refuse unless the default branch is the one checked out, now, with the lock held."""
    default = vcs.default_branch()
    checked_out = vcs.current_branch()
    if checked_out == default:
        return
    standing = "a detached head" if checked_out is None else f"{checked_out} checked out"
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{PurePath(vault_root).name} has {standing}, not its default branch {default}.",
        fix=f"Check out {default} in the vault and call again.{consequence}",
    )
