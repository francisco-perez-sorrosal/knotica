"""Acceptance: the falsifier's reading, the census and the published surface, the bounds on a
large configuration, and what does not change.

The step adds eleven units (five ``read``, two ``write``, four ``instrument``), one top-level
command (``knotica vault``, the ``vault`` tool's twin), two values of ``Knotica-Operation``
and one entry of the merge guard, and no tool, error code or plugin command. Each act's
command line with ``--json`` answers what its tool answers. On a configuration of 20 vaults of
20 topics of five pages, every act returns within 60 seconds. The measurement script reads
the same for the same seed and touches nothing outside its throwaway folder.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from drivers.census import census_entries
from drivers.session_protocol import HEAVY_PACKAGES
from drivers.vault_catalog_acts import (
    A_PERSON,
    APPLY,
    BUILD,
    CATALOG,
    CHARTER_READ,
    CHECK,
    CLI,
    DRY_RUN,
    approved,
    asked,
    build,
    catalog_created,
    charter_act,
    charter_read,
    check,
    create_catalog,
    on_the_lean_installation,
    search,
)
from drivers.vault_catalog_answers import built as built_answer
from drivers.vault_catalog_answers import charter_state, checked, created, drafted
from drivers.vault_catalog_surfaces import (
    BASE_CENSUS,
    BASE_COMMAND_NAMES,
    BASE_ERROR_CODE_NAMES,
    BASE_MERGE_GUARD,
    BASE_OPERATIONS,
    BASE_PLUGIN_COMMANDS,
    BASE_PUBLISHED_TOOLS,
    CANNOT_TELL,
    VERDICTS,
    STEP_COMMAND,
    STEP_UNITS,
    command_names,
    error_codes,
    falsifier_argv,
    merge_guard_entries,
    new_census_units,
    new_operations,
    operations,
    plugin_commands,
    published_tools,
    reading,
    record_cover_share,
    record_cover_threshold,
    record_first_reading,
    vault_charter_guard_entry,
)
from drivers.vault_catalog_world import (
    ALPHA,
    T1_COVERS_WORDS,
    alpha_charter,
    configure,
    large_machine,
    three_vaults,
)

BOUND_SECONDS = 60.0

# --- the census, the operations, the guard and the published surface ---------------------------


def test_the_census_lists_each_of_the_eleven_new_units_with_its_class() -> None:
    units = new_census_units()

    listed = dict(census_entries())

    assert {unit: listed.get(unit) for unit in units} == units
    assert Counter(units.values()) == Counter(STEP_UNITS)


def test_the_census_grows_from_the_base_by_exactly_five_read_two_write_and_four_instrument() -> (
    None
):
    totals = Counter(cls for _, cls in census_entries())
    later = {"read": 2, "instrument": 2}  # the floors' replay, its group and their switch

    assert dict(totals) == {
        cls: n + STEP_UNITS.get(cls, 0) + later.get(cls, 0) for cls, n in BASE_CENSUS.items()
    }


def test_the_values_of_the_operation_trailer_grow_by_exactly_two() -> None:
    known = operations()
    later = 3  # a reopened source's merge of the wiki, the floors' verdict and their switch

    assert (len(known), len(new_operations())) == (
        BASE_OPERATIONS + 2 + later,
        2 + later,
    ), sorted(known)


def test_the_merge_guard_grows_by_exactly_one_entry_the_vaults_charter() -> None:
    entry = vault_charter_guard_entry()
    later = 2  # the floors' verdict records and their switch

    added = merge_guard_entries() - BASE_MERGE_GUARD

    assert entry in added and len(added) == 1 + later, sorted(added)


def test_the_published_tools_are_as_at_the_base() -> None:
    assert published_tools() == BASE_PUBLISHED_TOOLS


def test_the_top_level_command_names_are_the_bases_thirteen_and_vault_which_holds_the_acts() -> (
    None
):
    from drivers.vault_catalog_acts import ACTS, _cli_argv

    groups = {_cli_argv(act, {})[0] for act in ACTS}

    names = command_names()

    assert groups == {STEP_COMMAND}

    assert set(names) == {*BASE_COMMAND_NAMES, STEP_COMMAND}
    assert len(names) == len(BASE_COMMAND_NAMES) + 1


def test_the_error_codes_are_as_at_the_base() -> None:
    assert error_codes() == set(BASE_ERROR_CODE_NAMES)


def test_the_plugin_has_as_many_commands_as_at_the_base() -> None:
    assert len(plugin_commands()) == BASE_PLUGIN_COMMANDS


# --- each act's command line answers what its tool answers --------------------------------------


@pytest.fixture
def machine(vault_config: Path, vault_seed: Path, tmp_path: Path) -> Any:
    (tmp_path / "vaults").mkdir()
    return three_vaults(vault_config, vault_seed, tmp_path / "vaults")


def _same_on_both(call: Any, read: Any, aside: Any = lambda answer: answer) -> None:
    """The act on the tool and on the command line: each answered and read, and the two
    answers equal but for the one value that names the surface (and what ``aside`` sets
    aside)."""
    from drivers.session_answers import answer_naming_no_surface

    on_the_tool, on_the_line = call(), call(surface=CLI)
    assert not on_the_tool.refused, on_the_tool.text
    assert not on_the_line.refused, on_the_line.text
    read(on_the_tool)
    assert aside(answer_naming_no_surface(on_the_line)) == aside(
        answer_naming_no_surface(on_the_tool)
    )


def _the_time_of_the_call_aside(answer: dict[str, Any]) -> dict[str, Any]:
    """The dry run's answer with its stamp's time set aside: each call stamps its own time,
    and no clock can be held still across the two surfaces."""
    draft = {k: v for k, v in (answer.get("draft") or {}).items() if k != "approved_at"}
    return {**answer, "draft": draft}


def test_the_charter_acts_dry_run_answers_the_same_on_both_surfaces_but_the_time_of_each_call(
    machine: Any,
) -> None:
    _same_on_both(
        lambda **s: charter_act(ALPHA, alpha_charter(), **s), drafted, _the_time_of_the_call_aside
    )


def test_the_charter_read_answers_the_same_on_both_surfaces(machine: Any) -> None:
    approved(ALPHA, alpha_charter())

    _same_on_both(lambda **s: charter_read(ALPHA, **s), charter_state)


def test_creating_the_catalog_in_dry_run_answers_the_same_on_both_surfaces(machine: Any) -> None:
    folder = machine.root / CATALOG

    _same_on_both(lambda **s: create_catalog(CATALOG, folder, declaration=A_PERSON, **s), created)


def test_the_builds_dry_run_answers_the_same_on_both_surfaces(machine: Any) -> None:
    catalog_created(machine.root / CATALOG)

    _same_on_both(lambda **s: build(mode=DRY_RUN, **s), built_answer)


def test_the_check_answers_the_same_on_both_surfaces(machine: Any) -> None:
    catalog_created(machine.root / CATALOG)

    _same_on_both(lambda **s: check(" ".join(T1_COVERS_WORDS), **s), checked)


@pytest.mark.parametrize(
    ("act", "arguments"),
    [
        pytest.param(CHECK, {"question": "basalt"}, id="the-check"),
        pytest.param(CHARTER_READ, {"vault": ALPHA}, id="the-charter-read"),
        pytest.param(BUILD, {"mode": DRY_RUN}, id="the-build"),
    ],
)
def test_on_the_lean_installation_the_act_answers_loading_no_package_of_the_evals_extra(
    act: str, arguments: dict[str, Any], machine: Any
) -> None:
    catalog_created(machine.root / CATALOG)

    reply, loaded = on_the_lean_installation(act, arguments)

    assert not reply.refused, reply.text
    assert loaded == [], loaded


# --- what does not change on a knowledge vault --------------------------------------------------


def _reads_of_alpha() -> dict[str, Any]:
    from drivers.control_center import wiki_status
    from drivers.entry_points import McpClient, _data

    page = McpClient().call("read_page", {"topic": "t2", "page": "spice-one", "vault": ALPHA})
    return {
        "search": search("saffron", vault=ALPHA),
        "read_page": _data(page.payload),
        "scope": _data(wiki_status("scope", ALPHA).payload),
    }


def test_search_read_page_and_scope_answer_alike_before_and_after_a_charter_and_a_build(
    machine: Any,
) -> None:
    before = _reads_of_alpha()

    approved(ALPHA, alpha_charter())
    catalog_created(machine.root / CATALOG)

    after = _reads_of_alpha()
    assert (after["read_page"], after["scope"]) == (before["read_page"], before["scope"])
    assert [_unscored(hit) for hit in after["search"]] == [_unscored(h) for h in before["search"]]
    # The charter's entry in the vault's log moves the search's length statistics a little.
    assert [hit["score"] for hit in after["search"]] == pytest.approx(
        [hit["score"] for hit in before["search"]], abs=1e-3
    )


def _unscored(hit: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in hit.items() if key != "score"}


def test_gap_report_files_on_a_knowledge_vault_as_at_the_base_once_a_catalog_is_built(
    machine: Any,
) -> None:
    from drivers.entry_points import McpClient, _data

    catalog_created(machine.root / CATALOG)

    filed = McpClient().call(
        "gap_report", {"topic": "t2", "question": "What of cumin?", "vault": ALPHA}
    )

    assert not filed.is_error, filed.payload
    assert (_data(filed.payload)["status"], _data(filed.payload)["origin"]) == ("open", "reported")


# --- the bounds ---------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def large_vaults(vault_seed: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """20 knowledge vaults of 20 topics of five pages each, built once per session and never
    written by a scenario."""
    return large_machine(vault_seed, tmp_path_factory.mktemp("large"))


def _within_the_bound(call: Any) -> Any:
    started = time.perf_counter()
    reply = call()
    elapsed = time.perf_counter() - started
    assert elapsed < BOUND_SECONDS, f"{elapsed:.1f} s"
    assert not reply.refused, reply.text
    return reply


def test_on_twenty_vaults_of_twenty_topics_every_act_returns_within_sixty_seconds(
    large_vaults: dict[str, Path], vault_config: Path, tmp_path: Path
) -> None:
    configure(vault_config, dict(large_vaults))
    folder = tmp_path / CATALOG

    _within_the_bound(lambda: create_catalog(CATALOG, folder, mode=APPLY, declaration=A_PERSON))
    _within_the_bound(lambda: build(mode=DRY_RUN))
    _within_the_bound(lambda: build(mode=APPLY))
    _within_the_bound(lambda: check("word3x4x2 entry"))
    _within_the_bound(lambda: charter_read("vault-07"))


# --- the falsifier ------------------------------------------------------------------------------

#: A child that refuses every package of a model client and every network connection, then
#: runs the measurement script with the arguments that follow.
_GUARDED_CHILD = """
import importlib.abc, json, runpy, socket, sys
heavy = frozenset(json.loads(sys.argv[1]))
class _Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in heavy:
            raise ImportError(f"{name}: no model client may be loaded")
        return None
sys.meta_path.insert(0, _Refuse())
def _no_network(*args, **kwargs):
    raise OSError("no network request may be made")
socket.socket.connect = _no_network
socket.create_connection = _no_network
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _read_once(root: Path, label: str) -> tuple[Any, Path, Path]:
    """One run of the script at its own fixed seed with a home, a configuration and a
    temporary folder of its own; the run, its home and its temporary folder."""
    home, temp = root / f"{label}-home", root / f"{label}-tmp"
    home.mkdir()
    temp.mkdir()
    config = home / "config.toml"
    config.write_text('schema_version = 1\ndefault_vault = ""\n', encoding="utf-8")
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "KNOTICA_CONFIG": str(config),
        "TMPDIR": str(temp),
        "TEMP": str(temp),
        "TMP": str(temp),
        "PATH": "/usr/bin:/bin",
    }
    command = [sys.executable, "-c", _GUARDED_CHILD, json.dumps(HEAVY_PACKAGES)]
    run = subprocess.run(
        [*command, *falsifier_argv()],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )
    return run, home, temp


def test_the_measurement_script_prints_the_same_reading_twice_for_the_same_seed(
    tmp_path: Path,
) -> None:
    first, _, _ = _read_once(tmp_path, "first")
    second, _, _ = _read_once(tmp_path, "second")

    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout


def test_the_measurement_script_loads_no_model_client_makes_no_request_and_leaves_nothing(
    tmp_path: Path,
) -> None:
    run, home, temp = _read_once(tmp_path, "only")

    assert run.returncode == 0, run.stderr
    assert sorted(p.name for p in home.iterdir()) == ["config.toml"]
    assert list(temp.iterdir()) == []


def test_the_reading_at_a_hundred_pages_gives_every_value_and_cannot_tell_at_the_larger_sizes(
    tmp_path: Path,
) -> None:
    run, _, _ = _read_once(tmp_path, "read")

    read = reading(run.stdout)

    assert run.returncode == 0, run.stderr
    assert read.verdicts[100] in VERDICTS, read
    assert (read.verdicts[1000], read.verdicts[10000]) == (CANNOT_TELL, CANNOT_TELL), read
    assert read.names_the_cover_threshold, run.stdout


def test_the_measurement_script_prints_the_first_reading_its_record_holds(tmp_path: Path) -> None:
    run, _, _ = _read_once(tmp_path, "again")

    assert run.stdout == record_first_reading(), run.stderr


def test_the_check_states_the_cover_share_and_half_the_cover_threshold_their_records_fix(
    machine: Any,
) -> None:
    fixed = (record_cover_share(), record_cover_threshold())
    approved(ALPHA, alpha_charter())
    catalog_created(machine.root / CATALOG)

    answered = asked(" ".join(T1_COVERS_WORDS))

    assert fixed == (0.6, 2.8935)
    assert answered.cover_share == 0.6
    assert answered.close_threshold == pytest.approx(2.8935 / 2, abs=5e-5)
