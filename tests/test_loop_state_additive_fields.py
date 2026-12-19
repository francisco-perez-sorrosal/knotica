"""Additive-field forward/back compatibility for :class:`knotica.core.loop_state.LoopState`.

The state is read leniently, but its writer rewrites it whole: what a newer build stored
that this one does not know is written back, and a stored state this build cannot read is
never replaced.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import (
    LoopState,
    empty_loop_state,
    loop_state_path,
    read_loop_state,
    write_loop_state,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"

# A LoopState JSON document as it would have been serialized before
# `last_eval_started_at` / `pending_retry` existed on the model.
_PRE_CHANGE_STATE_JSON = """
{
    "schema_version": 1,
    "topic": "agentic-systems",
    "stage": "idle",
    "baseline_policy": "latest",
    "baseline_scalar": 0.57,
    "baseline_harness_version": "h1",
    "baseline_corpus_ref": null,
    "candidate_branch": null,
    "candidate_sha": null,
    "last_scalar": null,
    "last_generation": null,
    "last_harness_version": null,
    "last_decision": "none",
    "last_error": null,
    "cursors": {},
    "updated_at": "2026-01-01T00:00:00Z"
}
"""


def test_pre_change_serialized_state_deserializes_with_stated_defaults() -> None:
    state = LoopState.model_validate_json(_PRE_CHANGE_STATE_JSON)
    assert state.last_eval_started_at is None
    assert state.pending_retry is False


def test_state_with_new_fields_round_trips() -> None:
    state = LoopState(
        topic=TOPIC,
        last_eval_started_at="2026-02-01T12:00:00+00:00",
        pending_retry=True,
    )
    reloaded = LoopState.model_validate_json(state.model_dump_json())
    assert reloaded.last_eval_started_at == state.last_eval_started_at
    assert reloaded.pending_retry is True


def test_pending_retry_defaults_false_on_a_fresh_state() -> None:
    # Placeholder covering only the field default here — the clearing behavior on a
    # successful eval completion is asserted once the failure-handler fix lands.
    state = LoopState(topic=TOPIC)
    assert state.pending_retry is False


RUNNER = Principal("agent", "runner-under-test", "loop")
PERSON = Principal("human", "owner", "cli")
NEWER = {"field_of_a_newer_build": {"kept": [1, 2]}, "another_newer_field": "kept"}
BAND: dict[str, Any] = {
    "spread": 0.012,
    "repeats": 5,
    "questions": 20,
    "measurement_ids": ["20261208T000000Z-aaaa0001"],
    "harness_version": "h1",
    "golden_manifest_sha": "a" * 64,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
}
STORED: dict[str, Any] = {
    "schema_version": 1,
    "topic": TOPIC,
    "baseline_scalar": 0.62,
    "baseline_harness_version": "h1",
    "baseline_runs": 3,
    "baseline_measurements": ["20261208T000000Z-aaaa0001", "20261208T000000Z-aaaa0002"],
    "band": BAND,
    "updated_at": "2026-12-08T00:00:00Z",
}


@pytest.fixture
def template_vault(template_vault: Path) -> Path:
    """The vault with the topic switched on, as a person does: the loop's own writes need it."""
    switch_topic_on(template_vault, TOPIC)
    return template_vault


def _store_text(vault: Path, text: str) -> None:
    with VaultTransaction(
        LocalFSStore(vault),
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "store",
        principal=RUNNER,
    ) as txn:
        txn.write(loop_state_path(TOPIC), text)


def _store_with_newer_fields(vault: Path) -> None:
    stored = {**STORED, **NEWER, "band": {**BAND, **NEWER}}
    _store_text(vault, json.dumps(stored))


def _on_disk(vault: Path) -> dict[str, Any]:
    return json.loads((vault / loop_state_path(TOPIC)).read_text(encoding="utf-8"))


def _read(vault: Path) -> LoopState:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None
    return state


def test_a_rewrite_by_the_loop_keeps_the_unknown_fields_of_the_state_and_its_band(
    template_vault: Path,
) -> None:
    _store_with_newer_fields(template_vault)

    write_loop_state(
        LocalFSStore(template_vault),
        template_vault,
        _read(template_vault).model_copy(update={"last_error": "recorded"}),
        principal=RUNNER,
    )

    after = _on_disk(template_vault)
    assert after["last_error"] == "recorded"
    assert all(after[key] == value for key, value in NEWER.items())
    assert all(after["band"][key] == value for key, value in NEWER.items())


def test_a_rewrite_with_no_reading_keeps_the_band_the_run_count_and_the_measurements(
    template_vault: Path,
) -> None:
    _store_with_newer_fields(template_vault)
    before = _on_disk(template_vault)

    write_loop_state(
        LocalFSStore(template_vault),
        template_vault,
        empty_loop_state(TOPIC).model_copy(update={"baseline_scalar": 0.01}),
        principal=RUNNER,
    )

    after = _on_disk(template_vault)
    for field in ("band", "baseline_scalar", "baseline_runs", "baseline_measurements"):
        assert after[field] == before[field]


def test_putting_the_band_out_of_use_removes_the_band_and_keeps_every_other_unknown_field(
    template_vault: Path,
) -> None:
    _store_with_newer_fields(template_vault)

    write_loop_state(
        LocalFSStore(template_vault),
        template_vault,
        _read(template_vault).model_copy(update={"band": None}),
        operation=TransactionOperation.BAND_ADOPT,
        principal=PERSON,
    )

    after = _on_disk(template_vault)
    assert "band" not in after
    assert all(after[key] == value for key, value in NEWER.items())


def test_a_state_with_no_stored_record_is_written_fresh(template_vault: Path) -> None:
    write_loop_state(
        LocalFSStore(template_vault), template_vault, empty_loop_state(TOPIC), principal=RUNNER
    )

    assert _on_disk(template_vault)["topic"] == TOPIC


@pytest.mark.parametrize(
    "stored",
    [
        "{ this is not json",
        json.dumps({**STORED, "schema_version": 99}),
        json.dumps({**STORED, "baseline_scalar": "high"}),
        json.dumps({**STORED, "baseline_runs": 2, "baseline_measurements": []}),
    ],
    ids=["not-json", "unknown-schema-version", "known-field-wrong-type", "inconsistent-mean"],
)
def test_a_write_over_a_state_this_build_cannot_read_is_refused_and_leaves_its_bytes(
    template_vault: Path, stored: str
) -> None:
    _store_text(template_vault, stored)
    head = run_git(template_vault, "rev-parse", "HEAD")

    with pytest.raises(KnoticaError) as refusal:
        write_loop_state(
            LocalFSStore(template_vault), template_vault, empty_loop_state(TOPIC), principal=RUNNER
        )

    assert refusal.value.code is ErrorCode.RECORD_UNREADABLE
    assert (template_vault / loop_state_path(TOPIC)).read_text(encoding="utf-8") == stored
    assert run_git(template_vault, "rev-parse", "HEAD") == head
