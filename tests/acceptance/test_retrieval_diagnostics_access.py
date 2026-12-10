"""Acceptance: the diagnostic is a read anyone may make, that changes nothing and calls no model.

Both units are classed ``read`` in the census of the reference, any principal kind may
call them, ``home`` and the ``improve`` lane list ``diagnostics_read`` at its
``observe`` stage, and the published tools stay 21. A call on either surface leaves
the vault's head, refs and files, the home directory and the temporary directory the
test assigns as they were, makes no model request, keeps nothing between calls, and
answers a window of 100 generations of 42 questions within 60 seconds. The reference
documents every parameter, flag, field and value.
"""

from __future__ import annotations

import tempfile
import time
from collections import Counter
from pathlib import Path

import pytest

from drivers.access_calls import home_state, vault_state
from drivers.census import _section, _table_rows, census_entries
from drivers.diagnostics import (
    Question,
    commit_generation,
    diagnose_from_cli,
    diagnose_over_mcp,
    diagnostics,
    manifest,
    record_generation,
    record_many_generations,
    source,
)
from drivers.entry_points import TOPIC, Declaration, McpClient, _data
from drivers.evaluations import command_text, run_knotica
from drivers.scripted_models import ScriptedModels, models_replaced
from support.dispatch import build_full_server, list_tools
from support.vault import git_head_sha

QUESTIONS = [
    Question("kept", cites=("page-a",), trace=("page-a", "page-b")),
    Question("lost", cites=("page-b",), trace=("page-c",), qa_accuracy=0.5),
]

EVERY_KIND = [
    pytest.param(Declaration("human", "owner"), id="human"),
    pytest.param(Declaration("agent", "worker-1"), id="agent"),
    pytest.param(Declaration("gate", "loop-gate"), id="gate"),
    pytest.param(Declaration("policy", "nightly"), id="policy"),
]


@pytest.fixture
def evaluated(vault_config: Path, template_vault: Path) -> Path:
    record_generation(template_vault, 1, QUESTIONS)
    return template_vault


@pytest.fixture
def assigned_temp_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty temporary directory this process and its children use for the test."""
    scratch = tmp_path / "assigned-tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(name, str(scratch))
    return scratch


# ---------------------------------------------------------------------------
# Class, census and lane
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("unit", ["diagnostics_read", "cli: improve diagnose"])
def test_the_census_classes_both_units_of_the_diagnostic_as_read(unit: str) -> None:
    assert dict(census_entries()).get(unit) == "read"


def test_the_census_lists_118_units_of_which_50_are_read_and_12_instrument() -> None:
    classes = Counter(cls for _, cls in census_entries())

    assert (sum(classes.values()), classes["read"], classes["instrument"]) == (118, 50, 12)


@pytest.mark.parametrize("declaration", EVERY_KIND)
def test_a_principal_of_any_kind_may_read_the_diagnostic_over_mcp(
    declaration: Declaration, evaluated: Path
) -> None:
    result = diagnose_over_mcp(declaration=declaration)

    assert not result.is_error, result.payload


@pytest.mark.parametrize("declaration", EVERY_KIND)
def test_a_principal_of_any_kind_may_read_the_diagnostic_on_the_command_line(
    declaration: Declaration, evaluated: Path
) -> None:
    run = diagnose_from_cli("--topic", TOPIC, "--json", declaration=declaration)

    assert run.exit_code == 0, command_text(run)


def improve_actions_in_home() -> dict[str, dict[str, object]]:
    payload = _data(McpClient().call("home", {}).payload)
    lanes = {lane["id"]: lane for lane in payload["lanes"]}
    return {action["id"]: action for action in lanes["improve"]["actions"]}


def test_home_lists_the_diagnostic_as_an_action_of_improve_at_its_observe_stage(
    isolated_home: Path,
) -> None:
    action = improve_actions_in_home().get("diagnostics_read")

    assert action is not None and action["stage"] == "observe", action


def test_the_improve_lanes_description_lists_the_diagnostic(isolated_home: Path) -> None:
    tools = {tool.name: tool for tool in list_tools(build_full_server())}

    assert "diagnostics_read" in (tools["improve"].description or "")


def test_the_server_still_publishes_21_tools(isolated_home: Path) -> None:
    assert len(list_tools(build_full_server())) == 21


# ---------------------------------------------------------------------------
# What a call never does
# ---------------------------------------------------------------------------


def test_a_call_over_mcp_leaves_the_vault_the_home_and_the_temporary_directory_untouched(
    evaluated: Path, isolated_home: Path, assigned_temp_dir: Path
) -> None:
    head, vault, home = git_head_sha(evaluated), vault_state(evaluated), home_state(isolated_home)

    answered = diagnose_over_mcp(generation=1)

    assert not answered.is_error, answered.payload
    assert (git_head_sha(evaluated), vault_state(evaluated)) == (head, vault)
    assert home_state(isolated_home) == home
    assert sorted(assigned_temp_dir.iterdir()) == []


def test_a_command_leaves_the_vault_the_home_and_the_temporary_directory_untouched(
    evaluated: Path, isolated_home: Path, tmp_path: Path
) -> None:
    child_temp = tmp_path / "child-tmp"
    child_temp.mkdir()
    head, vault, home = git_head_sha(evaluated), vault_state(evaluated), home_state(isolated_home)

    run = diagnose_from_cli("--topic", TOPIC, "--generation", "1", temp_dir=child_temp)

    assert run.exit_code == 0, command_text(run)
    assert (git_head_sha(evaluated), vault_state(evaluated)) == (head, vault)
    assert home_state(isolated_home) == home
    assert sorted(child_temp.iterdir()) == []


def test_a_call_over_mcp_answers_with_every_model_client_failing_when_used(
    evaluated: Path,
) -> None:
    models = ScriptedModels(script={})
    with models_replaced(models):
        answered = diagnose_over_mcp(generation=1)

    assert not answered.is_error, answered.payload
    assert models.total_requests() == 0, models.ledgers


def test_a_command_answers_with_every_model_client_failing_when_used(evaluated: Path) -> None:
    models = ScriptedModels(script={})

    run = run_knotica(models, "improve", "diagnose", "--topic", TOPIC, "--json")

    assert run.exit_code == 0, command_text(run)
    assert models.total_requests() == 0, models.ledgers


def test_a_manifest_committed_after_a_call_appears_in_the_next_call(evaluated: Path) -> None:
    first = diagnostics()
    corpus = record_generation(evaluated, 2, QUESTIONS)
    commit_generation(evaluated, 3, manifest(3, QUESTIONS, corpus))

    second = diagnostics()

    assert [e["generation"] for e in first["generations"]] == [1]
    assert [e["generation"] for e in second["generations"]] == [1, 2, 3]


FORTY_TWO = [
    Question(
        f"question-{index:02d}",
        cites=(f"page-{index % 7}",),
        trace=(f"page-{index % 5}", f"page-{index % 3}", f"page-{index % 7}", source("one")),
        qa_accuracy=1.0 if index % 4 else 0.5,
    )
    for index in range(42)
]
LATENCY_BOUND_SECONDS = 60.0


def test_a_window_of_100_generations_of_42_questions_answers_within_60_seconds(
    vault_config: Path, template_vault: Path
) -> None:
    record_many_generations(template_vault, range(1, 101), FORTY_TWO)
    started = time.perf_counter()

    answer = diagnostics()

    elapsed = time.perf_counter() - started
    assert len(answer["generations"]) == 100
    assert elapsed < LATENCY_BOUND_SECONDS, f"answered in {elapsed:.1f} s"


# ---------------------------------------------------------------------------
# The reference
# ---------------------------------------------------------------------------

DOCUMENTED_NAMES = [
    "diagnostics_read",
    "improve diagnose",
    "mean_reciprocal_rank",
    "reciprocal_rank",
    "lost_marks",
    "missed_without_loss",
    "per_question",
    "cited_pages",
    "absent_pages",
    "full_marks",
    "knowledge_absent",
    "not_retrieved",
    "synthesis_wrong",
    "manifest_unreadable",
    "no_trace",
    "commit_unavailable",
    "golden_set_unavailable",
]


@pytest.mark.parametrize("name", DOCUMENTED_NAMES)
def test_the_reference_names_each_field_value_and_unit_of_the_diagnostic(name: str) -> None:
    from drivers.census import REFERENCE

    assert name in REFERENCE.read_text(encoding="utf-8")


def reference_row(heading: str, first_cell: str) -> list[str] | None:
    rows = _table_rows(_section(heading))
    return next((row for row in rows if row[0] == first_cell), None)


def test_the_subcommand_table_lists_every_flag_of_improve_diagnose_and_the_limits_default() -> None:
    row = reference_row("### Subcommands", "`improve diagnose`")

    assert row is not None, "docs/reference.md lists no `improve diagnose` subcommand row"
    flags = " ".join(row[1:])
    assert [
        f for f in ("--topic", "--vault", "--generation", "--limit", "--json") if f not in flags
    ] == []
    assert "100" in flags, row


def test_the_operator_verb_table_lists_every_parameter_of_diagnostics_read_and_its_defaults() -> (
    None
):
    row = reference_row("### Operator verbs (lane actions only)", "`diagnostics_read`")

    assert row is not None, "docs/reference.md lists no `diagnostics_read` operator verb row"
    params = " ".join(row[1:])
    assert [p for p in ("topic", "vault", "generation", "limit") if p not in params] == []
    assert "100" in params, row
