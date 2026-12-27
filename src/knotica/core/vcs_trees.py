"""Whole trees, objects and a branch's own line, read from git by id.

A mixin ``VaultVcs`` inherits, for a reader that judges commits without checking one out. Its
reads take git's output as bytes: ``VaultVcs._run`` turns every carriage return into a line
feed and fails a whole batch on one file that is not text, and a verdict on a stored source
needs its exact bytes. Records are split at NUL, the one byte neither a name nor a commit
message can hold.

Nothing here writes, waits for a lock or depends on what is checked out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from textwrap import dedent
from typing import TYPE_CHECKING, Literal

from knotica.core.operation_classes import (
    ID_KEY,
    KIND_KEY,
    OPERATION_KEY,
    SURFACE_KEY,
    RecordedCommit,
    read_trailer_block,
)
from knotica.core.principal import Principal

if TYPE_CHECKING:
    from collections.abc import Sequence

_NUL = b"\0"
_LINE_BREAK = b"\n"

#: What an entry of a listed tree is. A listing that recurses shows no folder.
_KIND_BY_MODE: dict[bytes, Literal["link", "submodule"]] = {
    b"120000": "link",
    b"160000": "submodule",
}
#: ``git ls-tree`` gives ``<mode> <type> <object>``, a tab, then the name.
_LISTING_FIELDS = 3

#: ``git cat-file --batch`` answers ``<id> <type> <size>``, a line feed, the content and a line
#: feed; or ``<id> missing``.
_BATCH_FOUND_FIELDS = 3
_MISSING = b"missing"

#: The settings and options that keep a user's configuration out of what ``git log`` answers.
#: ``log.follow`` above all: with it, a path's last writer can be a commit a merge overruled.
_PLAIN_LOG = (
    "-c",
    "trailer.separators=:",
    "-c",
    "log.follow=false",
    "-c",
    "log.diffMerges=separate",
    "-c",
    "log.showRoot=true",
    "log",
    "--no-show-signature",
    "--encoding=UTF-8",
)
_TRAILERS = "%(trailers:only,unfold)"
#: What ``_recorded`` reads: the whole message, then the trailers git finds at its end.
_WHO = f"%B%x00{_TRAILERS}"
#: A NUL opens each record: a name is never empty, so an empty field ends a commit's names.
_LINE_FORMAT = f"--format=%x00%H%x00%P%x00%ct%x00%s%x00{_WHO}%x00"
_LINE_FIELDS = 6
#: Has the line's log name what each commit changed against its first parent.
_CHANGED_NAMES = ("-m", "--no-renames", "--ignore-submodules=none", "--name-only")
_WRITER_FORMAT = f"--format=%H%x00%P%x00{_WHO}%x00"
#: On macOS git folds the Unicode form of a path given as an argument; this one is taken as is.
_EXACT_UNICODE = ("-c", "core.precomposeunicode=false")

#: How git tells a paragraph of trailers from prose: every line is one, or one of git's own
#: stands among them and the other lines are at most three times as many.
_PARAGRAPH_BREAK = re.compile(r"\n(?:[ \t\r]*\n)+")
_TRAILER_LINE = re.compile(r"[A-Za-z0-9-]+[ \t]*:|\(cherry picked from commit |[ \t#]")
_GITS_OWN_TRAILERS = ("Signed-off-by: ", "(cherry picked from commit ")
_OTHER_LINES_PER_TRAILER = 3
_BLOCK_KEYS = frozenset({KIND_KEY, ID_KEY, SURFACE_KEY, OPERATION_KEY})


@dataclass(frozen=True)
class TreeEntry:
    """What a commit's tree holds at one path: its kind, and git's id of it."""

    kind: Literal["file", "link", "submodule"]
    object_id: str


@dataclass(frozen=True)
class LineCommit:
    """One commit of a branch's first-parent line, and what it changed there.

    ``paths`` names every path the commit added, changed or removed against its first parent,
    whatever came in through a merge included; for a commit with no parent, all it holds. It is
    ``None`` when git has lost a tree that says so, the commit's own or its first parent's.
    ``committed_at`` is in seconds since the epoch, ``None`` when the commit holds no committer
    date git can read. ``principal`` is ``None`` for a commit whose trailer block is not
    complete and valid, or is not the only one of its message.
    """

    sha: str
    first_parent: str | None
    committed_at: int | None
    subject: str
    principal: Principal | None
    paths: frozenset[str] | None


@dataclass(frozen=True)
class PathWriter:
    """The commit that wrote a path as it stands, and who it says acted and by which operation.

    ``recorded`` is ``None`` when the commit's message does not say it, once and completely.
    """

    commit: str
    recorded: RecordedCommit | None


class VaultTreeReads:
    """Reads by commit and by object id; the host class supplies the rest."""

    if TYPE_CHECKING:
        # The members the mixin depends on, declared for the type checker only.
        def _resolve_commit(self, ref: str) -> str: ...

        def _run_bytes(self, arguments: Sequence[str], input_bytes: bytes = b"") -> bytes: ...

    def tree_entries(self, commit: str) -> dict[str, TreeEntry]:
        """Return every file, link and submodule of ``commit``'s tree by its path (read-only).

        Paths are the ones git stored, from the repository's root; a link is an entry of its
        own and is never followed. Raises ``GitError`` when git cannot list the tree and
        ``ValueError`` when its listing cannot be told apart into one entry a path.
        """
        listing = self._run_bytes(["ls-tree", "-r", "-z", "--full-tree", commit])
        records = listing.split(_NUL)[:-1]
        entries = dict(_parse_listed(record) for record in records)
        if len(entries) != len(records):
            raise ValueError(f"the tree of {commit} lists one path twice")
        return entries

    def read_objects(self, object_ids: Iterable[str]) -> dict[str, bytes | None]:
        """Return the exact bytes of each object by its full id, in one git process (read-only).

        An object git does not have, or can no longer read, is ``None`` and fails none of the
        others. Git gives up at an object whose content breaks off, so each one of those costs
        one process more. No id starts no process. Raises ``GitError`` when git fails for a
        reason that is not one of these objects.
        """
        from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

        contents: dict[str, bytes | None] = dict.fromkeys(object_ids)
        wanted = list(contents)
        while wanted:
            requests = "".join(f"{object_id}\n" for object_id in wanted).encode()
            try:
                output = self._run_bytes(["cat-file", "--batch"], requests)
            except GitError as error:
                # Git names the object it gave up at. A timeout or a lost repository names none.
                still_wanted = [object_id for object_id in wanted if object_id not in error.output]
                if still_wanted == wanted:
                    raise
                wanted = still_wanted
                continue
            contents.update(_batch_contents(output, wanted))
            break
        return contents

    def line_commits(self, ref: str) -> list[LineCommit]:
        """Return the commits on the first-parent line that ends at ``ref``, newest first.

        The line is the one :meth:`first_parent_line` names, read in one ``git log`` with what
        each commit changed. A merge is one commit, compared with its first parent; both names
        of a renamed file are changed. A lost tree fails that log, and the line is then read in
        parts, so the commits that need the tree are the only ones with no ``paths``. Read-only.
        Raises ``GitError`` when ``ref`` is not one commit git can read or the line cannot be
        walked to its end, and ``ValueError`` when git's output does not split into records.
        """
        from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

        commit = self._resolve_commit(ref)
        try:
            return self._line_log(commit, *_CHANGED_NAMES)
        except GitError:
            unnamed = self._line_log(commit)  # opens no tree: it fails when the walk itself does
        return self._with_paths([replace(one, paths=None) for one in unnamed])

    def _with_paths(self, stretch: list[LineCommit]) -> list[LineCommit]:
        """Name what each commit of an unbroken stretch of the line changed, where git can tell.

        A stretch git fails on is read again in halves, down to the commits at fault: one lost
        tree costs about four logs for each doubling of the line's length.
        """
        from knotica.core.vcs import GitError  # here: ``core.vcs`` imports this module

        try:
            return self._line_log(stretch[0].sha, *_CHANGED_NAMES, f"--max-count={len(stretch)}")
        except GitError:
            if len(stretch) == 1:
                return stretch
        middle = len(stretch) // 2
        return [*self._with_paths(stretch[:middle]), *self._with_paths(stretch[middle:])]

    def _line_log(self, commit: str, *options: str) -> list[LineCommit]:
        command = [*_PLAIN_LOG, "--first-parent", "-z", _LINE_FORMAT, *options, commit, "--"]
        return list(_parse_line(self._run_bytes(command)))

    def last_writer(self, commit: str, path: str) -> PathWriter | None:
        """Return the newest commit up to ``commit`` that wrote ``path`` as it stands there.

        A merge that took the path from one of its sides did not write it: the commit on that
        side did. ``None`` when no commit wrote the path. Where a shallow clone's history is
        cut, git shows every file as written by the oldest commit it kept, so nothing is
        recorded of that commit here; nor of one whose message holds more than one trailer
        block, as a squash of several commits does. ``commit`` is taken as given, never checked
        first: a walk of a history asks this once a commit. Read-only. Raises ``GitError`` when
        git cannot answer.
        """
        output = self._run_bytes(
            [*_EXACT_UNICODE, *_PLAIN_LOG, "-1", _WRITER_FORMAT, commit, "--", path]
        )
        if not output:
            return None
        sha, parents, message, trailers, _ = output.split(_NUL)
        if not parents and self._is_shallow():
            return PathWriter(sha.decode(), None)
        return PathWriter(sha.decode(), _recorded(message, trailers))

    def _is_shallow(self) -> bool:
        return self._run_bytes(["rev-parse", "--is-shallow-repository"]).strip() == b"true"


def _parse_listed(record: bytes) -> tuple[str, TreeEntry]:
    meta, tab, name = record.partition(b"\t")
    fields = meta.split(b" ")
    if not tab or not name or len(fields) != _LISTING_FIELDS:
        raise ValueError(f"malformed tree listing entry: {record[:80]!r}")
    mode, _, object_id = fields
    return _name(name), TreeEntry(_KIND_BY_MODE.get(mode, "file"), object_id.decode())


def _name(stored: bytes) -> str:
    """A path as text. Bytes that are not UTF-8 are written as escapes, so any path can be
    shown and compared, and one file has one name in every read here."""
    return stored.decode("utf-8", errors="backslashreplace")


def _batch_contents(output: bytes, object_ids: list[str]) -> dict[str, bytes | None]:
    """Pair each requested id with its answer, held to the order they were asked in."""
    contents: dict[str, bytes | None] = {}
    position = 0
    for object_id in object_ids:
        line_end = output.find(_LINE_BREAK, position)
        answered, *rest = output[position:line_end].split(b" ")
        if line_end < 0 or answered != object_id.encode():
            raise ValueError(f"malformed batch answer for {object_id}")
        position = line_end + 1
        if rest == [_MISSING]:
            contents[object_id] = None
            continue
        if len(rest) != _BATCH_FOUND_FIELDS - 1:
            raise ValueError(f"malformed batch answer for {object_id}")
        end = position + int(rest[1])
        contents[object_id] = output[position:end]
        position = end + len(_LINE_BREAK)
    return contents


def _parse_line(output: bytes) -> Iterator[LineCommit]:
    """Read the records of ``_LINE_FORMAT``, each followed by the names it changed.

    A record is an empty field, five fields and an empty field; names follow, if any, the
    first after a line feed of git's own. The next record's empty field ends them.
    """
    fields = output.split(_NUL)
    position = 0
    while position < len(fields) - 1:
        record = fields[position : position + _LINE_FIELDS + 2]
        if len(record) != _LINE_FIELDS + 2 or record[0] or record[-1]:
            raise ValueError(f"malformed history record: {_NUL.join(record)[:80]!r}")
        position += len(record)
        end = position
        while end < len(fields) and fields[end]:
            end += 1
        names = _NUL.join(fields[position:end]).removeprefix(_LINE_BREAK)
        position = end
        yield _line_commit(record[1:-1], names.split(_NUL) if names else [])


def _line_commit(record: list[bytes], names: list[bytes]) -> LineCommit:
    sha, parents, committed_at, subject, message, trailers = record
    recorded = _recorded(message, trailers)
    return LineCommit(
        sha=sha.decode(),
        first_parent=parents.split(b" ")[0].decode() or None,
        # Git leaves the date empty when it is missing, negative or no number.
        committed_at=int(committed_at) if committed_at.isdigit() else None,
        subject=subject.decode("utf-8", errors="replace"),
        principal=None if recorded is None else recorded.principal,
        paths=frozenset(_name(name) for name in names),
    )


def _recorded(message: bytes, trailers: bytes) -> RecordedCommit | None:
    """What the commit's trailer block says, or ``None`` when its message does not say it once.

    A squash joins the messages of its commits, and git reads the trailers of the last alone:
    the others' work would pass for that one principal's.
    """
    recorded = read_trailer_block(trailers.decode("utf-8", errors="replace"))
    if recorded is None:
        return None
    text = message.decode("utf-8", errors="replace").rstrip()
    *earlier, _ = _PARAGRAPH_BREAK.split(text)
    return None if any(map(_is_of_a_block, earlier)) else recorded


def _is_of_a_block(paragraph: str) -> bool:
    """Whether git would read the paragraph as trailers, were it the last, and one of them is
    of a trailer block. Its indent is left aside, for git indents the messages a squash lists."""
    lines = dedent(paragraph).split("\n")
    if not any(line.partition(":")[0].rstrip() in _BLOCK_KEYS for line in lines):
        return False
    others = sum(_TRAILER_LINE.match(line) is None for line in lines)
    if any(line.startswith(_GITS_OWN_TRAILERS) for line in lines):
        return others <= _OTHER_LINES_PER_TRAILER * (len(lines) - others)
    return others == 0
