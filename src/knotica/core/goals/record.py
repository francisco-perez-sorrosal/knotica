"""The goals record and the charter: their types, their one parser and their one renderer.

A topic keeps ``<topic>/.knotica/goals.json`` (the goals and where each one stands) and
``<topic>/.knotica/charter.json`` (what the topic covers, in the owner's words). Both are
machine records a person may also edit by hand or a newer build may have written, so this
module is the only place text becomes a typed value and back:

* ``parse_goals`` and ``parse_charter`` read the file's text once, at the boundary. What
  they return is a record, ``Absent`` (no file) or ``Unreadable`` (a file that cannot be
  trusted); nothing downstream re-checks a field.
* ``render_goals`` and ``render_charter`` are the one writer of the text: known fields in
  a fixed order, then every field this build does not know, exactly as it was read, so an
  older build rewriting a record never drops what a newer one added.
* A record of a higher ``schema_version`` is read for the fields known here and reports
  ``writable`` false; the writers refuse it.

The module is pure and imports the standard library and ``principal`` only: the rule that
decides a verdict lives elsewhere and reads these types, never the other way round.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Literal, NewType, assert_never, get_args

from knotica.core.principal import Principal, PrincipalError, PrincipalKind, Surface

SCHEMA_VERSION = 1

# Limits of the values a record may hold (the approval's drafting rules read the same numbers).
TEXT_MIN = 10
TEXT_MAX = 300
CITE_MIN = 1
CITE_MAX = 8
SUMMARY_MAX = 1024
AREAS_MAX = 12
AREA_MAX = 120
OWNER_WORDS_MAX = 2000

_KNOTICA_FOLDER = ".knotica"
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_UTC_SHAPE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_GOAL_ID_SHAPE = re.compile(r"g-\d{3,}")
_COMMIT_SHAPE = re.compile(r"[0-9a-f]{7,64}")
_NOT_ANSWERED = "not_answered"


class Malformed(ValueError):
    """A value or a stored record breaks a rule of the records; the message says which."""


GoalId = NewType("GoalId", str)
CitationKey = NewType("CitationKey", str)
GoalText = NewType("GoalText", str)
UtcSecond = NewType("UtcSecond", str)
CommitId = NewType("CommitId", str)

Verdict = Literal["pass", "fail"]
Reason = Literal["no_citations", "unresolved_citation", "must_cite_not_cited"]
Runner = Literal["compiled", "baseline"]
UnreadableReason = Literal["malformed", "read_failed"]

_VERDICTS: tuple[Verdict, ...] = get_args(Verdict)
_REASONS: tuple[Reason, ...] = get_args(Reason)
_RUNNERS: tuple[Runner, ...] = get_args(Runner)
_KINDS: tuple[PrincipalKind, ...] = get_args(PrincipalKind)
_SURFACES: tuple[Surface, ...] = get_args(Surface)


def goals_path(topic: str) -> str:
    return f"{topic}/{_KNOTICA_FOLDER}/goals.json"


def charter_path(topic: str) -> str:
    return f"{topic}/{_KNOTICA_FOLDER}/charter.json"


# --- the values ---------------------------------------------------------------------------


def fold_text(text: str) -> str:
    """The form in which two questions count as the same: case folded, runs of spaces collapsed."""
    return " ".join(text.casefold().split())


def parse_goal_id(raw: object) -> GoalId:
    if not isinstance(raw, str) or _GOAL_ID_SHAPE.fullmatch(raw) is None:
        raise Malformed(f"{raw!r} is not a goal id (g- and three or more digits)")
    return GoalId(raw)


def mint_goal_id(number: int) -> GoalId:
    return GoalId(f"g-{number:03d}")


def goal_number(goal_id: GoalId) -> int:
    return int(goal_id[2:])


def parse_goal_text(raw: object) -> GoalText:
    """A question or a sibling: one line of ``TEXT_MIN`` to ``TEXT_MAX`` code points."""
    text = _one_line(raw, TEXT_MIN, TEXT_MAX)
    return GoalText(text)


def parse_citation_key(raw: object) -> CitationKey:
    """The name of a stored source without ``.md``; compared by exact string equality."""
    if not isinstance(raw, str) or not raw:
        raise Malformed(f"a citation key must be a non-empty string, not {raw!r}")
    if "/" in raw or "\\" in raw or raw.startswith(".") or raw.endswith(".md"):
        raise Malformed(f"{raw!r} is a path or a file name, not the name of a stored source")
    if any(unicodedata.category(char) == "Cc" for char in raw):
        raise Malformed("a citation key holds a control character")
    return CitationKey(raw)


def _parse_utc(raw: object) -> UtcSecond:
    if not isinstance(raw, str) or _UTC_SHAPE.fullmatch(raw) is None:
        raise Malformed(f"{raw!r} is not a UTC time to the second (YYYY-MM-DDTHH:MM:SSZ)")
    try:
        datetime.strptime(raw, _UTC_FORMAT)
    except ValueError as error:
        raise Malformed(f"{raw!r} is not a real time") from error
    return UtcSecond(raw)


def _parse_commit(raw: object) -> CommitId:
    if not isinstance(raw, str) or _COMMIT_SHAPE.fullmatch(raw) is None:
        raise Malformed(f"{raw!r} is not a commit id")
    return CommitId(raw)


def _one_line(raw: object, low: int, high: int) -> str:
    if not isinstance(raw, str) or raw.splitlines() != [raw]:
        raise Malformed("a text must be one non-empty line")
    if not low <= len(raw) <= high:
        raise Malformed(f"a text holds {low} to {high} characters, this one {len(raw)}")
    return raw


# --- the goals record ---------------------------------------------------------------------


@dataclass(frozen=True)
class Evidence:
    """One answer to a goal's question and what the verdict rule made of it."""

    at: UtcSecond
    asked_at_commit: CommitId
    requested_by: Principal
    model: str
    runner: Runner
    answer: str
    answer_truncated: bool
    cited: tuple[str, ...]
    pages_used: tuple[str, ...]
    unresolved: tuple[str, ...]
    matched: tuple[str, ...]
    verdict: Verdict
    reasons: tuple[Reason, ...]
    extra: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (self.verdict == "pass") != (not self.reasons):
            raise Malformed(f"verdict {self.verdict!r} disagrees with reasons {list(self.reasons)}")


@dataclass(frozen=True)
class Answered:
    evidence: Evidence


@dataclass(frozen=True)
class NotAnswered:
    """The sibling's model request failed; the goal's close stands without it."""


SiblingOutcome = Answered | NotAnswered


@dataclass(frozen=True)
class NeverClosed:
    pass


@dataclass(frozen=True)
class Closed:
    """The time of the first close, which never changes, and how the sibling fared then."""

    closed_at: UtcSecond
    sibling_check: SiblingOutcome


@dataclass(frozen=True)
class CheckState:
    """Where a goal stands: the history of its checks and whether it was ever closed."""

    checks_run: int
    checks_passed: int
    last_check: Evidence | None
    closure: NeverClosed | Closed

    def __post_init__(self) -> None:
        if not 0 <= self.checks_passed <= self.checks_run:
            raise Malformed(f"checks_passed {self.checks_passed} is not within 0 to checks_run")
        if (self.last_check is None) != (self.checks_run == 0):
            raise Malformed("last_check is present exactly when checks_run is above zero")
        if isinstance(self.closure, Closed) and self.checks_passed == 0:
            raise Malformed("closed_at is set but no check ever passed")

    @property
    def passes(self) -> bool:
        return self.last_check is not None and self.last_check.verdict == "pass"


@dataclass(frozen=True)
class Current:
    pass


@dataclass(frozen=True)
class Retired:
    at: UtcSecond


@dataclass(frozen=True)
class Goal:
    """A question the topic must answer from named sources; its text never changes under its id."""

    id: GoalId
    question: GoalText
    must_cite: tuple[CitationKey, ...]
    sibling: GoalText
    life: Current | Retired
    check: CheckState
    extra: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not CITE_MIN <= len(self.must_cite) <= CITE_MAX:
            raise Malformed(f"{self.id}: must_cite holds {CITE_MIN} to {CITE_MAX} keys")
        if len(set(self.must_cite)) != len(self.must_cite):
            raise Malformed(f"{self.id}: must_cite names a key twice")
        if fold_text(self.sibling) == fold_text(self.question):
            raise Malformed(f"{self.id}: the sibling repeats the question")


@dataclass(frozen=True)
class GoalsRecord:
    """Every goal of a topic, current ones first in priority order, then retired ones."""

    schema_version: int
    next_id: int
    goals: tuple[Goal, ...]
    extra: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.schema_version < 1 or self.next_id < 1:
            raise Malformed("schema_version and next_id start at 1")
        ids = [goal.id for goal in self.goals]
        if len(set(ids)) != len(ids):
            raise Malformed("a goal id appears twice")
        unminted = [goal_id for goal_id in ids if goal_number(goal_id) >= self.next_id]
        if unminted:
            raise Malformed(f"{unminted[0]} is not below next_id {self.next_id}")

    @property
    def writable(self) -> bool:
        return self.schema_version <= SCHEMA_VERSION


# --- the charter --------------------------------------------------------------------------


@dataclass(frozen=True)
class Charter:
    """What a topic is for, in the owner's words; written only together with the goals."""

    schema_version: int
    summary: str
    covers: tuple[str, ...]
    leaves_out: tuple[str, ...]
    owner_words: str
    approved_at: UtcSecond
    approved_by: Principal
    extra: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.schema_version < 1:
            raise Malformed("schema_version starts at 1")
        _within("summary", 1, SUMMARY_MAX, self.summary)
        _within("owner_words", 1, OWNER_WORDS_MAX, self.owner_words)
        _check_areas("covers", self.covers, 1)
        _check_areas("leaves_out", self.leaves_out, 0)

    @property
    def writable(self) -> bool:
        return self.schema_version <= SCHEMA_VERSION


def _within(name: str, low: int, high: int, text: str) -> None:
    if not low <= len(text) <= high:
        raise Malformed(f"{name} holds {low} to {high} characters, not {len(text)}")


def _check_areas(name: str, areas: tuple[str, ...], least: int) -> None:
    if not least <= len(areas) <= AREAS_MAX:
        raise Malformed(f"{name} holds {least} to {AREAS_MAX} entries, not {len(areas)}")
    if len(set(areas)) != len(areas):
        raise Malformed(f"{name} names an entry twice")
    for area in areas:
        _one_line(area, 1, AREA_MAX)


# --- what a read may find -----------------------------------------------------------------


@dataclass(frozen=True)
class Absent:
    """There is no file."""


@dataclass(frozen=True)
class Unreadable:
    """There is a file nothing may rely on; a reader that failed to read it says ``read_failed``."""

    reason: UnreadableReason
    detail: str = ""


GoalsRead = GoalsRecord | Absent | Unreadable
CharterRead = Charter | Absent | Unreadable


# --- parsing ------------------------------------------------------------------------------


def parse_goals(text: str | None) -> GoalsRead:
    if text is None:
        return Absent()
    try:
        return _goals_from(_load_object(text))
    except Malformed as error:
        return Unreadable("malformed", str(error))


def parse_charter(text: str | None) -> CharterRead:
    if text is None:
        return Absent()
    try:
        return _charter_from(_load_object(text))
    except Malformed as error:
        return Unreadable("malformed", str(error))


def _load_object(text: str) -> dict[str, object]:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise Malformed(f"not valid JSON: {error}") from error
    return _object_of(data)


def _goals_from(data: dict[str, object]) -> GoalsRecord:
    raw_goals = _get(data, "goals", list)
    goals: list[Goal] = []
    for index, raw in enumerate(raw_goals):
        with _at(f"goals[{index}]"):
            goals.append(_goal_from(_object_of(raw)))
    return GoalsRecord(
        schema_version=_get(data, "schema_version", int),
        next_id=_get(data, "next_id", int),
        goals=tuple(goals),
        extra=_unknown(data, _wire_keys(GoalsRecord)),
    )


def _goal_from(data: dict[str, object]) -> Goal:
    must_cite = _get(data, "must_cite", list)
    return Goal(
        id=parse_goal_id(_need(data, "id")),
        question=parse_goal_text(_need(data, "question")),
        must_cite=tuple(parse_citation_key(key) for key in must_cite),
        sibling=parse_goal_text(_need(data, "sibling")),
        life=_life_from(data),
        check=_check_from(data),
        extra=_unknown(data, _GOAL_KEYS),
    )


_GOAL_KEYS = frozenset(
    {
        "id",
        "question",
        "must_cite",
        "sibling",
        "retired_at",
        "passes",
        "closed_at",
        "checks_run",
        "checks_passed",
        "last_check",
        "sibling_check",
    }  # fmt: skip
)


def _life_from(data: dict[str, object]) -> Current | Retired:
    retired_at = data.get("retired_at")
    return Current() if retired_at is None else Retired(_parse_utc(retired_at))


def _check_from(data: dict[str, object]) -> CheckState:
    last_check = data.get("last_check")
    with _at("last_check"):
        evidence = None if last_check is None else _evidence_from(_object_of(last_check))
    state = CheckState(
        checks_run=_get(data, "checks_run", int),
        checks_passed=_get(data, "checks_passed", int),
        last_check=evidence,
        closure=_closure_from(data),
    )
    if _get(data, "passes", bool) != state.passes:
        raise Malformed("passes disagrees with the verdict of last_check")
    return state


def _closure_from(data: dict[str, object]) -> NeverClosed | Closed:
    closed_at = data.get("closed_at")
    sibling_check = data.get("sibling_check")
    if closed_at is None:
        if sibling_check is not None:
            raise Malformed("sibling_check is set but the goal was never closed")
        return NeverClosed()
    if sibling_check is None:
        raise Malformed("closed_at is set but sibling_check is not")
    with _at("sibling_check"):
        return Closed(_parse_utc(closed_at), _sibling_from(sibling_check))


def _sibling_from(raw: object) -> SiblingOutcome:
    if raw == _NOT_ANSWERED:
        return NotAnswered()
    return Answered(_evidence_from(_object_of(raw)))


def _evidence_from(data: dict[str, object]) -> Evidence:
    return Evidence(
        at=_parse_utc(_need(data, "at")),
        asked_at_commit=_parse_commit(_need(data, "asked_at_commit")),
        requested_by=_principal_from(_need(data, "requested_by")),
        model=_get(data, "model", str),
        runner=_choice(_get(data, "runner", str), _RUNNERS, "runner"),
        answer=_get(data, "answer", str),
        answer_truncated=_get(data, "answer_truncated", bool),
        cited=_strings(data, "cited"),
        pages_used=_strings(data, "pages_used"),
        unresolved=_strings(data, "unresolved"),
        matched=_strings(data, "matched"),
        verdict=_choice(_get(data, "verdict", str), _VERDICTS, "verdict"),
        reasons=tuple(_choice(reason, _REASONS, "reasons") for reason in _strings(data, "reasons")),
        extra=_unknown(data, _wire_keys(Evidence)),
    )


def _charter_from(data: dict[str, object]) -> Charter:
    return Charter(
        schema_version=_get(data, "schema_version", int),
        summary=_get(data, "summary", str),
        covers=_strings(data, "covers"),
        leaves_out=_strings(data, "leaves_out"),
        owner_words=_get(data, "owner_words", str),
        approved_at=_parse_utc(_need(data, "approved_at")),
        approved_by=_principal_from(_need(data, "approved_by")),
        extra=_unknown(data, _wire_keys(Charter)),
    )


def _principal_from(raw: object) -> Principal:
    data = _object_of(raw)
    kind = _choice(_get(data, "kind", str), _KINDS, "kind")
    surface = _choice(_get(data, "surface", str), _SURFACES, "surface")
    try:
        return Principal(kind, _get(data, "id", str), surface)
    except PrincipalError as error:
        raise Malformed(str(error)) from error


# Field readers: each names the field it found wanting, and `_at` adds where the field sits.


@contextmanager
def _at(path: str) -> Iterator[None]:
    try:
        yield
    except Malformed as error:
        raise Malformed(f"{path}: {error}") from error


def _need(data: Mapping[str, object], key: str) -> object:
    if key not in data:
        raise Malformed(f"{key} is missing")
    return data[key]


def _get[T](data: Mapping[str, object], key: str, kind: type[T]) -> T:
    value = _need(data, key)
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise Malformed(f"{key} must be of type {kind.__name__}, not {value!r}")
    return value


def _strings(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    values = _get(data, key, list)
    if not all(isinstance(value, str) for value in values):
        raise Malformed(f"{key} must be a list of strings")
    return tuple(values)


def _object_of(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise Malformed(f"a JSON object was expected, not {raw!r}")
    return raw


def _choice[T: str](raw: str, allowed: tuple[T, ...], what: str) -> T:
    for option in allowed:
        if option == raw:
            return option
    raise Malformed(f"{what} must be one of {', '.join(allowed)}, not {raw!r}")


def _wire_keys(record: type) -> frozenset[str]:
    return frozenset(item.name for item in fields(record)) - {"extra"}


def _unknown(data: Mapping[str, object], known: frozenset[str]) -> dict[str, object]:
    return {key: value for key, value in data.items() if key not in known}


# --- rendering ----------------------------------------------------------------------------


def render_goals(record: GoalsRecord) -> str:
    known: dict[str, object] = {
        "schema_version": record.schema_version,
        "next_id": record.next_id,
        "goals": [_goal_json(goal) for goal in record.goals],
    }
    return _dump(known, record.extra)


def render_charter(charter: Charter) -> str:
    known: dict[str, object] = {
        "schema_version": charter.schema_version,
        "summary": charter.summary,
        "covers": list(charter.covers),
        "leaves_out": list(charter.leaves_out),
        "owner_words": charter.owner_words,
        "approved_at": charter.approved_at,
        "approved_by": _principal_json(charter.approved_by),
    }
    return _dump(known, charter.extra)


def _dump(known: dict[str, object], extra: Mapping[str, object]) -> str:
    return json.dumps(_with_extra(known, extra), indent=2, ensure_ascii=False) + "\n"


def _with_extra(known: dict[str, object], extra: Mapping[str, object]) -> dict[str, object]:
    return {**known, **{key: value for key, value in extra.items() if key not in known}}


def _goal_json(goal: Goal) -> dict[str, object]:
    check = goal.check
    known: dict[str, object] = {
        "id": goal.id,
        "question": goal.question,
        "must_cite": list(goal.must_cite),
        "sibling": goal.sibling,
        "retired_at": _retired_at_json(goal.life),
        "passes": check.passes,
        "closed_at": _closed_at_json(check.closure),
        "checks_run": check.checks_run,
        "checks_passed": check.checks_passed,
        "last_check": None if check.last_check is None else _evidence_json(check.last_check),
    }
    if isinstance(check.closure, Closed):
        known["sibling_check"] = _sibling_json(check.closure.sibling_check)
    return _with_extra(known, goal.extra)


def _retired_at_json(life: Current | Retired) -> str | None:
    match life:
        case Current():
            return None
        case Retired(at=at):
            return at
        case _:
            assert_never(life)


def _closed_at_json(closure: NeverClosed | Closed) -> str | None:
    match closure:
        case NeverClosed():
            return None
        case Closed(closed_at=closed_at):
            return closed_at
        case _:
            assert_never(closure)


def _sibling_json(outcome: SiblingOutcome) -> dict[str, object] | str:
    match outcome:
        case NotAnswered():
            return _NOT_ANSWERED
        case Answered(evidence=evidence):
            return _evidence_json(evidence)
        case _:
            assert_never(outcome)


def _evidence_json(evidence: Evidence) -> dict[str, object]:
    known: dict[str, object] = {
        "at": evidence.at,
        "asked_at_commit": evidence.asked_at_commit,
        "requested_by": _principal_json(evidence.requested_by),
        "model": evidence.model,
        "runner": evidence.runner,
        "verdict": evidence.verdict,
        "reasons": list(evidence.reasons),
        "cited": list(evidence.cited),
        "matched": list(evidence.matched),
        "unresolved": list(evidence.unresolved),
        "pages_used": list(evidence.pages_used),
        "answer": evidence.answer,
        "answer_truncated": evidence.answer_truncated,
    }
    return _with_extra(known, evidence.extra)


def _principal_json(principal: Principal) -> dict[str, str]:
    return {"kind": principal.kind, "id": principal.id, "surface": principal.surface}
