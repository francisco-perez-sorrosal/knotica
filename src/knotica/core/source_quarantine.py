"""What the source gate leaves of a refused source: its diff, its branch, its record.

A refused source candidate is kept on ``loop/x/<topic>/source-<id8>``. The gate
(:mod:`knotica.core.source_gate`) decides; this module does the keeping: the rename
to the kept name, the per-question dilution diff on that branch, the prune of older
kept branches, and the failed cycle in loop-state.

Loop-side, like the gate: it reaches into the :class:`~knotica.core.loop.LoopRunner`
that drives the cycle, and each function expects the caller's mutation span.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from knotica.core.best_effort import best_effort
from knotica.core.branch_namespaces import (
    _SOURCE_INFIX,
    quarantine_branch_name,
    set_aside_branch_name,
)
from knotica.core.candidate_gate import gate_principal
from knotica.core.loop_state import LoopDecision, LoopStage, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.transaction import VaultTransaction

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopRunner
    from knotica.core.loop_state import LoopState

#: Where a refused candidate's bounded per-question dilution diff is committed on
#: its quarantine branch (mirrors the per-topic ``.knotica/`` placement of gaps
#: and suggestions).
_QUARANTINE_DIFF_DIR = ".knotica/quarantine"

#: Quarantine branches kept per topic, the one just refused and the newest others
#: (mirrors ``_prune_result_branches``).
_QUARANTINE_KEEP = 5


def quarantine_refused_source(runner: "LoopRunner", branch: str, topic: str, id8: str) -> str:
    """Rename the refused candidate ``branch`` to its kept name, dropping no commit.

    An earlier refusal of the same source still holds that name. The name moves forward
    when ``branch`` contains its tip; otherwise that tip is first set aside, so the forced
    rename leaves every commit on a branch. Returns the kept name.
    """
    kept = quarantine_branch_name(topic, id8)
    vcs = runner._vcs
    with runner._mutation_span():
        if vcs.branch_exists(kept):
            older = vcs.ref_sha(kept)
            aside = set_aside_branch_name(kept, older)
            # A pass that was killed here already set it aside.
            if not (vcs.is_ancestor(older, branch) or vcs.is_ancestor(older, aside)):
                vcs.create_branch(aside, older)
        vcs.publish_branch(branch, kept, force=True)
    return kept


def commit_quarantine_diff(
    runner: "LoopRunner",
    quarantine: str,
    topic: str,
    id8: str,
    regressed: tuple[dict[str, object], ...],
) -> None:
    """Best-effort: commit the per-question dilution diff onto the quarantine branch.

    The gate runs loop-side on the live vault (like ``_keep``), so committing an
    artifact onto a branch other than the checked-out default means briefly
    checking that branch out and restoring the default afterwards.

    The **artifact write** is best-effort -- a failure never fails the refusal,
    whose load-bearing outcomes (the rename, the ``gate_outcome`` stamp, the
    prune) have their own commits. The **restore is not**: it runs in a
    ``finally`` and is deliberately un-swallowed, because the caller's next
    action is a ``gate_outcome`` commit onto whichever branch is checked out. A
    restore failure raises here, failing the cycle visibly, rather than leaving
    the checkout stranded on the quarantine branch and silently misrouting that
    load-bearing commit. Relies on the loop being the single writer during its
    cycle -- the same assumption ``_keep``'s own checkout+merge already makes.
    """
    default = runner._vcs.default_branch()
    if runner._vcs.current_branch() != default:
        # Only operate from a known-default checkout; never risk stranding the
        # live tree on a non-default branch we were not the one to switch to.
        return
    try:
        # The artifact write is best-effort; the checkout RESTORE in the
        # ``finally`` is deliberately outside it and stays un-swallowed.
        with best_effort():
            runner._vcs.checkout_branch(quarantine)
            body = (
                json.dumps(
                    {
                        "topic": topic,
                        "candidate": f"{_SOURCE_INFIX}{id8}",
                        "regressed_questions": list(regressed),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
            with VaultTransaction(
                runner._store,
                runner._root,
                TransactionOperation.QUARANTINE_RECORD,
                topic,
                f"quarantine diff {id8}",
                principal=gate_principal(runner.principal),
            ) as txn:
                txn.write(_quarantine_diff_path(topic, id8), body)
    finally:
        # Un-swallowed by design: a failure to return to the default branch must
        # surface, not be masked into a wrong-branch gate-outcome commit.
        runner._vcs.checkout_branch(default)


def prune_quarantine_branches(
    runner: "LoopRunner", refused: str, *, keep: int = _QUARANTINE_KEEP
) -> None:
    """Keep ``refused`` and the ``keep - 1`` newest others of its topic (best-effort).

    A name set aside counts like any other. ``refused`` is never dropped, however old its
    tip: the diff commit that would date it now is itself best-effort.
    """
    prefix = f"{refused.rpartition('/')[0]}/"
    with best_effort():
        others = [
            (runner._vcs.commit_timestamp(sha), name)
            for name, sha in runner._vcs.list_branch_tips(prefix)
            if name != refused
        ]
        others.sort(reverse=True)
        for _timestamp, name in others[keep - 1 :]:
            runner._safe_delete_branch(name)


def record_refusal_state(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    outcome: "EvalOutcome",
    *,
    error: str | None = None,
) -> None:
    """Record the refused cycle in loop-state; ``error`` is why, when its reading is not.

    The candidate's cursor goes with its name, so the same commit published again under that
    name is judged again.
    """
    cursors = {name: tip for name, tip in state.cursors.items() if name != branch}
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_scalar": float(outcome.scalar),
                "last_generation": int(outcome.generation),
                "last_harness_version": outcome.harness_version,
                "last_decision": LoopDecision.fail,
                "candidate_branch": None,
                "candidate_sha": None,
                "last_error": error,
                "cursors": cursors,
            }
        ),
        title=f"source refused {branch} scalar={outcome.scalar:.4f}",
        # A refusal is the gate's verdict, recorded as ``_discard`` records its own.
        principal=gate_principal(runner.principal),
    )


def _quarantine_diff_path(topic: str, id8: str) -> str:
    """Vault-relative path of a refused candidate's diff artifact on its branch."""
    return f"{topic}/{_QUARANTINE_DIFF_DIR}/{_SOURCE_INFIX}{id8}.json"
