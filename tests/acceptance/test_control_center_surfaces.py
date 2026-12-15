"""Acceptance: the overview over the real stdio transport and on the command line, its class
and census, what a call never does, making a vault the default, the prompt a handoff
follows, and the falsifier's record.

Over MCP the read is ``vault`` with ``action`` ``overview``; refused ``NOT_CONFIGURED`` with
no configuration, one that is not valid TOML, or one that names no vault. On the command
line it is ``knotica overview``, whose ``--json`` prints exactly the MCP answer, whose table
prints a line per vault and per topic (with, under a topic that has signals, a ``needs``
line naming their kinds) and fits 80 columns, and whose exit statuses are 0 and 3. Both
units are class ``read``. A call writes nothing anywhere, moves no default and calls no
model. ``knotica prompt`` renders the named vault's prompt, or the default vault's.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest

from drivers.attention_states import (
    ORDER,
    arena_stage,
    compile_ready,
    open_gaps,
    require_signal_kinds,
    runner_alive,
    suggestions,
)
from drivers.census import census_entries
from drivers.control_center import (
    Configured,
    eighty_columns,
    entry,
    error_code,
    everything_under,
    footprint,
    isolated_child_environment,
    kinds_named,
    knotica_from_cli,
    needs_lines,
    overview,
    overview_from_cli,
    overview_help,
    overview_over_mcp,
    overview_request,
    over_stdio,
    stdio_answer,
    stdio_error,
    stdio_error_code,
    topic_line_at,
    topic_row,
    vault_call,
    wiki_status,
    write_config,
)
from drivers.entry_points import TOPIC, Declaration, _data
from drivers.evaluations import command_text
from drivers.access_calls import vault_lock_held
from drivers.scripted_models import ScriptedModels, models_replaced
from drivers.vault_states import (
    NOT_SEARCHABLE,
    BandSpec,
    History,
    Record,
    add_topic,
    commit_all,
    new_vault,
    non_utf8_topic,
    permissions,
    write_history,
)
from support.dispatch import build_full_server, list_tool_names

ROADMAP = Path(__file__).resolve().parents[2] / "ROADMAP.md"
#: The six characters a lone surrogate is written out as.
ESCAPED_BYTE = "\\udcff"


@pytest.fixture
def two_vaults_one_hole(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> dict[str, Path]:
    """``main`` (default, an in-use band and two records), ``other``, and ``gone`` (missing)."""
    write_history(
        template_vault,
        TOPIC,
        History(records=[Record(1, 0.5), Record(2, 0.9)], band=BandSpec(state="in_use")),
    )
    commit_all(template_vault, "two evaluations and a band")
    suggestions(template_vault, TOPIC, pending=2)
    other = new_vault(vault_seed, tmp_path, "other")
    add_topic(other, "other-topic")
    vaults = {"main": template_vault, "other": other}
    write_config(
        vault_config,
        [
            Configured("main", template_vault),
            Configured("other", other),
            Configured("gone", tmp_path / "gone"),
        ],
        default="main",
    )
    return vaults


# ---------------------------------------------------------------------------
# Over MCP's real stdio transport
# ---------------------------------------------------------------------------


def test_over_stdio_the_overview_answers_every_vault_as_the_in_process_call_does(
    two_vaults_one_hole: dict[str, Path], tmp_path: Path
) -> None:
    workdir = tmp_path / "stdio"
    workdir.mkdir()
    (reply,) = over_stdio([overview_request()], workdir)

    assert stdio_answer(reply) == overview()


def test_over_stdio_a_vault_that_cannot_be_read_is_answered_as_a_hole(
    two_vaults_one_hole: dict[str, Path], tmp_path: Path
) -> None:
    workdir = tmp_path / "stdio"
    workdir.mkdir()
    (reply,) = over_stdio([overview_request()], workdir)

    holes = [e for e in stdio_answer(reply)["vaults"] if e["name"] == "gone"]
    assert holes == [
        {
            "name": "gone",
            "default": False,
            "managed": "standalone",
            "status": "unavailable",
            "reason": "missing",
        }
    ]


@pytest.mark.parametrize(
    "config_text",
    [
        pytest.param(None, id="no-configuration-file"),
        pytest.param("schema_version = 1\ndefault_vault = [unclosed\n", id="not-valid-toml"),
        pytest.param('schema_version = 1\ndefault_vault = "main"\n', id="names-no-vault"),
    ],
)
def test_over_stdio_with_no_vault_configured_the_call_is_refused_not_configured_and_the_session_stays_open(
    config_text: str | None, unconfigured_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config" / "config.toml"
    config.parent.mkdir()
    if config_text is not None:
        config.write_text(config_text, encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    workdir = tmp_path / "stdio"
    workdir.mkdir()

    refused, later = over_stdio([overview_request(), overview_request()], workdir)

    assert (stdio_error_code(refused), stdio_error_code(later)) == (
        "NOT_CONFIGURED",
        "NOT_CONFIGURED",
    )


@pytest.mark.parametrize(
    ("config_text", "cause"),
    [
        pytest.param(None, "no_file", id="no-configuration-file"),
        pytest.param(
            "schema_version = 1\ndefault_vault = [unclosed\n", "invalid_file", id="not-valid-toml"
        ),
        pytest.param(
            'schema_version = 1\ndefault_vault = "main"\n', "no_vault", id="names-no-vault"
        ),
    ],
)
def test_over_stdio_the_refusal_names_which_cause_it_has(
    config_text: str | None,
    cause: str,
    unconfigured_env: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = tmp_path / "config" / "config.toml"
    config.parent.mkdir()
    if config_text is not None:
        config.write_text(config_text, encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    workdir = tmp_path / "stdio"
    workdir.mkdir()

    (refused,) = over_stdio([overview_request()], workdir)

    assert stdio_error(refused).get("cause") == cause, stdio_error(refused)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_over_stdio_a_configuration_file_that_may_not_be_read_is_refused_as_unreadable(
    unconfigured_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config" / "config.toml"
    config.parent.mkdir()
    config.write_text('schema_version = 1\ndefault_vault = "main"\n', encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    workdir = tmp_path / "stdio"
    workdir.mkdir()

    config.chmod(0)
    try:
        (refused,) = over_stdio([overview_request()], workdir)
    finally:
        config.chmod(0o600)

    error = stdio_error(refused)
    assert (error.get("code"), error.get("cause")) == ("NOT_CONFIGURED", "unreadable_file"), error


def test_over_stdio_a_topic_name_that_is_not_utf8_is_answered_as_its_escape_and_the_session_stays_open(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    non_utf8_topic(template_vault)
    workdir = tmp_path / "stdio"
    workdir.mkdir()

    first, later = over_stdio([overview_request(), overview_request()], workdir)

    names = [row["name"] for row in stdio_answer(first)["vaults"][0]["topics"]]
    assert any(ESCAPED_BYTE in name.lower() for name in names), names
    assert stdio_answer(later)["vaults"][0]["name"] == "main"


def test_in_process_with_no_configuration_the_call_is_refused_not_configured(
    unconfigured_env: Path,
) -> None:
    assert error_code(overview_over_mcp()) == "NOT_CONFIGURED"


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def test_json_prints_exactly_the_object_the_mcp_call_answers_and_nothing_else(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    printed = overview_from_cli("--json")

    assert printed.exit_code == 0, command_text(printed)
    assert json.loads(printed.stdout) == overview()


def line_holding(text: str, *tokens: str) -> str | None:
    return next((line for line in text.splitlines() if all(t in line for t in tokens)), None)


@pytest.mark.parametrize(
    "tokens",
    [
        pytest.param(
            ("main", "default", "standalone", "1"), id="a-read-vault-default-with-its-counts"
        ),
        pytest.param(("gone", "standalone", "unavailable", "missing"), id="a-hole-with-its-reason"),
        pytest.param((TOPIC, "0.9000", "±", "0.0156", "rising"), id="a-topic-score-band-and-trend"),
        pytest.param(
            ("other-topic", "unknown", "no_record"), id="an-unknown-trend-with-its-reason"
        ),
    ],
)
def test_the_table_prints_the_lines_the_specification_lists(
    tokens: tuple[str, ...], two_vaults_one_hole: dict[str, Path]
) -> None:
    table = overview_from_cli()

    assert line_holding(table.stdout, *tokens) is not None, command_text(table)


def test_the_table_prints_no_plus_minus_for_a_topic_whose_band_is_not_in_use(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    line = line_holding(overview_from_cli().stdout, "other-topic")

    assert line is not None and "±" not in line, line


BUSY = "busy-topic"
#: The kinds the busy topic holds, in the specification's order: more than one line of
#: 80 columns can name.
BUSY_KINDS = [
    "refused_rework",
    "pending_suggestions",
    "gaps_answered_in_vault",
    "arena_aborted",
    "compile_ready",
    "runner_active",
]


@pytest.fixture
def a_busy_topic(two_vaults_one_hole: dict[str, Path]) -> dict[str, Path]:
    """``busy-topic`` of ``main`` holds the six kinds of ``BUSY_KINDS``."""
    main = two_vaults_one_hole["main"]
    add_topic(main, BUSY)
    suggestions(main, BUSY, pending=2, refused=1)
    open_gaps(main, BUSY, 2, answered=1)
    arena_stage(main, BUSY, "aborted")
    compile_ready(main, BUSY)
    runner_alive(main, BUSY)
    require_signal_kinds("main", BUSY, BUSY_KINDS)
    return two_vaults_one_hole


def eighty_column_table() -> str:
    run = overview_from_cli(environment=eighty_columns())
    assert run.exit_code == 0, command_text(run)
    return run.stdout


def test_under_a_topic_with_signals_a_needs_line_names_its_kinds_in_the_answers_order(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    block = needs_lines(eighty_column_table(), TOPIC)

    in_answer = [signal["kind"] for signal in topic_row("main", TOPIC)["signals"]]
    assert (kinds_named(block), in_answer) == (["pending_suggestions"], ["pending_suggestions"])


def test_a_topics_own_line_names_none_of_its_signal_kinds(a_busy_topic: dict[str, Path]) -> None:
    lines = eighty_column_table().splitlines()

    line = lines[topic_line_at(lines, BUSY)]
    assert [kind for kind in ORDER if kind in line] == [], line


def test_a_topic_with_no_signal_has_no_needs_line_under_it(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    assert needs_lines(eighty_column_table(), "other-topic") == []


def test_kinds_that_do_not_fit_continue_at_the_same_indent_between_two_kinds_never_inside_one(
    a_busy_topic: dict[str, Path],
) -> None:
    block = needs_lines(eighty_column_table(), BUSY)

    assert (len(block) > 1, kinds_named(block)) == (True, BUSY_KINDS), block


def test_no_line_of_the_table_passes_80_columns(a_busy_topic: dict[str, Path]) -> None:
    table = eighty_column_table()

    assert [line for line in table.splitlines() if len(line) > 80] == [], table


@pytest.mark.parametrize("output", [(), ("--json",)], ids=["table", "json"])
def test_an_answer_holding_holes_exits_0(
    output: tuple[str, ...], two_vaults_one_hole: dict[str, Path]
) -> None:
    assert overview_from_cli(*output).exit_code == 0


@pytest.mark.parametrize("output", [(), ("--json",)], ids=["table", "json"])
def test_with_no_vault_configured_the_command_exits_3_with_its_message_on_standard_error(
    output: tuple[str, ...], unconfigured_env: Path
) -> None:
    run = overview_from_cli(*output)

    assert (run.exit_code, run.stdout, bool(run.stderr.strip())) == (3, "", True), command_text(run)


def test_the_help_lists_the_json_flag_with_its_default(isolated_home: Path) -> None:
    exit_code, found = overview_help()

    texts = {item.flag: item.text for item in found}
    assert exit_code == 0 and "default" in texts.get("--json", "").lower(), texts


# ---------------------------------------------------------------------------
# Class, census and the published surface
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "cls"), [("vault.overview", "read"), ("cli: overview", "read"), ("vault.use", "admin")]
)
def test_the_census_lists_each_unit_with_its_class(unit: str, cls: str) -> None:
    assert dict(census_entries()).get(unit) == cls


def test_the_census_grows_by_exactly_two_read_units_from_the_base() -> None:
    classes = Counter(cls for _, cls in census_entries())

    assert (sum(classes.values()), dict(classes)) == (
        124,
        {"admin": 8, "instrument": 16, "operate": 16, "read": 52, "write": 32},
    )


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_every_principal_kind_is_granted_the_overview_over_mcp(
    kind: str, two_vaults_one_hole: dict[str, Path]
) -> None:
    result = overview_over_mcp(Declaration(kind, f"{kind}-1"))

    assert not result.is_error, result.payload


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_every_principal_kind_is_granted_the_overview_command(
    kind: str, two_vaults_one_hole: dict[str, Path]
) -> None:
    run = overview_from_cli("--json", declaration=Declaration(kind, f"{kind}-1"))

    assert run.exit_code == 0, command_text(run)


def test_the_published_tools_stay_21(isolated_home: Path) -> None:
    assert len(list_tool_names(build_full_server())) == 21


def test_the_command_set_holds_13_names_overview_among_them() -> None:
    from knotica.cli import COMMAND_NAMES

    assert (len(COMMAND_NAMES), "overview" in COMMAND_NAMES) == (13, True)


# ---------------------------------------------------------------------------
# What a call never does
# ---------------------------------------------------------------------------


def test_an_in_process_call_changes_no_vault_and_not_the_configuration(
    two_vaults_one_hole: dict[str, Path], vault_config: Path
) -> None:
    runner_alive(two_vaults_one_hole["main"], TOPIC)
    before = ({n: footprint(p) for n, p in two_vaults_one_hole.items()}, vault_config.read_bytes())

    overview()

    assert (
        {n: footprint(p) for n, p in two_vaults_one_hole.items()},
        vault_config.read_bytes(),
    ) == before


@pytest.fixture
def an_empty_home_and_temp(
    tmp_path: Path, vault_config: Path
) -> tuple[Path, Path, Path, dict[str, str]]:
    """A child's home, temporary folder and working folder, the first two left empty."""
    home, temp, workdir = tmp_path / "empty-home", tmp_path / "empty-temp", tmp_path / "work"
    for folder in (home, temp, workdir):
        folder.mkdir()
    return home, temp, workdir, isolated_child_environment(vault_config, home, temp)


def _state(vaults: dict[str, Path], config: Path) -> tuple[dict, bytes]:
    return {name: footprint(path) for name, path in vaults.items()}, config.read_bytes()


def test_a_call_over_stdio_writes_nothing_under_its_home_or_temporary_folder_and_changes_nothing(
    two_vaults_one_hole: dict[str, Path], vault_config: Path, an_empty_home_and_temp: tuple
) -> None:
    home, temp, workdir, env = an_empty_home_and_temp
    before = _state(two_vaults_one_hole, vault_config)

    stdio_answer(over_stdio([overview_request()], workdir, env)[0])

    after = _state(two_vaults_one_hole, vault_config)
    assert (everything_under(home), everything_under(temp), after) == ([], [], before)


def test_the_command_writes_nothing_under_its_home_or_temporary_folder_and_changes_nothing(
    two_vaults_one_hole: dict[str, Path], vault_config: Path, an_empty_home_and_temp: tuple
) -> None:
    home, temp, _, env = an_empty_home_and_temp
    before = _state(two_vaults_one_hole, vault_config)

    run = overview_from_cli("--json", environment=env)

    after = _state(two_vaults_one_hole, vault_config)
    assert run.exit_code == 0, command_text(run)
    assert (everything_under(home), everything_under(temp), after) == ([], [], before)


def test_a_call_answers_while_another_holds_a_vaults_lock(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    with vault_lock_held(two_vaults_one_hole["main"]):
        result = overview_over_mcp()

    assert not result.is_error, result.payload


def test_a_call_passes_when_every_model_client_fails_on_use(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    models = ScriptedModels({})
    with models_replaced(models):
        result = overview_over_mcp()

    assert (result.is_error, models.total_requests()) == (False, 0), result.payload


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("vault", {"action": "overview"}),
        ("vault", {"action": "list"}),
        ("vault", {"action": "status"}),
        ("wiki_status", {"view": "summary"}),
        ("wiki_status", {"view": "attention"}),
    ],
)
def test_no_read_changes_the_configured_default(
    tool: str, arguments: dict, two_vaults_one_hole: dict[str, Path], vault_config: Path
) -> None:
    from drivers.entry_points import McpClient

    before = vault_config.read_bytes()
    McpClient().call(tool, arguments)

    assert vault_config.read_bytes() == before


# ---------------------------------------------------------------------------
# The human-touch metric is one act down, never in the overview
# ---------------------------------------------------------------------------


def test_the_overview_carries_no_human_touch_metric_while_the_vaults_status_does(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    summary = wiki_status("summary", vault="main")

    assert '"human_touch"' not in json.dumps(overview())
    assert "human_touch" in _data(summary.payload)


# ---------------------------------------------------------------------------
# Making a vault the default, as far as a tool shows it
# ---------------------------------------------------------------------------


def test_use_makes_the_vault_the_default_and_the_next_overview_marks_it(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    listed_before = _data(vault_call("list").payload)["vaults"]

    used = vault_call("use", name="other")

    assert (used.is_error, _data(used.payload)["ready"]) == (False, True)
    assert [e["name"] for e in overview()["vaults"] if e["default"]] == ["other"]
    assert _data(vault_call("list").payload)["vaults"] == listed_before


def test_use_on_a_vault_that_stopped_being_ready_still_makes_it_the_default_and_says_not_ready(
    two_vaults_one_hole: dict[str, Path],
) -> None:
    with permissions(two_vaults_one_hole["other"], NOT_SEARCHABLE):
        used = vault_call("use", name="other")
        marked = entry("other")

    assert (_data(used.payload)["ready"], marked["default"], marked["status"]) == (
        False,
        True,
        "unavailable",
    )


def test_use_on_a_vault_the_configuration_does_not_hold_is_refused_and_moves_nothing(
    two_vaults_one_hole: dict[str, Path], vault_config: Path
) -> None:
    before = vault_config.read_bytes()

    assert (error_code(vault_call("use", name="nowhere")), vault_config.read_bytes()) == (
        "INVALID_ARGUMENT",
        before,
    )


# ---------------------------------------------------------------------------
# The prompt a handoff follows is the named vault's
# ---------------------------------------------------------------------------

PROMPT_MARK = "This ingest prompt belongs to the vault named {}."


@pytest.fixture
def two_vaults_whose_prompts_differ(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> dict[str, Path]:
    """``main`` (the default) and ``other``, each ingest prompt ending in its own mark."""
    vaults = {"main": template_vault, "other": new_vault(vault_seed, tmp_path, "other")}
    for name, vault in vaults.items():
        prompt = vault / ".knotica" / "prompts" / "ingest.md"
        body = prompt.read_text(encoding="utf-8")
        prompt.write_text(f"{body.rstrip()}\n\n{PROMPT_MARK.format(name)}\n", encoding="utf-8")
        commit_all(vault, "mark the ingest prompt with the vault's name")
    write_config(vault_config, [Configured(n, p) for n, p in vaults.items()], default="main")
    return vaults


def marks_in(text: str) -> list[str]:
    return [name for name in ("main", "other") if PROMPT_MARK.format(name) in text]


def test_the_prompt_command_given_a_vault_renders_that_vaults_prompt(
    two_vaults_whose_prompts_differ: dict[str, Path],
) -> None:
    run = knotica_from_cli("prompt", "ingest", "--vault", "other")

    assert (run.exit_code, marks_in(run.stdout)) == (0, ["other"]), command_text(run)


def test_the_prompt_command_given_no_vault_renders_the_default_vaults_prompt(
    two_vaults_whose_prompts_differ: dict[str, Path],
) -> None:
    run = knotica_from_cli("prompt", "ingest")

    assert (run.exit_code, marks_in(run.stdout)) == (0, ["main"]), command_text(run)


def test_the_prompt_command_refuses_an_unknown_vault_as_another_command_does_printing_nothing(
    two_vaults_whose_prompts_differ: dict[str, Path],
) -> None:
    elsewhere = knotica_from_cli("improve", "diagnose", "--topic", TOPIC, "--vault", "nowhere")
    assert elsewhere.exit_code not in (0, 2), command_text(elsewhere)

    run = knotica_from_cli("prompt", "ingest", "--vault", "nowhere")

    assert (run.exit_code, run.stdout, "nowhere" in run.stderr) == (
        elsewhere.exit_code,
        "",
        True,
    ), command_text(run)


# ---------------------------------------------------------------------------
# The falsifier's questions are on record
# ---------------------------------------------------------------------------

QUESTIONS = (
    "Since the overview landed, did you open vaults in turn to learn their state?",
    "What was missing?",
)


def _step_block() -> str:
    text = ROADMAP.read_text(encoding="utf-8")
    start = text.index("#### 1.6 ")
    end = text.index("\n#", start + 1)
    return re.sub(r"\s+", " ", text[start:end])


@pytest.mark.parametrize("question", QUESTIONS)
def test_the_roadmaps_block_of_the_step_holds_each_falsifier_question_verbatim(
    question: str,
) -> None:
    assert f'"{question}"' in _step_block()
