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
#: ``git cat-file --batch-check`` answers one line per input line, in order; an object that
#: does not exist is echoed back with this suffix, and any other answer is ``<oid> <type> <size>``.
_BATCH_ABSENT_SUFFIXES = (" missing", " ambiguous")


def _as_read_in_text_mode(text: str) -> str:
    """``text`` as ``subprocess`` text mode returns it: every carriage return a newline."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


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
        """Return the ``paths`` that name an object at ``ref``, from one git process.

        Each path means what :meth:`file_exists_at` means by it, so a tree counts as
        present. An empty list starts no process. A path holding a newline cannot be
        asked about on git's line-based input and is refused with ``ValueError``.
        """
        if not paths:
            return frozenset()
        if any("\n" in path for path in paths):
            raise ValueError("a path with a newline cannot be looked up")
        answers = self._batch_check([f"{ref}:{path}" for path in paths])
        return frozenset(path for path, found in zip(paths, answers, strict=True) if found)

    def commit_present(self, ref: str) -> bool:
        """Return whether ``ref`` names a commit; a tree, a blob or an unknown name is not."""
        return self._batch_check([f"{ref}^{{commit}}"])[0]

    def _batch_check(self, names: list[str]) -> list[bool]:
        """Ask git whether each name resolves to an object, in the order given.

        Names go in NUL-delimited: on a line-delimited input git drops a trailing
        carriage return from a name. Answers come back one line per name, but the
        decoded output cannot be cut into lines: text mode turns a carriage return
        into a newline, and any other line break is the name's own. So each answer
        is read at the position the previous one ended, a missing name by the echo
        git prints for it.
        """
        result = self._run(
            ["cat-file", "--batch-check", "-z"],
            input_text="".join(f"{name}\0" for name in names),
            optional_locks=False,
        )
        output, position, found = result.stdout, 0, []
        for name in names:
            echo = _as_read_in_text_mode(name)
            echoed = [f"{echo}{suffix}\n" for suffix in _BATCH_ABSENT_SUFFIXES]
            line = next((line for line in echoed if output.startswith(line, position)), None)
            if line is None:  # an object: ``<oid> <type> <size>``, no name in it
                end = output.find("\n", position) + 1
                line = output[position:end]
            if not line:
                raise ValueError(f"malformed batch check: no answer for {name!r}")
            found.append(line not in echoed)
            position += len(line)
        if position != len(output):
            raise ValueError(f"malformed batch check: more answers than {len(names)} names")
        return found

    def read_file_at(self, ref: str, path: str) -> str | None:
        """Return file contents at ``ref:path``, or ``None`` when absent.

        One subprocess, not two. ``git show`` already fails on a missing path,
        so probing with ``cat-file -e`` first doubled the process count of the
        hottest read in the notes layer -- anchor resolution calls this once per
        anchor, and process spawn dominates that path's wall-clock.

        Collapsing any non-zero exit to ``None`` matches the previous behaviour
        exactly: the probe ran with ``check=False``, so a bad ref or a broken
        repository already produced ``None`` here rather than raising.
        """
        result = self._run(["show", f"{ref}:{path}"], check=False, optional_locks=False)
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
