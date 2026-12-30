"""What the source gate leaves of a refused source: its diff, its branch, its stamp.

A refused source candidate is kept on ``loop/x/<topic>/source-<id8>``. The gate
(:mod:`knotica.core.source_gate`) decides; this module does the keeping, in the one order
:func:`keep_refused_source` holds: the rename to the kept name, the per-question dilution
diff on that branch, the stamp on the suggestion, and the prune of older kept branches.

Loop-side, like the gate: it reaches into the :class:`~knotica.core.loop.LoopRunner`
that drives the cycle, and each function expects the caller's mutation span.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from knotica.core.best_effort import best_effort
from knotica.core.branch_namespaces import (
    _SOURCE_INFIX,
    CANDIDATE_BRANCH_PREFIX,
    QUARANTINE_BRANCH_PREFIX,
    RESULT_BRANCH_PREFIX,
    _parse_candidate_branch,
    quarantine_branch_name,
    rework_item_from_leaf,
    set_aside_branch_name,
)
from knotica.core.candidate_gate import gate_principal
from knotica.core.content_gate import Kept, Refusal, require_default_checkout
from knotica.core.content_verdict import SOURCE_REFUSED, ReadBefore, refused_title
from knotica.core.gate_inputs import INPUTS_KEY, REFUSAL_REASON_KEY, capture_floor_inputs
from knotica.core.gate_inputs import capture as capture_gate_inputs
from knotica.core.loop_state import loop_records
from knotica.core.operation_classes import TransactionOperation
from knotica.core.records import parse_suggestions_jsonl
from knotica.core.transaction import VaultTransaction

if TYPE_CHECKING:
    from knotica.core.gate_inputs import GateInputs
    from knotica.core.loop import EvalOutcome, LoopRunner
    from knotica.core.loop_state import LoopState

#: Where a refused candidate's bounded per-question dilution diff is committed on
#: its quarantine branch (mirrors the per-topic ``.knotica/`` placement of gaps
#: and suggestions).
_QUARANTINE_DIFF_DIR = ".knotica/quarantine"

#: Quarantine branches kept per topic, those of the source just refused and the newest
#: others (mirrors ``_prune_result_branches``). A source whose evaluation failed is not
#: among them.
_QUARANTINE_KEEP = 5

#: How the prune reads the candidate back from the loop's record of a refusal.
_REFUSED_CANDIDATE = re.compile(rf"{SOURCE_REFUSED} {CANDIDATE_BRANCH_PREFIX}(\S+)")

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


def keep_refused_source(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    sha: str,
    refusal: Refusal,
    outcome: "EvalOutcome | None",
    *,
    suggestion_id: str | None,
    regressed: tuple[dict[str, object], ...] = (),
) -> Kept:
    """Keep the refused source on its quarantine branch and stamp why, in one span.

    Renames ``loop/c/<topic>/source-<id8>`` -> ``loop/x/<topic>/source-<id8>``
    (kept, invisible to the ``loop/c/`` scan), stamps a ``refused``
    ``gate_outcome`` on its suggestion when there is one, and prunes older quarantine
    branches. ``outcome`` is ``None`` when no evaluation gave a reading; ``regressed`` are the
    questions a worse one lost.

    When the stamp cannot be committed the rename is undone: the source waits at its candidate
    name, and the next pass takes it up again.
    """
    topic, id8 = _parse_candidate_branch(branch)
    worse = refusal.reason == "worse"
    detail = refusal.detail
    # One atomic span brackets the whole refusal git sequence (rename ->
    # quarantine-diff commit -> gate-outcome commit -> prune) so a concurrent pass
    # cannot interleave its checkout/merge and misroute the load-bearing commits.
    # Called by the gate, it nests in the gate's span.
    with runner._mutation_span():
        _drop_unmerged_result(runner, sha)
        kept = quarantine_refused_source(runner, branch, topic, id8)
        if worse:
            commit_quarantine_diff(runner, kept.name, topic, id8, regressed)
        # The diff commit above briefly checked out the quarantine branch; verify
        # the checkout is back on default before the load-bearing record commit so
        # a failed restore fails loud rather than misrouting the commit onto loop/x.
        require_default_checkout(runner)
        if suggestion_id is not None:
            stamp = _refused_outcome(
                runner, state, topic, kept.name, replace(refusal, detail=detail), outcome, regressed
            )
            try:
                _stamp_refused(runner, topic, suggestion_id, stamp)
            except BaseException:
                put_back_source(runner, kept, branch, sha)
                raise
        prune_quarantine_branches(runner, kept)
    error = None if worse else f"{refusal.reason}: {detail}"
    why = "" if error is None else f" ({error})"
    return Kept(
        name=kept.name,
        title=refused_title(refusal.reason, branch),
        error=error,
        message=f"source refused{why}; quarantined at {kept.name}",
    )


def _refused_outcome(
    runner: "LoopRunner",
    state: "LoopState",
    topic: str,
    quarantine: str,
    refusal: Refusal,
    outcome: "EvalOutcome | None",
    regressed: tuple[dict[str, object], ...],
) -> dict[str, object]:
    """The ``gate_outcome`` a refusal stamps on the source's suggestion.

    A refusal by reading is stamped with the comparison's inputs, and one by the floors with
    those of their verdict: each can be given again while its own hold. Neither holds what
    decided any other ending, so after one of those a new submission always runs the gate. So
    does one after a worse reading that an earlier pass took: what it was compared under is not
    known any more.
    """
    from knotica.core.gapfill import GATE_VERDICT_REFUSED

    worse = refusal.reason == "worse"
    named = refusal.reason.replace("_", " ")
    stamp: dict[str, object] = {
        "verdict": GATE_VERDICT_REFUSED,
        REFUSAL_REASON_KEY: refusal.reason,
        "scalar": None if outcome is None else float(outcome.scalar),
        "baseline_scalar": None if outcome is None else float(state.baseline_scalar or 0.0),
        "ref": quarantine,
        "reason": refusal.sentence or (refusal.detail if worse else f"{named}: {refusal.detail}"),
        "regressed_questions": list(regressed),
    }
    if worse and not isinstance(outcome, ReadBefore):
        # The quarantine ref, not the evaluated tip: the diff commit already
        # landed there, and that ref is what a rework resumes from.
        stamp[INPUTS_KEY] = verdict_inputs(runner, topic, quarantine, state).to_dict()
    elif refusal.reason == "floors_failed":
        floors = capture_floor_inputs(runner._vcs, topic, quarantine)
        if floors is not None:
            stamp[INPUTS_KEY] = floors.to_dict()
    return stamp


def _stamp_refused(
    runner: "LoopRunner", topic: str, suggestion_id: str, gate_outcome: dict[str, object]
) -> None:
    from knotica.core.gapfill import GATE_VERDICT_REFUSED, apply_gate_outcome

    apply_gate_outcome(
        runner._store,
        runner._root,
        topic,
        suggestion_id,
        verdict=GATE_VERDICT_REFUSED,
        gate_outcome=gate_outcome,
        principal=gate_principal(runner.principal),
    )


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

    A source whose suggestion says its evaluation failed is neither counted nor dropped: that
    says nothing about the source. A name set aside holds an older version of one, and counts.
    While the suggestions cannot be read, nothing is dropped.

    Best-effort. Neither branch of ``refused`` is dropped: the refusal that made them would
    lose the commits it has just kept. The others count by when their source was last refused,
    a name set aside with its source, and not by their tip: a source re-opened and submitted
    unchanged is refused at an old one. Between names of one refusal, and for a source whose
    refusal is not found in the loop's records, the tip's date decides.
    """
    spared = {name for name in (refused.name, refused.set_aside) if name is not None}
    prefix = f"{refused.name.rpartition('/')[0]}/"
    with best_effort():
        uncounted = _kept_without_counting(runner, prefix)
        refusals = _last_refusals(runner)
        others = []
        for name, sha in runner._vcs.list_branch_tips(prefix):
            if name not in spared | uncounted:
                tip_date = runner._vcs.commit_timestamp(sha)
                refused_at, order = refusals.get(_source_of(name), (tip_date, -1))
                others.append((refused_at, order, tip_date, name))
        others.sort(reverse=True)
        for *_when, name in others[keep - len(spared - uncounted) :]:
            runner._safe_delete_branch(name)


def _kept_without_counting(runner: "LoopRunner", prefix: str) -> set[str]:
    """The kept names under ``prefix`` of the sources whose evaluation failed, as of now.

    Raises when the topic's suggestions cannot be read.
    """
    from knotica.core.gapfill.queue_io import suggestions_path

    topic = prefix.removeprefix(QUARANTINE_BRANCH_PREFIX).rstrip("/")
    path = suggestions_path(topic)
    if not runner._store.exists(path):
        return set()
    return {
        quarantine_branch_name(topic, record.suggestion_id)
        for record in parse_suggestions_jsonl(runner._store.read_text(path))
        if (record.gate_outcome or {}).get(REFUSAL_REASON_KEY) == "evaluation_failed"
    }


def _last_refusals(runner: "LoopRunner") -> dict[str, tuple[int, int]]:
    """When each source was last refused, by its kept name, from the loop's own records.

    The time is in seconds, so the record's place in the history follows it: two refusals of
    one second still have an order.
    """
    records = loop_records(runner._vcs, runner._topic, _LOOP_RECORDS_READ)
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


def _quarantine_diff_path(topic: str, id8: str) -> str:
    """Vault-relative path of a refused candidate's diff artifact on its branch."""
    return f"{topic}/{_QUARANTINE_DIFF_DIR}/{_SOURCE_INFIX}{id8}.json"


def _drop_unmerged_result(runner: "LoopRunner", sha: str) -> None:
    """Delete the refused candidate's result branch, unless the default branch holds it."""
    result_branch = f"{RESULT_BRANCH_PREFIX}{sha[:12]}"
    with runner._mutation_span():
        if not runner._vcs.is_ancestor(result_branch, "HEAD"):
            runner._safe_delete_branch(result_branch)


def verdict_inputs(
    runner: "LoopRunner", topic: str, tree_ref: str, state: "LoopState"
) -> "GateInputs":
    """Fingerprint what this verdict was computed from, for the replay check.

    Stamped into the ``gate_outcome`` alongside the verdict so a later submit
    can tell "the same question, already answered" from "a different question
    wearing the same suggestion id" -- see :mod:`knotica.core.gate_inputs`.

    ``tree_ref`` is **the ref where this candidate's work comes to rest**, not
    necessarily the tip that was evaluated, because the comparison it has to
    survive is against whatever a later submit will find. On a refusal those
    two differ: :func:`commit_quarantine_diff` adds the dilution artifact to
    the quarantine branch after the rename, so
    stamping the evaluated tip would guarantee a mismatch against the very ref a
    resume branches from -- an untouched candidate would re-evaluate on every
    submit and the idempotency guard would be gone. Resolved to a git *tree* so a
    rewrite landing identical bytes still compares equal.

    Best-effort: a component that cannot be read becomes ``None``, which
    :meth:`GateInputs.diff` treats as grounds to re-evaluate, never as sameness.
    """
    tree: str | None = None
    with best_effort():
        tree = runner._vcs.ref_sha(f"{tree_ref}^{{tree}}")
    return capture_gate_inputs(
        runner._store,
        topic,
        candidate_tree_sha=tree,
        baseline_scalar=state.baseline_scalar,
    )
