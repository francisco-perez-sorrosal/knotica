"""``metrics_read`` carries the topic's band at its top level, beside the records.

The band is read from the topic's loop state and the golden set in force, the way the
summary of ``wiki_status`` reads it; a topic with no band says so and shows no spread.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_dispatch_server, call_tool
from support.vault import run_git

from knotica.core.loop_state import loop_state_path
from knotica.evals.golden import golden_manifest_path
from knotica.mcp_server.tools_status import register_status_lane_tools

TOPIC = "agentic-systems"
HARNESS = "fake-band-read"
GOLDEN = "a" * 64
OTHER_GOLDEN = "b" * 64
SPREAD = 0.012
STORED_BAND: dict[str, Any] = {
    "spread": SPREAD,
    "repeats": 5,
    "questions": 3,
    "measurement_ids": ["20261208T100000Z-aaaa0001"],
    "harness_version": HARNESS,
    "golden_manifest_sha": GOLDEN,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": {"better": 1.5, "worse": 2.5, "alarm": 4.0},
}
RECORDS_PAYLOAD_KEYS = {"topic", "records", "has_more", "next_before_generation"}


def _commit_file(vault: Path, rel_path: str, text: str) -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    run_git(vault, "add", rel_path)
    run_git(vault, "commit", "-m", f"test: seed {rel_path}")


def _store_loop_state(vault: Path, **fields: object) -> None:
    document = {
        "schema_version": 1,
        "topic": TOPIC,
        "baseline_policy": "best",
        "baseline_scalar": 0.62,
        "baseline_harness_version": HARNESS,
        "baseline_golden_manifest_sha": GOLDEN,
        "updated_at": "2026-12-08T00:00:00Z",
        **fields,
    }
    _commit_file(vault, loop_state_path(TOPIC), json.dumps(document))


def _metrics_read() -> dict[str, Any]:
    server = build_dispatch_server(register_status_lane_tools)
    result = call_tool(server, "metrics_read", {"topic": TOPIC})
    assert result.isError is False, result
    return result.structuredContent


@pytest.fixture
def golden_set_in_force(template_vault: Path) -> Path:
    _commit_file(template_vault, golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    return template_vault


def test_the_band_in_use_is_reported_at_the_top_level_beside_the_records(
    golden_set_in_force: Path, vault_config: Path
) -> None:
    _store_loop_state(golden_set_in_force, band=STORED_BAND)

    body = _metrics_read()

    assert RECORDS_PAYLOAD_KEYS <= set(body)
    assert body["band"]["state"] == "in_use"
    assert body["band"]["spread"] == pytest.approx(SPREAD)
    assert body["band"]["measurements"] == STORED_BAND["measurement_ids"]
    assert body["band"]["multiples"] == STORED_BAND["multiples"]


def test_a_topic_the_loop_never_observed_says_no_band_and_shows_no_spread(
    template_vault: Path, vault_config: Path
) -> None:
    assert _metrics_read()["band"] == {"state": "none"}


def test_a_loop_state_with_no_band_says_no_band(
    golden_set_in_force: Path, vault_config: Path
) -> None:
    _store_loop_state(golden_set_in_force)

    assert _metrics_read()["band"] == {"state": "none"}


def test_a_band_adopted_on_another_golden_set_is_reported_stale_with_its_reason(
    template_vault: Path, vault_config: Path
) -> None:
    _commit_file(template_vault, golden_manifest_path(TOPIC), json.dumps({"sha256": OTHER_GOLDEN}))
    _store_loop_state(template_vault, band=STORED_BAND)

    band = _metrics_read()["band"]

    assert band["state"] == "stale"
    assert band["reason"]
    assert band["golden_manifest_sha"] == GOLDEN
