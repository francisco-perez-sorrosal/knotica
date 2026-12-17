"""Read-only history queries over the vault repository, as a mixin for ``VaultVcs``.

Everything here reads git history, a blob or a tree at a ref or the index, and never mutates
the repository -- a different reason to change from the write surface in
``core.vcs``. ``VaultVcs`` inherits the mixin, so callers see one class.
"""

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from knotica.core.operation_classes import read_trailer_block
from knotica.core.principal import Principal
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
#: One record per commit that adds a path: the id, the committer's date as ``YYYY-MM-DD``
#: and the trailer paragraph, each ended by ``%x1f``, then the names ``--name-only`` lists.
_ADDED_FORMAT = "%x1e%H%x1f%cs%x1f%(trailers:only,unfold)%x1f"
_ADDED_FIELD_COUNT = 4
#: One record per commit for the history read: the id, the committer's date as seconds since
#: the epoch (one instant whatever zone the commit was made in), the parents and the trailer
#: paragraph, each ended by ``%x1f``, then the names ``--name-only`` lists.
_HISTORY_FORMAT = "%x1e%H%x1f%ct%x1f%P%x1f%(trailers:only,unfold)%x1f"
_HISTORY_FIELD_COUNT = 5
_PATH_SEPARATOR = b"/"
#: ``rev-parse --verify --quiet`` answers 1 for a ref that does not resolve (no upstream
#: configured); any other failure is git unable to answer.
_UPSTREAM_NOT_RESOLVED = 1

#: ``git cat-file --batch`` answers a found object ``<id> <type> <size>`` (size in bytes) then
#: the content and a line feed, and a missing one ``<request> missing``.
_BATCH_FOUND_HEADER = re.compile(rb"[0-9a-f]{40,64} (?:blob|tree|commit|tag) [0-9]+\n")
_BATCH_HEADER_FIELDS = 3
_BATCH_MISSING = b"missing"
_LINE_BREAK = b"\n"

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
#: The kinds of entry a path may hold and count as a page's place: a file or a link (a
#: blob, whatever it points to) or a folder (a tree). A submodule is a ``commit``, and
#: holds no page.
_PRESENT_KINDS = frozenset({"blob", "tree"})
#: On macOS git folds the Unicode form of a name given as an argument, so a name asked
#: about is asked about as it is written, never as the filesystem would spell it.
_EXACT_UNICODE = ("-c", "core.precomposeunicode=false")
#: Without ``-z`` git quotes a listed name holding a control character, a quote or a
#: backslash, and with this setting every byte outside ASCII as well. So the listing is
#: ASCII whatever the user's configuration, and no name holds a raw carriage return,
#: which a read of git's output as text would turn into a line feed. (``-z`` keeps names
#: raw, and that is how a name holding a carriage return would come back altered.)
_QUOTED_NAMES = ("-c", "core.quotepath=true")
#: ``git ls-tree`` gives ``<mode> <kind> <object>``, a tab, then the name.
_LISTING_FIELDS = 3
_QUOTE = '"'
_OCTAL_DIGITS = 3
#: git's C-style escapes in a quoted name: three octal digits for one byte, or a letter.
#: A backslash at the very end is matched too, so it is refused rather than kept.
_C_ESCAPE = re.compile(rb"\\([0-7]{3}|.|\Z)", re.DOTALL)
#: The file inside git's directory where a repository keeps ignore rules no commit carries.
_EXCLUDE_NAME = "info/exclude"
#: ``check-ignore`` refuses the literal-pathspec mode ``VaultVcs._run`` sets for every command;
#: this switches it off for that one, which reads its argument as a name to test, not a pattern.
_ALLOW_PATHSPEC_MAGIC = "--no-literal-pathspecs"
#: ``git check-ignore --quiet`` exits 0 for an ignored path, 1 for one that is not, and
#: 128 for anything it could not decide.
_IGNORED = 0
_CHECK_IGNORE_ANSWERS = frozenset({_IGNORED, 1})
_C_LETTERS = {
    b"a": b"\a",
    b"b": b"\b",
    b"t": b"\t",
    b"n": b"\n",
    b"v": b"\v",
    b"f": b"\f",
    b"r": b"\r",
    b'"': b'"',
    b"\\": b"\\",
}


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


@dataclass(frozen=True)
class AddedRecord:
    """One path as first stored: the commit that added it, that commit's date and its principal.

    ``principal`` is ``None`` for a commit whose trailer block is not complete and valid:
    the commit is unknown, and nothing reads it as anyone.
    """

    path: str
    commit: str
    date: str
    principal: Principal | None


@dataclass(frozen=True)
class HistoryRow:
    """One commit of the history read: when, who declared it, its parents and every path it changed.

    ``paths`` holds each full path the commit's change touches, as the bytes git stored (never
    decoded, so a name that is not UTF-8 reads like any other). The change of a merge is taken
    against its first parent; ``parents`` lists them all, the first one first.
    """

    sha: str
    committed_at: int
    parents: tuple[str, ...]
    trailers: str
    paths: frozenset[bytes]


@dataclass(frozen=True)
class ActivityRow:
    """One commit of the activity read: when, who declared it and which top-level names it touched.

    ``touched`` holds the first path segment of every path the commit's change touches, as the
    bytes git stored (never decoded, so a name that is not UTF-8 reads like any other). The
    change of a merge is taken against its first parent.
    """

    sha: str
    committed_at: int
    trailers: str
    touched: frozenset[bytes]


class VaultHistoryQueries:
    """Read-only history queries; the host class supplies ``_run``."""

    if TYPE_CHECKING:
        # The members the mixin depends on, declared for the type checker
        # only: the real ones live on the host (``VaultVcs``).
        _root: Path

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

    def activity_rows(self, ref: str) -> list[ActivityRow]:
        """Return every commit reachable from ``ref`` with the top-level names it touched.

        The history read (:meth:`history_rows`), each row cut to the first segment of its paths.
        """
        return [
            ActivityRow(row.sha, row.committed_at, row.trailers, _first_segments(row.paths))
            for row in self.history_rows(ref)
        ]

    def history_rows(self, ref: str) -> list[HistoryRow]:
        """Return every commit reachable from ``ref``, no parent before its children, in two git calls at most.

        One ``git log --topo-order`` lists the commits with the names each changes (a merge lists
        none); a second call, made only when the history holds a merge, takes the change of every
        merge against its first parent. A merged branch's own commits are rows too. Names are read
        with ``--no-renames``, so both sides of a rename count, and quoted by git (ASCII output),
        then unquoted to bytes. Raises ``GitError`` when ``ref`` cannot be read and ``ValueError``
        when git's output does not split into records.
        """
        result = self._run(
            [
                *_QUOTED_NAMES,
                "-c",
                "trailer.separators=:",
                "log",
                "--topo-order",
                "--no-renames",
                "--name-only",
                f"--format={_HISTORY_FORMAT}",
                ref,
                "--",
            ],
            optional_locks=False,
        )
        rows = [_parse_history(record) for record in _records(result.stdout)]
        first_parents = {row.sha: row.parents[0] for row in rows if len(row.parents) > 1}
        if not first_parents:
            return rows
        merge_changes = self._first_parent_changes(first_parents)
        return [
            replace(row, paths=merge_changes.get(row.sha, frozenset()))
            if row.sha in first_parents
            else row
            for row in rows
        ]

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

    def _first_parent_changes(self, first_parents: dict[str, str]) -> dict[str, frozenset[bytes]]:
        """Read, in one ``git diff-tree``, what each merge changed against its first parent.

        ``diff-tree --stdin`` echoes a line that is not an id as it is, so a marker line before
        each pair names whose names follow: a path can never be told from an id by its look,
        and a merge that changed nothing prints nothing of its own.
        """
        requests = "".join(
            f"{_RECORD_SEPARATOR}{merge}\n{merge} {parent}\n"
            for merge, parent in first_parents.items()
        )
        result = self._run(
            [
                *_QUOTED_NAMES,
                "diff-tree",
                "--stdin",
                "--no-commit-id",
                "-r",
                "--name-only",
                "--no-renames",
            ],
            input_text=requests,
            optional_locks=False,
        )
        changes: dict[str, frozenset[bytes]] = {}
        for record in _records(result.stdout):
            merge, _, listing = record.partition("\n")
            if merge not in first_parents:
                raise ValueError(f"malformed merge change: {record[:80]!r}")
            changes[merge] = _paths(listing)
        return changes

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

    def entry_names_under(self, ref: str, folder: str) -> frozenset[str]:
        """Return the names, relative to ``folder``, of each file, link and folder below it.

        One ``git ls-tree`` process lists the tree of ``folder`` at ``ref`` in full. A link
        is an entry of its own, never followed, so nothing below a linked folder is listed;
        a submodule is left out. Each name is the one the tree holds, letter case and
        Unicode form included, and a name holding a line break arrives whole. Raises
        ``GitError`` when git cannot make the listing (``folder`` is not a tree at ``ref``,
        ``ref`` names no commit, an object below is missing) and ``ValueError`` when the
        listing does not split into entries or a name is not UTF-8.
        """
        result = self._run(
            [*_EXACT_UNICODE, *_QUOTED_NAMES, "ls-tree", "-r", "-t", f"{ref}:{folder}"],
            optional_locks=False,
        )
        records = result.stdout.split("\n")
        if records.pop() != "":
            raise ValueError(f"malformed tree listing: {result.stdout[-80:]!r}")
        entries = (_parse_listed(record) for record in records)
        return frozenset(name for kind, name in entries if kind in _PRESENT_KINDS)

    def first_parent_line(self, ref: str) -> list[str]:
        """Return the commits on the first-parent line that ends at ``ref``, newest first.

        This answers which commits a branch has stood at. A commit is on the line when
        ``ref`` reaches it by following the first parent of each commit and no other: on
        the default branch that is the commits made there and the merges that brought a
        branch in, never the branch's own commits. It does not say who wrote anything (see
        :meth:`records_added`). Each id is the full one. ``ref`` is resolved to one commit
        before it is used, so a range, an exclusion, an option or anything else that is not
        one commit raises ``GitError``, as does a name git cannot read.
        """
        commit = self._resolve_commit(ref)
        result = self._run(["rev-list", "--first-parent", commit, "--"], optional_locks=False)
        return result.stdout.split()

    def records_added(self, ref: str, folder: str) -> list[AddedRecord]:
        """Return each path under ``folder`` as first stored by an ancestor of ``ref``.

        This answers who wrote a record and when, wherever the commit that did sits among the
        ancestors of ``ref`` (the commit itself included), side branches too: a record an
        agent added on a branch that a person's merge brought in reads as the agent's, on
        the branch commit's date. A path is stored by the commit whose own change adds it.
        A merge is not the adder of what a parent already added; it is the adder of a path
        neither parent held. A path added on both sides of a merge, or removed and added
        again, reads the earlier commit (git's date order, parents before children); a rename
        adds the new path. The principal is the one the adding commit's own trailer block
        declares, ``None`` for a commit with no complete block (the commit is unknown).
        Oldest first. Nothing is changed: ``ref`` is resolved to one commit as
        :meth:`first_parent_line` does, and ``folder`` is a path, never a pattern. Raises
        ``GitError`` as that method does and ``ValueError`` when git's output does not split
        into records.
        """
        commit = self._resolve_commit(ref)
        result = self._run(
            [
                *_EXACT_UNICODE,
                *_QUOTED_NAMES,
                "-c",
                "trailer.separators=:",
                "log",
                # With a path limit git follows only the parent a merge matches, and would
                # leave out an add on the other side of it.
                "--full-history",
                "--date-order",
                "--cc",
                "--diff-filter=A",
                "--no-renames",
                "--name-only",
                f"--format={_ADDED_FORMAT}",
                commit,
                "--",
                folder,
            ],
            optional_locks=False,
        )
        first_stored: dict[str, AddedRecord] = {}
        for record in reversed(_records(result.stdout)):
            for added in _parse_added(record):
                first_stored.setdefault(added.path, added)
        return list(first_stored.values())

    def local_exclude_path(self) -> Path:
        """Return the file where git reads this repository's own ignore rules, as an absolute path.

        Git is asked (``rev-parse --git-path``), so the answer is right where the vault's
        ``.git`` is a file naming the real directory, as in a linked worktree, where it is the
        main repository's file and so every worktree's. The file need not exist, nor its folder.
        The path is git's answer for a fixed name; nothing a caller wrote reaches the command.
        """
        result = self._run(["rev-parse", "--git-path", _EXCLUDE_NAME], optional_locks=False)
        return self._root / result.stdout.removesuffix("\n")

    def is_ignored(self, path: str) -> bool:
        """Return whether git ignores ``path``, a vault-relative path that need not exist.

        By every rule git reads: the ``.gitignore`` files, the repository's exclude file and the
        user's own. A path that is tracked reads as not ignored. Raises ``GitError`` when git
        cannot answer (a path outside the repository, no repository), which is no answer of
        "not ignored".
        """
        command = [_ALLOW_PATHSPEC_MAGIC, "check-ignore", "--quiet", "--", path]
        result = self._run(command, check=False, optional_locks=False)
        if result.returncode not in _CHECK_IGNORE_ANSWERS:
            # Imported here: ``core.vcs`` declares the error and imports this module.
            from knotica.core.vcs import GitError

            raise GitError(
                f"git check-ignore failed (exit {result.returncode}): {result.stderr.strip()}",
                command=command,
                output=result.stderr,
            )
        return result.returncode == _IGNORED

    def upstream_sha(self, branch: str) -> str | None:
        """The commit ``branch``'s upstream is at, or ``None`` when it tracks no upstream.

        Read-only. Raises ``GitError`` when git cannot answer for any other reason.
        """
        answer = self._run(
            ["rev-parse", "--verify", "--quiet", f"{branch}@{{upstream}}"],
            check=False,
            optional_locks=False,
        )
        if answer.returncode == 0 and answer.stdout.strip():
            return answer.stdout.strip()
        if answer.returncode == _UPSTREAM_NOT_RESOLVED:
            return None
        # Imported here: ``core.vcs`` declares the error and imports this module.
        from knotica.core.vcs import GitError

        raise GitError(f"git could not resolve {branch}'s upstream: {answer.stderr.strip()}")

    def commits_beyond(self, branch: str, base: str) -> list[str]:
        """The ids of the commits ``branch`` holds that ``base`` (a commit id) lacks (read-only)."""
        result = self._run(["rev-list", branch, f"^{base}", "--"], optional_locks=False)
        return result.stdout.split()

    def commit_present(self, ref: str) -> bool:
        """Return whether ``ref`` names a commit git can read; any failure answers false.

        A tree, a blob, an unknown name and a damaged commit object are none.
        """
        result = self._run(
            ["cat-file", "-e", f"{ref}^{{commit}}"], check=False, optional_locks=False
        )
        return result.returncode == 0

    def read_file_at(self, ref: str, path: str, *, exact_unicode: bool = False) -> str | None:
        """Return the file at ``ref:path`` as text, or ``None`` when it is not a file there.

        ``exact_unicode`` asks git for the path as written, never folded to the form the
        filesystem spells it in (git on macOS folds a name given as an argument).

        The blob is read with ``cat-file blob``, not ``show``. ``show`` takes revisions and
        ranges, so ``topic/page.md..HEAD`` or ``topic/..`` was read as a range and answered
        a whole commit's patch, the text of every file it touched; and a folder was
        answered as a listing. ``cat-file blob`` takes everything after the first colon as
        a path in the tree, so a name that is not a file there fails.

        One subprocess, not two: the read itself fails on a missing path, so no probe runs
        first -- anchor resolution calls this once per anchor, and process spawn dominates
        that path's wall-clock. Any non-zero exit (a bad ref, a broken repository, a path
        that is not a blob) answers ``None``, as the earlier probe-less read always did.
        """
        prefix = _EXACT_UNICODE if exact_unicode else ()
        result = self._run(
            [*prefix, "cat-file", "blob", f"{ref}:{path}"], check=False, optional_locks=False
        )
        return result.stdout if result.returncode == 0 else None

    def read_blobs_at(self, requests: "Sequence[tuple[str, str]]") -> list[str | None]:
        """Return the file at each ``(ref, path)``, in request order, from one ``git cat-file --batch``.

        An answer is ``None`` where the ref or the path does not exist, and a file reads as
        :meth:`read_file_at` reads it: UTF-8 text with line endings normalised to line feeds.
        No request starts no process. Raises ``ValueError`` for a request holding a line
        break (the batch takes one request a line), output that does not parse, and any
        answer that is not UTF-8 text -- a folder's listing or a binary blob -- which fails
        the whole batch (``_run`` decodes strictly), and ``GitError`` when git fails.
        """
        if not requests:
            return []
        names = [f"{ref}:{path}" for ref, path in requests]
        if any("\n" in name for name in names):
            raise ValueError("a blob request cannot hold a line break")
        result = self._run(
            [*_EXACT_UNICODE, "cat-file", "--batch"],
            input_text="".join(f"{name}\n" for name in names),
            optional_locks=False,
        )
        return _batch_answers(
            result.stdout.encode("utf-8"), [name.encode("utf-8") for name in names]
        )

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

    def _resolve_commit(self, ref: str) -> str:
        """The id git gives ``ref``, once it is known to name one commit (or a tag of one).

        The caller's name goes to ``rev-parse`` alone, after ``--end-of-options``, and only
        git's own answer is used afterwards. ``rev-parse`` answers ``^<id>`` for an
        exclusion, which ``cat-file`` refuses as a name, as it does an id that is a tree.
        """
        named = self._run(
            ["rev-parse", "--verify", "--end-of-options", ref], optional_locks=False
        ).stdout.strip()
        self._run(["cat-file", "-e", f"{named}^{{commit}}"], optional_locks=False)
        return named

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


def _parse_added(record: str) -> list[AddedRecord]:
    """Read one commit's record of ``_ADDED_FORMAT`` and the names it adds."""
    fields = record.split(_FIELD_SEPARATOR)
    if len(fields) != _ADDED_FIELD_COUNT:
        raise ValueError(f"malformed history record: {record[:80]!r}")
    sha, date, trailers, listing = fields
    recorded = read_trailer_block(trailers)
    principal = None if recorded is None else recorded.principal
    return [
        AddedRecord(_unquoted(name), sha, date, principal) for name in listing.split("\n") if name
    ]


def _batch_answers(output: bytes, names: list[bytes]) -> list[str | None]:
    """Read the answers of ``cat-file --batch`` to ``names``: a file's text, ``None`` for the rest."""
    answers: list[str | None] = []
    position = 0
    for index, name in enumerate(names):
        line_end = output.find(_LINE_BREAK, position)
        header = output[position:line_end]
        position = line_end + 1
        if line_end < 0:
            raise ValueError(f"malformed batch answer: {output[:80]!r}")
        if header == name + b" " + _BATCH_MISSING:
            answers.append(None)
            continue
        fields = header.split(b" ")
        if len(fields) != _BATCH_HEADER_FIELDS or not fields[2].isdigit():
            raise ValueError(f"malformed batch header: {header[:80]!r}")
        following = names[index + 1] if index + 1 < len(names) else None
        end = _content_end(output, position, int(fields[2]), following)
        answers.append(output[position:end].decode("utf-8") if fields[1] == b"blob" else None)
        position = end + 1
    return answers


def _content_end(output: bytes, start: int, size: int, following: bytes | None) -> int:
    """Where the content that begins at ``start`` ends: the index of the line feed git adds.

    ``size`` counts the bytes git read, but the text ``_run`` returns has every carriage return
    turned into a line feed, so the content may be shorter. The end is the last line feed, no
    later than ``start + size``, that the next answer's header follows (or that ends the output).
    """
    if following is None:
        end = len(output) - 1
        if end >= start and output[end:] == _LINE_BREAK:
            return end
        raise ValueError(f"malformed batch answer: {output[start : start + 80]!r}")
    for end in range(min(start + size, len(output) - 1), start - 1, -1):
        at = end + 1
        if output[end:at] == _LINE_BREAK and (
            output.startswith(following + b" " + _BATCH_MISSING + _LINE_BREAK, at)
            or _BATCH_FOUND_HEADER.match(output, at)
        ):
            return end
    raise ValueError(f"malformed batch answer: {output[start : start + 80]!r}")


def _parse_history(record: str) -> HistoryRow:
    """Read one commit's record of ``_HISTORY_FORMAT`` and the names it changes."""
    fields = record.split(_FIELD_SEPARATOR)
    if len(fields) != _HISTORY_FIELD_COUNT:
        raise ValueError(f"malformed history record: {record[:80]!r}")
    sha, committed_at, parents, trailers, listing = fields
    return HistoryRow(sha, int(committed_at), tuple(parents.split()), trailers, _paths(listing))


def _paths(listing: str) -> frozenset[bytes]:
    """The full path of each name in a quoted listing, one name to a line, as git stored it."""
    return frozenset(_unquoted_bytes(name) for name in listing.split("\n") if name)


def _first_segments(paths: frozenset[bytes]) -> frozenset[bytes]:
    return frozenset(path.split(_PATH_SEPARATOR, 1)[0] for path in paths)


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


def _parse_listed(record: str) -> tuple[str, str]:
    """Read one ``git ls-tree`` record as its entry's kind and its name as committed."""
    meta, tab, name = record.partition("\t")
    fields = meta.split(" ")
    if not tab or not name or len(fields) != _LISTING_FIELDS:
        raise ValueError(f"malformed tree listing entry: {record[:80]!r}")
    return fields[1], _unquoted(name)


def _unquoted(name: str) -> str:
    """A listed name with git's quoting undone, its bytes read as UTF-8 (strictly)."""
    return _unquoted_bytes(name).decode("utf-8")


def _unquoted_bytes(name: str) -> bytes:
    """A listed name with git's quoting undone, as the bytes git stored."""
    if not name.startswith(_QUOTE):
        return name.encode("utf-8")
    body = name.removeprefix(_QUOTE)
    if not body.endswith(_QUOTE):
        raise ValueError(f"malformed quoted name: {name[:80]!r}")
    return _C_ESCAPE.sub(_unescaped, body[:-1].encode("utf-8"))


def _unescaped(match: "re.Match[bytes]") -> bytes:
    escape = match.group(1)
    if len(escape) == _OCTAL_DIGITS:
        return bytes([int(escape, 8)])
    if escape in _C_LETTERS:
        return _C_LETTERS[escape]
    raise ValueError(f"malformed escape in a quoted name: {escape!r}")
