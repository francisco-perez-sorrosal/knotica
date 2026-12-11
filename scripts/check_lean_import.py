"""Check that the lean installation (no extra) still serves, and loads only what it declares.

Run it in the interpreter of an environment synced without any extra
(``uv sync --locked --no-dev``). It checks four properties, naming each failure:

* importing ``knotica.mcp_server.server`` works;
* the built server lists every tool of the published surface;
* a tool called on an unconfigured installation answers ``NOT_CONFIGURED``;
* every third-party distribution that importing loaded belongs to the transitive,
  extras-free closure of the base dependencies, so a heavy package cannot arrive
  through an unguarded top-level import.

The call runs under a throwaway home and config directory: nothing of the
developer's, or of the CI runner's, is read or written.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from importlib import metadata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

#: The distributions the package declares; their closure is the allowed set.
BASE_DISTRIBUTIONS = ("mcp", "pydantic")
#: The project itself is not a third-party package.
PROJECT_DISTRIBUTION = "knotica"
EXPECTED_TOOL_COUNT = 21
PROBE_TOOL = "wiki_status"
EXPECTED_CODE = "NOT_CONFIGURED"

_REQUIREMENT = re.compile(r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[(?P<extras>[^\]]*)\])?")
_MARKER_EXTRA = re.compile(r"""\bextra\s*==\s*['"]([^'"]+)['"]""")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="knotica-lean-") as scratch:
        _isolate_from_the_machine(scratch)
        failures = [*_server_failures(), *_closure_failures()]
    for failure in failures:
        print(f"lean-import: {failure}", file=sys.stderr)
    if not failures:
        print("lean-import: ok")
    return 1 if failures else 0


def _isolate_from_the_machine(scratch: str) -> None:
    os.environ["HOME"] = scratch
    os.environ.pop("KNOTICA_CONFIG", None)


# --- the server serves -------------------------------------------------------


def _server_failures() -> list[str]:
    try:
        from knotica.mcp_server import server
    except ImportError as exc:
        return [f"importing knotica.mcp_server.server failed: {exc}"]
    return asyncio.run(_probe(server.build_server()))


async def _probe(built: FastMCP) -> list[str]:
    failures = []
    tools = await built.list_tools()
    if len(tools) != EXPECTED_TOOL_COUNT:
        failures.append(f"the server lists {len(tools)} tools, expected {EXPECTED_TOOL_COUNT}")
    result = await built.call_tool(PROBE_TOOL, {})
    code = _error_code(result)
    if code != EXPECTED_CODE:
        failures.append(f"{PROBE_TOOL} on an unconfigured installation answered {code!r}")
    return failures


def _error_code(result: object) -> object:
    # The tools return a ``CallToolResult``, which the server passes through unchanged.
    structured = getattr(result, "structuredContent", None)
    error = structured.get("error") if isinstance(structured, dict) else None
    return error.get("code") if isinstance(error, dict) else None


# --- nothing outside the declared closure is loaded --------------------------


def _closure_failures() -> list[str]:
    allowed = _declared_closure(BASE_DISTRIBUTIONS)
    offenders = sorted(_loaded_distributions() - allowed - {PROJECT_DISTRIBUTION})
    return [
        f"importing the server loaded {name!r}, outside the closure of "
        f"{', '.join(BASE_DISTRIBUTIONS)}"
        for name in offenders
    ]


def _loaded_distributions() -> set[str]:
    """Distributions that own a top-level module currently loaded."""
    owners = metadata.packages_distributions()
    top_level = {name.split(".")[0] for name in sys.modules}
    third_party = top_level - set(sys.stdlib_module_names) - {"__main__"}
    loaded: set[str] = set()
    for name in third_party:
        loaded.update(_canonical(owner) for owner in owners.get(name, ()))
    return loaded


def _declared_closure(roots: Iterable[str]) -> set[str]:
    """Roots plus everything they require.

    A requirement is followed whenever its marker does not name an extra, so an
    environment marker such as a platform or a Python version never excludes
    anything: the closure is a superset of what any one platform installs. A
    dependency's requested extras (``pyjwt[crypto]``) are followed too, because the
    installer resolves them. The roots' own extras are not: that is the lean claim.
    """
    closure: set[str] = set()
    walked: set[tuple[str, str]] = set()  # (distribution, extra); "" is the base
    pending = [(_canonical(root), "") for root in roots]
    while pending:
        key = pending.pop()
        if key in walked:
            continue
        walked.add(key)
        name, extra = key
        closure.add(name)
        try:
            requirements = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        pending.extend(_followed(requirements, extra))
    return closure


def _followed(requirements: Iterable[str], extra: str) -> list[tuple[str, str]]:
    """The (distribution, extra) pairs a walk of one extra of a distribution follows."""
    followed: list[tuple[str, str]] = []
    for requirement in requirements:
        match = _REQUIREMENT.match(requirement)
        if not match:
            continue
        marker_extras = {_canonical(e) for e in _MARKER_EXTRA.findall(requirement)}
        applies = extra in marker_extras if extra else not marker_extras
        if not applies:
            continue
        name = _canonical(match.group("name"))
        requested = [_canonical(e) for e in re.findall(r"[^\s,]+", match.group("extras") or "")]
        followed.extend((name, wanted) for wanted in ["", *requested])
    return followed


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


if __name__ == "__main__":
    raise SystemExit(main())
