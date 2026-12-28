"""``knotica improve floors``: the deterministic floors on the command line.

The group holds ``replay`` alone, and with no subcommand only says how it is used. ``replay``
prints what ``core.floors.replay`` judged of a vault's history and, given a seed, the audit list
``core.floors.audit`` draws. It writes nothing and calls no model. Given ``--within``, commits
close in time are judged as one, and each verdict shown says how many it covers.

Two replays of one history print the same bytes: nothing printed reads the terminal, a clock or
the vault's place on disk, no colour is used and nothing is cut. The bytes are UTF-8 whatever the
locale says, and a ``--seed`` is taken as the bytes typed.

Exit statuses: ``0`` the replay completed, whatever its verdicts; ``1`` a topic the vault does
not hold, or a history git cannot read; ``2`` misuse; ``3`` no vault configured.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import unicodedata
from datetime import UTC, datetime
from fractions import Fraction
from os import fsencode
from typing import TextIO

from knotica.cli import common
from knotica.core.config import ConfigDiagnosis, ConfigState, diagnose
from knotica.core.errors import ErrorCode, transport_safe
from knotica.core.floors.audit import AuditList, draw
from knotica.core.floors.replay import (
    JudgedRun,
    Progress,
    Replay,
    TopicReplay,
    UnreadableHistoryError,
    replay,
)
from knotica.core.floors.verdict import (
    RULES_VERSION,
    SHRINK_THRESHOLD,
    Floor,
    Outcome,
    document,
)
from knotica.core.page import TopicNotFoundError
from knotica.core.vcs import VaultVcs
from knotica.core.vcs_trees import LineCommit

__all__ = ["configure", "run"]

_PROG = "knotica improve floors replay"
_SCHEMA_VERSION = 1
_SUBCOMMAND = "floors_command"
_GROUP_DESCRIPTION = """\
The floors are four checks a change to a topic must stand on: traceability, quotations,
structure and source preservation. They call no model."""
_DESCRIPTION = """\
Judge each commit of the default branch's own line that changes a page, by the four floors,
against its first parent. With --within, commits that follow one another closely are judged as
one change. Read-only: no commit, no file written, no lock, no model called."""
_EXAMPLES = """\
examples:
  knotica improve floors replay
  knotica improve floors replay --topic decision-making --seed 7
  knotica improve floors replay --within 10
  knotica improve floors replay --json"""

_PROGRESS_EVERY = 100
_SHOWN_ID_LENGTH = 12
#: The Gregorian calendar repeats after this many years, which last this many seconds.
_CYCLE_YEARS, _CYCLE_SECONDS = 400, 146_097 * 86_400
#: All of a date after its year, which is written apart: ``strftime`` knows four digits.
_AFTER_THE_YEAR = "-%m-%dT%H:%M:%SZ"
_LAST_FOUR_DIGIT_YEAR = 9999
#: The categories of character that would move a terminal's cursor, break a line or not print.
_ESCAPED_CATEGORIES = frozenset({"Cc", "Cs", "Zl", "Zp"})
#: The widths of the table of floors: the floor's name, then one column for each outcome.
_FLOOR_WIDTH = len(Floor.SOURCE_PRESERVATION.value)
_COUNT_WIDTHS = {outcome: len(outcome.value) for outcome in Outcome}


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``floors`` group and ``replay`` beneath it."""
    parser = subparsers.add_parser(
        "floors",
        parents=[common.common_parent(nested=True)],
        help="judge a vault's history by the deterministic floors (read-only)",
        description=_GROUP_DESCRIPTION,
    )
    parser.set_defaults(floors_parser=parser)
    group = parser.add_subparsers(dest=_SUBCOMMAND, metavar="<subcommand>")
    leaf = group.add_parser(
        "replay",
        parents=[common.common_parent(nested=True)],
        help="judge each commit of the default branch that changes a page (read-only)",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # Left unset when not passed here: the lane holds a hidden ``--topic`` of its own, typed
    # before ``floors``, which a default of ``None`` would write over.
    leaf.add_argument(
        "--topic",
        metavar="NAME",
        default=argparse.SUPPRESS,
        help="the one topic to replay (default: every topic)",
    )
    leaf.add_argument(
        "--vault",
        metavar="NAME",
        help="a configured vault's name (default: the configured default vault)",
    )
    leaf.add_argument(
        "--seed",
        type=_seed,
        metavar="TEXT",
        help="draw an audit list with this text, taken as written (default: no list)",
    )
    leaf.add_argument(
        "--within",
        type=_minutes,
        default=0,
        metavar="MINUTES",
        help="judge a topic's commits at most this far apart as one change "
        "(default: 0, each commit alone)",
    )
    leaf.add_argument(
        "--json",
        action="store_true",
        help="print one JSON document on standard output (default: off, text)",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    """Replay, or say how the group is used."""
    if getattr(args, _SUBCOMMAND, None) is None:
        args.floors_parser.print_help(sys.stderr)
        return common.EXIT_MISUSE
    return _run_replay(args)


def _messages() -> TextIO:
    """Standard error, or a stream no one reads when the caller closed it: Python then holds
    ``None`` there, and ``print`` would write the message to standard output."""
    return io.StringIO() if sys.stderr is None else sys.stderr


def _seed(text: str) -> str:
    if not text:
        raise argparse.ArgumentTypeError("must not be empty")
    # The bytes typed, read as UTF-8: the locale that decoded the argument changes nothing.
    return fsencode(text).decode("utf-8", errors="surrogateescape")


def _minutes(text: str) -> int:
    if not (text.isascii() and text.isdigit()):  # ``int`` alone takes signs, spaces and more
        raise argparse.ArgumentTypeError("must be a whole number of minutes, 0 or more")
    return int(text)


def _run_replay(args: argparse.Namespace) -> int:
    console = common.console_from_args(args, err=_messages())
    diagnosis = diagnose(vault=args.vault)
    if diagnosis.vault is None:
        return _not_configured(console, diagnosis, named=args.vault is not None)
    name = diagnosis.vault.name
    topic = getattr(args, "topic", None)
    try:
        replayed = replay(
            VaultVcs(diagnosis.vault.path),
            topic,
            within_minutes=args.within,
            progress=_progress(console),
        )
    except TopicNotFoundError:
        said = f"vault '{name}' holds no topic '{topic}'."
        console.error(_printable(f"{_PROG}: {ErrorCode.TOPIC_NOT_FOUND.value}: {said}"))
        console.error("To fix: pass a topic the vault holds; knotica status lists them.")
        return common.EXIT_ERROR
    except UnreadableHistoryError as error:
        console.error(f"{_PROG}: {error}")
        return common.EXIT_ERROR
    drawn = {one.topic: _drawn(one, args.seed) for one in replayed.topics}
    _set_utf8(console.out)
    if args.json:
        answer = transport_safe(_replay_document(name, replayed, drawn, args.within))
        console.data(json.dumps(answer, ensure_ascii=False, indent=2))
    else:
        console.data(_render(name, replayed, drawn, args.within))
    return common.EXIT_SUCCESS


def _set_utf8(stream: TextIO) -> None:
    """Have ``stream`` write UTF-8 and a bare line feed, not what the locale opened it with."""
    if isinstance(stream, io.TextIOWrapper):
        stream.reconfigure(encoding="utf-8", newline="\n")


def _not_configured(console: common.Console, diagnosis: ConfigDiagnosis, *, named: bool) -> int:
    code = ErrorCode.NOT_CONFIGURED.value
    if diagnosis.state == ConfigState.UNCONFIGURED and not named:
        common.unconfigured(console)
        console.error(f"{_PROG}: {code}")
    else:
        console.error(f"{_PROG}: {code}: {diagnosis.detail}")
        if diagnosis.remediation:
            console.error(f"To fix: {diagnosis.remediation}")
    return common.EXIT_NOT_CONFIGURED


def _progress(console: common.Console) -> Progress:
    def tell(topic: str, done: int, on_the_line: int) -> None:
        if done == 0:
            console.info(_printable(f"replaying {topic}"))
        elif done % _PROGRESS_EVERY == 0:
            console.info(_printable(f"{topic}: {done} of {on_the_line} commits done"))

    return tell


def _drawn(topic: TopicReplay, seed: str | None) -> AuditList | None:
    return None if seed is None else draw((one.verdict for one in topic.judged), seed)


# --- the document ---------------------------------------------------------------------------------


def _replay_document(
    vault: str, replayed: Replay, drawn: dict[str, AuditList | None], within: int
) -> dict[str, object]:
    return {
        "schema_version": _SCHEMA_VERSION,
        "vault": vault,
        "tip": replayed.tip,
        "rules_version": RULES_VERSION,
        "shrink_threshold": float(SHRINK_THRESHOLD),
        "within_minutes": within,
        "topics": [_topic_document(topic, drawn[topic.topic], within) for topic in replayed.topics],
    }


def _topic_document(topic: TopicReplay, audit: AuditList | None, within: int) -> dict[str, object]:
    return {
        "topic": topic.topic,
        "commits": {
            "on_line": topic.commits_on_the_line,
            "judged": topic.commits_judged,
            "not_judged": topic.commits_not_judged,
        },
        "verdicts_by_outcome": _counts_document(topic.verdicts_by_outcome),
        "floors_by_outcome": {
            floor.value: _counts_document(counts)
            for floor, counts in topic.floors_by_outcome.items()
        },
        "verdicts": [_verdict_document(one, within) for one in topic.judged],
        "audit": None
        if audit is None
        else {"seed": audit.seed, "failed": list(audit.failed), "passed": list(audit.passed)},
    }


def _counts_document(counts: dict[Outcome, int]) -> dict[str, int]:
    return {outcome.value: count for outcome, count in counts.items()}


def _verdict_document(judged: JudgedRun, within: int) -> dict[str, object]:
    principal = judged.principal
    return {
        **document(judged.verdict),
        "committed_at": _date(judged.commit),
        "subject": judged.commit.subject,
        "principal": None if principal is None else {"kind": principal.kind, "id": principal.id},
        **({"commits": len(judged.commits)} if within else {}),
    }


# --- the text -------------------------------------------------------------------------------------


def _render(vault: str, replayed: Replay, drawn: dict[str, AuditList | None], within: int) -> str:
    threshold = f"{float(SHRINK_THRESHOLD * 100):g}%"
    lines = [
        f"Replay of the floors over {vault}",
        f"tip {replayed.tip[:_SHOWN_ID_LENGTH]}, rules {RULES_VERSION}, "
        f"a page is marked when it loses {threshold} of its text or more",
    ]
    if within:
        lines.append(f"commits of a topic at most {within} min apart are judged as one change")
    for topic in replayed.topics:
        lines += ["", topic.topic, *_count_lines(topic), "", *_table_lines(topic)]
        lines += _section("FAILED", _failed_lines(topic, within))
        lines += _section("DOUBTFUL", _doubtful_lines(topic, within))
        lines += _section("PAGES THAT SHRANK", _shrunk_lines(topic, within))
        audit = drawn[topic.topic]
        if audit is not None:
            # Its own backslashes doubled, a seed never reads as another one's escapes.
            seed = audit.seed.replace("\\", r"\\")
            lines += _section(f"AUDIT LIST, seed {seed}", _audit_lines(topic, audit, within))
    # Escaped here, one line at a time, so nothing a vault holds can break or rewrite a line.
    return "\n".join(_printable(line) for line in lines)


def _section(heading: str, body: list[str]) -> list[str]:
    """A headed block after a blank line, or nothing at all when it has no body."""
    return ["", f"  {heading}", *body] if body else []


def _count_lines(topic: TopicReplay) -> list[str]:
    verdicts = ", ".join(
        f"{count} {_words(outcome.value)}" for outcome, count in topic.verdicts_by_outcome.items()
    )
    return [
        f"  commits   {topic.commits_on_the_line} on the line, {topic.commits_judged} judged, "
        f"{topic.commits_not_judged} not judged",
        f"  verdicts  {verdicts}",
    ]


def _table_lines(topic: TopicReplay) -> list[str]:
    heads = {outcome: _words(outcome.value) for outcome in Outcome}
    rows = [_table_row("floor", heads)]
    rows += [
        _table_row(_words(floor.value), counts) for floor, counts in topic.floors_by_outcome.items()
    ]
    return rows


def _table_row(name: str, cells: dict[Outcome, str] | dict[Outcome, int]) -> str:
    columns = "".join(f"  {cells[outcome]:>{width}}" for outcome, width in _COUNT_WIDTHS.items())
    return f"  {name:<{_FLOOR_WIDTH}}{columns}"


def _shown_id(judged: JudgedRun, within: int) -> str:
    """The verdict's id and, when commits may be joined, how many it covers."""
    if not within:
        return judged.verdict.id
    count = len(judged.commits)
    return f"{judged.verdict.id} ({count} commit{'' if count == 1 else 's'})"


def _failed_lines(topic: TopicReplay, within: int) -> list[str]:
    failed = (one for one in topic.judged if one.verdict.outcome is Outcome.FAILED)
    return [line for one in failed for line in _failed_verdict_lines(one, within)]


def _failed_verdict_lines(judged: JudgedRun, within: int) -> list[str]:
    """One failed verdict in full: its commit, then each failed floor with its findings."""
    verdict, commit, principal = judged.verdict, judged.commit, judged.principal
    who = [] if principal is None else [f"{principal.kind} {principal.id}"]
    lines = [
        f"  {_shown_id(judged, within)}",
        "    " + "  ".join([_date(commit) or "no date", *who, commit.subject]),
        f"    git diff {verdict.base[:_SHOWN_ID_LENGTH]} {verdict.commit[:_SHOWN_ID_LENGTH]}",
    ]
    for floor, result in verdict.floors.items():
        if result.outcome is not Outcome.FAILED:
            continue
        lines.append(f"    {_words(floor.value)} failed, {result.examined} examined")
        for outcome in Outcome:
            said = "" if outcome is Outcome.FAILED else f"{_words(outcome.value)}: "
            for finding in result.of(outcome):
                lines.append(f"      {finding.page or '(no single page)'}")
                lines.append(f"        {finding.about}")
                lines.append(f"        {said}{finding.reason}")
    return lines


def _doubtful_lines(topic: TopicReplay, within: int) -> list[str]:
    return [
        f"  {_shown_id(one, within)}  {one.verdict.reason}"
        for one in topic.judged
        if one.verdict.outcome is Outcome.DOUBTFUL
    ]


def _shrunk_lines(topic: TopicReplay, within: int) -> list[str]:
    """Every page that lost text, the largest share first and then oldest first."""
    shrunk = [
        (page.lost_share, one, page)
        for one in topic.judged
        for page in one.verdict.sizes.pages
        if page.lost_share > 0
    ]
    shrunk.sort(key=lambda row: row[0], reverse=True)
    return [
        f"  {_shown_id(one, within)}  {_cut_share(share)}  "
        f"{'marked  ' if page.is_marked(one.verdict.shrink_threshold) else ''}{page.page}"
        for share, one, page in shrunk
    ]


def _audit_lines(topic: TopicReplay, audit: AuditList, within: int) -> list[str]:
    judged = {one.verdict.id: one for one in topic.judged}
    counts = topic.verdicts_by_outcome
    lines = [f"  failed, {len(audit.failed)} of {counts[Outcome.FAILED]}"]
    for verdict_id in audit.failed:
        floors = ", ".join(
            _words(floor.value)
            for floor, result in judged[verdict_id].verdict.floors.items()
            if result.outcome is Outcome.FAILED
        )
        lines.append(f"    {_shown_id(judged[verdict_id], within)}  {floors}")
    lines.append(f"  passed, {len(audit.passed)} of {counts[Outcome.PASSED]}")
    lines += [f"    {_shown_id(judged[verdict_id], within)}" for verdict_id in audit.passed]
    return lines


def _words(value: str) -> str:
    return value.replace("_", " ")


def _date(commit: LineCommit) -> str | None:
    return None if commit.committed_at is None else _utc(commit.committed_at)


def _utc(seconds: int) -> str:
    """The time in ISO 8601, in UTC, for any year: git takes dates past what a clock can read.

    A year of more than four digits is written with its sign, as ISO 8601 has it.
    """
    cycles, within_the_first = divmod(seconds, _CYCLE_SECONDS)
    moment = datetime.fromtimestamp(within_the_first, UTC)
    year = moment.year + cycles * _CYCLE_YEARS
    sign = "+" if year > _LAST_FOUR_DIGIT_YEAR else ""
    return f"{sign}{year:04d}{moment.strftime(_AFTER_THE_YEAR)}"


def _cut_share(share: Fraction) -> str:
    """A share as a percentage cut to one decimal, so a page below a threshold never reads as
    at it."""
    whole, tenth = divmod(math.floor(share * 1000), 10)
    return f"{whole}.{tenth}%"


def _printable(line: str) -> str:
    return "".join(
        char.encode("unicode_escape").decode("ascii")
        if unicodedata.category(char) in _ESCAPED_CATEGORIES
        else char
        for char in line
    )
