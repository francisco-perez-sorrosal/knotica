"""The charter step's rules: parse a request once, then draft an approval or name what is wrong.

``parse_request`` is the one parse of what a caller sends: it refuses a request of the
wrong *shape* (a list where text belongs) and leaves every question of *content* (too long,
a source that is not stored) to ``approve``, which reports each as a ``Problem`` so the
owner sees them all at once. ``approve`` is pure: the records as they stand, the request,
the names of the stored sources, the clock and the principal go in; the records an apply
would write, what changed and the problems come out. Nothing is read or written here, which
is also why a dry-run and an apply cannot disagree about the same inputs.

What a draft may not do is the point of the module: a goal's ``question``, ``must_cite``
and ``sibling`` never change under its id, an id once minted is never minted again, and a
retired goal never comes back. Kept goals pass through as the very objects that were stored,
so a revision cannot touch a check state it does not own.

The module imports the standard library, the records beneath it and the error type only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal, assert_never, get_args

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.project import Counted, GoalsSummary, NoneApproved
from knotica.core.goals.record import (
    AREA_MAX,
    AREAS_MAX,
    CITE_MAX,
    CITE_MIN,
    OWNER_WORDS_MAX,
    SCHEMA_VERSION,
    SUMMARY_MAX,
    TEXT_MAX,
    TEXT_MIN,
    Absent,
    Charter,
    CheckState,
    Current,
    Goal,
    GoalsRecord,
    Malformed,
    NeverClosed,
    Retired,
    UtcSecond,
    fold_text,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
)
from knotica.core.principal import Principal

MAX_CURRENT_GOALS = 30

Mode = Literal["dry-run", "apply"]
_MODES: tuple[Mode, ...] = get_args(Mode)

# What `field_empty` and `field_too_long` mean for a text that is under its minimum or over
# its maximum, or (for the one-line fields) runs over more than one line; `too_many_items`
# also covers an entry named twice in one list.
ProblemKind = Literal[
    "charter_required",
    "field_empty",
    "field_too_long",
    "too_many_items",
    "too_many_goals",
    "duplicate_question",
    "must_cite_unknown",
    "goal_id_unknown",
    "goal_text_changed",
    "goal_unaccounted",
    "retired_id_reused",
]
PROBLEM_KINDS: tuple[ProblemKind, ...] = get_args(ProblemKind)

RULES: Mapping[str, str] = MappingProxyType(
    {
        "summary": (
            f"One paragraph of at most {SUMMARY_MAX:,} characters: "
            "what the topic is for and when to ask it."
        ),
        "covers": (
            f"1 to {AREAS_MAX} short phrases, each at most {AREA_MAX} characters: "
            "the areas the topic answers."
        ),
        "leaves_out": (
            f"0 to {AREAS_MAX} short phrases: "
            "areas a reader might expect here that the topic does not answer."
        ),
        "owner_words": "The owner's own sentences, verbatim; never the client's paraphrase.",
        "goal_list": (
            "The full ordered list of current goals, highest priority first, "
            f"at most {MAX_CURRENT_GOALS}; start with 3 to 10. "
            f"Each is one question the wiki should answer ({TEXT_MIN} to {TEXT_MAX} characters); "
            f"`must_cite`, {CITE_MIN} to {CITE_MAX} keys of stored sources of this topic "
            "exactly as stored, any one of which an answer must cite; "
            "and `sibling`, a second question on the same sources, "
            "kept sealed until the goal first closes and answered then. "
            "Keep a goal by passing its id with its question, sources and sibling unchanged."
        ),
        "retire": (
            "Ids of current goals to retire. "
            "Every current goal appears in `goal_list` or in `retire`."
        ),
        "closing": (
            "Every goal starts failing. It closes only when "
            "`improve action=goals goals_action=check` (billed) answers it through query, "
            "cites `must_cite`, and every citation resolves."
        ),
    }
)


# --- the request ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CharterDraft:
    """The charter as the caller drafted it; its content is judged by ``approve``."""

    summary: str
    covers: tuple[str, ...]
    leaves_out: tuple[str, ...]
    owner_words: str


@dataclass(frozen=True)
class Keep:
    """An existing goal kept: its id with the text it was approved with."""

    id: str
    question: str
    must_cite: tuple[str, ...]
    sibling: str


@dataclass(frozen=True)
class New:
    question: str
    must_cite: tuple[str, ...]
    sibling: str


@dataclass(frozen=True)
class ApprovalRequest:
    """``charter`` and ``goal_list`` are ``None`` when the caller keeps what is stored."""

    mode: Mode
    charter: CharterDraft | None
    goal_list: tuple[Keep | New, ...] | None
    retire: tuple[str, ...]


_REQUEST_KEYS = ("mode", "charter", "goal_list", "retire")
_CHARTER_KEYS = ("summary", "covers", "leaves_out", "owner_words")
_GOAL_KEYS = ("id", "question", "must_cite", "sibling")


def parse_request(raw: object) -> ApprovalRequest:
    data = _mapping(raw, "the request", _REQUEST_KEYS)
    mode = data.get("mode", "dry-run")
    if mode not in _MODES:
        raise _refused("mode", f"one of: {', '.join(_MODES)}")
    return ApprovalRequest(
        mode=mode,
        charter=_charter_draft(data.get("charter")),
        goal_list=_goal_list(data.get("goal_list")),
        retire=_texts(data.get("retire", []), "retire"),
    )


def _charter_draft(raw: object) -> CharterDraft | None:
    if raw is None:
        return None
    data = _mapping(raw, "charter", _CHARTER_KEYS)
    return CharterDraft(
        summary=_text(data.get("summary", ""), "charter.summary"),
        covers=_texts(data.get("covers", []), "charter.covers"),
        leaves_out=_texts(data.get("leaves_out", []), "charter.leaves_out"),
        owner_words=_text(data.get("owner_words", ""), "charter.owner_words"),
    )


def _goal_list(raw: object) -> tuple[Keep | New, ...] | None:
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise _refused("goal_list", "an array of goals")
    return tuple(_goal_entry(entry, index) for index, entry in enumerate(raw))


def _goal_entry(raw: object, index: int) -> Keep | New:
    where = f"goal_list[{index}]"
    data = _mapping(raw, where, _GOAL_KEYS)
    question = _text(data.get("question", ""), f"{where}.question")
    must_cite = _texts(data.get("must_cite", []), f"{where}.must_cite")
    sibling = _text(data.get("sibling", ""), f"{where}.sibling")
    goal_id = data.get("id")
    if goal_id is None:
        return New(question, must_cite, sibling)
    return Keep(_text(goal_id, f"{where}.id"), question, must_cite, sibling)


def _mapping(raw: object, name: str, allowed: tuple[str, ...]) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise _refused(name, "an object")
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise _refused(
            name,
            f"an object with only these fields: {', '.join(allowed)} ({unknown[0]!r} is not one)",
        )
    return raw


def _text(raw: object, name: str) -> str:
    if not isinstance(raw, str):
        raise _refused(name, "text")
    return raw


def _texts(raw: object, name: str) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise _refused(name, "an array of text")
    return tuple(_text(item, f"{name}[{index}]") for index, item in enumerate(raw))


def _refused(name: str, expected: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{name} must be {expected}.",
        fix=f"Pass {name} as {expected}.",
    )


# --- the answer -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    kind: ProblemKind
    where: str
    message: str
    fix: str


@dataclass(frozen=True)
class Changes:
    """``added`` are the new goals' questions; ``kept`` and ``retired`` are goal ids."""

    added: tuple[str, ...]
    kept: tuple[str, ...]
    retired: tuple[str, ...]
    reordered: bool


@dataclass(frozen=True)
class Draft:
    """What an apply would write. While ``problems`` stand there is nothing to write, so
    ``charter`` and ``record`` are ``None`` and ``goals_after`` reads as stored."""

    charter: Charter | None
    record: GoalsRecord | None
    changes: Changes
    goals_after: GoalsSummary | Absent
    problems: tuple[Problem, ...]
    would_change: bool


_NO_CHANGES = Changes((), (), (), False)


def approve(
    stored: GoalsRecord | None,
    stored_charter: Charter | None,
    request: ApprovalRequest,
    stored_names: frozenset[str],
    now: UtcSecond,
    principal: Principal,
) -> Draft:
    """Draft the approval; the caller has already refused a record it may not rewrite."""
    for record in (stored, stored_charter):
        if record is not None and not record.writable:
            raise ValueError("a record of a newer schema version is read, never drafted over")
    entries = _entries(stored, request)
    problems = [
        *_charter_problems(request.charter, stored_charter),
        *_goal_problems(entries, request, stored, stored_names),
    ]
    if problems:
        summary = _summary(stored_charter, stored)
        return Draft(None, None, _NO_CHANGES, summary, tuple(problems), False)
    charter = _charter_after(request.charter, stored_charter, now, principal)
    record = _record_after(stored, entries, request.retire, now)
    changes = _changes(stored, entries, request.retire)
    would_change = record != stored or charter != stored_charter
    return Draft(charter, record, changes, _summary(charter, record), (), would_change)


def _entries(stored: GoalsRecord | None, request: ApprovalRequest) -> tuple[Keep | New, ...]:
    """The goal list the call means: its own, or the stored current goals less those retired."""
    if request.goal_list is not None:
        return request.goal_list
    return tuple(
        Keep(goal.id, goal.question, goal.must_cite, goal.sibling)
        for goal in _current(stored)
        if goal.id not in request.retire
    )


def _by_id(record: GoalsRecord | None) -> dict[str, Goal]:
    return {} if record is None else {str(goal.id): goal for goal in record.goals}


def _current(record: GoalsRecord | None) -> list[Goal]:
    return [] if record is None else [g for g in record.goals if isinstance(g.life, Current)]


def _summary(charter: Charter | None, record: GoalsRecord | None) -> GoalsSummary | Absent:
    if charter is None:
        return Absent()
    current = _current(record)
    if not current:
        return NoneApproved()
    return Counted(sum(goal.check.passes for goal in current), len(current))


# --- the problems ---------------------------------------------------------------------------


def _problem(kind: ProblemKind, where: str, message: str, fix: str) -> Problem:
    return Problem(kind, where, message, fix)


def _charter_problems(draft: CharterDraft | None, stored: Charter | None) -> list[Problem]:
    if draft is None:
        if stored is not None:
            return []
        return [
            _problem(
                "charter_required",
                "charter",
                "this topic has no charter yet, and a first approval needs one",
                "Draft the charter with the owner and pass it as `charter`.",
            )
        ]
    return [
        *_text_problems("charter.summary", draft.summary, 1, SUMMARY_MAX, one_line=False),
        *_areas_problems("covers", draft.covers, 1),
        *_areas_problems("leaves_out", draft.leaves_out, 0),
        *_text_problems(
            "charter.owner_words", draft.owner_words, 1, OWNER_WORDS_MAX, one_line=False
        ),
    ]


def _text_problems(where: str, text: str, low: int, high: int, *, one_line: bool) -> list[Problem]:
    if not text.strip() or len(text) < low:
        return [
            _problem(
                "field_empty",
                where,
                f"{where} holds {len(text)} characters; at least {max(low, 1)} are needed",
                f"Give {where} at least {max(low, 1)} characters.",
            )
        ]
    if len(text) > high:
        return [
            _problem(
                "field_too_long",
                where,
                f"{where} holds {len(text):,} characters; at most {high:,} are allowed",
                f"Shorten {where} to {high:,} characters or fewer.",
            )
        ]
    if one_line and text.splitlines() != [text]:
        return [
            _problem(
                "field_too_long",
                where,
                f"{where} runs over more than one line",
                f"Write {where} on one line.",
            )
        ]
    return []


def _areas_problems(name: str, areas: tuple[str, ...], least: int) -> list[Problem]:
    where = f"charter.{name}"
    problems: list[Problem] = []
    if len(areas) < least:
        problems.append(
            _problem(
                "field_empty",
                where,
                f"{where} needs at least {least} entry",
                f"Name at least {least} in {where}.",
            )
        )
    problems.extend(_list_size_problems(where, areas, AREAS_MAX))
    for index, area in enumerate(areas):
        problems.extend(_text_problems(f"{where}[{index}]", area, 1, AREA_MAX, one_line=True))
    return problems


def _list_size_problems(where: str, items: tuple[str, ...], most: int) -> list[Problem]:
    if len(items) > most:
        return [
            _problem(
                "too_many_items",
                where,
                f"{where} holds {len(items)} entries; at most {most} are allowed",
                f"Keep {most} or fewer in {where}.",
            )
        ]
    if len(set(items)) != len(items):
        return [
            _problem(
                "too_many_items",
                where,
                f"{where} names an entry twice",
                f"Name each entry of {where} once.",
            )
        ]
    return []


def _goal_problems(
    entries: tuple[Keep | New, ...],
    request: ApprovalRequest,
    stored: GoalsRecord | None,
    stored_names: frozenset[str],
) -> list[Problem]:
    by_id = _by_id(stored)
    problems: list[Problem] = []
    if len(entries) > MAX_CURRENT_GOALS:
        problems.append(
            _problem(
                "too_many_goals",
                "goal_list",
                f"goal_list holds {len(entries)} goals; at most {MAX_CURRENT_GOALS} may be current",
                "Retire goals, or drop some from the list, to stay within the limit.",
            )
        )
    for index, entry in enumerate(entries):
        where = f"goal_list[{index}]"
        match entry:
            case Keep():
                problems.extend(_keep_problems(where, entry, by_id, request.retire))
            case New():
                problems.extend(_new_problems(where, entry, stored_names))
            case _:
                assert_never(entry)
    problems.extend(_retire_problems(request.retire, by_id))
    problems.extend(_unaccounted_problems(entries, request, stored))
    problems.extend(_duplicate_problems(entries))
    return problems


def _keep_problems(
    where: str, entry: Keep, by_id: Mapping[str, Goal], retiring: tuple[str, ...]
) -> list[Problem]:
    goal = by_id.get(entry.id)
    if goal is None:
        return [
            _problem(
                "goal_id_unknown",
                f"{where}.id",
                f"{entry.id!r} is not a goal of this topic",
                "Keep a goal by the id `improve action=goals goals_action=read` lists.",
            )
        ]
    if isinstance(goal.life, Retired) or entry.id in retiring:
        return [
            _problem(
                "retired_id_reused",
                f"{where}.id",
                f"{entry.id} is retired, and a retired goal is never current again",
                "Leave it out of goal_list; to ask the question again, add a new goal.",
            )
        ]
    if (entry.question, entry.must_cite, entry.sibling) != (
        goal.question,
        goal.must_cite,
        goal.sibling,
    ):
        return [
            _problem(
                "goal_text_changed",
                where,
                f"{entry.id}: a goal's question, sources and sibling are fixed; "
                "retire it and add a new one",
                f"Pass {entry.id} with the text it was approved with, or retire it and add a new goal.",
            )
        ]
    return []


def _new_problems(where: str, entry: New, stored_names: frozenset[str]) -> list[Problem]:
    return [
        *_text_problems(f"{where}.question", entry.question, TEXT_MIN, TEXT_MAX, one_line=True),
        *_text_problems(f"{where}.sibling", entry.sibling, TEXT_MIN, TEXT_MAX, one_line=True),
        *_cite_problems(f"{where}.must_cite", entry.must_cite, stored_names),
    ]


def _cite_problems(
    where: str, keys: tuple[str, ...], stored_names: frozenset[str]
) -> list[Problem]:
    problems: list[Problem] = []
    if len(keys) < CITE_MIN:
        problems.append(
            _problem(
                "field_empty",
                where,
                f"{where} needs at least {CITE_MIN} key",
                f"Name at least {CITE_MIN} stored source in {where}.",
            )
        )
    problems.extend(_list_size_problems(where, keys, CITE_MAX))
    for index, key in enumerate(keys):
        if not _is_stored_key(key, stored_names):
            problems.append(
                _problem(
                    "must_cite_unknown",
                    f"{where}[{index}]",
                    f"no source {key!r} is stored in this topic",
                    "Pass the key of a stored source exactly as stored; "
                    "store the source first if it is new.",
                )
            )
    return problems


def _is_stored_key(key: str, stored_names: frozenset[str]) -> bool:
    try:
        parse_citation_key(key)
    except Malformed:
        return False
    return key in stored_names


def _retire_problems(retire: tuple[str, ...], by_id: Mapping[str, Goal]) -> list[Problem]:
    problems: list[Problem] = []
    for index, goal_id in enumerate(retire):
        goal = by_id.get(goal_id)
        if goal is None:
            problems.append(
                _problem(
                    "goal_id_unknown",
                    f"retire[{index}]",
                    f"{goal_id!r} is not a goal of this topic",
                    "Retire a goal by the id `improve action=goals goals_action=read` lists.",
                )
            )
        elif isinstance(goal.life, Retired):
            problems.append(
                _problem(
                    "retired_id_reused",
                    f"retire[{index}]",
                    f"{goal_id} is already retired",
                    "Leave it out of retire.",
                )
            )
    return problems


def _unaccounted_problems(
    entries: tuple[Keep | New, ...], request: ApprovalRequest, stored: GoalsRecord | None
) -> list[Problem]:
    accounted = {entry.id for entry in entries if isinstance(entry, Keep)} | set(request.retire)
    return [
        _problem(
            "goal_unaccounted",
            "goal_list",
            f"{goal.id} is a current goal in neither goal_list nor retire",
            f"Keep {goal.id} in goal_list or name it in retire.",
        )
        for goal in _current(stored)
        if goal.id not in accounted
    ]


def _duplicate_problems(entries: tuple[Keep | New, ...]) -> list[Problem]:
    """A text equal to an earlier one once case and spaces are folded; kept goals are read first,
    so a new goal is the one that repeats a kept goal."""
    ordered = [*_indexed(entries, Keep), *_indexed(entries, New)]
    seen: dict[str, str] = {}
    problems: list[Problem] = []
    for index, entry in ordered:
        for field in ("question", "sibling"):
            where = f"goal_list[{index}].{field}"
            folded = fold_text(getattr(entry, field))
            if not folded:
                continue
            if folded not in seen:
                seen[folded] = where
                continue
            problems.append(
                _problem(
                    "duplicate_question",
                    where,
                    f"{where} repeats {seen[folded]}, ignoring letter case and extra spaces",
                    "Ask something different: every question and sibling of the current goals is its own.",
                )
            )
    return problems


def _indexed(
    entries: tuple[Keep | New, ...], kind: type[Keep] | type[New]
) -> list[tuple[int, Keep | New]]:
    return [(index, entry) for index, entry in enumerate(entries) if isinstance(entry, kind)]


# --- what an apply writes -------------------------------------------------------------------


def _charter_after(
    draft: CharterDraft | None, stored: Charter | None, now: UtcSecond, principal: Principal
) -> Charter:
    """The stored charter whenever the words are the same, so an unchanged call keeps its stamp."""
    if draft is None:
        if stored is None:
            raise ValueError("no charter to approve")
        return stored
    if stored is not None and _same_words(draft, stored):
        return stored
    return Charter(
        schema_version=SCHEMA_VERSION,
        summary=draft.summary,
        covers=draft.covers,
        leaves_out=draft.leaves_out,
        owner_words=draft.owner_words,
        approved_at=now,
        approved_by=principal,
        extra={} if stored is None else stored.extra,
    )


def _same_words(draft: CharterDraft, stored: Charter) -> bool:
    return (draft.summary, draft.covers, draft.leaves_out, draft.owner_words) == (
        stored.summary,
        stored.covers,
        stored.leaves_out,
        stored.owner_words,
    )


def _record_after(
    stored: GoalsRecord | None,
    entries: tuple[Keep | New, ...],
    retire: tuple[str, ...],
    now: UtcSecond,
) -> GoalsRecord:
    by_id = _by_id(stored)
    next_number = 1 if stored is None else stored.next_id
    current: list[Goal] = []
    for entry in entries:
        match entry:
            case Keep(id=goal_id):
                current.append(by_id[goal_id])
            case New():
                current.append(_new_goal(entry, next_number))
                next_number += 1
            case _:
                assert_never(entry)
    already_retired = [g for g in by_id.values() if isinstance(g.life, Retired)]
    newly_retired = [
        replace(by_id[goal_id], life=Retired(now)) for goal_id in dict.fromkeys(retire)
    ]
    return GoalsRecord(
        schema_version=SCHEMA_VERSION,
        next_id=next_number,
        goals=(*current, *already_retired, *newly_retired),
        extra={} if stored is None else stored.extra,
    )


def _new_goal(entry: New, number: int) -> Goal:
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(entry.question),
        must_cite=tuple(parse_citation_key(key) for key in entry.must_cite),
        sibling=parse_goal_text(entry.sibling),
        life=Current(),
        check=CheckState(0, 0, None, NeverClosed()),
    )


def _changes(
    stored: GoalsRecord | None, entries: tuple[Keep | New, ...], retire: tuple[str, ...]
) -> Changes:
    kept = tuple(entry.id for entry in entries if isinstance(entry, Keep))
    added = tuple(entry.question for entry in entries if isinstance(entry, New))
    stored_order = [goal.id for goal in _current(stored) if goal.id in kept]
    return Changes(added, kept, tuple(dict.fromkeys(retire)), reordered=list(kept) != stored_order)
