"""A session's claim on a work item: the branch no second claim can take, and its own copy.

``decide_claim`` is the whole decision, over names alone: either the item may start (its branch,
and the commit it starts from) or an open claim already holds it, because that claim's branch has
the same name once letter case is folded or because git cannot keep one branch under another's
name. ``claim`` reads what the decision needs and answers it. Git's own refusal to create a
branch that exists stands behind the decision as the second guard against two processes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, NamedTuple

from knotica.core import writer_floor
from knotica.core.branch_namespaces import WORK_CLAIM_PREFIX, claim_branch
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.operations.hot_write import held_topic, parse_mode
from knotica.core.progress_journal import ENTRY_AT_FORMAT
from knotica.core.session.work_item import (
    ClaimHandle,
    ClaimHolder,
    Collision,
    WorkItemName,
    claims_collide,
    holder_of,
    parse_work_item,
)
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = ["ClaimName", "Held", "Start", "claim", "decide_claim"]


class ClaimName(NamedTuple):
    """An open claim as its branch's name reads."""

    item: WorkItemName
    branch: str


@dataclass(frozen=True)
class Start:
    """No open claim stands in the way: the claim to make and the commit it starts from."""

    candidate: ClaimHandle
    base_commit: str


@dataclass(frozen=True)
class Held:
    """An open claim stands in the way, and why."""

    claim: ClaimName
    collision: Collision


def decide_claim(
    topic: str, item: WorkItemName, open_claims: Iterable[ClaimName], default_tip: str
) -> Start | Held:
    """Whether ``item`` may be claimed beside ``open_claims``, and from where.

    The first open claim, in the order given, that cannot sit beside ``item`` is the one named.
    """
    for open_claim in open_claims:
        collision = claims_collide(item, open_claim.item)
        if collision is not None:
            return Held(open_claim, collision)
    return Start(ClaimHandle(claim_branch(topic, item)), default_tip)


def claim(
    store: VaultStore, vault_root: str | PurePath, topic: str, work_item: str, *, mode: str
) -> dict[str, Any]:
    """Answer the claim of ``work_item`` on ``topic``; ``dry-run`` writes nothing.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose work item is claimed.
        work_item: 1 to 64 of letters, digits and ``.``, ``_``, ``/``, ``-``, and a name a
            branch can carry.
        mode: ``dry-run`` answers the claim it would make; ``apply`` is not built yet.

    Returns:
        A success envelope ``{topic, mode, work_item, candidate, base_commit, restored_from,
        notes}``: ``candidate`` is the claim's handle, ``base_commit`` the commit it starts from.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another mode or a name that is not a work item;
            ``TOPIC_NOT_FOUND``; ``WRITER_FLOOR``; ``CLAIM_HELD`` when an open claim holds the
            item or a name that cannot lie beside the item's. Each refusal comes before
            anything is written.
    """
    asked = parse_mode(mode)
    item = parse_work_item(work_item)
    name = held_topic(store, topic)
    vcs = VaultVcs(vault_root)
    writer_floor.admit(vcs.root)
    decision = decide_claim(name, item, _open_claims(vcs, name), vcs.ref_sha(vcs.default_branch()))
    if isinstance(decision, Held):
        raise _held(name, item, decision, _holder(vcs, decision.claim))
    if asked == "apply":
        raise NotImplementedError("the claim's apply path is not built")
    return ok(
        {
            "topic": name,
            "mode": asked,
            "work_item": item,
            "candidate": decision.candidate,
            "base_commit": decision.base_commit,
            "restored_from": None,
            "notes": [],
        }
    )


def _open_claims(vcs: VaultVcs, topic: str) -> list[ClaimName]:
    """Every open claim of ``topic``, read by name: no cap, no commit read.

    A branch under the topic's claim root whose name is not a work item is skipped.
    """
    prefix = f"{WORK_CLAIM_PREFIX}{topic}/"
    claims: list[ClaimName] = []
    for branch, _tip in vcs.list_branch_tips(prefix):
        try:
            claims.append(ClaimName(parse_work_item(branch.removeprefix(prefix)), branch))
        except KnoticaError:
            continue
    return claims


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
