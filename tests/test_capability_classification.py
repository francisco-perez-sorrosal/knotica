"""The capability classification: every unit of work, its one class, and how a census names it."""

from __future__ import annotations

import argparse
import ast
import importlib
import sys
from dataclasses import FrozenInstanceError
from itertools import takewhile
from pathlib import Path

import pytest

from knotica.cli import COMMAND_PATH_DEST, build_parser, command_unit, walk_commands
from knotica.core import access, capabilities, process_model
from knotica.cli.common import common_parent
from knotica.core.access import SHIPPED_POLICY
from knotica.core.capabilities import (
    ACTION_VERBS,
    CLASSES,
    CLASSIFICATION,
    INSTRUMENT_OPERATIONS,
    SCHEDULED_PASS,
    CommandUnit,
    McpUnit,
    ScheduledPass,
    Unit,
    census_name,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.mcp_server.tools_dispatch_lane_common import verb_actions
from support.capability_surface import (
    classified_commands,
    classified_mcp_units,
    command_parsers,
    live_commands,
    live_mcp_units,
    surface_disagreements,
    undeclared_commands,
    undeclared_entry_points,
)
from support.dispatch import build_full_server

CENSUS = {census_name(unit): cls for unit, cls in CLASSIFICATION.items()}

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "reference.md"

INSTRUMENT_UNITS = {
    "datasets.freeze",
    "goals.charter",
    "golden.save",
    "loop.set_baseline",
    "loop.rebaseline",
    "loop.baseline_policy",
    "loop.adopt_band",
    "loop.autonomy",
    "floors.switch",
    "cli: improve floors switch",
    "vault_health.unattended (apply)",
    "cli: tend doctor unattended --apply",
    "cli: improve freeze",
    "cli: improve freeze --canary",
    "cli: improve eval --canary",
    "cli: improve eval --canary --repeats",
    "cli: improve eval --canary --bootstrap",
    "cli: improve loop --set-baseline",
    "cli: improve loop --rebaseline",
    "cli: improve loop --baseline-policy",
    "cli: improve loop --adopt-band",
    "cli: improve loop --autonomy",
    "cli: improve loop --fake-scalar",
    # Approving a vault's charter and creating the catalog are a person's acts.
    "vault.charter",
    "vault.catalog_create",
    "cli: vault charter approve",
    "cli: vault catalog create",
}

CLASS_BY_NAME = [
    ("datasets.bootstrap", "operate"),
    ("cli: improve eval", "operate"),
    ("cli: improve eval --repeats", "operate"),
    ("cli: improve eval --canary", "instrument"),
    ("cli: improve eval --canary --repeats", "instrument"),
    ("cli: improve eval --canary --bootstrap", "instrument"),
    ("cli: improve freeze --canary", "instrument"),
    ("curate_example", "write"),
    ("notes.promote", "write"),
    ("datasets.bootstrap_train", "operate"),
    ("cli: improve bootstrap-train", "operate"),
    ("baseline_probe", "write"),
    ("loop.cadence (read)", "read"),
    ("loop.cadence (change)", "admin"),
    ("cli: improve loop --once", "operate"),
    ("cli: improve loop --mark-observed", "write"),
    ("cli: improve loop --fake-scalar", "instrument"),
    ("cli: improve loop --adopt-band", "instrument"),
    ("loop.autonomy", "instrument"),
    ("cli: improve loop --autonomy", "instrument"),
    ("floors.switch", "instrument"),
    ("floors.read", "read"),
    ("cli: improve floors", "read"),
    ("cli: improve floors replay", "read"),
    ("cli: improve floors switch", "instrument"),
    ("vault_health.unattended (plan)", "read"),
    ("vault_health.unattended (apply)", "instrument"),
    ("cli: tend doctor unattended", "read"),
    ("cli: tend doctor unattended --apply", "instrument"),
    ("cli: improve loop (watch)", "operate"),
    ("loop.run_once", "operate"),
    ("loop.run_eval", "operate"),
    ("loop pass on its schedule", "operate"),
    ("cli: init", "admin"),
    ("cli: desktop install", "admin"),
    ("cli: service install", "admin"),
    ("cli: service uninstall", "admin"),
    ("cli: desktop status", "read"),
    ("cli: service status", "read"),
    ("cli: learn", "read"),
    ("cli: answer", "read"),
    ("cli: mcp", "read"),
    ("cli: tend migrate", "write"),
    ("cli: tend guillotine", "write"),
    ("cli: tend okf export", "write"),
    ("session.begin", "read"),
    ("session.claim", "write"),
    ("session.end", "write"),
    # The vault's charter, the catalog and the check: each act on the tool and on the command line.
    ("vault.charter_read", "read"),
    ("vault.coverage", "read"),
    ("vault.catalog_build", "write"),
    ("vault.charter", "instrument"),
    ("vault.catalog_create", "instrument"),
    ("cli: vault charter", "read"),
    ("cli: vault coverage", "read"),
    ("cli: vault catalog", "write"),
    ("cli: vault charter approve", "instrument"),
    ("cli: vault catalog create", "instrument"),
    # Which vaults knotica knows stays an admin act.
    ("vault.use", "admin"),
    ("vault.add", "admin"),
    ("vault.create", "admin"),
]

SPELLINGS = [
    (McpUnit("search"), "search"),
    (McpUnit("loop", "set_baseline"), "loop.set_baseline"),
    (McpUnit("loop", "cadence", "read"), "loop.cadence (read)"),
    (McpUnit("loop", "cadence", "change"), "loop.cadence (change)"),
    (McpUnit("vault_health", "unattended", "plan"), "vault_health.unattended (plan)"),
    (McpUnit("vault_health", "unattended", "apply"), "vault_health.unattended (apply)"),
    (CommandUnit("tend doctor unattended"), "cli: tend doctor unattended"),
    (CommandUnit("tend doctor unattended", "--apply"), "cli: tend doctor unattended --apply"),
    (CommandUnit("improve freeze"), "cli: improve freeze"),
    (CommandUnit("improve eval", "--repeats"), "cli: improve eval --repeats"),
    (CommandUnit("improve loop", "--once"), "cli: improve loop --once"),
    (CommandUnit("improve loop", "--fake-scalar"), "cli: improve loop --fake-scalar"),
    (CommandUnit("improve loop", "--adopt-band"), "cli: improve loop --adopt-band"),
    (CommandUnit("improve loop", "--autonomy"), "cli: improve loop --autonomy"),
    (CommandUnit("improve loop", "watch"), "cli: improve loop (watch)"),
    (SCHEDULED_PASS, "loop pass on its schedule"),
]

IMPROVE_LOOP_MODES = {
    "--once",
    "--set-baseline",
    "--rebaseline",
    "--baseline-policy",
    "--mark-observed",
    "--adopt-band",
    "--autonomy",
    "--fake-scalar",
    "watch",
}

SUGGESTION_ACTIONS = {"approve", "reject", "defer", "mark_ingested", "withdraw"}


# --- one class per unit, out of five --------------------------------------------


def test_the_five_classes_run_from_the_weakest_effect_to_the_strongest():
    assert CLASSES == ("read", "write", "operate", "admin", "instrument")


def test_every_unit_has_one_of_the_five_classes():
    outside = {census_name(u): c for u, c in CLASSIFICATION.items() if c not in CLASSES}

    assert outside == {}


def test_no_two_units_share_a_census_spelling():
    assert len(CENSUS) == len(CLASSIFICATION)


def test_the_units_classed_instrument_are_exactly_the_hand_set_baselines_and_the_golden_and_canary_acts():
    instrument = {name for name, cls in CENSUS.items() if cls == "instrument"}

    assert instrument == INSTRUMENT_UNITS


@pytest.mark.parametrize(("name", "expected"), CLASS_BY_NAME)
def test_each_named_unit_has_the_class_its_effect_calls_for(name: str, expected: str):
    assert CENSUS.get(name) == expected


def test_a_lane_tool_is_not_a_unit_while_home_is():
    verbs = {u.verb for u in CLASSIFICATION if isinstance(u, McpUnit)}
    lane_tools = set(process_model.LANES) - {"home"}

    assert verbs & lane_tools == set()
    assert "home" in verbs


def test_suggestions_review_is_keyed_by_its_five_actions_each_a_write():
    actions = {
        u.action: cls
        for u, cls in CLASSIFICATION.items()
        if isinstance(u, McpUnit) and u.verb == "suggestions_review"
    }

    assert actions == dict.fromkeys(SUGGESTION_ACTIONS, "write")


def test_improve_loop_has_nine_modes_each_on_its_own():
    modes = {
        u.mode for u in CLASSIFICATION if isinstance(u, CommandUnit) and u.command == "improve loop"
    }

    assert modes == IMPROVE_LOOP_MODES


def test_improve_eval_has_modes_of_its_own_the_repeat_run_and_the_canarys_three_acts():
    modes = {
        u.mode for u in CLASSIFICATION if isinstance(u, CommandUnit) and u.command == "improve eval"
    }

    assert modes == {
        None,
        "--repeats",
        "--canary --bootstrap",
        "--canary",
        "--canary --repeats",
    }


def test_a_confirmed_amount_without_repeats_is_not_a_repeat_run_and_stays_the_plain_command():
    root, _ = build_parser()

    unit = command_unit(root.parse_args([*EVAL, "--confirm-usd", "2.5"]))

    assert unit == CommandUnit("improve eval")


def test_the_classification_lists_the_pass_once():
    passes = [u for u in CLASSIFICATION if isinstance(u, ScheduledPass)]

    assert passes == [SCHEDULED_PASS]


# --- the verbs whose action decides the unit ------------------------------------


def test_action_verbs_are_the_verbs_whose_units_carry_an_action():
    derived = {u.verb for u in CLASSIFICATION if isinstance(u, McpUnit) and u.action is not None}

    assert ACTION_VERBS == derived


@pytest.mark.parametrize("verb", ["loop", "vault", "datasets", "suggestions_review", "notes"])
def test_a_verb_with_actions_is_an_action_verb(verb: str):
    assert verb in ACTION_VERBS


@pytest.mark.parametrize("verb", ["search", "home", "query", "baseline_probe"])
def test_a_flat_tool_is_not_an_action_verb(verb: str):
    assert verb not in ACTION_VERBS


# --- the census spelling --------------------------------------------------------


@pytest.mark.parametrize(("unit", "spelling"), SPELLINGS)
def test_census_name_spells_each_variant_as_the_reference_reader_does(unit: Unit, spelling: str):
    assert census_name(unit) == spelling


# --- the instrument operations --------------------------------------------------


def test_the_instrument_operations_are_exactly_the_thirteen_hand_set_commits():
    assert INSTRUMENT_OPERATIONS == frozenset(
        {
            TransactionOperation.REBASELINE,
            TransactionOperation.BASELINE_POLICY,
            TransactionOperation.BAND_ADOPT,
            TransactionOperation.GOLDEN_FREEZE,
            TransactionOperation.GOLDEN_REVIEW,
            TransactionOperation.CANARY_FREEZE,
            TransactionOperation.CANARY_RECORD,
            TransactionOperation.CANARY_NOISE_RECORD,
            TransactionOperation.AUTONOMY,
            TransactionOperation.UNATTENDED_REVERT,
            TransactionOperation.GOALS_APPROVE,
            TransactionOperation.VAULT_CHARTER_APPROVE,
            TransactionOperation.FLOORS_SWITCH,
        }
    )


# --- data, not state ------------------------------------------------------------


@pytest.mark.parametrize("unit", [u for u, _ in SPELLINGS])
def test_a_unit_is_immutable(unit: Unit):
    with pytest.raises(FrozenInstanceError):
        unit.verb = "other"  # type: ignore[union-attr,misc,attr-defined]


def test_units_with_the_same_parts_are_equal_and_hash_alike():
    assert McpUnit("loop", "cadence", "read") == McpUnit("loop", "cadence", "read")
    assert hash(McpUnit("loop", "cadence", "read")) == hash(McpUnit("loop", "cadence", "read"))
    assert McpUnit("loop", "cadence", "read") != McpUnit("loop", "cadence", "change")


def test_the_classification_cannot_be_edited():
    with pytest.raises(TypeError):
        CLASSIFICATION[McpUnit("search")] = "admin"  # type: ignore[index]


def test_a_unit_listed_under_two_classes_is_refused_when_the_classification_is_built():
    with pytest.raises(ValueError, match="unit declared twice: search"):
        capabilities._index([(McpUnit("search"), "read"), (McpUnit("search"), "write")])


# --- the module's import surface ------------------------------------------------


def test_the_module_imports_only_the_standard_library_and_the_operation_classes():
    source = Path(capabilities.__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module)
    outside = {
        name
        for name in imported
        if name.split(".")[0] not in sys.stdlib_module_names
        and name != "knotica.core.operation_classes"
    }
    assert outside == set()


# --- the census document --------------------------------------------------------


def _census_table() -> str:
    """The census as the reference states it: weakest class first, units by spelling."""
    rows = sorted(CENSUS.items(), key=lambda row: (CLASSES.index(row[1]), row[0]))
    lines = ["| Unit | Class |", "|---|---|"]
    return "\n".join(lines + [f"| `{name}` | {cls} |" for name, cls in rows])


def _policy_table() -> str:
    """The shipped policy as the reference states it: each kind and the classes it holds."""
    lines = ["| Kind | Classes |", "|---|---|"]
    for kind, held in SHIPPED_POLICY.grants.items():
        lines.append(f"| `{kind}` | {', '.join(c for c in CLASSES if c in held)} |")
    return "\n".join(lines)


def _body_rows(table_lines: list[str]) -> dict[str, str]:
    """The (first cell, second cell) of each body row of a table, its header skipped."""
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in table_lines
        if line.startswith("|")
    ]
    return {cells[0]: cells[1] for cells in rows[2:]}


def _documented_rows(heading: str) -> dict[str, str]:
    """The body rows of the table under ``heading`` in the reference."""
    lines = REFERENCE.read_text(encoding="utf-8").splitlines()
    assert heading in lines, f"docs/reference.md has no {heading!r} section"
    section = list(
        takewhile(lambda line: not line.startswith("#"), lines[lines.index(heading) + 1 :])
    )
    return _body_rows(section)


def _disagreements(expected: str, documented: dict[str, str]) -> list[str]:
    wanted = _body_rows(expected.splitlines())
    return (
        [f"{unit}: missing from the document" for unit in wanted.keys() - documented.keys()]
        + [
            f"{unit}: not a unit of the classification"
            for unit in documented.keys() - wanted.keys()
        ]
        + [
            f"{unit}: documented as {documented[unit]!r}, classified as {wanted[unit]!r}"
            for unit in wanted.keys() & documented.keys()
            if wanted[unit] != documented[unit]
        ]
    )


@pytest.mark.parametrize(
    ("heading", "expected"),
    [("### Census", _census_table()), ("### Shipped policy", _policy_table())],
)
def test_the_reference_lists_the_classification_and_the_shipped_policy_as_they_are(
    heading: str, expected: str
):
    problems = _disagreements(expected, _documented_rows(heading))

    assert problems == [], "\n".join(
        [*sorted(problems), "", f"Replace the table under {heading!r} with:", "", expected]
    )


def test_a_hand_edited_class_in_the_census_is_reported_naming_its_unit():
    documented = _documented_rows("### Census") | {"`search`": "admin"}

    assert _disagreements(_census_table(), documented) == [
        "`search`: documented as 'admin', classified as 'read'"
    ]


def test_a_missing_and_an_extra_census_row_are_each_reported_naming_their_unit():
    documented = {k: v for k, v in _documented_rows("### Census").items() if k != "`search`"}
    documented["`gone_tool`"] = "read"

    assert sorted(_disagreements(_census_table(), documented)) == [
        "`gone_tool`: not a unit of the classification",
        "`search`: missing from the document",
    ]


# --- the live MCP surface ---------------------------------------------------------

#: Each verb that takes actions, with the module whose ``_ACTIONS`` it publishes.
ACTION_MODULES = [
    ("arena", "tools_dispatch_arena"),
    ("branches", "tools_dispatch_branches"),
    ("compile", "tools_dispatch_compile"),
    ("datasets", "tools_dispatch_datasets"),
    ("golden", "tools_dispatch_golden"),
    ("loop", "tools_dispatch_loop"),
    ("notes", "tools_dispatch_notes"),
    ("vault_health", "tools_dispatch_vault_health"),
    ("vault", "tools_dispatch_vault"),
    ("suggestions_review", "tools_suggestions"),
    ("session", "tools_dispatch_work_session"),
]


@pytest.fixture(scope="module")
def server():
    return build_full_server()


def test_the_live_mcp_surface_and_the_classification_agree_both_ways(server):
    problems = surface_disagreements(live_mcp_units(server), classified_mcp_units())

    assert problems == [], "\n".join(problems)


@pytest.mark.parametrize(("verb", "module"), ACTION_MODULES)
def test_the_enum_a_verb_publishes_is_the_tuple_its_module_enforces(verb: str, module: str):
    actions = importlib.import_module(f"knotica.mcp_server.{module}")._ACTIONS

    assert verb_actions(verb) == tuple(actions)


def test_a_verb_that_takes_no_action_has_no_action_set_to_read():
    with pytest.raises(ValueError, match="'search' is not a verb that takes actions"):
        verb_actions("search")


def test_the_five_actions_of_suggestions_review_are_units_like_any_verbs(server):
    offered = {u.action for u in live_mcp_units(server) if u.verb == "suggestions_review"}

    assert offered == SUGGESTION_ACTIONS


def test_the_loop_cadence_is_offered_in_both_forms_and_no_other_way(server):
    forms = {u.form for u in live_mcp_units(server) if (u.verb, u.action) == ("loop", "cadence")}

    assert forms == {"read", "change"}


def test_the_unattended_repair_is_offered_as_a_plan_and_an_apply_and_no_other_way(server):
    forms = {
        u.form
        for u in live_mcp_units(server)
        if (u.verb, u.action) == ("vault_health", "unattended")
    }

    assert forms == {"plan", "apply"}


def test_a_lane_tool_is_offered_as_the_units_it_routes_to_and_home_as_itself(server):
    live = live_mcp_units(server)

    assert McpUnit("home") in live
    assert McpUnit("improve") not in live
    assert McpUnit("loop", "run_once") in live


# --- the checks fail with the unit named ------------------------------------------


def test_a_published_tool_with_no_class_is_reported_naming_the_tool():
    probe_server = build_full_server()

    @probe_server.tool(name="probe_unclassified_tool")
    def probe_unclassified_tool() -> str:
        return "probe"

    problems = surface_disagreements(live_mcp_units(probe_server), classified_mcp_units())

    assert problems == [
        "probe_unclassified_tool: offered on the live surface, with no class in the classification"
    ]


def test_a_class_kept_for_a_unit_that_is_gone_is_reported_naming_the_unit(server):
    classified = classified_mcp_units() | {McpUnit("vanished_tool", "vanished_action")}

    assert surface_disagreements(live_mcp_units(server), classified) == [
        "vanished_tool.vanished_action: classified, but nothing on the live surface offers it"
    ]


def test_every_unit_some_kind_is_refused_is_offered_by_tools_that_publish_the_declaration(server):
    assert undeclared_entry_points(server) == []


def test_a_unit_made_refusable_on_a_tool_without_the_declaration_is_reported_with_its_tool(
    server, monkeypatch: pytest.MonkeyPatch
):
    probe = {**CLASSIFICATION, McpUnit("home"): "instrument"}
    monkeypatch.setattr(access, "CLASSIFICATION", probe)

    assert undeclared_entry_points(server) == [
        "home: refused to agent, gate, policy, but home does not publish the declaration"
    ]


# --- the live command line ----------------------------------------------------------


def _probe_command(root: argparse.ArgumentParser, name: str, *, declares: bool) -> None:
    """Register a top-level command ``name`` the way a command module would, or without the flags."""
    commands = next(
        action
        for action in root._actions  # noqa: SLF001
        if isinstance(action, argparse._SubParsersAction)  # noqa: SLF001
    )
    parents = [common_parent()] if declares else []
    commands.add_parser(name, parents=parents)


def test_the_live_command_line_and_the_classification_agree_both_ways():
    problems = surface_disagreements(live_commands(), classified_commands())

    assert problems == [], "\n".join(problems)


def test_a_command_added_with_no_class_is_reported_naming_the_command():
    root, _ = build_parser()
    _probe_command(root, "probe-unclassified-command", declares=True)

    assert surface_disagreements(live_commands(root), classified_commands()) == [
        "cli: probe-unclassified-command: offered on the live surface, with no class in the classification"
    ]


def test_a_class_kept_for_a_command_that_is_gone_is_reported_naming_it():
    classified = classified_commands() | {CommandUnit("vanished", "--mode")}

    assert surface_disagreements(live_commands(), classified) == [
        "cli: vanished --mode: classified, but nothing on the live surface offers it"
    ]


def test_improve_loop_is_offered_as_one_unit_per_mode_and_the_watch():
    modes = {unit.mode for unit in live_commands() if unit.command == "improve loop"}

    assert modes == IMPROVE_LOOP_MODES


def test_every_command_a_kind_is_refused_offers_the_two_declaration_flags():
    assert undeclared_commands() == []


def test_a_refusable_command_without_the_declaration_flags_is_reported_naming_it(
    monkeypatch: pytest.MonkeyPatch,
):
    root, _ = build_parser()
    _probe_command(root, "probe-flagless", declares=False)
    probe = {**CLASSIFICATION, CommandUnit("probe-flagless"): "instrument"}
    monkeypatch.setattr(access, "CLASSIFICATION", probe)

    assert undeclared_commands(root) == [
        "cli: probe-flagless: refused to agent, gate, policy, "
        "but it does not offer --principal-id, --principal-kind"
    ]


@pytest.mark.parametrize(
    "command", ["improve", "tend", "desktop", "fill", "service", "tend okf", "vault"]
)
def test_a_bare_lane_or_group_is_a_command_that_only_reads(command: str):
    assert CENSUS[f"cli: {command}"] == "read"


# --- the unit of a parsed invocation --------------------------------------------------

LOOP = ["improve", "loop", "--topic", "t"]
EVAL = ["improve", "eval", "--topic", "t"]
UNATTENDED = ["tend", "doctor", "unattended", "--vault", "main"]

INVOCATIONS = [
    (["status"], CommandUnit("status")),
    (["home"], CommandUnit("home")),
    (["improve"], CommandUnit("improve")),
    (["tend"], CommandUnit("tend")),
    (["tend", "doctor"], CommandUnit("tend doctor")),
    (["tend", "doctor", "repair", "--dry-run"], CommandUnit("tend doctor repair")),
    (["tend", "okf"], CommandUnit("tend okf")),
    (["tend", "okf", "export", "--output", "out"], CommandUnit("tend okf export")),
    (["desktop", "install"], CommandUnit("desktop install")),
    (["service", "status"], CommandUnit("service status")),
    (["improve", "freeze", "--topic", "t"], CommandUnit("improve freeze")),
    (EVAL, CommandUnit("improve eval")),
    ([*EVAL, "--bootstrap"], CommandUnit("improve eval")),
    ([*EVAL, "--repeats", "5"], CommandUnit("improve eval", "--repeats")),
    ([*EVAL, "--canary"], CommandUnit("improve eval", "--canary")),
    (
        [*EVAL, "--canary", "--confirm-usd", "2.5"],
        CommandUnit("improve eval", "--canary"),
    ),
    ([*EVAL, "--canary", "--repeats", "5"], CommandUnit("improve eval", "--canary --repeats")),
    (
        [*EVAL, "--canary", "--bootstrap"],
        CommandUnit("improve eval", "--canary --bootstrap"),
    ),
    (
        [*EVAL, "--repeats", "5", "--confirm-usd", "2.5"],
        CommandUnit("improve eval", "--repeats"),
    ),
    (LOOP, CommandUnit("improve loop", "watch")),
    ([*LOOP, "--interval", "1"], CommandUnit("improve loop", "watch")),
    ([*LOOP, "--once"], CommandUnit("improve loop", "--once")),
    ([*LOOP, "--set-baseline", "0.5"], CommandUnit("improve loop", "--set-baseline")),
    ([*LOOP, "--set-baseline", "0.0"], CommandUnit("improve loop", "--set-baseline")),
    ([*LOOP, "--baseline-policy", "best"], CommandUnit("improve loop", "--baseline-policy")),
    ([*LOOP, "--rebaseline", "latest"], CommandUnit("improve loop", "--rebaseline")),
    ([*LOOP, "--mark-observed"], CommandUnit("improve loop", "--mark-observed")),
    ([*LOOP, "--adopt-band", "a-measurement"], CommandUnit("improve loop", "--adopt-band")),
    ([*LOOP, "--adopt-band", "a", "b"], CommandUnit("improve loop", "--adopt-band")),
    ([*LOOP, "--adopt-band", "none"], CommandUnit("improve loop", "--adopt-band")),
    ([*LOOP, "--autonomy", "on"], CommandUnit("improve loop", "--autonomy")),
    ([*LOOP, "--autonomy", "off"], CommandUnit("improve loop", "--autonomy")),
    (UNATTENDED, CommandUnit("tend doctor unattended")),
    ([*UNATTENDED, "--json"], CommandUnit("tend doctor unattended")),
    ([*UNATTENDED, "--apply", "a-plan"], CommandUnit("tend doctor unattended", "--apply")),
    # A reading the caller supplies is its own act, whatever mode flag it travels with.
    ([*LOOP, "--fake-scalar", "0.9"], CommandUnit("improve loop", "--fake-scalar")),
    ([*LOOP, "--once", "--fake-scalar", "0.9"], CommandUnit("improve loop", "--fake-scalar")),
    ([*LOOP, "--fake-scalar", "0.0"], CommandUnit("improve loop", "--fake-scalar")),
    (
        [*LOOP, "--set-baseline", "0.5", "--fake-scalar", "0.9"],
        CommandUnit("improve loop", "--fake-scalar"),
    ),
    (
        [*LOOP, "--mark-observed", "--fake-scalar", "0.9"],
        CommandUnit("improve loop", "--fake-scalar"),
    ),
    # The vault group: each act is its own unit, whatever flags it travels with.
    (["vault"], CommandUnit("vault")),
    (["vault", "charter", "--vault", "a"], CommandUnit("vault charter")),
    (
        ["vault", "charter", "approve", "--vault", "a", "--apply"],
        CommandUnit("vault charter approve"),
    ),
    (["vault", "catalog"], CommandUnit("vault catalog")),
    (["vault", "catalog", "--apply", "--yes"], CommandUnit("vault catalog")),
    (
        ["vault", "catalog", "create", "--name", "c", "--path", "/c", "--apply"],
        CommandUnit("vault catalog create"),
    ),
    (["vault", "coverage", "a question"], CommandUnit("vault coverage")),
]


@pytest.mark.parametrize(
    ("argv", "expected"), INVOCATIONS, ids=[" ".join(a) for a, _ in INVOCATIONS]
)
def test_a_parsed_invocation_names_the_unit_it_asks_for(argv: list[str], expected: CommandUnit):
    root, _ = build_parser()

    assert command_unit(root.parse_args(argv)) == expected


def test_a_flag_typed_before_the_subcommand_does_not_change_its_unit():
    root, _ = build_parser()

    assert command_unit(root.parse_args(["improve", "--quiet", "loop", "--topic", "t"])) == (
        CommandUnit("improve loop", "watch")
    )


def test_every_parser_of_the_tree_carries_its_own_command_path():
    root, _ = build_parser()

    stamps = {path: parser.get_default(COMMAND_PATH_DEST) for path, parser in walk_commands(root)}

    assert stamps == {path: path for path in stamps}
    assert set(stamps) == set(command_parsers())
