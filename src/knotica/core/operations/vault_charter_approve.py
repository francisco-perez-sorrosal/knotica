"""A vault's charter approval: the two-phase act, a dry run and an apply, that is a person's alone.

:func:`plan` is the dry run, and the apply's first half: it says what an approval would store and
whether it would commit, reads the working tree and the checkout, and writes nothing, asks no
model and takes no lock. Its problems are the draft's and the checkout's: a stored charter the
apply would refuse (newer, malformed, a link) is the apply's refusal, read again under its lock.

:func:`apply` writes the vault's charter (``CHARTER_PATH``) in one ``vault-charter-approve``
commit on the default branch, or refuses having written nothing. The vault is named in every
sentence by the name the caller used (``vault``), or by its folder's name when none is given.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning
from knotica.core.goals.record import SCHEMA_VERSION, Absent, Unreadable, UtcSecond
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.goals_record import CheckoutProblem, checkout_standing, _utc_second
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.core.vault_charter import (
    CHARTER_PATH,
    FIELDS,
    RULES,
    CharterSet,
    DraftFields,
    DraftProblem,
    Invalid,
    ProblemKind,
    Valid,
    VaultCharter,
    VaultCharterRead,
    read_in,
    render,
    validate_draft,
)
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = ["CharterApplied", "CharterPlan", "Changes", "PlanProblem", "apply", "plan"]

#: The record's seven kinds of problem are the draft's; the checkout's is the vault's, so the
#: closed set of the record is never widened (a stored record cannot break it).
type PlanProblemKind = ProblemKind | Literal["checkout_off_default"]
type ChangeState = Literal["new", "replaced", "unchanged"]

CHECKOUT_WHERE = "vault"
#: The transaction's topic slot: the charter is the vault's, not a topic's (as ``migrate``).
_ROOT_SLOT = "root"
_TITLE = "approve the vault charter"


@dataclass(frozen=True)
class PlanProblem:
    """One thing that stops an approval: where it is, what is wrong and how to put it right."""

    kind: PlanProblemKind
    where: str
    message: str
    fix: str


@dataclass(frozen=True)
class Changes:
    """How the draft stands against the stored charter; ``fields`` in the order of the rules."""

    state: ChangeState
    fields: tuple[str, ...]


@dataclass(frozen=True)
class CharterPlan:
    """What an approval would do: a draft and its changes, or the problems that stop it.

    A problem standing means there is no draft, and then the changes say nothing would change;
    the constructor refuses the two states that disagree.
    """

    problems: tuple[PlanProblem, ...]
    draft: VaultCharter | None
    changes: Changes

    def __post_init__(self) -> None:
        if bool(self.problems) == (self.draft is not None):
            raise ValueError("a plan holds a draft exactly when no problem stands")

    @property
    def rules(self) -> Mapping[str, str]:
        return RULES

    @property
    def would_commit(self) -> bool:
        return self.draft is not None and self.changes.state != "unchanged"


@dataclass(frozen=True)
class CharterApplied:
    """What an apply did: the plan made where the commit was made, and the commit or none."""

    plan: CharterPlan
    commit: str | None
    warnings: tuple[KnoticaWarning, ...] = ()

    @property
    def committed(self) -> bool:
        return self.commit is not None


def plan(  # noqa: PLR0913 -- the dry run's whole input: where, what, who, when, and the name
    store: VaultStore,
    vcs: VaultVcs,
    drafted: Mapping[str, object] | None,
    principal: Principal,
    clock: Callable[[], datetime],
    *,
    vault: str | None = None,
) -> CharterPlan:
    """What approving ``drafted`` as ``principal`` would do; ``None`` is a draft with nothing."""
    now = _utc_second(clock())
    return _plan(read_in(store), vcs, drafted, principal, now, _name(vcs, vault))


def apply(  # noqa: PLR0913 -- the apply's whole input, the dry run's own
    store: VaultStore,
    vcs: VaultVcs,
    drafted: Mapping[str, object] | None,
    principal: Principal,
    clock: Callable[[], datetime],
    *,
    vault: str | None = None,
) -> CharterApplied:
    """Approve ``drafted`` as ``principal``: one commit, none when nothing changes, or a refusal.

    The order of the refusals, each writing nothing, and why it is this order:

    1. ``ACCESS_DENIED``, by the transaction's backstop as it is built (it takes no lock): no
       draft and no state of the vault makes the act a non-person's, so nothing else is said.
    2. ``INVALID_ARGUMENT`` for any problem the dry run answers, the draft's or the checkout's,
       and ``INVALID_FRONTMATTER`` for a stored charter that is newer or unreadable: both
       before the lock, so a refused call never waits on it nor leaves a lock file.
    3. ``GIT_ERROR`` for a merge in progress, before the lock and again under it: the
       transaction clears a merge as a crash's remnant once it holds the lock, which would lose
       a person's merge, or a promote's left to be continued, begun while the apply waited.
    4. ``WRITER_FLOOR`` and ``LOCK_BUSY``, from the transaction as it takes the lock.
    5. Under the lock, 2 again: the checkout and the stored charter are read where the commit
       is made, so one that moved since the first look is refused with the plan's words.

    Then the charter is written when it differs from the stored one, and not otherwise: an
    equal draft makes no commit and leaves the stored stamp as it was.
    """
    name = _name(vcs, vault)
    now = _utc_second(clock())
    txn = _transaction(store, vcs, principal, name)
    _admitted(read_in(store), vcs, drafted, principal, now, name)
    with txn:
        planned = _admitted(read_in(store), vcs, drafted, principal, now, name)
        if planned.would_commit:
            assert planned.draft is not None  # a plan that would commit holds its draft
            txn.write(CHARTER_PATH, render(planned.draft))
    result = txn.result
    return CharterApplied(planned, result.commit_sha if result.changed else None, result.warnings())


def _name(vcs: VaultVcs, vault: str | None) -> str:
    return vault if vault is not None else vcs.root.name


def _plan(  # noqa: PLR0913 -- one plan's whole input, read by the caller
    stored: VaultCharterRead,
    vcs: VaultVcs,
    drafted: Mapping[str, object] | None,
    principal: Principal,
    now: UtcSecond,
    name: str,
) -> CharterPlan:
    checked = validate_draft(drafted)
    problems = (*_draft_problems(checked), *_checkout_problems(vcs, name))
    if problems or not isinstance(checked, Valid):
        return CharterPlan(problems, None, Changes("unchanged", ()))
    fields = checked.fields
    extra = stored.charter.extra if isinstance(stored, CharterSet) else {}
    draft = VaultCharter(
        schema_version=SCHEMA_VERSION,
        approved_at=now,
        approved_by=principal,
        extra=extra,
        **{field: getattr(fields, field) for field in FIELDS},
    )
    return CharterPlan((), draft, _changes(fields, stored))


def _draft_problems(checked: Valid | Invalid) -> tuple[PlanProblem, ...]:
    if isinstance(checked, Valid):
        return ()
    return tuple(_from_draft(problem) for problem in checked.problems)


def _from_draft(problem: DraftProblem) -> PlanProblem:
    return PlanProblem(problem.kind, problem.where, problem.message, problem.fix)


def _checkout_problems(vcs: VaultVcs, name: str) -> tuple[PlanProblem, ...]:
    # ``checkout_standing`` names the vault by the last segment of the path it is given.
    standing: CheckoutProblem | None = checkout_standing(vcs, name)
    if standing is None:
        return ()
    return (PlanProblem("checkout_off_default", CHECKOUT_WHERE, standing.message, standing.fix),)


def _changes(fields: DraftFields, stored: CharterSet | Absent | Unreadable) -> Changes:
    match stored:
        case Absent():
            return Changes("new", ())
        case Unreadable():
            return Changes("replaced", FIELDS)
        case CharterSet(charter=held):
            differing = tuple(n for n in FIELDS if getattr(held, n) != getattr(fields, n))
            return Changes("replaced" if differing else "unchanged", differing)


# --- the apply's refusals ------------------------------------------------------------------


class _CharterTransaction(VaultTransaction):
    """The apply's transaction: it admits no write while a merge is in progress.

    ``VaultTransaction.__enter__`` admits before it takes the lock and again under it, and only
    then clears a merge it finds; refusing in the admission is what keeps a merge begun between.
    """

    def __init__(self, store: VaultStore, vcs: VaultVcs, principal: Principal, name: str) -> None:
        super().__init__(
            store,
            vcs.root,
            TransactionOperation.VAULT_CHARTER_APPROVE,
            _ROOT_SLOT,
            _TITLE,
            principal=principal,
        )
        self._merge_vcs = vcs
        self._vault_name = name

    def _admit(self) -> int | None:
        _refuse_a_merge(self._merge_vcs, self._vault_name)
        return super()._admit()


def _transaction(
    store: VaultStore, vcs: VaultVcs, principal: Principal, name: str
) -> VaultTransaction:
    """The apply's one transaction, built before anything is read: its backstop speaks first."""
    try:
        return _CharterTransaction(store, vcs, principal, name)
    except KnoticaError as refused:
        if refused.code is not ErrorCode.ACCESS_DENIED:
            raise
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            refused.message,
            fix=(
                "Approving a vault's charter is a person's act: ask the person to approve it"
                f" with /knotica:charter --vault {name}."
            ),
        ) from refused


def _admitted(  # noqa: PLR0913 -- one look's whole input
    stored: VaultCharterRead,
    vcs: VaultVcs,
    drafted: Mapping[str, object] | None,
    principal: Principal,
    now: UtcSecond,
    name: str,
) -> CharterPlan:
    """The plan when an apply may write it; a problem, or a stored charter it may not replace, raises."""
    planned = _plan(stored, vcs, drafted, principal, now, name)
    _refuse_problems(planned, name)
    _refuse_an_unwritable(stored, name)
    return planned


def _refuse_problems(planned: CharterPlan, name: str) -> None:
    if not planned.problems:
        return
    count = len(planned.problems)
    first = planned.problems[0]
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"Approving {name}'s charter failed because the dry run answers {count}"
        f" problem{'s' if count != 1 else ''}; the first: {first.where}: {first.message}",
        # One problem's own fix is the act; several are each listed, with theirs, by a dry run.
        fix=first.fix
        if count == 1
        else "Fix each problem a dry run lists (mode=dry-run with the same charter), then apply.",
    )


def _refuse_an_unwritable(stored: VaultCharterRead, name: str) -> None:
    failed = f"Approving {name}'s charter failed because {name}'s charter"
    match stored:
        case Unreadable(reason=reason, detail=detail):
            why = f"{reason}: {detail}" if detail else reason
            raise KnoticaError(
                ErrorCode.INVALID_FRONTMATTER,
                f"{failed} cannot be read ({why}).",
                fix=(
                    f"A person restores {CHARTER_PATH} from the vault's history or removes it,"
                    " then approves the charter again."
                ),
            )
        case CharterSet(charter=held, newer=True):
            raise KnoticaError(
                ErrorCode.INVALID_FRONTMATTER,
                f"{failed} was written by a newer knotica (schema_version {held.schema_version}).",
                fix="Approve it with that newer knotica.",
            )


def _refuse_a_merge(vcs: VaultVcs, name: str) -> None:
    if vcs.is_merge_in_progress():
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"Approving {name}'s charter failed because a merge is in progress in {name}.",
            fix="Finish or abort the merge (a person's act), then run it again.",
        )
