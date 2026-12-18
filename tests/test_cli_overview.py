"""``knotica overview`` -- the table is a pure function of the answer and a clock.

The command prints the one answer the ``vault`` tool gives (``--json`` exactly), or a table
read off that same answer. The table is tested here as lines over hand-built answers, read by
the words and the columns the specification names, never by exact spacing between cells; the
command is run in process over a real configuration for the two contracts that need one: what
``--json`` prints, and what an unconfigured host sees.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_overview_read import write_config

from knotica.cli import COMMAND_NAMES, main
from knotica.cli.common import EXIT_NOT_CONFIGURED, EXIT_SUCCESS, UNCONFIGURED_MESSAGE
from knotica.cli.overview import table_lines
from knotica.core.overview import render_overview
from knotica.core.overview_read import read_overview

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
MAX_COLUMNS = 80
NO_ACTIVITY: dict[str, Any] = {"status": "read"}
UNKNOWN_TREND = {"direction": "unknown", "reason": "no_record"}


def activity(**moments: datetime | None) -> dict[str, Any]:
    return {
        "status": "read",
        **{
            kind: None if m is None else m.strftime("%Y-%m-%dT%H:%M:%SZ")
            for kind, m in moments.items()
        },
    }


def vault(name: str, topics: Sequence[Mapping[str, Any]] = (), **fields: Any) -> dict[str, Any]:
    return {
        "name": name,
        "default": False,
        "managed": "standalone",
        "status": "read",
        "last_activity": NO_ACTIVITY,
        "attention": {"blocked": 0, "waiting": 0, "running": 0},
        "topics": list(topics),
        **fields,
    }


def topic(name: str, *, kinds: Sequence[str] = (), **fields: Any) -> dict[str, Any]:
    return {
        "name": name,
        "status": "read",
        "score": None,
        "band": {"state": "none"},
        "trend": UNKNOWN_TREND,
        "last_activity": NO_ACTIVITY,
        "signals": [
            {"kind": kind, "urgency": "waiting", "lane": "tend", "count": 1} for kind in kinds
        ],
        "goals": {"state": "absent"},
        **fields,
    }


def score(scalar: float) -> dict[str, Any]:
    return {"scalar": scalar, "generation": 3, "timestamp": "t", "harness_version": "h"}


def table(*vaults: Mapping[str, Any]) -> list[str]:
    return table_lines({"vaults": list(vaults)}, NOW)


def line_with(lines: Sequence[str], word: str) -> str:
    found = [line for line in lines if word in line.split()]
    assert len(found) == 1, (word, lines)
    return found[0]


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def test_the_title_counts_the_vaults_and_the_header_names_the_three_counts_and_the_activity() -> (
    None
):
    lines = table(vault("a"), vault("b"))

    assert lines[0].split() == ["knotica", "overview", "2", "vaults"]
    assert lines[1].split() == ["blocked", "waiting", "running", "person/agent"]


def test_the_title_says_vault_for_one() -> None:
    assert table(vault("a"))[0].split() == ["knotica", "overview", "1", "vault"]


def test_a_vault_line_holds_its_name_default_managed_and_the_three_counts_in_order() -> None:
    read = vault("main", default=True, attention={"blocked": 1, "waiting": 2, "running": 3})

    line = line_with(table(read), "main")

    assert line.split()[:6] == ["main", "default", "standalone", "1", "2", "3"]


def test_a_vault_that_is_not_the_default_names_no_default() -> None:
    assert "default" not in line_with(table(vault("main")), "main")


def test_a_vault_name_over_the_column_is_cut_with_an_ellipsis_and_keeps_its_cell_apart() -> None:
    long_name = "a-vault-with-a-very-long-name"

    line = table(vault(long_name, default=True))[2]

    assert long_name not in line and line.startswith("a-vault-with-a-v…")
    assert line.split()[1] == "default"


@pytest.mark.parametrize(
    ("elapsed", "text"),
    [
        (timedelta(seconds=30), "0m ago"),
        (timedelta(minutes=59), "59m ago"),
        (timedelta(hours=2, minutes=5), "2h ago"),
        (timedelta(hours=23), "23h ago"),
        (timedelta(days=3), "3d ago"),
        (timedelta(days=30), "30d ago"),
        (timedelta(days=31), "2026-11-14"),
        (timedelta(seconds=-90), "0m ago"),
    ],
    ids=["seconds", "minutes", "hours", "last-hour-of-a-day", "days", "thirty", "dated", "future"],
)
def test_the_last_activity_reads_as_an_age_and_past_thirty_days_as_a_date(
    elapsed: timedelta, text: str
) -> None:
    moment = NOW - elapsed

    line = table(vault("main", last_activity=activity(human=moment)))[2]

    assert line.endswith(f"person {text}")


def test_the_newest_of_a_person_and_an_agent_is_shown_with_who_made_it() -> None:
    both = activity(human=NOW - timedelta(days=3), agent=NOW - timedelta(hours=2), gate=NOW)

    line = table(vault("main", last_activity=both))[2]

    assert line.endswith("agent 2h ago")


def test_a_gate_or_unattributed_commit_alone_reads_none_yet() -> None:
    only_a_gate = activity(human=None, agent=None, gate=NOW, unattributed=NOW)

    assert table(vault("main", last_activity=only_a_gate))[2].endswith("none yet")


def test_a_vault_whose_history_could_not_be_read_reads_unreadable() -> None:
    line = table(vault("main", last_activity={"status": "unavailable"}))[2]

    assert line.endswith("unreadable")


def test_a_vault_that_is_a_hole_shows_unavailable_and_its_reason_and_no_counts() -> None:
    hole = {
        "name": "gone",
        "default": True,
        "managed": "standalone",
        "status": "unavailable",
        "reason": "missing",
    }

    lines = table(hole)

    assert lines[2].split() == ["gone", "default", "standalone", "unavailable", "(missing)"]


def test_a_topic_line_holds_the_score_to_four_decimals_and_the_spread_of_a_band_in_use() -> None:
    band = {"state": "in_use", "spread": 0.01562}
    scored = topic("memory-core", score=score(0.9), band=band, trend={"direction": "rising"})

    line = line_with(table(vault("main", [scored])), "memory-core")

    assert line.split() == ["memory-core", "0.9000", "±0.0156", "rising", "no", "goals"]


def test_a_topic_whose_band_is_not_in_use_prints_no_plus_minus() -> None:
    stale = {"state": "stale", "reason": "golden_changed", "spread": 0.02}
    scored = topic("old-band", score=score(0.5), band=stale)

    assert "±" not in line_with(table(vault("main", [scored])), "old-band")


def test_a_topic_with_no_score_prints_a_dash_and_an_unknown_trend_prints_its_reason() -> None:
    unscored = topic("fresh", trend={"direction": "unknown", "reason": "not_comparable"})

    line = line_with(table(vault("main", [unscored])), "fresh")

    assert line.split() == ["fresh", "-", "unknown", "(not_comparable)", "no", "goals"]


def test_a_topic_that_is_a_hole_shows_unavailable_and_its_reason() -> None:
    hole = {"name": "locked", "status": "unavailable", "reason": "unreadable"}

    line = line_with(table(vault("main", [hole])), "locked")

    assert line.split() == ["locked", "unavailable", "(unreadable)"]


def test_a_vault_with_no_topic_says_so_under_its_line() -> None:
    lines = table(vault("empty"))

    assert lines[3].strip() == "(no topics)"


def test_a_topic_with_signals_has_a_needs_line_under_its_own_indented_deeper_naming_the_kinds() -> (
    None
):
    busy = topic("busy", kinds=["pending_suggestions", "compile_ready"])

    lines = table(vault("main", [busy]))
    at = lines.index(line_with(lines, "busy"))

    assert lines[at + 1].split() == ["needs:", "pending_suggestions", "compile_ready"]
    assert indent(lines[at + 1]) > indent(lines[at])
    assert "pending_suggestions" not in lines[at]


def test_a_topic_with_no_signal_has_no_needs_line() -> None:
    assert not any("needs" in line for line in table(vault("main", [topic("quiet")])))


def test_kinds_that_do_not_fit_continue_at_the_needs_indent_between_two_kinds() -> None:
    kinds = [
        "refused_rework",
        "pending_suggestions",
        "gaps_answered_in_vault",
        "arena_aborted",
        "compile_ready",
        "runner_active",
    ]
    lines = table(vault("main", [topic("busy", kinds=kinds)]))

    block = lines[lines.index(line_with(lines, "busy")) + 1 :][:3]

    assert [word for line in block for word in line.split()] == ["needs:", *kinds]
    assert len(block[1].split()) > 0 and {indent(line) for line in block} == {indent(block[0])}


def test_no_line_passes_80_columns_with_the_longest_cells() -> None:
    kinds = ["gaps_awaiting_discovery"] * 6
    long_topic = topic(
        "t" * 40,
        kinds=kinds,
        score=score(0.12345),
        band={"state": "in_use", "spread": 0.5},
        trend={"direction": "unknown", "reason": "not_comparable"},
    )
    dated = activity(agent=NOW - timedelta(days=400))
    lines = table(vault("v" * 40, [long_topic], default=True, last_activity=dated))

    assert [line for line in lines if len(line) > MAX_COLUMNS] == []


@pytest.mark.parametrize(
    ("goals", "words"),
    [
        ({"state": "counted", "passing": 0, "total": 6}, "goals 0 of 6 passing"),
        ({"state": "counted", "passing": 6, "total": 6}, "goals 6 of 6 passing"),
        ({"state": "absent"}, "no goals"),
        ({"state": "none_approved"}, "no approved goals"),
        ({"state": "unreadable", "reason": "malformed"}, "goals unreadable"),
        ({"state": "unreadable", "reason": "read_failed"}, "goals unreadable"),
        ({"state": "from_a_newer_build"}, "from a newer build"),
    ],
)
def test_a_topic_line_ends_with_its_goals_in_words_after_the_direction(
    goals: Mapping[str, Any], words: str
) -> None:
    lines = table(vault("main", [topic("notes", goals=goals, trend={"direction": "rising"})]))

    assert line_with(lines, "notes").split("rising", 1)[1].strip() == words


def test_a_topic_that_could_not_be_read_prints_no_goals_words() -> None:
    hole = {"name": "gone", "status": "unavailable", "reason": "unreadable"}

    assert "goals" not in line_with(table(vault("main", [hole])), "gone")


def test_goals_words_that_would_pass_the_80_columns_continue_on_their_own_line_at_the_needs_indent() -> (
    None
):
    long_topic = topic(
        "notes",
        score=score(0.12345),
        band={"state": "in_use", "spread": 0.5},
        trend={"direction": "unknown", "reason": "not_comparable"},
        goals={"state": "counted", "passing": 30, "total": 30},
    )

    lines = table(vault("main", [long_topic]))

    head = lines.index(line_with(lines, "notes"))
    assert "goals" not in lines[head]
    assert lines[head + 1].strip() == "goals 30 of 30 passing"
    assert indent(lines[head + 1]) == indent(lines[head]) + 18


def flight(
    open_claims: int = 0, awaiting_gate: int = 0, awaiting_rework: int = 0
) -> dict[str, Any]:
    return {
        "open_claims": open_claims,
        "awaiting_gate": awaiting_gate,
        "awaiting_rework": awaiting_rework,
    }


def test_a_topic_with_work_in_flight_has_one_line_under_its_own_naming_the_three_counts() -> None:
    busy = topic("busy", work_in_flight=flight(2, 1, 1))

    lines = table(vault("main", [busy]))
    at = lines.index(line_with(lines, "busy"))

    assert lines[at + 1].strip() == "in flight: 2 claimed, 1 at the gate, 1 refused"
    assert indent(lines[at + 1]) == indent(lines[at]) + 18


@pytest.mark.parametrize("counts", [flight(1), flight(0, 3), flight(0, 0, 4)])
def test_one_count_above_zero_is_enough_and_the_zeros_are_named(counts: Mapping[str, int]) -> None:
    line = line_with(table(vault("main", [topic("busy", work_in_flight=counts)])), "flight:")

    assert line.strip() == (
        f"in flight: {counts['open_claims']} claimed, "
        f"{counts['awaiting_gate']} at the gate, {counts['awaiting_rework']} refused"
    )


@pytest.mark.parametrize(
    "work_in_flight", [flight(), None, "absent"], ids=["three-zeros", "null", "absent"]
)
def test_a_topic_with_no_work_in_flight_or_none_known_prints_no_in_flight_line(
    work_in_flight: Mapping[str, int] | None,
) -> None:
    fields = {} if work_in_flight == "absent" else {"work_in_flight": work_in_flight}

    lines = table(vault("main", [topic("quiet", **fields)]))

    assert not any("in flight" in line for line in lines)


def test_the_in_flight_line_comes_before_the_needs_line_and_after_the_goals_continuation() -> None:
    long_topic = topic(
        "notes",
        kinds=["compile_ready"],
        score=score(0.12345),
        band={"state": "in_use", "spread": 0.5},
        trend={"direction": "unknown", "reason": "not_comparable"},
        goals={"state": "counted", "passing": 30, "total": 30},
        work_in_flight=flight(1, 0, 0),
    )

    lines = table(vault("main", [long_topic]))
    head = lines.index(line_with(lines, "notes"))

    assert [line.split()[0] for line in lines[head + 1 : head + 4]] == ["goals", "in", "needs:"]
    assert {indent(line) for line in lines[head + 1 : head + 4]} == {indent(lines[head]) + 18}


def test_the_in_flight_line_stays_within_80_columns_with_five_digit_counts() -> None:
    lines = table(vault("main", [topic("busy", work_in_flight=flight(12345, 23456, 34567))]))

    assert [line for line in lines if len(line) > MAX_COLUMNS] == []
    assert any("in flight" in line for line in lines)


def test_the_footer_says_a_score_belongs_to_its_topics_own_golden_set() -> None:
    assert any("never compare" in line for line in table(vault("main")))


# ---------------------------------------------------------------------------
# The command, in process, over a real configuration
# ---------------------------------------------------------------------------


def run_overview(capsys: pytest.CaptureFixture[str], *flags: str) -> tuple[int, str, str]:
    code = main(["overview", *flags])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def configured(tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = write_config(tmp_path, {"main": template_vault}, default="main")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    return config


def test_json_prints_the_one_rendered_answer_and_nothing_else(
    configured: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_overview(capsys, "--json")

    overview = read_overview(configured)
    assert (code, err) == (EXIT_SUCCESS, "")
    assert json.loads(out) == render_overview(overview)  # type: ignore[arg-type]
    assert out == json.dumps(json.loads(out), indent=2, ensure_ascii=False) + "\n"


def test_the_table_is_what_the_answer_prints_and_exits_0(
    configured: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_overview(capsys)

    assert (code, err) == (EXIT_SUCCESS, "")
    assert out.splitlines()[0].split() == ["knotica", "overview", "1", "vault"]
    assert "main" in out


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["table", "json"])
def test_with_no_configuration_file_the_command_exits_3_with_the_shared_message(
    flags: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_overview(capsys, *flags)

    assert (code, out, err.strip()) == (EXIT_NOT_CONFIGURED, "", UNCONFIGURED_MESSAGE)


def test_a_configuration_that_does_not_parse_exits_3_with_its_problem_then_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.toml"
    config.write_text("default_vault = ", encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))

    code, out, err = run_overview(capsys)

    assert (code, out) == (EXIT_NOT_CONFIGURED, "")
    message, fix = err.splitlines()[-2:]
    assert "not valid TOML" in message and fix.startswith("To fix: ")


def test_a_configuration_path_that_cannot_be_read_exits_3_with_its_problem_then_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.toml"
    config.mkdir()
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))

    code, out, err = run_overview(capsys)

    assert (code, out) == (EXIT_NOT_CONFIGURED, "")
    message, fix = err.splitlines()[-2:]
    assert "could not be read" in message and fix.startswith("To fix: ")


def test_a_configuration_naming_no_vault_exits_3_the_same_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KNOTICA_CONFIG", str(write_config(tmp_path, {}, default="")))

    code, out, err = run_overview(capsys)

    assert (code, out) == (EXIT_NOT_CONFIGURED, "")
    assert "names no vault" in err and "To fix: " in err


def test_the_command_is_registered_after_status() -> None:
    assert COMMAND_NAMES.index("overview") == COMMAND_NAMES.index("status") + 1


def test_the_help_names_the_json_flag_with_its_default(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["overview", "--help"])

    help_text = " ".join(capsys.readouterr().out.split())
    assert stop.value.code == 0
    assert "--json" in help_text and "(default: off, a table)" in help_text
