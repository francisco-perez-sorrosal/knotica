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
    answer_naming_no_surface,
    begin,
    claim,
    claimed,
    commit_on_claim,
    end,
    flight_counts,
    frozen_baseline,
    gate_pass,
    in_flight,
    EVALUATION_FAILED,
    REFUSED_BY_THE_GATE,
    gate_pass_failing_on,
    plugin_commands,
    published,
    refusal_causes,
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


def _changes_a_page_or_source(vault: Path, commit: str) -> bool:
    """Whether ``commit`` changes a page or a source of the topic (the topic's own records
    under its ``.knotica`` folder, the gate's loop-state records among them, are neither)."""
    changed = run_git(vault, "show", "--no-renames", "--name-only", "--format=", commit).split()
    pages = [p for p in changed if p.startswith(f"{world.TOPIC}/")]
    return any(not p.startswith(f"{world.TOPIC}/.knotica/") for p in pages) or any(
        p.startswith(f"sources/{world.TOPIC}/") for p in changed
    )


def _added_to_default(vault: Path, before: str) -> list[str]:
    return run_git(vault, "rev-list", "--first-parent", f"{before}..HEAD").split()


def _is_merge(vault: Path, commit: str) -> bool:
    return len(run_git(vault, "rev-list", "--parents", "-n", "1", commit).split()) > 2


def _resolved(vault: Path, refs: list[str | None]) -> set[str]:
    return {run_git(vault, "rev-parse", ref).strip() for ref in refs if ref}


def test_work_that_is_not_worse_merges_in_exactly_one_merge_commit_holding_all_three(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    _, three = three_commits_published
    before = head(template_vault)

    gate_pass(NOT_WORSE)

    added = _added_to_default(template_vault, before)
    merges = [c for c in added if _is_merge(template_vault, c)]
    assert len(merges) == 1, added
    holds = set(run_git(template_vault, "rev-list", f"{merges[0]}^1..{merges[0]}").split())
    assert set(three) <= holds


def test_every_other_commit_a_passing_gate_adds_changes_no_page_or_source_of_the_topic(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    before = head(template_vault)

    gate_pass(NOT_WORSE)

    others = [
        c for c in _added_to_default(template_vault, before) if not _is_merge(template_vault, c)
    ]
    assert [c for c in others if _changes_a_page_or_source(template_vault, c)] == []


def test_merged_work_is_not_judged_again_by_a_second_pass(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    branch, three = three_commits_published
    tip = run_git(template_vault, "rev-parse", branch).strip()
    gate_pass(NOT_WORSE)

    asked = gate_pass(NOT_WORSE)

    assert tip not in _resolved(template_vault, asked)


def test_work_that_is_worse_is_kept_with_its_commits_listed_as_refused_and_no_arena(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    _, three = three_commits_published
    arena, before = _arena_state(template_vault), head(template_vault)

    gate_pass(WORSE)

    reply = begin()
    flight = in_flight(reply)
    (kept,) = flight.refused
    assert flight.published == [] and kept.work_item == "three-pages"
    assert set(run_git(template_vault, "rev-list", f"HEAD..{kept.branch}").split()) == set(three)
    assert refusal_causes(reply) == {"three-pages": REFUSED_BY_THE_GATE}
    assert _arena_state(template_vault) == arena
    added = _added_to_default(template_vault, before)
    assert [c for c in added if _changes_a_page_or_source(template_vault, c)] == []


def test_work_changing_the_goal_list_is_refused_by_the_merge_guard_and_kept(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    branch, three = three_commits_published
    from drivers.session_protocol import _commit_on_branch

    _commit_on_branch(
        template_vault, branch, world.GOALS_RECORD_PATH, b"{}\n", "by hand", world.day(9)
    )
    work = set(run_git(template_vault, "rev-list", f"HEAD..{branch}").split())

    gate_pass(NOT_WORSE)  # the driver asserts that the pass answered a result, not an error

    flight = in_flight(begin())
    assert flight.published == []
    (kept,) = flight.refused
    assert kept.work_item == "three-pages"
    assert set(run_git(template_vault, "rev-list", f"HEAD..{kept.branch}").split()) == work
    assert set(three) <= work


def test_work_whose_evaluation_raises_is_kept_and_listed_as_refused_for_a_failed_evaluation(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    branch, three = three_commits_published
    tip = run_git(template_vault, "rev-parse", branch).strip()

    asked = gate_pass_failing_on(template_vault, tip)  # asserts a result, not an error

    reply = begin()
    flight = in_flight(reply)
    assert tip in asked and flight.published == []
    (kept,) = flight.refused
    assert set(run_git(template_vault, "rev-list", f"HEAD..{kept.branch}").split()) == set(three)
    assert refusal_causes(reply) == {"three-pages": EVALUATION_FAILED}


def test_refused_work_claimed_again_and_published_with_no_new_commit_is_judged_again(
    three_commits_published: tuple[str, list[str]], template_vault: Path
) -> None:
    gate_pass(WORSE)
    (kept,) = in_flight(begin()).refused
    refused_tip = run_git(template_vault, "rev-parse", kept.branch).strip()
    claimed("three-pages")
    assert not end(work_item="three-pages", outcome=PUBLISH, mode=APPLY).refused

    asked = gate_pass(WORSE)

    assert refused_tip in _resolved(template_vault, asked)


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

    assert dict(classes) == {**BASE_CENSUS, "read": 67, "write": 41, "instrument": 25}


def test_the_published_tools_and_the_top_level_command_names_are_as_at_the_base(
    isolated_home: Path,
) -> None:
    from knotica.cli import COMMAND_NAMES
    from support.dispatch import build_full_server, list_tools

    assert len(list_tools(build_full_server())) == BASE_PUBLISHED_TOOLS
    assert frozenset(COMMAND_NAMES) == BASE_COMMAND_NAMES | {"vault"}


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

    assert answer_naming_no_surface(command) == answer_naming_no_surface(tool)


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


def test_an_end_keeping_a_claim_open_commits_the_journal_and_the_vaults_log_and_nothing_else(
    vault_config: Path, template_vault: Path
) -> None:
    claimed("free-item")
    tip = head(template_vault)

    end(work_item="free-item", outcome=KEEP_OPEN, mode=APPLY)

    changed = run_git(template_vault, "diff", "--name-only", tip, "HEAD").split()
    assert sorted(changed) == sorted([f"{world.TOPIC}/.knotica/progress.md", "log.md"]), changed
