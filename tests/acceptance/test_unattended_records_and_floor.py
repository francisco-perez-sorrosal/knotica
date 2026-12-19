"""Acceptance: rewrites keep what they do not know, and a build below a vault's floor writes nothing.

A rewrite of a topic's loop state, its switch, a gap record or a vault's ``format.json`` keeps
every field the stored record held that this build does not know, at the top level and inside
each nested object. A stored record the build cannot read (not JSON, an unknown
``schema_version``, a known field of the wrong type) is never replaced: the act is refused
``RECORD_UNREADABLE`` and the bytes stay. A vault's ``writer_floor`` above the build's format
level (1 in this step) refuses every write ``WRITER_FLOOR`` and answers every read; a newer
build's first write records its level, in the same commit, and no act lowers it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from drivers.attention_states import open_gaps
from drivers.bands import take_band_out_of_use_over_mcp
from drivers.control_center import answer_text, error_code, footprint, overview, topic_row
from drivers.entry_points import TOPIC, McpClient, init_vault_from_cli
from drivers.evaluations import golden_questions, improve_loop, seed_golden_set, summary
from drivers.scripted_models import ScriptedModels
from drivers.unattended import (
    FORMAT_RECORD,
    PERSON,
    autonomy_path,
    build_at_format_level,
    daemon_cycles,
    json_at_head,
    one_pass,
    store_autonomy,
    store_autonomy_text,
    switch_over_mcp,
)
from support.vault import run_git
from test_unattended_signals import banded_by_a_person

LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"
GAPS = f"{TOPIC}/.knotica/gaps/gaps.jsonl"
NEWER = {"field_of_a_newer_build": {"kept": [1, 2]}, "another_newer_field": "kept"}
BUILD_LEVEL = 1
ABOVE_THE_BUILD = 7


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def commit_by_hand(vault: Path, path: str, text: str) -> None:
    (vault / path).parent.mkdir(parents=True, exist_ok=True)
    (vault / path).write_text(text, encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", f"by hand: {path}")


def with_newer_fields(vault: Path, path: str, nested: str | None = None) -> None:
    record = json.loads((vault / path).read_text(encoding="utf-8"))
    record.update(NEWER)
    if nested is not None:
        record[nested].update(NEWER)
    commit_by_hand(vault, path, json.dumps(record))


def kept(record: dict[str, Any] | None, nested: str | None = None) -> bool:
    if record is None:
        return False
    inner = record.get(nested, {}) if nested else NEWER
    return all(record.get(k) == v for k, v in NEWER.items()) and all(
        inner.get(k) == v for k, v in NEWER.items()
    )


def digest(vault: Path, path: str) -> str:
    return hashlib.sha256((vault / path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Fields a writer does not know are written back
# ---------------------------------------------------------------------------


def test_the_loops_own_write_keeps_unknown_fields_of_the_loop_state_and_its_band(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    banded_by_a_person(template_vault)
    with_newer_fields(template_vault, LOOP_STATE, nested="band")

    passed = one_pass(template_vault, TOPIC)

    assert passed.exit_code == 0, passed.stderr
    assert kept(json_at_head(template_vault, LOOP_STATE), nested="band")


def test_a_loop_state_rewritten_with_no_reading_keeps_its_band_run_count_and_measurements(
    vault_config: Path, template_vault: Path
) -> None:
    banded_by_a_person(template_vault, runs=10)
    before = json_at_head(template_vault, LOOP_STATE) or {}

    run = improve_loop(ScriptedModels({}), template_vault, "--mark-observed")

    assert run.exit_code == 0, run.stderr
    after = json_at_head(template_vault, LOOP_STATE) or {}
    fields = ("band", "baseline_runs", "baseline_measurements")
    assert {k: after.get(k) for k in fields} == {k: before.get(k) for k in fields}


def test_putting_the_band_out_of_use_removes_the_band_and_keeps_every_other_unknown_field(
    vault_config: Path, template_vault: Path
) -> None:
    banded_by_a_person(template_vault)
    with_newer_fields(template_vault, LOOP_STATE, nested="band")

    result = take_band_out_of_use_over_mcp(PERSON)

    assert not result.is_error, result.payload
    after = json_at_head(template_vault, LOOP_STATE)
    assert after is not None and "band" not in after and kept(after)


def test_a_switch_keeps_unknown_fields_of_the_stored_switch(
    vault_config: Path, template_vault: Path
) -> None:
    store_autonomy(template_vault, TOPIC, {"schema_version": 1, "state": "off", **NEWER})

    switched = switch_over_mcp(TOPIC, "on", "main", PERSON)

    assert not switched.is_error, switched.payload
    after = json_at_head(template_vault, autonomy_path(TOPIC))
    assert kept(after) and (after or {}).get("state") == "on"


def test_a_gaps_review_keeps_unknown_fields_of_the_gap_and_its_evidence(
    vault_config: Path, template_vault: Path
) -> None:
    open_gaps(template_vault, TOPIC, 1)
    record = json.loads((template_vault / GAPS).read_text(encoding="utf-8").splitlines()[0])
    record.update(NEWER)
    record["evidence"].update(NEWER)
    commit_by_hand(template_vault, GAPS, json.dumps(record) + "\n")

    reviewed = McpClient().call(
        "fill",
        {"action": "review_gap", "topic": TOPIC, "gap_id": record["gap_id"],
         "decision": "dismiss", "reason": "covered elsewhere"},
        PERSON,
    )  # fmt: skip

    assert not reviewed.is_error, reviewed.payload
    shown = run_git(template_vault, "show", f"HEAD:{GAPS}").splitlines()[0]
    assert kept(json.loads(shown), nested="evidence")


def test_a_floors_rise_keeps_unknown_fields_of_the_format_record(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, FORMAT_RECORD, json.dumps({"writer_floor": 1, **NEWER}))

    with build_at_format_level(2):
        McpClient().write_page(TOPIC, "a-page", "a write that raises the floor", PERSON)

    after = json_at_head(template_vault, FORMAT_RECORD)
    assert kept(after) and (after or {}).get("writer_floor") == 2


# ---------------------------------------------------------------------------
# A record the writer cannot read is never replaced
# ---------------------------------------------------------------------------

UNREADABLE_LOOP_STATES = [
    pytest.param(lambda _s: "{ this is not json", id="not-json"),
    pytest.param(lambda s: json.dumps({**s, "schema_version": 99}), id="unknown-schema-version"),
    pytest.param(
        lambda s: json.dumps({**s, "baseline_scalar": "high"}), id="known-field-wrong-type"
    ),
]


@pytest.fixture
def unreadable_loop_state(
    request: pytest.FixtureRequest, vault_config: Path, template_vault: Path
) -> Path:
    seed_golden_set(template_vault, golden_questions())
    banded_by_a_person(template_vault)
    stored = json.loads((template_vault / LOOP_STATE).read_text(encoding="utf-8"))
    commit_by_hand(template_vault, LOOP_STATE, request.param(stored))
    return template_vault


@pytest.mark.parametrize("unreadable_loop_state", UNREADABLE_LOOP_STATES, indirect=True)
def test_a_pass_over_an_unreadable_loop_state_is_refused_and_leaves_its_bytes(
    unreadable_loop_state: Path,
) -> None:
    vault = unreadable_loop_state
    before = (digest(vault, LOOP_STATE), head(vault))

    run = one_pass(vault, TOPIC)

    assert run.exit_code != 0 and "RECORD_UNREADABLE" in run.stdout + run.stderr, run.stderr
    assert (digest(vault, LOOP_STATE), head(vault)) == before


@pytest.mark.parametrize("unreadable_loop_state", UNREADABLE_LOOP_STATES, indirect=True)
def test_a_scheduled_pass_on_a_topic_whose_loop_state_cannot_be_read_makes_no_commit(
    unreadable_loop_state: Path,
) -> None:
    vault = unreadable_loop_state
    store_autonomy(vault, TOPIC, {"schema_version": 1, "state": "on"})
    before = head(vault)

    daemon_cycles(1, fake_tick=False)

    assert head(vault) == before


@pytest.mark.parametrize("unreadable_loop_state", UNREADABLE_LOOP_STATES[:1], indirect=True)
def test_the_overview_lists_a_topic_whose_loop_state_cannot_be_read_as_unreadable(
    unreadable_loop_state: Path,
) -> None:
    row = topic_row("main", TOPIC)
    assert (row.get("status"), row.get("reason")) == ("unavailable", "unreadable"), row


@pytest.mark.parametrize(
    "stored",
    ['{ "schema_version": 1, "state": ', '{"schema_version": 2, "state": "on"}',
     '{"schema_version": 1, "state": ["on"]}'],
    ids=["not-json", "unknown-schema-version", "known-field-wrong-type"],
)  # fmt: skip
def test_a_switch_over_an_unreadable_record_is_refused_and_leaves_its_bytes(
    stored: str, vault_config: Path, template_vault: Path
) -> None:
    store_autonomy_text(template_vault, TOPIC, stored)
    before = footprint(template_vault)

    result = switch_over_mcp(TOPIC, "on", "main", PERSON)

    assert error_code(result) == "RECORD_UNREADABLE", result.payload
    assert footprint(template_vault) == before


# ---------------------------------------------------------------------------
# The writer floor
# ---------------------------------------------------------------------------


@pytest.fixture
def above_the_build(vault_config: Path, template_vault: Path) -> Path:
    seed_golden_set(template_vault, golden_questions())
    commit_by_hand(template_vault, FORMAT_RECORD, json.dumps({"writer_floor": ABOVE_THE_BUILD}))
    return template_vault


WRITES = {
    "write-page": lambda: McpClient().write_page(TOPIC, "a-page", "a write", PERSON),
    "store-source": lambda: McpClient().store_source(TOPIC, "source2026", PERSON),
    "create-topic": lambda: McpClient().create_topic("a-new-topic", PERSON),
    "switch": lambda: switch_over_mcp(TOPIC, "on", "main", PERSON),
}


@pytest.mark.parametrize("act", sorted(WRITES))
def test_each_write_of_a_build_below_the_floor_is_refused_naming_both_levels(
    act: str, above_the_build: Path
) -> None:
    before = footprint(above_the_build)

    result = WRITES[act]()

    assert error_code(result) == "WRITER_FLOOR", result.payload
    message = answer_text(result.payload)
    assert str(ABOVE_THE_BUILD) in message and str(BUILD_LEVEL) in message, message
    assert footprint(above_the_build) == before


def test_a_loop_pass_of_a_build_below_the_floor_is_refused_and_moves_no_ref(
    above_the_build: Path,
) -> None:
    refs = run_git(above_the_build, "for-each-ref")

    run = one_pass(above_the_build, TOPIC)

    assert run.exit_code != 0 and "WRITER_FLOOR" in run.stdout + run.stderr, run.stderr
    assert run_git(above_the_build, "for-each-ref") == refs


def test_a_refused_write_releases_the_lock_so_a_write_at_the_floor_succeeds_right_after(
    above_the_build: Path,
) -> None:
    WRITES["write-page"]()
    commit_by_hand(above_the_build, FORMAT_RECORD, json.dumps({"writer_floor": BUILD_LEVEL}))

    result = McpClient().write_page(TOPIC, "after-the-refusal", "a write", PERSON)

    assert not result.is_error, result.payload


def test_a_build_below_the_floor_still_answers_every_read(above_the_build: Path) -> None:
    assert overview()["vaults"][0]["status"] == "read"
    assert summary(TOPIC)


def test_a_format_record_that_cannot_be_read_refuses_every_write(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, FORMAT_RECORD, "{ not json")
    before = footprint(template_vault)

    result = WRITES["write-page"]()

    assert error_code(result) == "WRITER_FLOOR", result.payload
    assert footprint(template_vault) == before


def test_the_first_write_of_a_vault_without_a_floor_records_the_builds_level_in_that_one_commit(
    vault_config: Path, template_vault: Path, no_floor
) -> None:
    before = head(template_vault)

    WRITES["write-page"]()

    (commit,) = run_git(template_vault, "rev-list", f"{before}..HEAD").split()
    assert FORMAT_RECORD in run_git(template_vault, "show", "--name-only", "--format=", commit)
    assert json_at_head(template_vault, FORMAT_RECORD) == {"writer_floor": BUILD_LEVEL}


def test_a_build_at_the_floor_leaves_the_record_unchanged(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, FORMAT_RECORD, json.dumps({"writer_floor": BUILD_LEVEL}))
    before = head(template_vault)

    WRITES["write-page"]()

    changed = run_git(template_vault, "diff", "--name-only", before, "HEAD").split()
    assert changed and FORMAT_RECORD not in changed


def test_the_commits_a_loop_pass_makes_never_change_the_floor(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    commit_by_hand(template_vault, FORMAT_RECORD, json.dumps({"writer_floor": BUILD_LEVEL}))
    before = set(run_git(template_vault, "rev-list", "--all").split())

    one_pass(template_vault, TOPIC)

    made = set(run_git(template_vault, "rev-list", "--all").split()) - before
    touched = {
        sha: run_git(template_vault, "show", "--name-only", "--format=", sha) for sha in made
    }
    assert made and not [sha for sha, names in touched.items() if FORMAT_RECORD in names]


def test_a_vault_the_build_initializes_starts_at_the_builds_level(
    isolated_home: Path, hermetic_bin: Path, tmp_path: Path
) -> None:
    vault = tmp_path / "initialized"

    run = init_vault_from_cli(vault, hermetic_bin)

    assert run.returncode == 0, run.stderr
    root = run_git(vault, "rev-list", "--max-parents=0", "HEAD").strip()
    assert json.loads(run_git(vault, "show", f"{root}:{FORMAT_RECORD}")) == {
        "writer_floor": BUILD_LEVEL
    }


def test_a_build_above_the_floor_raises_it_in_its_first_commit(
    vault_config: Path, template_vault: Path
) -> None:
    commit_by_hand(template_vault, FORMAT_RECORD, json.dumps({"writer_floor": 1}))
    before = head(template_vault)

    with build_at_format_level(3):
        WRITES["write-page"]()

    (commit,) = run_git(template_vault, "rev-list", f"{before}..HEAD").split()
    assert (
        json.loads(run_git(template_vault, "show", f"{commit}:{FORMAT_RECORD}"))["writer_floor"]
        == 3
    )
