"""Read the capability census and the access documentation from ``docs/reference.md``.

Every reader here parses a Markdown table of the reference. The census is the table
under ``### Census``: the first cell's backticked text is the unit, the second cell its
class. The shipped policy is the table under ``### Shipped policy``: the first cell is a
principal kind, the second its comma-separated classes. A section the reference does
not have yet makes its reader fail with the missing heading named, not with an unbound
driver.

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

REFERENCE = Path(__file__).resolve().parents[3] / "docs" / "reference.md"

CLASSES = frozenset({"read", "write", "operate", "admin", "instrument"})
SCHEDULED_PASS = "loop pass on its schedule"


def census_entries() -> list[tuple[str, str]]:
    """Every (unit, class) pair the census lists, one per listed row, in document order."""
    entries: list[tuple[str, str]] = []
    for cells in _body_rows(_section("### Census")):
        unit = re.search(r"`([^`]+)`", cells[0])
        if unit is not None and len(cells) >= 2:
            entries.append((unit.group(1), cells[1].strip("`")))
    return entries


def documented_policy() -> dict[str, frozenset[str]]:
    """The shipped policy as the reference states it: each principal kind and its classes."""
    return {
        cells[0].strip("`"): frozenset(
            name.strip().strip("`") for name in cells[1].split(",") if name.strip()
        )
        for cells in _body_rows(_section("### Shipped policy"))
        if len(cells) >= 2
    }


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
    assert heading in lines, f"docs/reference.md has no {heading!r} section"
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


def _body_rows(lines: list[str]) -> list[list[str]]:
    """The table rows of ``lines`` without each table's header and its separator row."""
    rows = _table_rows(lines)
    is_separator = [all(re.fullmatch(r":?-{3,}:?", cell) for cell in row) for row in rows]
    return [
        row
        for index, row in enumerate(rows)
        if not is_separator[index] and not (index + 1 < len(rows) and is_separator[index + 1])
    ]
