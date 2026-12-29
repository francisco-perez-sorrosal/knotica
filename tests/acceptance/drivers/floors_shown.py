"""The floors' switch, the verdicts' read, and what each surface shows of a verdict.

Every function that raises ``UnboundDriverError`` stands for a surface the design has not named
yet; the words it raises with say what the scenarios need of it. The rest is bound at the base:
the vault read as it stood at a commit, the census of units and git.

The words are the scenarios': the switch is ``ON`` or ``OFF``; what became of a candidate is
``WAITING``, ``MERGED`` or ``REFUSED``; a refusal's reason is ``FLOORS_FAILED`` or one of the
other five of the closed list, spelled as the interface spells them; a condition of the written
rule is ``MET``, ``NOT_MET``, ``NOT_STATED`` or ``NOT_CHECKED``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers import UnboundDriverError
from drivers.control_center import Configured, topic_row, wiki_status, write_config
from drivers.entry_points import Declaration, _data
from drivers.evaluations import CliRun
from drivers.floors_answers import Audit, Verdict
from drivers.floors_gate import Candidate, _candidate
from drivers.floors_world import Edit, plant
from drivers.session_answers import Reply
from drivers.session_protocol import APPLY, DRY_RUN, MCP, begin
from drivers.session_world import TOPIC, VAULT
from support.vault import run_git

ON, OFF = "on", "off"
WAITING, MERGED, REFUSED = "waiting", "merged", "refused"
FLOORS_FAILED = "floors failed"
WORSE_THAN_BASELINE, MERGE_GUARDED = "worse", "merge_guarded"
MERGE_CONFLICTED, EVALUATION_FAILED = "merge_conflicted", "evaluation_failed"

#: The conditions of the written rule for turning the switch on, and how each one reads.
PLANTED_FAULTS, AUDITS = "planted faults", "audits"
FALSIFIER, INSTALLS = "falsifier", "installs"
MET, NOT_MET = "met", "not met"
NOT_STATED, NOT_CHECKED = "not stated", "not checked"

PERSON = Declaration("human", "owner")


# ---------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    """One condition of the written rule, as the preview shows it."""

    state: str
    says: str
    failed: int | None = None  # of the audits: candidates with a failed verdict, knotica's count
    audited: int | None = None  # and the two numbers the caller stated
    wrong: int | None = None


@dataclass(frozen=True)
class SwitchAnswer:
    now: str
    asked: str
    failed_in_all: int  # how many of the topic's recorded verdicts failed
    failed_by_floor: dict[str, int]
    condition: str  # the whole written rule, in the answer's words
    committed: bool
    rules_version: str
    build: str
    conditions: dict[str, Condition]  # by its name, one of the four above


def switch(
    state: str,
    *,
    mode: str = DRY_RUN,
    topic: str = TOPIC,
    vault: str = VAULT,
    audited: int | None = None,
    wrong: int | None = None,
    declaration: Declaration | None = None,
    surface: str = MCP,
) -> Reply:
    raise UnboundDriverError(
        "the floors' switch: an act of class instrument, on the tool surface and on the command "
        "line, that takes a topic, a vault, the state asked for, the mode (a dry run by "
        "default), and how many failed verdicts were audited and how many of those were wrong"
    )


def switch_with_no_mode_given(state: str, *, surface: str = MCP) -> Reply:
    raise UnboundDriverError("the floors' switch called with no mode at all")


def read_switch(reply: Reply) -> SwitchAnswer:
    raise UnboundDriverError(
        "the switch's answer: the state now, the state asked for, how many recorded verdicts "
        "failed in all and for each floor, the written rule whole and condition by condition, "
        "the build and its rules' version, and whether it committed"
    )


def switched(state: str) -> None:
    """A person's switch of the topic, applied; it must succeed."""
    reply = switch(state, mode=APPLY, declaration=PERSON)
    assert not reply.refused, reply.text


def switch_path(topic: str = TOPIC) -> str:
    raise UnboundDriverError("where the vault stores a topic's floors' switch")


def a_state_no_build_knows() -> bytes:
    """The bytes of a well-formed switch record whose state this build does not know."""
    raise UnboundDriverError("the stored form of a topic's floors' switch")


# ---------------------------------------------------------------------------
# The verdicts' read and the record
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Fate:
    state: str  # WAITING, MERGED or REFUSED
    reason: str | None = None
    kept_at: str | None = None  # the branch it is kept on
    reading: float | None = None
    baseline: float | None = None


@dataclass(frozen=True)
class Row:
    """One recorded verdict as the list shows it."""

    verdict_id: str
    kind: str  # "work" or "source"
    named: str  # its work item, or its suggestion
    at: str
    outcome: str
    failed_floors: frozenset[str]
    switch: str
    fate: str
    superseded_by: str | None = None  # the next later verdict on the same commit


@dataclass(frozen=True)
class Page:
    """One page of the list."""

    rows: tuple[Row, ...]
    total: int
    has_more: bool
    next_cursor: str | None


@dataclass(frozen=True)
class Record:
    """One recorded verdict in full. Its verdict's commit is the candidate's own, and its base
    the default branch's commit it was judged against."""

    verdict: Verdict
    kind: str
    branch: str
    named: str
    build: str  # the version that judged
    switch: str
    at: str
    principal: tuple[str, str]  # (kind, id) of the run's principal
    fate: Fate


def verdicts_read(
    *,
    outcome: str | None = None,
    verdict_id: str | None = None,
    seed: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
    vault: str = VAULT,
    declaration: Declaration | None = None,
    surface: str = MCP,
) -> Reply:
    raise UnboundDriverError(
        "the verdicts' read: a read-only unit on the tool surface and on the command line that "
        "lists a topic's recorded verdicts page by page, those of one outcome alone when asked, "
        "gives one in full by its id, and draws an audit list with a seed"
    )


def read_rows(reply: Reply) -> list[Row]:
    raise UnboundDriverError("the list the verdicts' read answers, in its own order")


def read_page(reply: Reply) -> Page:
    raise UnboundDriverError(
        "one page of the verdicts' list: its rows, how many the filter keeps in all, whether "
        "more follow, and the cursor of the next page"
    )


def verdicts_printed() -> CliRun:
    raise UnboundDriverError("the verdicts' read on the command line, printed for a person")


def read_record(reply: Reply) -> Record:
    raise UnboundDriverError("one recorded verdict, as the verdicts' read answers it by its id")


def read_verdicts_audit(reply: Reply) -> Audit:
    raise UnboundDriverError("the audit list the verdicts' read answers when it is given a seed")


def rows(*, outcome: str | None = None, vault: str = VAULT) -> list[Row]:
    reply = verdicts_read(outcome=outcome, vault=vault)
    assert not reply.refused, reply.text
    return read_rows(reply)


def record(verdict_id: str, *, vault: str = VAULT) -> Record:
    reply = verdicts_read(verdict_id=verdict_id, vault=vault)
    assert not reply.refused, reply.text
    return read_record(reply)


def records_of(candidate: Candidate, *, vault: str = VAULT) -> list[Record]:
    """Every record of ``candidate``'s newest commit, newest first."""
    return [
        found
        for found in (record(row.verdict_id, vault=vault) for row in rows(vault=vault))
        if found.verdict.commit == candidate.tip
    ]


def the_record_of(candidate: Candidate, *, vault: str = VAULT) -> Record:
    """The one record of a candidate that was judged once. A candidate judged again just
    before its merge, or after the switch was turned, has two: read ``records_of``."""
    found = records_of(candidate, vault=vault)
    assert len(found) == 1, f"the candidate has {len(found)} verdict records, not one"
    return found[0]


def verdict_record_path(verdict_id: str, topic: str = TOPIC) -> str:
    raise UnboundDriverError("where the vault stores the record of one verdict")


# ---------------------------------------------------------------------------
# What a refusal, a pass and the author's reads say
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FloorShown:
    total: int
    findings: tuple[str, ...]  # the words of each finding shown


@dataclass(frozen=True)
class Shown:
    """What an answer says of one judged candidate."""

    result: str  # MERGED, REFUSED or WAITING
    reason: str | None
    verdict_id: str | None
    outcome: str | None
    failed: dict[str, FloorShown]
    reading: float | None = None
    regressed_questions: tuple[str, ...] = ()


def shown_by_the_pass(answered: dict[str, Any]) -> Shown:
    raise UnboundDriverError(
        "a pass's answer for the candidate it judged: its result, the reason of a refusal, and "
        "the floors that failed"
    )


def shown_by_the_source_units(answered: dict[str, Any]) -> Shown:
    raise UnboundDriverError(
        "what a source's submission, its re-opening and the suggestions' read each say of its "
        "refusal: the reason, the verdict's id, each failed floor with its findings, the reading "
        "and the regressed questions when they were measured"
    )


def _shown_by_begin(item: dict[str, Any]) -> Shown:
    raise UnboundDriverError(
        "what begin says of published or refused work that has a verdict: the reason, the "
        "verdict's id and outcome, and each failed floor with its first findings and their total"
    )


def shown_by_begin(listed: str, work_item: str) -> Shown:
    """What ``begin`` says of ``work_item`` in its list ``awaiting_rework`` or ``awaiting_gate``."""
    reply = begin()
    assert not reply.refused, reply.text
    items = reply.answer["bearings"]["work_in_flight"][listed]["items"]
    (found,) = [item for item in items if item["work_item"] == work_item]
    return _shown_by_begin(found)


# ---------------------------------------------------------------------------
# Status and overview
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FloorsState:
    switch: str
    by_outcome: dict[str, int] | None  # None when the answer states the numbers are unknown
    newest: str | None = None  # the newest verdict's id, where the surface gives it


def _read_floors_state(answered: dict[str, Any]) -> FloorsState:
    raise UnboundDriverError(
        "the fields a topic's status and its overview row give the floors: the switch's state, "
        "the number of recorded verdicts by outcome (or that it is unknown), the newest verdict"
    )


def topic_status() -> dict[str, Any]:
    result = wiki_status("summary", vault=VAULT, topic=TOPIC)
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


def floors_on_status() -> FloorsState:
    return _read_floors_state(topic_status())


def floors_on_overview() -> FloorsState:
    return _read_floors_state(topic_row(VAULT, TOPIC))


# ---------------------------------------------------------------------------
# Seams, units and the vault as it stood
# ---------------------------------------------------------------------------


@contextmanager
def a_floor_that_raises(floor: str) -> Iterator[None]:
    """While active, ``floor`` raises an unexpected error instead of answering."""
    raise UnboundDriverError(f"a seam at which the check of {floor} can be made to raise")
    yield


def part_two_units() -> dict[str, str]:
    """The census names of the switch's and the read's units, each with its class."""
    raise UnboundDriverError("the names of the floors' switch and of the verdicts' read as units")


THEN = "then"


def configured_as_of(config: Path, vault: Path, sha: str, folder: Path) -> str:
    """A copy of the vault whose default branch stands at ``sha``, configured beside it under
    the name this returns: any read of it answers what the vault held at that commit."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    copy = folder / "as-it-stood"
    run_git(vault, "clone", "-q", "--no-local", str(vault), str(copy))
    run_git(copy, "checkout", "-q", "-B", default, sha)
    write_config(config, [Configured(VAULT, vault), Configured(THEN, copy)], VAULT)
    return THEN


def changed_candidate(vault: Path, candidate: Candidate, edits: Sequence[Edit]) -> Candidate:
    """``candidate`` with one more commit by hand for each edit, on its own branch."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", candidate.branch)
    for edit in edits:
        plant(vault, edit, "by hand, on the candidate")
    run_git(vault, "checkout", "-q", default)
    return _candidate(vault, candidate.branch, candidate.named)
