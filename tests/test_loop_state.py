"""Unit tests for :mod:`knotica.core.loop_state` and gate derivation."""

from pathlib import Path

import pytest

from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    LoopState,
    compute_gate,
    empty_loop_state,
    read_loop_state,
    write_baseline_policy,
)
from knotica.core.status import gather_wiki_status
from knotica.store import LocalFSStore
from support.bound import CompileStage, CompileState, seed_baseline, write_compile_state
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_commit_subjects

TOPIC = "agentic-systems"


def test_loop_state_round_trip(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    state = empty_loop_state(TOPIC).model_copy(
        update={
            "baseline_scalar": 0.5707,
            "baseline_harness_version": "h1",
            "stage": LoopStage.idle,
        }
    )
    written = seed_baseline(store, template_vault, state, title="seed baseline")
    loaded = read_loop_state(store, TOPIC)
    assert loaded is not None
    assert loaded.baseline_scalar == 0.5707
    assert loaded.schema_version == 1
    assert loaded.updated_at >= written.updated_at or loaded.topic == TOPIC


def test_compute_gate_unknown_without_baseline() -> None:
    gate = compute_gate(None, last_scalar=0.6, golden_in_force=None)
    assert gate == {"state": "unknown", "baseline": None, "last_scalar": 0.6}


def test_compute_gate_pass_fail_and_harness_mismatch() -> None:
    state = LoopState(
        topic=TOPIC,
        baseline_scalar=0.57,
        baseline_harness_version="h1",
    )
    assert (
        compute_gate(state, last_scalar=0.58, last_harness_version="h1", golden_in_force=None)[
            "state"
        ]
        == "pass"
    )
    assert (
        compute_gate(state, last_scalar=0.56, last_harness_version="h1", golden_in_force=None)[
            "state"
        ]
        == "fail"
    )
    assert (
        compute_gate(state, last_scalar=0.58, last_harness_version="h2", golden_in_force=None)[
            "state"
        ]
        == "unknown"
    )


def test_wiki_status_surfaces_gate_from_loop_state(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    seed_baseline(
        store,
        template_vault,
        empty_loop_state(TOPIC).model_copy(
            update={
                "baseline_scalar": 0.57,
                "baseline_harness_version": "h1",
                "last_scalar": 0.56,
                "last_harness_version": "h1",
                "last_decision": LoopDecision.fail,
                "stage": LoopStage.failed,
            }
        ),
        title="seed fail gate",
    )
    payload = gather_wiki_status(store, template_vault, topic=TOPIC)
    assert payload["gate"]["state"] == "fail"
    assert payload["gate"]["baseline"] == 0.57
    assert payload["gate"]["last_scalar"] == 0.56
    assert payload["loop"]["stage"] == "failed"
    assert payload["loop"]["last_decision"] == "fail"


def test_wiki_status_lists_pending_loop_candidates(template_vault: Path) -> None:
    from knotica.core.vcs import VaultVcs
    from support.vault import run_git

    store = LocalFSStore(template_vault)
    seed_baseline(
        store,
        template_vault,
        empty_loop_state(TOPIC).model_copy(update={"baseline_scalar": 0.57}),
        title="seed baseline",
    )
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    branch = "loop/c/wound-demo"
    if vcs.branch_exists(branch):
        vcs.delete_branch(branch, force=True)
    vcs.create_branch(branch, default)
    vcs.checkout_branch(branch)
    wound = template_vault / TOPIC / ".knotica" / "prompts" / "query.md"
    wound.parent.mkdir(parents=True, exist_ok=True)
    wound.write_text("# wounded\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: wound branch")
    vcs.checkout_branch(default)

    payload = gather_wiki_status(store, template_vault, topic=TOPIC)
    assert payload["loop"]["baseline_frozen"] is True
    assert payload["loop"]["baseline_scalar"] == 0.57
    pending = payload["loop"]["pending_candidates"]
    assert len(pending) == 1
    assert pending[0]["branch"] == branch
    assert pending[0]["pending"] is True


def test_wiki_status_falls_back_to_compile_scalar_without_baseline(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    write_compile_state(
        store,
        template_vault,
        CompileState(
            topic=TOPIC,
            stage=CompileStage.completed,
            scalar_before=0.4,
            scalar_after=0.55,
        ),
        title="compile done",
    )

    payload = gather_wiki_status(store, template_vault, topic=TOPIC)
    assert payload["gate"]["state"] == "unknown"
    assert payload["gate"]["baseline"] is None
    assert payload["gate"]["last_scalar"] == pytest.approx(0.55)
    assert payload["loop"]["baseline_frozen"] is False
    assert payload["compile"]["scalar_after"] == pytest.approx(0.55)


def test_the_baseline_policy_is_written_without_a_runner(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    before = git_commit_count(template_vault)

    written = write_baseline_policy(store, template_vault, TOPIC, "best", TEST_PRINCIPAL)

    assert written.baseline_policy == "best"
    stored = read_loop_state(store, TOPIC)
    assert stored is not None
    assert stored.baseline_policy == "best"
    assert git_commit_count(template_vault) == before + 1
    assert "baseline policy best" in git_commit_subjects(template_vault)[0]


def test_the_baseline_policy_is_cleaned_before_it_is_checked(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)

    written = write_baseline_policy(store, template_vault, TOPIC, "  BEST ", TEST_PRINCIPAL)

    assert written.baseline_policy == "best"


def test_a_baseline_policy_keeps_the_baseline_already_stored(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    seeded = empty_loop_state(TOPIC).model_copy(
        update={"baseline_scalar": 0.5707, "baseline_harness_version": "h1"}
    )
    seed_baseline(store, template_vault, seeded, title="seed baseline")

    written = write_baseline_policy(store, template_vault, TOPIC, "best", TEST_PRINCIPAL)

    assert written.baseline_scalar == 0.5707
    assert written.baseline_harness_version == "h1"


def test_a_policy_that_is_neither_latest_nor_best_is_refused_and_writes_nothing(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)
    before = git_commit_count(template_vault)

    with pytest.raises(ValueError, match="'latest' or 'best'"):
        write_baseline_policy(store, template_vault, TOPIC, "worst", TEST_PRINCIPAL)

    assert git_commit_count(template_vault) == before
    assert read_loop_state(store, TOPIC) is None
