"""The canary's state writer rewrites its record whole.

An adoption keeps every field a newer build stored in the state, the band and the baseline,
and refuses a stored state this build cannot read, leaving its bytes and the vault's head.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_head_sha, run_git
from test_adopt_canary_band import (
    FIRST_ID,
    LATER,
    SECOND_ID,
    STATE_PATH,
    TOPIC,
    adopt,
    build_world,
    refusal,
    settle,
)

from knotica.core.band import CanaryBand, CanaryBaseline, CanaryState
from knotica.core.errors import ErrorCode

SEEDS = range(6)
STATE_KEYS = set(CanaryState.model_fields)
BAND_KEYS = set(CanaryBand.model_fields)
BASELINE_KEYS = set(CanaryBaseline.model_fields)


@pytest.fixture
def world(template_vault: Path) -> Path:
    build_world(template_vault)
    return template_vault


def _extras(seed: int, where: str) -> dict[str, Any]:
    values: list[Any] = [
        seed,
        f"text-{seed}",
        None,
        [seed, {"deep": seed}],
        {"nested": {"again": seed}},
    ]
    return {f"future_{where}_{n}": values[(seed + n) % len(values)] for n in range(1 + seed % 3)}


def _on_disk(vault: Path) -> dict[str, Any]:
    return json.loads((vault / STATE_PATH).read_text(encoding="utf-8"))


def _unknown_only(record: dict[str, Any], declared: set[str]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key not in declared}


def _store_with_extras(vault: Path, seed: int) -> dict[str, Any]:
    """Adopt once, then store the state again with unknown fields at every level."""
    adopt(vault)
    body = _on_disk(vault)
    body.update(_extras(seed, "top"))
    body["band"].update(_extras(seed, "band"))
    body["baseline"].update(_extras(seed, "baseline"))
    (vault / STATE_PATH).write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    settle(vault)
    return body


@pytest.mark.parametrize("seed", SEEDS)
def test_an_adoption_keeps_every_unknown_field_of_the_state_the_band_and_the_baseline(
    world: Path, seed: int
) -> None:
    stored = _store_with_extras(world, seed)

    adopt(world, ids=(FIRST_ID, SECOND_ID), baseline_from="mean", now=LATER)

    after = _on_disk(world)
    assert after["band"]["adopted_at"] != stored["band"]["adopted_at"]
    assert _unknown_only(after, STATE_KEYS) == _unknown_only(stored, STATE_KEYS)
    assert _unknown_only(after["band"], BAND_KEYS) == _unknown_only(stored["band"], BAND_KEYS)
    assert _unknown_only(after["baseline"], BASELINE_KEYS) == _unknown_only(
        stored["baseline"], BASELINE_KEYS
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_keeping_the_baseline_leaves_its_unknown_fields_as_stored(world: Path, seed: int) -> None:
    stored = _store_with_extras(world, seed)

    adopt(world, baseline_from="keep", now=LATER)

    after = _on_disk(world)
    assert after["baseline"] == stored["baseline"]
    assert _unknown_only(after["band"], BAND_KEYS) == _unknown_only(stored["band"], BAND_KEYS)


@pytest.mark.parametrize("seed", SEEDS)
def test_taking_the_band_out_of_use_keeps_the_baseline_whole_and_the_states_unknown_fields(
    world: Path, seed: int
) -> None:
    stored = _store_with_extras(world, seed)

    adopt(world, ids=("none",), baseline_from="keep")

    after = _on_disk(world)
    assert after["band"] is None
    assert after["baseline"] == stored["baseline"]
    assert _unknown_only(after, STATE_KEYS) == _unknown_only(stored, STATE_KEYS)


def test_a_first_adoption_stores_the_models_fields_alone(world: Path) -> None:
    adopt(world)

    after = _on_disk(world)
    assert set(after) == STATE_KEYS
    assert set(after["band"]) == BAND_KEYS
    assert set(after["baseline"]) == BASELINE_KEYS


def test_a_state_with_no_unknown_field_is_rewritten_to_the_bytes_the_model_dumps(
    world: Path,
) -> None:
    state = adopt(world)

    assert (world / STATE_PATH).read_text(encoding="utf-8") == state.model_dump_json(
        indent=2
    ) + "\n"


def _stored_state() -> dict[str, Any]:
    return {"schema_version": 1, "topic": TOPIC, "band": None, "baseline": None}


UNREADABLE = {
    "not json": "{ this is not json",
    "not an object": "[1, 2]",
    "a version this build does not know": json.dumps({**_stored_state(), "schema_version": 99}),
    "a known field of the wrong type": json.dumps({**_stored_state(), "band": "wide"}),
    "a band this build cannot read": json.dumps({**_stored_state(), "band": {"spread": 0.0}}),
    "another topic's state": json.dumps({**_stored_state(), "topic": "other-topic"}),
}


@pytest.mark.parametrize("text", UNREADABLE.values(), ids=UNREADABLE.keys())
@pytest.mark.parametrize("ids", [(FIRST_ID, SECOND_ID), ("none",)], ids=["into-use", "out-of-use"])
def test_an_adoption_over_a_state_this_build_cannot_read_is_refused_and_leaves_its_bytes(
    world: Path, text: str, ids: tuple[str, ...]
) -> None:
    (world / STATE_PATH).write_text(text, encoding="utf-8")
    settle(world)
    head = git_head_sha(world)

    refused = refusal(world, ids=ids)

    assert refused.code is ErrorCode.RECORD_UNREADABLE
    assert (world / STATE_PATH).read_text(encoding="utf-8") == text
    assert git_head_sha(world) == head
    assert run_git(world, "status", "--porcelain").strip() == ""


def test_the_refusal_names_the_file_and_never_a_stored_value(world: Path) -> None:
    marker = "MARKER-3f9a-do-not-print"
    (world / STATE_PATH).write_text(
        json.dumps({**_stored_state(), "band": marker}), encoding="utf-8"
    )
    settle(world)

    refused = refusal(world)

    assert STATE_PATH in refused.message
    assert marker not in refused.message + (refused.fix or "")
