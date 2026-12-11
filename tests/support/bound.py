"""Entry points bound to the test principal, exported under the names they replace.

A legacy test that builds a transaction, makes a commit or calls a writer never
named who acted. Swapping its import for this module keeps the call sites, and
the line count of the file, untouched while every commit carries a principal:

- ``bound(function)`` supplies ``principal=TEST_PRINCIPAL`` unless the caller names
  its own (any explicit value, ``None`` included, wins).
- ``VaultTransaction``, ``VaultVcs`` and ``LoopRunner`` are thin subclasses, so an
  ``isinstance`` check and a monkeypatch target keep working. The transaction also
  maps a legacy string operation to the member that records it.
- A name this module does not define is the real operations package's, or that of the
  module a seam or a writer lives in (transaction, vcs, scaffold, arena, arena scorer, arena
  resolve, baseline probe, branch delete, datasets, compile, repair, gap-fill, golden, metrics,
  eval, loop, loop state, loop promote), so
  ``from support import bound as operations`` still reaches every other operation and
  ``from support.bound import GitError, VaultVcs`` keeps the line count of the import it replaces.
- ``gapfill`` is this module itself, so a test that spelled ``gapfill.apply_decision`` keeps
  its call sites while the writers it names are the bound ones.

Nothing here is ambient: the principal is a plain default of each call, and a test
that must assert on a different one passes it.
"""

from __future__ import annotations

import functools
import inspect
import sys
from collections.abc import Callable, Sequence
from pathlib import Path, PurePath
from typing import Any, Literal

from knotica.core import arena as _arena
from knotica.core import arena_eval as _arena_eval
from knotica.core import arena_resolve as _arena_resolve
from knotica.core import baseline_probe as _baseline_probe
from knotica.core import branch_delete as _branch_delete
from knotica.core import compile_promote as _compile_promote
from knotica.core import compile_run as _compile_run
from knotica.core import compile_state as _compile_state
from knotica.core import datasets_inventory as _datasets_inventory
from knotica.core import gap_classifier as _gap_classifier
from knotica.core import gapfill as _gapfill
from knotica.core import golden_review as _golden_review
from knotica.core import loop as _loop
from knotica.core import loop_promote as _loop_promote
from knotica.core import loop_state as _loop_state
from knotica.core import metrics as _metrics
from knotica.core import operations as _operations
from knotica.core import transaction as _transaction
from knotica.core import vault_scaffold as _vault_scaffold
from knotica.core import vcs as _vcs
from knotica.core.loop import LoopRunner as _LoopRunner
from knotica.core.loop_state import LoopState
from knotica.core.loop_factory import build_loop_runner as _build_loop_runner
from knotica.core.operation_classes import MergeOperation, TransactionOperation
from knotica.core.operations.capture_note import capture_note as _capture_note
from knotica.core.operations.promote_note import promote_note as _promote_note
from knotica.core.operations.reanchor_note import archive as _archive
from knotica.core.operations.reanchor_note import detach as _detach
from knotica.core.operations.reanchor_note import reanchor as _reanchor
from knotica.core.operations.reflow_sources import repair_pdf_sources as _repair_pdf_sources
from knotica.core.transaction import VaultTransaction as _VaultTransaction
from knotica.core.vault_scaffold import scaffold_vault as _scaffold_vault
from knotica.core.vcs import VaultVcs as _VaultVcs
from knotica.evals import golden as _golden
from knotica.evals import harness as _harness
from knotica.evals import train_bootstrap as _train_bootstrap
from knotica.okf import repair as _okf_repair
from knotica.store import VaultStore
from support.principal import TEST_OPERATION, TEST_PRINCIPAL

#: The operation name a legacy test passes when it only needs *a* commit.
_LEGACY_SEED_NAME = "test_seed"


def bound[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Wrap ``function`` so a call that does not name a principal acts as the test principal."""
    position = list(inspect.signature(function).parameters).index("principal")

    @functools.wraps(function)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        # A principal passed by position counts as named, or it would arrive twice.
        if len(args) <= position:
            kwargs.setdefault("principal", TEST_PRINCIPAL)
        return function(*args, **kwargs)

    return call


def _first_record_member_by_subject() -> dict[str, TransactionOperation]:
    """Each subject name's member: the first record when several share it, else the first."""
    chosen: dict[str, TransactionOperation] = {}
    for member in TransactionOperation:
        held = chosen.get(member.subject_op)
        if held is None or (held.cls != "record" and member.cls == "record"):
            chosen[member.subject_op] = member
    return chosen


_MEMBER_BY_SUBJECT = _first_record_member_by_subject()


def operation_for(name: str) -> TransactionOperation:
    """The member a legacy string operation stands for; an unknown name is refused."""
    if name == _LEGACY_SEED_NAME:
        return TEST_OPERATION
    try:
        return _MEMBER_BY_SUBJECT[name]
    except KeyError:
        raise ValueError(f"no operation is named {name!r}") from None


class VaultTransaction(_VaultTransaction):
    """The real transaction, accepting a legacy string operation and defaulting the principal."""

    def __init__(
        self,
        store: VaultStore,
        vault_root: str | PurePath,
        operation: str | TransactionOperation,
        topic: str,
        title: str,
        **kwargs: Any,
    ) -> None:
        member = operation_for(operation) if isinstance(operation, str) else operation
        kwargs.setdefault("principal", TEST_PRINCIPAL)
        super().__init__(store, vault_root, member, topic, title, **kwargs)


class VaultVcs(_VaultVcs):
    """The real git wrapper, whose commits and merges default to the test principal."""

    def commit_paths(self, paths: Sequence[str | PurePath], message: str, **kwargs: Any) -> str:
        kwargs.setdefault("principal", TEST_PRINCIPAL)
        kwargs.setdefault("operation", TEST_OPERATION)
        return super().commit_paths(paths, message, **kwargs)

    def merge_branch(self, branch: str, **kwargs: Any) -> str:
        kwargs.setdefault("principal", TEST_PRINCIPAL)
        kwargs.setdefault("operation", MergeOperation.OBSERVE_MERGE)
        return super().merge_branch(branch, **kwargs)

    def continue_merge(self, **kwargs: Any) -> str:
        kwargs.setdefault("principal", TEST_PRINCIPAL)
        kwargs.setdefault("operation", MergeOperation.OBSERVE_MERGE)
        return super().continue_merge(**kwargs)


class LoopRunner(_LoopRunner):
    """The real runner, acting as the test principal unless told otherwise."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("principal", TEST_PRINCIPAL)
        super().__init__(*args, **kwargs)


scaffold_vault = bound(_scaffold_vault)
build_loop_runner = bound(_build_loop_runner)

# The runner's own entry points. ``set_baseline`` and ``set_baseline_policy`` are methods:
# the ``LoopRunner`` above carries the principal into both, so they need no wrapper here.
write_loop_state = bound(_loop_state.write_loop_state)
loop_promote = bound(_loop_promote.loop_promote)
# A baseline a test arranges is a person's act, as ``set_baseline`` makes it: the writer takes
# a baseline change only from a hand-set operation or together with the reading it came from.
seed_baseline = functools.partial(write_loop_state, operation=TransactionOperation.REBASELINE)


def seed_baseline_policy(
    store: VaultStore, vault_root: Path, topic: str, policy: Literal["latest", "best"]
) -> LoopState:
    """Give a topic's baseline its policy as a person does: by the hand-set write, the rest kept."""
    state = _loop_state.read_loop_state(store, topic) or _loop_state.empty_loop_state(topic)
    return _loop_state.write_loop_state(
        store,
        vault_root,
        state.model_copy(update={"baseline_policy": policy}),
        operation=TransactionOperation.BASELINE_POLICY,
        principal=TEST_PRINCIPAL,
    )


# The writers of the page, note, vault-health, compile and arena areas. ``doctor_repair`` is
# absent on purpose: it restores the working tree and makes no commit, so it takes no principal.
write_page = bound(_operations.write_page)
store_source = bound(_operations.store_source)
create_topic = bound(_operations.create_topic)
curate_example = bound(_operations.curate_example)
capture_note = bound(_capture_note)
reanchor = bound(_reanchor)
detach = bound(_detach)
archive = bound(_archive)
promote_note = bound(_promote_note)
apply_guillotine = bound(_operations.apply_guillotine)
persist_guillotine_artifacts = bound(_operations.persist_guillotine_artifacts)
repair_pdf_sources = bound(_repair_pdf_sources)
migrate = bound(_operations.migrate)
repair_vault = bound(_okf_repair.repair_vault)
run_compile = bound(_compile_run.run_compile)
write_compile_state = bound(_compile_state.write_compile_state)
record_compile_finished = bound(_compile_state.record_compile_finished)
record_compile_promoted = bound(_compile_state.record_compile_promoted)
compile_promote = bound(_compile_promote.compile_promote)
write_arena_state = bound(_arena.write_arena_state)
append_arena_history = bound(_arena.append_arena_history)

# The writers of the gap-fill, golden, eval and metrics areas.
write_gap_records = bound(_gap_classifier.write_gap_records)
apply_decision = bound(_gapfill.apply_decision)
apply_gate_outcome = bound(_gapfill.apply_gate_outcome)
apply_gap_decision = bound(_gapfill.apply_gap_decision)
refresh_suggestions_for_gaps = bound(_gapfill.refresh_suggestions_for_gaps)
report_gap = bound(_gapfill.report_gap)
file_retracted_gap = bound(_gapfill.file_retracted_gap)
freeze = bound(_golden.freeze)
save_golden_review = bound(_golden_review.save_golden_review)
bootstrap_trainset = bound(_train_bootstrap.bootstrap_trainset)
run_eval = bound(_harness.run_eval)
gapfill = sys.modules[__name__]

# The entry points that reach those writers on a caller's behalf: a race, its scorer and its
# resolution, the loop's eval, the cold-start probe, a dataset freeze and a branch delete.
race_variants = bound(_arena.race_variants)
run_arena_and_resolve = bound(_arena_resolve.run_arena_and_resolve)
build_eval_scorer = bound(_arena_eval.build_eval_scorer)
harness_evaluate = bound(_loop.harness_evaluate)
run_baseline_probe = bound(_baseline_probe.run_baseline_probe)
maybe_auto_baseline_probe = bound(_baseline_probe.maybe_auto_baseline_probe)
freeze_reviewed_dataset = bound(_datasets_inventory.freeze_reviewed_dataset)
branch_delete = bound(_branch_delete.branch_delete)

_append_metrics_record = bound(_metrics.append_metrics_record)


@functools.wraps(_metrics.append_metrics_record)
def append_metrics_record(*args: Any, **kwargs: Any) -> Any:
    """The real writer, mapping a legacy string ``operation`` to the member that records it."""
    operation = kwargs.get("operation")
    if isinstance(operation, str):
        kwargs["operation"] = operation_for(operation)
    return _append_metrics_record(*args, **kwargs)


#: The class the code under test constructs: a patch target must be this one, not the subclass.
RealVaultVcs = _VaultVcs

_FALLBACK_MODULES = (
    _operations,
    _transaction,
    _vcs,
    _vault_scaffold,
    _arena,
    _arena_eval,
    _arena_resolve,
    _baseline_probe,
    _branch_delete,
    _datasets_inventory,
    _compile_state,
    _compile_run,
    _compile_promote,
    _okf_repair,
    _gapfill,
    _gap_classifier,
    _golden,
    _golden_review,
    _metrics,
    _harness,
    _train_bootstrap,
    _loop,
    _loop_state,
    _loop_promote,
)


def __getattr__(name: str) -> Any:
    for module in _FALLBACK_MODULES:
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
