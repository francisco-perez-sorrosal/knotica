"""Read the session protocol's answers: begin's bearings and recommendation, the claim's handle
and copy, and end's entry, commit, claim fate, conditions and notes.

Each reader turns the wire's fields into the words the scenarios speak (an open claim is a
``claim``, the principal kind ``human`` is a ``person``, a check's place is its number in the
list of twelve) and refuses, with a message that says what is missing, an answer that lacks a
field the design gives it. Nothing here calls the system: ``drivers.session_protocol`` does, and
re-exports every name this module defines.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The eight bearings, in the specification's order.
BEARINGS = ("progress", "commits", "goals", "gaps", "hot", "budget", "health", "in_flight")
#: The checks of the health check whose act is a person's, by their place in the list.
PERSONS_CHECKS = frozenset({4, 9, 10, 11, 12})


@dataclass(frozen=True)
class Reply:
    """One act's answer on either surface: refused or not, its code, its words, its body."""

    refused: bool
    code: str | None
    message: str
    answer: dict[str, Any]
    text: str


# ---------------------------------------------------------------------------
# Reading an answer of ``begin``
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CommitLine:
    sha: str
    at: str
    subject: str
    principal: tuple[str, str] | None  # (kind, id), or None when the commit names no principal


@dataclass(frozen=True)
class Commits:
    state: str  # "present" or "unreadable"
    items: list[CommitLine]
    reason: str | None = None


@dataclass(frozen=True)
class GoalLine:
    goal_id: str
    rank: int
    question: str
    checks_run: int
    last_verdict: str | None
    last_at: str | None


@dataclass(frozen=True)
class Goals:
    state: str  # absent | none_approved | counted | unreadable
    passing: int | None
    total: int | None
    failing: int | None
    items: list[GoalLine]
    words: str  # every word the bearing says, for what it tells the caller to do
    reason: str | None = None


@dataclass(frozen=True)
class GapLine:
    gap_id: str
    origin: str
    question: str
    detected_at: str


@dataclass(frozen=True)
class Gaps:
    open_by_origin: dict[str, int]  # measured, reported, retracted
    open_total: int
    answered_in_vault: int
    items: list[GapLine]


@dataclass(frozen=True)
class Budget:
    state: str  # "not tracked"
    words: str
    ceilings: dict[str, float]  # "tokens" and "usd"
    labels: dict[str, str]  # each ceiling's label, by the same keys


@dataclass(frozen=True)
class Check:
    ok: bool
    count: int | None
    cleared_by: str  # "anyone" or "person"
    fix: str


@dataclass(frozen=True)
class FlightLine:
    work_item: str
    branch: str
    commits: int | None = None  # an open claim's count of commits
    first_principal: tuple[str, str] | None = None  # (kind, id) of its first commit
    newest_at: str | None = None


@dataclass(frozen=True)
class Flight:
    open_claims: list[FlightLine]
    published: list[FlightLine]
    refused: list[FlightLine]
    totals: dict[str, int] = field(default_factory=dict)  # "open", "published", "refused"


@dataclass(frozen=True)
class Recommendation:
    kind: str  # "claim", "check", "goal", "gap" or "nothing"
    work_item: str | None
    check: int | None  # the check's place in the health check's list, for kind "check"
    reason: str
    judged_for: str  # the principal kind it was judged for


#: The twelve checks of the quick health check, in the order of its list (the wire's ids).
HEALTH_CHECKS = (
    "off_default_branch",
    "merge_in_progress",
    "uncommitted_changes",
    "below_writer_floor",
    "journal_unreadable",
    "work_awaiting_rework",
    "refused_rework",
    "arena_aborted",
    "baseline_unreachable",
    "instrument_changed",
    "canary_alarm",
    "unattended_commits",
)
#: How a recommendation's kind and a check's clearer are spelled on the wire, where the
#: scenarios' words differ: an open claim is a claim, and a person is the principal kind human.
_RECOMMENDED_KIND = {"open_claim": "claim"}
#: A bearing the scenarios call by one name and the wire by another.
_WIRE_BEARING = {"in_flight": "work_in_flight"}
_CLEARED_BY = {"human": "person"}


def _bearings(reply: Reply) -> dict[str, Any]:
    assert not reply.refused, f"begin was refused: {reply.text}"
    bearings = reply.answer.get("bearings")
    assert isinstance(bearings, dict), f"begin's answer holds no 'bearings' object: {reply.text}"
    return bearings


def _bearing(reply: Reply, name: str) -> dict[str, Any]:
    bearings = _bearings(reply)
    assert name in bearings, f"begin's bearings hold no '{name}'; they hold {sorted(bearings)}"
    assert isinstance(bearings[name], dict), f"begin's '{name}' is not an object: {bearings[name]}"
    return bearings[name]


def _principal(wire: dict[str, Any] | None) -> tuple[str, str] | None:
    return None if wire is None else (wire["kind"], wire["id"])


def bearings_answered(reply: Reply) -> set[str]:
    """Which of ``BEARINGS`` the answer holds as a field of its own."""
    bearings = reply.answer.get("bearings")
    wire = {name: _WIRE_BEARING.get(name, name) for name in BEARINGS}
    return {name for name in BEARINGS if isinstance(bearings, dict) and wire[name] in bearings}


def progress_tail(reply: Reply) -> dict[str, Any]:
    return dict(_bearing(reply, "progress"))


def hot_bearing(reply: Reply) -> dict[str, Any]:
    return dict(_bearing(reply, "hot"))


def recent_commits(reply: Reply) -> Commits:
    wire = _bearing(reply, "commits")
    lines = [
        CommitLine(item["commit"], item["at"], item["subject"], _principal(item.get("principal")))
        for item in wire.get("items", [])
    ]
    return Commits(wire["state"], lines, wire.get("reason"))


def failing_goals(reply: Reply) -> Goals:
    wire = _bearing(reply, "goals")
    lines = []
    for item in wire.get("items", []):
        last = item.get("last_check") or {}
        lines.append(
            GoalLine(
                item["id"],
                item["rank"],
                item["question"],
                item["checks_run"],
                last.get("verdict"),
                last.get("at"),
            )
        )
    return Goals(
        state=wire["state"],
        passing=wire.get("passing"),
        total=wire.get("total"),
        failing=wire.get("failing"),
        items=lines,
        words=str(wire.get("note", "")),
        reason=wire.get("reason"),
    )


def open_gaps(reply: Reply) -> Gaps:
    wire = _bearing(reply, "gaps")
    lines = [
        GapLine(item["gap_id"], item["origin"], item["question"], item["detected_at"])
        for item in wire.get("items", [])
    ]
    by_origin = {origin: wire.get(origin, 0) for origin in ("measured", "reported", "retracted")}
    return Gaps(by_origin, wire.get("open_total", 0), wire.get("answered_in_vault", 0), lines)


def budget(reply: Reply) -> Budget:
    """The budget as stated: its state and its words, and the one evaluation run's ceilings
    (the entry of scope ``evaluation_run``, which the design keeps whatever is added beside it)."""
    wire = _bearing(reply, "budget")
    runs = [c for c in wire.get("ceilings", []) if c.get("scope") == "evaluation_run"]
    assert len(runs) == 1, f"begin's budget holds {len(runs)} evaluation_run ceilings: {wire}"
    label = runs[0]["scope"].replace("_", " ")
    return Budget(
        state=str(wire["state"]).replace("_", " "),
        words=str(wire.get("note", "")),
        ceilings={"tokens": runs[0]["max_tokens"], "usd": runs[0]["max_usd"]},
        labels={"tokens": label, "usd": label},
    )


def health(reply: Reply) -> list[Check]:
    """The twelve checks in their order; none when the check as a whole is unreadable."""
    wire = _bearing(reply, "health")
    checks = wire.get("checks", [])
    named = [check["check"] for check in checks]
    assert not checks or named == list(HEALTH_CHECKS), f"the checks are not the twelve: {named}"
    return [
        Check(
            ok=check["state"] == "ok",
            count=check.get("count"),
            cleared_by=_CLEARED_BY.get(check.get("cleared_by", ""), check.get("cleared_by", "")),
            fix=check.get("fix", ""),
        )
        for check in checks
    ]


def in_flight(reply: Reply) -> Flight:
    wire = _bearing(reply, "work_in_flight")

    def listed(kind: str) -> dict[str, Any]:
        return wire.get(kind) or {"total_count": 0, "items": []}

    claims, at_gate, for_rework = listed("open_claims"), listed("awaiting_gate"), listed(
        "awaiting_rework"
    )  # fmt: skip
    return Flight(
        open_claims=[
            FlightLine(
                item["work_item"],
                item["candidate"],
                item["commits"],
                _principal(item.get("holder")),
                item.get("last_commit_at"),
            )
            for item in claims["items"]
        ],
        published=[
            FlightLine(item["work_item"], item["branch"], newest_at=item.get("last_commit_at"))
            for item in at_gate["items"]
        ],
        refused=[
            FlightLine(item["work_item"], item["branch"], newest_at=item.get("last_commit_at"))
            for item in for_rework["items"]
        ],
        totals={
            "open": claims["total_count"],
            "published": at_gate["total_count"],
            "refused": for_rework["total_count"],
        },
    )


def recommendation(reply: Reply) -> Recommendation:
    assert not reply.refused, f"begin was refused: {reply.text}"
    wire = reply.answer.get("recommendation")
    assert isinstance(wire, dict), f"begin's answer holds no 'recommendation': {reply.text}"
    check = wire.get("check")
    assert check is None or check in HEALTH_CHECKS, (
        f"the recommended check is none of them: {check}"
    )
    return Recommendation(
        kind=_RECOMMENDED_KIND.get(wire["kind"], wire["kind"]),
        work_item=wire.get("work_item"),
        check=None if check is None else HEALTH_CHECKS.index(check) + 1,
        reason=wire["why"],
        judged_for=wire["judged_for"],
    )


# ---------------------------------------------------------------------------
# Reading an answer of the claim and of ``end``
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Note:
    files: list[str]
    fix: str


@dataclass(frozen=True)
class Ended:
    entry: dict[str, Any] | None  # the entry appended, or the one a dry run would append
    commit: str | None
    claim: str | None  # "published", "removed", "kept open", or None
    published_branch: str | None
    conditions: dict[int, str]  # in a dry run: each condition of the unclean exit, with its fix
    notes: list[Note]


#: The five conditions of an unclean exit by their place in the list, as ``end`` names them.
UNCLEAN_CONDITIONS = (
    "off_default_branch",
    "merge_in_progress",
    "uncommitted_changes",
    "claim_uncommitted",
    "merge_guarded_files",
)
#: What became of the claim, as ``end`` answers it and as the scenarios say it.
_FATE = {"published": "published", "removed": "removed", "kept_open": "kept open", "none": None}


def _answered(reply: Reply, act: str) -> dict[str, Any]:
    assert not reply.refused, f"{act} was refused: {reply.text}"
    return reply.answer


def _field(answer: dict[str, Any], name: str) -> Any:
    assert name in answer, f"the answer holds no '{name}'; it holds {sorted(answer)}"
    return answer[name]


def copy_named(reply: Reply) -> Path:
    """Where an answer of the claim says the claim's own copy lies."""
    copy = Path(_field(_answered(reply, "the claim"), "copy"))
    assert copy.is_absolute(), f"the claim names its copy by a relative path: {copy}"
    return copy


def started_from(reply: Reply) -> str | None:
    """The branch of the refused work an answer of the claim says it started from, or None
    when it says it started from no refused work."""
    return _field(_answered(reply, "the claim"), "restored_from")


def handle(reply: Reply) -> str:
    candidate = _field(_answered(reply, "the claim"), "candidate")
    assert isinstance(candidate, str) and candidate, (
        f"the claim's handle is not a name: {candidate!r}"
    )
    return candidate


def ended(reply: Reply) -> Ended:
    answer = _answered(reply, "end")
    claim_result = _field(answer, "claim")
    assert claim_result["result"] in _FATE, (
        f"end gives the claim a fate it does not name: {claim_result}"
    )
    conditions = {}
    for unclean in _field(answer, "unclean"):
        assert unclean["condition"] in UNCLEAN_CONDITIONS, (
            f"a condition outside the five: {unclean}"
        )
        conditions[UNCLEAN_CONDITIONS.index(unclean["condition"]) + 1] = unclean["fix"]
    return Ended(
        entry=_field(answer, "entry"),
        commit=_field(answer, "commit"),
        claim=_FATE[claim_result["result"]],
        published_branch=claim_result.get("published_branch"),
        conditions=conditions,
        notes=[Note(list(note.get("paths", [])), note["fix"]) for note in _field(answer, "notes")],
    )


def answer_naming_no_surface(reply: Reply) -> dict[str, Any]:
    """An act's answer with the one value that names the surface it was called through set
    aside: the ``surface`` of the principal of the entry the act wrote (``mcp`` from the tool,
    ``cli`` from the command line). Every other field and value is kept as answered; an answer
    that wrote no entry is returned whole."""
    answer = _answered(reply, "the act")
    entry = answer.get("entry")
    if not isinstance(entry, dict) or not isinstance(entry.get("principal"), dict):
        return answer
    principal = {k: v for k, v in entry["principal"].items() if k != "surface"}
    return {**answer, "entry": {**entry, "principal": principal}}


def refusal(reply: Reply) -> tuple[str, str]:
    """What a refusal says: its message, and its fix (what to do instead). The fix is the
    error's own field where the answer carries one, else the message's words after "To fix:"."""
    assert reply.refused, f"the act was not refused: {reply.text}"
    message, _, tail = reply.message.partition("To fix:")
    error = reply.answer.get("error")
    return message, (error.get("fix") if isinstance(error, dict) else None) or tail.strip()


def unclean_conditions(reply: Reply) -> dict[int, str]:
    """The conditions an unclean exit's refusal names, by their number, each with the refusal's
    fix, which gives every condition's own in list order."""
    message, fix = refusal(reply)
    named = re.findall(r"`(\w+)`:", message)
    return {UNCLEAN_CONDITIONS.index(name) + 1: fix for name in named if name in UNCLEAN_CONDITIONS}


def flight_counts(row: dict[str, Any]) -> tuple[int, int, int]:
    """An overview topic row's open claims, published work and refused work."""
    counts = _field(row, "work_in_flight")
    return counts["open_claims"], counts["awaiting_gate"], counts["awaiting_rework"]


#: The two causes a refused work's listing can give, in the specification's words.
REFUSED_BY_THE_GATE, EVALUATION_FAILED = "refused", "evaluation failed"


_CAUSE_ON_THE_WIRE = {"refused": REFUSED_BY_THE_GATE, "evaluation_failed": EVALUATION_FAILED}


def refusal_causes(reply: Reply) -> dict[str, str]:
    """Each refused work item begin lists as awaiting rework, with its cause:
    ``REFUSED_BY_THE_GATE`` or ``EVALUATION_FAILED``."""
    listed = _bearing(reply, "work_in_flight").get("awaiting_rework") or {"items": []}
    return {item["work_item"]: _CAUSE_ON_THE_WIRE[item["reason"]] for item in listed["items"]}
