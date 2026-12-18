"""A work item's name and the claim made on it: the parse rules and the claim collision rule."""

from __future__ import annotations

from enum import StrEnum
from typing import NewType

from knotica.core import progress_journal
from knotica.core.errors import ErrorCode, KnoticaError

__all__ = [
    "ClaimHandle",
    "Collision",
    "WorkItemName",
    "claims_collide",
    "fold",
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
