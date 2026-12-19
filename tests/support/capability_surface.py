"""The surface knotica offers, read the way a client reads it, to compare with the classification.

The live side of the completeness checks: which units of work a running server offers, and
through which published tool each is reached. A unit is never read from the classification
here, so a test that compares the two is comparing two independent sources.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import Any, get_args

from knotica.cli import LOOP_COMMAND, build_parser, walk_commands
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, decide
from knotica.core.capabilities import (
    ACTION_VERBS,
    CADENCE_CHANGE,
    CADENCE_READ,
    CLASSIFICATION,
    UNATTENDED_APPLY,
    UNATTENDED_PLAN,
    WATCH_MODE,
    CommandUnit,
    McpUnit,
    Unit,
    census_name,
)
from knotica.core.principal import Principal, PrincipalKind, Surface
from knotica.core.process_model import LANES
from knotica.mcp_server.tools_dispatch_lane_common import lane_actions, verb_actions

#: The parameters a tool publishes to let a caller say who it is.
DECLARATION_PARAMETERS = frozenset({"principal_kind", "principal_id", "principal_surface"})

#: The actions whose arguments select between acts of different classes, with their forms.
_FORMS: Mapping[tuple[str, str], tuple[str, ...]] = MappingProxyType(
    {
        ("loop", "cadence"): (CADENCE_READ, CADENCE_CHANGE),
        ("vault_health", "unattended"): (UNATTENDED_PLAN, UNATTENDED_APPLY),
    }
)

#: The flags that declare who is acting; a command a kind is refused must offer both.
DECLARATION_FLAGS = frozenset({"--principal-kind", "--principal-id"})

#: The loop's hidden flag that supplies the pass's reading, spelled here rather than imported.
_SUPPLIED_READING_FLAG = "--fake-scalar"

#: The commands whose parser offers a mode, each mode named by the flags that must all be offered.
#: A mode's spelling is its flags, as the classification spells it; read from the parser alone.
_MODED_COMMANDS: Mapping[str, tuple[tuple[str, ...], ...]] = MappingProxyType(
    {
        "improve eval": (
            ("--repeats",),
            ("--canary", "--bootstrap"),
            ("--canary",),
            ("--canary", "--repeats"),
        ),
        "improve freeze": (("--canary",),),
        "tend doctor unattended": (("--apply",),),
    }
)

#: A lane tool is the router of the units it offers; ``home`` is a unit of its own.
_LANE_TOOLS = frozenset(LANES) - {"home"}


def published_tools(server: Any) -> Mapping[str, frozenset[str]]:
    """Each tool ``server`` publishes, with the names of the parameters it accepts."""
    # `_tool_manager` rather than a client session: callers run inside event loops.
    return MappingProxyType(
        {
            tool.name: frozenset(tool.parameters.get("properties", {}))
            for tool in server._tool_manager.list_tools()  # noqa: SLF001
        }
    )


def _units_of(verb: str) -> Iterator[McpUnit]:
    """The units a verb offers: itself, each of its actions, each form of an action that has forms."""
    if verb not in ACTION_VERBS:
        yield McpUnit(verb)
        return
    for action in verb_actions(verb):
        forms = _FORMS.get((verb, action))
        if forms is None:
            yield McpUnit(verb, action)
        else:
            yield from (McpUnit(verb, action, form) for form in forms)


def mcp_offerings(server: Any) -> Mapping[McpUnit, tuple[str, ...]]:
    """Each unit the server offers, with the published tools a client reaches it through."""
    offered: dict[McpUnit, list[str]] = {}
    for tool in published_tools(server):
        verbs = lane_actions(tool) if tool in _LANE_TOOLS else (tool,)
        for unit in (unit for verb in verbs for unit in _units_of(verb)):
            offered.setdefault(unit, []).append(tool)
    return MappingProxyType({unit: tuple(tools) for unit, tools in offered.items()})


def live_mcp_units(server: Any) -> frozenset[McpUnit]:
    """Every unit ``server`` offers over MCP: published tools that are not lanes, and lane verbs."""
    return frozenset(mcp_offerings(server))


def classified_mcp_units() -> frozenset[McpUnit]:
    """The units of the classification that belong to the MCP surface."""
    return frozenset(unit for unit in CLASSIFICATION if isinstance(unit, McpUnit))


def surface_disagreements(live: Iterable[Unit], classified: Iterable[Unit]) -> list[str]:
    """One line per unit that is on one side only, each naming the unit by its census spelling."""
    live_set, classified_set = frozenset(live), frozenset(classified)
    return [
        f"{census_name(unit)}: offered on the live surface, with no class in the classification"
        for unit in sorted(live_set - classified_set, key=census_name)
    ] + [
        f"{census_name(unit)}: classified, but nothing on the live surface offers it"
        for unit in sorted(classified_set - live_set, key=census_name)
    ]


def undeclared_entry_points(server: Any, policy: Policy = SHIPPED_POLICY) -> list[str]:
    """One line per (unit, tool) where a kind is refused the unit but the tool lacks the declaration.

    A refusal is only fair to a caller that could have said who it is, so every published
    tool that offers a refusable unit must publish the declaration. Decided by
    :func:`~knotica.core.access.decide`, so the rule lives in one place.
    """
    tools = published_tools(server)
    problems: list[str] = []
    for unit, entry_points in mcp_offerings(server).items():
        refused = [kind for kind in get_args(PrincipalKind) if _refuses(unit, kind, policy)]
        if not refused:
            continue
        problems.extend(
            f"{census_name(unit)}: refused to {', '.join(refused)}, but {tool} does not publish "
            "the declaration"
            for tool in entry_points
            if not DECLARATION_PARAMETERS <= tools[tool]
        )
    return sorted(problems)


def _refuses(unit: Unit, kind: PrincipalKind, policy: Policy) -> bool:
    surface: Surface = "cli" if isinstance(unit, CommandUnit) else "mcp"
    return decide(AccessRequest(unit, Principal(kind, "probe", surface)), policy) is not None


def _option_strings(parser: argparse.ArgumentParser) -> frozenset[str]:
    return frozenset(flag for action in parser._actions for flag in action.option_strings)  # noqa: SLF001


def _mode_flags(loop_parser: argparse.ArgumentParser) -> frozenset[str]:
    """The loop's mode flags: those of its mutually exclusive group, and the supplied reading.

    The supplied reading sits outside the group (it combines with ``--once``) yet names a unit of
    its own, so it is a mode wherever the parser offers it.
    """
    grouped = frozenset(
        flag
        for group in loop_parser._mutually_exclusive_groups  # noqa: SLF001
        for action in group._group_actions  # noqa: SLF001
        for flag in action.option_strings
        if flag.startswith("--")
    )
    return grouped | (_option_strings(loop_parser) & {_SUPPLIED_READING_FLAG})


def command_parsers(
    root: argparse.ArgumentParser | None = None,
) -> Mapping[str, argparse.ArgumentParser]:
    """Each command parser of the live tree, by command path; built fresh unless given."""
    return MappingProxyType(dict(walk_commands(root or build_parser()[0])))


def live_commands(root: argparse.ArgumentParser | None = None) -> frozenset[CommandUnit]:
    """Every unit the command line offers: each parser, plus a unit per loop, eval or freeze mode."""
    parsers = command_parsers(root)
    units: set[CommandUnit] = set()
    for path, parser in parsers.items():
        if path == LOOP_COMMAND:
            units.update(CommandUnit(path, mode) for mode in _mode_flags(parser) | {WATCH_MODE})
            continue
        units.add(CommandUnit(path))
        offered = _option_strings(parser)
        units.update(
            CommandUnit(path, " ".join(flags))
            for flags in _MODED_COMMANDS.get(path, ())
            if offered.issuperset(flags)
        )
    return frozenset(units)


def classified_commands() -> frozenset[CommandUnit]:
    """The units of the classification that belong to the command line."""
    return frozenset(unit for unit in CLASSIFICATION if isinstance(unit, CommandUnit))


def undeclared_commands(
    root: argparse.ArgumentParser | None = None, policy: Policy = SHIPPED_POLICY
) -> list[str]:
    """One line per command where a kind is refused a unit but the command lacks a declaration flag."""
    parsers = command_parsers(root)
    problems: list[str] = []
    for unit in live_commands(root):
        refused = [kind for kind in get_args(PrincipalKind) if _refuses(unit, kind, policy)]
        missing = DECLARATION_FLAGS - _option_strings(parsers[unit.command])
        if refused and missing:
            problems.append(
                f"{census_name(unit)}: refused to {', '.join(refused)}, but it does not offer "
                f"{', '.join(sorted(missing))}"
            )
    return sorted(problems)
