"""The bound test helpers supply the principal and operation a legacy test never named.

Every name ``support.bound`` exports stands in for a real one, so the checks here
pin what a migrated test relies on: the principal arrives unless the caller names
its own, a legacy string operation reaches the member that records it, and a name
the module does not bind is the real module's.
"""

from pathlib import Path

import pytest
from support import bound
from support.principal import TEST_OPERATION, TEST_PRINCIPAL
from support.vault import run_git

from knotica.core import arena as real_arena
from knotica.core import arena_eval as real_arena_eval
from knotica.core import arena_resolve as real_arena_resolve
from knotica.core import baseline_probe as real_baseline_probe
from knotica.core import branch_delete as real_branch_delete
from knotica.core import datasets_inventory as real_datasets_inventory
from knotica.core import gapfill as real_gapfill
from knotica.core import loop as real_loop
from knotica.core import loop_promote as real_loop_promote
from knotica.core import operations as real_operations
from knotica.core.loop import LoopRunner as RealLoopRunner
from knotica.core.loop_state import empty_loop_state
from knotica.core.operation_classes import (
    CommitOperation,
    MergeOperation,
    TransactionOperation,
    read_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.transaction import LOG_PATH as RealLogPath
from knotica.core.transaction import VaultTransaction as RealVaultTransaction
from knotica.core.vcs import GitError as RealGitError
from knotica.core.vcs import VaultVcs as RealVaultVcs
from knotica.store import LocalFSStore

OWN_PRINCIPAL = Principal("agent", "own-agent", "mcp")
# The baseline policy is an instrument commit, which only a person makes.
OWN_PERSON = Principal("human", "own-person", "mcp")
PAGE = "agentic-systems/bound-helpers.md"
TOPIC = "agentic-systems"


def _recorded(vault: Path) -> tuple[Principal, CommitOperation]:
    commit = read_trailer_block(run_git(vault, "log", "-1", "--format=%B"))
    assert commit is not None, "the head commit carries no trailer block"
    return commit.principal, commit.operation


def test_a_bound_function_supplies_the_test_principal() -> None:
    @bound.bound
    def acting(*, principal: Principal | None = None) -> Principal | None:
        return principal

    assert acting() == TEST_PRINCIPAL


def test_an_explicit_principal_wins_over_the_bound_one() -> None:
    @bound.bound
    def acting(*, principal: Principal | None = None) -> Principal | None:
        return principal

    assert acting(principal=OWN_PRINCIPAL) == OWN_PRINCIPAL
    assert acting(principal=None) is None


def test_a_principal_passed_by_position_is_not_supplied_a_second_time() -> None:
    @bound.bound
    def acting(first: int, principal: Principal | None = None) -> Principal | None:
        return principal

    assert acting(1, OWN_PRINCIPAL) == OWN_PRINCIPAL


def test_a_bound_function_keeps_the_name_of_the_function_it_wraps() -> None:
    assert bound.scaffold_vault.__name__ == "scaffold_vault"
    assert bound.build_loop_runner.__name__ == "build_loop_runner"


def test_the_legacy_seed_name_maps_to_the_test_operation(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    with bound.VaultTransaction(store, template_vault, "test_seed", "agentic-systems", "x") as txn:
        txn.write(PAGE, "# Bound\n")

    assert _recorded(template_vault) == (
        TEST_PRINCIPAL,
        TEST_OPERATION,
    )


@pytest.mark.parametrize(
    ("name", "member"),
    [
        ("write_page", TransactionOperation.WRITE_PAGE),
        ("store_source", TransactionOperation.STORE_SOURCE),
        ("eval", TransactionOperation.EVAL_RECORD),
        ("loop", TransactionOperation.LOOP_STATE),
        ("curate_example", TransactionOperation.CURATE_EXAMPLE),
    ],
    ids=["unique", "unique-again", "one-record", "several-records", "decisions-only"],
)
def test_a_subject_name_maps_to_the_record_member_that_carries_it(
    name: str, member: TransactionOperation
) -> None:
    assert bound.operation_for(name) is member


def test_an_unknown_operation_name_is_refused() -> None:
    with pytest.raises(ValueError, match="Write Page"):
        bound.operation_for("Write Page")


def test_a_member_passes_through_and_the_principal_defaults(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    with bound.VaultTransaction(
        store, template_vault, TransactionOperation.WRITE_PAGE, "agentic-systems", "x"
    ) as txn:
        txn.write(PAGE, "# Bound\n")

    assert _recorded(template_vault) == (
        TEST_PRINCIPAL,
        TransactionOperation.WRITE_PAGE,
    )


def test_a_transaction_naming_its_own_principal_records_that_one(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    with bound.VaultTransaction(
        store, template_vault, "write_page", "agentic-systems", "x", principal=OWN_PRINCIPAL
    ) as txn:
        txn.write(PAGE, "# Bound\n")

    recorded, _operation = _recorded(template_vault)
    assert recorded == OWN_PRINCIPAL


def test_the_bound_classes_are_the_real_ones_for_isinstance_checks(template_vault: Path) -> None:
    transaction = bound.VaultTransaction(
        LocalFSStore(template_vault), template_vault, "write_page", "agentic-systems", "x"
    )

    assert isinstance(transaction, RealVaultTransaction)
    assert isinstance(bound.VaultVcs(template_vault), RealVaultVcs)
    assert bound.RealVaultVcs is RealVaultVcs


def test_a_bound_commit_records_the_test_principal_and_operation(template_vault: Path) -> None:
    (template_vault / "note.md").write_text("n\n", encoding="utf-8")

    bound.VaultVcs(template_vault).commit_paths(["note.md"], "knotica(repair): t — n")

    assert _recorded(template_vault) == (TEST_PRINCIPAL, TEST_OPERATION)


def test_a_bound_merge_records_the_observe_merge(template_vault: Path) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "side")
    (template_vault / "side.md").write_text("s\n", encoding="utf-8")
    run_git(template_vault, "add", "side.md")
    run_git(template_vault, "commit", "-q", "-m", "side work")
    run_git(template_vault, "checkout", "-q", "-")
    (template_vault / "main.md").write_text("m\n", encoding="utf-8")
    run_git(template_vault, "add", "main.md")
    run_git(template_vault, "commit", "-q", "-m", "main work")

    bound.VaultVcs(template_vault).merge_branch("side", no_ff=True)

    assert _recorded(template_vault) == (
        TEST_PRINCIPAL,
        MergeOperation.OBSERVE_MERGE,
    )


def test_a_name_the_module_does_not_bind_is_the_real_modules() -> None:
    assert bound.doctor_repair is real_operations.doctor_repair
    assert bound.LOG_PATH == RealLogPath
    assert bound.GitError is RealGitError
    with pytest.raises(AttributeError):
        bound.no_such_operation  # noqa: B018


def test_a_gap_fill_writer_records_the_test_principal_unless_told_otherwise(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)

    bound.report_gap(store, template_vault, TOPIC, question="What is bound?")
    assert _recorded(template_vault)[0] == TEST_PRINCIPAL

    bound.report_gap(
        store, template_vault, TOPIC, question="Who is acting?", principal=OWN_PRINCIPAL
    )
    assert _recorded(template_vault)[0] == OWN_PRINCIPAL


def test_the_metrics_writer_maps_a_legacy_operation_name_to_the_member_that_records_it(
    template_vault: Path,
) -> None:
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-17T12:00:00Z",
        generation=1,
        harness_version="test-harness",
        scalar=0.5,
        components=MetricsComponents(
            qa_accuracy=0.7, citation_validity=1.0, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=10,
        corpus_ref="git:" + "a" * 40,
        artifact_ref=None,
    )

    bound.append_metrics_record(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        record,
        operation="compile",
        title="compile generation 1",
    )

    assert _recorded(template_vault) == (TEST_PRINCIPAL, bound.operation_for("compile"))


def test_gapfill_names_the_bound_module_and_reaches_the_real_packages_other_names() -> None:
    assert bound.gapfill is bound
    assert bound.gapfill.apply_decision is not real_gapfill.apply_decision
    assert bound.gapfill.suggestions_path is real_gapfill.suggestions_path


def test_write_loop_state_defaults_the_principal_and_keeps_its_operation(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)

    bound.write_loop_state(
        store,
        template_vault,
        empty_loop_state(TOPIC),
        operation=TransactionOperation.BASELINE_POLICY,
    )

    assert _recorded(template_vault) == (TEST_PRINCIPAL, TransactionOperation.BASELINE_POLICY)


def test_seed_baseline_policy_gives_the_policy_by_a_hand_set_write_and_keeps_the_rest(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)
    bound.seed_baseline(
        store,
        template_vault,
        empty_loop_state(TOPIC).model_copy(
            update={"baseline_scalar": 0.5, "baseline_harness_version": "h"}
        ),
    )

    seeded = bound.seed_baseline_policy(store, template_vault, TOPIC, "best")

    assert (seeded.baseline_policy, seeded.baseline_scalar) == ("best", 0.5)
    assert _recorded(template_vault) == (TEST_PRINCIPAL, TransactionOperation.BASELINE_POLICY)


def test_the_bound_loop_runner_records_the_test_principal_for_a_baseline_change(
    template_vault: Path,
) -> None:
    runner = bound.LoopRunner(template_vault, TOPIC, evaluate=lambda: None)

    runner.set_baseline_policy("best")

    assert isinstance(runner, RealLoopRunner)
    assert _recorded(template_vault) == (TEST_PRINCIPAL, TransactionOperation.BASELINE_POLICY)


def test_a_bound_loop_runner_naming_its_own_principal_records_that_one(
    template_vault: Path,
) -> None:
    runner = bound.LoopRunner(
        template_vault,
        TOPIC,
        evaluate=lambda: None,
        principal=OWN_PERSON,
    )

    runner.set_baseline_policy("latest")

    assert _recorded(template_vault)[0] == OWN_PERSON


def test_loop_promote_is_bound_and_the_loop_modules_other_names_are_the_real_ones() -> None:
    assert bound.loop_promote is not real_loop_promote.loop_promote
    assert bound.loop_promote.__name__ == "loop_promote"
    assert bound.loop_result_branch_name is real_loop_promote.loop_result_branch_name


@pytest.mark.parametrize(
    ("name", "module"),
    [
        ("race_variants", real_arena),
        ("run_arena_and_resolve", real_arena_resolve),
        ("build_eval_scorer", real_arena_eval),
        ("harness_evaluate", real_loop),
        ("run_baseline_probe", real_baseline_probe),
        ("maybe_auto_baseline_probe", real_baseline_probe),
        ("freeze_reviewed_dataset", real_datasets_inventory),
        ("branch_delete", real_branch_delete),
    ],
)
def test_an_entry_point_that_reaches_a_writer_is_bound_around_the_real_one(
    name: str, module: object
) -> None:
    assert getattr(bound, name).__wrapped__ is getattr(module, name)


def test_the_entry_point_modules_other_names_are_the_real_ones() -> None:
    assert bound.estimated_race_calls is real_arena_eval.estimated_race_calls
    assert bound.topic_exists_for_probe is real_baseline_probe.topic_exists_for_probe
    assert bound.gather_datasets_inventory is real_datasets_inventory.gather_datasets_inventory
