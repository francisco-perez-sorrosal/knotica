"""``knotica overview`` -- every configured vault, with its topics and what needs attention.

The command prints the one answer the ``vault`` tool gives with ``action="overview"``:
``--json`` prints that object as it is, and the table is read off the same object, so the
two cannot differ. Nothing here reads a vault, bills, writes or keeps anything.

The table is built by :func:`table_lines`, a pure function of the answer and a clock; the
clock is read once, in :func:`run`. Colour carries no state: every state is a word, and no
line passes 80 columns. Under a vault that is not connected one line says why and what changes
it; the catalog is a row of its own, with its build and, when it needs one, the act.

Exit ``0`` when it answered (a vault or a topic that could not be read is a line of the
answer, not a failure), ``3`` when no vault is configured.
"""

from __future__ import annotations

import argparse
import json
import textwrap
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from knotica.cli.common import (
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    Console,
    common_parent,
    console_from_args,
    truncate,
    unconfigured,
)
from knotica.core.config import ConfigProblem, config_file_path
from knotica.core.errors import DEFAULT_FIX, ErrorCode, NotConfiguredCause, transport_safe
from knotica.core.overview import Overview, render_overview
from knotica.core.overview_read import read_overview

__all__ = ["configure", "run", "table_lines"]

_DESCRIPTION = (
    "Every vault this machine's configuration names: each with its topics, their scores, "
    "bands and trends, its last activity and what needs attention. Read-only: it changes "
    "nothing, bills nothing and keeps nothing."
)
_EXAMPLES = """\
examples:
  knotica overview
  knotica overview --json | jq '.vaults[] | select(.default) | .name'

exit status: 0 answered, unreadable vaults and topics included; 3 no vault configured.
"""

TABLE_WIDTH = 80
#: A name's column leaves one space after the longest name it holds.
NAME_WIDTH = 18
DEFAULT_WIDTH = 9
MANAGED_WIDTH = 12
COUNT_WIDTH = 7
SCORE_WIDTH = 16
TOPIC_INDENT = 2
#: A build's commit is shown to this many characters.
COMMIT_WIDTH = 8
#: The ``needs`` lines sit under the score column, deeper than the topic's own line.
NEEDS_INDENT = TOPIC_INDENT + NAME_WIDTH
DECIMALS = 4
#: The goals words follow the direction after this much space.
GOALS_GAP = "  "

#: What the table says of a goals state that carries no numbers.
_GOALS_WORDS = {
    "absent": "no goals",
    "none_approved": "no approved goals",
    "unreadable": "goals unreadable",
}
_COUNTS = ("blocked", "waiting", "running")
_BUILD = "knotica vault catalog --apply"
#: Why a vault is on its own and the act that changes it, as a line under the vault.
_ON_ITS_OWN = {
    "no_charter": "no charter. A person approves one: /knotica:charter --vault {name}",
    "charter_unreadable": (
        "charter unreadable. A person approves it again: /knotica:charter --vault {name}"
    ),
    "no_catalog": "no catalog. Creating one is a person's act: knotica vault catalog create",
    "catalog_unreadable": "catalog unreadable. knotica overview shows why on the catalog's line",
    "not_listed": f"not listed. A build lists it: {_BUILD}",
}
#: The act a catalog that is not current needs, by its state.
_CATALOG_ACTS = {
    "stale": f"A build refreshes it: {_BUILD}",
    "changed_by_hand": f"A build restores it: {_BUILD}",
}
#: The author kinds a vault line names, as the answer spells them and as a reader says them.
_PEOPLE = (("human", "person"), ("agent", "agent"))
_DATED_AFTER = timedelta(days=30)

_HEADER = (
    " " * (NAME_WIDTH + DEFAULT_WIDTH + MANAGED_WIDTH)
    + " ".join(count.rjust(COUNT_WIDTH) for count in _COUNTS)
    + " person/agent"
)
_FOOTER = (
    "  Each score is on its topic's own golden set; never compare two.",
    "  person/agent: the newest commit a person or an agent made (gate, loop and",
    "  unattributed commits are in --json).",
)


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``overview`` subcommand and its one flag."""
    parser = subparsers.add_parser(
        "overview",
        parents=[common_parent()],
        help="every vault, its topics' scores and what needs attention (read-only)",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the answer as one JSON object on standard output (default: off, a table)",
    )
    return parser


def _not_configured(console: Console, overview: Overview | ConfigProblem) -> int:
    """Exit 3 as every command does, with no vault to read.

    No configuration file at all gets the shared message. A file that cannot be read or
    parsed, or one that names no vault, gets its own problem and the fix.
    """
    if isinstance(overview, ConfigProblem) and overview.kind is NotConfiguredCause.NO_FILE:
        return unconfigured(console)
    console.error(
        overview.detail
        if isinstance(overview, ConfigProblem)
        else f"Config file {config_file_path()} names no vault."
    )
    console.error(f"To fix: {DEFAULT_FIX[ErrorCode.NOT_CONFIGURED]}")
    return EXIT_NOT_CONFIGURED


def run(args: argparse.Namespace) -> int:
    """Read every vault, print the answer as JSON or a table, and return the exit code."""
    console = console_from_args(args)
    overview = read_overview()
    if isinstance(overview, ConfigProblem) or not overview.vaults:
        return _not_configured(console, overview)

    answer = transport_safe(render_overview(overview))
    if args.json:
        console.data(json.dumps(answer, indent=2, ensure_ascii=False))
    else:
        console.data("\n".join(table_lines(answer, datetime.now(UTC))))
    return EXIT_SUCCESS


def table_lines(answer: Mapping[str, Any], now: datetime) -> list[str]:
    """The table: a title, the header, each vault with its topics, then the footer."""
    vaults = answer["vaults"]
    lines = [
        f"knotica overview    {len(vaults)} {'vault' if len(vaults) == 1 else 'vaults'}",
        _HEADER,
    ]
    for vault in vaults:
        lines.append(_vault_line(vault, now))
        lines += _state_lines(vault, now)
        if vault["status"] == "read":
            lines += _topic_lines(vault["topics"]) or [f"{' ' * TOPIC_INDENT}(no topics)"]
    return [*lines, "", *_FOOTER]


def _vault_line(vault: Mapping[str, Any], now: datetime) -> str:
    identity = (
        _name_cell(vault["name"])
        + ("default" if vault["default"] else "").ljust(DEFAULT_WIDTH)
        + str(vault["managed"]).ljust(MANAGED_WIDTH)
    )
    if vault["status"] == "catalog":
        return identity + _spaced(vault["catalog_state"])
    if vault["status"] != "read":
        return identity + _unavailable(vault["reason"])
    counts = " ".join(str(vault["attention"][count]).rjust(COUNT_WIDTH) for count in _COUNTS)
    return f"{identity}{counts} {_newest_by_a_person_or_agent(vault['last_activity'], now)}"


def _state_lines(vault: Mapping[str, Any], now: datetime) -> list[str]:
    """What the table says under a vault or the catalog, before any topic.

    A connected vault, a hole and a vault whose answer carries no ``managed_reason`` (a server
    before the field) get nothing: the table claims no reason it was not told.
    """
    if vault["status"] == "catalog":
        return _catalog_lines(vault, now)
    if vault["status"] != "read":
        return []
    if vault["managed"] == "stale":
        return _wrapped(f"stale: a build refreshes it: {_BUILD}", TOPIC_INDENT)
    reason = vault.get("managed_reason")
    if vault["managed"] != "standalone" or reason is None:
        return []
    words = _ON_ITS_OWN.get(reason, _spaced(reason)).replace("{name}", vault["name"])
    return _wrapped(f"on its own: {words}", TOPIC_INDENT)


def _catalog_lines(catalog: Mapping[str, Any], now: datetime) -> list[str]:
    """The build's age, commit and count, then the act when the catalog is not current."""
    listed = catalog["vaults_listed"]
    count = f"lists {listed} {'vault' if listed == 1 else 'vaults'}."
    if catalog["built_at"] is None:
        built = f"no build yet, {count}"
    else:
        age = _age(datetime.fromisoformat(catalog["built_at"]), now)
        built = f"built {age} {catalog['built_commit'][:COMMIT_WIDTH]}, {count}"
    act = _CATALOG_ACTS.get(catalog["catalog_state"])
    return [*_wrapped(built, TOPIC_INDENT), *(_wrapped(act, TOPIC_INDENT) if act else [])]


def _spaced(word: str) -> str:
    """A closed word of the answer as a reader says it; a word this build does not know too."""
    return str(word).replace("_", " ")


def _topic_lines(topics: Sequence[Mapping[str, Any]]) -> list[str]:
    lines: list[str] = []
    for topic in topics:
        head = " " * TOPIC_INDENT + _name_cell(topic["name"])
        if topic["status"] != "read":
            lines.append(head + _unavailable(topic["reason"]))
            continue
        lines += _topic_head(
            head + _score_cell(topic).ljust(SCORE_WIDTH) + _direction(topic["trend"]),
            _goals_words(topic["goals"]),
        )
        lines += _in_flight_lines(topic.get("work_in_flight"))
        lines += _floors_lines(topic.get("floors"))
        if topic["signals"]:
            lines += _needs_lines([signal["kind"] for signal in topic["signals"]])
    return lines


def _topic_head(head: str, goals_words: str) -> list[str]:
    """The topic's line ending in its goals, or the goals under it when the line would pass 80."""
    joined = f"{head}{GOALS_GAP}{goals_words}"
    if len(joined) <= TABLE_WIDTH:
        return [joined]
    return [head, " " * NEEDS_INDENT + goals_words]


def _goals_words(goals: Mapping[str, Any]) -> str:
    """The pass rate in words; a state this build does not know is shown as itself, spaced."""
    state = goals["state"]
    if state == "counted":
        return f"goals {goals['passing']} of {goals['total']} passing"
    return _GOALS_WORDS.get(state) or _spaced(state)


def _name_cell(name: str) -> str:
    return truncate(name, NAME_WIDTH - 1).ljust(NAME_WIDTH)


def _unavailable(reason: str) -> str:
    return f"unavailable ({reason})"


def _score_cell(topic: Mapping[str, Any]) -> str:
    score = topic["score"]
    if score is None:
        return "-"
    cell = f"{score['scalar']:.{DECIMALS}f}"
    band = topic["band"]
    if band["state"] == "in_use" and band["spread"] is not None:
        cell += f" ±{band['spread']:.{DECIMALS}f}"
    return cell


def _direction(trend: Mapping[str, Any]) -> str:
    direction = trend["direction"]
    return f"{direction} ({trend['reason']})" if direction == "unknown" else direction


def _in_flight_lines(counts: Mapping[str, int] | None) -> list[str]:
    """The topic's work in flight, when it is known and any of it exists; else no line.

    ``None`` is a vault whose branches could not be read (the JSON ``null``): the three
    numbers are not known, so the table says nothing rather than a zero.
    """
    if counts is None or not any(counts.values()):
        return []
    return [
        f"{' ' * NEEDS_INDENT}in flight: {counts['open_claims']} claimed, "
        f"{counts['awaiting_gate']} at the gate, {counts['awaiting_rework']} refused"
    ]


def _floors_lines(floors: Mapping[str, Any] | None) -> list[str]:
    """The topic's floors: the switch and what was judged; no line while off with nothing judged.

    ``None`` is an answer from a server before the field, of which the table claims nothing.
    """
    if floors is None:
        return []
    switch, verdicts = floors["switch"], floors["verdicts"]
    if verdicts["state"] != "counted":
        judged = "verdicts unreadable"
    elif verdicts["total"]:
        judged = (
            f"{verdicts['total']} judged, {verdicts['failed']} failed, "
            f"{verdicts['doubtful']} doubtful"
        )
    elif switch == "on":
        judged = "no verdict yet"
    else:
        return []
    return _wrapped(f"floors: {switch}, {judged}", NEEDS_INDENT)


def _needs_lines(kinds: Sequence[str]) -> list[str]:
    """The kinds after ``needs:``, wrapped between two kinds at the same indent."""
    return _wrapped(" ".join(["needs:", *kinds]), NEEDS_INDENT)


def _wrapped(text: str, indent: int) -> list[str]:
    """``text`` in lines of at most 80 columns, broken between words and kept at ``indent``.

    A single word longer than the line (a vault name past 70 characters) is the one thing
    broken inside, so the width holds whatever the name is.
    """
    pad = " " * indent
    return textwrap.wrap(
        text,
        width=TABLE_WIDTH,
        initial_indent=pad,
        subsequent_indent=pad,
        break_on_hyphens=False,
    )


def _newest_by_a_person_or_agent(activity: Mapping[str, Any], now: datetime) -> str:
    if activity["status"] != "read":
        return "unreadable"
    moments = [
        (datetime.fromisoformat(activity[kind]), label)
        for kind, label in _PEOPLE
        if activity.get(kind) is not None
    ]
    if not moments:
        return "none yet"
    moment, label = max(moments)
    return f"{label} {_age(moment, now)}"


def _age(moment: datetime, now: datetime) -> str:
    """Minutes, hours or days since ``moment``; its date past thirty days. A future time is 0m."""
    elapsed = max(now - moment, timedelta(0))
    if elapsed > _DATED_AFTER:
        return moment.date().isoformat()
    for unit, suffix in ((timedelta(days=1), "d"), (timedelta(hours=1), "h")):
        if elapsed >= unit:
            return f"{elapsed // unit}{suffix} ago"
    return f"{elapsed // timedelta(minutes=1)}m ago"
