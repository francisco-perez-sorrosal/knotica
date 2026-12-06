"""Acceptance: every commit knotica makes names who acted, through which entry point.

The record is a block of three git trailers at the end of the commit message,
read back with standard git trailer parsing. Scenarios drive knotica through its
entry points and read the vault's history from the outside.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from drivers.entry_points import (
    TOPIC,
    Declaration,
    McpClient,
    drive_candidate_through_gate,
    freeze_baseline_from_cli,
    init_vault_from_cli,
    run_loop_pass_started_over_mcp,
    run_scheduled_loop_pass,
    write_page_from_dashboard,
)
from drivers.vault_history import (
    Identity,
    author_and_committer,
    commits_made_since,
    every_commit,
    head_sha,
    principal,
    principal_trailers,
    subject,
)

WELL_FORMED_ID = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
ALLOWED_SURFACES = {"cli", "mcp", "dashboard", "loop"}
VAULT_IDENTITY = Identity("knotica-tests", "tests@knotica.invalid")


# ---------------------------------------------------------------------------
# The default principal of each entry point
# ---------------------------------------------------------------------------


def test_a_page_written_over_mcp_without_a_declaration_names_the_owner_as_a_human_through_mcp(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    result = McpClient().write_page(TOPIC, "planning-loops", "add planning loops")

    assert not result.is_error, result.payload
    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("human", "owner", "mcp")


def test_every_commit_of_an_undeclared_ingest_over_mcp_names_the_owner_through_mcp(
    vault_config: Path, template_vault: Path
) -> None:
    mcp = McpClient()
    before = every_commit(template_vault)

    mcp.create_topic("robotics")
    mcp.store_source("robotics", "doe2024robots")
    mcp.write_page("robotics", "robot-planning", "add robot planning")

    made = commits_made_since(template_vault, before)
    assert len(made) == 3, f"one commit per mutating operation, got {len(made)}"
    trailers_by_commit = {sha: principal_trailers(template_vault, sha) for sha in made}
    assert trailers_by_commit == {sha: principal("human", "owner", "mcp") for sha in made}


def test_a_baseline_frozen_from_the_command_line_without_a_declaration_names_the_owner_through_cli(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    completed = freeze_baseline_from_cli(template_vault, "0.50")

    assert completed.returncode == 0, completed.stderr
    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("human", "owner", "cli")


def test_the_commit_that_initializes_a_new_vault_names_the_owner_through_cli(
    isolated_home: Path, hermetic_bin: Path, tmp_path: Path
) -> None:
    vault = tmp_path / "new-vault"

    completed = init_vault_from_cli(vault, hermetic_bin)

    assert completed.returncode == 0, completed.stderr
    made = every_commit(vault)
    assert made, "init must land an initial commit"
    trailers_by_commit = {sha: principal_trailers(vault, sha) for sha in made}
    assert trailers_by_commit == {sha: principal("human", "owner", "cli") for sha in made}


def test_a_page_written_from_the_dashboard_without_a_declaration_names_the_owner_through_the_dashboard(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    write_page_from_dashboard(template_vault, TOPIC, "planning-loops", "add planning loops")

    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("human", "owner", "dashboard")


def test_a_loop_pass_on_its_own_schedule_records_the_loop_policy_on_every_commit_but_a_gate_verdict(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    run_scheduled_loop_pass(template_vault)

    made = commits_made_since(template_vault, before)
    trailers = [dict(principal_trailers(template_vault, sha)) for sha in sorted(made)]
    not_the_gate = [t for t in trailers if t.get("Knotica-Principal-Kind") != "gate"]
    assert not_the_gate, "the pass must make at least one commit of its own"
    assert all(t.get("Knotica-Surface") == "loop" for t in trailers), trailers
    assert all(
        t.get("Knotica-Principal-Kind") == "policy" and t.get("Knotica-Principal-Id") == "loop"
        for t in not_the_gate
    ), not_the_gate


def test_a_loop_pass_started_by_a_single_mcp_call_records_the_mcp_surface_on_every_commit(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    run_loop_pass_started_over_mcp(template_vault)

    made = commits_made_since(template_vault, before)
    assert made, "the pass must make at least one commit"
    surfaces = {
        dict(principal_trailers(template_vault, sha)).get("Knotica-Surface") for sha in made
    }
    assert surfaces == {"mcp"}


# ---------------------------------------------------------------------------
# A gate's verdict is the gate's own
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("verdict", ["kept", "rejected"])
def test_the_commit_a_gate_verdict_makes_records_the_gate_not_whoever_started_the_run(
    verdict: str, vault_config: Path, template_vault: Path
) -> None:
    verdict_commit = drive_candidate_through_gate(template_vault, verdict)

    trailers = principal_trailers(template_vault, verdict_commit)
    keys = [key for key, _ in trailers]
    values = dict(trailers)
    assert keys == ["Knotica-Principal-Kind", "Knotica-Principal-Id", "Knotica-Surface"], trailers
    assert values["Knotica-Principal-Kind"] == "gate"
    assert WELL_FORMED_ID.match(values["Knotica-Principal-Id"]), trailers
    assert values["Knotica-Surface"] in ALLOWED_SURFACES, trailers


# ---------------------------------------------------------------------------
# A declared principal applies to its own call only
# ---------------------------------------------------------------------------


def test_a_declared_agent_is_recorded_on_its_own_call_and_never_on_the_next_undeclared_one(
    vault_config: Path, template_vault: Path
) -> None:
    mcp = McpClient()
    mcp.write_page(TOPIC, "declared-page", "add declared page", Declaration("agent", "claude-code"))
    declared_commit = head_sha(template_vault)

    mcp.write_page(TOPIC, "undeclared-page", "add undeclared page")
    undeclared_commit = head_sha(template_vault)

    assert principal_trailers(template_vault, declared_commit) == principal(
        "agent", "claude-code", "mcp"
    )
    assert principal_trailers(template_vault, undeclared_commit) == principal(
        "human", "owner", "mcp"
    )


HUMAN_WITHOUT_AN_ID = [
    pytest.param(Declaration("human"), id="no-id"),
    pytest.param(Declaration("human", ""), id="empty-id"),
]


@pytest.mark.parametrize("declaration", HUMAN_WITHOUT_AN_ID)
def test_a_human_declared_over_mcp_without_an_id_or_with_an_empty_one_is_recorded_as_the_owner(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    McpClient().write_page(TOPIC, "planning-loops", "add planning loops", declaration)

    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("human", "owner", "mcp")


def test_a_human_declared_on_the_command_line_with_an_empty_id_is_recorded_as_the_owner(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    completed = freeze_baseline_from_cli(template_vault, "0.50", Declaration("human", ""))

    assert completed.returncode == 0, completed.stderr
    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("human", "owner", "cli")


def test_a_principal_declared_on_the_command_line_is_recorded_on_its_commit(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    completed = freeze_baseline_from_cli(
        template_vault, "0.50", Declaration("agent", "nightly-script")
    )

    assert completed.returncode == 0, completed.stderr
    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("agent", "nightly-script", "cli")


def test_an_id_of_sixty_four_allowed_characters_is_recorded_verbatim(
    vault_config: Path, template_vault: Path
) -> None:
    longest_id = "Ab9._-@" + "x" * 57
    before = every_commit(template_vault)

    result = McpClient().write_page(
        TOPIC, "planning-loops", "add planning loops", Declaration("agent", longest_id)
    )

    assert not result.is_error, result.payload
    (commit,) = commits_made_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal("agent", longest_id, "mcp")


# ---------------------------------------------------------------------------
# An invalid declaration is refused, with no commit
# ---------------------------------------------------------------------------

DECLARATIONS_WITH_A_NAMED_BAD_VALUE = [
    pytest.param(Declaration("robot", "worker-1"), "robot", id="kind-outside-the-allowed-set"),
    pytest.param(Declaration("agent", "x" * 65), "x" * 65, id="id-longer-than-64"),
    pytest.param(Declaration("agent", "two words"), "two words", id="id-with-a-space"),
]

DECLARATIONS_REFUSED_OUTRIGHT = [
    pytest.param(Declaration("agent"), id="agent-without-an-id"),
    pytest.param(Declaration("gate"), id="gate-without-an-id"),
    pytest.param(Declaration("policy"), id="policy-without-an-id"),
    pytest.param(Declaration("agent", ""), id="agent-with-an-empty-id"),
    pytest.param(
        Declaration("agent", "worker\nKnotica-Principal-Kind: human"),
        id="id-that-injects-a-trailer-line",
    ),
]


@pytest.mark.parametrize(("declaration", "bad_value"), DECLARATIONS_WITH_A_NAMED_BAD_VALUE)
def test_an_invalid_declaration_over_mcp_is_refused_as_an_invalid_argument_naming_the_value(
    declaration: Declaration, bad_value: str, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    result = McpClient().write_page(TOPIC, "planning-loops", "add planning loops", declaration)

    assert result.is_error, f"expected a refusal, got {result.payload!r}"
    assert result.payload["error"]["code"] == "INVALID_ARGUMENT", result.payload
    assert bad_value in result.payload["error"]["message"], result.payload
    assert every_commit(template_vault) == before, "a refused declaration must make no commit"


@pytest.mark.parametrize("declaration", DECLARATIONS_REFUSED_OUTRIGHT)
def test_a_declaration_missing_a_required_id_or_injecting_lines_over_mcp_is_refused_without_a_commit(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    result = McpClient().write_page(TOPIC, "planning-loops", "add planning loops", declaration)

    assert result.is_error, f"expected a refusal, got {result.payload!r}"
    assert result.payload["error"]["code"] == "INVALID_ARGUMENT", result.payload
    assert every_commit(template_vault) == before, "a refused declaration must make no commit"


@pytest.mark.parametrize(("declaration", "bad_value"), DECLARATIONS_WITH_A_NAMED_BAD_VALUE)
def test_an_invalid_declaration_on_the_command_line_exits_with_misuse_naming_the_value(
    declaration: Declaration, bad_value: str, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    completed = freeze_baseline_from_cli(template_vault, "0.50", declaration)

    assert completed.returncode == 2, completed.stderr
    assert bad_value in completed.stderr, completed.stderr
    assert every_commit(template_vault) == before, "a refused declaration must make no commit"


@pytest.mark.parametrize("declaration", DECLARATIONS_REFUSED_OUTRIGHT)
def test_a_declaration_missing_a_required_id_or_injecting_lines_on_the_command_line_exits_with_misuse(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    completed = freeze_baseline_from_cli(template_vault, "0.50", declaration)

    assert completed.returncode == 2, completed.stderr
    assert every_commit(template_vault) == before, "a refused declaration must make no commit"


# ---------------------------------------------------------------------------
# Existing records keep their shape (these pass before the change, on purpose)
# ---------------------------------------------------------------------------


def test_a_page_write_still_makes_one_commit_with_its_subject_author_and_committer_unchanged(
    vault_config: Path, template_vault: Path
) -> None:
    before = every_commit(template_vault)

    McpClient().write_page(TOPIC, "planning-loops", "add planning loops")

    (commit,) = commits_made_since(template_vault, before)
    assert subject(template_vault, commit) == (
        "knotica(write_page): agentic-systems — add planning loops"
    )
    assert author_and_committer(template_vault, commit) == (VAULT_IDENTITY, VAULT_IDENTITY)


def test_a_page_write_still_appends_only_its_usual_log_entry(
    vault_config: Path, template_vault: Path
) -> None:
    log = template_vault / "log.md"
    lines_before = log.read_text(encoding="utf-8").splitlines()

    McpClient().write_page(TOPIC, "planning-loops", "add planning loops")

    lines_after = log.read_text(encoding="utf-8").splitlines()
    added = [line for line in lines_after if line.strip() and line not in lines_before]
    entries = [line for line in added if not re.fullmatch(r"## \d{4}-\d{2}-\d{2}", line)]
    assert entries == [
        "* **Update**: write_page · agentic-systems — add planning loops "
        "([[agentic-systems/planning-loops]])"
    ]


def test_rewriting_a_page_with_identical_content_still_makes_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    mcp = McpClient()
    mcp.write_page(TOPIC, "planning-loops", "add planning loops")
    before = every_commit(template_vault)

    result = mcp.write_page(TOPIC, "planning-loops", "add planning loops")

    assert not result.is_error, result.payload
    assert result.payload["changed"] is False, result.payload
    assert every_commit(template_vault) == before
