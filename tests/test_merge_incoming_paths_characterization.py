"""Characterization: no merge the product performs brings in a topic's loop state or a noise record.

Every merge into the default branch goes through ``VaultVcs.merge_branch``. This file
builds, for each kind of merge the product performs today, the real incoming commits
with the code that makes them in production (the eval clone's record commit, a real
ingest session, a real compile run) and the fakes the neighbouring suites use for the
model, then reads the paths those commits change just before the merge happens.

What it pins is what the code does today, not what a guard would want: a topic's
``.knotica/loop-state.json`` and the paths under its ``.knotica/noise/`` are written on
the default branch by their own writers, so a merge brings neither in. A merge that is
about to do so is a change of behaviour these tests are there to flag.

Each test also asserts the incoming commits carry the kind's own content, so a merge that
brought in nothing at all cannot pass for one that brought in nothing it should not.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from knotica.core import source_ingest
from knotica.core.branch_namespaces import RESULT_BRANCH_PREFIX
from knotica.core.loop import wrap_harness_result
from knotica.core.metrics import metrics_path
from knotica.core.operation_classes import MergeOperation, TransactionOperation
from knotica.core.records import (
    GapEvidence,
    GapRecord,
    MetricsComponents,
    MetricsRecord,
)
from knotica.discovery.records import SourceCandidate
from knotica.evals.harness import EvalRunResult
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.programs.query import bootstrap_query_artifact
from knotica.store import LocalFSStore
from support.baseline_moved import set_by_hand
from support.bound import (
    LoopRunner,
    RealVaultVcs,
    VaultTransaction,
    VaultVcs,
    append_metrics_record,
    compile_promote,
    gapfill,
    loop_promote,
    run_compile,
)
from support.principal import TEST_OPERATION, TEST_PRINCIPAL
from support.trainset import populate_query_trainset
from support.vault import run_git

TOPIC = "agentic-systems"
HARNESS = "fake-merge-paths"
BASELINE = 0.50
CANDIDATE = "loop/c/wound"
COMPILED_ARTIFACT = f"{TOPIC}/.knotica/compiled/query_v1.json"
PROMPT_PAGE = ".knotica/prompts/query.md"
SOURCE_PAGE = f"{TOPIC}/agent-workflow-memory.md"


# --- reading what a merge is about to bring in ---------------------------------------


@dataclass(frozen=True)
class IncomingMerge:
    """One merge the product made: its kind, its branch, and the paths its commits change."""

    operation: MergeOperation
    branch: str
    paths: frozenset[str]


def _incoming_paths(vault: Path, branch: str) -> frozenset[str]:
    """Paths changed by the commits on ``branch`` that ``HEAD`` lacks.

    Read two ways, so neither a merge commit inside the incoming range nor a path that a
    later commit reverts can hide one: commit by commit against every parent, and as the
    net difference from the merge base.
    """
    per_commit = run_git(vault, "log", "-m", "--name-only", "--format=", f"HEAD..{branch}")
    net = run_git(vault, "diff", "--name-only", f"HEAD...{branch}")
    return frozenset(line for line in f"{per_commit}\n{net}".splitlines() if line.strip())


def _is_loop_state_or_noise_record(path: str) -> bool:
    segments = path.split("/")
    if len(segments) < 3 or segments[1] != ".knotica":
        return False
    return segments[2:] == ["loop-state.json"] or (segments[2] == "noise" and len(segments) > 3)


@pytest.fixture
def incoming_merges(monkeypatch: pytest.MonkeyPatch) -> list[IncomingMerge]:
    """Record, before git merges it, what every merge the product makes would bring in."""
    merges: list[IncomingMerge] = []
    real_merge_branch = RealVaultVcs.merge_branch

    def recording_merge_branch(self: RealVaultVcs, branch: str, **kwargs: Any) -> str:
        paths = _incoming_paths(self.root, branch)
        merges.append(IncomingMerge(kwargs["operation"], branch, paths))
        return real_merge_branch(self, branch, **kwargs)

    monkeypatch.setattr(RealVaultVcs, "merge_branch", recording_merge_branch)
    return merges


def _the_one_merge(merges: list[IncomingMerge], operation: MergeOperation) -> IncomingMerge:
    made = [merge for merge in merges if merge.operation is operation]
    assert len(made) == 1, (
        f"expected one {operation.trailer} merge, the product made "
        f"{[merge.operation.trailer for merge in merges]}"
    )
    return made[0]


def _assert_brings_in_its_content_and_no_machine_record(
    merge: IncomingMerge, content_path: str
) -> None:
    assert content_path in merge.paths, (
        f"the {merge.operation.trailer} merge of {merge.branch} should bring in "
        f"{content_path}; it changes {sorted(merge.paths)}"
    )
    machine_records = sorted(path for path in merge.paths if _is_loop_state_or_noise_record(path))
    assert not machine_records, (
        f"the {merge.operation.trailer} merge of {merge.branch} brings in a loop state or "
        f"a noise record: {machine_records}"
    )


# --- a hermetic evaluation over a real clone -----------------------------------------


def _commit_file(root: Path, relative: str, body: str, message: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)
    run_git(root, "commit", "-m", message)


def _evaluation_clone(vault: Path, ref: str | None, scalar: float) -> VaultVcs:
    """A clone of ``vault`` at ``ref`` holding the record commit an evaluation makes there."""
    clone = VaultVcs(vault).clone_to(Path(tempfile.mkdtemp(prefix="merge-paths-")), ref)
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-22T00:00:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref=f"git:{clone.head_sha()}",
        artifact_ref=None,
    )
    append_metrics_record(
        LocalFSStore(clone.root),
        clone.root,
        TOPIC,
        record,
        operation=TransactionOperation.EVAL_RECORD,
        title="generation 1",
    )
    return clone


def _fake_evaluate(scalar: float):
    """Clone at the evaluated ref and commit the evaluation's record there; no network."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = _evaluation_clone(source_root, ref, scalar)
        record = MetricsRecord.from_json_line(
            (clone.root / metrics_path(topic)).read_text(encoding="utf-8").splitlines()[-1]
        )
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _runner_over_a_frozen_baseline(vault: Path, scalar: float) -> LoopRunner:
    set_by_hand(vault, BASELINE, harness_version=HARNESS)
    return LoopRunner(vault, TOPIC, evaluate=_fake_evaluate(scalar), branch_prefix="loop/c/")


def _open_prompt_candidate(vault: Path) -> str:
    """Land a prompt candidate on ``loop/c/*``, return to the default branch, give its tip."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(CANDIDATE, default)
    vcs.checkout_branch(CANDIDATE)
    _commit_file(vault, PROMPT_PAGE, "# candidate query\n", "test: candidate")
    tip = vcs.head_sha()
    vcs.checkout_branch(default)
    return tip


def _fetch_result_branch(vault: Path, evaluated_sha: str) -> str:
    """Bring an evaluation clone's tip home as ``loop/r/*``, as a kept or promoted run does."""
    clone = _evaluation_clone(vault, evaluated_sha, 0.60)
    branch = f"{RESULT_BRANCH_PREFIX}{evaluated_sha[:12]}"
    VaultVcs(vault).fetch_ref_from(clone.root, "HEAD", branch)
    return branch


# --- a source candidate -----------------------------------------------------------------


def _approved_suggestion(vault: Path) -> str:
    """Build one suggestion and approve it through the real decision state machine."""
    store = LocalFSStore(vault)
    gap = GapRecord(
        gap_id="gap-merge-paths",
        topic=TOPIC,
        qa_id="golden-merge-paths",
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-07-18T23:01:00Z",
        scalar_at_detection=0.9493,
        baseline_scalar=0.96,
        question="What is the retrieval augmentation story?",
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
    source = SourceCandidate(
        url="https://arxiv.org/abs/2409.07429",
        title="Agent Workflow Memory",
        snippet="Inducing reusable workflows from past experience.",
        source_provider="fake",
        doi="10.48550/arXiv.2409.07429",
        citation_count=12,
    )
    records = gapfill.build_suggestion_records(
        gap, [source], proposer_version=1, clock=lambda: "2026-07-19T00:00:00Z"
    )
    body = "\n".join(record.to_json_line() for record in records) + "\n"
    with VaultTransaction(store, vault, TEST_OPERATION, TOPIC, "seed suggestions") as txn:
        txn.write(gapfill.suggestions_path(TOPIC), body)
    suggestion_id = records[0].suggestion_id
    gapfill.apply_decision(store, vault, TOPIC, suggestion_id, decision="approve")
    return suggestion_id


def _publish_source_candidate(vault: Path, suggestion_id: str) -> None:
    """Ingest one page in a real session and publish it onto ``loop/c/*``."""
    handle = source_ingest.open_ingest(LocalFSStore(vault), vault, TOPIC, suggestion_id)
    worktree = next(
        Path(entry["path"])
        for entry in VaultVcs(vault).list_worktrees()
        if entry.get("branch") == handle.candidate
    )
    (worktree / SOURCE_PAGE).parent.mkdir(parents=True, exist_ok=True)
    (worktree / SOURCE_PAGE).write_text(
        "# Agent Workflow Memory\n\ningested body\n", encoding="utf-8"
    )
    VaultVcs(worktree).commit_paths([SOURCE_PAGE], f"knotica(write_page): {TOPIC} — ingest page")
    source_ingest.publish_ingest(handle)


@pytest.fixture
def headless_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    """A kept source candidate grows the trainset; stand in for its billed client."""
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda: object())
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {})


# --- the merges --------------------------------------------------------------------------


def test_bringing_an_observation_home_merges_only_the_evaluations_own_record(
    template_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    runner = LoopRunner(template_vault, TOPIC, evaluate=_fake_evaluate(0.70), arena_enabled=False)
    _commit_file(template_vault, f"{TOPIC}/observed-note.md", "# note\n", "test: content")

    runner.observe_default()

    merge = _the_one_merge(incoming_merges, MergeOperation.OBSERVE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, metrics_path(TOPIC))


def test_keeping_a_source_candidate_merges_the_ingested_page_and_no_machine_record(
    template_vault: Path,
    incoming_merges: list[IncomingMerge],
    headless_trainset_grower: None,
) -> None:
    suggestion_id = _approved_suggestion(template_vault)
    _publish_source_candidate(template_vault, suggestion_id)
    runner = _runner_over_a_frozen_baseline(template_vault, 0.60)

    runner.poll_once()

    merge = _the_one_merge(incoming_merges, MergeOperation.GATE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, SOURCE_PAGE)


def test_keeping_a_prompt_candidate_merges_the_prompt_and_no_machine_record(
    template_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    runner = _runner_over_a_frozen_baseline(template_vault, 0.60)
    _open_prompt_candidate(template_vault)

    runner.poll_once()

    merge = _the_one_merge(incoming_merges, MergeOperation.GATE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, PROMPT_PAGE)


def test_a_loop_promote_of_a_result_branch_merges_only_the_evaluations_own_record(
    template_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    _commit_file(template_vault, f"{TOPIC}/evaluated-note.md", "# note\n", "test: content")
    branch = _fetch_result_branch(template_vault, VaultVcs(template_vault).head_sha())

    promoted = loop_promote(LocalFSStore(template_vault), template_vault, TOPIC, branch, apply=True)

    assert promoted["merged"] is True, promoted
    merge = _the_one_merge(incoming_merges, MergeOperation.LOOP_PROMOTE)
    _assert_brings_in_its_content_and_no_machine_record(merge, metrics_path(TOPIC))


def test_a_compile_promote_merges_the_compiled_artifact_and_no_machine_record(
    template_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    populate_query_trainset(LocalFSStore(template_vault), template_vault, TOPIC)
    compiled = run_compile(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        use_mipro=False,
        optimize_fn=lambda s, t, train, **k: bootstrap_query_artifact(s, t, train, golden_n=20),
        compare_fn=lambda *a: (0.41, 0.72),
    )
    assert compiled.branch is not None

    promoted = compile_promote(
        LocalFSStore(template_vault), template_vault, TOPIC, compiled.branch, apply=True
    )

    assert "error" not in promoted, promoted
    merge = _the_one_merge(incoming_merges, MergeOperation.COMPILE_PROMOTE)
    _assert_brings_in_its_content_and_no_machine_record(merge, COMPILED_ARTIFACT)


def test_promoting_a_loop_candidate_through_the_branches_gate_merges_no_machine_record(
    template_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    candidate_tip = _open_prompt_candidate(template_vault)
    _fetch_result_branch(template_vault, candidate_tip)

    _dispatch_payload(
        LocalFSStore(template_vault),
        template_vault,
        action="promote",
        topic=TOPIC,
        branch=CANDIDATE,
        kind="loop",
        mode="apply",
        principal=TEST_PRINCIPAL,
    )

    merge = _the_one_merge(incoming_merges, MergeOperation.LOOP_PROMOTE)
    _assert_brings_in_its_content_and_no_machine_record(merge, PROMPT_PAGE)
