"""A vault's charter approval: the two-phase act, a dry run and an apply, that is a person's alone.

:func:`plan` is the dry run, and the apply's first half: it says what an approval would store and
whether it would commit, reads the working tree and the checkout, and writes nothing, asks no
model and takes no lock. Its problems are the draft's and the checkout's: a stored charter the
apply would refuse (newer, malformed, a link) is the apply's refusal, read again under its lock.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from knotica.core.goals.record import SCHEMA_VERSION, Absent, Unreadable
from knotica.core.operations.goals_record import CheckoutProblem, checkout_standing, _utc_second
from knotica.core.principal import Principal
from knotica.core.vault_charter import (
    FIELDS,
    RULES,
    CharterSet,
    DraftFields,
    DraftProblem,
    Invalid,
    ProblemKind,
    Valid,
    VaultCharter,
    read_in,
    validate_draft,
)
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = ["CharterPlan", "Changes", "PlanProblem", "plan"]

#: The record's seven kinds of problem are the draft's; the checkout's is the vault's, so the
#: closed set of the record is never widened (a stored record cannot break it).
type PlanProblemKind = ProblemKind | Literal["checkout_off_default"]
type ChangeState = Literal["new", "replaced", "unchanged"]

CHECKOUT_WHERE = "vault"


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


def plan(
    store: VaultStore,
    vcs: VaultVcs,
    drafted: Mapping[str, object] | None,
    principal: Principal,
    clock: Callable[[], datetime],
) -> CharterPlan:
    """What approving ``drafted`` as ``principal`` would do; ``None`` is a draft with nothing."""
    now = _utc_second(clock())
    stored = read_in(store)
    checked = validate_draft(drafted)
    problems = (*_draft_problems(checked), *_checkout_problems(vcs))
    if problems or not isinstance(checked, Valid):
        return CharterPlan(problems, None, Changes("unchanged", ()))
    fields = checked.fields
    extra = stored.charter.extra if isinstance(stored, CharterSet) else {}
    draft = VaultCharter(
        schema_version=SCHEMA_VERSION,
        approved_at=now,
        approved_by=principal,
        extra=extra,
        **{name: getattr(fields, name) for name in FIELDS},
    )
    return CharterPlan((), draft, _changes(fields, stored))


def _draft_problems(checked: Valid | Invalid) -> tuple[PlanProblem, ...]:
    if isinstance(checked, Valid):
        return ()
    return tuple(_from_draft(problem) for problem in checked.problems)


def _from_draft(problem: DraftProblem) -> PlanProblem:
    return PlanProblem(problem.kind, problem.where, problem.message, problem.fix)


def _checkout_problems(vcs: VaultVcs) -> tuple[PlanProblem, ...]:
    standing: CheckoutProblem | None = checkout_standing(vcs, vcs.root)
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
