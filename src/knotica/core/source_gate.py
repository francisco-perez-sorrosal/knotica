"""How an ingested source lands on the wiki, and what its refusal says.

A ``source`` candidate is a discovered source that an approved gap-fill suggestion was ingested
into, published (by :mod:`knotica.core.source_ingest`) at ``loop/c/<topic>/source-<id8>``. The one
order of the content gate (:mod:`knotica.core.content_gate`) judges it on the evaluation of its
tip; :class:`SourceCandidate` is what this kind does its own way:

* **only while its suggestion is approved.** It is looked up before the evaluation and again
  before the merge, since another writer may move it meanwhile.
* **a pass** merges the evaluated tip, which carries the evaluation's own commit, and advances the
  suggestion ``approved -> ingested`` with a ``merged`` ``gate_outcome``. The training set then
  grows from the pages the merge landed, best-effort and once the lock is released.
* **a refusal keeps the source.** The candidate branch is *renamed* (never deleted) to
  ``loop/x/<topic>/source-<id8>`` (:mod:`knotica.core.source_quarantine`); the suggestion keeps
  its status and gains a ``refused`` ``gate_outcome`` that names the reason. A regressed source
  also keeps a bounded per-question dilution diff.
* **ended elsewhere.** No lock is held while a source is evaluated, so another pass may have
  merged or refused it meanwhile, and a rework of it may wait under the same name. A pass that no
  longer finds the commit it took up moves nothing.

The comparison every content candidate is judged by (:func:`holds_the_baseline`) stands here too.

This module is loop-side: it reaches into the :class:`~knotica.core.loop.LoopRunner` that drives a
cycle (its git surface and store). ``gapfill`` is imported lazily inside the functions that need
it, mirroring ``loop.py``'s own discipline.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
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
    quarantine_branch_name,
    suggestion_id_from_branch,
)
from knotica.core.best_effort import best_effort
from knotica.core.candidate_gate import Merged, bring_result_home, gate_principal, record_kept
from knotica.core.comparison import Member, passes
from knotica.core.content_gate import (
    ended_by_another_pass,
    on_one_line,
    CannotMerge,
    Kept,
    Landed,
    Refusal,
    merge_not_made,
    merge_or_abort,
    require_default_checkout,
)
from knotica.core.content_verdict import ReadBefore
from knotica.core.errors import KnoticaError
from knotica.core.floors.recorded import SourceSubject
from knotica.core.gate_inputs import INPUTS_KEY
from knotica.core.loop_state import LoopState, empty_loop_state, verdict_against
from knotica.core.metrics import metrics_path
from knotica.core.source_quarantine import keep_refused_source, verdict_inputs
from knotica.core.vcs import GitError

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopRunner
    from knotica.core.records import SuggestionRecord

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "QUARANTINE_BRANCH_PREFIX",
    "SourceCandidate",
    "classify_candidate",
    "holds_the_baseline",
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


@dataclass(frozen=True)
class SourceCandidate:
    """An ingested source waiting at ``branch``, judged at its tip ``sha``."""

    runner: LoopRunner
    branch: str
    sha: str

    @property
    def topic(self) -> str:
        return self._named[0]

    @property
    def _named(self) -> tuple[str, str]:
        """The topic and the ``id8`` of the suggestion the branch's name carries."""
        return _parse_candidate_branch(self.branch)

    def subject(self) -> SourceSubject:
        """Its suggestion, or what its name says of one when no single suggestion has that name."""
        found = _suggestion_behind(self.runner, *self._named)
        named = self._named[1] if found is None else found.suggestion_id
        return SourceSubject(kind="source", suggestion_id=named)

    def ended_elsewhere(self) -> str | None:
        """What to answer once ``branch`` is not at ``sha`` any more; ``None`` while it is."""
        return ended_by_another_pass(self.runner, self.branch, self.sha, "source")

    def state_if_none_is_stored(self, _begun: LoopState) -> LoopState:
        """An empty one: a source is judged against no baseline when the record is gone."""
        return empty_loop_state(self.runner._topic)

    def refused_before(self) -> Refusal | None:
        """A source that no approved suggestion stands behind is not worth an evaluation."""
        found = _approved_suggestion(self.runner, *self._named)
        return found if isinstance(found, Refusal) else None

    def failed(self, exc: BaseException) -> Refusal:
        """An error with no words of its own is named by its type."""
        return Refusal("evaluation_failed", str(exc).strip() or type(exc).__name__)

    def land(
        self, state: LoopState, outcome: EvalOutcome, once_merged: Callable[[], object]
    ) -> Landed | Refusal:
        """Merge the evaluated tip, record the pass, and advance the suggestion to ``ingested``.

        The suggestion is looked up again before the merge: ``apply_gate_outcome``'s own status
        check runs after it and would leave a merged-but-unstamped source behind.
        """
        runner = self.runner
        # Nested in the gate's span, which it reuses: neither the checked-out branch nor the
        # status the merge is authorized against can change before the stamp.
        with runner._mutation_span():
            found = _approved_suggestion(runner, *self._named)
            if isinstance(found, Refusal):
                return found
            wiki_before = runner._vcs.ref_sha(runner._vcs.default_ref())
            message = self._merge(state, outcome, once_merged)
            if isinstance(message, Refusal):
                return message
            # The landing checks out the default branch (or raises); re-verify before
            # the load-bearing record commit so it can never land on the wrong branch.
            require_default_checkout(runner)
            self._stamp_merged(state, outcome, found.suggestion_id)
        return Landed(message, wiki_before)

    def _merge(
        self, state: LoopState, outcome: EvalOutcome, once_merged: Callable[[], object]
    ) -> str | Refusal:
        """Merge and record the pass, answering its words, or why the source cannot be merged.

        A merge git fails for a cause that says nothing about the source is recorded and raised,
        and the source waits at its candidate name.
        """
        runner, branch, sha = self.runner, self.branch, self.sha
        with runner._mutation_span():
            state, result_branch = bring_result_home(runner, state, branch, sha, outcome)
            try:
                merged = _merge_result_or_own_tip(runner, result_branch, sha)
            except GitError as exc:
                raise merge_not_made(runner, state, branch, exc) from exc
            if isinstance(merged, CannotMerge):
                return Refusal(merged.reason, merged.detail)
            once_merged()
            return record_kept(runner, state, branch, sha, outcome, result_branch).message

    def _stamp_merged(self, state: LoopState, outcome: EvalOutcome, suggestion_id: str) -> None:
        from knotica.core.gapfill import GATE_VERDICT_MERGED, apply_gate_outcome

        runner, topic, sha = self.runner, self.topic, self.sha
        apply_gate_outcome(
            runner._store,
            runner._root,
            topic,
            suggestion_id,
            verdict=GATE_VERDICT_MERGED,
            gate_outcome={
                "verdict": GATE_VERDICT_MERGED,
                "scalar": float(outcome.scalar),
                "baseline_scalar": float(state.baseline_scalar or 0.0),
                "ref": f"{RESULT_BRANCH_PREFIX}{sha[:12]}",
                INPUTS_KEY: verdict_inputs(runner, topic, sha, state).to_dict(),
            },
            principal=gate_principal(runner.principal),
        )

    def kept_at(self, _refusal: Refusal) -> str:
        return quarantine_branch_name(*self._named)

    def keep(self, state: LoopState, refusal: Refusal, outcome: EvalOutcome | None) -> Kept:
        """Quarantine the source and leave its suggestion re-workable.

        Two things only a worse reading gives: the per-question dilution diff, and the words that
        count its questions. Neither is left of a reading that an earlier pass took.
        """
        # Read first: a suggestions file that cannot be read stops here, with nothing moved.
        suggestion = _suggestion_behind(self.runner, *self._named)
        regressed: tuple[dict[str, object], ...] = ()
        read_now = None if isinstance(outcome, ReadBefore) else outcome
        if refusal.reason == "worse" and read_now is not None:
            regressed = _regressed_questions(read_now, self.topic)
            refusal = replace(refusal, detail=_worse_in_words(read_now, state, regressed))
        return keep_refused_source(
            self.runner,
            state,
            self.branch,
            self.sha,
            refusal,
            outcome,
            suggestion_id=None if suggestion is None else suggestion.suggestion_id,
            regressed=regressed,
        )

    def after(self, landed: Landed) -> None:
        """Grow the training set: it may call a model for minutes."""
        if landed.wiki_before is not None:
            head = self.runner._vcs.head_sha()
            _grow_trainset_from_merge(self.runner, self.topic, landed.wiki_before, head)


def holds_the_baseline(runner: LoopRunner, stored: LoopState, outcome: EvalOutcome) -> bool:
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


def _merge_result_or_own_tip(
    runner: LoopRunner, result_branch: str, sha: str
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


# ---------------------------------------------------------------------------
# Post-merge trainset grower (best-effort, git-derived page subset)
# ---------------------------------------------------------------------------


def _grow_trainset_from_merge(
    runner: LoopRunner, topic: str, merge_base: str, merged_head: str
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


def _approved_suggestion(runner: LoopRunner, topic: str, id8: str) -> SuggestionRecord | Refusal:
    """The approved suggestion a source was ingested for, or the refusal when there is none."""
    record = _suggestion_behind(runner, topic, id8)
    if record is None:
        why = f"{id8} names no single suggestion of the topic"
    elif record.status != "approved":
        why = f"its suggestion is {record.status}, not approved"
    else:
        return record
    return Refusal("suggestion_not_approved", why)


def _suggestion_behind(runner: LoopRunner, topic: str, id8: str) -> SuggestionRecord | None:
    """The one suggestion, whatever its status, that an ``id8`` branch infix stands for.

    ``None`` when none has that prefix, and when several do: a source candidate must map to
    exactly one suggestion, so neither is guessed.
    """
    from knotica.core.gapfill import suggestions_path
    from knotica.core.records import parse_suggestions_jsonl

    path = suggestions_path(topic)
    text = runner._store.read_text(path) if runner._store.exists(path) else ""
    matches = [r for r in parse_suggestions_jsonl(text) if r.suggestion_id.startswith(id8)]
    return matches[0] if len(matches) == 1 else None


# ---------------------------------------------------------------------------
# Per-question dilution diff (best-effort, read from the clone manifest)
# ---------------------------------------------------------------------------


def _regressed_questions(outcome: EvalOutcome, topic: str) -> tuple[dict[str, object], ...]:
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
                "qa_id": on_one_line(qa_id),
                "question": on_one_line(question) if isinstance(question, str) else "",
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


def _worse_in_words(
    outcome: EvalOutcome, state: LoopState, regressed: tuple[dict[str, object], ...]
) -> str:
    """One-line human summary of why the source was refused."""
    baseline = float(state.baseline_scalar or 0.0)
    return (
        f"scalar {float(outcome.scalar):.4f} regressed below baseline {baseline:.4f} "
        f"({len(regressed)} golden question(s) worse)"
    )
