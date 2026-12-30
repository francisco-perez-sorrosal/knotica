"""The vault's one-writer seam -- ``VaultTransaction``, the single mutation path.

Every mutating operation (MCP tool, CLI command, future headless loop) reaches
the vault through exactly one code path: an operation in ``core.operations``
opens a :class:`VaultTransaction`, declares its file writes, and exits. The
transaction choreographs lock, scrub, atomic writes, the operation-log append,
and exactly one path-scoped git commit. Because there is only one writer, the
audit invariant "one git commit per effective mutating operation" holds for
every surface at once -- adapters never write the vault directly.

Invariants (each is load-bearing; the module structure makes them evident):

* **Lock brackets the transaction, and only fs+git happen inside it.** The
  exclusive vault flock is acquired at ``__enter__`` and released at
  ``__exit__`` -- always, on every path. Callers must finish all fetching,
  network, and LLM work *before* entering; the transaction offers no hook
  through which slow work could run under the lock, so a concurrent session
  never starves waiting on someone else's download.
* **No write is made below the vault's writer floor.** Right after the lock is
  held, and before anything is healed or written, the vault's format record is
  read (:func:`~knotica.core.writer_floor.admit`); a build below the floor, or
  that cannot read the record, is refused ``WRITER_FLOOR`` and the lock is
  released. :func:`vault_mutation_span`'s outermost entry makes the same
  admission, so every commit and every ref move (a merge, a branch made, renamed,
  deleted or fetched in) is admitted, at a transaction's entry or the span's
  outermost entry. ``vault_span_lock`` is taken directly only by gap-fill
  (``gapfill/gap_review.py``, ``gapfill/drain.py``), whose every write inside is a
  transaction, admitted at its own ``__enter__``;
  ``tests/test_writer_floor_census.py`` fails on a call that commits or moves a
  ref outside both entries. The same read is also made once before the lock is asked for:
  the lock file is created by the first acquisition, and a write the floor (or the
  switch below) already forbids must leave nothing behind. The read under the lock is
  the one that decides: a floor raised, or a record spoiled, between the two is met there.
* **The floor rises in the commit of the first write of a newer build.** When that read says the
  floor is to be raised (no record, or a build above it), the act's one commit also holds
  ``.knotica/format.json`` at the build's level, keeping every field the record held; the
  record is in neither ``touched_paths`` nor the log entry's pages, and an act that changes
  nothing raises nothing. Only a transaction on the canonical vault itself raises it (not a
  ``work_dir``, not a ``clone``), and a merge never does.
* **No unattended write is made for a topic that does not read ``on``.** Right after
  the floor, at both reads, a transaction on the canonical vault (not a
  ``work_dir``, not a ``clone``) whose principal acts on the surface ``loop`` and whose
  topic slot names a topic is refused ``ACCESS_DENIED`` unless the topic's switch,
  read at the default branch's tip, says ``on``; a span that carries
  :class:`~knotica.core.autonomy.Acting` makes the same refusal at its outermost
  entry, so a merge is held to it too, and a pass in flight when a person switches its
  topic off commits nothing after the switch. An attended principal is not held to it.
* **A merge in progress is a person's when the caller says so.** Both entries clear a merge
  they find under the lock, as a crash's remnant; given ``refuse_a_merge``, they refuse one
  instead (``GIT_ERROR``, the lock released), at both reads and before the floor, and the heal
  aborts none. Nested in a live span the option changes nothing: its own merge may be in flight.
* **A verdict's record a dead writer left staged stops no merge.** Both entries put it back as
  ``HEAD`` holds it (:mod:`knotica.core.leftover_verdicts`); any other staged path is left alone.
* **Writes are buffered, then applied at exit.** :meth:`VaultTransaction.write` only records
  intent (scrubbing the content as it does). Nothing touches the filesystem until the block
  exits cleanly, which keeps the window between the first byte written and the commit small.
* **The touched-paths list is the single source for both commit and rollback.** ``_finalize``
  appends each path to one list *as it is physically written*; the commit stages exactly that
  list, and a failure rolls back exactly that list: their scopes cannot diverge.
* **Foreign content is invisible.** Staging and rollback are path-scoped via
  :class:`~knotica.core.vcs.VaultVcs` (which has no add-all and no
  ``reset --hard`` at all), so a concurrent edit to any file the transaction
  did not write -- an open Obsidian note, a manual ``git add`` -- is neither
  swept into the knotica commit nor destroyed by a knotica rollback.
* **Idempotency by result-state.** A declared write whose scrubbed content is
  byte-identical to the file already in the vault is not a change. When no
  declared write changes anything, the transaction exits with
  ``changed=False``, writes no log entry, and makes **zero** commits -- so
  retrying an operation after a transport failure never dirties the audit log.
  A declared log re-render (:meth:`VaultTransaction.rewrite_log`) is itself an
  effective mutation, so it makes the transaction effective on its own.
* **A title can never forge a wikilink.** The ``title`` slot is free, caller-supplied prose, and
  it lands in the commit subject and in the vault-root ``log.md``, whose folder family is
  *scored*: a ``[[page]]`` surviving there is indexed as a genuine inbound link and de-orphans
  the page the caller merely mentioned, dropping a ``PAGE_ORPHANED`` finding and moving the
  ``lint_violations`` leg of the eval scalar, silently and permanently under a ratcheting
  baseline. Neutralized in this one constructor, it holds for every operation there will be.
* **Redaction is always loud.** Content passes through :func:`~knotica.core.scrub.scrub` at
  declaration time; every redaction is reported on the result (with spans located in the
  caller's original text), even when the transaction turns out to be a no-op.
* **The lock always targets the canonical vault, even for a worktree-scoped
  transaction.** The optional ``work_dir`` argument redirects commit and
  rollback to a git worktree's own branch (a source-candidate ingest
  session), but the exclusive flock is still acquired against the canonical
  ``vault_root`` -- so a worktree write still serializes with every
  default-branch writer through the one lock, and never disturbs the
  default working tree or ref.

The transaction knows nothing about MCP, the CLI, or config resolution: it
takes an already-resolved vault root and an already-constructed store. Failure
mapping owned here: lock contention raises ``KnoticaError(LOCK_BUSY)`` and git
failures raise ``KnoticaError(GIT_ERROR)``; any other exception propagates
unchanged after the rollback has restored the transaction's own paths.
"""

import re
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import PurePath
from types import TracebackType
from typing import Literal, NoReturn

from knotica.core import autonomy, writer_floor
from knotica.core.autonomy import Acting
from knotica.core.best_effort import best_effort
from knotica.core.catalog.guard import refuse_a_span, refuse_unless_build
from knotica.core.capabilities import INSTRUMENT_OPERATIONS
from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning, secret_scrubbed_warning
from knotica.core.kept_whole import Unreadable, read_for_rewrite
from knotica.core.leftover_verdicts import leftover_verdicts
from knotica.core.lock import (
    DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    LockBusyError,
    span_is_active,
    vault_lock,
    vault_span_lock,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import format_commit_subject
from knotica.okf.log_fmt import prepend_operation_log
from knotica.core.scrub import RedactedSpan, scrub
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.writer_floor import FLOOR_PATH, FloorRecord, floor_document
from knotica.store import VaultStore

#: Vault-relative path of the operation log the transaction appends to.
LOG_PATH = "log.md"

#: Wikilink and embed syntax, as it may appear in a caller-supplied title.
_WIKILINK_RE = re.compile(r"!?\[\[(?P<target>[^\[\]]*)\]\]")

#: Wikilink brackets left over once every whole link has been flattened -- the
#: half of a link a caller's own truncation cut through. Removed rather than
#: kept: an unclosed ``[[`` is not inert, because ``okf.log_fmt``'s path scanner
#: is happy to close it against the ``([[<written path>]])`` group the log
#: renders after every title, reading a fabricated path out of the pair.
_RESIDUAL_WIKILINK_BRACKETS_RE = re.compile(r"!?\[\[|\]\]")

#: Stand-in for a title that was nothing but wikilink syntax. Flattening such a
#: title leaves an empty slot, which the frozen grammar refuses -- and refusing
#: the whole operation over the shape of its title would be a worse answer than
#: logging it under a placeholder.
_UNTITLED = "untitled"


def neutralize_wikilinks(title: str) -> str:
    """Flatten every ``[[target]]`` / ``![[embed]]`` in ``title`` to its display text.

    ``[[a|b]]`` becomes ``b`` (the alias is what a reader sees), ``[[a]]`` and
    ``![[a]]`` become ``a``. Any bracket left over -- the half of a link a
    caller's own length truncation cut through -- is then dropped, so the
    postcondition is total: a title carries no wikilink syntax at all. The
    result is prose: it still says what the caller said, but no link-extracting
    reader -- ``core.lint``'s vault link map, ``okf.log_fmt``'s path scanner,
    Obsidian -- can mistake any part of it for an edge in the wiki graph. See
    the module docstring for why that matters.

    A title that is blank to begin with is returned untouched, so the commit
    grammar still reports the empty slot rather than having it papered over.
    """
    if not title.strip():
        return title
    flattened = _WIKILINK_RE.sub(lambda match: match.group("target").rpartition("|")[2], title)
    flattened = _RESIDUAL_WIKILINK_BRACKETS_RE.sub("", flattened)
    return flattened if flattened.strip() else _UNTITLED


def log_with_entry(
    log: str, op: TransactionOperation, topic: str, title: str, pages: tuple[str, ...], on: date
) -> str:
    """``log`` with this operation's dated entry on top: the one entry form, which the catalog's
    first commit (made before any transaction can open on the folder) shares."""
    return prepend_operation_log(
        log, entry_date=f"{on:%Y-%m-%d}", op=op.subject_op, topic=topic, title=title, pages=pages
    )


@dataclass(frozen=True)
class MergeRefusal:
    """A caller's words for refusing a merge in progress: ``<doing> failed ... in <vault>.``"""

    doing: str
    vault: str


def _refuse_a_merge(vcs: VaultVcs, refusal: MergeRefusal | None) -> None:
    if refusal is not None and vcs.is_merge_in_progress():
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"{refusal.doing} failed because a merge is in progress in {refusal.vault}.",
            fix="Finish or abort the merge (a person's act), then run it again.",
        )


def _heal(vcs: VaultVcs, refusal: MergeRefusal | None) -> None:
    """Clear a crash's remnant under the lock; a caller that refuses a merge aborts none."""
    heal = vcs.heal_git_mutation_state if refusal is None else vcs.clear_stale_index_lock
    heal()
    # What git cannot tell or put back here, the write or the merge that meets it names.
    with best_effort(swallow=GitError):
        for path in leftover_verdicts(vcs):
            vcs.rollback_paths([path], "HEAD")


def _refuse_instrument_to_a_non_person(
    operation: TransactionOperation, principal: Principal
) -> None:
    """Refuse an instrument commit whose principal is not a person.

    The last line of the access decision, placed where every commit of vault
    history is made so a path that never asked the decision is still refused.
    """
    if operation not in INSTRUMENT_OPERATIONS or principal.kind == "human":
        return
    raise KnoticaError(
        ErrorCode.ACCESS_DENIED,
        f"{operation.trailer} is an instrument commit, which a principal of kind"
        f" {principal.kind} may not make.",
        fix=(
            "The instrument (a baseline set by hand, the golden set) is a person's act:"
            " ask the person who owns this vault to make the change."
        ),
    )


@dataclass(frozen=True)
class RedactedWrite:
    """All redactions applied to one declared write.

    Attributes:
        path: The vault-relative path the write was declared for.
        spans: The redacted spans, located in the caller's *original* content
            (see :class:`~knotica.core.scrub.RedactedSpan`).
    """

    path: str
    spans: tuple[RedactedSpan, ...]


@dataclass(frozen=True)
class TransactionResult:
    """The outcome of a completed transaction, for the operations layer to envelope.

    Attributes:
        changed: Whether the vault changed. ``False`` means the transaction
            was a no-op: identical content, no log entry, no commit.
        commit_sha: The vault ``HEAD`` after the transaction -- the new commit
            when ``changed`` is true, the pre-existing head when it is not
            (so a retried operation returns the sha of the state it matched).
        touched_paths: The declared paths whose bytes actually changed, in
            declaration order. Excludes the operation log, which is committed
            alongside every effective transaction; empty for a no-op.
        redactions: Every declared write whose content was redacted by the
            secret scrub -- reported even for no-op writes, so a redaction is
            never silent.
    """

    changed: bool
    commit_sha: str
    touched_paths: tuple[str, ...]
    redactions: tuple[RedactedWrite, ...]

    def warnings(self) -> tuple[KnoticaWarning, ...]:
        """Render the redactions as secret-scrub warnings, one per redacted write.

        Ready for the operations layer to attach to its success envelope via
        ``ok(..., warnings=result.warnings())``. Empty when nothing was
        redacted.
        """
        return tuple(
            secret_scrubbed_warning(_redaction_message(redaction)) for redaction in self.redactions
        )


def _redaction_message(redaction: RedactedWrite) -> str:
    """Name every redacted span of one write, without carrying the secret."""
    located = ", ".join(f"{span.pattern} (line {span.line})" for span in redaction.spans)
    return f"Content written to {redaction.path} had secrets redacted: {located}."


class VaultTransaction:
    """Context manager for one mutating vault operation -- the only writer.

    Usage::

        with VaultTransaction(store, vault_root, operation, topic, title, principal=who) as txn:
            txn.write("agentic-systems/react.md", page_content)
            txn.write("index.md", updated_index)
        result = txn.result   # changed / commit_sha / touched_paths / redactions

    The block body must declare writes and nothing else -- all slow work
    (fetching, LLM calls) happens *before* entering, because the vault lock is
    held for the whole block. An exception raised inside the block leaves the
    vault untouched (writes are buffered) and releases the lock.

    Args:
        store: The vault storage backend; the transaction's only write surface
            for file content (atomic temp+rename writes, path confinement).
        vault_root: The already-resolved vault root directory. The transaction
            has no config knowledge; callers resolve the vault first. Must be
            the same root ``store`` is confined to.
        operation: The ``TransactionOperation`` member for the log entry and
            commit subject: its ``subject_op`` names the subject and the log
            entry, and the member itself is recorded in the trailer block.
        topic: The topic slot of the log entry and commit subject.
        title: The human-readable title slot. Free caller prose, so wikilink
            syntax in it is flattened to display text before it reaches either
            the commit subject or the log (:func:`neutralize_wikilinks`);
            callers do not de-link it themselves.
        principal: Who acted; recorded with the member in the commit's trailer
            block.
        lock_timeout: Maximum seconds to wait for the vault lock before
            failing with the retryable lock-busy error.
        work_dir: When set, redirects commit and rollback to a git worktree
            checked out elsewhere on its own branch -- ``store`` must already
            be scoped to write into ``work_dir`` (the transaction does not
            re-root it). The flock is still acquired against ``vault_root``
            (the canonical vault), never ``work_dir``. ``None`` (the default)
            is the existing default-branch path: identical to omitting this
            argument entirely.
        clone: ``True`` when ``vault_root`` is a throwaway clone the loop works
            in, not the live vault. Its floor is the clone's own record, which
            is what ``vault_root`` names for any transaction without ``work_dir``.
        refuse_a_merge: When set, a merge in progress is refused in these words, not healed.

    Raises:
        KnoticaError: With code ``ACCESS_DENIED`` at construction, when an
            instrument operation is committed by a principal that is not a
            person -- whatever route reached the writer, before anything else.
        ValueError: At construction, when ``op``/``topic``/``title`` violate
            the frozen commit-subject grammar (fail fast, before any lock).
        KnoticaError: With code ``LOCK_BUSY`` when the lock is contended past
            the timeout, ``WRITER_FLOOR`` at ``__enter__`` when the vault's
            writer floor is above this build or unreadable, or ``GIT_ERROR``
            when a git step fails at exit.
    """

    def __init__(
        self,
        store: VaultStore,
        vault_root: str | PurePath,
        operation: TransactionOperation,
        topic: str,
        title: str,
        *,
        principal: Principal,
        lock_timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
        work_dir: str | PurePath | None = None,
        clone: bool = False,
        refuse_a_merge: MergeRefusal | None = None,
    ) -> None:
        _refuse_instrument_to_a_non_person(operation, principal)
        self._store = store
        canonical_vcs = VaultVcs(vault_root)
        # The lock always brackets the canonical vault, regardless of which
        # branch the commit itself lands on -- see the module-level
        # invariant above.
        self._lock_root = canonical_vcs.root
        if work_dir is not None and VaultVcs(work_dir).root == canonical_vcs.root:
            raise ValueError(
                "work_dir must be a worktree distinct from the canonical vault root; "
                "passing the canonical root (or swapping the two arguments) would "
                "silently collapse the lock domain and the commit target"
            )
        self._vcs = VaultVcs(work_dir) if work_dir is not None else canonical_vcs
        # Neutralize before rendering: the subject and the log entry must carry
        # the same title, and neither may carry live wikilink syntax.
        self._title = neutralize_wikilinks(title)
        # Rendering the subject now validates operation/topic/title against the
        # frozen grammar before any lock is taken or byte is written.
        self._commit_subject = format_commit_subject(operation.subject_op, topic, self._title)
        self._op = operation.subject_op
        self._principal = principal
        self._operation = operation
        self._topic = topic
        self._clone = clone
        self._refuse_a_merge = refuse_a_merge
        self._lock_timeout = lock_timeout
        self._writes: dict[str, str] = {}
        self._deletes: set[str] = set()
        self._log_rewrite: str | None = None
        self._redactions: dict[str, tuple[RedactedSpan, ...]] = {}
        self._lock: AbstractContextManager[None] | None = None
        self._active = False
        self._raise_floor_to: int | None = None
        self._result: TransactionResult | None = None

    def __enter__(self) -> "VaultTransaction":
        if self._active or self._result is not None:
            raise RuntimeError("VaultTransaction is single-use; create a new one per operation")
        self._admit()  # the early look: see the module docstring
        lock = vault_lock(self._lock_root, timeout=self._lock_timeout)
        try:
            lock.__enter__()
        except LockBusyError as error:
            raise KnoticaError(ErrorCode.LOCK_BUSY, str(error)) from error
        try:
            self._raise_floor_to = self._admit()
        except Exception:
            # ``__exit__`` never runs when ``__enter__`` raises: release here.
            lock.__exit__(None, None, None)
            raise
        # A mutator that died mid-merge leaves MERGE_HEAD/index.lock behind (the flock
        # auto-releases on death), and every later scoped commit then fails with "cannot do a
        # partial commit during a merge". Heal AFTER acquiring -- never while nested inside a
        # live span, whose own merge may be legitimately in flight.
        if not span_is_active(self._lock_root):
            _heal(self._vcs, self._refuse_a_merge)
        self._lock = lock
        self._active = True
        return self

    def _admit(self) -> int | None:
        """Refuse a write the catalog, a merge, the floor or the switch forbids; the floor's new level.

        Read-only. The catalog's guard comes first: it reads the root alone, never git. The
        switch binds, and the floor rises with, only a write made on the canonical vault itself:
        a ``work_dir`` write lands on a branch of its own and a ``clone`` one in a throwaway
        copy, neither a commit on the default branch.
        """
        refuse_unless_build(self._lock_root, self._operation)
        if not span_is_active(self._lock_root):
            _refuse_a_merge(self._vcs, self._refuse_a_merge)
        raise_to = writer_floor.admit(self._lock_root)
        if self._clone or self._vcs.root != self._lock_root:
            return None
        autonomy.refuse_if_switched_off(self._vcs, Acting(self._principal, self._topic))
        return raise_to

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        self._active = False
        try:
            if exc_type is None:
                self._result = self._finalize()
        finally:
            # Release-last discipline: whatever happened above -- success,
            # rollback, or a raise from either -- the lock always releases.
            lock, self._lock = self._lock, None
            if lock is not None:
                lock.__exit__(None, None, None)
        return False

    def write(self, path: str | PurePath, content: str) -> None:
        """Declare one full-content file write (buffered; applied at exit).

        Content is secret-scrubbed immediately and the scrubbed form is what
        the vault will store; redacted spans surface on the result. Declaring
        the same path again replaces the earlier declaration (last one wins).

        Args:
            path: Vault-relative target path. The operation log is refused --
                the transaction is its only writer, and a second append path
                would break the one-entry-per-operation invariant. An operation
                that legitimately re-renders the whole log declares it through
                :meth:`rewrite_log` instead, which composes with the append
                rather than competing with it.
            content: The full new file content (UTF-8 text).

        Raises:
            RuntimeError: When called outside the ``with`` block.
            ValueError: For absolute paths or the reserved log path.
        """
        if not self._active:
            raise RuntimeError("write() is only valid inside the transaction's `with` block")
        normalized = _normalize_write_path(path)
        scrubbed, spans = scrub(content)
        self._writes[normalized] = scrubbed
        self._deletes.discard(normalized)
        if spans:
            self._redactions[normalized] = tuple(spans)
        else:
            self._redactions.pop(normalized, None)

    def delete(self, path: str | PurePath) -> None:
        """Declare removal of an existing vault file (buffered; applied at exit).

        Combined with :meth:`write` of a different path, this is how a
        transaction expresses a move: delete the old path, write the new one.
        Both land in the same commit alongside every other declared write --
        :meth:`~knotica.core.vcs.VaultVcs.commit_paths` stages a named
        deletion exactly like a named write. A path that no longer exists by
        the time the transaction finalizes is not a change (mirrors
        :meth:`write`'s idempotency-by-result-state), so declaring a delete
        for a path already gone is a harmless no-op, not an error.

        Args:
            path: Vault-relative target path. The operation log is refused,
                same as :meth:`write`.

        Raises:
            RuntimeError: When called outside the ``with`` block.
            ValueError: For absolute paths or the reserved log path.
        """
        if not self._active:
            raise RuntimeError("delete() is only valid inside the transaction's `with` block")
        normalized = _normalize_write_path(path)
        self._deletes.add(normalized)
        self._writes.pop(normalized, None)
        self._redactions.pop(normalized, None)

    def rewrite_log(self, content: str) -> None:
        """Declare a full re-render of the operation log for this operation to build on.

        The narrow escape valve for the one operation class that legitimately
        owns the whole log file rather than a single entry in it: OKF repair
        canonicalizes ``log.md`` as part of its repair. The rewrite does not
        replace the transaction's own log append -- it *is* the base that append
        composes with, so this operation's entry still lands and the
        one-entry-per-operation invariant holds. Declaring a rewrite also makes
        the transaction effective even when no page write changed, because
        re-rendering the log is itself a vault mutation.

        Everything else uses :meth:`write`, which refuses ``log.md`` on purpose.
        Declaring a rewrite twice replaces the earlier one (last one wins).

        Args:
            content: The full new log content, *before* this operation's entry
                is prepended to it. Secret-scrubbed like any declared write.

        Raises:
            RuntimeError: When called outside the ``with`` block.
        """
        if not self._active:
            raise RuntimeError("rewrite_log() is only valid inside the transaction's `with` block")
        scrubbed, spans = scrub(content)
        self._log_rewrite = scrubbed
        if spans:
            self._redactions[LOG_PATH] = tuple(spans)
        else:
            self._redactions.pop(LOG_PATH, None)

    @property
    def result(self) -> TransactionResult:
        """The transaction outcome; available only after a clean exit."""
        if self._result is None:
            raise RuntimeError("result is available only after the transaction exits cleanly")
        return self._result

    def _finalize(self) -> TransactionResult:
        """Apply the buffered writes and deletes: idempotency check, log append, one commit.

        Runs under the lock. On any failure after the first physical write,
        rolls back exactly the paths written so far and re-raises.
        """
        changed = {
            path: content for path, content in self._writes.items() if self._differs(path, content)
        }
        # A delete for a path already gone is not a change (mirrors _differs).
        deletes = sorted(path for path in self._deletes if self._store.exists(path))
        redactions = tuple(RedactedWrite(path, spans) for path, spans in self._redactions.items())
        if not changed and not deletes and self._log_rewrite is None:
            return TransactionResult(
                changed=False,
                commit_sha=self._vcs.head_sha(),
                touched_paths=(),
                redactions=redactions,
            )
        pre_head = self._vcs.head_sha()
        # Rendered before any write so a log-grammar violation aborts the
        # transaction while the vault is still untouched.
        log_content = self._appended_log(pages=tuple(changed))
        # The one list both the commit and the rollback are scoped to: each
        # path is appended the moment it is physically written, never before.
        touched: list[str] = []
        try:
            for path, content in changed.items():
                self._store.write_text_atomic(path, content)
                touched.append(path)
            for path in deletes:
                self._store.delete(path)
                touched.append(path)
            self._store.write_text_atomic(LOG_PATH, log_content)
            touched.append(LOG_PATH)
            if self._raise_floor_to is not None:
                self._store.write_text_atomic(FLOOR_PATH, self._floor_text(self._raise_floor_to))
                touched.append(FLOOR_PATH)
            commit_sha = self._commit(touched)
        except BaseException as error:
            self._rollback_and_raise(touched, pre_head, error)
        return TransactionResult(
            changed=True,
            commit_sha=commit_sha,
            touched_paths=tuple(changed) + tuple(deletes),
            redactions=redactions,
        )

    def _floor_text(self, level: int) -> str:
        """The format record raised to ``level``, every field it held kept."""
        stored = read_for_rewrite(self._store, FLOOR_PATH, FloorRecord)
        if isinstance(stored, Unreadable):  # admitted under this lock a moment ago: spoiled since
            raise KnoticaError(
                ErrorCode.WRITER_FLOOR, f"The format record is unreadable: {stored.reason}."
            )
        return floor_document(stored, level)

    def _commit(self, touched: list[str]) -> str:
        """The one scoped commit, naming who acted and which operation."""
        return self._vcs.commit_paths(
            touched,
            self._commit_subject,
            principal=self._principal,
            operation=self._operation,
        )

    def _rollback_and_raise(
        self, touched: list[str], pre_head: str, error: BaseException
    ) -> NoReturn:
        """Restore exactly the transaction's own writes, then surface ``error``.

        Rollback is scoped to ``touched`` -- the same list the commit would
        have staged -- so files the transaction never wrote are untouchable
        by construction. Git failures leave as ``KnoticaError(GIT_ERROR)``;
        everything else re-raises unchanged.
        """
        try:
            if touched:
                self._vcs.rollback_paths(touched, pre_head)
        except GitError as rollback_error:
            raise KnoticaError(
                ErrorCode.GIT_ERROR,
                f"The {self._op} operation failed ({error}) and rolling back its own "
                f"writes also failed: {rollback_error}. The vault may hold uncommitted "
                f"changes to: {', '.join(touched)}.",
            ) from rollback_error
        if isinstance(error, GitError):
            raise KnoticaError(
                ErrorCode.GIT_ERROR,
                f"The {self._op} operation's git step failed: {error}. "
                "Its writes were rolled back; the vault is unchanged.",
            ) from error
        raise error

    def _differs(self, path: str, content: str) -> bool:
        """Whether writing ``content`` to ``path`` would change vault bytes."""
        if not self._store.exists(path):
            return True
        return self._store.read_text(path) != content

    def _appended_log(self, pages: tuple[str, ...]) -> str:
        """The full new log content: the current log with this operation prepended (newest first).

        "Current" means the log this transaction is about to leave behind, not the one still on
        disk. An operation that legitimately re-renders the whole log declares it via
        :meth:`rewrite_log`, and *that* is the base the new entry prepends to: reading disk here
        instead would apply the declared rewrite and then immediately overwrite it with a render
        built from stale bytes, silently discarding the operation's own work. With no declared
        rewrite -- every other operation -- the base is disk, exactly as before.
        """
        if self._log_rewrite is not None:
            existing = self._log_rewrite
        elif self._store.exists(LOG_PATH):
            existing = self._store.read_text(LOG_PATH)
        else:
            existing = ""
        return log_with_entry(
            existing, self._operation, self._topic, self._title, pages, on=datetime.now(UTC)
        )


@contextmanager
def vault_mutation_span(
    vault_root: str | PurePath,
    *,
    lock_timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    acting: Acting | None = None,
    refuse_a_merge: MergeRefusal | None = None,
) -> Iterator[None]:
    """Bracket a contiguous real-vault git-mutation span under the vault flock.

    Widens the exclusive vault lock (:func:`~knotica.core.lock.vault_span_lock`)
    to cover a full multi-step git sequence -- checkout, merge, branch delete,
    commit -- rather than a single commit. Two loop passes contending on one vault
    (a background watcher and a synchronous gate) can otherwise interleave those
    steps and corrupt the tree (``MERGE_HEAD exists`` / ``cannot lock ref``).
    Reentrant: a :class:`VaultTransaction` opened inside the span reuses the held
    flock instead of self-deadlocking on a second descriptor.

    On the outermost entry the vault is self-healed first --
    :meth:`~knotica.core.vcs.VaultVcs.heal_git_mutation_state` clears a crash-left
    dangling ``MERGE_HEAD`` or stale ``index.lock`` (a crash mid-span
    auto-releases the flock but may leave the tree dirty) so the span starts
    clean. Only fast git work belongs inside the span; eval and the arena race run
    on a throwaway clone and must stay outside it.

    The same entry admits the build against the vault's writer floor before it
    heals anything, so a merge made inside the span is never made by a build below it.
    A span that carries ``acting`` (who merges, and for which topic) makes the switch's
    refusal there too: an unattended merge for a topic that does not read ``on`` is
    refused before it begins. A span nested in another is admitted by the outer one.
    Given ``refuse_a_merge``, a merge in progress is refused there instead of healed.

    Raises:
        KnoticaError: ``LOCK_BUSY`` (retryable) when the span flock is contended
            past ``lock_timeout`` -- a synchronous gate degrades to a retryable
            error rather than hanging; ``WRITER_FLOOR`` when the build is below
            the vault's floor or cannot read it (the span is released).
    """
    vcs = VaultVcs(vault_root)
    refuse_a_span(vcs.root)  # a catalog's one writer, its build, opens a transaction, never a span
    refusal = None if span_is_active(vcs.root) else refuse_a_merge
    _admit_span(vcs, acting, refusal)  # the early look: see the module docstring
    span = vault_span_lock(vcs.root, timeout=lock_timeout)
    try:
        is_outermost = span.__enter__()
    except LockBusyError as error:
        raise KnoticaError(ErrorCode.LOCK_BUSY, str(error)) from error
    try:
        if is_outermost:
            _admit_span(vcs, acting, refusal)
            _heal(vcs, refusal)
        yield
    finally:
        span.__exit__(None, None, None)


def _admit_span(vcs: VaultVcs, acting: Acting | None, refusal: MergeRefusal | None) -> None:
    """Refuse a span a merge in progress, the floor, or the switch of ``acting``'s topic forbids."""
    _refuse_a_merge(vcs, refusal)
    writer_floor.admit(vcs.root)
    if acting is not None:
        autonomy.refuse_if_switched_off(vcs, acting)


def restore_worktree_paths(
    vault_root: str | PurePath,
    paths: Sequence[str | PurePath],
    *,
    lock_timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
) -> list[str]:
    """Path-scoped restore of worktree paths to ``HEAD`` under the vault lock.

    The sole-writer seam for doctor repair: adapters never call
    :meth:`VaultVcs.rollback_paths` directly. Restores exactly ``paths`` and
    leaves every other file (including concurrent Obsidian edits) untouched.
    Does not create a commit — it only discards local modifications to the
    named paths.

    Returns the normalized paths that were restored.

    Raises:
        ValueError: If ``paths`` is empty.
        KnoticaError: ``LOCK_BUSY`` or ``GIT_ERROR``.
    """
    # Allows log.md — doctor repair may need to restore the operation log.
    normalized = [_normalize_restore_path(path) for path in paths]
    if not normalized:
        raise ValueError("restore_worktree_paths() requires at least one path")
    vcs = VaultVcs(vault_root)
    lock = vault_lock(vcs.root, timeout=lock_timeout)
    try:
        lock.__enter__()
    except LockBusyError as error:
        raise KnoticaError(ErrorCode.LOCK_BUSY, str(error)) from error
    try:
        try:
            vcs.rollback_paths(normalized, "HEAD")
        except GitError as error:
            raise KnoticaError(
                ErrorCode.GIT_ERROR,
                f"doctor repair failed because git restore failed: {error}",
                fix="Re-run `knotica tend doctor repair --dry-run` and apply only still-dirty paths.",
            ) from error
        return normalized
    finally:
        lock.__exit__(None, None, None)


def _normalize_restore_path(path: str | PurePath) -> str:
    """Normalize a restore target path (vault-relative; absolute rejected)."""
    pure = PurePath(path)
    if pure.is_absolute():
        raise ValueError(f"Vault paths must be relative to the vault root: {path}")
    return pure.as_posix()


def _normalize_write_path(path: str | PurePath) -> str:
    """Normalize a declared write path to a vault-relative POSIX string.

    Rejects absolute paths (the store re-checks full confinement, symlinks
    included, at apply time) and the operation log (owned by the transaction).
    """
    pure = PurePath(path)
    if pure.is_absolute():
        raise ValueError(f"Vault paths must be relative to the vault root: {path}")
    normalized = pure.as_posix()
    if normalized == LOG_PATH:
        raise ValueError(
            f"{LOG_PATH} is maintained by the transaction itself; it cannot be a write target"
        )
    return normalized
