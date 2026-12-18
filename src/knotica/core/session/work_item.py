"""A work item's name, the claim made on it, and the closed sets a session's answers share."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, NewType

from knotica.core import progress_journal
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal

__all__ = [
    "CLEARED_BY",
    "CheckId",
    "ClaimHandle",
    "ClaimHolder",
    "ClearedBy",
    "Collision",
    "Outcome",
    "UncleanCondition",
    "WorkItemName",
    "claims_collide",
    "fold",
    "holder_of",
    "parse_work_item",
]

#: A name that passed ``parse_work_item``. It is the only way to build one, so everything below
#: the adapter's edge holds a name that is safe in a journal entry and in a branch's name.
WorkItemName = NewType("WorkItemName", str)

#: The branch name of a claim: the value the write path takes to put commits on the claim.
ClaimHandle = NewType("ClaimHandle", str)

_PART_SEPARATOR = "/"
_LOCK_SUFFIX = ".lock"

# The journal states the alphabet and the length. Asking it, rather than copying its pattern,
# keeps one rule for what a work item may be called. ``validate`` judges a whole entry, so the
# title and body it also reads are given text that passes.
_PASSING_TITLE = "x"
_PASSING_BODY = "x"


class Collision(StrEnum):
    """How two claims cannot both exist: the same item, or one name inside the other's path."""

    SAME = "same"
    NESTS = "nests"


class Outcome(StrEnum):
    """What ``end`` does with an open claim. No outcome is ``None`` where it is held, never a value."""

    PUBLISH = "publish"
    KEEP_OPEN = "keep_open"


class CheckId(StrEnum):
    """The health check's twelve checks, in the order the check lists them."""

    OFF_DEFAULT_BRANCH = "off_default_branch"
    MERGE_IN_PROGRESS = "merge_in_progress"
    UNCOMMITTED_CHANGES = "uncommitted_changes"
    BELOW_WRITER_FLOOR = "below_writer_floor"
    JOURNAL_UNREADABLE = "journal_unreadable"
    WORK_AWAITING_REWORK = "work_awaiting_rework"
    REFUSED_REWORK = "refused_rework"
    ARENA_ABORTED = "arena_aborted"
    BASELINE_UNREACHABLE = "baseline_unreachable"
    INSTRUMENT_CHANGED = "instrument_changed"
    CANARY_ALARM = "canary_alarm"
    UNATTENDED_COMMITS = "unattended_commits"


class UncleanCondition(StrEnum):
    """What makes an exit unclean. The first three are checks one to three, under the same ids."""

    OFF_DEFAULT_BRANCH = "off_default_branch"
    MERGE_IN_PROGRESS = "merge_in_progress"
    UNCOMMITTED_CHANGES = "uncommitted_changes"
    CLAIM_UNCOMMITTED = "claim_uncommitted"
    MERGE_GUARDED_FILES = "merge_guarded_files"


#: Whose act clears a check: any principal's, or a person's (the principal kind ``human``).
ClearedBy = Literal["anyone", "human"]

# One entry per line: a test removes a line and expects the import to fail.
CLEARED_BY: Mapping[CheckId, ClearedBy] = MappingProxyType(
    {
        CheckId.OFF_DEFAULT_BRANCH: "anyone",
        CheckId.MERGE_IN_PROGRESS: "anyone",
        CheckId.UNCOMMITTED_CHANGES: "anyone",
        CheckId.BELOW_WRITER_FLOOR: "human",
        CheckId.JOURNAL_UNREADABLE: "anyone",
        CheckId.WORK_AWAITING_REWORK: "anyone",
        CheckId.REFUSED_REWORK: "anyone",
        CheckId.ARENA_ABORTED: "anyone",
        CheckId.BASELINE_UNREACHABLE: "human",
        CheckId.INSTRUMENT_CHANGED: "human",
        CheckId.CANARY_ALARM: "human",
        CheckId.UNATTENDED_COMMITS: "human",
    }
)


def _require_total(keys: Iterable[object]) -> None:
    """Refuse a table whose keys leave a check out or name something that is not one."""
    present = set(keys)
    off = sorted(str(item) for item in set(CheckId).symmetric_difference(present))
    if off:
        raise RuntimeError(f"CLEARED_BY must hold exactly the health checks; off by {off}")


_require_total(CLEARED_BY)


@dataclass(frozen=True)
class ClaimHolder:
    """Who holds a claim, as far as git shows: the principal of its first commit, the time of its newest.

    A claim holding no commit has neither. A claim whose first commit carries no principal block
    holds commits and has no principal.
    """

    principal: Principal | None
    newest_at: datetime | None

    def __post_init__(self) -> None:
        if self.newest_at is None and self.principal is not None:
            raise ValueError(
                "a claim with a first principal has no newest commit; it must have one"
            )
        if self.newest_at is not None and self.newest_at.utcoffset() != timedelta(0):
            raise ValueError(f"newest_at must be a UTC time with its zone; got {self.newest_at!r}")

    @property
    def holds_commits(self) -> bool:
        return self.newest_at is not None


def holder_of(first_principal: Principal | None, newest_at: datetime | None) -> ClaimHolder:
    """The holder from a branch's first commit's principal and its newest commit's time."""
    return ClaimHolder(first_principal, newest_at)


def parse_work_item(raw: str) -> WorkItemName:
    """The name as a ``WorkItemName``, or ``INVALID_ARGUMENT`` naming the rule it breaks.

    The journal's rules come first (a name is not empty, is at most 64 characters and uses
    letters, digits, '.', '_', '/' and '-'), then the rules git applies to a ref name.
    """
    if not raw:
        raise _refusal("work_item is empty.", "Give work_item 1 to 64 characters.")
    problem = progress_journal.validate(_PASSING_TITLE, _PASSING_BODY, raw)
    if problem is not None:
        raise _refusal(problem.message, problem.fix)
    broken = _git_rule_broken(raw)
    if broken is not None:
        rule, fix = broken
        raise _refusal(f"work_item {raw!r} {rule}.", fix)
    return WorkItemName(raw)


def fold(name: WorkItemName) -> str:
    """The key two names share when they differ only in letter case."""
    return name.casefold()


def claims_collide(first: WorkItemName, second: WorkItemName) -> Collision | None:
    """Whether one branch can sit beside the other, compared case-folded.

    A claim ``a`` and a claim ``a/b`` cannot both be refs: git keeps a ref as a file, so ``a``
    would have to be a file and a directory at once.
    """
    folded_first, folded_second = fold(first), fold(second)
    if folded_first == folded_second:
        return Collision.SAME
    if _is_under(folded_first, folded_second) or _is_under(folded_second, folded_first):
        return Collision.NESTS
    return None


def _is_under(name: str, ancestor: str) -> bool:
    return name.startswith(ancestor + _PART_SEPARATOR)


def _git_rule_broken(name: str) -> tuple[str, str] | None:
    """The first of git's ref-name rules the name breaks, as the rule and its fix, or ``None``."""
    if ".." in name:
        return "contains '..'", "Remove the '..' from work_item."
    for part in name.split(_PART_SEPARATOR):
        if not part:
            return (
                "has an empty part (a leading, trailing or doubled '/')",
                "Put a name between every two '/' of work_item and none at its ends.",
            )
        if part.startswith("."):
            return (
                f"has a part ({part!r}) that begins with '.'",
                "Start every '/'-separated part of work_item with a letter, digit, '_' or '-'.",
            )
        if part.endswith("."):
            return (
                f"has a part ({part!r}) that ends with '.'",
                "End every '/'-separated part of work_item with a letter, digit, '_' or '-'.",
            )
        if part.casefold().endswith(_LOCK_SUFFIX):
            return (
                f"has a part ({part!r}) that ends with '.lock'",
                "Rename the part: git reserves the '.lock' ending for its own lock files.",
            )
    return None


def _refusal(message: str, fix: str) -> KnoticaError:
    return KnoticaError(ErrorCode.INVALID_ARGUMENT, message, fix)
