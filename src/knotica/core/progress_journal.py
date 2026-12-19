"""The progress journal: one topic's append-only record of sessions, as text and nothing else.

``<topic>/.knotica/progress.md`` is the concatenation of entries. Each is a heading, an optional
``work_item:`` line, a blank line and the body::

    ## <id> | <kind>/<id> | <title>

so one line search for ``^## 20`` lists every entry. This one pure module holds the grammar, the
limits and the refusals, so the writer, the tool and the command line decide the same things
from the same text: nothing here reads a file, a clock or a store.

Append-only by construction: ``append`` returns the stored text, a separator and the rendered
entry, and nothing else, and no body can forge an entry, because the heading grammar is what
splits the file and ``validate`` refuses every body line that starts like one. Text outside an
entry (a hand edit, a merge) stays on disk and is counted as skipped by ``parse_journal``. The
heading names the principal's kind and id and not its surface, so an entry read back has no
surface to give.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from typing import Literal, get_args

from knotica.core.principal import Principal, PrincipalError, PrincipalKind

__all__ = [
    "BODY_MAX_BYTES",
    "ENTRY_AT_FORMAT",
    "PAGE_DEFAULT",
    "PAGE_MAX",
    "PAGE_MIN",
    "TITLE_MAX_CHARS",
    "WORK_ITEM_MAX_CHARS",
    "InvalidCursorError",
    "Page",
    "Problem",
    "ProgressEntry",
    "append",
    "journal_path",
    "next_entry_id",
    "page",
    "parse_journal",
    "render_entry",
    "validate",
    "work_item_problem",
]

#: Most code points a title holds.
TITLE_MAX_CHARS = 100

#: Most UTF-8 bytes a body holds, counted without the line breaks that end it.
BODY_MAX_BYTES = 2048

#: Most characters a work item holds.
WORK_ITEM_MAX_CHARS = 64

#: A page's size: its default and its two edges.
PAGE_DEFAULT = 5
PAGE_MIN = 1
PAGE_MAX = 20

_JOURNAL_FILE = ".knotica/progress.md"
#: How an entry's time is spelled: in its id, and in every answer that names it.
ENTRY_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_WORK_ITEM_KEY = "work_item: "
_FIELD_SEPARATOR = " | "

_ID_PATTERN = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z(?:-\d+)?"
_KINDS = "|".join(get_args(PrincipalKind))
_HEADING = re.compile(
    rf"## (?P<id>{_ID_PATTERN}) \| (?P<kind>{_KINDS})/(?P<by>[^\s/|]+) \| (?P<title>.*)"
)
# Wider than ``_HEADING`` on purpose: every line that could start an entry splits the file,
# and a body may hold none of them, so a malformed heading is skipped and never absorbed.
_HEADING_SHAPE = re.compile(r"## \d{4}-\d{2}-\d{2}")
_WORK_ITEM = re.compile(r"[A-Za-z0-9._/-]*")

# A title is one line: no control character and no Unicode line or paragraph separator.
_LINE_BREAKING_CATEGORIES = frozenset({"Cc", "Zl", "Zp"})

_PLACEHOLDER_SURFACE = "cli"


class InvalidCursorError(ValueError):
    """A cursor is malformed or names no entry of this journal; the caller reads again without it."""


@dataclass(frozen=True)
class ProgressEntry:
    """One session's entry. ``at`` is the time ``id`` names: ``<at>`` or ``<at>-<n>``."""

    id: str
    kind: PrincipalKind
    principal_id: str
    title: str
    work_item: str
    body: str

    @property
    def at(self) -> datetime:
        """The UTC second the id names."""
        return datetime.strptime(self.id[: len("2026-12-16T22:41:07Z")], ENTRY_AT_FORMAT).replace(
            tzinfo=UTC
        )


@dataclass(frozen=True)
class Problem:
    """The first reason an entry is refused: the argument at fault, what is wrong and the fix."""

    field: Literal["entry_title", "entry_body", "work_item"]
    message: str
    fix: str


@dataclass(frozen=True)
class Page:
    """One page of entries, newest first, and where the next one starts."""

    entries: tuple[ProgressEntry, ...]
    total_count: int
    has_more: bool
    next_cursor: str | None


def journal_path(topic: str) -> str:
    """The vault-relative path of a topic's journal."""
    return f"{topic}/{_JOURNAL_FILE}"


def validate(title: str, body: str, work_item: str) -> Problem | None:
    """The first problem with these three fields, or ``None``: title, then body, then work item."""
    return _title_problem(title) or _body_problem(body) or work_item_problem(work_item)


def next_entry_id(existing: Collection[str], at: datetime) -> str:
    """The id for an entry made at ``at``: the time, or the time and the first free ``-<n>``."""
    if at.tzinfo is None:
        raise ValueError("an entry's time needs a time zone")
    base = at.astimezone(UTC).strftime(ENTRY_AT_FORMAT)
    if base not in existing:
        return base
    suffix = 2
    while f"{base}-{suffix}" in existing:
        suffix += 1
    return f"{base}-{suffix}"


def render_entry(entry: ProgressEntry) -> str:
    """The text one entry stores, ending in one line break; a ``ValueError`` for an unstorable one.

    The body is stored without the line breaks that ended it. The refusal is the same as
    ``validate``'s, so no route to the file writes what the grammar could read as another entry.
    """
    _require_storable(entry)
    heading = f"## {entry.id}{_FIELD_SEPARATOR}{entry.kind}/{entry.principal_id}{_FIELD_SEPARATOR}{entry.title}"
    work_item = f"{_WORK_ITEM_KEY}{entry.work_item}\n" if entry.work_item else ""
    return f"{heading}\n{work_item}\n{_stored_body(entry.body)}\n"


def append(stored: str, entry: ProgressEntry) -> str:
    """The stored text, a separator and the rendered entry; every earlier character is kept."""
    return stored + _separator(stored) + render_entry(entry)


def parse_journal(text: str) -> tuple[tuple[ProgressEntry, ...], int]:
    """The entries in file order and the count of text that is not an entry.

    A block that starts like a heading and does not parse, and any text before the first heading,
    count once each. Never raises for the text's content. Every line ending (``\\r\\n``, ``\\r``)
    ends a line, so a journal an editor saved with other endings parses as the same entries.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    starts = [n for n, line in enumerate(lines) if _HEADING_SHAPE.match(line)]
    skipped = 1 if "\n".join(lines[: starts[0] if starts else len(lines)]).strip() else 0
    entries: list[ProgressEntry] = []
    for begin, end in pairwise([*starts, len(lines)]):
        entry = _parse_block(lines[begin], lines[begin + 1 : end])
        if entry is None:
            skipped += 1
        else:
            entries.append(entry)
    return tuple(entries), skipped


def page(entries: Sequence[ProgressEntry], limit: int, cursor: str | None) -> Page:
    """``limit`` entries, newest first, after the entry ``cursor`` names (none: from the newest).

    ``entries`` are in file order. The cursor holds the last id of the page before, so a newer
    entry landing between two calls shifts nothing. ``limit`` outside its range is a
    ``ValueError``; a cursor naming no entry is an ``InvalidCursorError``.
    """
    if not PAGE_MIN <= limit <= PAGE_MAX:
        raise ValueError(f"limit {limit} is outside {PAGE_MIN} to {PAGE_MAX}")
    newest = tuple(reversed(entries))
    start = _position_after(newest, cursor) if cursor else 0
    window = newest[start : start + limit]
    has_more = start + len(window) < len(newest)
    return Page(window, len(newest), has_more, _encode_cursor(window[-1].id) if has_more else None)


def _title_problem(title: str) -> Problem | None:
    if not title.strip():
        return Problem(
            "entry_title",
            "entry_title is empty.",
            "Give entry_title 1 to 100 characters on one line.",
        )
    if len(title) > TITLE_MAX_CHARS:
        return Problem(
            "entry_title",
            f"entry_title is {len(title)} characters, over its {TITLE_MAX_CHARS}-character limit.",
            f"Shorten entry_title to {TITLE_MAX_CHARS} characters or fewer.",
        )
    if any(unicodedata.category(char) in _LINE_BREAKING_CATEGORIES for char in title):
        return Problem(
            "entry_title",
            "entry_title holds a line break or a control character.",
            "Write entry_title on one line, with no control characters.",
        )
    return None


def _body_problem(body: str) -> Problem | None:
    stored = _stored_body(body)
    if not stored.strip():
        return Problem(
            "entry_body", "entry_body is empty.", f"Give entry_body 1 to {BODY_MAX_BYTES:,} bytes."
        )
    size = len(stored.encode("utf-8"))
    if size > BODY_MAX_BYTES:
        return Problem(
            "entry_body",
            f"entry_body is {size:,} bytes, over its {BODY_MAX_BYTES:,}-byte limit.",
            f"Shorten entry_body to {BODY_MAX_BYTES:,} bytes or fewer.",
        )
    for number, line in enumerate(body.splitlines(), start=1):
        if _HEADING_SHAPE.match(line):
            return Problem(
                "entry_body",
                f"entry_body line {number} reads as a journal entry's heading.",
                "Change that line so it does not start with '## ' and a date; prefixing it with '> ' is enough.",
            )
    return None


def work_item_problem(work_item: str) -> Problem | None:
    """The first rule a work item's name breaks (length, then alphabet), or ``None``.

    The one statement of what a work item may be called: an entry's ``validate`` and a claim's
    name both ask it.
    """
    if len(work_item) > WORK_ITEM_MAX_CHARS:
        return Problem(
            "work_item",
            f"work_item is {len(work_item)} characters, over its {WORK_ITEM_MAX_CHARS}-character limit.",
            f"Shorten work_item to {WORK_ITEM_MAX_CHARS} characters or fewer.",
        )
    if _WORK_ITEM.fullmatch(work_item) is None:
        return Problem(
            "work_item",
            "work_item holds a character outside letters, digits, '.', '_', '/' and '-'.",
            "Use only letters, digits, '.', '_', '/' and '-' in work_item.",
        )
    return None


def _stored_body(body: str) -> str:
    return body.rstrip("\r\n")


def _separator(stored: str) -> str:
    if not stored:
        return ""
    return "\n" if stored.endswith("\n") else "\n\n"


def _require_storable(entry: ProgressEntry) -> None:
    heading = _HEADING.fullmatch(f"## {entry.id} | {entry.kind}/{entry.principal_id} | x")
    if heading is None or _principal_of(entry.kind, entry.principal_id) is None:
        raise ValueError(
            f"entry {entry.id!r} by {entry.kind}/{entry.principal_id!r} cannot be stored"
        )
    problem = validate(entry.title, entry.body, entry.work_item)
    if problem is not None:
        raise ValueError(problem.message)


def _principal_of(kind: str, principal_id: str) -> Principal | None:
    """The principal's id rule is ``Principal``'s own; the surface is not stored, so any serves."""
    try:
        return Principal(kind, principal_id, _PLACEHOLDER_SURFACE)  # type: ignore[arg-type]
    except PrincipalError:
        return None


def _parse_block(heading_line: str, rest: Iterable[str]) -> ProgressEntry | None:
    heading = _HEADING.fullmatch(heading_line)
    if heading is None or _principal_of(heading["kind"], heading["by"]) is None:
        return None
    lines = list(rest)
    work_item = ""
    if lines and lines[0].startswith(_WORK_ITEM_KEY):
        work_item = lines.pop(0).removeprefix(_WORK_ITEM_KEY)
    if lines and lines[0] == "":
        lines.pop(0)
    kind: PrincipalKind = heading["kind"]  # type: ignore[assignment]
    return ProgressEntry(
        heading["id"],
        kind,
        heading["by"],
        heading["title"],
        work_item,
        _stored_body("\n".join(lines)),
    )


def _position_after(newest: Sequence[ProgressEntry], cursor: str) -> int:
    after = _decode_cursor(cursor)
    for position, entry in enumerate(newest):
        if entry.id == after:
            return position + 1
    raise InvalidCursorError("the cursor names no entry of this journal")


def _encode_cursor(entry_id: str) -> str:
    return base64.urlsafe_b64encode(entry_id.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> str:
    try:
        return base64.b64decode(cursor.encode("ascii"), altchars=b"-_", validate=True).decode(
            "utf-8"
        )
    except (binascii.Error, UnicodeError) as error:
        raise InvalidCursorError("the cursor is not one this journal issued") from error
