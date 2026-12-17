"""The loop-state writer reads the stored state under the vault lock it commits under.

A write with no reading keeps the stored baseline. If that read happened before the lock,
a person's hand-set baseline committed between the read and the commit would be overwritten
by the stale copy. Under the lock, a hand-set write that arrives meanwhile waits and lands
after, so it is the baseline left stored, whatever the writer's caller read earlier.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path, PurePath

import pytest
from support.autonomy import switch_topic_on
from support.bound import seed_baseline, vault_mutation_span, write_loop_state
from support.vault import run_git

from knotica.core.lock import LockBusyError, vault_lock
from knotica.core.loop_state import (
    LoopState,
    baseline_identity,
    empty_loop_state,
    loop_state_path,
    read_loop_state,
)
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-locked-read"
STORED_SCALAR = 0.50
HAND_SET_SCALAR = 0.90
STALE_SCALAR = 0.30
#: Bound on any wait for the interloping thread; a deadlock fails instead of hanging.
JOIN_TIMEOUT_SECONDS = 30.0
RUNNER = Principal("agent", "runner-under-test", "loop")


@pytest.fixture
def topic_switched_on(template_vault: Path) -> None:
    """The runner's surface works only on a topic a person switched on."""
    switch_topic_on(template_vault, TOPIC)


def _with_baseline(scalar: float) -> LoopState:
    return empty_loop_state(TOPIC).model_copy(
        update={"baseline_scalar": scalar, "baseline_harness_version": HARNESS}
    )


class _InterruptedOnFirstRead(LocalFSStore):
    """A store that runs ``interlude`` right after the first read of the loop state's bytes.

    The bytes are read before the interlude and returned after it, so a writer that reads
    outside the lock holds a copy older than whatever the interlude commits.
    """

    def __init__(self, root: Path, interlude: Callable[[], None]) -> None:
        super().__init__(root)
        self._interlude: Callable[[], None] | None = interlude

    def read_text(self, path: str | PurePath) -> str:
        text = super().read_text(path)
        if self._interlude is not None and str(path) == loop_state_path(TOPIC):
            interlude, self._interlude = self._interlude, None
            interlude()
        return text


def _lock_is_held_elsewhere(vault: Path) -> bool:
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


class _HandSetInterloper:
    """A person's rebaseline, started from another thread while the writer reads.

    When the writer holds the lock the interloper blocks on it and lands after the writer's
    commit; when it does not, the interloper is let finish first, which is the race.
    """

    def __init__(self, vault: Path) -> None:
        self._vault = vault
        self._errors: list[BaseException] = []
        self._thread = threading.Thread(target=self._rebaseline)

    def _rebaseline(self) -> None:
        try:
            seed_baseline(LocalFSStore(self._vault), self._vault, _with_baseline(HAND_SET_SCALAR))
        except BaseException as error:  # surfaced by ``finish`` on the test's thread
            self._errors.append(error)

    def start_during_read(self) -> None:
        lock_held = _lock_is_held_elsewhere(self._vault)
        self._thread.start()
        if not lock_held:
            self._thread.join(JOIN_TIMEOUT_SECONDS)

    def finish(self) -> None:
        self._thread.join(JOIN_TIMEOUT_SECONDS)
        assert not self._thread.is_alive(), "the hand-set write never acquired the vault lock"
        assert not self._errors, f"the hand-set write failed: {self._errors!r}"


@pytest.mark.usefixtures("topic_switched_on")
def test_a_hand_set_baseline_committed_during_the_writers_read_is_the_one_left_stored(
    template_vault: Path,
) -> None:
    seed_baseline(LocalFSStore(template_vault), template_vault, _with_baseline(STORED_SCALAR))
    interloper = _HandSetInterloper(template_vault)
    store = _InterruptedOnFirstRead(template_vault, interloper.start_during_read)

    write_loop_state(
        store,
        template_vault,
        _with_baseline(STALE_SCALAR).model_copy(update={"last_error": "recorded"}),
        principal=RUNNER,
    )
    interloper.finish()

    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert stored.baseline_scalar == HAND_SET_SCALAR


@pytest.mark.usefixtures("topic_switched_on")
def test_a_write_inside_a_callers_span_reuses_its_lock_and_makes_one_commit(
    template_vault: Path,
) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD").strip()

    with vault_mutation_span(template_vault):
        write_loop_state(
            LocalFSStore(template_vault),
            template_vault,
            empty_loop_state(TOPIC).model_copy(update={"last_error": "inside a span"}),
            principal=RUNNER,
        )

    assert run_git(template_vault, "rev-list", "--count", f"{before}..HEAD").strip() == "1"
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert stored.last_error == "inside a span"


def test_the_baseline_identity_is_its_value_instrument_corpus_golden_set_runs_and_measurements() -> (
    None
):
    state = _with_baseline(STORED_SCALAR).model_copy(
        update={"baseline_corpus_ref": "git:abc", "baseline_golden_manifest_sha": "e" * 64}
    )

    assert baseline_identity(state) == (STORED_SCALAR, HARNESS, "git:abc", "e" * 64, 1, ())


def test_no_state_has_the_identity_of_no_baseline() -> None:
    assert baseline_identity(None) == baseline_identity(empty_loop_state(TOPIC))
    assert baseline_identity(None) == (None, None, None, None, 1, ())


def test_a_different_golden_set_is_a_different_baseline() -> None:
    state = _with_baseline(STORED_SCALAR).model_copy(
        update={"baseline_golden_manifest_sha": "a" * 64}
    )
    regolded = state.model_copy(update={"baseline_golden_manifest_sha": "b" * 64})

    assert baseline_identity(state) != baseline_identity(regolded)


def test_the_policy_and_the_runners_bookkeeping_are_not_part_of_the_baseline() -> None:
    state = _with_baseline(STORED_SCALAR)
    rest_changed = state.model_copy(
        update={"baseline_policy": "best", "last_scalar": 0.7, "last_error": "seen"}
    )

    assert baseline_identity(state) == baseline_identity(rest_changed)
