"""Read a change from git: the only place where the floors' judge meets a vault.

A change is read by object id, from commits alone: nothing is checked out, written or locked,
and what stands uncommitted in the work tree is never seen. Two kinds of file are opened and no
other: Markdown files, of the change's two commits and, for a page put on trial, of the commit
that recorded the trial; and the records of the topic's own trials. Nothing at or below a dot
name is opened, so no machine record is, a sealed canary included.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PositiveInt, TypeAdapter, ValidationError

from knotica.core.floors.change import (
    Another,
    Applier,
    Blob,
    Change,
    Entry,
    EntryKind,
    NotText,
    Person,
    Snapshot,
    Text,
    Trial,
    TrialVerdict,
    Unnamed,
    is_page,
    may_be_read,
)
from knotica.core.floors.passages import _BYTE_ORDER_MARK, _LINE_END, _Blocks
from knotica.core.floors.preservation import could_clear, lost_sources
from knotica.core.operation_classes import RecordedCommit, TransactionOperation
from knotica.core.vault_layout import is_dot_location
from knotica.core.vcs import GitError, VaultVcs
from knotica.guillotine.paths import reports_dir

__all__ = ["ChangeReader", "UnreadableChangeError"]

_RECORD_SUFFIX = ".json"
_SHOWN_ID_LENGTH = 12
#: A change needs two snapshots, and the next one on a line usually starts where it ended.
_SNAPSHOTS_KEPT = 4


class UnreadableChangeError(Exception):
    """The change cannot be read at all. The message says why, and never names the vault's place
    on disk: a verdict quotes it, and two clones of one vault are judged alike."""


class ChangeReader:
    """Reads the changes of one vault, each file's text once however many commits hold it."""

    def __init__(self, vcs: VaultVcs) -> None:
        self._vcs = vcs
        self._blobs: dict[str, Blob] = {}
        self._snapshot = lru_cache(maxsize=_SNAPSHOTS_KEPT)(self._read_snapshot)

    def commit(self, topic: str, commit: str, parent: str) -> Change:
        """The change ``commit`` made to ``topic`` against ``parent``, both given by whole id.

        Its trials are those recorded as applied on the parent that could clear a source the
        commit loses: one the commit itself brings is not among them. Raises
        :class:`UnreadableChangeError` when git cannot list either commit or cannot answer for
        its files.
        """
        base, after = self._snapshot(parent), self._snapshot(commit)
        applied: list[tuple[str, str, _Applied]] = []
        unreadable: list[str] = []
        for name, path in _trial_records(topic, base):
            try:
                record = _parse_record(self._record(base.entries[path]))
            except (_UnreadableRecordError, GitError, ValueError):
                unreadable.append(name)
                continue
            if isinstance(record, _Applied):
                applied.append((name, path, record))
        # The trials are read only for a loss, and each costs three reads of git.
        lost = lost_sources(Change(topic, base, after)) if applied else ()
        trials: list[Trial] = []
        for name, path, record in applied:
            try:
                windows = record.windows_of_pages(topic)
                if could_clear(record.recommendation, [one.text for one in windows], lost):
                    trials.append(self._trial(name, path, base.commit, record, windows))
            except (GitError, ValueError):
                unreadable.append(name)
        return Change(topic, base, after, tuple(trials), tuple(sorted(unreadable)))

    def _read_snapshot(self, commit: str) -> Snapshot:
        shown = commit[:_SHOWN_ID_LENGTH]
        try:
            listed = self._vcs.tree_entries(commit)
            entries = {
                path: Entry(EntryKind(entry.kind), entry.object_id)
                for path, entry in listed.items()
            }
            texts = [
                entry.object_id
                for path, entry in entries.items()
                if entry.kind is EntryKind.FILE and may_be_read(path)
            ]
        except (GitError, ValueError) as error:
            raise UnreadableChangeError(f"git cannot list the files of commit {shown}") from error
        try:
            self._fetch(texts)
        except (GitError, ValueError) as error:
            raise UnreadableChangeError(f"git cannot read the files of commit {shown}") from error
        return Snapshot(commit, entries, self._blobs)

    def _trial(
        self, name: str, path: str, base: str, record: _Applied, windows: Iterable[_Passage]
    ) -> Trial:
        """The trial recorded at ``path``: who applied it, and what of its windows its
        pages show."""
        writer = self._vcs.last_writer(base, path)
        applier = _applier(None if writer is None else writer.recorded)
        # A trial's own commit changes no page, so the pages stand there as it examined them.
        pages = {} if writer is None else self._files_at(writer.commit, windows)
        placed: list[str] = []
        unplaced: list[str] = []
        for window in windows:
            text = _shown_text(window, pages.get(window.path))
            if text is None:
                unplaced.append(window.text)
            else:
                placed.append(text)
        return Trial(name, record.recommendation, tuple(placed), applier, tuple(unplaced))

    def _files_at(self, commit: str, windows: Iterable[_Passage]) -> dict[str, Blob]:
        """The file each window was cut from as ``commit`` holds it, by path, where it is one."""
        listed = self._vcs.tree_entries(commit)
        found = {window.path: listed[window.path] for window in windows if window.path in listed}
        files = {path: one.object_id for path, one in found.items() if one.kind == "file"}
        self._fetch(files.values())
        return {path: self._blobs[object_id] for path, object_id in files.items()}

    def _record(self, entry: Entry) -> Blob:
        if entry.kind is not EntryKind.FILE:
            return NotText("the record is no file of its own")
        self._fetch([entry.object_id])
        return self._blobs[entry.object_id]

    def _fetch(self, object_ids: Iterable[str]) -> None:
        """Hold the text of each object, asking git only for those not held yet."""
        missing = [object_id for object_id in object_ids if object_id not in self._blobs]
        for object_id, content in self._vcs.read_objects(missing).items():
            self._blobs[object_id] = _blob(content)


def _blob(content: bytes | None) -> Blob:
    if content is None:
        return NotText("git can no longer read the file's content")
    try:
        return Text(content.decode("utf-8"))
    except UnicodeDecodeError:
        # The bytes that are no text stand as escapes, so the one rule for a body cuts it here too.
        escaped = Text(content.decode("utf-8", errors="surrogateescape"))
        body = escaped.body.encode("utf-8", errors="surrogateescape")
        return NotText("the file is not UTF-8 text", body)


# The records of trials


class _DryRun(BaseModel):
    """A trial that changed nothing. Nothing else of its record is read, for it clears nothing."""

    status: Literal["dry-run"]


class _Passage(BaseModel):
    """A window of lines the guillotine cut out of a file; the first line of a file is 1."""

    path: str
    line_start: PositiveInt
    text: str


class _Applied(BaseModel):
    """What the floors need of an applied trial's record; its other fields are left alone."""

    status: Literal["applied"]
    recommendation: TrialVerdict
    passages: tuple[_Passage, ...]

    def windows_of_pages(self, topic: str) -> list[_Passage]:
        """The passages cut from the topic's pages. The path alone tells one: a page may be gone
        from the base since its trial."""
        return [passage for passage in self.passages if is_page(passage.path, topic)]


_Record = _DryRun | _Applied
_RECORD: TypeAdapter[_Record] = TypeAdapter(Annotated[_Record, Field(discriminator="status")])


class _UnreadableRecordError(Exception):
    """A trial's record cannot be read as one."""


def _trial_records(topic: str, base: Snapshot) -> Iterator[tuple[str, str]]:
    """The name and path of each trial recorded for ``topic``, by name."""
    folder = PurePosixPath(reports_dir(topic))
    for path in sorted(base.entries):
        location = PurePosixPath(path)
        if location.parent != folder or location.suffix != _RECORD_SUFFIX:
            continue
        if not is_dot_location(location):
            yield location.stem, path


def _parse_record(blob: Blob) -> _Record:
    if isinstance(blob, NotText):
        raise _UnreadableRecordError(blob.reason)
    try:
        return _RECORD.validate_json(blob.raw)
    except ValidationError as error:
        raise _UnreadableRecordError("the record does not parse") from error


# What a page shows of a trial's window


def _shown_text(window: _Passage, page: Blob | None) -> str | None:
    """The window without its page's frontmatter and without what a comment hides, or ``None``
    when ``page`` does not hold it where the record says: the page was edited and not committed
    when it was tried.

    The list of sources in a frontmatter cites for the page as a whole. Left in, a match on a
    page's tags would clear every source the page lists. And a source only a comment names is
    cited by nothing. The whole page tells what a comment hides: the window may cut one.
    """
    if not isinstance(page, Text):
        return None
    above = window.line_start - 1
    lines = window.text.split("\n")
    # ``splitlines``, as the guillotine counts lines: its numbers mean nothing by another rule.
    if page.raw.splitlines()[above : above + len(lines)] != lines:
        return None
    first = max(above, len(page.raw.removesuffix(page.body).splitlines()))
    stored = page.raw.splitlines(keepends=True)
    hidden = _places_in_comments(page)
    starts_at = sum(map(len, stored[:first]))
    shown: list[str] = []
    for line, as_stored in zip(lines[first - above :], stored[first:], strict=False):
        text = "".join(char for at, char in enumerate(line, starts_at) if at not in hidden)
        # A line a comment leaves empty is gone from the page; one that was empty still parts text.
        if _says_something(text) or not _says_something(line):
            shown.append(text)
        starts_at += len(as_stored)
    return "\n".join(shown)


def _says_something(line: str) -> bool:
    return bool(line.strip(" \t>"))  # more than the marks of a block quote


def _places_in_comments(page: Text) -> frozenset[int]:
    """The place in ``page.raw`` of each character that a comment of its body holds."""
    body = page.body.removeprefix(_BYTE_ORDER_MARK)
    following = deque(_LINE_END.split(body))
    below = [len(body) - end.start() for end in _LINE_END.finditer(body)] + [0]
    parser = _CommentFinder(below=below)
    while following:
        parser.feed(following.popleft(), following)
    size = len(page.raw)
    return frozenset(
        at for opens, ends in parser.comments for at in range(size - opens, size - ends)
    )


@dataclass
class _CommentFinder(_Blocks):
    """The floors' own parser, noting each comment it takes out of a body: what is a comment is
    decided there and nowhere else.

    A place is told by how many characters stand from it to the end of the body: the parser may
    strip the start of a line it holds, never its end.
    """

    below: list[int] = field(default_factory=list)  # characters below each line's text
    comments: list[tuple[int, int]] = field(default_factory=list)

    def _after_comment(self, mark: re.Match[str], depth: int, following: deque[str]) -> str | None:
        opens = self._below_the_line_before(following) + len(mark.string) - mark.start()
        rest = super()._after_comment(mark, depth, following)
        if rest is not None:  # the parser has now taken the lines the comment ran over
            self.comments.append((opens, self._below_the_line_before(following) + len(rest)))
        return rest

    def _below_the_line_before(self, following: deque[str]) -> int:
        return self.below[-1 - len(following)]


def _applier(recorded: RecordedCommit | None) -> Applier:
    """Who applied the trial whose record a commit wrote, by what the commit's block says.

    Only the guillotine applies a trial. A commit of another operation (a repair that restores
    the record, a page's write the record was squashed into) does not say who did.
    """
    if recorded is None or recorded.operation is not TransactionOperation.GUILLOTINE_VERDICT:
        return Unnamed()
    principal = recorded.principal
    if principal.kind == "human":
        return Person()
    return Another(principal.kind, principal.id)
