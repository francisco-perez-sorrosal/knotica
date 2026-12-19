"""Resolve an optional ``candidate`` handle to the private worktree it names.

A handle is the branch name of an open claim (see :mod:`knotica.core.session.claim`) or of an
open source-ingest session (see :mod:`knotica.core.source_ingest`); each owns a git worktree of
its own on that branch. A mutating operation (``store_source``, ``write_page``) resolves it with
:func:`resolve_candidate_scope`, a read (``read_page``) with :func:`resolve_read_scope`; both
share one lookup of the registered worktree. When the handle is empty the operation works on the
default branch exactly as before -- byte-identical to omitting the argument. When set, every read
*and* the commit itself must target the private worktree, never the canonical vault tree the
watcher observes: so the operation swaps its store for one rooted at the worktree and passes that
worktree as the transaction's ``work_dir``.

The store and ``work_dir`` returned here are consistent by construction -- the
store is built rooted at the very path returned as ``work_dir`` -- so the
worktree-transaction contract ("``store`` must already be scoped to
``work_dir``; the transaction does not re-root it") cannot be violated by a
caller that goes through this seam. A canonical-scoped store paired with a
worktree ``work_dir`` would write stray bytes into the canonical tree; this
helper makes that mismatch unrepresentable.
"""

from pathlib import Path, PurePath

from knotica.core.branch_namespaces import WIP_BRANCH_PREFIX, WORK_CLAIM_PREFIX, claim_topic
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore, VaultStore

__all__ = ["resolve_candidate_scope", "resolve_read_scope"]


def resolve_candidate_scope(
    store: VaultStore, vault_root: str | PurePath, candidate: str, *, topic: str
) -> tuple[VaultStore, Path | None]:
    """Return the ``(store, work_dir)`` a mutating op should use for ``candidate``.

    Args:
        store: The canonical vault store the adapter built (used unchanged when
            ``candidate`` is empty).
        vault_root: The already-resolved canonical vault root.
        candidate: Empty for a normal default-branch write, or the branch name of
            an open claim or of an open ingest session (from ``source_ingest_open``).
        topic: The topic the write names. A claim takes writes of its own topic only: at the
            gate its work is judged, and merged, as that topic's.

    Returns:
        ``(store, None)`` for the default-branch path -- byte-identical to
        omitting the argument. For a non-empty handle, a store rooted at the
        registered worktree plus that worktree path (the transaction's ``work_dir``).

    Raises:
        KnoticaError: ``SUGGESTION_NOT_FOUND`` when ``candidate`` names no open claim and
            no open ingest session -- an ended claim's handle included. ``INVALID_ARGUMENT``
            when it is a claim of another topic than ``topic``.
    """
    if not candidate:
        return store, None
    worktree_path = _open_worktree_path(vault_root, candidate)
    if worktree_path is None:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_FOUND,
            f"write to candidate {candidate!r} failed because no open claim and no open "
            "ingest session has that handle.",
            fix="A claim is how work continues: make one with `improve action=session "
            "session_action=claim`, or call `fill action=source_ingest_open` first to "
            "obtain an ingest session's handle, then pass it to `store_source` / `write_page`.",
        )
    # After the lookup: a name that is no open claim is not found, whatever topic it carries.
    _refuse_another_topics_claim(candidate, topic)
    return LocalFSStore(worktree_path), worktree_path


def resolve_read_scope(store: VaultStore, vault_root: str | PurePath, candidate: str) -> VaultStore:
    """Return the store a read should use for ``candidate``: the same copy a write would target.

    Takes no lock and changes nothing: it only looks the worktree up and roots a store there.

    Args:
        store: The canonical vault store the adapter built (returned unchanged when
            ``candidate`` is empty).
        vault_root: The already-resolved canonical vault root.
        candidate: Empty for a read of the default branch, or the branch name of an open
            claim or of an open ingest session.

    Raises:
        KnoticaError: ``SUGGESTION_NOT_FOUND`` when ``candidate`` names no open claim and
            no open ingest session -- an ended claim's handle included.
    """
    if not candidate:
        return store
    worktree_path = _open_worktree_path(vault_root, candidate)
    if worktree_path is None:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_FOUND,
            f"read of candidate {candidate!r} failed because no open claim or ingest session "
            "has that handle.",
            fix="A claim is how work continues: make one with `improve action=session "
            "session_action=claim`, or call `fill action=source_ingest_open` for an ingest "
            "session, then pass its handle as `candidate`; with no handle the default "
            "branch is read.",
        )
    return LocalFSStore(worktree_path)


def _refuse_another_topics_claim(candidate: str, topic: str) -> None:
    """Refuse a write that names another topic than the claim on ``candidate`` is of."""
    claimed = claim_topic(candidate)
    if claimed is None or claimed == topic.strip():
        return
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"write to candidate {candidate!r} failed because it is a claim of topic {claimed!r} "
        f"and the write names topic {topic.strip()!r}.",
        fix=f"Write {claimed!r}'s pages and sources on this claim. For {topic.strip()!r}, write "
        "with no `candidate`, or claim one of its own work items and pass that claim's handle.",
    )


def _open_worktree_path(vault_root: str | PurePath, candidate: str) -> Path | None:
    """The working directory of the open claim or ingest session checked out on ``candidate``.

    Matches ``candidate`` against the git worktree registry (the same lookup
    ``source_ingest`` uses to find a session's worktree). A malformed handle, a claim whose copy
    an ``end`` removed and a session whose worktree was never opened or already published all
    fail the match identically -- each means "no open copy with this handle". So does a copy whose
    folder was removed by hand: git keeps it registered until pruned, but nothing can be read or
    written there. Only a claim's or an ingest session's branch is a handle: the default branch
    and a worktree a person registered on a branch of their own are not.
    """
    if not candidate.startswith((WORK_CLAIM_PREFIX, WIP_BRANCH_PREFIX)):
        return None
    for worktree in VaultVcs(vault_root).list_worktrees():
        path = Path(worktree["path"])
        if worktree.get("branch") == candidate and path.is_dir():
            return path
    return None
