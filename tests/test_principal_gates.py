"""A gate's verdict is recorded as the gate; every other merge names its own operation.

Each record has its member, named where it is made: the gate keeping a candidate
(``gate-merge``), stamping its outcome on the suggestion it judged (``gate-outcome``) and
recording a rejected one on its quarantine branch (``quarantine-record``) carry kind
``gate`` whoever started the run, on that run's surface; the loop bringing an observation
home (``observe-merge``) and the bookkeeping around a verdict carry the run's own
principal; a person promoting a loop result (``loop-promote``) carries that person. Commit
subjects are git's or the transaction's: the outcome stamp keeps the review's subject.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from knotica.core import gapfill, source_ingest
from knotica.core.candidate_gate import GATE_ID, gate_principal
from knotica.core.loop import LoopRunner, wrap_harness_result
from knotica.core.loop_promote import loop_promote
from knotica.core.loop_state import loop_state_path
from knotica.core.principal import Principal
from knotica.core.records import GapEvidence, GapRecord, MetricsComponents, MetricsRecord
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.discovery.records import SourceCandidate
from knotica.evals.harness import EvalRunResult
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.store import LocalFSStore
from support.principal import TEST_OPERATION, TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

TOPIC = "agentic-systems"
HARNESS = "fake-principal-gates"
BASELINE = 0.50
CANDIDATE = "loop/c/wound"
RESULT_BRANCH = "loop/r/0123456789ab"
DECLARED_AGENT = Principal("agent", "claude-code", "mcp")


# --- reading a commit back ----------------------------------------------------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    """A commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _block(principal: Principal, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {principal.kind}",
        f"Knotica-Principal-Id: {principal.id}",
        f"Knotica-Surface: {principal.surface}",
        f"Knotica-Operation: {operation}",
    ]


def _gate_block(surface: str, operation: str) -> list[str]:
    return _block(Principal("gate", GATE_ID, surface), operation)


def _last_merge(vault: Path) -> str:
    return run_git(vault, "rev-list", "--merges", "-1", "HEAD").strip()


def _last_commit_touching(vault: Path, path: str) -> str:
    return run_git(vault, "log", "-1", "--format=%H", "--", path).strip()


def _commits_since(vault: Path, base: str) -> list[str]:
    return run_git(vault, "rev-list", "--reverse", "--first-parent", f"{base}..HEAD").split()


# --- a hermetic evaluation over a real clone ----------------------------------------


def _metrics(topic: str, scalar: float, corpus_ref: str) -> MetricsRecord:
    return MetricsRecord(
        topic=topic,
        timestamp="2026-07-22T00:00:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref=corpus_ref,
        artifact_ref=None,
    )


def _fake_evaluate(scalar: float):
    """Clone at the evaluated ref and report ``scalar``; no network, no commit."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="gates-")), ref)
        record = _metrics(topic, scalar, f"git:{clone.head_sha()}")
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _evaluate_while_the_owner_edits(scalar: float):
    """An eval that commits its metrics in the clone while a page lands on the live vault.

    The two sides diverge, so bringing the result home is a real merge commit.
    """

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="gates-")), ref)
        _commit_file(clone.root, f"{topic}/.knotica/eval-note.md", "eval ran\n", "test: eval")
        _commit_file(source_root, f"{topic}/owner-edit.md", "# Owner edit\n", "test: owner edit")
        record = _metrics(topic, scalar, f"git:{clone.head_sha()}")
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _commit_file(root: Path, relative: str, body: str, message: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)
    run_git(root, "commit", "-m", message)


def _runner(vault: Path, evaluate, principal: Principal = DECLARED_AGENT) -> LoopRunner:
    """A runner acting as ``principal`` over a vault whose baseline a person froze."""
    LoopRunner(vault, TOPIC, evaluate=evaluate, principal=TEST_PRINCIPAL).set_baseline(
        BASELINE, harness_version=HARNESS
    )
    return LoopRunner(vault, TOPIC, evaluate=evaluate, branch_prefix="loop/c/", principal=principal)


def _open_candidate(vault: Path) -> None:
    """Land a prompt candidate on ``loop/c/*`` and return to the default branch."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(CANDIDATE, default)
    vcs.checkout_branch(CANDIDATE)
    _commit_file(vault, ".knotica/prompts/query.md", "# candidate query\n", "test: candidate")
    vcs.checkout_branch(default)


# --- a source candidate brought to the gate -----------------------------------------


def _approved_suggestion(vault: Path) -> str:
    store = LocalFSStore(vault)
    gap = GapRecord(
        gap_id="gap-gates",
        topic=TOPIC,
        qa_id="golden-gates",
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
    with VaultTransaction(
        store, vault, TEST_OPERATION, TOPIC, "seed suggestions", principal=TEST_PRINCIPAL
    ) as txn:
        txn.write(gapfill.suggestions_path(TOPIC), body)
    suggestion_id = records[0].suggestion_id
    gapfill.apply_decision(
        store, vault, TOPIC, suggestion_id, decision="approve", principal=TEST_PRINCIPAL
    )
    return suggestion_id


def _publish_source_candidate(vault: Path, suggestion_id: str) -> None:
    """Ingest one page into a real session and publish it onto ``loop/c/*``."""
    handle = source_ingest.open_ingest(LocalFSStore(vault), vault, TOPIC, suggestion_id)
    worktree = next(
        Path(entry["path"])
        for entry in VaultVcs(vault).list_worktrees()
        if entry.get("branch") == handle.candidate
    )
    page = f"{TOPIC}/agent-workflow-memory.md"
    (worktree / page).parent.mkdir(parents=True, exist_ok=True)
    (worktree / page).write_text("# Agent Workflow Memory\n\ningested body\n", encoding="utf-8")
    VaultVcs(worktree).commit_paths(
        [page],
        f"knotica(write_page): {TOPIC} — ingest page",
        principal=TEST_PRINCIPAL,
        operation=TEST_OPERATION,
    )
    source_ingest.publish_ingest(handle)


@pytest.fixture
def headless_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    """A kept source candidate grows the trainset; stand in for its billed client."""
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda: object())
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {})


# --- the gate's principal -----------------------------------------------------------


def test_the_gate_principal_keeps_only_the_surface_of_the_run_that_reached_it() -> None:
    assert gate_principal(DECLARED_AGENT) == Principal("gate", GATE_ID, "mcp")


# --- the candidate gate -------------------------------------------------------------


def test_a_kept_candidate_is_merged_by_the_gate_even_when_a_declared_agent_started_the_run(
    template_vault: Path,
) -> None:
    runner = _runner(template_vault, _fake_evaluate(0.60))
    _open_candidate(template_vault)

    runner.poll_once()

    merge = _last_merge(template_vault)
    assert _trailers(template_vault, merge) == _gate_block("mcp", "gate-merge")
    assert run_git(template_vault, "log", "-1", "--format=%s", merge).startswith("Merge branch")


def test_the_bookkeeping_around_a_kept_candidate_records_the_run_not_the_gate(
    template_vault: Path,
) -> None:
    runner = _runner(template_vault, _fake_evaluate(0.60))
    _open_candidate(template_vault)
    base = git_head_sha(template_vault)

    runner.poll_once()

    merge = _last_merge(template_vault)
    bookkeeping = [sha for sha in _commits_since(template_vault, base) if sha != merge]
    assert bookkeeping, "a kept candidate's pass records its stages"
    assert {tuple(_trailers(template_vault, sha)) for sha in bookkeeping} == {
        tuple(_block(DECLARED_AGENT, "loop-state"))
    }


def test_a_discarded_candidates_record_is_the_gates_and_its_stage_change_the_runs(
    template_vault: Path,
) -> None:
    runner = _runner(template_vault, _fake_evaluate(0.30))
    _open_candidate(template_vault)

    runner.poll_once()

    assert _trailers(template_vault, "HEAD") == _gate_block("mcp", "loop-state")
    assert _trailers(template_vault, "HEAD~1") == _block(DECLARED_AGENT, "loop-state")


def test_a_stale_baseline_refusal_is_recorded_by_the_gate_like_a_discard(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_fake_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version="an-older-instrument")
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_fake_evaluate(0.60),
        branch_prefix="loop/c/",
        principal=DECLARED_AGENT,
    )
    _open_candidate(template_vault)

    runner.poll_once()

    assert _trailers(template_vault, "HEAD") == _gate_block("mcp", "loop-state")


# --- the source gate ----------------------------------------------------------------


def test_a_refused_source_candidates_quarantine_is_recorded_by_the_gate(
    template_vault: Path,
) -> None:
    suggestion_id = _approved_suggestion(template_vault)
    _publish_source_candidate(template_vault, suggestion_id)
    runner = _runner(template_vault, _fake_evaluate(0.30))

    runner.poll_once()

    quarantine = f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"
    assert _trailers(template_vault, quarantine) == _gate_block("mcp", "quarantine-record")
    assert run_git(template_vault, "log", "-1", "--format=%s", quarantine).startswith(
        "knotica(loop): "
    )


def test_a_refused_source_candidates_loop_state_record_is_the_gates_not_the_runs(
    template_vault: Path,
) -> None:
    suggestion_id = _approved_suggestion(template_vault)
    _publish_source_candidate(template_vault, suggestion_id)
    runner = _runner(template_vault, _fake_evaluate(0.30))

    runner.poll_once()

    kinds = run_git(
        template_vault, "log", "-1", "--format=%(trailers:key=Knotica-Principal-Kind,valueonly)"
    )
    assert kinds.strip() == "gate"
    assert _trailers(template_vault, "HEAD") == _gate_block("mcp", "loop-state")


def test_a_refused_source_candidates_stamp_is_the_gates_outcome_under_the_review_subject(
    template_vault: Path,
) -> None:
    suggestion_id = _approved_suggestion(template_vault)
    _publish_source_candidate(template_vault, suggestion_id)
    runner = _runner(template_vault, _fake_evaluate(0.30))

    runner.poll_once()

    stamp = _last_commit_touching(template_vault, gapfill.suggestions_path(TOPIC))
    assert run_git(template_vault, "log", "-1", "--format=%s", stamp).startswith(
        "knotica(suggestion_review): "
    )
    assert _trailers(template_vault, stamp) == _gate_block("mcp", "gate-outcome")


def test_a_kept_source_candidate_is_merged_by_the_gate_and_stamped_as_its_outcome(
    template_vault: Path, headless_trainset_grower: None
) -> None:
    suggestion_id = _approved_suggestion(template_vault)
    _publish_source_candidate(template_vault, suggestion_id)
    runner = _runner(template_vault, _fake_evaluate(0.60))

    runner.poll_once()

    stamp = _last_commit_touching(template_vault, gapfill.suggestions_path(TOPIC))
    assert _trailers(template_vault, _last_merge(template_vault)) == _gate_block(
        "mcp", "gate-merge"
    )
    assert run_git(template_vault, "log", "-1", "--format=%s", stamp).startswith(
        "knotica(suggestion_review): "
    )
    assert _trailers(template_vault, stamp) == _gate_block("mcp", "gate-outcome")


# --- the observe leg ----------------------------------------------------------------


def test_bringing_an_observation_home_records_an_observe_merge_by_the_run(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate_while_the_owner_edits(0.70),
        principal=DECLARED_AGENT,
    )

    runner.observe_default()

    assert _trailers(template_vault, _last_merge(template_vault)) == _block(
        DECLARED_AGENT, "observe-merge"
    )
    assert _trailers(template_vault, "HEAD") == _block(DECLARED_AGENT, "loop-state")


# --- a person's loop promote --------------------------------------------------------


def _result_branch_beside_the_default(vault: Path, *, both_touch: str | None = None) -> None:
    """A loop result branch and a default branch that each gained a commit since forking."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(RESULT_BRANCH, default)
    vcs.checkout_branch(RESULT_BRANCH)
    _commit_file(vault, both_touch or f"{TOPIC}/.knotica/result.md", "result\n", "test: result")
    vcs.checkout_branch(default)
    _commit_file(vault, both_touch or f"{TOPIC}/owner-edit.md", "owner\n", "test: owner edit")


def test_a_person_promoting_a_loop_result_records_a_loop_promote_by_that_person(
    template_vault: Path,
) -> None:
    _result_branch_beside_the_default(template_vault)

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert result["merged"] is True, result
    assert _trailers(template_vault) == _block(TEST_PRINCIPAL, "loop-promote")


def test_a_promote_that_resolves_a_loop_state_conflict_still_records_the_loop_promote(
    template_vault: Path,
) -> None:
    _result_branch_beside_the_default(template_vault, both_touch=loop_state_path(TOPIC))

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert result["merged"] is True, result
    assert _trailers(template_vault) == _block(TEST_PRINCIPAL, "loop-promote")


def test_the_branches_dispatcher_records_the_declared_principal_on_a_loop_promote(
    template_vault: Path,
) -> None:
    _result_branch_beside_the_default(template_vault)

    _dispatch_payload(
        LocalFSStore(template_vault),
        template_vault,
        action="promote_loop",
        topic=TOPIC,
        branch=RESULT_BRANCH,
        kind="",
        mode="apply",
        principal=DECLARED_AGENT,
    )

    assert _trailers(template_vault) == _block(DECLARED_AGENT, "loop-promote")
