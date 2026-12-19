"""The one guarded reader of a topic's goals and charter, and what is answered from them.

Every unit that wants a topic's goals reads them here. A damaged or unreadable file is a
state of the answer, never an exception, so a topic's pass rate failing cannot hide the
rest of its row on a status surface:

* ``read_goals_files`` reads both files through ``goals.record``'s parser and says what it
  found: ``Absent``, ``Unreadable`` (``malformed`` or ``read_failed``) or the record.
* ``goals_summary`` derives the pass rate from them, and ``read_goals`` answers the
  ``goals.read`` shape, paged by an opaque cursor.
* ``revealed_siblings`` lists the siblings whose goals have closed, as the golden review's
  candidates.

Every goal and sibling reaches a caller through ``goals.project``; this module never reads
a goal's ``sibling`` itself, which is what keeps it sealed until its goal first closes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, get_args

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.project import (
    Counted,
    GoalsSummary,
    NoneApproved,
    charter_dict,
    goal_item,
    golden_candidate,
    summary_dict,
)
from knotica.core.goals.record import (
    Absent,
    CharterRead,
    Current,
    Goal,
    GoalsRead,
    GoalsRecord,
    Unreadable,
    charter_path,
    goals_path,
    parse_charter,
    parse_goals,
)
from knotica.core.topics import require_topic
from knotica.search.cursor import Cursor, InvalidCursorError, decode_cursor, encode_cursor
from knotica.store import VaultStore

Which = Literal["all", "failing", "passing"]
WHICH_VALUES: tuple[Which, ...] = get_args(Which)

LIMIT_MIN = 1
LIMIT_MAX = 50

NO_CHARTER_NEXT = (
    "No charter yet. Draft one with the owner: "
    "improve action=goals goals_action=charter mode=dry-run returns the drafting rules."
)

_CURSOR_FIX = "Read again without a cursor."
_DIGEST_HEX = 16


@dataclass(frozen=True)
class GoalsFiles:
    """What a topic's two record files held when they were read."""

    goals: GoalsRead
    charter: CharterRead


# --- reading the files ------------------------------------------------------------------------


def read_goals_files(store: VaultStore, topic: str) -> GoalsFiles:
    """Both files of ``topic``, each read on its own; a file's content never raises."""
    return GoalsFiles(
        goals=_read_record(store, goals_path(topic), parse_goals),
        charter=_read_record(store, charter_path(topic), parse_charter),
    )


def _read_record[R](
    store: VaultStore, path: str, parse: Callable[[str | None], R]
) -> R | Unreadable:
    """What ``parse`` makes of the file's text; a file the store cannot return is unreadable."""
    try:
        text: str | None = store.read_text(path)
    except FileNotFoundError:
        text = None
    except UnicodeDecodeError as error:
        return Unreadable("malformed", f"not valid UTF-8: {error}")
    except OSError as error:
        return Unreadable("read_failed", f"{type(error).__name__}")
    return parse(text)


def goals_summary(files: GoalsFiles) -> GoalsSummary:
    """The pass rate: one function for every surface that shows it.

    A damaged record is the rate's own state and is never counted. With no goals record, a
    charter that is set means nothing is approved yet and one that cannot be read is the
    topic's damage; a record whose goals are all retired also reads as none approved.
    """
    match files.goals:
        case Unreadable() as damaged:
            return damaged
        case Absent():
            return _without_goals(files.charter)
        case GoalsRecord() as record:
            return _counted(_current(record))


def _without_goals(charter: CharterRead) -> GoalsSummary:
    match charter:
        case Absent():
            return Absent()
        case Unreadable() as damaged:
            return damaged
        case _:
            return NoneApproved()


def _counted(current: list[Goal]) -> GoalsSummary:
    if not current:
        return NoneApproved()
    return Counted(sum(goal.check.passes for goal in current), len(current))


def _current(record: GoalsRecord) -> list[Goal]:
    return [goal for goal in record.goals if isinstance(goal.life, Current)]


# --- goals.read -------------------------------------------------------------------------------


def read_goals(
    store: VaultStore, topic: str, *, which: str, limit: int, cursor: str
) -> dict[str, object]:
    """The ``goals.read`` answer: the rate, the charter and one page of the current goals.

    The page is bounded by ``limit`` alone. A cursor binds the filter, the offset and a
    digest of the ids it filters to, so a goal list that changed since it was minted is
    refused rather than paged wrongly.
    """
    topic = require_topic(store, topic)
    chosen = _parse_which(which)
    page_size = _parse_limit(limit)
    files = read_goals_files(store, topic)
    ranked = _ranked(files.goals, chosen)
    offset = _resolve_offset(cursor, chosen, ranked)
    page = ranked[offset : offset + page_size]
    end = offset + page_size
    has_more = end < len(ranked)
    answer: dict[str, object] = {
        "topic": topic,
        "goals": summary_dict(goals_summary(files)),
        "charter": charter_dict(files.charter),
        "items": [goal_item(goal, rank) for rank, goal in page],
        "total_count": len(ranked),
        "has_more": has_more,
        "next_cursor": _mint(chosen, end, ranked) if has_more else None,
    }
    if isinstance(files.charter, Absent):
        answer["next"] = NO_CHARTER_NEXT
    return answer


def _parse_which(which: str) -> Which:
    for option in WHICH_VALUES:
        if option == which:
            return option
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"which must be one of {', '.join(WHICH_VALUES)}, got {which!r}",
        fix=f"Pass which as one of: {', '.join(WHICH_VALUES)}.",
    )


def _parse_limit(limit: int) -> int:
    if not LIMIT_MIN <= limit <= LIMIT_MAX:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"limit must be in {LIMIT_MIN}..{LIMIT_MAX}, got {limit}",
            fix=f"Pass limit between {LIMIT_MIN} and {LIMIT_MAX}.",
        )
    return limit


def _ranked(goals: GoalsRead, which: Which) -> list[tuple[int, Goal]]:
    """The current goals the filter keeps, each with its rank among all current goals."""
    if not isinstance(goals, GoalsRecord):
        return []
    ranked = enumerate(_current(goals), start=1)
    if which == "all":
        return list(ranked)
    wanted = which == "passing"
    return [(rank, goal) for rank, goal in ranked if goal.check.passes is wanted]


# --- the cursor -------------------------------------------------------------------------------


def _mint(which: Which, offset: int, ranked: list[tuple[int, Goal]]) -> str:
    return encode_cursor(Cursor(query=which, sort=_list_digest(ranked), offset=offset))


def _resolve_offset(cursor: str, which: Which, ranked: list[tuple[int, Goal]]) -> int:
    if not cursor:
        return 0
    try:
        decoded = decode_cursor(cursor)
    except InvalidCursorError as error:
        raise _stale_cursor(str(error)) from error
    if (
        decoded.query != which
        or decoded.sort != _list_digest(ranked)
        or decoded.offset > len(ranked)
    ):
        raise _stale_cursor("The cursor was minted for another filter or another list of goals.")
    return decoded.offset


def _list_digest(ranked: list[tuple[int, Goal]]) -> str:
    ids = "\n".join(goal.id for _, goal in ranked)
    return hashlib.sha256(ids.encode("utf-8")).hexdigest()[:_DIGEST_HEX]


def _stale_cursor(message: str) -> KnoticaError:
    return KnoticaError(ErrorCode.INVALID_CURSOR, message, fix=_CURSOR_FIX)


# --- revealed siblings ------------------------------------------------------------------------


def revealed_siblings(store: VaultStore, topic: str) -> list[dict[str, object]]:
    """The golden review's candidates: each answered sibling of a goal that has closed.

    A goal whose sibling is still sealed, or whose sibling's request failed, offers none.
    A retired goal's sibling stays revealed: it was revealed when the goal closed.
    """
    goals = read_goals_files(store, topic).goals
    if not isinstance(goals, GoalsRecord):
        return []
    candidates = (golden_candidate(goal) for goal in goals.goals)
    return [candidate for candidate in candidates if candidate is not None]
