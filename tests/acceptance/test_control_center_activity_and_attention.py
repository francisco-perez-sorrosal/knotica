"""Acceptance: last activity by kind of author, and what needs attention, in the overview.

``last_activity`` holds, for ``human``, ``agent``, ``gate`` and ``policy``, the committer
date in UTC of the newest commit reachable from the default branch whose trailer block
names that kind, and as ``unattributed`` the newest with no complete trailer block; for a
topic only the commits that touch its folder count (a merge against its first parent).
``signals`` holds one row per signal that holds of a topic, in the specification's order,
and a vault's ``attention`` counts its topics' rows by urgency. The attention view and the
command line's nudge read what needs attention by the same rule.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from drivers import attention_states as states
from drivers.attention_states import ORDER, expected_signals
from drivers.canary_sets import everything_text, terms_found
from drivers.canary_world import FALLEN, armed_world, canary_world, grade_canary, look
from drivers.canary_acts import canary_report, reading_of
from drivers.control_center import answer_text, entry, overview, topic_row, topic_rows, wiki_status
from drivers.entry_points import TOPIC, _data, run_cli
from drivers.scripted_models import ScriptedModels
from drivers.vault_states import (
    add_topic,
    checked_out_branch,
    commit_dated,
    history_made_unreadable,
    merge_dated,
    redate_head,
    trailer_block,
)
from support.vault import run_git

KINDS = ("human", "agent", "gate", "policy")


def moment(text: str | None) -> datetime | None:
    """A time the answer holds, read as UTC to the second; it must say UTC and hold no fraction."""
    if text is None:
        return None
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() is not None and parsed.utcoffset().total_seconds() == 0, text
    assert parsed.microsecond == 0, text
    return parsed


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


# ---------------------------------------------------------------------------
# Last activity
# ---------------------------------------------------------------------------


@pytest.fixture
def attributed_history(vault_config: Path, template_vault: Path) -> Path:
    """Commits by each kind, in other time zones, one with a wrong clock, two unattributed.

    On the topic: human 2026-03-01T23:30:00+05:00, agent twice (the later commit carries the
    earlier date), an incomplete block and none at all. Off the topic: gate and policy.
    A branch whose agent commit touched the topic is merged by the gate. The seeded first
    commit, which carries no attribution, is dated before them all.
    """
    vault = template_vault
    redate_head(vault, "2026-02-01T00:00:00+00:00")
    on_topic = f"{TOPIC}/notes-by-hand.md"
    commit_dated(vault, "2026-03-01T23:30:00+05:00", trailer_block("human"), touching=on_topic)
    commit_dated(vault, "2026-03-05T08:00:00-08:00", trailer_block("agent"), touching=on_topic)
    commit_dated(vault, "2026-03-04T08:00:00+00:00", trailer_block("agent"), touching=on_topic)
    commit_dated(
        vault,
        "2026-03-06T12:00:00+02:00",
        trailer_block("human", complete=False),
        touching=on_topic,
    )
    commit_dated(vault, "2026-03-03T00:00:00+00:00", (), touching="elsewhere.md")
    commit_dated(
        vault, "2026-03-07T09:15:30+00:00", trailer_block("policy"), touching="elsewhere.md"
    )
    default = checked_out_branch(vault)
    run_git(vault, "checkout", "-q", "-b", "candidate")
    commit_dated(
        vault, "2026-03-02T10:00:00+00:00", trailer_block("agent"), touching=f"{TOPIC}/merged.md"
    )
    run_git(vault, "checkout", "-q", default)
    merge_dated(vault, "candidate", "2026-03-08T01:02:03+09:00", trailer_block("gate"))
    return vault


def test_a_vaults_activity_holds_each_kinds_newest_committer_date_in_utc(
    attributed_history: Path,
) -> None:
    activity = entry("main")["last_activity"]

    assert {kind: moment(activity[kind]) for kind in (*KINDS, "unattributed")} == {
        "human": at("2026-03-01T23:30:00+05:00"),
        "agent": at("2026-03-05T08:00:00-08:00"),
        "gate": at("2026-03-08T01:02:03+09:00"),
        "policy": at("2026-03-07T09:15:30+00:00"),
        "unattributed": at("2026-03-06T12:00:00+02:00"),
    }


def test_a_topics_activity_counts_only_the_commits_that_touch_its_folder(
    attributed_history: Path,
) -> None:
    activity = topic_row("main", TOPIC)["last_activity"]

    assert {kind: moment(activity[kind]) for kind in (*KINDS, "unattributed")} == {
        "human": at("2026-03-01T23:30:00+05:00"),
        "agent": at("2026-03-05T08:00:00-08:00"),
        "gate": at("2026-03-08T01:02:03+09:00"),
        "policy": None,
        "unattributed": at("2026-03-06T12:00:00+02:00"),
    }


def test_activity_that_was_read_says_read(attributed_history: Path) -> None:
    assert entry("main")["last_activity"]["status"] == "read"


def test_a_branch_never_merged_is_not_activity(vault_config: Path, template_vault: Path) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "never-merged")
    commit_dated(
        template_vault,
        "2027-01-01T00:00:00+00:00",
        trailer_block("agent"),
        touching=f"{TOPIC}/x.md",
    )
    run_git(template_vault, "checkout", "-q", "-")

    assert topic_row("main", TOPIC)["last_activity"]["agent"] is None


def test_a_vault_whose_history_cannot_be_read_is_read_with_its_activity_unavailable(
    vault_config: Path, template_vault: Path
) -> None:
    history_made_unreadable(template_vault)

    vault = entry("main")
    assert (vault["status"], vault["last_activity"]) == ("read", {"status": "unavailable"})
    assert [row["name"] for row in vault["topics"]] == [TOPIC]


# ---------------------------------------------------------------------------
# What needs attention: each signal on a topic built for it
# ---------------------------------------------------------------------------

BUILT = [
    pytest.param(
        lambda v: states.suggestions(v, TOPIC, refused=2), "refused_rework", 2, id="refused"
    ),
    pytest.param(
        lambda v: states.suggestions(v, TOPIC, pending=3), "pending_suggestions", 3, id="pending"
    ),
    pytest.param(
        lambda v: states.open_gaps(v, TOPIC, 4), "gaps_awaiting_discovery", 4, id="undiscovered"
    ),
    pytest.param(lambda v: states.arena_stage(v, TOPIC, "aborted"), "arena_aborted", 1, id="arena"),
    pytest.param(
        lambda v: states.baseline_out_of_reach(v, TOPIC), "baseline_unreachable", 1, id="gate"
    ),
    pytest.param(lambda v: states.compile_ready(v, TOPIC), "compile_ready", 1, id="compile-ready"),
    pytest.param(lambda v: states.runner_alive(v, TOPIC), "runner_active", 1, id="runner"),
]


def _rows_of(kind: str) -> list[dict[str, Any]]:
    return [row for row in topic_row("main", TOPIC)["signals"] if row["kind"] == kind]


@pytest.mark.parametrize(("make", "kind", "count"), BUILT)
def test_each_signal_arises_on_the_topic_built_for_it_with_its_urgency_lane_and_count(
    make: Any, kind: str, count: int, vault_config: Path, template_vault: Path
) -> None:
    make(template_vault)

    assert _rows_of(kind) == [
        {"kind": kind, "urgency": states.URGENCY[kind], "lane": states.LANE[kind], "count": count}
    ]


def test_open_gaps_the_vault_already_answers_raise_their_own_row(
    vault_config: Path, template_vault: Path
) -> None:
    states.open_gaps(template_vault, TOPIC, 3, answered=2)

    assert _rows_of("gaps_answered_in_vault")[0]["count"] == 2


def test_open_gaps_beside_one_old_suggestion_raise_no_row_of_gaps_awaiting_discovery(
    vault_config: Path, template_vault: Path
) -> None:
    states.open_gaps(template_vault, TOPIC, 3)
    states.suggestions(template_vault, TOPIC, old=1)

    assert _rows_of("gaps_awaiting_discovery") == []


@pytest.mark.parametrize("stage", ["idle", "racing", "promoting", "completed", "reverted"])
def test_an_arena_stage_other_than_aborted_raises_no_row(
    stage: str, vault_config: Path, template_vault: Path
) -> None:
    states.arena_stage(template_vault, TOPIC, stage)

    assert topic_row("main", TOPIC)["signals"] == []


@pytest.fixture
def several_signals(vault_config: Path, template_vault: Path) -> Path:
    states.runner_alive(template_vault, TOPIC)
    states.compile_ready(template_vault, TOPIC)
    states.suggestions(template_vault, TOPIC, pending=2, refused=1)
    states.arena_stage(template_vault, TOPIC, "aborted")
    add_topic(template_vault, "second-topic")
    states.open_gaps(template_vault, "second-topic", 2, answered=1)
    return template_vault


def test_a_topics_rows_come_in_the_specifications_order(several_signals: Path) -> None:
    kinds = [row["kind"] for row in topic_row("main", TOPIC)["signals"]]

    assert kinds == sorted(kinds, key=ORDER.index) and len(kinds) == 5


def test_a_vaults_attention_counts_its_topics_rows_by_urgency(several_signals: Path) -> None:
    rows = [row for topic in topic_rows("main").values() for row in topic.get("signals", [])]
    expected = {
        u: sum(1 for row in rows if row["urgency"] == u) for u in ("blocked", "waiting", "running")
    }

    assert entry("main")["attention"] == expected == {"blocked": 2, "waiting": 4, "running": 1}


def test_a_stale_lint_with_no_signal_gives_no_row_and_all_three_counts_at_zero(
    vault_config: Path, template_vault: Path
) -> None:
    assert (topic_row("main", TOPIC)["signals"], entry("main")["attention"]) == (
        [],
        {"blocked": 0, "waiting": 0, "running": 0},
    )


# ---------------------------------------------------------------------------
# The canary's alarm, as step 1.4 decides it, and nothing else of the canary
# ---------------------------------------------------------------------------


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


def test_a_fired_canary_alarm_gives_one_row_and_the_answer_holds_none_of_the_canary(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = armed_world(models, template_vault)
    grade_canary(models, world, FALLEN)
    assert reading_of(models, template_vault)["alarm"]["state"] == "fired"
    alarm_message = canary_report()["alarm"]["message"]

    answer = overview()
    text = answer_text(answer)
    assert _rows_of("canary_alarm") == [
        {"kind": "canary_alarm", "urgency": "waiting", "lane": "improve", "count": 1}
    ]
    assert terms_found(everything_text(text), world.canary.questions) == []
    assert alarm_message not in text and '"canary"' not in text


def test_an_unarmed_canary_gives_no_row(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    canary_world(models, template_vault)
    assert canary_report()["alarm"]["state"] == "unarmed"

    assert _rows_of("canary_alarm") == []


def test_a_quiet_canary_gives_no_row(
    models: ScriptedModels, vault_config: Path, template_vault: Path
) -> None:
    world = armed_world(models, template_vault)
    look(models, world, template_vault, 0.7)
    assert canary_report()["alarm"]["state"] == "quiet"

    assert _rows_of("canary_alarm") == []


def test_a_topic_with_no_canary_gives_no_canary_row(
    vault_config: Path, template_vault: Path
) -> None:
    assert _rows_of("canary_alarm") == []


# ---------------------------------------------------------------------------
# One reading on every surface
# ---------------------------------------------------------------------------


def attention_answer(vault: str = "main") -> dict[str, Any]:
    result = wiki_status("attention", vault=vault)
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


BASE_ROW_FIELDS = {
    "topic",
    "suggestions",
    "gaps",
    "compile_ready",
    "runner",
    "arena",
    "gate",
    "canary_alarm",
}


def test_the_attention_view_answers_each_topics_signals_as_the_overview_does(
    several_signals: Path,
) -> None:
    from_view = {row["topic"]: row["signals"] for row in attention_answer()["topics"]}

    assert from_view == {name: row["signals"] for name, row in topic_rows("main").items()}


def test_the_attention_views_signals_follow_the_rule_from_its_own_fields(
    several_signals: Path,
) -> None:
    rows = attention_answer()["topics"]

    assert [row["signals"] for row in rows] == [expected_signals(row) for row in rows]


def test_the_attention_view_keeps_every_field_it_answers_at_the_base(several_signals: Path) -> None:
    rows = attention_answer()["topics"]

    assert [set(row) - {"signals"} for row in rows] == [BASE_ROW_FIELDS] * len(rows)


NUDGE_CLAUSES = {
    "refused_rework": r"(\d+) refused-awaiting-rework",
    "arena_aborted": r"(\d+) arena race\(s\) aborted",
    "pending_suggestions": r"(\d+) pending suggestion\(s\)",
    "gaps_answered_in_vault": r"(\d+) open gap\(s\) the vault already answers",
    "compile_ready": r"(\d+) topic\(s\) compile-ready",
    "runner_active": r"(\d+) runner\(s\) running",
}


def test_the_nudge_counts_exactly_the_overviews_signals_in_its_own_words(
    several_signals: Path,
) -> None:
    printed = run_cli("status", "--nudge").stdout
    rows = [row for topic in topic_rows("main").values() for row in topic["signals"]]
    from_overview = {k: sum(r["count"] for r in rows if r["kind"] == k) for k in NUDGE_CLAUSES}

    found = {k: re.search(pattern, printed) for k, pattern in NUDGE_CLAUSES.items()}
    assert {k: int(m.group(1)) if m else 0 for k, m in found.items()} == from_overview, printed
