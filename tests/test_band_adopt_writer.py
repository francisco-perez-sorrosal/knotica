"""The loop-state writer lets the ``band-adopt`` operation alone change the band.

Putting measurements into use is a person's instrument act: the one write that may set the
band and its multiples, how many runs the baseline averages and which measurements, and, for a
mean, the baseline itself. It never changes the baseline's policy, nor any field the runner
keeps for itself. Any other principal is refused by the vault's writer, whatever path reached
it, and no other operation moves the band. These tests drive the writer directly, with no
entry point in front of it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import git_head_sha, run_git

from knotica.core.band import Band
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import (
    LoopStage,
    LoopState,
    baseline_identity,
    loop_state_path,
    read_loop_state,
    write_loop_state,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.transaction import VaultTransaction
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-band-adopt"
GOLDEN = "a" * 64
STORED_SCALAR = 0.62
MEAN_SCALAR = 0.71
MEAN_RUNS = 7
MEASUREMENTS = ("20261208T000000Z-aaaa0001", "20261209T000000Z-aaaa0002")
PERSON = Principal("human", "owner", "cli")
RUNNER = Principal("agent", "runner", "loop")
NOT_A_PERSON: tuple[PrincipalKind, ...] = ("agent", "gate", "policy")

STORED_BAND: dict[str, Any] = {
    "spread": 0.012,
    "repeats": 5,
    "questions": 20,
    "measurement_ids": [MEASUREMENTS[0]],
    "harness_version": HARNESS,
    "golden_manifest_sha": GOLDEN,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
}
ADOPTED_BAND = Band.model_validate(
    {
        **STORED_BAND,
        "spread": 0.02,
        "repeats": MEAN_RUNS,
        "measurement_ids": list(MEASUREMENTS),
        "adopted_at": "2026-12-09T00:00:00Z",
        "multiples": {"better": 1.5, "worse": 2.5, "alarm": 4.0},
    }
)


def _store(vault: Path, **overrides: object) -> LoopState:
    """Commit a one-run baseline under policy ``best``, with a band, as the runner left it."""
    document = {
        "schema_version": 1,
        "topic": TOPIC,
        "stage": "idle",
        "baseline_policy": "best",
        "baseline_scalar": STORED_SCALAR,
        "baseline_harness_version": HARNESS,
        "baseline_corpus_ref": "git:stored",
        "baseline_golden_manifest_sha": GOLDEN,
        "band": STORED_BAND,
        "last_error": "stored",
        "cursors": {"loop/c/one": "0" * 40},
        # Without a stored time every read would default it to now, and no two reads agree.
        "updated_at": "2026-12-08T00:00:00Z",
        **overrides,
    }
    switch_topic_on(vault, TOPIC)
    store = LocalFSStore(vault)
    with VaultTransaction(
        store, vault, TransactionOperation.LOOP_STATE, TOPIC, "store", principal=RUNNER
    ) as txn:
        txn.write(loop_state_path(TOPIC), json.dumps(document))
    return _stored(vault)


def _stored(vault: Path) -> LoopState:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None, "the stored loop state must stay readable"
    return state


def _adopt(
    vault: Path,
    state: LoopState,
    principal: Principal = PERSON,
    operation: TransactionOperation = TransactionOperation.BAND_ADOPT,
) -> LoopState:
    return write_loop_state(
        LocalFSStore(vault), vault, state, operation=operation, principal=principal
    )


def _a_mean(state: LoopState, **update: object) -> LoopState:
    """``state`` with the adopted band and a mean baseline of the pooled repeats."""
    return state.model_copy(
        update={
            "band": ADOPTED_BAND,
            "baseline_scalar": MEAN_SCALAR,
            "baseline_harness_version": "another-instrument",
            "baseline_corpus_ref": "git:measured",
            "baseline_golden_manifest_sha": "b" * 64,
            "baseline_runs": MEAN_RUNS,
            "baseline_measurements": MEASUREMENTS,
            **update,
        }
    )


def _last_operation(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%(trailers:key=Knotica-Operation,valueonly)")


# --- who may adopt ------------------------------------------------------------------


@pytest.mark.parametrize("kind", NOT_A_PERSON)
def test_a_band_adoption_by_a_principal_that_is_not_a_person_is_refused_by_the_writer(
    template_vault: Path, kind: PrincipalKind
) -> None:
    stored = _store(template_vault)
    head = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        _adopt(template_vault, _a_mean(stored), Principal(kind, "somebody", "mcp"))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert "band-adopt" in str(refused.value)
    assert f"kind {kind}" in str(refused.value)
    assert git_head_sha(template_vault) == head
    assert _stored(template_vault) == stored


def test_a_band_adoption_by_a_person_commits_one_band_adopt(template_vault: Path) -> None:
    stored = _store(template_vault)
    head = git_head_sha(template_vault)

    _adopt(template_vault, stored.model_copy(update={"band": ADOPTED_BAND}))

    assert run_git(template_vault, "rev-list", "--count", f"{head}..HEAD").strip() == "1"
    assert _last_operation(template_vault).strip() == "band-adopt"


# --- what an adoption may set -------------------------------------------------------


def test_an_adoption_keeping_the_baseline_sets_the_band_and_its_multiples(
    template_vault: Path,
) -> None:
    stored = _store(template_vault)

    written = _adopt(template_vault, stored.model_copy(update={"band": ADOPTED_BAND}))

    after = _stored(template_vault)
    assert (after.band, written.band) == (ADOPTED_BAND, ADOPTED_BAND)
    assert after.band is not None and after.band.multiples == ADOPTED_BAND.multiples
    assert baseline_identity(after) == baseline_identity(stored)


def test_an_adoption_of_a_mean_sets_the_baseline_its_runs_and_its_measurements(
    template_vault: Path,
) -> None:
    stored = _store(template_vault)
    adopted = _a_mean(stored)

    written = _adopt(template_vault, adopted)

    after = _stored(template_vault)
    assert baseline_identity(after) == baseline_identity(adopted)
    assert baseline_identity(written) == baseline_identity(adopted)
    assert after.band == ADOPTED_BAND


def test_an_adoption_never_changes_the_baseline_policy(template_vault: Path) -> None:
    stored = _store(template_vault)

    written = _adopt(template_vault, _a_mean(stored, baseline_policy="latest"))

    assert (_stored(template_vault).baseline_policy, written.baseline_policy) == ("best", "best")


def test_an_adoption_changes_no_field_but_the_band_the_baseline_and_the_time(
    template_vault: Path,
) -> None:
    stored = _store(template_vault)
    stale = _a_mean(
        stored,
        stage=LoopStage.racing,
        last_error=None,
        cursors={},
        last_scalar=0.1,
        pending_retry=True,
    )

    _adopt(template_vault, stale)

    after = _stored(template_vault)
    unchanged = {"band", "updated_at", *baseline_identity(after)._fields}
    assert after.model_dump(exclude=unchanged) == stored.model_dump(exclude=unchanged)


def test_taking_the_band_out_of_use_writes_no_band_and_keeps_the_baseline_and_policy(
    template_vault: Path,
) -> None:
    stored = _store(
        template_vault,
        baseline_runs=MEAN_RUNS,
        baseline_measurements=list(MEASUREMENTS),
    )

    written = _adopt(template_vault, stored.model_copy(update={"band": None}))

    after = _stored(template_vault)
    assert (after.band, written.band) == (None, None)
    assert baseline_identity(after) == baseline_identity(stored)
    assert after.baseline_policy == "best"


# --- no other operation moves the band ----------------------------------------------


#: Putting measurements into use is the one write of the band; the canary's three operations
#: are refused as writes of loop state outright (``test_loop_state_band_fields`` holds that).
_NOT_A_WRITE_OF_LOOP_STATE = frozenset(
    {
        TransactionOperation.BAND_ADOPT,
        TransactionOperation.CANARY_FREEZE,
        TransactionOperation.CANARY_RECORD,
        TransactionOperation.CANARY_NOISE_RECORD,
    }
)


@pytest.mark.parametrize(
    "operation",
    [member for member in TransactionOperation if member not in _NOT_A_WRITE_OF_LOOP_STATE],
    ids=lambda member: member.trailer,
)
def test_no_other_operation_changes_the_band_even_for_a_person(
    template_vault: Path, operation: TransactionOperation
) -> None:
    stored = _store(template_vault)

    written = _adopt(template_vault, _a_mean(stored), operation=operation)

    assert (_stored(template_vault).band, written.band) == (stored.band, stored.band)


# --- only band-adopt writes a mean; a policy change leaves the baseline alone ----------


def test_a_persons_policy_change_keeps_the_stored_baseline_whole(template_vault: Path) -> None:
    stored = _store(template_vault)

    written = _adopt(
        template_vault,
        _a_mean(stored, baseline_policy="latest"),
        operation=TransactionOperation.BASELINE_POLICY,
    )

    assert baseline_identity(_stored(template_vault)) == baseline_identity(stored)
    assert (written.baseline_policy, written.baseline_runs) == ("latest", stored.baseline_runs)


@pytest.mark.parametrize(
    "operation",
    [
        TransactionOperation.REBASELINE,
        TransactionOperation.GOLDEN_FREEZE,
        TransactionOperation.GOLDEN_REVIEW,
    ],
    ids=lambda member: member.trailer,
)
def test_a_baseline_set_by_hand_carries_one_run_and_no_measurements(
    template_vault: Path, operation: TransactionOperation
) -> None:
    stored = _store(template_vault)

    _adopt(template_vault, _a_mean(stored), operation=operation)

    after = _stored(template_vault)
    assert (after.baseline_scalar, after.baseline_runs, after.baseline_measurements) == (
        MEAN_SCALAR,
        1,
        (),
    )
