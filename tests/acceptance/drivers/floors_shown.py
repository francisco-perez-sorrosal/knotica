"""The floors' switch, the verdicts' read, and what each surface shows of a verdict.

The switch and the verdicts' read are one verb of the ``improve`` lane, ``floors``, with its own
argument ``floors_action`` (``switch`` or ``read``), and the commands ``knotica improve floors``
and ``floors switch``, run as a child with the test's own home and configuration. A reply that
says the verb or the command is not published is no answer of it and fails the scenario saying
so, so that a scenario expecting a refusal is not met by it.

The words are the scenarios': the switch is ``ON`` or ``OFF``; what became of a candidate is
``WAITING``, ``MERGED`` or ``REFUSED``; a refusal's reason is ``FLOORS_FAILED`` or one of the
other five of the closed list, spelled as the interface spells them; a condition of the written
rule is ``MET``, ``NOT_MET``, ``NOT_STATED``, ``NOT_CHECKED`` or ``UNREADABLE``. A value outside
a closed set raises, so no scenario passes on an answer that was not understood.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

from drivers.control_center import (
    Configured,
    knotica_from_cli,
    topic_row,
    wiki_status,
    write_config,
)
from drivers.entry_points import Declaration, McpClient, _cli_declaration_arguments, _data
from drivers.evaluations import CliRun
from drivers.floors_answers import (
    _FLOOR_WORDS,
    _OUTCOME_WORDS,
    Audit,
    Finding,
    Verdict,
    _in_words,
    _rules_version,
    read_audit,
    read_verdict,
)
from drivers.floors_gate import Candidate, _candidate
from drivers.floors_world import Edit, plant
from drivers.session_answers import Reply
from drivers.session_protocol import APPLY, DRY_RUN, MCP, _mcp_reply, begin
from drivers.session_world import TOPIC, VAULT
from support.vault import run_git

ON, OFF = "on", "off"
WAITING, MERGED, REFUSED = "waiting", "merged", "refused"
FLOORS_FAILED = "floors failed"
WORSE_THAN_BASELINE, MERGE_GUARDED = "worse", "merge_guarded"
MERGE_CONFLICTED, EVALUATION_FAILED = "merge_conflicted", "evaluation_failed"
SUGGESTION_NOT_APPROVED = "suggestion_not_approved"

#: The conditions of the written rule for turning the switch on, and how each one reads.
PLANTED_FAULTS, AUDITS = "planted faults", "audits"
FALSIFIER, INSTALLS = "falsifier", "installs"
MET, NOT_MET = "met", "not met"
NOT_STATED, NOT_CHECKED = "not stated", "not checked"
UNREADABLE = "unreadable"

PERSON = Declaration("human", "owner")

# The interface's spelling of each closed set, and the scenarios' word for each value.
_SWITCH_WORDS = {"on": ON, "off": OFF}
_RESULT_WORDS = {"waiting": WAITING, "merged": MERGED, "refused": REFUSED}
_REASON_WORDS = {
    "floors_failed": FLOORS_FAILED,
    "worse": WORSE_THAN_BASELINE,
    "merge_guarded": MERGE_GUARDED,
    "merge_conflicted": MERGE_CONFLICTED,
    "evaluation_failed": EVALUATION_FAILED,
    "suggestion_not_approved": SUGGESTION_NOT_APPROVED,
}
_CONDITION_NAMES = {
    "planted_faults": PLANTED_FAULTS,
    "audits": AUDITS,
    "falsifier": FALSIFIER,
    "installs": INSTALLS,
}
_CONDITION_STATES = {
    "met": MET,
    "not_met": NOT_MET,
    "not_stated": NOT_STATED,
    "not_checked": NOT_CHECKED,
    "unreadable": UNREADABLE,
}
#: The field that names what was judged, by the candidate's kind; a row holds one, never both.
_NAMED_BY = {"work": "work_item", "source": "suggestion_id"}


# ---------------------------------------------------------------------------
# The two forms of a call: the tool and the command line
# ---------------------------------------------------------------------------

#: The command-line flag of each argument that is not spelled ``--<argument>``.
_FLAGS = {"verdict_id": "--verdict"}
#: What the parser says of a command, a group or a flag it does not have. A group that does not
#: take its own flags reads the first value as a subcommand's name.
_NO_SUCH_COMMAND = (
    "invalid choice: 'floors'",
    "argument <subcommand>: invalid choice:",
    "unrecognized arguments:",
)
#: The exit statuses whose code the command line does not print; every other refusal prints it.
_CODE_BY_EXIT = {2: "INVALID_ARGUMENT", 6: "ACCESS_DENIED"}
_PRINTED_CODE = re.compile(r"^knotica improve floors(?: switch)?: ([A-Z_]+)", re.MULTILINE)


def _given(**arguments: Any) -> dict[str, Any]:
    """The arguments a call states; one left at ``None`` is not sent."""
    return {name: value for name, value in arguments.items() if value is not None}


def _flags(arguments: dict[str, Any]) -> list[str]:
    return [
        word
        for name, value in arguments.items()
        for word in (_FLAGS.get(name, f"--{name}"), str(value))
    ]


def _tool(action: str, arguments: dict[str, Any], declaration: Declaration | None) -> Reply:
    """``improve action=floors floors_action=<action>``."""
    request = {"action": "floors", "floors_action": action, **arguments}
    reply = _mcp_reply(McpClient().call("improve", request, declaration))
    unknown = (f"got {word!r}" in reply.message for word in ("floors", action))
    if "action must be one of" in reply.message and any(unknown):
        raise AssertionError(f"the improve lane does not publish floors {action}: {reply.message}")
    return reply


def _command_line(words: Sequence[str], declaration: Declaration | None) -> CliRun:
    """``knotica improve floors <words>``."""
    flags = [] if declaration is None else _cli_declaration_arguments(declaration)
    run = knotica_from_cli("improve", "floors", *words, *flags)
    if run.exit_code == 2 and any(said in run.stderr for said in _NO_SUCH_COMMAND):
        raise AssertionError(f"the command line has no such floors command: {run.stderr}")
    return run


def _cli_reply(run: CliRun) -> Reply:
    """A refusal is printed on standard error with nothing on standard output. Its code is read
    from the exit status where the command line prints none."""
    if run.exit_code == 0:
        answer = dict(_data(json.loads(run.stdout)))
        return Reply(False, None, "", answer, run.stdout + run.stderr)
    printed = _PRINTED_CODE.search(run.stderr)
    code = _CODE_BY_EXIT.get(run.exit_code, printed.group(1) if printed else None)
    return Reply(True, code, run.stderr, {}, f"{code}: {run.stdout}{run.stderr}")


def _answered(reply: Reply) -> dict[str, Any]:
    assert not reply.refused, reply.text
    return reply.answer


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
    stated = _given(audited=audited, wrong=wrong)
    return _switch(state, mode, topic, vault, stated, declaration, surface)


def switch_with_no_mode_given(state: str, *, surface: str = MCP) -> Reply:
    return _switch(state, None, TOPIC, VAULT, {}, None, surface)


def _switch(
    state: str,
    mode: str | None,
    topic: str,
    vault: str,
    stated: dict[str, int],
    declaration: Declaration | None,
    surface: str,
) -> Reply:
    arguments = {"topic": topic, "vault": vault, "state": state}
    if surface == MCP:
        return _tool("switch", {**arguments, **_given(mode=mode), **stated}, declaration)
    applied = ["--apply"] if mode == APPLY else []
    words = ["switch", *_flags(arguments), *applied, *_flags(stated), "--json"]
    return _cli_reply(_command_line(words, declaration))


def read_switch(reply: Reply) -> SwitchAnswer:
    answer = _answered(reply)
    verdicts = answer["verdicts"]
    assert verdicts["state"] == "counted", f"the recorded verdicts were not counted: {verdicts}"
    conditions = {
        _CONDITION_NAMES[found["name"]]: Condition(
            _CONDITION_STATES[found["state"]],
            found["says"],
            found.get("failed"),
            found.get("audited"),
            found.get("wrong"),
        )
        for found in answer["conditions"]
    }
    assert len(conditions) == len(answer["conditions"]), "a condition is shown twice"
    return SwitchAnswer(
        now=_SWITCH_WORDS[answer["before"]],
        asked=_SWITCH_WORDS[answer["asked"]],
        failed_in_all=verdicts["failed"],
        failed_by_floor=_in_words(_FLOOR_WORDS, verdicts["failed_by_floor"]),
        condition=answer["condition"],
        committed=answer["committed"],
        rules_version=_rules_version(answer["rules_version"]),
        build=answer["build"],
        conditions=conditions,
    )


def switched(state: str) -> None:
    """A person's switch of the topic, applied; it must succeed."""
    reply = switch(state, mode=APPLY, declaration=PERSON)
    assert not reply.refused, reply.text


def switch_path(topic: str = TOPIC) -> str:
    return f"{topic}/.knotica/floors.json"


def a_state_no_build_knows() -> bytes:
    """The bytes of a well-formed switch record whose state this build does not know."""
    return b'{"schema_version": 1, "state": "a-state-of-a-later-build"}\n'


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
    spelled = {word: value for value, word in _OUTCOME_WORDS.items()}
    asked = _given(
        outcome=None if outcome is None else spelled[outcome],
        verdict_id=verdict_id,
        seed=seed,
        limit=limit,
        cursor=cursor,
    )
    arguments = {"topic": TOPIC, "vault": vault, **asked}
    if surface == MCP:
        return _tool("read", arguments, declaration)
    assert cursor is None, "a cursor is the tool surface's alone"
    return _cli_reply(_command_line([*_flags(arguments), "--json"], declaration))


def read_rows(reply: Reply) -> list[Row]:
    return [_row(shown) for shown in _answered(reply)["items"]]


def read_page(reply: Reply) -> Page:
    answer = _answered(reply)
    return Page(
        rows=tuple(read_rows(reply)),
        total=answer["total_count"],
        has_more=answer["has_more"],
        next_cursor=answer["next_cursor"],
    )


def verdicts_printed() -> CliRun:
    return _command_line(_flags({"topic": TOPIC, "vault": VAULT}), None)


def read_record(reply: Reply) -> Record:
    shown = _answered(reply)["verdict"]
    judged_by = shown["judged_by"]
    return Record(
        verdict=read_verdict(shown),
        kind=shown["kind"],
        branch=shown["branch"],
        named=_named(shown),
        build=shown["build"],
        switch=_SWITCH_WORDS[shown["switch"]],
        at=shown["judged_at"],
        principal=(judged_by["kind"], judged_by["id"]),
        fate=_fate(shown["result"]),
    )


def read_verdicts_audit(reply: Reply) -> Audit:
    return read_audit(_answered(reply))


def _named(shown: dict[str, Any]) -> str:
    field = _NAMED_BY[shown["kind"]]
    others = set(_NAMED_BY.values()) - {field}
    assert not others & set(shown), f"a {shown['kind']} verdict holds {sorted(others)}"
    return str(shown[field])


def _row(shown: dict[str, Any]) -> Row:
    return Row(
        verdict_id=shown["id"],
        kind=shown["kind"],
        named=_named(shown),
        at=shown["judged_at"],
        outcome=_OUTCOME_WORDS[shown["outcome"]],
        failed_floors=frozenset(_FLOOR_WORDS[floor] for floor in shown["failed_floors"]),
        switch=_SWITCH_WORDS[shown["switch"]],
        fate=_fate(shown["result"]).state,
        superseded_by=shown["superseded_by"],
    )


def _fate(result: dict[str, Any]) -> Fate:
    """The object ``result``: what became of a candidate, wherever it is shown."""
    state = _RESULT_WORDS[result["state"]]
    if state == WAITING:
        return Fate(WAITING)
    reading, baseline = result["scalar"], result["baseline_scalar"]
    if state == MERGED:
        return Fate(MERGED, reading=reading, baseline=baseline)
    reason = _REASON_WORDS[result["refusal_reason"]]
    return Fate(REFUSED, reason, result["kept_at"], reading, baseline)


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
    return f"{topic}/.knotica/verdicts/{verdict_id}.json"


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
    result, judged = answered["result"], answered["floors_verdict"]
    assert result is not None and judged is not None, f"the pass judged no floors: {answered}"
    fate = _fate(result)
    verdict_id, outcome, failed = _floors_verdict(judged, judged["failures"])
    return Shown(fate.state, fate.reason, verdict_id, outcome, failed, reading=fate.reading)


def shown_by_the_source_units(answered: dict[str, Any]) -> Shown:
    held = answered.get("prior_gate_outcome") or answered.get("gate_outcome") or answered
    judged, reason = held["floors_verdict"], held["refusal_reason"]
    assert judged is not None, f"the answer shows no floors' verdict: {held}"
    verdict_id, outcome, failed = _floors_verdict(judged, judged["failures"])
    return Shown(
        result=_RESULT_WORDS[held["verdict"]],
        reason=None if reason is None else _REASON_WORDS[reason],
        verdict_id=verdict_id,
        outcome=outcome,
        failed=failed,
        reading=held["scalar"],
        regressed_questions=tuple(str(one) for one in held.get("regressed_questions") or []),
    )


def _shown_by_begin(listed: str, item: dict[str, Any]) -> Shown:
    judged = item["floors_verdict"]
    assert judged is not None, f"begin shows no floors' verdict: {item}"
    if listed == "awaiting_gate":
        # Work that was not refused is shown with its verdict's id and outcome alone.
        verdict_id, outcome, failed = _floors_verdict(judged, [])
        return Shown(WAITING, None, verdict_id, outcome, failed)
    reason = item["refusal_reason"]
    verdict_id, outcome, failed = _floors_verdict(judged, judged["failures"])
    return Shown(REFUSED, _REASON_WORDS[reason], verdict_id, outcome, failed)


def _floors_verdict(
    judged: dict[str, Any], failures: list[dict[str, Any]]
) -> tuple[str, str, dict[str, FloorShown]]:
    """The id, the outcome and each failed floor of the object ``floors_verdict``."""
    failed = {
        _FLOOR_WORDS[one["floor"]]: FloorShown(
            one["total_count"],
            tuple(
                Finding(found["page"], found["about"], found["reason"]).words
                for found in one["findings"]
            ),
        )
        for one in failures
    }
    return judged["id"], _OUTCOME_WORDS[judged["outcome"]], failed


def shown_by_begin(listed: str, work_item: str) -> Shown:
    """What ``begin`` says of ``work_item`` in its list ``awaiting_rework`` or ``awaiting_gate``."""
    reply = begin()
    assert not reply.refused, reply.text
    items = reply.answer["bearings"]["work_in_flight"][listed]["items"]
    (found,) = [item for item in items if item["work_item"] == work_item]
    return _shown_by_begin(listed, found)


# ---------------------------------------------------------------------------
# Status and overview
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FloorsState:
    switch: str
    by_outcome: dict[str, int] | None  # None when the answer states the numbers are unknown
    newest: str | None = None  # the newest verdict's id, where the surface gives it


def _read_floors_state(answered: dict[str, Any]) -> FloorsState:
    floors = answered["floors"]
    switch_word, verdicts = _SWITCH_WORDS[floors["switch"]], floors["verdicts"]
    if verdicts["state"] == "unreadable":
        assert set(verdicts) == {"state", "reason"}, f"unknown numbers carry no count: {verdicts}"
        return FloorsState(switch_word, None)
    assert verdicts["state"] == "counted", verdicts
    by_outcome = {word: verdicts[value] for value, word in _OUTCOME_WORDS.items()}
    newest = verdicts.get("newest")
    return FloorsState(switch_word, by_outcome, None if newest is None else newest["id"])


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
    from knotica.core.floors import judge
    from knotica.core.floors.verdict import Floor

    spelled = {word: value for value, word in _FLOOR_WORDS.items()}

    def _raises(_change: object) -> Any:
        raise RuntimeError(f"the check of {floor} raised, as the scenario asked")

    with patch.dict(judge.FLOOR_CHECKS, {Floor(spelled[floor]): _raises}):
        yield


def part_two_units() -> dict[str, str]:
    """The census names of the switch's and the read's units, each with its class."""
    return {
        "floors.switch": "instrument",
        "cli: improve floors switch": "instrument",
        "floors.read": "read",
        "cli: improve floors": "read",
    }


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
