"""Read the capability census and the access documentation from ``docs/reference.md``.

The error table and the exit-code table are bound: they are Markdown tables the
reference already carries. The census of classes and the shipped policy's table do not
exist yet, so their readers stay unbound until a binding step teaches them the
documented format.

Census units are named in one fixed spelling, whatever the document's own layout:

- a published tool that takes no action, or a verb reached through a lane:
  ``search``, ``home``, ``curate_example``, ``baseline_probe``;
- an action of a tool or of a lane-routed verb: ``<tool-or-verb>.<action>``, as in
  ``loop.set_baseline`` or ``vault.use``;
- the two forms of ``cadence`` of ``loop``: ``loop.cadence (read)`` and
  ``loop.cadence (change)``;
- a command of the command line: ``cli: <command>``, as in ``cli: improve freeze``;
- a mode of ``improve loop``: ``cli: improve loop <flag>``, and the watch (no mode
  flag) as ``cli: improve loop (watch)``;
- a loop pass on its schedule: ``loop pass on its schedule``.
"""

from __future__ import annotations

import re
from pathlib import Path

from drivers import UnboundDriverError

REFERENCE = Path(__file__).resolve().parents[3] / "docs" / "reference.md"

CLASSES = frozenset({"read", "write", "operate", "admin", "instrument"})
SCHEDULED_PASS = "loop pass on its schedule"


def census_entries() -> list[tuple[str, str]]:
    """Every (unit, class) pair the census lists, one per listed row, in document order."""
    raise UnboundDriverError(
        "the reference documentation lists every tool, every action of every tool that "
        "takes actions, every command and every form of a unit with its capability class, "
        "and a reader can turn that list into (unit, class) pairs"
    )


def documented_policy() -> dict[str, frozenset[str]]:
    """The shipped policy as the reference states it: each principal kind and its classes."""
    raise UnboundDriverError(
        "the reference documentation states the shipped policy as a table of principal "
        "kinds and the capability classes each is granted"
    )


def error_table_row(code: str) -> tuple[str, str] | None:
    """The (meaning, fix) cells of ``code``'s row in the error envelope table, if it has one."""
    for cells in _table_rows(_section("## Error envelope")):
        if cells[0] == f"`{code}`" and len(cells) >= 3:
            return cells[1], cells[2]
    return None


def exit_code_meanings() -> dict[int, str]:
    """Each exit status the command line's exit-code table lists, with its meaning cell."""
    meanings: dict[int, str] = {}
    for cells in _table_rows(_section("### Exit codes")):
        if cells[0].isdigit():
            meanings[int(cells[0])] = " ".join(cells[1:])
    return meanings


def _section(heading: str) -> list[str]:
    """The lines under ``heading`` up to the next heading of the same or a higher level."""
    lines = REFERENCE.read_text(encoding="utf-8").splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    start = lines.index(heading) + 1
    for offset, line in enumerate(lines[start:]):
        match = re.match(r"^(#+) ", line)
        if match and len(match.group(1)) <= level:
            return lines[start : start + offset]
    return lines[start:]


def _table_rows(lines: list[str]) -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in lines
        if line.startswith("|")
    ]
