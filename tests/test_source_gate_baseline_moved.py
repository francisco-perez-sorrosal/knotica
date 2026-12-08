"""The source candidate's gate decides against the baseline stored when it decides.

The gate reads the loop state, evaluates an ingested source for minutes, then merges it or
quarantines it. A person may set the baseline by hand in between. Two orders are possible:
the person's write lands while the gate evaluates, before the gate takes the vault's lock to
decide; or it arrives while the gate holds that lock, and waits. In the first order the gate
must hold the source to the person's baseline, by today's comparison; in the second the
person's write lands after the gate's record. Either way the person's baseline is the one
left stored. The trainset grown after a merge may call a model for minutes, so it runs once
the lock is released.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from support.baseline_moved import (
    HARNESS,
    TOPIC,
    OnNextLoopStateRead,
    PersonWaitingOnTheLock,
    clear_by_hand,
    lock_is_held_elsewhere,
    set_by_hand,
    stored_baseline,
)
from support.bound import (
    LoopDecision,
    LoopRunner,
    VaultTransaction,
    VaultVcs,
    gapfill,
    wrap_harness_result,
)

from knotica.core import source_ingest
from knotica.core.records import (
    GapEvidence,
    GapRecord,
    MetricsComponents,
    MetricsRecord,
    SuggestionRecord,
    parse_suggestions_jsonl,
)
from knotica.discovery.records import SourceCandidate
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

#: A page the template vault lacks, so the default branch holds it only once the source merges.
SOURCE_PAGE = f"{TOPIC}/workflow-memory-ingested.md"


@pytest.fixture
def grower_lock_probes(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Stand in for the post-merge trainset grower, recording whether the lock is held as it runs."""
    probes: list[bool] = []

    def _grow(*_args: object, **_kwargs: object) -> dict[str, object]:
        probes.append(lock_is_held_elsewhere(template_vault))
        return {}

    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda: object())
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", _grow)
    return probes


def _published_source_candidate(vault: Path) -> str:
    """An approved suggestion whose ingested page is published as a source candidate."""
    store = LocalFSStore(vault)
    records = gapfill.build_suggestion_records(
        _gap(), [_source()], proposer_version=1, clock=lambda: "2026-12-08T00:00:00Z"
    )
    with VaultTransaction(store, vault, "test_seed", TOPIC, "seed suggestions") as txn:
        txn.write(
            gapfill.suggestions_path(TOPIC),
            "\n".join(record.to_json_line() for record in records) + "\n",
        )
    suggestion_id = records[0].suggestion_id
    gapfill.apply_decision(store, vault, TOPIC, suggestion_id, decision="approve")
    handle = source_ingest.open_ingest(store, vault, TOPIC, suggestion_id)
    worktree = next(
        Path(entry["path"])
        for entry in VaultVcs(vault).list_worktrees()
        if entry.get("branch") == handle.candidate
    )
    (worktree / SOURCE_PAGE).write_text("# Agent Workflow Memory\n\ningested body\n")
    VaultVcs(worktree).commit_paths([SOURCE_PAGE], f"knotica(write_page): {TOPIC} — ingest")
    source_ingest.publish_ingest(handle)
    return suggestion_id


def _gap() -> GapRecord:
    return GapRecord(
        gap_id="gap-baseline-moved",
        topic=TOPIC,
        qa_id="golden-baseline-moved",
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-12-08T00:00:00Z",
        scalar_at_detection=0.45,
        baseline_scalar=0.50,
        question="What does agent workflow memory induce?",
        reference_pages=("agent-workflow-memory",),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=-0.5,
            qa_accuracy_delta=-0.5,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=4,
        ),
        manifest_ref=f"{TOPIC}/.knotica/eval-runs/gen-5/manifest.json",
    )


def _source() -> SourceCandidate:
    return SourceCandidate(
        url="https://arxiv.org/abs/2409.07429",
        title="Agent Workflow Memory",
        snippet="We propose inducing reusable workflows from past experience.",
        source_provider="fake",
    )


def _evaluating(scalar: float, *, during: Callable[[], None] = lambda: None):
    """An evaluation of the source on a clone, running ``during`` before it returns."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-source-baseline-moved-")), ref
        )
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-08T00:00:00Z",
            generation=1,
            harness_version=HARNESS,
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        during()
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _gate(vault: Path, evaluate, **runner_options) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=evaluate,
        branch_prefix="loop/c/",
        arena_enabled=False,
        **runner_options,
    )


def _suggestion(vault: Path, suggestion_id: str) -> SuggestionRecord:
    text = LocalFSStore(vault).read_text(gapfill.suggestions_path(TOPIC))
    return next(r for r in parse_suggestions_jsonl(text) if r.suggestion_id == suggestion_id)


def _verdict_and_baseline(record: SuggestionRecord) -> tuple[object, object]:
    assert record.gate_outcome is not None, "the gate stamps its verdict on the suggestion"
    return record.gate_outcome["verdict"], record.gate_outcome["baseline_scalar"]


def test_a_source_that_cleared_the_old_baseline_is_quarantined_below_one_raised_by_hand(
    template_vault: Path, grower_lock_probes: list[bool]
) -> None:
    set_by_hand(template_vault, 0.50)
    suggestion_id = _published_source_candidate(template_vault)
    runner = _gate(
        template_vault, _evaluating(0.60, during=lambda: set_by_hand(template_vault, 0.90))
    )

    result = runner.poll_once()

    quarantine = f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"
    assert (result.decision, result.message) == (
        LoopDecision.fail,
        f"source refused; quarantined at {quarantine}",
    )
    record = _suggestion(template_vault, suggestion_id)
    assert (record.status, _verdict_and_baseline(record)) == ("approved", ("refused", 0.90))
    assert not (template_vault / SOURCE_PAGE).exists()
    assert grower_lock_probes == []
    assert stored_baseline(template_vault) == (0.90, HARNESS)


def test_a_source_below_the_old_baseline_is_merged_above_one_lowered_by_hand(
    template_vault: Path, grower_lock_probes: list[bool]
) -> None:
    set_by_hand(template_vault, 0.50)
    suggestion_id = _published_source_candidate(template_vault)
    runner = _gate(
        template_vault, _evaluating(0.40, during=lambda: set_by_hand(template_vault, 0.30))
    )

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    record = _suggestion(template_vault, suggestion_id)
    assert (record.status, _verdict_and_baseline(record)) == ("ingested", ("merged", 0.30))
    assert (template_vault / SOURCE_PAGE).exists()
    assert stored_baseline(template_vault) == (0.30, HARNESS)


def test_a_source_is_compared_with_zero_and_merged_when_the_baseline_is_cleared_by_hand(
    template_vault: Path, grower_lock_probes: list[bool]
) -> None:
    set_by_hand(template_vault, 0.50)
    suggestion_id = _published_source_candidate(template_vault)
    runner = _gate(template_vault, _evaluating(0.40, during=lambda: clear_by_hand(template_vault)))

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    record = _suggestion(template_vault, suggestion_id)
    assert (record.status, _verdict_and_baseline(record)) == ("ingested", ("merged", 0.0))
    assert stored_baseline(template_vault) == (None, None)


def test_a_merged_source_grows_the_trainset_after_the_gate_releases_the_lock(
    template_vault: Path, grower_lock_probes: list[bool]
) -> None:
    set_by_hand(template_vault, 0.50)
    _published_source_candidate(template_vault)
    runner = _gate(template_vault, _evaluating(0.60))

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    # The grower may call a model for minutes; under the lock it would hold off every writer.
    assert grower_lock_probes == [False], (
        f"the trainset grower ran with the vault lock held: {grower_lock_probes!r}"
    )


def test_a_baseline_set_by_hand_while_the_source_gate_decides_lands_after_the_merge_and_stays(
    template_vault: Path, grower_lock_probes: list[bool]
) -> None:
    set_by_hand(template_vault, 0.50)
    suggestion_id = _published_source_candidate(template_vault)
    store = OnNextLoopStateRead(template_vault)
    person = PersonWaitingOnTheLock(template_vault, 0.90)
    runner = _gate(
        template_vault, _evaluating(0.60, during=lambda: store.arm(person.start)), store=store
    )

    result = runner.poll_once()
    person.finish()

    assert person.started_while_the_lock_was_held is True
    assert result.decision is LoopDecision.pass_
    assert _verdict_and_baseline(_suggestion(template_vault, suggestion_id)) == ("merged", 0.50)
    assert stored_baseline(template_vault) == (0.90, HARNESS)
