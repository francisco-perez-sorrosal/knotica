"""An approved suggestion and the source candidate published for it: what the source gate's tests share.

A source candidate is built the way production builds one: a suggestion seeded for a gap and
approved through the gap-fill decision machine (never forged into a status the machine would
refuse), then an ingest session opened for it, one page committed in the session's worktree,
and the session published onto ``loop/c/<topic>/source-<id8>``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from support.baseline_moved import TOPIC
from support.bound import VaultTransaction, VaultVcs, gapfill

from knotica.core import source_ingest
from knotica.core.records import GapEvidence, GapRecord
from knotica.discovery.records import SourceCandidate
from knotica.store import LocalFSStore

#: Where a published source candidate's ingested page lands, relative to the vault root.
INGESTED_PAGE = f"{TOPIC}/agent-workflow-memory.md"


def gap_record(*, gap_id: str, qa_id: str) -> GapRecord:
    evidence = GapEvidence(
        quality_delta=-0.5,
        qa_accuracy_delta=-0.5,
        citation_validity_delta=0.0,
        retrieval_trace=(),
        pages_added=(),
        pages_removed=(),
        prior_generation=4,
    )
    return GapRecord(
        gap_id=gap_id,
        topic=TOPIC,
        qa_id=qa_id,
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-07-18T23:01:00Z",
        scalar_at_detection=0.9493,
        baseline_scalar=0.96,
        question=f"What is the retrieval augmentation story for {qa_id}?",
        reference_pages=("agent-workflow-memory",),
        reference_pages_exist=False,
        evidence=evidence,
        manifest_ref="agentic-systems/.knotica/eval-runs/gen-5/manifest.json",
    )


def candidate_source() -> SourceCandidate:
    return SourceCandidate(
        url="https://arxiv.org/abs/2409.07429",
        title="Agent Workflow Memory",
        snippet="We propose inducing reusable workflows from past experience...",
        source_provider="fake",
        doi="10.48550/arXiv.2409.07429",
        citation_count=12,
    )


def seed_suggestions(store: LocalFSStore, root: Path, records: list) -> None:
    body = "\n".join(record.to_json_line() for record in records) + "\n"
    with VaultTransaction(
        store, Path(root), "test_seed", TOPIC, "seed suggestions for test"
    ) as txn:
        txn.write(gapfill.suggestions_path(TOPIC), body)


def approved_suggestion(vault: Path, store: LocalFSStore, *, qa_id: str, gap_id: str) -> str:
    """Build one suggestion and approve it via the real decision state machine."""
    records = gapfill.build_suggestion_records(
        gap_record(gap_id=gap_id, qa_id=qa_id),
        [candidate_source()],
        proposer_version=1,
        clock=lambda: "2026-07-19T00:00:00Z",
    )
    seed_suggestions(store, vault, records)
    suggestion_id = records[0].suggestion_id
    gapfill.apply_decision(store, vault, TOPIC, suggestion_id, decision="approve")
    return suggestion_id


def publish_source_candidate(
    vault: Path, store: LocalFSStore, suggestion_id: str, *, page: str = INGESTED_PAGE
) -> str:
    """Open a real ingest session, commit ``page`` in it, and publish it onto ``loop/c/*``."""
    handle = source_ingest.open_ingest(store, vault, TOPIC, suggestion_id)
    worktree = next(
        Path(entry["path"])
        for entry in VaultVcs(vault).list_worktrees()
        if entry.get("branch") == handle.candidate
    )
    (worktree / page).parent.mkdir(parents=True, exist_ok=True)
    (worktree / page).write_text("# Agent Workflow Memory\n\ningested body\n", encoding="utf-8")
    VaultVcs(worktree).commit_paths(
        [page], f"knotica(write_page): {TOPIC} — ingest {Path(page).stem}"
    )
    return source_ingest.publish_ingest(handle)


def stub_headless_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the real Anthropic-backed post-merge trainset grower.

    A source-pass cycle also fires the post-merge grower, which constructs a real
    credentialed client and could otherwise make a live network call during a test. Any test
    that drives a source-pass cycle but is not itself testing the grower's behavior should
    call this so the cycle completes deterministically and network-free.
    """
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda: object())
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {})
