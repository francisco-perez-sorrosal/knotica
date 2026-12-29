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
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from knotica.core.best_effort import best_effort
from knotica.core.branch_namespaces import (
    _SOURCE_INFIX,
    CANDIDATE_BRANCH_PREFIX,
    QUARANTINE_BRANCH_PREFIX,
    quarantine_branch_name,
    rework_item_from_leaf,
    set_aside_branch_name,
)
from knotica.core.candidate_gate import gate_principal
from knotica.core.loop_state import LoopDecision, LoopStage, loop_state_path, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.transaction import VaultTransaction

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopRunner
    from knotica.core.loop_state import LoopState

#: Where a refused candidate's bounded per-question dilution diff is committed on
#: its quarantine branch (mirrors the per-topic ``.knotica/`` placement of gaps
#: and suggestions).
_QUARANTINE_DIFF_DIR = ".knotica/quarantine"

#: Quarantine branches kept per topic, those of the source just refused and the newest
#: others (mirrors ``_prune_result_branches``).
_QUARANTINE_KEEP = 5

#: How the loop's record of a refusal begins, and how the prune reads its candidate back.
_REFUSED_TITLE = "source refused"
_REFUSED_CANDIDATE = re.compile(rf"{_REFUSED_TITLE} {CANDIDATE_BRANCH_PREFIX}(\S+)")

#: The newest records of the loop's state the prune looks for refusals in. A pass writes a few,
#: so five kept sources lie well within it; one refused earlier still counts by its tip's date.
_LOOP_RECORDS_READ = 1000


@dataclass(frozen=True)
class KeptSource:
    """The branches one refusal leaves a source on.

    ``name`` holds what was refused; ``set_aside`` the older tip it does not contain, if any.
    ``older`` is the tip ``name`` held before this refusal, contained or not.
    """

    name: str
    set_aside: str | None = None
    older: str | None = None


def quarantine_refused_source(
    runner: "LoopRunner", branch: str, topic: str, id8: str
) -> KeptSource:
    """Rename the refused candidate ``branch`` to its kept name, dropping no commit.

    An earlier refusal of the same source still holds that name. The name moves forward
    when ``branch`` contains its tip; otherwise that tip is first set aside, so the forced
    rename leaves every commit on a branch.

    Raises ``GitError``, with nothing moved, when ``branch`` is gone: another pass has ended
    the source.
    """
    kept = quarantine_branch_name(topic, id8)
    older: str | None = None
    set_aside: str | None = None
    vcs = runner._vcs
    with runner._mutation_span():
        # A missing ref contains nothing, so without this the kept tip would be set aside again,
        # under a second name that takes the place of another kept source.
        refused = vcs.ref_sha(f"refs/heads/{branch}")
        if vcs.branch_exists(kept):
            older = vcs.ref_sha(kept)
            if not vcs.is_ancestor(older, refused):
                set_aside = set_aside_branch_name(kept, older)
                # A pass that was killed here already set it aside.
                if not vcs.is_ancestor(older, set_aside):
                    vcs.create_branch(set_aside, older)
        vcs.publish_branch(branch, kept, force=True)
    return KeptSource(kept, set_aside, older)


def put_back_source(runner: "LoopRunner", kept: KeptSource, branch: str, sha: str) -> None:
    """Undo :func:`quarantine_refused_source`: ``branch`` waits at ``sha`` as before the refusal.

    For a refusal git would not record. A dilution diff already committed on the kept name goes
    with it; the next refusal writes it again.
    """
    # The candidate's name first, and the older tip's own name last: no commit is ever on none.
    with runner._mutation_span():
        runner._vcs.create_branch(branch, sha)
        runner._safe_delete_branch(kept.name)
        if kept.older is not None:
            runner._vcs.create_branch(kept.name, kept.older)
        if kept.set_aside is not None:
            runner._safe_delete_branch(kept.set_aside)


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
    runner: "LoopRunner", refused: KeptSource, *, keep: int = _QUARANTINE_KEEP
) -> None:
    """Keep the branches of ``refused`` and the last refused others of its topic, ``keep`` in all.

    Best-effort. Neither branch of ``refused`` is dropped: the refusal that made them would
    lose the commits it has just kept. The others count by when their source was last refused,
    a name set aside with its source, and not by their tip: a source re-opened and submitted
    unchanged is refused at an old one. Between names of one refusal, and for a source whose
    refusal is not found in the loop's records, the tip's date decides.
    """
    spared = {name for name in (refused.name, refused.set_aside) if name is not None}
    prefix = f"{refused.name.rpartition('/')[0]}/"
    with best_effort():
        refusals = _last_refusals(runner)
        others = []
        for name, sha in runner._vcs.list_branch_tips(prefix):
            if name not in spared:
                tip_date = runner._vcs.commit_timestamp(sha)
                refused_at, order = refusals.get(_source_of(name), (tip_date, -1))
                others.append((refused_at, order, tip_date, name))
        others.sort(reverse=True)
        for *_when, name in others[keep - len(spared) :]:
            runner._safe_delete_branch(name)


def _last_refusals(runner: "LoopRunner") -> dict[str, tuple[int, int]]:
    """When each source was last refused, by its kept name, from the loop's own records.

    The time is in seconds, so the record's place in the history follows it: two refusals of
    one second still have an order.
    """
    records = runner._vcs.topic_log([loop_state_path(runner._topic)], _LOOP_RECORDS_READ)
    refusals: dict[str, tuple[int, int]] = {}
    for order, record in enumerate(reversed(records)):
        refused = _REFUSED_CANDIDATE.search(record.subject)
        if refused is not None:
            kept = f"{QUARANTINE_BRANCH_PREFIX}{refused.group(1)}"
            refusals[kept] = (int(record.committed_at.timestamp()), order)
    return refusals


def _source_of(name: str) -> str:
    """The kept name of the source ``name`` holds a tip of: its own, or the one it was set aside from."""
    try:
        return rework_item_from_leaf(name)[0]
    except ValueError:
        return name


def record_refusal_state(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    outcome: "EvalOutcome | None",
    *,
    error: str | None = None,
) -> None:
    """Record the refused cycle in loop-state; ``error`` is why, when its reading is not.

    The candidate's cursor goes with its name, so the same commit published again under that
    name is judged again. ``outcome`` is ``None`` when no evaluation gave a reading, and the
    last reading then stays as it was.
    """
    reading: dict[str, object] = {}
    note = ""
    if outcome is not None:
        reading = {
            "last_scalar": float(outcome.scalar),
            "last_generation": int(outcome.generation),
            "last_harness_version": outcome.harness_version,
        }
        note = f" scalar={outcome.scalar:.4f}"
    cursors = {name: tip for name, tip in state.cursors.items() if name != branch}
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                **reading,
                "last_decision": LoopDecision.fail,
                "candidate_branch": None,
                "candidate_sha": None,
                "last_error": error,
                "cursors": cursors,
            }
        ),
        title=f"{_REFUSED_TITLE} {branch}{note}",
        # A refusal is the gate's verdict, recorded as ``_discard`` records its own.
        principal=gate_principal(runner.principal),
    )


def _quarantine_diff_path(topic: str, id8: str) -> str:
    """Vault-relative path of a refused candidate's diff artifact on its branch."""
    return f"{topic}/{_QUARANTINE_DIFF_DIR}/{_SOURCE_INFIX}{id8}.json"
