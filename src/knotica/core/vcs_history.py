"""Read-only history queries over the vault repository, as a mixin for ``VaultVcs``.

Everything here reads git history, a blob at a ref or the index, and never mutates
the repository -- a different reason to change from the write surface in
``core.vcs``. ``VaultVcs`` inherits the mixin, so callers see one class.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from knotica.core.vault_layout import Landing

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Sequence

# ``%x1f`` and ``%x1e`` (unit and record separators) delimit the fields and the
# records: neither occurs in a hash, and git's trailer paragraph is the only
# free text the format carries.
_FIELD_SEPARATOR = "\x1f"
_RECORD_SEPARATOR = "\x1e"
_ROW_FORMAT = "%H%x1f%P%x1f%(trailers:only,unfold)%x1e"
_ROW_FIELD_COUNT = 3

#: What ``git diff --raw`` reports a path's new mode as, read as what the branch leaves
#: there: a removed entry has the null mode; a symbolic link (120000) and a gitlink
#: (160000) are both read through to somewhere else; every other mode is a file.
_NULL_MODE = "000000"
_LINK_MODES = frozenset({"120000", "160000"})
_RAW_MODE_FIELDS = 2
#: ``git diff --raw``'s status for a path still in conflict.
_UNMERGED_STATUS = "U"
#: ``git ls-files -u`` gives ``<mode> <object> <stage>`` per side of a conflict; stage 3 is
#: the side being merged in.
_STAGE_FIELDS = 3
_INCOMING_STAGE = "3"
#: ``git cat-file --batch-check`` answers one line per input line, in order: ``<oid> <type>
#: <size>`` for an object, and the name echoed with one of these suffixes for none.
_BATCH_ABSENT_SUFFIXES = (" missing", " ambiguous")
_BATCH_ANSWER_FIELDS = 3
#: The kinds of entry a path may hold and count as a page's place: a file or a link (a
#: blob, whatever it points to) or a folder (a tree). A submodule is a ``commit``, and
#: holds no page.
_PRESENT_KINDS = frozenset({"blob", "tree"})
#: On macOS git folds the Unicode form of a name given as an argument, so a name asked
#: about alone is asked about as it is written, never as the filesystem would spell it.
_EXACT_UNICODE = ("-c", "core.precomposeunicode=false")
#: No entry of a git tree holds a NUL, and git reads a name given to it only up to one:
#: asked about ``page.md\0x`` it would answer for ``page.md``. Such a path is never asked.
_NUL = "\0"


def _can_name_an_entry(path: str) -> bool:
    """Whether a git tree could hold ``path``: no NUL, and text that encodes as UTF-8.

    A path that fails either test is absent without a question: a NUL ends a name early,
    and a lone surrogate cannot be written to a process, so asking would fail the read.
    """
    if _NUL in path:
        return False
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _travels_on_a_line(path: str) -> bool:
    """Whether ``path`` can be one line of git's input and one line of its output.

    A line feed ends a name early. A carriage return is dropped from the end of a name
    on input, and text mode turns one anywhere in the echo of a missing name into a
    line feed, so it would shift every answer after it.
    """
    return "\n" not in path and "\r" not in path


@dataclass(frozen=True)
class CommitRow:
    """One commit of a history read: its hash, its parents and its trailer paragraph.

    No subject is carried because nothing that reads history classifies a commit
    by its title; the trailer paragraph is the record of who acted.
    """

    sha: str
    parents: tuple[str, ...]
    trailers: str


@dataclass(frozen=True)
class IncomingEntry:
    """One path a branch changed since it forked, and what it leaves there."""

    path: str
    landing: Landing


class VaultHistoryQueries:
    """Read-only history queries; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The one member the mixin depends on, declared for the type checker
        # only: the real ``_run`` lives on the host (``VaultVcs``).
        def _run(
            self,
            arguments: "Sequence[str]",
            *,
            check: bool = True,
            retry_index_lock: bool = False,
            optional_locks: bool = True,
            input_text: str | None = None,
        ) -> "subprocess.CompletedProcess[str]": ...

    def commit_rows(self, ref: str) -> list[CommitRow]:
        """Return every commit reachable from ``ref``, newest first, in one git call.

        ``trailer.separators`` is pinned to ``:`` so parsing never depends on the
        user's git configuration. Raises ``GitError`` when ``ref`` cannot be read
        and ``ValueError`` when git's output does not split into rows.
        """
        result = self._run(
            ["-c", "trailer.separators=:", "log", f"--format={_ROW_FORMAT}", ref, "--"],
            optional_locks=False,
        )
        return [_parse_row(record) for record in _records(result.stdout)]

    def incoming_entries(self, base: str, head: str) -> list[IncomingEntry]:
        """Return each path ``head`` changed since it forked from ``base``, in one git call.

        Both sides of a rename are listed (``--no-renames``), and every path is read as
        stored, never quoted for a non-ASCII byte (``-z``). With more than one merge base
        git diffs against one of them (see :meth:`merge_bases`). Raises ``GitError`` when
        the range cannot be read and ``ValueError`` when git's output does not split into
        entries.
        """
        rows = self._raw_rows(["diff", "--raw", "--no-renames", "-z", f"{base}...{head}"])
        return [_parse_entry(meta, path) for meta, path in rows]

    def staged_entries(self) -> list[IncomingEntry]:
        """Return each path where the index differs from ``HEAD``, in two git calls at most.

        The index is what a merge in progress would commit. A path still in conflict is read as what its incoming side (stage 3) would leave
        there, or as nothing when that side deleted it: a caller resolving the conflict to
        the branch would commit that. Raises as :meth:`incoming_entries` does.
        """
        rows = self._raw_rows(["diff", "--cached", "--raw", "--no-renames", "-z", "HEAD"])
        settled = [_parse_entry(meta, path) for meta, path in rows if not _is_unmerged(meta)]
        if len(settled) == len(rows):
            return settled
        return settled + self._unmerged_entries()

    def merge_bases(self, one: str, other: str) -> list[str]:
        """Return every merge base of ``one`` and ``other`` (none for unrelated histories)."""
        result = self._run(["merge-base", "--all", one, other], check=False, optional_locks=False)
        return result.stdout.split()

    def _raw_rows(self, arguments: "Sequence[str]") -> list[tuple[str, str]]:
        """Run a ``--raw -z`` diff and pair each entry's metadata with its path."""
        result = self._run(arguments, optional_locks=False)
        fields = result.stdout.split("\0")
        if fields[-1] == "":
            fields.pop()
        if len(fields) % 2:
            raise ValueError(f"malformed raw diff: {result.stdout[:80]!r}")
        return list(zip(fields[::2], fields[1::2], strict=True))

    def _unmerged_entries(self) -> list[IncomingEntry]:
        """Read each conflicted path as its incoming side, from ``git ls-files -u``."""
        result = self._run(["ls-files", "-u", "-z"], optional_locks=False)
        incoming: dict[str, Landing] = {}
        for record in filter(None, result.stdout.split("\0")):
            meta, tab, path = record.partition("\t")
            fields = meta.split()
            if not tab or len(fields) != _STAGE_FIELDS or not path:
                raise ValueError(f"malformed unmerged entry: {record[:80]!r}")
            mode, _, stage = fields
            if stage == _INCOMING_STAGE:
                incoming[path] = _landing(mode)
            else:
                incoming.setdefault(path, "nothing")
        return [IncomingEntry(path, landing) for path, landing in incoming.items()]

    def file_exists_at(self, ref: str, path: str) -> bool:
        """Return whether ``path`` exists as a blob at ``ref`` (read-only)."""
        return self._exists_at_ref(ref, path)

    def objects_present_at(self, ref: str, paths: "Sequence[str]") -> frozenset[str]:
        """Return the ``paths`` that hold a file, a symbolic link or a folder at ``ref``.

        Each path is taken exactly as written (letter case and Unicode form included);
        a link is the entry itself, never followed, and a path beyond a link is absent.
        Anything else is absent: nothing, a submodule, an ambiguous name, a path holding
        a NUL or text that cannot be encoded as UTF-8 (no tree holds such a name, so it is
        not asked about). The paths that can travel on a line go in one ``git cat-file
        --batch-check`` process; each of the others is asked about alone. An empty list
        starts no process.
        """
        askable = [path for path in paths if _can_name_an_entry(path)]
        on_a_line = [path for path in askable if _travels_on_a_line(path)]
        alone = [path for path in askable if not _travels_on_a_line(path)]
        found: set[str] = set()
        if on_a_line:
            kinds = self._batch_kinds([f"{ref}:{path}" for path in on_a_line])
            answered = zip(on_a_line, kinds, strict=True)
            found.update(path for path, kind in answered if _is_present(kind))
        found.update(path for path in alone if _is_present(self._kind_of_one(f"{ref}:{path}")))
        return frozenset(found)

    def commit_present(self, ref: str) -> bool:
        """Return whether ``ref`` names a commit; a tree, a blob or an unknown name is not."""
        return self._batch_kinds([f"{ref}^{{commit}}"])[0] == "commit"

    def _batch_kinds(self, names: list[str]) -> list[str | None]:
        """The kind git reports for each name, in the order given, ``None`` for no object.

        Line-delimited, so it needs no particular version of git. Answers are read by
        position and never by the name git echoes back: the caller passes only names that
        travel on a line (:func:`_travels_on_a_line`), so each answer is one line.
        """
        result = self._run(
            ["cat-file", "--batch-check"],
            input_text="".join(f"{name}\n" for name in names),
            optional_locks=False,
        )
        answers = result.stdout.split("\n")
        if answers.pop() != "" or len(answers) != len(names):
            raise ValueError(
                f"malformed batch check: {len(answers)} answers for {len(names)} names"
            )
        return [_kind_in(answer) for answer in answers]

    def _kind_of_one(self, name: str) -> str | None:
        """The kind git reports for one ``<ref>:<path>``, or ``None`` when it names nothing."""
        result = self._run(
            [*_EXACT_UNICODE, "cat-file", "-t", name], check=False, optional_locks=False
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def read_file_at(self, ref: str, path: str, *, exact_unicode: bool = False) -> str | None:
        """Return file contents at ``ref:path``, or ``None`` when absent.

        ``exact_unicode`` asks git for the path as written, never folded to the form the
        filesystem spells it in (git on macOS folds a name given as an argument).

        One subprocess, not two. ``git show`` already fails on a missing path,
        so probing with ``cat-file -e`` first doubled the process count of the
        hottest read in the notes layer -- anchor resolution calls this once per
        anchor, and process spawn dominates that path's wall-clock.

        Collapsing any non-zero exit to ``None`` matches the previous behaviour
        exactly: the probe ran with ``check=False``, so a bad ref or a broken
        repository already produced ``None`` here rather than raising.
        """
        prefix = _EXACT_UNICODE if exact_unicode else ()
        result = self._run([*prefix, "show", f"{ref}:{path}"], check=False, optional_locks=False)
        return result.stdout if result.returncode == 0 else None

    def diff_between(
        self,
        base: str,
        head: str,
        path: str,
        *,
        triple_dot: bool = False,
    ) -> str:
        """Return unified diff for ``path`` between ``base`` and ``head`` (read-only)."""
        sep = "..." if triple_dot else ".."
        result = self._run(
            ["diff", f"{base}{sep}{head}", "--", path],
            check=False,
            optional_locks=False,
        )
        return result.stdout

    def path_commit_shas(self, path: str, limit: int = 2) -> list[str]:
        """Return up to ``limit`` newest commit SHAs that touched ``path``."""
        if limit < 1:
            return []
        result = self._run(
            ["log", f"-{limit}", "--format=%H", "--", path],
            check=False,
            optional_locks=False,
        )
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def merge_parents(self, commit: str) -> tuple[str, str] | None:
        """Return ``(first_parent, second_parent)`` for a merge commit, else ``None``."""
        result = self._run(
            ["rev-list", "--parents", "-n", "1", commit],
            check=False,
            optional_locks=False,
        )
        parts = result.stdout.strip().split()
        if len(parts) >= 3:
            return parts[1], parts[2]
        return None

    def find_merge_commit_for_branch(self, branch_name: str) -> str | None:
        """Best-effort: newest merge commit whose message mentions ``branch_name``."""
        needle = f"Merge branch '{branch_name}'"
        result = self._run(
            [
                "log",
                "--merges",
                f"--grep={needle}",
                "-1",
                "--format=%H",
            ],
            check=False,
            optional_locks=False,
        )
        sha = result.stdout.strip()
        return sha or None

    def list_compile_merge_commits(
        self,
        topic: str,
        *,
        limit: int = 20,
    ) -> list[tuple[str, str]]:
        """Return ``(branch_name, merge_sha)`` pairs from ``--no-ff`` compile promotes."""
        prefix = f"compile/{topic.strip().strip('/')}/"
        needle = f"Merge branch '{prefix}"
        result = self._run(
            ["log", f"-{limit}", "--merges", "--format=%H %s"],
            check=False,
            optional_locks=False,
        )
        rows: list[tuple[str, str]] = []
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            merge_sha, _, subject = line.partition(" ")
            if needle not in subject:
                continue
            start = subject.find("'") + 1
            end = subject.find("'", start)
            if start <= 0 or end <= start:
                continue
            branch = subject[start:end]
            if branch.startswith(prefix):
                rows.append((branch, merge_sha))
        return rows

    def _exists_at_ref(self, ref: str, path: str) -> bool:
        """Return whether ``path`` exists as a blob at ``ref``."""
        result = self._run(["cat-file", "-e", f"{ref}:{path}"], check=False)
        return result.returncode == 0


def _records(output: str) -> list[str]:
    """Split ``git log`` output into records; git's newline after each one is dropped."""
    records = [record.lstrip("\n") for record in output.split(_RECORD_SEPARATOR)]
    return [record for record in records if record]


def _parse_row(record: str) -> CommitRow:
    fields = record.split(_FIELD_SEPARATOR)
    if len(fields) != _ROW_FIELD_COUNT:
        raise ValueError(f"malformed history record: {record[:80]!r}")
    sha, parents, trailers = fields
    return CommitRow(sha, tuple(parents.split()), trailers)


def _parse_entry(meta: str, path: str) -> IncomingEntry:
    """Read ``:<old mode> <new mode> <old sha> <new sha> <status>`` for ``path``."""
    modes = meta.removeprefix(":").split()[:_RAW_MODE_FIELDS]
    if not meta.startswith(":") or len(modes) != _RAW_MODE_FIELDS or not path:
        raise ValueError(f"malformed raw diff entry: {meta!r} {path!r}")
    return IncomingEntry(path, _landing(modes[1]))


def _landing(mode: str) -> Landing:
    """What an entry of ``mode`` leaves at its path."""
    if mode == _NULL_MODE:
        return "nothing"
    return "link" if mode in _LINK_MODES else "file"


def _is_unmerged(meta: str) -> bool:
    return meta.split()[-1:] == [_UNMERGED_STATUS]


def _kind_in(answer: str) -> str | None:
    """The kind in one ``--batch-check`` answer line, or ``None`` when it names no object."""
    if answer.endswith(_BATCH_ABSENT_SUFFIXES):
        return None
    fields = answer.split(" ")
    return fields[1] if len(fields) == _BATCH_ANSWER_FIELDS else None


def _is_present(kind: str | None) -> bool:
    return kind in _PRESENT_KINDS
