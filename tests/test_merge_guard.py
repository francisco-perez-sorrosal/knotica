"""No merge into the default branch brings in a topic's loop state or a measurement record.

Both are written on the default branch by their own writers, under the vault lock and
behind the writer's guards. A branch built outside knotica could otherwise carry a
baseline, a band or a measurement past every one of those guards, so ``merge_branch``
reads what the branch changes since it forked and refuses, naming the file, before git
merges anything. Every caller that merges is driven here with a forged branch: the
observe merge, the gate, a person's loop promote (directly and through the branches
dispatcher) and a compile promote.

What the incoming side changes is read from the fork point, so a loop state the default
branch itself wrote after a branch forked never counts against that branch.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from knotica.core.compile_promote import compile_promote
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopRunner, wrap_harness_result
from knotica.core.loop_promote import loop_promote
from knotica.core.loop_state import loop_state_path, read_loop_state
from knotica.core.operation_classes import MergeOperation
from knotica.core.principal import Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.evals.harness import EvalRunResult
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.store import LocalFSStore
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

TOPIC = "agentic-systems"
HARNESS = "fake-merge-guard"
BASELINE = 0.50
LOOP_STATE = loop_state_path(TOPIC)
NOISE_RECORD = f"{TOPIC}/.knotica/noise/20261208T101500Z-0a1b2c3d.json"
CONTENT_PAGE = f"{TOPIC}/forged-branch-page.md"
SIDE = "outside/forged"
RESULT_BRANCH = "loop/r/0123456789ab"
COMPILE_BRANCH = f"compile/{TOPIC}/0123456789ab"
CANDIDATE = "loop/c/forged"
AN_AGENT = Principal("agent", "claude-code", "mcp")
FORGED_LOOP_STATE = json.dumps(
    {"schema_version": 1, "topic": TOPIC, "baseline_scalar": 0.99, "baseline_harness": HARNESS}
)


# --- building a branch outside knotica -------------------------------------------------


def _commit_file(root: Path, relative: str, body: str, message: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)
    run_git(root, "commit", "-m", message)


def _branch_carrying(vault: Path, branch: str, relative: str, body: str) -> None:
    """Fork ``branch`` from the default branch, commit one file on it, come back."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(branch, default)
    vcs.checkout_branch(branch)
    _commit_file(vault, CONTENT_PAGE, "# a page\n", "outside: page")
    _commit_file(vault, relative, body, "outside: forged")
    vcs.checkout_branch(default)


def _head_and_file(vault: Path, relative: str) -> tuple[str, bool]:
    return VaultVcs(vault).head_sha(), (vault / relative).exists()


# --- the guard itself -------------------------------------------------------------------


def test_merging_a_branch_that_forges_a_topics_loop_state_is_refused_naming_the_file(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, SIDE, LOOP_STATE, FORGED_LOOP_STATE)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=LOOP_STATE) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (LOOP_STATE,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)


def test_merging_a_branch_that_carries_a_noise_record_is_refused_naming_the_file(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, SIDE, NOISE_RECORD, "{}\n")
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=NOISE_RECORD):
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert _head_and_file(template_vault, NOISE_RECORD) == (before, False)


def test_a_branch_carrying_the_loop_state_under_another_case_is_refused(
    template_vault: Path,
) -> None:
    # A case-insensitive filesystem writes this spelling onto the real loop state.
    upper_case = f"{TOPIC}/.knotica/LOOP-STATE.JSON"
    _branch_carrying(template_vault, SIDE, upper_case, FORGED_LOOP_STATE)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert refused.value.paths == (upper_case,)


def test_a_loop_state_under_a_topic_named_outside_ascii_is_read_unquoted_and_refused(
    template_vault: Path,
) -> None:
    # git quotes a non-ASCII path by default; a quoted path ends in a quote, not the name.
    forged = loop_state_path("t\N{LATIN SMALL LETTER O WITH ACUTE}pico")
    _branch_carrying(template_vault, SIDE, forged, FORGED_LOOP_STATE)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert refused.value.paths == (forged,)


def test_a_branch_that_renames_the_loop_state_away_is_refused_naming_the_loop_state(
    template_vault: Path,
) -> None:
    _commit_file(template_vault, LOOP_STATE, FORGED_LOOP_STATE, "default: its own state")
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    run_git(template_vault, "mv", LOOP_STATE, f"{LOOP_STATE}.bak")
    run_git(template_vault, "commit", "-m", "outside: move the state away")
    vcs.checkout_branch(default)

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert refused.value.paths == (LOOP_STATE,)
    assert (template_vault / LOOP_STATE).exists()


def test_an_ordinary_content_branch_still_merges(template_vault: Path) -> None:
    _branch_carrying(template_vault, SIDE, f"{TOPIC}/.knotica/metrics.jsonl", "{}\n")
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / CONTENT_PAGE).exists()


def test_a_loop_state_the_default_branch_wrote_after_the_fork_does_not_count_against_a_branch(
    template_vault: Path,
) -> None:
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    _commit_file(template_vault, CONTENT_PAGE, "# a page\n", "outside: page")
    vcs.checkout_branch(default)
    _commit_file(template_vault, LOOP_STATE, FORGED_LOOP_STATE, "default: its own state")

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.OBSERVE_MERGE)

    assert (template_vault / CONTENT_PAGE).exists()


# --- every caller that merges -----------------------------------------------------------


def test_a_person_promoting_a_result_branch_that_forges_the_loop_state_is_refused(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)
    before = VaultVcs(template_vault).head_sha()

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert LOOP_STATE in result["error"]["message"], result
    assert _head_and_file(template_vault, LOOP_STATE) == (before, False)


def test_a_promote_of_a_branch_carrying_a_loop_state_reports_the_git_error_and_no_merge_is_left(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert result["error"]["code"] == ErrorCode.GIT_ERROR.value, result
    assert LOOP_STATE in result["error"]["message"]
    assert not VaultVcs(template_vault).is_merge_in_progress()


def test_the_branches_dispatcher_refuses_a_loop_promote_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)
    before = VaultVcs(template_vault).head_sha()

    with pytest.raises(KnoticaError, match=LOOP_STATE):
        _dispatch_payload(
            LocalFSStore(template_vault),
            template_vault,
            action="promote_loop",
            topic=TOPIC,
            branch=RESULT_BRANCH,
            kind="",
            mode="apply",
            principal=AN_AGENT,
        )

    assert _head_and_file(template_vault, LOOP_STATE) == (before, False)


def test_a_compile_promote_of_a_branch_that_carries_a_noise_record_is_refused(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, COMPILE_BRANCH, NOISE_RECORD, "{}\n")
    before = VaultVcs(template_vault).head_sha()

    result = compile_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        COMPILE_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert NOISE_RECORD in result["error"]["message"], result
    assert _head_and_file(template_vault, NOISE_RECORD) == (before, False)


# --- the loop's own merges: a hermetic evaluation over a real clone ---------------------


def _metrics(topic: str, scalar: float, corpus_ref: str) -> MetricsRecord:
    return MetricsRecord(
        topic=topic,
        timestamp="2026-12-08T00:00:00Z",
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


def _evaluate(scalar: float, *, forge_in_clone: bool = False):
    """Clone at the evaluated ref and report ``scalar``; optionally forge a loop state there."""

    def evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="guard-")), ref)
        if forge_in_clone:
            _commit_file(clone.root, LOOP_STATE, FORGED_LOOP_STATE, "outside: forged")
        record = _metrics(topic, scalar, f"git:{clone.head_sha()}")
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return evaluate


def _stored_baseline(vault: Path) -> float | None:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    return None if state is None else state.baseline_scalar


def test_the_observe_merge_refuses_an_evaluation_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.70, forge_in_clone=True), principal=AN_AGENT
    )
    _commit_file(template_vault, CONTENT_PAGE, "# observed\n", "test: content")

    with pytest.raises(MachineRecordMergeError, match=LOOP_STATE):
        runner.observe_default()

    assert not VaultVcs(template_vault).is_merge_in_progress()
    assert _stored_baseline(template_vault) != json.loads(FORGED_LOOP_STATE)["baseline_scalar"]


def test_the_gate_refuses_to_keep_a_candidate_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version=HARNESS)
    _branch_carrying(template_vault, CANDIDATE, LOOP_STATE, FORGED_LOOP_STATE)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert LOOP_STATE in str(refused.value.__cause__)
    assert not (template_vault / CONTENT_PAGE).exists()
    assert _stored_baseline(template_vault) == BASELINE


def test_the_gate_reports_a_refused_merge_by_the_paths_it_refused_and_the_guards_way_out(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version=HARNESS)
    _branch_carrying(template_vault, CANDIDATE, LOOP_STATE, FORGED_LOOP_STATE)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert LOOP_STATE in refused.value.message
    assert "unknown paths" not in refused.value.message
    assert "colliding generation" not in refused.value.fix
    assert "loop state" in refused.value.fix
    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded is not None and recorded.last_error is not None
    assert "refused" in recorded.last_error and LOOP_STATE in recorded.last_error
    assert refused.value.fix in recorded.last_error, recorded.last_error
