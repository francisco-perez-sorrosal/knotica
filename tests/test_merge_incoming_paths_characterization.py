"""Characterization: no merge the product performs brings in a loop state, a noise record or a golden set.

Every merge into the default branch goes through ``VaultVcs.merge_branch``. For each
kind of merge the product performs today, this file builds the incoming commits with the
code that makes them in production and reads the paths they change just before the merge
happens.

What is real: the evaluation (``run_eval`` clones the vault, scores the golden set and
commits its record, manifest and log in the clone), the observe and gate passes that
fetch that clone home and merge it, a real ingest session for the source candidate, a
real compile run, and the promote entry points. What is scripted: the model (a
``FakeLLMClient`` answers and grades every question) and the compile run's optimizer and
comparator. What is hand-built: the prompt candidate branch (nothing in the product
creates one; its neighbours build it the same way) and the golden set, seeded by a
shared test factory.

What it pins is what the code does today, not what a guard would want: a topic's
``.knotica/loop-state.json``, the paths under its ``.knotica/noise/`` and its frozen golden
set (``golden.jsonl`` and ``MANIFEST.json`` in ``.knotica/datasets/``) are written on the
default branch by their own writers, so a merge brings none of them in. A merge that is
about to do so is a change of behaviour these tests are there to flag. The training set
(``qa.jsonl``) is not among them: a kept source candidate grows it on the default branch,
after its merge, by the grower's own commit. Nor does an observation bring home a
person's freeze of a new golden set, made on the default branch while it evaluated. Nor
does any of them bring in one of git's own control files (``.gitattributes``,
``.gitignore``, ``.gitmodules``, at any depth).

Each test also asserts the incoming commits carry the kind's own content, so a merge that
brought in nothing at all cannot pass for one that brought in nothing it should not.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from knotica.core.branch_namespaces import RESULT_BRANCH_PREFIX
from knotica.core.loop import wrap_harness_result
from knotica.core.operation_classes import MergeOperation
from knotica.evals import judge
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.evals.cache import ResponseCache
from knotica.evals.config import harness_version
from knotica.evals.golden import freeze
from knotica.evals.golden.contract import golden_dataset_path, golden_manifest_path
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.programs.query import bootstrap_query_artifact
from knotica.store import LocalFSStore
from support.baseline_moved import set_by_hand
from support.bound import (
    LoopRunner,
    RealVaultVcs,
    VaultVcs,
    compile_promote,
    loop_promote,
    run_compile,
    run_eval,
)
from support.source_candidate import approved_suggestion, publish_source_candidate
from support.principal import TEST_PRINCIPAL
from support.trainset import populate_query_trainset
from support.vault import run_git

TOPIC = "agentic-systems"
INSTRUMENT = harness_version(judge.JUDGE_PROMPT_HASH)
BASELINE = 0.01
RESOLVING_CITATION = "wang2024awm"
GOLDEN_SIZE = 3
# What the harness commits in its clone: the record, the run's manifest and the frozen budget.
EVALUATION_PATHS = (
    f"{TOPIC}/.knotica/metrics.jsonl",
    f"{TOPIC}/.knotica/eval-runs/gen-1/manifest.json",
    f"{TOPIC}/.knotica/eval.toml",
)
CANDIDATE = "loop/c/wound"
COMPILED_ARTIFACT = f"{TOPIC}/.knotica/compiled/query_v1.json"
COMPILED_MANIFEST = f"{TOPIC}/.knotica/compiled/MANIFEST.json"
FROZEN_GOLDEN_SET = frozenset(
    path.casefold() for path in (golden_dataset_path(TOPIC), golden_manifest_path(TOPIC))
)
TRAINING_SET = qa_dataset_path(TOPIC)
GIT_CONTROL_FILES = frozenset({".gitattributes", ".gitignore", ".gitmodules"})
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


def _is_a_frozen_golden_set_file(path: str) -> bool:
    # Case-folded: on a case-insensitive filesystem another spelling lands on the real file.
    return path.casefold() in FROZEN_GOLDEN_SET


def _is_a_git_control_file(path: str) -> bool:
    # At any depth, case-folded: each one changes how git reads, writes or tracks the vault.
    return path.rsplit("/", 1)[-1].casefold() in GIT_CONTROL_FILES


@pytest.fixture
def incoming_merges(monkeypatch: pytest.MonkeyPatch, template_vault: Path) -> list[IncomingMerge]:
    """Record, before git merges it, what every merge the product makes would bring in.

    The merges into the vault: the gate also tries one in a clone it throws away."""
    merges: list[IncomingMerge] = []
    real_merge_branch = RealVaultVcs.merge_branch

    def recording_merge_branch(self: RealVaultVcs, branch: str, **kwargs: Any) -> str:
        if self.root.resolve() == template_vault.resolve():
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
    merge: IncomingMerge, *content_paths: str
) -> None:
    missing = sorted(set(content_paths) - merge.paths)
    assert not missing, (
        f"the {merge.operation.trailer} merge of {merge.branch} should bring in "
        f"{missing}; it changes {sorted(merge.paths)}"
    )
    machine_records = sorted(path for path in merge.paths if _is_loop_state_or_noise_record(path))
    assert not machine_records, (
        f"the {merge.operation.trailer} merge of {merge.branch} brings in a loop state or "
        f"a noise record: {machine_records}"
    )
    golden_set = sorted(path for path in merge.paths if _is_a_frozen_golden_set_file(path))
    assert not golden_set, (
        f"the {merge.operation.trailer} merge of {merge.branch} brings in a frozen golden "
        f"set: {golden_set}"
    )
    control_files = sorted(path for path in merge.paths if _is_a_git_control_file(path))
    assert not control_files, (
        f"the {merge.operation.trailer} merge of {merge.branch} brings in one of git's own "
        f"control files: {control_files}"
    )


# --- a hermetic evaluation over a real clone -----------------------------------------


def _commit_file(root: Path, relative: str, body: str, message: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)
    run_git(root, "commit", "-m", message)


def _scripted_client() -> FakeLLMClient:
    """One canned payload serves the worker and the judge: the only thing faked is the model."""
    payload = {
        "answer": "Agentic memory distils reusable routines from past episodes.",
        "citations": [RESOLVING_CITATION],
        "reasoning": "the candidate matches the reference",
        "score": 0.8,
    }
    return FakeLLMClient(
        Completion(text=json.dumps(payload), usage=TokenUsage(input_tokens=120, output_tokens=60))
    )


def _evaluate_with_the_real_harness(topic: str, source_root: Path, ref: str | None):
    """The product's own evaluation of ``ref``: clone, score, commit the record in the clone."""
    result = run_eval(
        topic,
        source_root=source_root,
        ref=ref,
        llm_client=_scripted_client(),
        cache=ResponseCache(),
    )
    return wrap_harness_result(result)


@pytest.fixture
def evaluable_vault(template_vault: Path) -> Path:
    """A vault whose topic has the frozen golden set an evaluation needs, committed."""
    # ``dspy`` lives in the eval-only dependency group: only a real evaluation needs it.
    pytest.importorskip("dspy")
    populate_query_trainset(
        LocalFSStore(template_vault), template_vault, TOPIC, golden_n=GOLDEN_SIZE
    )
    return template_vault


def _runner_over_a_frozen_baseline(vault: Path) -> LoopRunner:
    set_by_hand(vault, BASELINE, harness_version=INSTRUMENT)
    return LoopRunner(
        vault, TOPIC, evaluate=_evaluate_with_the_real_harness, branch_prefix="loop/c/"
    )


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
    evaluated = _evaluate_with_the_real_harness(TOPIC, vault, evaluated_sha)
    branch = f"{RESULT_BRANCH_PREFIX}{evaluated_sha[:12]}"
    VaultVcs(vault).fetch_ref_from(evaluated.clone_root, "HEAD", branch)
    return branch


# --- a source candidate -----------------------------------------------------------------


def _approved_suggestion(vault: Path) -> str:
    return approved_suggestion(
        vault, LocalFSStore(vault), qa_id="golden-merge-paths", gap_id="gap-merge-paths"
    )


def _publish_source_candidate(vault: Path, suggestion_id: str) -> None:
    publish_source_candidate(vault, LocalFSStore(vault), suggestion_id, page=SOURCE_PAGE)


@pytest.fixture
def headless_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    """A kept source candidate grows the trainset; stand in for its billed client."""
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda: object())
    monkeypatch.setattr("knotica.evals.train_bootstrap.bootstrap_trainset", lambda *_a, **_k: {})


# --- the merges --------------------------------------------------------------------------


def test_bringing_an_observation_home_merges_only_the_evaluations_own_record(
    evaluable_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    runner = LoopRunner(
        evaluable_vault, TOPIC, evaluate=_evaluate_with_the_real_harness, arena_enabled=False
    )
    _commit_file(evaluable_vault, f"{TOPIC}/observed-note.md", "# note\n", "test: content")

    runner.observe_default()

    merge = _the_one_merge(incoming_merges, MergeOperation.OBSERVE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, *EVALUATION_PATHS)


def test_keeping_a_source_candidate_merges_the_ingested_page_and_no_machine_record(
    evaluable_vault: Path,
    incoming_merges: list[IncomingMerge],
    headless_trainset_grower: None,
) -> None:
    suggestion_id = _approved_suggestion(evaluable_vault)
    _publish_source_candidate(evaluable_vault, suggestion_id)
    runner = _runner_over_a_frozen_baseline(evaluable_vault)

    runner.poll_once()

    merge = _the_one_merge(incoming_merges, MergeOperation.GATE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, SOURCE_PAGE, *EVALUATION_PATHS)


def _synthesizing_client() -> FakeLLMClient:
    """The grower's model, scripted: two grounded pairs per page, the only thing faked."""
    pairs = [
        {"question": "What does agent workflow memory store?", "answer": "Reusable routines."},
        {"question": "Where do those routines come from?", "answer": "Past episodes."},
    ]
    return FakeLLMClient(
        Completion(text=json.dumps(pairs), usage=TokenUsage(input_tokens=90, output_tokens=40))
    )


def test_a_kept_source_candidate_grows_the_training_set_after_its_merge_not_by_it(
    evaluable_vault: Path,
    incoming_merges: list[IncomingMerge],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", _synthesizing_client)
    suggestion_id = _approved_suggestion(evaluable_vault)
    _publish_source_candidate(evaluable_vault, suggestion_id)
    runner = _runner_over_a_frozen_baseline(evaluable_vault)

    runner.poll_once()

    merge = _the_one_merge(incoming_merges, MergeOperation.GATE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, SOURCE_PAGE, *EVALUATION_PATHS)
    assert TRAINING_SET not in merge.paths, sorted(merge.paths)
    grown = (evaluable_vault / TRAINING_SET).read_text(encoding="utf-8")
    assert "What does agent workflow memory store?" in grown, "the grower ran, unstubbed"
    grown_by = run_git(evaluable_vault, "log", "-1", "--format=%P", "--", TRAINING_SET).split()
    assert len(grown_by) == 1, "the grower's own commit on the default branch, not a merge"


def _evaluate_while_a_person_freezes_a_golden_set(topic: str, source_root: Path, ref: str | None):
    evaluated = _evaluate_with_the_real_harness(topic, source_root, ref)
    accepted = [{"question": "Which golden question did the person add?", "reference_answer": "x"}]
    freeze(LocalFSStore(source_root), source_root, topic, accepted, TEST_PRINCIPAL)
    return evaluated


@pytest.mark.filterwarnings("ignore::knotica.evals.golden.GoldenSetFloorWarning")
def test_an_observation_does_not_bring_home_a_golden_set_a_person_froze_while_it_evaluated(
    evaluable_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    runner = LoopRunner(
        evaluable_vault,
        TOPIC,
        evaluate=_evaluate_while_a_person_freezes_a_golden_set,
        arena_enabled=False,
    )
    _commit_file(evaluable_vault, f"{TOPIC}/observed-note.md", "# note\n", "test: content")

    runner.observe_default()

    merge = _the_one_merge(incoming_merges, MergeOperation.OBSERVE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, *EVALUATION_PATHS)
    frozen = (evaluable_vault / golden_dataset_path(TOPIC)).read_text(encoding="utf-8")
    assert "Which golden question did the person add?" in frozen, "the person's freeze stands"


def test_keeping_a_prompt_candidate_merges_the_prompt_and_no_machine_record(
    evaluable_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    runner = _runner_over_a_frozen_baseline(evaluable_vault)
    _open_prompt_candidate(evaluable_vault)

    runner.poll_once()

    merge = _the_one_merge(incoming_merges, MergeOperation.GATE_MERGE)
    _assert_brings_in_its_content_and_no_machine_record(merge, PROMPT_PAGE, *EVALUATION_PATHS)


def test_a_loop_promote_of_a_result_branch_merges_only_the_evaluations_own_record(
    evaluable_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    _commit_file(evaluable_vault, f"{TOPIC}/evaluated-note.md", "# note\n", "test: content")
    branch = _fetch_result_branch(evaluable_vault, VaultVcs(evaluable_vault).head_sha())

    promoted = loop_promote(
        LocalFSStore(evaluable_vault), evaluable_vault, TOPIC, branch, apply=True
    )

    assert promoted["merged"] is True, promoted
    merge = _the_one_merge(incoming_merges, MergeOperation.LOOP_PROMOTE)
    _assert_brings_in_its_content_and_no_machine_record(merge, *EVALUATION_PATHS)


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
    _assert_brings_in_its_content_and_no_machine_record(merge, COMPILED_ARTIFACT, COMPILED_MANIFEST)


def test_promoting_a_loop_candidate_through_the_branches_gate_merges_no_machine_record(
    evaluable_vault: Path, incoming_merges: list[IncomingMerge]
) -> None:
    candidate_tip = _open_prompt_candidate(evaluable_vault)
    _fetch_result_branch(evaluable_vault, candidate_tip)

    _dispatch_payload(
        LocalFSStore(evaluable_vault),
        evaluable_vault,
        action="promote",
        topic=TOPIC,
        branch=CANDIDATE,
        kind="loop",
        mode="apply",
        principal=TEST_PRINCIPAL,
    )

    merge = _the_one_merge(incoming_merges, MergeOperation.LOOP_PROMOTE)
    _assert_brings_in_its_content_and_no_machine_record(merge, PROMPT_PAGE, *EVALUATION_PATHS)
