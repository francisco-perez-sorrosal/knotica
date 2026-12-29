"""Client-driven source-ingest session lifecycle -- open / publish / abandon.

An approved gap-fill suggestion is ingested by the interactive client across
many turns (store the source, distil pages, wikilink, update the index) --
too many calls, spread over too much human-paced time, to fit inside one
locked ``VaultTransaction``. This module gives that multi-step session an
isolated landing spot: a **private** git worktree, checked out on a
``loop/wip/<topic>/source-<id8>`` branch, that no other reader ever sees.

The session is stateless by construction (dec-004): every function derives
its target purely from ``(topic, suggestion_id)`` (or from the branch name
alone, which already encodes both) plus whatever git itself already knows --
``git worktree list``, branch existence, and (for a resumed session) a diff
of the WIP branch's own tip. No server memory of "which ingest is open"
exists between calls; a crashed process loses nothing recoverable, because
the recoverable state already lives in git.

Lifecycle:

* :func:`open_ingest` -- create (or idempotently resume) the session. Never
  restarts a partial ingest; a resumed session's ``resume`` block tells the
  client what is already committed so it writes only what is missing. That
  guarantee covers a **refused** ingest as well as an interrupted one: a
  refusal renames the branch out of ``loop/wip/`` into ``loop/x/``, so the WIP
  name is absent while the work is not, and re-opening branches from the
  quarantine tip rather than from ``HEAD``. Reading only branch existence made
  the two cases indistinguishable and silently restarted the refused one --
  costing a re-ingest of the entire source, which is exactly the outcome the
  never-restart rule exists to prevent. The quarantine ref is a start point,
  never a target: it is branched from, never moved or consumed, so it survives
  as the audit trail and a second rework starts from the same place. A source
  refused because it conflicts with the wiki would conflict again from there, so
  its session is rebuilt as the wiki's newest commit with the refused work merged
  into it (see ``refresh_as``).
* :func:`publish_ingest` -- the readiness boundary. Atomically renames the
  private WIP branch to its public ``loop/c/<topic>/source-<id8>`` name (via
  :meth:`~knotica.core.vcs.VaultVcs.publish_branch`) and removes the
  worktree. Only after this call is the candidate visible to the loop's
  ``_next_candidate`` scan -- the gate never sees a partial branch.
* :func:`abandon_ingest` -- crash/discard recovery: removes the worktree and
  deletes the WIP branch outright (mirrors the loop's own ``_discard``
  semantics for a candidate that never earns a merge).
* :func:`prune_stale_worktrees` -- best-effort housekeeping for ingests that
  were never published or explicitly abandoned (a crashed client, an
  interrupted session). Mirrors :meth:`knotica.core.loop.LoopRunner.
  _prune_result_branches`'s discipline: staleness-bounded, failures never
  propagate.

Each call that creates, renames or deletes a branch on the live vault does it inside
:func:`~knotica.core.transaction.vault_mutation_span`, so a build below the vault's
writer floor is refused before the ref moves (the prune, being housekeeping, then
removes nothing and returns an empty list).

Worktrees are created under ``<vault_root>/.knotica/worktrees/`` -- inside
the vault, exactly like the runtime lock file at ``.knotica/locks/``, and
gitignored by the vault template for the same reason: it is throwaway
runtime state, fully recoverable from git itself (``git worktree list``),
never part of the wiki's versioned substrate.

Imports **zero** search-provider machinery -- this module sits on the MCP
cold-start path (a mutating tool reaches it on every call, not just when a
source search runs). ``core.gapfill`` is imported at module level because it
does the same: its own module docstring establishes that it touches the
search-provider layer only lazily, inside the one function that needs it, so
importing its public ``suggestions_path`` here carries no such weight.
"""

import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    WIP_BRANCH_PREFIX,
    _id8,
    _parse_wip_branch,
    _SOURCE_INFIX,
    candidate_branch_name,
    quarantine_branch_name,
    wip_branch_name,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gapfill import suggestions_path
from knotica.core.gate_inputs import REFUSAL_REASON_KEY, RefusalReason
from knotica.core.lint import INDEX_PATH
from knotica.core.operation_classes import MergeOperation
from knotica.core.page import topic_relative_page_name
from knotica.core.principal import Principal
from knotica.core.records import SuggestionRecord, parse_suggestions_jsonl
from knotica.core.transaction import vault_mutation_span
from knotica.core.vault_layout import WORKTREES_FOLDER
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import VaultStore

__all__ = [
    "CANDIDATE_BRANCH_PREFIX",
    "WIP_BRANCH_PREFIX",
    "IngestHandle",
    "ResumeState",
    "abandon_ingest",
    "candidate_branch_name",
    "open_ingest",
    "preview_resume",
    "prune_stale_worktrees",
    "publish_ingest",
    "wip_branch_name",
    "worktree_path_for",
]

#: Branch-name conventions an ingest session moves through (private while the
#: client is writing, public once submitted) and the ``source-`` leaf infix are
#: owned by :mod:`knotica.core.branch_namespaces`; imported above and re-exported
#: here so external callers keep resolving ``source_ingest.CANDIDATE_BRANCH_PREFIX``
#: et al.

#: Mirrors ``operations/store_source.py``'s own (private, unexported)
#: constant -- a fixed vault-layout literal, not shared logic, so a small
#: local redeclaration is preferable to reaching into another module's
#: private surface.
_SOURCES_DIR = "sources"

_APPROVED_STATUS = "approved"
_REFUSED_FOR_A_CONFLICT: RefusalReason = "merge_conflicted"

#: A WIP worktree/branch older than this with no publish/abandon call is
#: swept by :func:`prune_stale_worktrees` -- crash-recovery hygiene, not a
#: session timeout (an in-progress, human-paced ingest is expected to take
#: minutes to hours, never days).
_STALE_WORKTREE_SECONDS = 24 * 60 * 60


@dataclass(frozen=True, slots=True)
class ResumeState:
    """What is already committed on a re-opened ingest's WIP branch.

    Best-effort: computed by diffing the WIP branch's tip against the
    canonical vault's *current* ``HEAD``, which is exact as long as the
    default branch has not advanced since this worktree was created (the
    common case for a single-suggestion ingest). Staleness here is safe by
    construction -- ``VaultTransaction``'s idempotency-by-result-state means
    a falsely-reported "not yet written" page costs one extra no-op write,
    never data loss or a duplicate commit.
    """

    source_present: bool
    pages_present: tuple[str, ...]
    index_synced: bool
    #: The quarantine ref a refused candidate's work was recovered from, when
    #: this session was rebuilt rather than found in place. ``None`` for both an
    #: ordinary first open and an ordinary resume, so a client can tell a
    #: rework-resume from either -- the three are otherwise indistinguishable.
    restored_from: str | None = None


@dataclass(frozen=True, slots=True)
class IngestHandle:
    """Returned by :func:`open_ingest`; passed back whole to
    :func:`publish_ingest`/:func:`abandon_ingest`.

    ``candidate`` is the WIP branch name -- an opaque identifier from a
    client's perspective, but in fact a pure function of ``(topic,
    suggestion_id)``, round-tripped by every subsequent candidate-scoped
    write exactly as a pagination cursor is round-tripped elsewhere in this
    codebase. ``vault_root`` rides along on the handle (rather than being a
    separate argument every call must re-supply) purely so
    ``publish_ingest``/``abandon_ingest`` are one-argument calls -- it is not
    part of what a client ever sees; the MCP layer re-derives a fresh handle
    per call via :func:`open_ingest`'s idempotent resume, never persists one.

    ``pages_to_write_again`` are the vault paths where the refused source conflicted
    with the wiki, the wiki's version stands in the copy, and nothing was written
    over it yet.
    """

    candidate: str
    state: Literal["created", "resumed"]
    resume: ResumeState
    provenance: dict[str, object]
    vault_root: Path
    pages_to_write_again: tuple[str, ...] = ()


def worktree_path_for(vault_root: str | Path, topic: str, suggestion_id: str) -> Path:
    """Deterministic worktree location for one ingest session.

    A pure function of ``(vault_root, topic, suggestion_id)`` -- never
    recorded as separate state; recoverable at any time from these same
    three inputs plus ``git worktree list`` (see module docstring).
    """
    return Path(vault_root) / WORKTREES_FOLDER / topic / f"{_SOURCE_INFIX}{_id8(suggestion_id)}"


def open_ingest(
    store: VaultStore,
    root: str | Path,
    topic: str,
    suggestion_id: str,
    *,
    refresh_as: Principal | None = None,
) -> IngestHandle:
    """Open (or idempotently resume) a source-ingest session.

    Validates the named suggestion is ``approved`` (else raises
    ``SUGGESTION_NOT_APPROVED``), derives the deterministic worktree path and
    WIP branch, and creates the worktree if this is the first call. Re-opening
    an in-progress ingest resolves the *same* worktree/branch and reports
    ``state="resumed"`` with a :class:`ResumeState` computed from what is
    already committed there -- it never restarts an ingest.

    Args:
        store: The **canonical** vault's storage backend (reads
            ``suggestions.jsonl``; the worktree's own store, if one is ever
            needed for a candidate-scoped write, is a separate concern for
            the caller -- see ``VaultTransaction``'s ``work_dir`` contract).
        root: The already-resolved canonical vault root.
        topic: The suggestion's topic.
        suggestion_id: id of an ``approved`` suggestion (from
            ``suggestions_read``).
        refresh_as: Who brings the wiki's newer state into the copy of a source refused
            for a conflict, as long as nothing was committed there since the refusal.
            ``None`` opens the copy as it was refused, for a caller that cannot tell the
            client which pages to write again.

    Raises:
        KnoticaError: ``SUGGESTION_NOT_FOUND`` / ``SUGGESTION_NOT_APPROVED``
            for the suggestion lookup, raised *before* any worktree is
            touched -- a refused open never leaves partial state behind.
            ``GIT_ERROR`` when a folder that is no copy of this session stands at the
            copy's path (nothing is opened), or when the wiki's newer state could not be
            brought in: the session is then open as it was refused, and the next call
            tries again.

    Note:
        A resumed session does not re-verify that its worktree registration
        is still live (:func:`_resume_state` only needs the branch name, not
        the worktree path, to compute what is already committed). An
        operator-driven ``git worktree prune`` between calls would surface
        only later, as a failure on the next candidate-scoped write -- a
        known, narrow gap tracked for a future step rather than guarded here.
    """
    record = _load_approved_suggestion(store, topic, suggestion_id)
    vault_root = Path(root)
    vcs = VaultVcs(vault_root)
    branch = wip_branch_name(topic, suggestion_id)
    quarantine = quarantine_branch_name(topic, suggestion_id)
    copy_path = worktree_path_for(vault_root, topic, suggestion_id)

    if vcs.branch_exists(branch):
        state: Literal["created", "resumed"] = "resumed"
        resume = _resume_state(vcs, topic, branch)
    else:
        # A refusal renamed this session's branch into ``loop/x/``, so the WIP
        # name is absent even though the work is not gone. Start from the
        # quarantine tip when one exists -- otherwise this is a genuine first
        # open and ``HEAD`` is right.
        restored = quarantine if vcs.branch_exists(quarantine) else None
        _refuse_a_taken_place(copy_path)
        with vault_mutation_span(vault_root):
            vcs.add_worktree(copy_path, branch=branch, start_ref=restored or "HEAD")
        if restored is None:
            state = "created"
            resume = ResumeState(source_present=False, pages_present=(), index_synced=False)
        else:
            # ``git worktree add -b`` branches *from* the quarantine ref; it does
            # not move or consume it, so the audit trail stays intact and a second
            # rework can start from the same place.
            state = "resumed"
            resume = _resume_state(vcs, topic, branch, restored_from=restored)

    if refresh_as is not None and _was_refused_for_a_conflict(record):
        if _bring_in_the_wiki(vcs, copy_path, branch, quarantine, principal=refresh_as):
            resume = _resume_state(vcs, topic, branch, restored_from=quarantine)

    return IngestHandle(
        candidate=branch,
        state=state,
        resume=resume,
        provenance=_provenance(record),
        vault_root=vault_root,
        # A session just begun holds no merge, and its vault may have no default branch to name.
        pages_to_write_again=() if state == "created" else _pages_to_write_again(vcs, branch),
    )


def preview_resume(root: str | Path, topic: str, suggestion_id: str) -> ResumeState | None:
    """What :func:`open_ingest` would restore, computed without creating anything.

    ``open_ingest`` creates a worktree on its first call, so a genuinely
    side-effect-free caller -- ``source_ingest_submit(mode="dry-run")`` -- cannot
    use it to answer "what does this session already hold?". This reads the same
    two refs read-only and returns ``None`` when there is nothing to resume.

    Without it a dry-run on a refused candidate reports ``source_present:
    false`` and no pages, because the WIP branch is gone; the work is intact on
    the quarantine ref, and saying otherwise invites re-ingesting a source that
    is already stored.
    """
    vcs = VaultVcs(Path(root))
    wip = wip_branch_name(topic, suggestion_id)
    if vcs.branch_exists(wip):
        return _resume_state(vcs, topic, wip)
    quarantine = quarantine_branch_name(topic, suggestion_id)
    if vcs.branch_exists(quarantine):
        return _resume_state(vcs, topic, quarantine, restored_from=quarantine)
    return None


def publish_ingest(handle: IngestHandle) -> str:
    """Finalize an ingest session -- the readiness boundary.

    Atomically renames the WIP branch to its public candidate name and
    removes the worktree. Only after this call is the candidate visible to
    the loop's ``_next_candidate`` scan.

    Args:
        handle: The :class:`IngestHandle` from :func:`open_ingest` (or a
            fresh resumed one -- both are equally valid, since a handle is a
            pure function of ``(topic, suggestion_id)``).

    Returns:
        The new public candidate branch name
        (``loop/c/<topic>/source-<id8>``).

    Raises:
        KnoticaError: ``SUGGESTION_NOT_FOUND``-shaped when
            ``handle.candidate`` is not a well-formed WIP branch name.
    """
    topic, id8 = _parse_wip_branch(handle.candidate)
    vcs = VaultVcs(handle.vault_root)
    dest = candidate_branch_name(topic, id8)
    copy_path = worktree_path_for(handle.vault_root, topic, id8)
    _put_back_a_killed_copy(vcs, copy_path, handle.candidate, quarantine_branch_name(topic, id8))
    worktree = _find_worktree(vcs, handle.candidate)
    with vault_mutation_span(handle.vault_root):
        vcs.publish_branch(handle.candidate, dest)
        if worktree is not None:
            vcs.remove_worktree(worktree["path"])
    return dest


def abandon_ingest(handle: IngestHandle) -> None:
    """Discard a crashed or user-abandoned ingest.

    Removes the worktree (when still registered) and force-deletes the WIP
    branch -- the recovery path for an ingest that never reaches
    :func:`publish_ingest`. Mirrors the loop's own ``_discard`` semantics for
    a candidate that never earns a merge: the work is thrown away, not
    quarantined (quarantine is reserved for a *submitted* candidate the gate
    itself refuses).

    Args:
        handle: The :class:`IngestHandle` from :func:`open_ingest`.

    Raises:
        KnoticaError: ``SUGGESTION_NOT_FOUND``-shaped when
            ``handle.candidate`` is not a well-formed WIP branch name.
    """
    _parse_wip_branch(handle.candidate)
    vcs = VaultVcs(handle.vault_root)
    worktree = _find_worktree(vcs, handle.candidate)
    with vault_mutation_span(handle.vault_root):
        if worktree is not None:
            vcs.remove_worktree(worktree["path"])
        if vcs.branch_exists(handle.candidate):
            vcs.delete_branch(handle.candidate, force=True)


def prune_stale_worktrees(
    root: str | Path,
    *,
    max_age_seconds: float = _STALE_WORKTREE_SECONDS,
) -> list[str]:
    """Best-effort sweep of orphaned WIP worktrees/branches.

    Crash-recovery hygiene for ingests that were never published or
    explicitly abandoned. Mirrors :meth:`knotica.core.loop.LoopRunner.
    _prune_result_branches`'s discipline exactly: one failure anywhere in the
    sweep aborts the rest of it silently rather than raising, because this
    is optional cleanup, never load-bearing for correctness.

    Returns the WIP branch names actually removed (empty on any failure or
    when nothing is stale).
    """
    vcs = VaultVcs(Path(root))
    removed: list[str] = []
    try:
        now = time.time()
        for branch, sha in vcs.list_branch_tips(WIP_BRANCH_PREFIX):
            if now - vcs.commit_timestamp(sha) < max_age_seconds:
                continue
            worktree = _find_worktree(vcs, branch)
            with vault_mutation_span(root):
                if worktree is not None:
                    vcs.remove_worktree(worktree["path"])
                vcs.delete_branch(branch, force=True)
            removed.append(branch)
    except Exception:  # noqa: BLE001 -- housekeeping must never break the caller
        pass
    return removed


def _load_approved_suggestion(
    store: VaultStore, topic: str, suggestion_id: str
) -> SuggestionRecord:
    """Look up ``suggestion_id`` in ``topic`` and require ``status == "approved"``."""
    path = suggestions_path(topic)
    records = parse_suggestions_jsonl(store.read_text(path)) if store.exists(path) else []
    record = next((r for r in records if r.suggestion_id == suggestion_id), None)
    if record is None:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_FOUND,
            f"open_ingest failed because no suggestion {suggestion_id!r} exists in topic {topic!r}.",
        )
    if record.status != _APPROVED_STATUS:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_APPROVED,
            f"open_ingest failed because suggestion {suggestion_id!r} is "
            f"{record.status!r}, not {_APPROVED_STATUS!r}.",
        )
    return record


def _was_refused_for_a_conflict(record: SuggestionRecord) -> bool:
    outcome = record.gate_outcome or {}
    return outcome.get(REFUSAL_REASON_KEY) == _REFUSED_FOR_A_CONFLICT


def _refuse_a_taken_place(copy_path: Path) -> None:
    """Raise when something stands where git would make the session's copy.

    Git refuses it too, but only after it made the session's branch.
    """
    if not copy_path.exists() or (copy_path.is_dir() and not any(copy_path.iterdir())):
        return
    raise KnoticaError(
        ErrorCode.GIT_ERROR,
        f"open_ingest failed because what stands at {copy_path} is not the session's copy.",
        fix="Nothing was changed. Move it away and open the source again.",
    )


def _put_back_a_killed_copy(vcs: VaultVcs, copy_path: Path, branch: str, refused: str) -> None:
    """Stand the copy on ``branch`` again when an opening was killed while it merged there.

    A submission finds the copy by its branch, and would otherwise leave it behind. A copy that
    holds anything a person did not commit stays as it is.
    """
    if _find_worktree(vcs, branch) is not None or not vcs.branch_exists(refused):
        return
    if not vcs.has_worktree_at(copy_path):
        return
    with vault_mutation_span(vcs.root), suppress(GitError):
        _make_ready(VaultVcs(copy_path), branch, vcs.ref_sha(refused))


def _bring_in_the_wiki(
    vcs: VaultVcs, copy_path: Path, branch: str, refused: str, *, principal: Principal
) -> bool:
    """Rebuild the session as the wiki's newest commit with ``refused`` merged into it.

    The wiki is the side merged into, so the merge guard judges what the source brings and
    never the records the wiki gained. Where the two conflict the wiki's version stands.
    ``branch`` moves only once the merge is made: until then it holds the refused commit, so
    a call that fails or is killed loses nothing and the next one starts over.

    Returns whether it did. It does nothing once anything was committed on ``branch`` since
    the refusal, or when either side already holds the other or they share no commit.
    """
    # Asked before the span too: entering one aborts a merge in progress in the vault.
    if not copy_path.is_dir() or _wiki_and_source(vcs, branch, refused) is None:
        return False
    with vault_mutation_span(vcs.root):
        sides = _wiki_and_source(vcs, branch, refused)
        if sides is None:
            return False
        wiki, source = sides
        try:
            if not vcs.has_worktree_at(copy_path):
                raise GitError(f"the folder at {copy_path} is not the session's copy")
            copy = VaultVcs(copy_path)
            _make_ready(copy, branch, source)
            _rebuild(vcs.root, copy, branch, wiki, refused, principal)
        except Exception as fault:
            raise KnoticaError(
                ErrorCode.GIT_ERROR,
                f"open_ingest opened {branch!r} as it was refused, but could not bring the "
                f"wiki's newer state into it: {fault}",
                fix="Nothing was lost. Clear the cause and open the source again: the wiki's "
                "newer state is then brought in.",
            ) from fault
    return True


def _wiki_and_source(vcs: VaultVcs, branch: str, refused: str) -> tuple[str, str] | None:
    """The wiki's newest commit and the refused one, or ``None`` when there is nothing to merge."""
    if not vcs.branch_exists(refused):
        return None
    wiki, source = vcs.ref_sha(vcs.default_ref()), vcs.ref_sha(refused)
    shared = vcs.merge_bases(wiki, source)
    if vcs.ref_sha(branch) != source or not shared or wiki in shared or source in shared:
        return None
    return wiki, source


def _make_ready(copy: VaultVcs, branch: str, source: str) -> None:
    """Stand ``copy`` on ``branch`` with nothing uncommitted, or raise and touch no one's work."""
    _abort_our_merge(copy, source)
    if copy.is_merge_in_progress():
        raise GitError("a merge is in progress in the session's copy")
    if copy.is_dirty():
        raise GitError("the session's copy holds changes that are not committed")
    _stand_on(copy, branch)


def _abort_our_merge(copy: VaultVcs, source: str) -> None:
    if _holds_our_merge(copy, source):
        copy.abort_merge()


def _holds_our_merge(copy: VaultVcs, source: str) -> bool:
    """Whether a merge of ``source`` is in progress on a detached head: only an opening makes one."""
    return (
        copy.is_merge_in_progress()
        and copy.current_branch() is None
        and copy.ref_sha("MERGE_HEAD") == source
    )


def _stand_on(copy: VaultVcs, branch: str) -> None:
    if copy.current_branch() != branch:
        copy.checkout_branch(branch)


def _rebuild(
    vault_root: Path, copy: VaultVcs, branch: str, wiki: str, refused: str, principal: Principal
) -> None:
    """Point ``branch`` at ``wiki`` with ``refused`` merged in, or leave ``copy`` as it stood."""
    # Nested in the caller's span, which it reuses: the copy shares the vault's branches.
    with vault_mutation_span(vault_root):
        try:
            copy.checkout_branch(wiki)
            _merge_keeping_the_wiki(vault_root, copy, refused, principal)
            copy.point_branch_here(branch)
        except Exception:
            # The copy was clean before the merge, so what it holds now is the merge's alone.
            if _holds_our_merge(copy, copy.ref_sha(refused)):
                copy.discard_merge()
            _stand_on(copy, branch)
            raise


def _merge_keeping_the_wiki(
    vault_root: Path, copy: VaultVcs, refused: str, principal: Principal
) -> None:
    """Merge ``refused`` where ``copy`` stands, on the wiki, whose side settles each conflict."""
    operation = MergeOperation.SOURCE_REFRESH
    with vault_mutation_span(vault_root):
        try:
            copy.merge_branch(refused, principal=principal, operation=operation, no_ff=True)
        except GitError:
            if not copy.is_merge_in_progress():
                raise
            copy.take_our_side()
            copy.continue_merge(principal=principal, operation=operation)


def _pages_to_write_again(vcs: VaultVcs, branch: str) -> tuple[str, ...]:
    """Where the wiki's version still stands since a merge that brought it in, sorted.

    Read from those merges each time, so a session resumed by another client names them too.
    A source refused twice holds one of each round, and a page may be owed since the first.
    """
    owed: set[str] = set()
    for merge in vcs.own_merges(branch, MergeOperation.SOURCE_REFRESH):
        owed.update(set(merge.conflicted) - vcs.paths_written_since(merge.sha, branch))
    return tuple(sorted(owed))


def _provenance(record: SuggestionRecord) -> dict[str, object]:
    """The suggestion's provenance fields, verbatim, for the client to weave
    into the source it stores and the pages it distils."""
    return {
        "suggestion_id": record.suggestion_id,
        "gap_id": record.gap_id,
        "qa_id": record.qa_id,
        "query_text": record.query_text,
        "source_url": record.candidate.get("url"),
        "source_doi": record.candidate.get("doi"),
    }


def _resume_state(
    vcs: VaultVcs, topic: str, branch: str, *, restored_from: str | None = None
) -> ResumeState:
    """Compute what a re-opened session already committed (see :class:`ResumeState`)."""
    changed = vcs.changed_paths("HEAD", branch)
    source_prefix = f"{_SOURCES_DIR}/{topic}/"
    page_prefix = f"{topic}/"
    pages = sorted(
        topic_relative_page_name(topic, path)
        for path in changed
        if path.startswith(page_prefix) and path.endswith(".md")
    )
    return ResumeState(
        source_present=any(path.startswith(source_prefix) for path in changed),
        pages_present=tuple(pages),
        index_synced=INDEX_PATH in changed,
        restored_from=restored_from,
    )


def _find_worktree(vcs: VaultVcs, branch: str) -> dict[str, str] | None:
    """The registered worktree checked out on ``branch``, if any (read-only)."""
    return next((wt for wt in vcs.list_worktrees() if wt.get("branch") == branch), None)
