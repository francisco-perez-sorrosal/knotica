"""The arena's and the compile's state writers rewrite their records whole.

Each writer keeps every field a newer build stored (at the top level, inside each variant and
inside each history entry) and refuses a stored record this build cannot read, leaving its bytes.
"""

import json
import random
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import run_git

from knotica.core.arena import (
    ArenaStage,
    ArenaState,
    ArenaVariant,
    arena_state_path,
    read_arena_state,
    write_arena_state,
)
from knotica.core.compile_state import (
    CompileHistoryEntry,
    CompileState,
    compile_state_path,
    empty_compile_state,
    read_compile_state,
    record_compile_promoted,
    write_compile_state,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
RUNNER = Principal("agent", "runner-under-test", "loop")
SEEDS = range(8)


@pytest.fixture
def template_vault(template_vault: Path) -> Path:
    """The vault with the topic switched on, as a person does: the loop's own writes need it."""
    switch_topic_on(template_vault, TOPIC)
    return template_vault


def _unknown_fields(rng: random.Random, where: str) -> dict[str, Any]:
    values: list[Any] = [
        rng.randint(-5, 5),
        f"text-{rng.randint(0, 99)}",
        None,
        [rng.randint(0, 9), {"deep": rng.randint(0, 9)}],
        {"nested": {"again": rng.randint(0, 9)}},
    ]
    keys = rng.sample(range(100), rng.randint(1, 3))
    return {f"future_{where}_{key}": rng.choice(values) for key in keys}


def _arena_stored(rng: random.Random) -> dict[str, Any]:
    state = ArenaState(
        topic=TOPIC,
        race_id="race-1",
        stage=ArenaStage.completed,
        variants=[ArenaVariant(id="v1", label="a"), ArenaVariant(id="v2", label="b")],
    )
    body = state.model_dump(mode="json")
    body.update(_unknown_fields(rng, "top"))
    body["variants"] = [{**v, **_unknown_fields(rng, v["id"])} for v in body["variants"]]
    return body


def _compile_stored(rng: random.Random) -> dict[str, Any]:
    state = CompileState(
        topic=TOPIC,
        history=[
            CompileHistoryEntry(history_id="h1", branch="loop/h1"),
            CompileHistoryEntry(history_id="h2", branch="loop/h2"),
        ],
    )
    body = state.model_dump(mode="json")
    body.update(_unknown_fields(rng, "top"))
    body["history"] = [{**e, **_unknown_fields(rng, e["history_id"])} for e in body["history"]]
    return body


def _store_text(vault: Path, operation: TransactionOperation, path: str, text: str) -> None:
    with VaultTransaction(
        LocalFSStore(vault), vault, operation, TOPIC, "store", principal=RUNNER
    ) as txn:
        txn.write(path, text)


def _on_disk(vault: Path, path: str) -> dict[str, Any]:
    return json.loads((vault / path).read_text(encoding="utf-8"))


def _unknown_only(record: dict[str, Any], declared: set[str]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key not in declared}


@pytest.mark.parametrize("seed", SEEDS)
def test_an_arena_rewrite_keeps_every_unknown_field_of_the_state_and_each_variant(
    template_vault: Path, seed: int
) -> None:
    stored = _arena_stored(random.Random(seed))
    path = arena_state_path(TOPIC)
    _store_text(template_vault, TransactionOperation.ARENA_STATE, path, json.dumps(stored))
    state = read_arena_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None

    write_arena_state(
        LocalFSStore(template_vault),
        template_vault,
        state.model_copy(update={"message": "rewritten"}),
        title="rewrite",
        principal=RUNNER,
    )

    after = _on_disk(template_vault, path)
    assert after["message"] == "rewritten"
    top = set(ArenaState.model_fields)
    assert _unknown_only(after, top) == _unknown_only(stored, top)
    variant = set(ArenaVariant.model_fields)
    for kept, original in zip(after["variants"], stored["variants"], strict=True):
        assert _unknown_only(kept, variant) == _unknown_only(original, variant)


@pytest.mark.parametrize("seed", SEEDS)
def test_a_compile_rewrite_keeps_every_unknown_field_of_the_state_and_each_history_entry(
    template_vault: Path, seed: int
) -> None:
    stored = _compile_stored(random.Random(seed))
    path = compile_state_path(TOPIC)
    _store_text(template_vault, TransactionOperation.COMPILE_STATE, path, json.dumps(stored))
    state = read_compile_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None

    write_compile_state(
        LocalFSStore(template_vault),
        template_vault,
        state.model_copy(update={"message": "rewritten"}),
        principal=RUNNER,
    )

    after = _on_disk(template_vault, path)
    assert after["message"] == "rewritten"
    top = set(CompileState.model_fields)
    assert _unknown_only(after, top) == _unknown_only(stored, top)
    entry = set(CompileHistoryEntry.model_fields)
    for kept, original in zip(after["history"], stored["history"], strict=True):
        assert _unknown_only(kept, entry) == _unknown_only(original, entry)


def test_a_history_entry_changed_by_a_promotion_keeps_its_unknown_fields_whatever_its_place(
    template_vault: Path,
) -> None:
    stored = _compile_stored(random.Random(1))
    path = compile_state_path(TOPIC)
    _store_text(template_vault, TransactionOperation.COMPILE_STATE, path, json.dumps(stored))

    record_compile_promoted(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        "loop/h2",
        merge_sha="m",
        base_sha="b",
        head_sha="h",
        principal=RUNNER,
    )

    after = {row["history_id"]: row for row in _on_disk(template_vault, path)["history"]}
    original = {row["history_id"]: row for row in stored["history"]}
    entry = set(CompileHistoryEntry.model_fields)
    assert after["h2"]["promoted"] is True
    for history_id, row in original.items():
        assert _unknown_only(after[history_id], entry) == _unknown_only(row, entry)


def test_a_first_write_of_each_state_is_the_model_alone(template_vault: Path) -> None:
    write_arena_state(
        LocalFSStore(template_vault),
        template_vault,
        ArenaState(topic=TOPIC),
        title="first",
        principal=RUNNER,
    )
    write_compile_state(
        LocalFSStore(template_vault),
        template_vault,
        empty_compile_state(TOPIC),
        principal=RUNNER,
    )

    assert set(_on_disk(template_vault, arena_state_path(TOPIC))) == set(ArenaState.model_fields)
    assert set(_on_disk(template_vault, compile_state_path(TOPIC))) == set(
        CompileState.model_fields
    )


_ARENA_UNREADABLE = [
    "{ this is not json",
    json.dumps({"schema_version": 99, "topic": TOPIC}),
    json.dumps({"schema_version": 1, "topic": TOPIC, "baseline_scalar": "high"}),
]
_COMPILE_UNREADABLE = [
    "{ this is not json",
    json.dumps({"topic": TOPIC, "trial": "many"}),
    json.dumps({"topic": TOPIC, "history": [{"history_id": "h1"}]}),
]


@pytest.mark.parametrize("stored", _ARENA_UNREADABLE)
def test_an_arena_write_over_a_state_this_build_cannot_read_is_refused_and_leaves_its_bytes(
    template_vault: Path, stored: str
) -> None:
    path = arena_state_path(TOPIC)
    _store_text(template_vault, TransactionOperation.ARENA_STATE, path, stored)
    head = run_git(template_vault, "rev-parse", "HEAD")

    with pytest.raises(KnoticaError) as refusal:
        write_arena_state(
            LocalFSStore(template_vault),
            template_vault,
            ArenaState(topic=TOPIC),
            title="rewrite",
            principal=RUNNER,
        )

    assert refusal.value.code is ErrorCode.RECORD_UNREADABLE
    assert (template_vault / path).read_text(encoding="utf-8") == stored
    assert run_git(template_vault, "rev-parse", "HEAD") == head


@pytest.mark.parametrize("stored", _COMPILE_UNREADABLE)
def test_a_compile_write_over_a_state_this_build_cannot_read_is_refused_and_leaves_its_bytes(
    template_vault: Path, stored: str
) -> None:
    path = compile_state_path(TOPIC)
    _store_text(template_vault, TransactionOperation.COMPILE_STATE, path, stored)
    head = run_git(template_vault, "rev-parse", "HEAD")

    with pytest.raises(KnoticaError) as refusal:
        write_compile_state(
            LocalFSStore(template_vault),
            template_vault,
            empty_compile_state(TOPIC),
            principal=RUNNER,
        )

    assert refusal.value.code is ErrorCode.RECORD_UNREADABLE
    assert (template_vault / path).read_text(encoding="utf-8") == stored
    assert run_git(template_vault, "rev-parse", "HEAD") == head
