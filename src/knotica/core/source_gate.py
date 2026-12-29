"""Source-candidate gate -- classify by branch name, merge or quarantine.

A ``source`` candidate is a discovered source that an approved gap-fill
suggestion was ingested into, published (by :mod:`knotica.core.source_ingest`)
at ``loop/c/<topic>/source-<id8>``. Any other ``loop/c/*`` tip is a ``prompt``
candidate -- today's arena / keep / discard flow. The loop's
``_process_candidate`` reads a candidate's kind from its branch name alone (a
pure function of the name, no persisted cross-call state -- dec-004) and, for a
source candidate, delegates here instead of falling through to the prompt path.

Two outcomes, and one hard rule between them:

* **pass** (scalar holds the baseline) -- the source closed its gap without
  regressing other answers: merge it onto the default branch and auto-advance
  the linked suggestion ``approved -> ingested`` with a ``merged``
  ``gate_outcome``.
* **refuse** -- the scalar regressed (the source diluted the wiki), or the source
  cannot be merged: it conflicts with the default branch, shares no history with
  it, or changes what the merge guard protects. The candidate branch is *renamed*
  (never deleted) to ``loop/x/<topic>/source-<id8>``; the suggestion stays
  ``approved`` (re-workable) and gains a ``refused`` ``gate_outcome`` that names
  the reason. A regressed source also keeps a bounded per-question dilution diff.
  ``loop/x/*`` is pruned to the newest five per topic.
* **never the arena.** A content-dilution regression is not prompt-fixable, and
  racing prompt variants against it risks a variant that *masks* the dilution --
  the reward-hacking hazard the autoresearch defenses exclude. The arena heals
  prompt regressions only; a source candidate never enters it.

This module is loop-side: it reaches into the :class:`~knotica.core.loop.LoopRunner`
that drives a cycle (its git surface and store) and the candidate gate's merge steps rather
than re-implementing them, which is the whole point of the extraction -- keeping
the source-gate logic out of the already-large ``loop.py`` (td-008) without
duplicating its merge choreography. ``gapfill`` is imported lazily inside the
functions that need it, mirroring ``loop.py``'s own discipline.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

# Branch-name literals + classify/parse helpers come from the single source of
# truth (:mod:`knotica.core.branch_namespaces`); this module re-exports
# ``QUARANTINE_BRANCH_PREFIX``/``classify_candidate``/``suggestion_id_from_branch``
# for its historical callers.
from knotica.core.branch_namespaces import (
    QUARANTINE_BRANCH_PREFIX,
    RESULT_BRANCH_PREFIX,
    _parse_candidate_branch,
    classify_candidate,
    suggestion_id_from_branch,
)
from knotica.core.autonomy import Acting, refuse_if_switched_off
from knotica.core.best_effort import best_effort
from knotica.core.candidate_gate import (
    CannotMerge,
    Merged,
    bring_result_home,
    gate_principal,
    merge_or_abort,
    record_kept,
)
from knotica.core.comparison import Member, passes
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gate_inputs import INPUTS_KEY, REFUSAL_REASON_KEY
from knotica.core.gate_inputs import capture as capture_gate_inputs
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    empty_loop_state,
    read_loop_state,
    verdict_against,
    write_loop_state,
)
from knotica.core.metrics import metrics_path
from knotica.core.source_quarantine import (
    commit_quarantine_diff,
    prune_quarantine_branches,
    quarantine_refused_source,
    record_refusal_state,
)
from knotica.core.vcs import GitError

if TYPE_CHECKING:
    from knotica.core.gate_inputs import GateInputs, RefusalReason
    from knotica.core.loop import EvalOutcome, LoopRunner
    from knotica.core.loop_state import LoopState

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "QUARANTINE_BRANCH_PREFIX",
    "classify_candidate",
    "gate_source_candidate",
    "handle_source_pass",
    "handle_source_refuse",
    "holds_the_baseline",
    "require_default_checkout",
    "suggestion_id_from_branch",
]

#: Bounded top-N per-question dilution rows carried on a refusal (agent-pagination
#: cap -- the full manifest is the pointer target).
_MAX_REGRESSED_QUESTIONS = 10

#: Mirrors :mod:`knotica.evals.golden`'s own (private, unexported) constant --
#: a fixed vault-layout literal, not shared logic, so a small local
#: redeclaration is preferable to reaching into another module's private
#: surface (the same precedent :mod:`knotica.core.source_ingest` sets for
#: ``_SOURCES_DIR``).
_SCHEMA_OVERLAY_FILENAME = "SCHEMA.md"

#: Where an evaluation writes one folder for each generation, within the topic.
_EVAL_RUNS_DIR = ".knotica/eval-runs"


def gate_source_candidate(
    runner: "LoopRunner",
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
) -> LoopCycleResult:
    """Gate one already-evaluated source candidate: merge on pass, quarantine on fail.

    The single delegation entry ``loop.py``'s ``_process_candidate`` calls. A
    source candidate is **never** routed through the arena on either outcome --
    that is the load-bearing reward-hacking guard.

    A person may set the baseline by hand while the candidate evaluates, so the gate
    reads the stored state under the lock and decides against that; the merge or the
    quarantine records inside the same span. The trainset grower may call a model for
    minutes and runs after it.
    """
    topic, _id8 = _parse_candidate_branch(branch)
    with runner._mutation_span():
        # The span acted for the runner's topic; the merge or the quarantine and the stamp
        # that follow change the candidate's, whose switch is its own.
        refuse_if_switched_off(runner._vcs, Acting(runner.principal, topic))
        stored_now = read_loop_state(runner._store, runner._topic) or empty_loop_state(
            runner._topic
        )
        if not holds_the_baseline(runner, stored_now, outcome):
            return handle_source_refuse(runner, stored_now, branch, sha, outcome)
        # The default branch's tip before the merge: what the grower diffs from.
        merge_base = runner._vcs.ref_sha(runner._vcs.default_ref())
        result = handle_source_pass(runner, stored_now, branch, sha, outcome)
    if result.decision is not LoopDecision.pass_:
        return result
    _grow_trainset_from_merge(runner, topic, merge_base, runner._vcs.head_sha())
    return result


def holds_the_baseline(runner: "LoopRunner", stored: "LoopState", outcome: "EvalOutcome") -> bool:
    """Whether the source's reading is not worse than the stored baseline.

    Any reading is compared, whatever its instrument: unlike the prompt candidate's gate,
    this one has never exempted a reading taken under another instrument than the
    baseline's. The golden set in force is read here, inside the span that decides, so the
    band's applicability is judged on it; a baseline that is cleared compares as zero.
    """
    verdict = verdict_against(
        Member.SOURCE_CANDIDATE_GATE,
        stored,
        reading=float(outcome.scalar),
        reference=float(stored.baseline_scalar or 0.0),
        golden_in_force=runner._golden_manifest_sha(),
    )
    return passes(Member.SOURCE_CANDIDATE_GATE, verdict)


def handle_source_pass(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
) -> LoopCycleResult:
    """Merge a passing source candidate; auto-advance its suggestion to ``ingested``.

    Lands the evaluated tip (:func:`_land`), then stamps the linked suggestion
    ``approved -> ingested`` with a ``merged`` ``gate_outcome``. A source that
    cannot be merged is refused instead, with that reason. The
    suggestion id is resolved *and re-checked for ``approved``* before the
    merge, so neither a missing record nor one another writer moved out of
    ``approved`` (a dismiss cascade, a heal) can leave a merged-but-unstamped
    source behind: ``apply_gate_outcome``'s own status check runs after the
    fast-forward and would refuse too late. The best-effort trainset grower
    (:func:`_grow_trainset_from_merge`) is the caller's to run, once the lock
    is released.
    """
    from knotica.core.gapfill import (
        GATE_VERDICT_MERGED,
        apply_gate_outcome,
        require_gate_mergeable,
    )

    topic, id8 = _parse_candidate_branch(branch)
    suggestion_id = _resolve_suggestion_id(runner, topic, id8)
    # One atomic span brackets the merge and the load-bearing gate-outcome commit
    # so a concurrent pass cannot change the checked-out branch between them
    # (each step below opens its own span, which reuses this one reentrantly).
    with runner._mutation_span():
        # Inside the span so the status the merge is authorized against cannot
        # change between the check and the fast-forward.
        require_gate_mergeable(runner._store, topic, suggestion_id)
        result = _land(runner, state, branch, sha, outcome)
        if isinstance(result, CannotMerge):
            return _keep_refused(runner, state, branch, sha, outcome, result.reason, result.detail)
        # The landing checks out the default branch (or raises); re-verify before
        # the load-bearing record commit so it can never land on the wrong branch.
        require_default_checkout(runner)
        gate_outcome = {
            "verdict": GATE_VERDICT_MERGED,
            "scalar": float(outcome.scalar),
            "baseline_scalar": float(state.baseline_scalar or 0.0),
            "ref": f"{RESULT_BRANCH_PREFIX}{sha[:12]}",
            INPUTS_KEY: _gate_inputs(runner, topic, sha, state).to_dict(),
        }
        apply_gate_outcome(
            runner._store,
            runner._root,
            topic,
            suggestion_id,
            verdict=GATE_VERDICT_MERGED,
            gate_outcome=gate_outcome,
            principal=gate_principal(runner.principal),
        )
    return result


def _land(
    runner: "LoopRunner", state: "LoopState", branch: str, sha: str, outcome: "EvalOutcome"
) -> LoopCycleResult | CannotMerge:
    """Merge the evaluated tip and record the pass, or answer why the source cannot be merged.

    A merge git fails for a cause that says nothing about the source is recorded and raised,
    and the source waits at its candidate name.
    """
    with runner._mutation_span():
        state, result_branch = bring_result_home(runner, state, branch, sha, outcome)
        try:
            merged = _merge_result_or_own_tip(runner, result_branch, sha)
        except GitError as exc:
            raise _merge_not_made(runner, state, branch, exc) from exc
        if isinstance(merged, CannotMerge):
            return merged
        return record_kept(runner, state, branch, sha, outcome, result_branch)


def _merge_result_or_own_tip(
    runner: "LoopRunner", result_branch: str, sha: str
) -> Merged | CannotMerge:
    """Merge the evaluated tip; the source's own tip ``sha`` when the evaluation's files collide.

    Two evaluations that started from one history take the same generation number, so the files
    they write collide whatever the source holds. The result branch then moves to the source's
    own tip, and a page that conflicts as well conflicts there again and is the one named.
    """
    with runner._mutation_span():
        merged = merge_or_abort(runner, result_branch, no_ff=False)
        if isinstance(merged, CannotMerge) and _names_an_evaluation_file(runner._topic, merged):
            runner._safe_delete_branch(result_branch)
            runner._vcs.create_branch(result_branch, sha)
            merged = merge_or_abort(runner, result_branch, no_ff=False)
    return merged


def _names_an_evaluation_file(topic: str, refused: CannotMerge) -> bool:
    """Whether a file an evaluation of ``topic`` writes is among the paths of ``refused``."""
    metrics, runs = metrics_path(topic), f"{topic}/{_EVAL_RUNS_DIR}/"
    return any(path == metrics or path.startswith(runs) for path in refused.paths)


def _merge_not_made(
    runner: "LoopRunner", state: "LoopState", branch: str, cause: GitError
) -> KnoticaError:
    """Record a merge git failed for its own cause; return the error that names it."""
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_decision": LoopDecision.fail,
                "last_error": f"merge of {branch} was not made: {cause}",
            }
        ),
        title=f"merge not made on {branch}",
        principal=runner.principal,
    )
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"merging {branch!r} onto the default branch was not made: {cause}. Nothing was merged; "
        "the candidate branch is untouched and still pending.",
        fix="Clear what git names in the vault. The next loop pass takes the candidate up again.",
    )


def handle_source_refuse(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
) -> LoopCycleResult:
    """Quarantine a regressing source candidate; leave its suggestion re-workable.

    Keeps it as every refused source is kept (:func:`_keep_refused`), with two things only a
    reading gives: a bounded per-question dilution diff committed onto the quarantine branch
    (best-effort), and the inputs of the comparison, for which the refusal can be replayed.
    """
    topic, _id8 = _parse_candidate_branch(branch)
    regressed = _regressed_questions(outcome, topic)
    detail = _refusal_reason(outcome, state, regressed)
    return _keep_refused(runner, state, branch, sha, outcome, "worse", detail, regressed=regressed)


def _keep_refused(
    runner: "LoopRunner",
    state: "LoopState",
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
    reason: "RefusalReason",
    detail: str,
    *,
    regressed: tuple[dict[str, object], ...] = (),
) -> LoopCycleResult:
    """Keep the refused source on its quarantine branch and record why, in one span.

    Renames ``loop/c/<topic>/source-<id8>`` -> ``loop/x/<topic>/source-<id8>``
    (kept, invisible to the ``loop/c/`` scan), stamps a ``refused``
    ``gate_outcome`` on the still-``approved`` suggestion, prunes older quarantine
    branches, and records the failed cycle in loop-state. The candidate is
    **never** raced through the arena.

    A refusal the merge decided is not stamped with the comparison's inputs: they do not hold
    the default branch's state, so a new submission always runs the gate.
    """
    from knotica.core.gapfill import GATE_VERDICT_REFUSED, apply_gate_outcome

    topic, id8 = _parse_candidate_branch(branch)
    suggestion_id = _resolve_suggestion_id(runner, topic, id8)
    worse = reason == "worse"

    # One atomic span brackets the whole refusal git sequence (rename ->
    # quarantine-diff commit -> gate-outcome commit -> prune -> record) so a
    # concurrent pass cannot interleave its checkout/merge and misroute the
    # load-bearing commits. Called by the gate, it nests in the gate's span.
    with runner._mutation_span():
        _drop_unmerged_result(runner, sha)
        quarantine = quarantine_refused_source(runner, branch, topic, id8)
        if worse:
            commit_quarantine_diff(runner, quarantine, topic, id8, regressed)
        # The diff commit above briefly checked out the quarantine branch; verify
        # the checkout is back on default before the load-bearing record commit so
        # a failed restore fails loud rather than misrouting the commit onto loop/x.
        require_default_checkout(runner)
        gate_outcome: dict[str, object] = {
            "verdict": GATE_VERDICT_REFUSED,
            REFUSAL_REASON_KEY: reason,
            "scalar": float(outcome.scalar),
            "baseline_scalar": float(state.baseline_scalar or 0.0),
            "ref": quarantine,
            "reason": detail if worse else f"{reason.replace('_', ' ')}: {detail}",
            "regressed_questions": list(regressed),
        }
        if worse:
            # The quarantine ref, not ``sha``: the diff commit above already
            # landed there, and that ref is what a rework resumes from.
            gate_outcome[INPUTS_KEY] = _gate_inputs(runner, topic, quarantine, state).to_dict()
        apply_gate_outcome(
            runner._store,
            runner._root,
            topic,
            suggestion_id,
            verdict=GATE_VERDICT_REFUSED,
            gate_outcome=gate_outcome,
            principal=gate_principal(runner.principal),
        )
        prune_quarantine_branches(runner, quarantine)
        record_refusal_state(
            runner, state, branch, outcome, error=None if worse else f"{reason}: {detail}"
        )
    why = "" if worse else f" ({reason}: {detail})"
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.fail,
        scalar=float(outcome.scalar),
        message=f"source refused{why}; quarantined at {quarantine}",
    )


def _drop_unmerged_result(runner: "LoopRunner", sha: str) -> None:
    """Delete the refused candidate's result branch, unless the default branch holds it."""
    result_branch = f"{RESULT_BRANCH_PREFIX}{sha[:12]}"
    with runner._mutation_span():
        if not runner._vcs.is_ancestor(result_branch, "HEAD"):
            runner._safe_delete_branch(result_branch)


# ---------------------------------------------------------------------------
# Post-merge trainset grower (best-effort, git-derived page subset)
# ---------------------------------------------------------------------------


def _grow_trainset_from_merge(
    runner: "LoopRunner", topic: str, merge_base: str, merged_head: str
) -> None:
    """Best-effort: seed trainset examples for the pages this merge just landed.

    Restricted to exactly the pages ``changed_paths(merge_base, merged_head)``
    reports and :func:`_is_entity_page_path` accepts -- never a client-reported
    list. Runs loop-side, on the default branch the merge already landed on:
    the interactive content-authoring path (``store_source``/``write_page``)
    never touches an LLM, but when a client's ``source_ingest_submit`` apply
    drives the gate synchronously, this sanctioned loop-side grower runs in
    that same process -- the dec-014 boundary rides on the code path, not on
    which process invoked it. Reuses the same lazily-imported
    ``AnthropicClient``/``WORKER_SNAPSHOT`` pairing the ``bootstrap-train``
    CLI already wires headlessly. Mirrors
    ``_prune_result_branches``'s best-effort discipline: a missing credential,
    a transient API error, or an empty page set is logged and swallowed here,
    never re-raised -- the merge this runs after has already committed and
    must never be failed or rolled back by a grower problem.
    """
    changed_pages = [
        path
        for path in runner._vcs.changed_paths(merge_base, merged_head)
        if _is_entity_page_path(topic, path)
    ]
    if not changed_pages:
        return

    def _log_grow_failure(exc: BaseException) -> None:
        # A missing credential (KnoticaError) is an expected, quiet skip; any
        # other failure is unexpected and logged with its traceback. Both are
        # swallowed -- the merge this runs after has already committed.
        if isinstance(exc, KnoticaError):
            _LOGGER.info("skipping post-merge trainset grower for %s: %s", topic, exc)
        else:
            _LOGGER.warning(
                "post-merge trainset grower failed for %s (best-effort, merge unaffected)",
                topic,
                exc_info=True,
            )

    with best_effort(on_error=_log_grow_failure):
        from knotica.evals.config import WORKER_SNAPSHOT
        from knotica.evals.llm import AnthropicClient
        from knotica.evals.train_bootstrap import bootstrap_trainset

        bootstrap_trainset(
            runner._store,
            runner._root,
            topic,
            AnthropicClient(),
            WORKER_SNAPSHOT,
            pages=changed_pages,
            principal=runner.principal,
        )


def _is_entity_page_path(topic: str, path: str) -> bool:
    """True when a git-changed ``path`` is a page :func:`entity_pages` would read.

    Mirrors :func:`knotica.evals.golden.entity_pages`'s own filtering -- every
    ``.md`` page under the topic, bar the schema overlay and any dot-prefixed
    segment (e.g. ``<topic>/.knotica/...``) -- without importing its private
    constant (see :data:`_SCHEMA_OVERLAY_FILENAME`).
    """
    prefix = f"{topic}/"
    if not path.startswith(prefix) or not path.endswith(".md"):
        return False
    rest = path.removeprefix(prefix)
    if rest == _SCHEMA_OVERLAY_FILENAME:
        return False
    return not any(part.startswith(".") for part in rest.split("/"))


# ---------------------------------------------------------------------------
# Suggestion resolution (branch-name parsing lives in ``branch_namespaces``)
# ---------------------------------------------------------------------------


def _gate_inputs(
    runner: "LoopRunner", topic: str, tree_ref: str, state: "LoopState"
) -> "GateInputs":
    """Fingerprint what this verdict was computed from, for the replay check.

    Stamped into the ``gate_outcome`` alongside the verdict so a later submit
    can tell "the same question, already answered" from "a different question
    wearing the same suggestion id" -- see :mod:`knotica.core.gate_inputs`.

    ``tree_ref`` is **the ref where this candidate's work comes to rest**, not
    necessarily the tip that was evaluated, because the comparison it has to
    survive is against whatever a later submit will find. On a refusal those
    two differ: :func:`~knotica.core.source_quarantine.commit_quarantine_diff`
    adds the dilution artifact to the quarantine branch after the rename, so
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


def _resolve_suggestion_id(runner: "LoopRunner", topic: str, id8: str) -> str:
    """Recover the full suggestion id an ``id8`` branch infix stands for.

    Prefix-scans ``suggestions.jsonl`` and fails closed (raises) on a zero- or
    multi-match: a source candidate must map to exactly one suggestion.
    """
    from knotica.core.gapfill import suggestions_path
    from knotica.core.records import parse_suggestions_jsonl

    path = suggestions_path(topic)
    text = runner._store.read_text(path) if runner._store.exists(path) else ""
    records = parse_suggestions_jsonl(text) if text.strip() else []
    matches = [record.suggestion_id for record in records if record.suggestion_id.startswith(id8)]
    if len(matches) != 1:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_FOUND,
            f"the source candidate infix {id8!r} matches {len(matches)} suggestions in "
            f"topic {topic!r}; a candidate must map to exactly one approved suggestion.",
            fix="Re-open the ingest for a single approved suggestion via "
            "`fill action=source_ingest_open`.",
        )
    return matches[0]


# ---------------------------------------------------------------------------
# Per-question dilution diff (best-effort, read from the clone manifest)
# ---------------------------------------------------------------------------


def _regressed_questions(outcome: "EvalOutcome", topic: str) -> tuple[dict[str, object], ...]:
    """Bounded top-N per-question dilution rows from the eval clone's manifest.

    Best-effort: a fake/v1 eval (no v2 ``held_out_delta`` manifest) yields an
    empty tuple rather than raising, so the refusal's load-bearing outcomes never
    depend on a diagnostic substrate being present.
    """
    try:
        from knotica.core.gap_classifier import read_regression_manifest

        manifest = read_regression_manifest(outcome.clone_root, topic, int(outcome.generation))
    except Exception:  # noqa: BLE001 -- the per-question diff is advisory, never load-bearing
        return ()
    if not isinstance(manifest, dict):
        return ()
    return _top_regressed(manifest)


def _top_regressed(manifest: dict[str, object]) -> tuple[dict[str, object], ...]:
    """Build the worst-first, capped per-question diff from a v2 manifest."""
    delta = manifest.get("held_out_delta")
    per_id = delta.get("per_id") if isinstance(delta, dict) else None
    if not isinstance(per_id, dict):
        return ()
    example_by_id = _index_per_example(manifest)
    rows: list[dict[str, object]] = []
    for qa_id, scores in per_id.items():
        if not isinstance(scores, dict):
            continue
        quality_delta = _as_float(scores.get("quality_delta"))
        if quality_delta >= 0 and _as_float(scores.get("qa_accuracy_delta")) >= 0:
            continue
        example = example_by_id.get(qa_id, {})
        candidate_score = _as_float(example.get("quality"))
        question = example.get("question")
        rows.append(
            {
                "qa_id": qa_id,
                "question": question if isinstance(question, str) else "",
                "baseline_score": candidate_score - quality_delta,
                "candidate_score": candidate_score,
                "delta": quality_delta,
            }
        )
    rows.sort(key=lambda row: _as_float(row["delta"]))
    return tuple(rows[:_MAX_REGRESSED_QUESTIONS])


def _index_per_example(manifest: dict[str, object]) -> dict[str, dict[str, object]]:
    """Map each per-example entry's ``id`` to the entry (empty on a malformed shape)."""
    entries = manifest.get("per_example")
    if not isinstance(entries, list):
        return {}
    return {
        entry["id"]: entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }


def _as_float(value: object) -> float:
    """Coerce a manifest number to ``float`` (``0.0`` for anything non-numeric)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _refusal_reason(
    outcome: "EvalOutcome", state: "LoopState", regressed: tuple[dict[str, object], ...]
) -> str:
    """One-line human summary of why the source was refused."""
    baseline = float(state.baseline_scalar or 0.0)
    return (
        f"scalar {float(outcome.scalar):.4f} regressed below baseline {baseline:.4f} "
        f"({len(regressed)} golden question(s) worse)"
    )


# ---------------------------------------------------------------------------
# The checkout guard
# ---------------------------------------------------------------------------


def require_default_checkout(runner: "LoopRunner") -> None:
    """Assert the live checkout is on the default branch before a load-bearing commit.

    The gate-outcome record commit uses a ``VaultTransaction`` with no
    ``work_dir``, so it lands on whichever branch is currently checked out. This
    guard fails loud -- a typed error rather than a silent misroute -- if the
    checkout is not on the default branch, so a stranded quarantine-branch
    checkout can never redirect the record commit onto the wrong branch.
    """
    default = runner._vcs.default_branch()
    if runner._vcs.current_branch() != default:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"gate aborted: the live checkout is not on the default branch {default!r}; "
            "refusing to commit the gate outcome onto the wrong branch.",
            fix=f"Restore the checkout with `git checkout {default}` and re-run the loop.",
        )
