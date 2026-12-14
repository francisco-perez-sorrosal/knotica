"""What holds a unit that takes a path to the one seam, and what holds the eight units themselves.

``test_named_path_readers.NAMED_PATH_READERS`` is the tuple of units that read a path
something else names. Two checks keep it whole:

* the coverage of the rule: each of its eight units is a row of the tuple or has tests of
  its own named below (the metadata tree and the export cannot be rows: their oracle is
  not "the reply for a name that never existed"), so a unit dropped or renamed fails by name;
* the census: every verb the server registers that publishes a parameter naming a path --
  the alias ``Page`` of ``tool_params``, recognised from the alias itself, and the name
  ``pages`` -- is in the tuple or in ``REFUSE_A_DOT_SEGMENT_BY_NAME``, each entry shown to
  refuse a dot segment by one probe. A lane dispatcher is a projection of its verbs, so its
  parameters are read through them.

The census is as fine as a registered unit, and it reads published parameters only: it
cannot reach a link inside a page body (the export's attachments), and a new action of a
dispatcher the tuple already holds is not told from the old ones. The tuple and review hold
those.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest

import test_named_path_readers as readers
from knotica.core import process_model
from knotica.core.page import read_page
from knotica.mcp_server import tool_params
from knotica.mcp_server.tools_read import _collect_links
from support.bound import write_page
from support.dispatch import build_verb_server, list_tools
from support.named_path_world import HIDDEN, TOPIC, World, build_world
from test_named_path_readers import Reader

THE_UNITS_OF_THE_RULE = (
    "note_capture",
    "notes.list",
    "notes.read",
    "notes.drift",
    "notes.reanchor",
    "golden.load",
    "tend okf export",
    "vault_health.metadata_tree",
)

#: The units that are not rows, each with the tests of the readers' module that hold it.
TESTS_OF_THEIR_OWN: Mapping[str, tuple[str, ...]] = {
    "vault_health.metadata_tree": (
        "test_the_tree_walks_every_folder_of_a_topics_knotica_as_today",
        "test_the_tree_lists_a_canary_folder_by_its_name_with_no_entry_inside_it",
        "test_the_tree_lists_a_link_into_the_canary_folder_with_nothing_of_what_it_leads_to",
    ),
    # A target in a dot location is warned of where one that never existed is not.
    "tend okf export": (
        "test_the_export_copies_no_attachment_in_a_dot_location_and_warns_of_it",
        "test_the_export_warns_of_an_attachment_in_a_dot_location_that_never_existed_as_of_one_that_does",
        "test_the_export_copies_an_ordinary_attachment_as_today",
        "test_the_export_leaves_out_an_attachment_that_never_existed_without_a_warning_of_its_own_as_today",
        "test_the_export_reports_an_attachment_that_is_no_file_as_missing_as_today",
    ),
}

#: A parameter is a path when it carries a path alias's own description, or has one of these
#: published names; ``PATH_ALIASES`` names the aliases, never their text.
PATH_ALIASES = (tool_params.Page,)
PATH_PARAMETER_NAMES = ("pages", "path", "target")

#: Parameters with a path's name that mean something else, each with what it means.
MEANS_SOMETHING_ELSE: Mapping[tuple[str, str], str] = {
    ("vault", "path"): "the filesystem path of the vault repository to register, not a name in it",
    ("notes", "target"): "where a promotion sends a note (the training set or a gap)",
    ("datasets", "target"): "how many examples a bootstrap aims for",
}

HIDDEN_PAGE = HIDDEN.removeprefix(f"{TOPIC}/")
DOT_SEGMENT = "dot-prefixed segments"


@dataclass(frozen=True)
class Refusal:
    """A unit that already refuses a name with a dot segment, and the probe that shows it."""

    reason: str
    probe: Callable[[World], str]


def _read_page_refuses(world: World) -> str:
    with pytest.raises(ValueError) as refused:
        read_page(world.store, TOPIC, HIDDEN_PAGE)
    return str(refused.value)


def _list_links_refuses(world: World) -> str:
    with pytest.raises(ValueError) as refused:
        _collect_links(world.store, TOPIC, HIDDEN_PAGE, "both")
    return str(refused.value)


def _write_page_refuses(world: World) -> str:
    refused = write_page(world.store, world.root, TOPIC, HIDDEN_PAGE, "content", "summary")
    return str(refused["error"]["message"])


REFUSE_A_DOT_SEGMENT_BY_NAME: Mapping[str, Refusal] = {
    "read_page": Refusal(
        "it normalises the name first, and a dot segment raises", _read_page_refuses
    ),
    "list_links": Refusal("it reads the page through read_page's own door", _list_links_refuses),
    "write_page": Refusal(
        "its page target is normalised before anything is written", _write_page_refuses
    ),
}


# ---------------------------------------------------------------------------
# The coverage of the rule's units
# ---------------------------------------------------------------------------


def _unit_of(row: Reader) -> str:
    return row.label.split(":")[0]


def _units_held_by_nothing(
    units: Sequence[str],
    rows: Sequence[Reader],
    tests_of_their_own: Mapping[str, tuple[str, ...]],
    module: ModuleType,
) -> list[str]:
    """The units that are no row of ``rows`` and have no test, all present in ``module``, named."""
    driven = {_unit_of(row) for row in rows}

    def has_tests_of_its_own(unit: str) -> bool:
        names = tests_of_their_own.get(unit, ())
        return bool(names) and all(callable(getattr(module, name, None)) for name in names)

    return [unit for unit in units if unit not in driven and not has_tests_of_its_own(unit)]


def test_each_unit_of_the_rule_is_a_row_of_the_tuple_or_has_tests_named_here() -> None:
    held_by_nothing = _units_held_by_nothing(
        THE_UNITS_OF_THE_RULE, readers.NAMED_PATH_READERS, TESTS_OF_THEIR_OWN, readers
    )

    assert held_by_nothing == []


def test_the_coverage_names_a_unit_with_neither_a_row_nor_a_test_of_its_own() -> None:
    rows = readers.NAMED_PATH_READERS
    without_the_list_rows = tuple(row for row in rows if _unit_of(row) != "notes.list")
    export_tests_renamed = {**TESTS_OF_THEIR_OWN, "tend okf export": ("test_no_such_export_test",)}

    assert _units_held_by_nothing(
        (*THE_UNITS_OF_THE_RULE, "a ninth unit"), rows, TESTS_OF_THEIR_OWN, readers
    ) == ["a ninth unit"]
    assert _units_held_by_nothing(
        THE_UNITS_OF_THE_RULE, without_the_list_rows, TESTS_OF_THEIR_OWN, readers
    ) == ["notes.list"]
    assert _units_held_by_nothing(THE_UNITS_OF_THE_RULE, rows, export_tests_renamed, readers) == [
        "tend okf export"
    ]


# ---------------------------------------------------------------------------
# The census of path-naming parameters
# ---------------------------------------------------------------------------


def _published_parameters(server: Any) -> dict[str, dict[str, Any]]:
    """``{unit: {parameter: published schema}}`` of every registered verb, lanes aside."""
    lanes = set(process_model.LANE_STAGES)
    return {
        tool.name: dict(tool.inputSchema.get("properties") or {})
        for tool in list_tools(server)
        if tool.name not in lanes
    }


def _path_descriptions() -> set[str]:
    return {get_args(alias)[1].description for alias in PATH_ALIASES}


def _names_a_path(unit: str, name: str, schema: Mapping[str, Any]) -> bool:
    if (unit, name) in MEANS_SOMETHING_ELSE:
        return False
    return name in PATH_PARAMETER_NAMES or schema.get("description") in _path_descriptions()


def _units_taking_a_path_that_nothing_holds(server: Any) -> list[str]:
    """``unit(parameter)`` of each path-naming parameter on a unit in neither list."""
    held = {_unit_of(row).split(".")[0] for row in readers.NAMED_PATH_READERS}
    held |= set(REFUSE_A_DOT_SEGMENT_BY_NAME)
    return [
        f"{unit}({name})"
        for unit, parameters in sorted(_published_parameters(server).items())
        if unit not in held
        for name, schema in parameters.items()
        if _names_a_path(unit, name, schema)
    ]


def test_every_unit_that_takes_a_path_is_a_row_of_the_tuple_or_refuses_a_dot_segment_by_name() -> (
    None
):
    assert _units_taking_a_path_that_nothing_holds(build_verb_server()) == []


@pytest.mark.parametrize("unit", REFUSE_A_DOT_SEGMENT_BY_NAME)
def test_a_unit_declared_to_refuse_a_dot_segment_by_name_refuses_one(
    unit: str, tmp_path: Path
) -> None:
    assert DOT_SEGMENT in REFUSE_A_DOT_SEGMENT_BY_NAME[unit].probe(build_world(tmp_path))


def test_each_declaration_of_a_parameter_that_means_something_else_names_one_that_is_published() -> (
    None
):
    published = _published_parameters(build_verb_server())

    stale = [key for key in MEANS_SOMETHING_ELSE if key[1] not in published.get(key[0], {})]

    assert stale == []


def _register_a_page_reader_with_the_alias(server: Any) -> None:
    @server.tool(name="export_page")
    def export_page(topic: tool_params.Topic, page: tool_params.Page) -> str:
        return topic + page


def _register_a_page_reader_with_the_published_name(server: Any) -> None:
    @server.tool(name="export_pages")
    def export_pages(topic: tool_params.Topic, pages: list[str]) -> str:
        return topic + "".join(pages)


@pytest.mark.parametrize(
    ("register", "named"),
    [
        pytest.param(_register_a_page_reader_with_the_alias, "export_page(page)", id="alias"),
        pytest.param(
            _register_a_page_reader_with_the_published_name, "export_pages(pages)", id="name"
        ),
    ],
)
def test_the_census_names_a_registered_unit_that_takes_a_path_and_is_in_neither_list(
    register: Callable[[Any], None], named: str
) -> None:
    server = build_verb_server()
    register(server)

    assert _units_taking_a_path_that_nothing_holds(server) == [named]
