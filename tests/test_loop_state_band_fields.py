"""The loop state carries the band, how many runs its baseline averages and which measurements.

A baseline taken from one reading, or set by a person, is one run with no measurements; a
mean a person puts into use averages several runs and names the measurements they came from.
A document written before these fields existed reads as one run, no measurements and no band,
and a malformed band reads as no band rather than making the whole state (its baseline above
all) unreadable. The writer keeps the band on every write, the baseline's runs and measurements
on a write with no reading, and writes one run with no measurements for a baseline taken from a
reading or set by hand.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from support.autonomy import switch_topic_on
from support.vault import git_head_sha

from knotica.core.band import Band
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.comparison import Member, Verdict
from knotica.core.loop_state import (
    BaselineIdentity,
    LoopState,
    Reading,
    baseline_identity,
    loop_state_path,
    read_loop_state,
    verdict_against,
    write_loop_state,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-band-fields"
MEAN_SCALAR = 0.71
MEAN_RUNS = 5
MEASUREMENTS = ("20261208T000000Z-aaaa0001", "20261209T000000Z-aaaa0002")
PERSON = Principal("human", "person-under-test", "loop")
RUNNER = Principal("agent", "runner-under-test", "loop")
BEFORE_THE_BAND = (
    Path(__file__).parent / "acceptance" / "fixtures" / "loop_state_before_the_band.json"
)

BAND: dict[str, Any] = {
    "spread": 0.012,
    "repeats": MEAN_RUNS,
    "questions": 20,
    "measurement_ids": list(MEASUREMENTS),
    "harness_version": HARNESS,
    "golden_manifest_sha": "a" * 64,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
}
ANOTHER_BAND: dict[str, Any] = {**BAND, "spread": 0.05, "multiples": {"better": 1.0}}


def _mean_document(**overrides: object) -> dict[str, Any]:
    """A stored state whose baseline is a mean a person put into use, with its band."""
    return {
        "schema_version": 1,
        "topic": TOPIC,
        "baseline_policy": "best",
        "baseline_scalar": MEAN_SCALAR,
        "baseline_harness_version": HARNESS,
        "baseline_golden_manifest_sha": "a" * 64,
        "baseline_runs": MEAN_RUNS,
        "baseline_measurements": list(MEASUREMENTS),
        "band": BAND,
        **overrides,
    }


def _store_document(vault: Path, document: dict[str, Any] | str) -> None:
    """Commit a loop-state document byte for byte, as an earlier knotica or a hand edit left it."""
    text = document if isinstance(document, str) else json.dumps(document)
    switch_topic_on(vault, TOPIC)
    store = LocalFSStore(vault)
    with VaultTransaction(
        store, vault, TransactionOperation.LOOP_STATE, TOPIC, "store a document", principal=RUNNER
    ) as txn:
        txn.write(loop_state_path(TOPIC), text)


def _stored(vault: Path) -> LoopState:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None, "the stored loop state must stay readable"
    return state


def _write(
    vault: Path,
    state: LoopState,
    *,
    operation: TransactionOperation = TransactionOperation.LOOP_STATE,
    principal: Principal = RUNNER,
    measured: Reading | None = None,
) -> LoopState:
    switch_topic_on(vault, TOPIC)
    return write_loop_state(
        LocalFSStore(vault),
        vault,
        state,
        operation=operation,
        principal=principal,
        measured=measured,
    )


def _one_run_without_a_band(state: LoopState, **update: object) -> LoopState:
    """What a caller holding an old copy hands over: one run, no measurements, no band."""
    return state.model_copy(
        update={"baseline_runs": 1, "baseline_measurements": (), "band": None, **update}
    )


# --- the stored document ----------------------------------------------------------


def test_a_document_written_before_the_band_reads_as_one_run_with_no_measurements_and_no_band() -> (
    None
):
    state = LoopState.model_validate_json(BEFORE_THE_BAND.read_text(encoding="utf-8"))

    assert (state.baseline_runs, state.baseline_measurements, state.band) == (1, (), None)
    assert state.schema_version == 1
    assert state.baseline_scalar == pytest.approx(0.7818333333333333)


def test_a_document_written_before_the_band_keeps_its_baseline_through_a_write_and_gains_the_fields(
    template_vault: Path,
) -> None:
    _store_document(template_vault, BEFORE_THE_BAND.read_text(encoding="utf-8"))
    before = _stored(template_vault)

    _write(template_vault, before.model_copy(update={"last_error": "seen"}))

    after = _stored(template_vault)
    assert baseline_identity(after) == baseline_identity(before)
    written = json.loads((template_vault / loop_state_path(TOPIC)).read_text(encoding="utf-8"))
    assert (written["schema_version"], written["baseline_runs"]) == (1, 1)
    assert written["baseline_measurements"] == []
    assert "band" not in written, "a topic with no band stores no band key"


@pytest.mark.parametrize(
    "band",
    [
        {**BAND, "spread": -0.01},
        {**BAND, "repeats": 2},
        {**BAND, "measurement_ids": []},
        {**BAND, "multiples": {"better": 99.0}},
        {key: value for key, value in BAND.items() if key != "adopted_at"},
        "a band",
        [BAND],
    ],
    ids=[
        "negative-spread",
        "too-few-repeats",
        "no-measurement",
        "multiple-out-of-range",
        "no-adoption-time",
        "a-string",
        "a-list",
    ],
)
def test_a_malformed_band_reads_as_no_band_and_the_baseline_stays_readable(
    tmp_path: Path, band: object
) -> None:
    path = tmp_path / loop_state_path(TOPIC)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_mean_document(band=band)), encoding="utf-8")

    state = read_loop_state(LocalFSStore(tmp_path), TOPIC)

    assert state is not None
    assert (state.band, state.baseline_scalar, state.baseline_runs) == (
        None,
        MEAN_SCALAR,
        MEAN_RUNS,
    )


def test_a_well_formed_band_and_a_mean_baseline_round_trip() -> None:
    state = LoopState.model_validate(_mean_document())

    reloaded = LoopState.model_validate_json(state.model_dump_json())

    assert reloaded.band == Band.model_validate(BAND)
    assert (reloaded.baseline_runs, reloaded.baseline_measurements) == (MEAN_RUNS, MEASUREMENTS)


@pytest.mark.parametrize(
    ("runs", "measurements"),
    [(1, list(MEASUREMENTS)), (MEAN_RUNS, []), (0, list(MEASUREMENTS)), (-3, list(MEASUREMENTS))],
    ids=["measurements-with-one-run", "several-runs-without-measurements", "no-run", "negative"],
)
def test_runs_and_measurements_that_disagree_are_refused(
    runs: int, measurements: list[str]
) -> None:
    with pytest.raises(ValidationError):
        LoopState.model_validate(
            _mean_document(baseline_runs=runs, baseline_measurements=measurements)
        )


# --- the baseline's identity ------------------------------------------------------


def test_the_baseline_identity_counts_its_runs_and_its_measurements() -> None:
    mean = LoopState.model_validate(_mean_document())
    one_run = _one_run_without_a_band(mean)

    assert baseline_identity(mean) != baseline_identity(one_run)
    assert baseline_identity(mean)[-2:] == (MEAN_RUNS, MEASUREMENTS)


def test_every_field_of_the_baseline_identity_is_a_field_of_the_loop_state() -> None:
    assert set(BaselineIdentity._fields) <= set(LoopState.model_fields)
    assert {"baseline_runs", "baseline_measurements"} <= set(BaselineIdentity._fields)


def test_the_band_is_not_part_of_the_baseline_identity() -> None:
    mean = LoopState.model_validate(_mean_document())

    assert baseline_identity(mean) == baseline_identity(mean.model_copy(update={"band": None}))


# --- the writer -------------------------------------------------------------------


def test_a_write_with_no_reading_keeps_the_stored_runs_measurements_and_band(
    template_vault: Path,
) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)

    _write(template_vault, _one_run_without_a_band(stored, last_error="seen"))

    after = _stored(template_vault)
    assert baseline_identity(after) == baseline_identity(stored)
    assert (after.band, after.baseline_policy, after.last_error) == (stored.band, "best", "seen")


@pytest.mark.parametrize("handed_band", [None, ANOTHER_BAND], ids=["no-band", "another-band"])
@pytest.mark.parametrize(
    ("operation", "principal", "measured"),
    [
        (TransactionOperation.LOOP_STATE, RUNNER, None),
        (TransactionOperation.LOOP_STATE, RUNNER, Reading(MEAN_SCALAR, HARNESS)),
        (TransactionOperation.REBASELINE, PERSON, None),
        (TransactionOperation.BASELINE_POLICY, PERSON, None),
    ],
    ids=["record", "reading", "hand-set-baseline", "hand-set-policy"],
)
def test_no_write_changes_the_stored_band(
    template_vault: Path,
    operation: TransactionOperation,
    principal: Principal,
    measured: Reading | None,
    handed_band: dict[str, Any] | None,
) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)
    band = None if handed_band is None else Band.model_validate(handed_band)

    written = _write(
        template_vault,
        stored.model_copy(update={"band": band}),
        operation=operation,
        principal=principal,
        measured=measured,
    )

    assert (_stored(template_vault).band, written.band) == (stored.band, stored.band)


def test_a_baseline_taken_from_a_reading_is_one_run_with_no_measurements(
    template_vault: Path,
) -> None:
    _store_document(template_vault, _mean_document())
    stale = _stored(template_vault)

    _write(
        template_vault,
        stale.model_copy(update={"baseline_scalar": 0.8}),
        measured=Reading(0.8, HARNESS),
    )

    after = _stored(template_vault)
    assert (after.baseline_scalar, after.baseline_runs, after.baseline_measurements) == (0.8, 1, ())


def test_a_baseline_set_by_hand_is_one_run_with_no_measurements(template_vault: Path) -> None:
    _store_document(template_vault, _mean_document())
    stale = _stored(template_vault)

    _write(
        template_vault,
        stale.model_copy(update={"baseline_scalar": 0.6}),
        operation=TransactionOperation.REBASELINE,
        principal=PERSON,
    )

    after = _stored(template_vault)
    assert (after.baseline_scalar, after.baseline_runs, after.baseline_measurements) == (0.6, 1, ())


@pytest.mark.parametrize(
    "operation",
    [
        TransactionOperation.CANARY_FREEZE,
        TransactionOperation.CANARY_RECORD,
        TransactionOperation.CANARY_NOISE_RECORD,
    ],
    ids=lambda operation: operation.trailer,
)
def test_a_canary_operation_is_refused_as_a_write_of_loop_state_and_leaves_it_as_stored(
    template_vault: Path, operation: TransactionOperation
) -> None:
    _store_document(template_vault, _mean_document())
    stale = _stored(template_vault)
    stored_file = template_vault / loop_state_path(TOPIC)
    before = (git_head_sha(template_vault), stored_file.read_bytes())

    with pytest.raises(KnoticaError) as refused:
        _write(
            template_vault,
            stale.model_copy(update={"baseline_scalar": 0.6}),
            operation=operation,
            principal=PERSON,
        )

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert operation.trailer in refused.value.message
    assert (git_head_sha(template_vault), stored_file.read_bytes()) == before


def test_a_policy_set_by_hand_keeps_the_mean_and_its_runs(template_vault: Path) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)

    _write(
        template_vault,
        stored.model_copy(update={"baseline_policy": "latest"}),
        operation=TransactionOperation.BASELINE_POLICY,
        principal=PERSON,
    )

    after = _stored(template_vault)
    assert baseline_identity(after) == baseline_identity(stored)
    assert after.baseline_policy == "latest"


def test_a_state_the_model_would_refuse_is_never_written(template_vault: Path) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)
    before = git_head_sha(template_vault)
    unreadable = stored.model_copy(update={"baseline_measurements": ()})

    # Only band-adopt writes a baseline of more than one run from its caller's state.
    with pytest.raises(ValidationError):
        _write(
            template_vault,
            unreadable,
            operation=TransactionOperation.BAND_ADOPT,
            principal=PERSON,
        )

    assert git_head_sha(template_vault) == before
    assert baseline_identity(_stored(template_vault)) == baseline_identity(stored)


# --- the written document ---------------------------------------------------------


def _written_document(vault: Path) -> dict[str, Any]:
    return json.loads((vault / loop_state_path(TOPIC)).read_text(encoding="utf-8"))


def test_a_state_with_no_band_is_written_without_a_band_key(template_vault: Path) -> None:
    _write(template_vault, LoopState(topic=TOPIC))

    assert "band" not in _written_document(template_vault)


def test_a_state_with_a_band_is_written_with_it(template_vault: Path) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)

    _write(template_vault, stored.model_copy(update={"last_error": "seen"}))

    assert _written_document(template_vault)["band"]["spread"] == BAND["spread"]


def test_taking_the_band_out_of_use_removes_the_key_from_the_document(
    template_vault: Path,
) -> None:
    _store_document(template_vault, _mean_document())
    stored = _stored(template_vault)

    _write(
        template_vault,
        stored.model_copy(update={"band": None}),
        operation=TransactionOperation.BAND_ADOPT,
        principal=PERSON,
    )

    assert "band" not in _written_document(template_vault)


def test_a_stored_null_band_and_a_missing_band_key_both_read_as_no_band(
    template_vault: Path,
) -> None:
    _store_document(template_vault, _mean_document(band=None))
    with_null = _stored(template_vault).band
    _store_document(template_vault, {k: v for k, v in _mean_document().items() if k != "band"})

    assert (with_null, _stored(template_vault).band) == (None, None)


# --- a member's verdict against what the stored state holds ---------------------------

GOLDEN = BAND["golden_manifest_sha"]
# Five runs in the baseline and one in the reading: the standard error is 0.012 * sqrt(1 + 1/5),
# about 0.0131, and the worse multiple of two puts the margin at about 0.0263 below the reference.
WITHIN_THE_MARGIN = MEAN_SCALAR - 0.02
BEYOND_THE_MARGIN = MEAN_SCALAR - 0.05


def _verdict(
    reading: float, *, stored: dict[str, Any] | None = None, golden: str | None = GOLDEN
) -> Verdict:
    return verdict_against(
        Member.SOURCE_CANDIDATE_GATE,
        LoopState.model_validate(stored or _mean_document()),
        reading=reading,
        reference=MEAN_SCALAR,
        golden_in_force=golden,
    )


def test_a_verdict_under_the_band_in_use_judges_a_reading_within_its_margin_as_noise() -> None:
    assert _verdict(WITHIN_THE_MARGIN) is Verdict.WITHIN_NOISE


def test_a_verdict_under_the_band_in_use_judges_a_reading_beyond_its_margin_as_worse() -> None:
    assert _verdict(BEYOND_THE_MARGIN) is Verdict.WORSE


def test_a_verdict_takes_the_baselines_run_count_from_the_stored_state() -> None:
    # One run in the baseline widens the standard error to 0.012 * sqrt(2) and the margin to
    # about 0.034, so a reading that is worse against five runs is only noise against one.
    one_run = _mean_document(baseline_runs=1, baseline_measurements=[])

    assert (_verdict(MEAN_SCALAR - 0.03), _verdict(MEAN_SCALAR - 0.03, stored=one_run)) == (
        Verdict.WORSE,
        Verdict.WITHIN_NOISE,
    )


def test_a_verdict_applies_no_margin_when_no_band_is_stored() -> None:
    no_band = _mean_document(band=None)

    assert (_verdict(MEAN_SCALAR, stored=no_band), _verdict(WITHIN_THE_MARGIN, stored=no_band)) == (
        Verdict.WITHIN_NOISE,
        Verdict.WORSE,
    )


def test_a_verdict_applies_no_margin_when_the_golden_set_in_force_is_not_the_bands() -> None:
    assert (
        _verdict(WITHIN_THE_MARGIN, golden="b" * 64),
        _verdict(WITHIN_THE_MARGIN, golden=None),
    ) == (
        Verdict.WORSE,
        Verdict.WORSE,
    )


def test_a_verdict_applies_no_margin_when_the_baseline_is_on_another_instrument() -> None:
    other_instrument = _mean_document(baseline_harness_version="another-instrument")

    assert _verdict(WITHIN_THE_MARGIN, stored=other_instrument) is Verdict.WORSE
