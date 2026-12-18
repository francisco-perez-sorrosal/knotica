"""Acceptance: the gate's judgement of published work, claims outliving other units, the work in
flight on the overview, and the step's surfaces.

The gate judges published work once, at its newest commit, as one change: it merges what is
not worse as one commit on the default branch's first-parent line and keeps what is worse (or
what the merge guard refuses) under a refused name. No unit but ``end`` ends a claim. The
census grows by six units, the published tools and command names stay, the error codes grow by
at most two, and each act's ``--json`` answer equals its tool's.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from drivers import session_world as world
from drivers.census import census_entries
from drivers.control_center import topic_row
from drivers.entry_points import drive_candidate_through_gate
from drivers.goals_world import head
from drivers.session_protocol import (
    APPLY,
    CLI,
    KEEP_OPEN,
    MCP,
    NOT_WORSE,
    PUBLISH,
    WORSE,
    begin,
    claim,
    claimed,
    commit_on_claim,
    end,
    flight_counts,
    frozen_baseline,
    gate_pass,
    in_flight,
    plugin_commands,
    published,
    spelled,
)
from support.vault import run_git

REPO = Path(__file__).resolve().parents[2]

#: The surface at this step's base, counted from the code at c43f068 (not from memory).
BASE_CENSUS = {"admin": 8, "instrument": 21, "operate": 18, "read": 60, "write": 35}  # 142 units
BASE_PUBLISHED_TOOLS = 21
BASE_COMMAND_NAMES = frozenset({"answer", "desktop", "fill", "home", "improve", "init", "learn",
                                "mcp", "overview", "prompt", "service", "status", "tend"})  # fmt: skip
BASE_ERROR_CODES = 21
BASE_PLUGIN_COMMANDS = 16  # every commands/*.md but the directory guide


def _first_parent(vault: Path) -> list[str]:
    return run_git(vault, "rev-list", "--first-parent", "HEAD").split()


def _arena_state(vault: Path) -> bytes | None:
    from knotica.core.arena import arena_state_path

    path = vault / arena_state_path(world.TOPIC)
    return path.read_bytes() if path.is_file() else None


@pytest.fixture
def three_commits_published(vault_config: Path, template_vault: Path) -> tuple[str, list[str]]:
    """Published work of three commits on a topic whose baseline a person froze."""
    frozen_baseline()
    branch = published(template_vault, "three-pages", commits=3)
    return branch, run_git(template_vault, "rev-list", f"HEAD..{branch}").split()


# --- the gate -----------------------------------------------------------------------------------


def test_work_that_is_not_worse_merges_as_one_first_parent_commit_holding_all_three(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    _, three = three_commits_published
    line = _first_parent(template_vault)

    gate_pass(NOT_WORSE)

    gained = _first_parent(template_vault)[: len(_first_parent(template_vault)) - len(line)]
    assert len(gained) == 1
    merged = set(run_git(template_vault, "rev-list", f"{gained[0]}^1..{gained[0]}").split())
    assert set(three) <= merged


def test_merged_work_is_not_judged_again_by_a_second_pass(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    _, three = three_commits_published
    gate_pass(NOT_WORSE)

    asked = gate_pass(NOT_WORSE)

    assert [ref for ref in asked if ref in three] == []


def test_work_that_is_worse_is_kept_under_a_refused_name_with_its_commits_and_no_arena(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    _, three = three_commits_published
    arena, line = _arena_state(template_vault), _first_parent(template_vault)

    gate_pass(WORSE)

    flight = in_flight(begin())
    (kept,) = flight.refused
    assert flight.published == []
    assert set(run_git(template_vault, "rev-list", f"HEAD..{kept.branch}").split()) == set(three)
    assert (_arena_state(template_vault), _first_parent(template_vault)) == (arena, line)


def test_work_changing_the_goal_list_is_refused_by_the_merge_guard_and_kept(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    branch, three = three_commits_published
    from drivers.session_protocol import _commit_on_branch

    _commit_on_branch(
        template_vault, branch, world.GOALS_RECORD_PATH, b"{}\n", "by hand", world.day(9)
    )
    line = _first_parent(template_vault)

    gate_pass(NOT_WORSE)

    flight = in_flight(begin())
    assert _first_parent(template_vault) == line and flight.published == []
    (kept,) = flight.refused
    assert kept.work_item == "three-pages"
    kept_commits = run_git(template_vault, "rev-list", f"HEAD..{kept.branch}").split()
    assert (
        set(three) <= set(kept_commits) and len(kept_commits) == 4
    )  # the three, and the hand commit


# --- nothing but the end ends a claim ------------------------------------------------------------


def test_an_old_claim_survives_a_loop_pass_and_an_ingest_session(
    vault_config: Path, template_vault: Path
) -> None:
    branch = claimed("old-claim")
    commit_on_claim(template_vault, branch, f"{world.TOPIC}/old.md", at="2026-01-05T09:00:00+00:00")
    claim_tip = run_git(template_vault, "rev-parse", branch).strip()

    gate_pass(NOT_WORSE)
    drive_candidate_through_gate(template_vault, "kept")

    assert run_git(template_vault, "rev-parse", branch).strip() == claim_tip
    assert [line.work_item for line in in_flight(begin()).open_claims] == ["old-claim"]


# --- the control center --------------------------------------------------------------------------


def test_the_overview_row_counts_two_open_claims_one_published_and_one_refused(
    vault_config: Path, template_vault: Path
) -> None:
    claimed("open-a")
    claimed("open-b")
    published(template_vault, "refused-item")
    frozen_baseline()
    gate_pass(WORSE)
    published(template_vault, "waiting-item")
    world.add_second_topic(template_vault)

    rows = {
        name: flight_counts(topic_row(world.VAULT, name)) for name in (world.TOPIC, world.SECOND)
    }

    assert rows == {world.TOPIC: (2, 1, 1), world.SECOND: (0, 0, 0)}


# --- surfaces -------------------------------------------------------------------------------------


def test_the_census_grows_by_exactly_six_units_two_read_and_four_write() -> None:
    classes = Counter(cls for _, cls in census_entries())

    assert dict(classes) == {**BASE_CENSUS, "read": 62, "write": 39}


def test_the_published_tools_and_the_top_level_command_names_are_as_at_the_base(
    isolated_home: Path,
) -> None:
    from knotica.cli import COMMAND_NAMES
    from support.dispatch import build_full_server, list_tools

    assert len(list_tools(build_full_server())) == BASE_PUBLISHED_TOOLS
    assert frozenset(COMMAND_NAMES) == BASE_COMMAND_NAMES


def test_the_error_codes_grow_by_at_most_two() -> None:
    from knotica.core.errors import ErrorCode

    assert BASE_ERROR_CODES <= len(list(ErrorCode)) <= BASE_ERROR_CODES + 2


@pytest.mark.parametrize("act", ["begin", "claim", "end"])
def test_each_acts_json_on_the_command_line_holds_the_fields_and_values_of_its_tool(
    act: str, vault_config: Path, template_vault: Path
) -> None:
    world.journal(1)
    calls = {
        "begin": lambda surface: begin(surface=surface),
        "claim": lambda surface: claim("free-item", surface=surface),
        "end": lambda surface: end(work_item="free-item", surface=surface),
    }
    from drivers.session_protocol import clock_at

    with clock_at("2026-12-01T09:00:00Z"):
        tool, command = calls[act](MCP), calls[act](CLI)

    assert command.answer == tool.answer


def test_the_plugin_gains_a_start_command_and_an_end_command() -> None:
    commands = [p for p in (REPO / "commands").glob("*.md") if p.name != "CLAUDE.md"]

    assert len(commands) == BASE_PLUGIN_COMMANDS + 2
    start, finish = plugin_commands()
    assert {start.parent, finish.parent} == {REPO / "commands"}


def test_the_end_command_shows_a_dry_run_asks_the_outcome_and_asks_for_the_falsifiers_line() -> (
    None
):
    _, finish = plugin_commands()
    text = finish.read_text(encoding="utf-8")

    dry_at, apply_at = text.find("dry-run"), text.find("apply")
    assert 0 <= dry_at < apply_at, "the dry run must come before any apply"
    assert spelled(PUBLISH) in text and spelled(KEEP_OPEN) in text
    assert "Needed beyond the bearings:" in text


def test_begin_answers_on_the_lean_installation_with_no_evals_package_loaded(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import begin_on_the_lean_installation

    reply, loaded = begin_on_the_lean_installation()

    assert (reply.refused, loaded) == (False, []), reply.text


def test_an_end_keeping_a_claim_open_commits_only_the_journal(
    vault_config: Path, template_vault: Path
) -> None:
    claimed("free-item")
    tip = head(template_vault)

    end(work_item="free-item", outcome=KEEP_OPEN, mode=APPLY)

    changed = run_git(template_vault, "diff", "--name-only", tip, "HEAD").split()
    assert changed == [f"{world.TOPIC}/.knotica/progress.md"]
