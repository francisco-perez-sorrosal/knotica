"""A session's claim on a work item: the branch no second claim can take, and its own copy.

``decide_claim`` is the whole decision, over names alone: either the item may start (its branch,
and the commit it starts from: the item's refused work awaiting rework, else the default tip) or
an open claim already holds it, because that claim's branch has the same name once letter case is
folded or because git cannot keep one branch under another's name. ``claim`` reads what the
decision needs and answers it; with ``apply`` it decides again under the vault lock and makes the
branch together with the claim's own copy of the vault, in one ``git worktree add``. Git's own
refusal to create a branch that exists stands behind the decision as the second guard against two
processes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Any, NamedTuple

from knotica.core import writer_floor
from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    WORK_CLAIM_PREFIX,
    WORK_FAILED_PREFIX,
    WORK_LEAF_PREFIX,
    WORK_REFUSED_PREFIX,
    claim_branch,
    rework_item_from_leaf,
    work_item_from_leaf,
)
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.operations.hot_write import held_topic, parse_mode
from knotica.core.progress_journal import ENTRY_AT_FORMAT
from knotica.core.session.flight import in_flight_items
from knotica.core.session.work_item import (
    ClaimHandle,
    ClaimHolder,
    Collision,
    WorkItemName,
    claims_collide,
    fold,
    holder_of,
    parse_work_item,
)
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import VaultStore

__all__ = ["ClaimName", "Held", "ReworkStart", "Start", "claim", "decide_claim"]

#: Where every copy of the vault lies, as ingest sessions' copies do; the template's ignore rules
#: cover it, so a copy shows no new file in the vault's own checkout.
_COPY_ROOT = PurePath(".knotica/worktrees")
_COPY_FOLDER_PREFIX = "claim-"
#: A claim's folder is named from a hash of the folded item, never from the item: a name may hold
#: ``/`` and ``.`` and is as long as 64 characters, which no single folder name should carry.
_COPY_DIGEST_LENGTH = 16


class ClaimName(NamedTuple):
    """A branch of a topic's work (an open claim, published work, kept work) and its item."""

    item: WorkItemName
    branch: str


class ReworkStart(NamedTuple):
    """Refused work awaiting rework: its branch and the commit a new claim starts from."""

    branch: str
    tip: str


@dataclass(frozen=True)
class Start:
    """No open claim stands in the way: the claim to make and the commit it starts from.

    ``restored_from`` is the refused work the commit belongs to, ``None`` when it is the default tip.
    """

    candidate: ClaimHandle
    base_commit: str
    restored_from: str | None = None


@dataclass(frozen=True)
class Held:
    """An open claim stands in the way, and why."""

    claim: ClaimName
    collision: Collision


def decide_claim(
    topic: str,
    item: WorkItemName,
    open_claims: Iterable[ClaimName],
    default_tip: str,
    rework: ReworkStart | None = None,
) -> Start | Held:
    """Whether ``item`` may be claimed beside ``open_claims``, and from where.

    The first open claim, in the order given, that cannot sit beside ``item`` is the one named.
    Otherwise the claim starts from ``rework``'s tip when the item has refused work awaiting
    rework, else from ``default_tip``.
    """
    for open_claim in open_claims:
        collision = claims_collide(item, open_claim.item)
        if collision is not None:
            return Held(open_claim, collision)
    handle = ClaimHandle(claim_branch(topic, item))
    if rework is None:
        return Start(handle, default_tip)
    return Start(handle, rework.tip, rework.branch)


def claim(
    store: VaultStore, vault_root: str | PurePath, topic: str, work_item: str, *, mode: str
) -> dict[str, Any]:
    """Answer the claim of ``work_item`` on ``topic``; ``dry-run`` writes nothing.

    With ``apply`` the claim is made under the vault's lock: its branch, started from the item's
    refused work awaiting rework or else the default tip, and a copy of the vault on that branch.
    It makes no commit and leaves the vault's own checkout and the default branch as they were.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose work item is claimed.
        work_item: 1 to 64 of letters, digits and ``.``, ``_``, ``/``, ``-``, and a name a
            branch can carry.
        mode: ``dry-run`` answers the claim it would make; ``apply`` makes it.

    Returns:
        A success envelope ``{topic, mode, work_item, candidate, base_commit, restored_from,
        notes}``: ``candidate`` is the claim's handle, ``base_commit`` the commit it starts from,
        ``restored_from`` the refused work that commit belongs to (or ``None``), ``notes`` one
        ``awaiting_gate`` note per published work of the item still awaiting the gate. With
        ``apply`` it also holds ``copy``, the absolute path of the claim's own copy of the vault.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another mode or a name that is not a work item;
            ``TOPIC_NOT_FOUND``; ``GIT_ERROR`` when the vault's own checkout has a merge in
            progress; ``WRITER_FLOOR``; ``CLAIM_HELD`` when an open claim holds the item or a name
            that cannot lie beside the item's; with ``apply`` also ``LOCK_BUSY`` and ``GIT_ERROR``
            when git cannot make the copy (the claim's branch is then taken back). Each refusal
            comes before anything is written.
    """
    asked = parse_mode(mode)
    item = parse_work_item(work_item)
    name = held_topic(store, topic)
    vcs = VaultVcs(vault_root)
    _refuse_over_a_merge(vcs, name, item)
    if asked == "dry-run":
        writer_floor.admit(vcs.root)
        start, notes = _decide(vcs, name, item)
        return ok(_answer(name, asked, item, start, notes))
    start, notes, copy = _apply(vcs, vault_root, name, item)
    return ok(_answer(name, asked, item, start, notes, copy=copy))


def _refuse_over_a_merge(vcs: VaultVcs, topic: str, item: WorkItemName) -> None:
    """A person's merge in the vault's own checkout stops the claim, in both modes.

    The span an apply runs in clears a merge in progress as the crash remnant it normally is, which
    would lose this person's merge; so the claim looks first and leaves the merge to its owner.
    """
    if vcs.is_merge_in_progress():
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"claim of {item} on {topic} failed because the vault's own checkout has a merge in "
            "progress, and making a claim would abort it and lose its conflict resolution.",
            "Finish the merge (resolve the conflicts and commit) or abort it with "
            "`git merge --abort`, then claim again.",
        )


def _answer(
    topic: str,
    mode: str,
    item: WorkItemName,
    start: Start,
    notes: list[dict[str, str]],
    *,
    copy: Path | None = None,
) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "topic": topic,
        "mode": mode,
        "work_item": item,
        "candidate": start.candidate,
        "base_commit": start.base_commit,
        "restored_from": start.restored_from,
        "notes": notes,
    }
    if copy is not None:
        answer["copy"] = str(copy)
    return answer


def _decide(vcs: VaultVcs, topic: str, item: WorkItemName) -> tuple[Start, list[dict[str, str]]]:
    """The claim to make and the notes that go with it, or the ``CLAIM_HELD`` refusal.

    Published work of the item awaits the gate, so the item has none awaiting rework and the
    claim starts from the default tip, saying so in a note.
    """
    published = _published_work(vcs, topic, item)
    rework = None if published else _rework_start(vcs, topic, item)
    default_tip = vcs.ref_sha(vcs.default_branch())
    decision = decide_claim(topic, item, _open_claims(vcs, topic), default_tip, rework)
    if isinstance(decision, Held):
        raise _held(topic, item, decision, _holder(vcs, decision.claim))
    return decision, [_awaiting_gate_note(item, work.branch) for work in published]


def _apply(
    vcs: VaultVcs, vault_root: str | PurePath, topic: str, item: WorkItemName
) -> tuple[Start, list[dict[str, str]], Path]:
    """Decide under the lock, then make the claim's branch and its copy by one ``git worktree add``.

    Git refuses a branch that exists: when the decision missed a holder (two processes, or names
    a file system folds), that refusal is the claim being held. Any other failure is git's, and
    git then leaves the branch it was making behind (a path it cannot use fails the add after the
    branch is made), which would hold the item for ever: the claim takes it back, so it is
    neither made nor refused half way.
    """
    with vault_mutation_span(vault_root):
        start, notes = _decide(vcs, topic, item)
        copy = _copy_path(vcs.root, topic, item)
        branch_was_there = vcs.branch_exists(start.candidate)
        try:
            vcs.add_worktree(copy, branch=start.candidate, start_ref=start.base_commit)
        except GitError as refused:
            if not branch_was_there and vcs.branch_exists(start.candidate):
                vcs.delete_branch(start.candidate)
            raise _copy_refusal(vcs, topic, item, start, branch_was_there, refused) from refused
    return start, notes, copy


def _copy_refusal(
    vcs: VaultVcs,
    topic: str,
    item: WorkItemName,
    start: Start,
    branch_was_there: bool,
    refused: GitError,
) -> KnoticaError:
    if branch_was_there:
        held = Held(ClaimName(item, start.candidate), Collision.SAME)
        return _held(topic, item, held, _holder(vcs, held.claim))
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"claim of {item} on {topic} failed because git could not make the claim's copy: "
        f"{refused}.",
        "Check that the vault's .knotica/worktrees/ folder can be written and holds no "
        "leftover folder of this claim, then claim again; the failed claim left no branch.",
    )


def _copy_path(vault_root: Path, topic: str, item: WorkItemName) -> Path:
    digest = hashlib.sha256(fold(item).encode()).hexdigest()[:_COPY_DIGEST_LENGTH]
    return vault_root / _COPY_ROOT / topic / f"{_COPY_FOLDER_PREFIX}{digest}"


def _awaiting_gate_note(item: WorkItemName, branch: str) -> dict[str, str]:
    return {
        "note": "awaiting_gate",
        "branch": branch,
        "message": f"{item} has published work awaiting the gate on {branch}; "
        "this claim starts without it.",
    }


def _open_claims(vcs: VaultVcs, topic: str) -> list[ClaimName]:
    """Every open claim of ``topic``, read by name: no cap, no commit read."""
    prefix = f"{WORK_CLAIM_PREFIX}{topic}/"
    return _work_named(vcs, prefix, prefix, lambda leaf: leaf)


def _published_work(vcs: VaultVcs, topic: str, item: WorkItemName) -> list[ClaimName]:
    """The item's published work of ``topic``, as ``fold`` reads it, by branch name."""
    root = f"{CANDIDATE_BRANCH_PREFIX}{topic}/"
    published = _work_named(
        vcs, f"{root}{WORK_LEAF_PREFIX}", root, lambda leaf: work_item_from_leaf(leaf)[0]
    )
    return sorted((work for work in published if fold(work.item) == fold(item)), key=_by_branch)


def _rework_start(vcs: VaultVcs, topic: str, item: WorkItemName) -> ReworkStart | None:
    """The newest refused or failed work of ``item`` when the item awaits rework, else ``None``.

    Whether the item awaits rework is ``flight``'s one rule, read for every item (``flight``'s
    lists stop at twenty); which of its kept works is the newest is chosen here, by the same key:
    the tip's committer time, then item, then branch.
    """
    if fold(item) not in in_flight_items(vcs, topic):
        return None
    kept = [
        work
        for root in (WORK_REFUSED_PREFIX, WORK_FAILED_PREFIX)
        for work in _work_named(
            vcs, f"{root}{topic}/", f"{root}{topic}/", lambda leaf: rework_item_from_leaf(leaf)[0]
        )
        if fold(work.item) == fold(item)
    ]
    if not kept:
        return None
    newest = max(kept, key=lambda work: (_newest_at(vcs, work.branch), work.item, work.branch))
    return ReworkStart(newest.branch, vcs.ref_sha(newest.branch))


def _work_named(
    vcs: VaultVcs, listed: str, strip: str, read_item: Callable[[str], str]
) -> list[ClaimName]:
    """The branches under ``listed`` whose name, less ``strip``, ``read_item`` reads as an item.

    A branch whose name is not a work item is skipped.
    """
    named: list[ClaimName] = []
    for branch, _tip in vcs.list_branch_tips(listed):
        try:
            named.append(ClaimName(parse_work_item(read_item(branch.removeprefix(strip))), branch))
        except (KnoticaError, ValueError):
            continue
    return named


def _by_branch(work: ClaimName) -> str:
    return work.branch


def _newest_at(vcs: VaultVcs, branch: str) -> datetime:
    """The committer time of ``branch``'s tip, in UTC."""
    written = vcs.tip_committer_iso(branch)
    if written is None:
        raise GitError(f"the tip of branch {branch!r} cannot be read")
    return datetime.fromisoformat(written).astimezone(UTC)


def _holder(vcs: VaultVcs, open_claim: ClaimName) -> ClaimHolder:
    work = vcs.branch_work(open_claim.branch)
    return holder_of(work.first_principal, work.newest_at)


def _held(topic: str, item: WorkItemName, held: Held, holder: ClaimHolder) -> KnoticaError:
    """The ``CLAIM_HELD`` refusal: the item, the open claim's branch and its holder, and the way on."""
    other, branch = held.claim
    standing = f"{branch}, {_holder_clause(holder)}"
    if held.collision is Collision.SAME:
        because = f"the item already has an open claim on {standing}"
        if other != item:
            because += " (names that differ only in letter case name one item)"
        fix = (
            "If that claim is this session's own work, or was kept open for a later session, "
            f"continue it: pass candidate={branch} to write_page and name work_item={other} when "
            "you end. Otherwise choose another item; begin recommends one."
        )
    else:
        because = (
            f"git cannot hold one branch under another's name, and the open claim of {other} "
            f"is on {standing}"
        )
        fix = (
            "Choose a work_item that is not a path-prefix of the open claim's name and does not "
            f"start with it, or continue that claim: pass candidate={branch} to write_page and "
            f"name work_item={other} when you end."
        )
    return KnoticaError(
        ErrorCode.CLAIM_HELD,
        f"claim of {item} on {topic} failed because {because}.",
        fix,
    )


def _holder_clause(holder: ClaimHolder) -> str:
    """Who holds a claim as far as git shows, in words."""
    if holder.newest_at is None:
        return "which holds no commit yet, so git shows no holder"
    first = (
        f"{holder.principal.kind}:{holder.principal.id}"
        if holder.principal is not None
        else "no recorded principal"
    )
    return f"first committed by {first}, last commit {holder.newest_at.strftime(ENTRY_AT_FORMAT)}"
