"""What needs a person's attention, decided from facts alone and kept as data.

The table below is the specification's: each kind with its urgency, its lane and when it
holds. The module's own table is never read to build an expectation; it is compared to this
one, so a changed urgency or lane fails by value.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import random
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import pytest

from knotica.core import attention_signals
from knotica.core.arena import ArenaStage
from knotica.core.attention_signals import (
    ARENA_ABORTED,
    SIGNAL_RULES,
    AttentionCounts,
    AttentionFacts,
    Signal,
    SignalKind,
    Urgency,
    attention_counts,
    render_signals,
    signals_of,
)

#: The specification's order, urgency and lane for each kind.
SPECIFIED: tuple[tuple[str, str, str], ...] = (
    ("refused_rework", "blocked", "fill"),
    ("pending_suggestions", "waiting", "fill"),
    ("gaps_awaiting_discovery", "waiting", "fill"),
    ("gaps_answered_in_vault", "waiting", "fill"),
    ("arena_aborted", "blocked", "improve"),
    ("baseline_unreachable", "blocked", "improve"),
    ("canary_alarm", "waiting", "improve"),
    ("compile_ready", "waiting", "improve"),
    ("runner_active", "running", "improve"),
    ("instrument_changed", "blocked", "improve"),
    ("unattended_commits", "waiting", "tend"),
)

FIRED = {"state": "fired", "message": "the canary fell beyond its noise"}

QUIET = AttentionFacts(
    refused_awaiting_rework=0,
    pending=0,
    suggestions_total=0,
    open_gaps=0,
    answered_in_vault=0,
    arena_stage=None,
    baseline_unreachable=False,
    canary_alarm=None,
    compile_ready=False,
    runner_alive=False,
    instrument_drift_parts=0,
    flagged_commits=0,
)

#: For each kind, the facts built for it alone and the count its row carries.
BUILT_FOR: tuple[tuple[str, dict[str, Any], int], ...] = (
    ("refused_rework", {"refused_awaiting_rework": 2}, 2),
    ("pending_suggestions", {"pending": 3, "suggestions_total": 3}, 3),
    ("gaps_awaiting_discovery", {"open_gaps": 4}, 4),
    ("gaps_answered_in_vault", {"answered_in_vault": 2}, 2),
    ("arena_aborted", {"arena_stage": "aborted"}, 1),
    ("baseline_unreachable", {"baseline_unreachable": True}, 1),
    ("canary_alarm", {"canary_alarm": FIRED}, 1),
    ("compile_ready", {"compile_ready": True}, 1),
    ("runner_active", {"runner_alive": True}, 1),
    ("instrument_changed", {"instrument_drift_parts": 2}, 2),
    ("unattended_commits", {"flagged_commits": 16}, 16),
)

EVERYTHING = dataclasses.replace(
    QUIET,
    refused_awaiting_rework=2,
    pending=3,
    suggestions_total=3,
    open_gaps=4,
    answered_in_vault=2,
    arena_stage="aborted",
    baseline_unreachable=True,
    canary_alarm=FIRED,
    compile_ready=True,
    runner_alive=True,
    instrument_drift_parts=3,
    flagged_commits=16,
)
# Open gaps raise their own row only while no suggestion was ever proposed.
EVERYTHING = dataclasses.replace(EVERYTHING, suggestions_total=0)


def facts(**changes: Any) -> AttentionFacts:
    return dataclasses.replace(QUIET, **changes)


# ---------------------------------------------------------------------------
# The closed set and its table
# ---------------------------------------------------------------------------


def test_the_kinds_are_the_specifications_eleven_in_its_order() -> None:
    assert [kind.value for kind in SignalKind] == [kind for kind, _, _ in SPECIFIED]


@pytest.mark.parametrize(("kind", "urgency", "lane"), SPECIFIED)
def test_each_kinds_urgency_and_lane_are_the_specifications(
    kind: str, urgency: str, lane: str
) -> None:
    assert SIGNAL_RULES[SignalKind(kind)] == (Urgency(urgency), lane)


def test_the_rule_table_holds_exactly_the_kinds_and_cannot_be_written_to() -> None:
    assert set(SIGNAL_RULES) == set(SignalKind)
    assert isinstance(SIGNAL_RULES, MappingProxyType)
    with pytest.raises(TypeError):
        SIGNAL_RULES[SignalKind.COMPILE_READY] = (Urgency.BLOCKED, "fill")  # type: ignore[index]


def test_a_table_missing_a_kind_is_refused_when_it_is_checked() -> None:
    missing_one = {
        kind: SIGNAL_RULES[kind] for kind in SignalKind if kind is not SignalKind.RUNNER_ACTIVE
    }

    with pytest.raises(RuntimeError, match="runner_active"):
        attention_signals._require_total(missing_one)


def test_a_table_naming_a_kind_that_is_not_one_is_refused_when_it_is_checked() -> None:
    extra: Mapping[Any, Any] = {**SIGNAL_RULES, "invented": (Urgency.WAITING, "fill")}

    with pytest.raises(RuntimeError, match="invented"):
        attention_signals._require_total(extra)


def test_the_arena_stage_that_raises_a_row_is_the_arenas_aborted() -> None:
    assert ARENA_ABORTED == ArenaStage.aborted.value


# ---------------------------------------------------------------------------
# A row: its count, and its urgency and lane read from the table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(SignalKind))
def test_a_rows_urgency_and_lane_are_the_tables_for_its_kind(kind: SignalKind) -> None:
    row = Signal(kind, 1)

    assert (row.urgency, row.lane) == SIGNAL_RULES[kind]


@pytest.mark.parametrize("count", [0, -1])
def test_a_row_with_no_count_cannot_be_built(count: int) -> None:
    with pytest.raises(ValueError, match="count"):
        Signal(SignalKind.PENDING_SUGGESTIONS, count)


def test_a_row_whose_urgency_disagrees_with_its_kind_cannot_be_built() -> None:
    with pytest.raises(TypeError):
        Signal(SignalKind.COMPILE_READY, 1, urgency=Urgency.BLOCKED)  # type: ignore[call-arg]
    with pytest.raises(dataclasses.FrozenInstanceError):
        Signal(SignalKind.COMPILE_READY, 1).urgency = Urgency.BLOCKED  # type: ignore[misc]


def test_a_row_and_the_facts_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        Signal(SignalKind.COMPILE_READY, 1).count = 2  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        QUIET.pending = 1  # type: ignore[misc]


def test_the_facts_must_all_be_given() -> None:
    with pytest.raises(TypeError):
        AttentionFacts(pending=1)  # type: ignore[call-arg]


@pytest.mark.parametrize("left_out", ["instrument_drift_parts", "flagged_commits"])
def test_facts_built_without_either_unattended_count_are_refused(left_out: str) -> None:
    given = {
        field.name: getattr(QUIET, field.name)
        for field in dataclasses.fields(QUIET)
        if field.name != left_out
    }

    with pytest.raises(TypeError, match=left_out):
        AttentionFacts(**given)


# ---------------------------------------------------------------------------
# Each kind arises from the facts built for it, and not on its edges
# ---------------------------------------------------------------------------


def test_a_topic_with_nothing_to_report_has_no_row() -> None:
    assert signals_of(QUIET) == ()


@pytest.mark.parametrize(("kind", "changes", "count"), BUILT_FOR)
def test_each_kind_arises_from_the_facts_built_for_it_with_its_count(
    kind: str, changes: dict[str, Any], count: int
) -> None:
    (row,) = signals_of(facts(**changes))

    expected = next(spec for spec in SPECIFIED if spec[0] == kind)
    assert (row.kind.value, row.urgency.value, row.lane, row.count) == (*expected, count)


def test_open_gaps_beside_one_old_suggestion_raise_no_row_of_gaps_awaiting_discovery() -> None:
    beside_one_suggestion = facts(open_gaps=4, suggestions_total=1)

    assert signals_of(beside_one_suggestion) == ()


def test_open_gaps_the_vault_already_answers_raise_their_own_row_beside_a_suggestion() -> None:
    answered = facts(open_gaps=4, answered_in_vault=2, suggestions_total=1)

    assert signals_of(answered) == (Signal(SignalKind.GAPS_ANSWERED_IN_VAULT, 2),)


def test_no_open_gap_raises_no_row_of_gaps_awaiting_discovery() -> None:
    assert signals_of(facts(open_gaps=0, suggestions_total=0)) == ()


@pytest.mark.parametrize("stage", [None, *(s.value for s in ArenaStage if s.value != "aborted")])
def test_an_arena_stage_other_than_aborted_raises_no_row(stage: str | None) -> None:
    assert signals_of(facts(arena_stage=stage)) == ()


def test_a_canary_alarm_row_arises_only_when_the_facts_carry_one() -> None:
    assert signals_of(facts(canary_alarm=None)) == ()
    assert signals_of(facts(canary_alarm=FIRED)) == (Signal(SignalKind.CANARY_ALARM, 1),)


def test_a_row_holds_nothing_of_the_alarm_it_was_raised_by() -> None:
    (row,) = render_signals(signals_of(facts(canary_alarm=FIRED)))

    assert row == {"kind": "canary_alarm", "urgency": "waiting", "lane": "improve", "count": 1}
    assert "fell beyond" not in json.dumps(row)


def test_a_flag_raises_one_row_of_count_one_however_the_other_facts_stand() -> None:
    noisy = facts(pending=9, suggestions_total=9, runner_alive=True)

    counts = {row.kind: row.count for row in signals_of(noisy)}
    assert counts == {SignalKind.PENDING_SUGGESTIONS: 9, SignalKind.RUNNER_ACTIVE: 1}


# ---------------------------------------------------------------------------
# Rows come in the enum's order
# ---------------------------------------------------------------------------


def test_every_kind_at_once_gives_the_eleven_rows_in_the_specifications_order() -> None:
    assert [row.kind.value for row in signals_of(EVERYTHING)] == [k for k, _, _ in SPECIFIED]


def test_a_subset_keeps_the_specifications_order_whatever_order_the_facts_were_set_in() -> None:
    some = facts(
        runner_alive=True,
        compile_ready=True,
        pending=1,
        suggestions_total=1,
        refused_awaiting_rework=1,
    )

    assert [row.kind.value for row in signals_of(some)] == [
        "refused_rework",
        "pending_suggestions",
        "compile_ready",
        "runner_active",
    ]


# ---------------------------------------------------------------------------
# The rendering, and the counts by urgency
# ---------------------------------------------------------------------------


def test_a_rendered_row_is_four_plain_values_that_survive_json() -> None:
    rendered = render_signals(signals_of(EVERYTHING))

    assert [set(row) for row in rendered] == [{"kind", "urgency", "lane", "count"}] * len(SPECIFIED)
    assert all(type(value) in (str, int) for row in rendered for value in row.values())
    assert json.loads(json.dumps(rendered)) == rendered


def test_no_row_renders_to_an_empty_list() -> None:
    assert render_signals(()) == []


def test_the_unattended_rows_count_by_their_own_urgency() -> None:
    rows = [Signal(SignalKind.INSTRUMENT_CHANGED, 3), Signal(SignalKind.UNATTENDED_COMMITS, 16)]

    assert attention_counts(rows) == AttentionCounts(blocked=1, waiting=1, running=0)


def test_the_unattended_rows_render_with_the_tend_lane_beside_the_improve_one() -> None:
    rendered = render_signals(signals_of(facts(instrument_drift_parts=1, flagged_commits=4)))

    assert rendered == [
        {"kind": "instrument_changed", "urgency": "blocked", "lane": "improve", "count": 1},
        {"kind": "unattended_commits", "urgency": "waiting", "lane": "tend", "count": 4},
    ]


def test_the_counts_are_the_number_of_rows_of_each_urgency_not_their_counts() -> None:
    rows = [
        Signal(SignalKind.REFUSED_REWORK, 7),
        Signal(SignalKind.ARENA_ABORTED, 1),
        Signal(SignalKind.PENDING_SUGGESTIONS, 5),
        Signal(SignalKind.GAPS_AWAITING_DISCOVERY, 1),
        Signal(SignalKind.COMPILE_READY, 1),
        Signal(SignalKind.CANARY_ALARM, 1),
        Signal(SignalKind.RUNNER_ACTIVE, 1),
    ]

    assert attention_counts(rows) == AttentionCounts(blocked=2, waiting=4, running=1)


def test_a_vaults_counts_add_over_its_topics_rows() -> None:
    topic_a = signals_of(facts(refused_awaiting_rework=2, pending=3, suggestions_total=3))
    topic_b = signals_of(facts(compile_ready=True, runner_alive=True))

    assert attention_counts([*topic_a, *topic_b]) == AttentionCounts(
        blocked=1, waiting=2, running=1
    )


def test_no_row_gives_all_three_counts_at_zero() -> None:
    assert attention_counts(()) == AttentionCounts(blocked=0, waiting=0, running=0)


# ---------------------------------------------------------------------------
# Whatever the facts, the rows keep the contract
# ---------------------------------------------------------------------------


def _expected_counts(f: AttentionFacts) -> dict[str, int]:
    """The specification's sentence for each kind, written out apart from the module."""
    wanted = {
        "refused_rework": f.refused_awaiting_rework,
        "pending_suggestions": f.pending,
        "gaps_awaiting_discovery": f.open_gaps if f.suggestions_total == 0 else 0,
        "gaps_answered_in_vault": f.answered_in_vault,
        "arena_aborted": int(f.arena_stage == "aborted"),
        "baseline_unreachable": int(f.baseline_unreachable),
        "canary_alarm": int(f.canary_alarm is not None),
        "compile_ready": int(f.compile_ready),
        "runner_active": int(f.runner_alive),
        "instrument_changed": f.instrument_drift_parts,
        "unattended_commits": f.flagged_commits,
    }
    return {kind: count for kind, count in wanted.items() if count > 0}


def _generated_facts(generator: random.Random) -> AttentionFacts:
    def number() -> int:
        return generator.choice([0, 0, 1, 2, 5, 40])

    return AttentionFacts(
        refused_awaiting_rework=number(),
        pending=number(),
        suggestions_total=number(),
        open_gaps=number(),
        answered_in_vault=number(),
        arena_stage=generator.choice([None, "idle", "racing", "completed", "reverted", "aborted"]),
        baseline_unreachable=generator.random() < 0.5,
        canary_alarm=generator.choice([None, FIRED]),
        compile_ready=generator.random() < 0.5,
        runner_alive=generator.random() < 0.5,
        instrument_drift_parts=generator.choice([0, 0, 1, 2, 3]),
        flagged_commits=number(),
    )


def test_rows_over_generated_facts_are_the_specifications_in_order_without_a_repeat() -> None:
    generator = random.Random(20261214)

    for _ in range(500):
        generated = _generated_facts(generator)
        rows = signals_of(generated)

        assert {row.kind.value: row.count for row in rows} == _expected_counts(generated)
        assert [row.kind for row in rows] == sorted(
            (row.kind for row in rows), key=list(SignalKind).index
        )
        assert all(row.count >= 1 for row in rows)
        counts = attention_counts(rows)
        assert counts.blocked + counts.waiting + counts.running == len(rows)
        assert render_signals(rows) == json.loads(json.dumps(render_signals(rows)))


# ---------------------------------------------------------------------------
# What the module may reach: the standard library alone
# ---------------------------------------------------------------------------


def test_the_module_imports_nothing_of_knotica() -> None:
    tree = ast.parse(inspect.getsource(attention_signals))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert not {name for name in imported if name.split(".")[0] == "knotica"}
