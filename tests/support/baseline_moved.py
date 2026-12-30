"""A person who moves the baseline by hand while a pass or a gate evaluates, and the probes.

A pass or a gate reads the loop state, evaluates for minutes, then decides. The tests of
that window need a person's hand-set write in two orders -- landing during the evaluation,
or arriving while the decider holds the vault's lock and so waiting on it -- and a way to
tell, from another thread, whether that lock is held at a given moment.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path, PurePath

from support.bound import LoopRunner
from support.principal import TEST_PRINCIPAL

from knotica.core.lock import LockBusyError, span_is_active, vault_lock
from knotica.core.loop_state import loop_state_path, read_loop_state, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-baseline-moved"
#: Bound on any wait for the person's thread; a deadlock fails instead of hanging.
JOIN_TIMEOUT_SECONDS = 30.0


def set_by_hand(vault: Path, scalar: float, harness_version: str = HARNESS) -> None:
    """A person's hand-set baseline, through the runner's own entry point."""
    LoopRunner(vault, TOPIC, evaluate=_never_evaluated, arena_enabled=False).set_baseline(
        scalar, harness_version=harness_version
    )


def clear_by_hand(vault: Path) -> None:
    """A person's hand-set write that leaves the topic with no baseline."""
    store = LocalFSStore(vault)
    stored = read_loop_state(store, TOPIC)
    assert stored is not None
    write_loop_state(
        store,
        vault,
        stored.model_copy(
            update={
                "baseline_scalar": None,
                "baseline_harness_version": None,
                "baseline_corpus_ref": None,
                "baseline_golden_manifest_sha": None,
            }
        ),
        operation=TransactionOperation.REBASELINE,
        principal=TEST_PRINCIPAL,
    )


def stored_baseline(vault: Path) -> tuple[float | None, str | None]:
    """The stored baseline's value and instrument."""
    stored = read_loop_state(LocalFSStore(vault), TOPIC)
    assert stored is not None
    return stored.baseline_scalar, stored.baseline_harness_version


def lock_is_held_elsewhere(vault: Path) -> bool:
    """Whether another holder has the vault flock, probed from a thread holding no span."""
    held: list[bool] = []

    def probe() -> None:
        try:
            with vault_lock(vault, timeout=0):
                held.append(False)
        except LockBusyError:
            held.append(True)

    prober = threading.Thread(target=probe)
    prober.start()
    prober.join(JOIN_TIMEOUT_SECONDS)
    return held == [True]


class OnNextLoopStateRead(LocalFSStore):
    """A store that runs an armed interlude once, right after the next read of the loop state made
    under the vault's lock, which is the one a decision follows."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self._vault = root
        self._interlude: Callable[[], None] | None = None

    def arm(self, interlude: Callable[[], None]) -> None:
        self._interlude = interlude

    def read_text(self, path: str | PurePath) -> str:
        text = super().read_text(path)
        decides = str(path) == loop_state_path(TOPIC) and span_is_active(self._vault)
        if self._interlude is not None and decides:
            interlude, self._interlude = self._interlude, None
            interlude()
        return text


class PersonWaitingOnTheLock:
    """A person's hand-set baseline, started from another thread while the decider holds the lock."""

    def __init__(self, vault: Path, scalar: float) -> None:
        self._vault = vault
        self._errors: list[BaseException] = []
        self._thread = threading.Thread(target=self._set, args=(scalar,))
        self.started_while_the_lock_was_held: bool | None = None

    def _set(self, scalar: float) -> None:
        try:
            set_by_hand(self._vault, scalar)
        except BaseException as error:  # surfaced by ``finish`` on the test's thread
            self._errors.append(error)

    def start(self) -> None:
        self.started_while_the_lock_was_held = lock_is_held_elsewhere(self._vault)
        self._thread.start()

    def finish(self) -> None:
        self._thread.join(JOIN_TIMEOUT_SECONDS)
        assert not self._thread.is_alive(), "the hand-set write never acquired the vault lock"
        assert not self._errors, f"the hand-set write failed: {self._errors!r}"


def _never_evaluated(topic: str, source_root: Path, ref: str | None) -> object:
    raise AssertionError("a runner that only sets the baseline never evaluates")
