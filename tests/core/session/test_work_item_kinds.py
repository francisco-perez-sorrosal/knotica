"""The session's closed sets (outcome, health checks, unclean conditions) and a claim's holder."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from knotica.core.principal import Principal
from knotica.core.session import work_item
from knotica.core.session.work_item import (
    CLEARED_BY,
    CheckId,
    ClaimHolder,
    Outcome,
    UncleanCondition,
    holder_of,
)

DRIVER = Path(__file__).resolve().parents[2] / "acceptance" / "drivers" / "session_answers.py"
A_PERSON = Principal("human", "fperez", "cli")
AN_AGENT = Principal("agent", "claude", "mcp")
NOON = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)


def _driver_constant(name: str) -> Any:
    """A literal the acceptance driver assigns, read without importing the driver."""
    for node in ast.parse(DRIVER.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            value = node.value
            if isinstance(value, ast.Call):  # frozenset({...}): the literal is its one argument
                value = value.args[0]
            return ast.literal_eval(value)
    raise AssertionError(f"{DRIVER.name} assigns no {name}")


# --- Outcome -----------------------------------------------------------------------------


def test_an_outcome_is_publish_or_keep_open_and_nothing_else() -> None:
    assert [outcome.value for outcome in Outcome] == ["publish", "keep_open"]


def test_an_outcome_is_parsed_from_its_wire_word() -> None:
    assert (Outcome("publish"), Outcome("keep_open")) == (Outcome.PUBLISH, Outcome.KEEP_OPEN)


def test_a_word_that_is_no_outcome_is_refused() -> None:
    with pytest.raises(ValueError, match="abandon"):
        Outcome("abandon")


# --- CheckId, UncleanCondition -------------------------------------------------------------


def test_the_twelve_checks_are_in_the_lists_order_with_the_wire_names() -> None:
    assert [check.value for check in CheckId] == list(_driver_constant("HEALTH_CHECKS"))


def test_the_unclean_conditions_are_the_five_in_list_order() -> None:
    assert [condition.value for condition in UncleanCondition] == [
        "off_default_branch",
        "merge_in_progress",
        "uncommitted_changes",
        "claim_uncommitted",
        "merge_guarded_files",
    ]


def test_the_first_three_conditions_share_their_ids_with_the_first_three_checks() -> None:
    conditions = [condition.value for condition in UncleanCondition][:3]
    checks = [check.value for check in CheckId][:3]

    assert conditions == checks


# --- CLEARED_BY ----------------------------------------------------------------------------


def test_every_check_names_who_clears_it_and_nothing_else_is_named() -> None:
    assert set(CLEARED_BY) == set(CheckId)


def test_a_check_is_cleared_by_anyone_or_by_a_person() -> None:
    assert set(CLEARED_BY.values()) == {"anyone", "human"}


def test_the_checks_a_person_clears_are_the_ones_the_acceptance_driver_names() -> None:
    places = {place for place, check in enumerate(CheckId, start=1) if CLEARED_BY[check] == "human"}

    assert places == set(_driver_constant("PERSONS_CHECKS"))


def test_a_table_missing_a_check_is_refused_naming_it() -> None:
    short = set(CheckId) - {CheckId.CANARY_ALARM}

    with pytest.raises(RuntimeError, match="canary_alarm"):
        work_item._require_total(short)


def test_a_table_naming_something_that_is_no_check_is_refused() -> None:
    with pytest.raises(RuntimeError, match="not_a_check"):
        work_item._require_total({*CheckId, "not_a_check"})


def test_removing_a_check_from_the_table_fails_the_module_at_import() -> None:
    entry = '    CheckId.ARENA_ABORTED: "anyone",\n'
    source = Path(work_item.__file__).read_text(encoding="utf-8")
    assert source.count(entry) == 1, "the table no longer lists the arena check on one line"
    broken = ModuleType("knotica.core.session.work_item_without_a_check")

    with pytest.raises(RuntimeError, match="arena_aborted"):
        exec(compile(source.replace(entry, ""), "work_item.py", "exec"), broken.__dict__)  # noqa: S102


# --- ClaimHolder ---------------------------------------------------------------------------


def test_a_claim_holding_no_commit_has_no_holder_and_no_time() -> None:
    holder = holder_of(None, None)

    assert holder == ClaimHolder(None, None)
    assert not holder.holds_commits


def test_a_claim_holding_commits_names_its_first_principal_and_newest_time() -> None:
    holder = holder_of(A_PERSON, NOON)

    assert (holder.principal, holder.newest_at, holder.holds_commits) == (A_PERSON, NOON, True)


def test_a_claim_whose_first_commit_carries_no_principal_block_still_holds_commits() -> None:
    holder = holder_of(None, NOON)

    assert (holder.principal, holder.holds_commits) == (None, True)


def test_the_holder_is_the_same_for_the_same_commit_values() -> None:
    assert holder_of(AN_AGENT, NOON) == holder_of(AN_AGENT, NOON)


def test_a_principal_with_no_commit_time_is_an_impossible_holder() -> None:
    with pytest.raises(ValueError, match="no newest commit"):
        holder_of(A_PERSON, None)


def test_a_newest_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="UTC"):
        holder_of(A_PERSON, datetime(2026, 11, 7, 12, 0))  # noqa: DTZ001


def test_a_newest_time_in_another_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="UTC"):
        holder_of(A_PERSON, NOON.astimezone(timezone(timedelta(hours=2))))
