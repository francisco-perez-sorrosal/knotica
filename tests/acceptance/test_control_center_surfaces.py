"""Acceptance: the overview over the real stdio transport and on the command line, its class
and census, what a call never does, making a vault the default, and the falsifier's record.

Over MCP the read is ``vault`` with ``action`` ``overview``; refused ``NOT_CONFIGURED`` with
no configuration, one that is not valid TOML, or one that names no vault. On the command
line it is ``knotica overview``, whose ``--json`` prints exactly the MCP answer, whose table
prints a line per vault and per topic, and whose exit statuses are 0 and 3. Both units are
class ``read``. A call writes nothing anywhere, moves no default and calls no model.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from drivers.attention_states import runner_alive, suggestions
from drivers.census import census_entries
from drivers.control_center import (
    Configured,
    entry,
    error_code,
    everything_under,
    footprint,
    isolated_child_environment,
    overview,
    overview_from_cli,
    overview_help,
    overview_over_mcp,
    overview_request,
    over_stdio,
    stdio_answer,
    stdio_error_code,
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
        pytest.param((TOPIC, "pending_suggestions"), id="a-topics-signal-kinds"),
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
    run = overview_from_cli("--json", declaration=Declaration(kind))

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
