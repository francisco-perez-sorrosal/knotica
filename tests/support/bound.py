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
  module a seam or a writer lives in (transaction, vcs, scaffold, arena, compile, repair),
  so ``from support import bound as operations`` still reaches every other operation and
  ``from support.bound import GitError, VaultVcs`` keeps the line count of the import it
  replaces.

Nothing here is ambient: the principal is a plain default of each call, and a test
that must assert on a different one passes it.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Sequence
from pathlib import PurePath
from typing import Any

from knotica.core import arena as _arena
from knotica.core import compile_promote as _compile_promote
from knotica.core import compile_run as _compile_run
from knotica.core import compile_state as _compile_state
from knotica.core import operations as _operations
from knotica.core import transaction as _transaction
from knotica.core import vault_scaffold as _vault_scaffold
from knotica.core import vcs as _vcs
from knotica.core.loop import LoopRunner as _LoopRunner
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
        op: str | TransactionOperation,
        topic: str,
        title: str,
        **kwargs: Any,
    ) -> None:
        member = operation_for(op) if isinstance(op, str) else op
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


#: The class the code under test constructs: a patch target must be this one, not the subclass.
RealVaultVcs = _VaultVcs

_FALLBACK_MODULES = (
    _operations,
    _transaction,
    _vcs,
    _vault_scaffold,
    _arena,
    _compile_state,
    _compile_run,
    _compile_promote,
    _okf_repair,
)


def __getattr__(name: str) -> Any:
    for module in _FALLBACK_MODULES:
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
