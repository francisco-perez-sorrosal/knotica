"""What holds a unit that takes a path to the one seam, and what holds the eight units themselves.

``test_named_path_readers.NAMED_PATH_READERS`` is the tuple of units that read a path
something else names. Two checks keep it whole:

* the coverage of the rule: each of its eight units is a row of the tuple or has tests of
  its own named below (the metadata tree and the export cannot be rows: their oracle is
  not "the reply for a name that never existed"), so a unit dropped or renamed fails by name;
* the census: every verb the server registers that publishes a path-naming parameter is in
  exactly one of three places -- a row of the tuple, ``REFUSE_A_DOT_SEGMENT_BY_NAME`` (each
  entry shown to refuse a dot segment at the published tool), or ``MEANS_SOMETHING_ELSE``
  (each entry with what the parameter does mean). A parameter is path-naming when its name
  has ``page``, ``pages``, ``path``, ``paths`` or ``target`` as a word, or when the
  description of the ``Page`` alias of ``tool_params`` appears anywhere in its schema (the
  items of a list and the branches of an optional included). A lane dispatcher is a
  projection of its verbs, so its parameters are read through them.

What the census cannot see, so that the tuple and review hold it:

* a parameter that names a path under a name and a type the rule does not catch (a
  ``str`` called ``source`` or ``filename``), and a second path alias added to ``tool_params``;
* a page name that arrives as stored data and not as a parameter: the loop's fault
  classifier tests the existence of the pages a golden set cites;
* a unit that is only a command, not an MCP tool: ``tend okf export`` is held by its own
  tests, not by this census, which reads the MCP surface;
* a link inside a page body (the export's attachments);
* a new action of a dispatcher the tuple already holds: the census is as fine as a
  registered tool.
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
from knotica.mcp_server import tool_params
from support.dispatch import build_verb_server, call_tool, list_tools
from support.named_path_world import HIDDEN, HIDDEN_TEXT, TOPIC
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

#: A parameter names a path when a word of its name is one of these, or when it carries the
#: description of one of these aliases; the aliases are named here, their text is read from them.
PATH_NAME_WORDS = ("page", "pages", "path", "paths", "target")
PATH_ALIASES = (tool_params.Page,)

#: Parameters the rule catches that name no page and read none, each with what it does mean.
MEANS_SOMETHING_ELSE: Mapping[tuple[str, str], str] = {
    ("vault", "path"): "the filesystem path of the vault repository to register, not a name in it",
    ("datasets", "target"): "how many examples a bootstrap aims for",
    ("notes", "target"): "which of three sets a promotion writes into: the training set, a filed "
    "gap or the held-out golden set",
    ("curate_example", "pages_used"): "the pages that grounded the answer, recorded verbatim in "
    "the training example; the unit reads no page by it",
    ("vault_health", "paths_json"): "the dirty paths of the work tree a repair restores to HEAD, "
    "matched as strings against git's own list of dirty paths; the unit reads no page by it",
}

TEMPLATE_TOPIC = "agentic-systems"
HIDDEN_PAGE = HIDDEN.removeprefix(f"{TOPIC}/")
DOT_SEGMENT = "dot-prefixed segments"


@dataclass(frozen=True)
class Refusal:
    """A unit that already refuses a name with a dot segment, and the call that shows it."""

    reason: str
    arguments: Mapping[str, Any]


#: Each refuses a dot segment written in a page name, whether the name is then read, listed,
#: written or tested for existence; a folder link on the way is followed, as ``read_page``
#: follows it by design.
REFUSE_A_DOT_SEGMENT_BY_NAME: Mapping[str, Refusal] = {
    "read_page": Refusal(
        "it normalises the name first, and a dot segment raises", {"page": HIDDEN_PAGE}
    ),
    "list_links": Refusal(
        "it reads the page through the same door as read_page", {"page": HIDDEN_PAGE}
    ),
    "write_page": Refusal(
        "its page target is normalised before anything is written",
        {"page": HIDDEN_PAGE, "content": "content", "summary": "summary"},
    ),
    "gap_report": Refusal(
        "the existence test of its reference pages builds the page's path through the same normalisation",
        {"question": "What does the hidden page hold?", "reference_pages": [HIDDEN_PAGE]},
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


def _path_descriptions() -> list[str]:
    return [get_args(alias)[1].description for alias in PATH_ALIASES]


def _carries_a_description(schema: Any, descriptions: Sequence[str]) -> bool:
    """Whether a description of ``descriptions`` appears anywhere in ``schema``."""
    if isinstance(schema, Mapping):
        return schema.get("description") in descriptions or any(
            _carries_a_description(value, descriptions) for value in schema.values()
        )
    if isinstance(schema, list):
        return any(_carries_a_description(item, descriptions) for item in schema)
    return False


def _looks_like_a_path(name: str, schema: Mapping[str, Any]) -> bool:
    return any(word in PATH_NAME_WORDS for word in name.split("_")) or _carries_a_description(
        schema, _path_descriptions()
    )


def _units_taking_a_path_that_nothing_holds(server: Any) -> list[str]:
    """``unit(parameter)`` of each path-naming parameter that is in none of the three places."""
    held = {_unit_of(row).split(".")[0] for row in readers.NAMED_PATH_READERS}
    held |= set(REFUSE_A_DOT_SEGMENT_BY_NAME)
    return [
        f"{unit}({name})"
        for unit, parameters in sorted(_published_parameters(server).items())
        if unit not in held
        for name, schema in parameters.items()
        if (unit, name) not in MEANS_SOMETHING_ELSE and _looks_like_a_path(name, schema)
    ]


def test_every_parameter_that_names_a_path_is_held_by_a_row_a_refusal_or_a_declared_meaning() -> (
    None
):
    assert _units_taking_a_path_that_nothing_holds(build_verb_server()) == []


def _text_of(result: Any) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content)


@pytest.fixture
def hidden_file(vault_config: Path, template_vault: Path) -> Path:
    """A page-shaped file in a dot folder of the configured vault's topic."""
    path = template_vault / TEMPLATE_TOPIC / HIDDEN_PAGE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HIDDEN_TEXT, encoding="utf-8")
    return path


@pytest.mark.parametrize("unit", REFUSE_A_DOT_SEGMENT_BY_NAME)
def test_a_unit_declared_to_refuse_a_dot_segment_by_name_refuses_it_at_the_published_tool(
    unit: str, hidden_file: Path
) -> None:
    arguments = {"topic": TEMPLATE_TOPIC, **REFUSE_A_DOT_SEGMENT_BY_NAME[unit].arguments}

    result = call_tool(build_verb_server(), unit, arguments)

    assert result.isError is True
    assert DOT_SEGMENT in _text_of(result)
    assert HIDDEN_TEXT.strip() not in _text_of(result)
    assert hidden_file.read_text(encoding="utf-8") == HIDDEN_TEXT


def test_each_declaration_of_a_parameter_that_means_something_else_names_one_the_rule_catches() -> (
    None
):
    published = _published_parameters(build_verb_server())

    stale = [
        (unit, name)
        for unit, name in MEANS_SOMETHING_ELSE
        if name not in published.get(unit, {})
        or not _looks_like_a_path(name, published[unit][name])
    ]

    assert stale == []


def _takes_the_alias(topic: tool_params.Topic, page: tool_params.Page) -> str:
    return topic + page


def _takes_a_list_of_the_alias(topic: tool_params.Topic, sources: list[tool_params.Page]) -> str:
    return topic + "".join(sources)


def _takes_an_optional_alias(
    topic: tool_params.Topic, other: tool_params.Page | None = None
) -> str:
    return topic + (other or "")


def _takes_pages(topic: tool_params.Topic, pages: list[str]) -> str:
    return topic + "".join(pages)


def _takes_paths(topic: tool_params.Topic, paths: list[str]) -> str:
    return topic + "".join(paths)


def _takes_pages_under_a_longer_name(topic: tool_params.Topic, pages_cited: list[str]) -> str:
    return topic + "".join(pages_cited)


INTRUDER = "intruder"


@pytest.mark.parametrize(
    ("handler", "parameter"),
    [
        pytest.param(_takes_the_alias, "page", id="the-alias"),
        pytest.param(_takes_a_list_of_the_alias, "sources", id="a-list-of-the-alias"),
        pytest.param(_takes_an_optional_alias, "other", id="an-optional-alias"),
        pytest.param(_takes_pages, "pages", id="pages"),
        pytest.param(_takes_paths, "paths", id="a-list-of-strings-named-paths"),
        pytest.param(_takes_pages_under_a_longer_name, "pages_cited", id="pages-in-a-longer-name"),
    ],
)
def test_the_census_names_a_registered_unit_that_takes_a_path_and_is_in_none_of_the_places(
    handler: Callable[..., str], parameter: str
) -> None:
    server = build_verb_server()
    server.tool(name=INTRUDER)(handler)

    assert _units_taking_a_path_that_nothing_holds(server) == [f"{INTRUDER}({parameter})"]
