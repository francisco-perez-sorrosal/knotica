"""One dispatch record per tool invocation, taken where the outcome is known.

``dispatch_telemetry`` is the sink; this is the single place that feeds it. The
server subclasses :class:`~mcp.server.fastmcp.FastMCP` and overrides
``call_tool`` — the one method every tool call passes through, flat and
dispatcher alike — so telemetry coverage is a property of the *server*, not a
line each of ~30 tool modules had to remember.

Three things follow from putting it here, and each was the point:

**Coverage is exhaustive by construction.** A newly registered tool is dispatched
through ``call_tool`` like every other, so it cannot be added without telemetry.
The alternative — a ``record_dispatch`` call inside each tool — is a convention,
and a convention is a thing a future tool forgets. The census test that guards
this asserts a property that the shape already guarantees, which is the right
relationship between a gate and its subject.

**The outcome is honest.** The nine dispatcher call sites this replaces recorded
*above* their handler call, where the terminal result is not yet knowable, so
every record they produced said ``ok`` whatever happened next. Here the handler
has returned, so the record carries the real error code — bucketed by
``record_dispatch`` itself, which accepts a raw knotica code and needs no mapping
table from this module. A baseline made of pre-dispatch records is all-``ok`` and
worth almost nothing; that is the failure this override exists to prevent.

**It is a subclass, not a monkeypatch — and that is load-bearing.**
``FastMCP.__init__`` runs ``_setup_handlers``, which registers the *bound method*
``self.call_tool`` with the low-level server. Assigning ``mcp.call_tool = ...``
after construction therefore rebinds an attribute nothing on the request path
reads: the low-level handler still holds the original. Measured — a patched
attribute intercepted **zero** of the calls a client actually made, while a
subclass intercepted all of them. The failure mode is silent and it flatters a
naive test: a test that calls ``mcp.call_tool(...)`` directly passes, because it
reaches the patched attribute, while production records nothing at all.

Only ``event="dispatch"`` records originate here. The ``rejected`` and
``two_phase`` events stay with the handlers that raise them — they carry
diagnostics (``valid_actions``, the billing ``phase``) that this layer cannot see,
and they are distinct events, so a dispatcher that emits one still emits exactly
one ``dispatch`` record.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ContentBlock

from knotica.core.capabilities import (
    ACTION_VERBS,
    CADENCE_CHANGE,
    CADENCE_READ,
    CLASSIFICATION,
    McpUnit,
)
from knotica.core.process_model import LANES
from knotica.mcp_server.dispatch_telemetry import ROUTING_ERROR, ROUTING_OK, record_dispatch
from knotica.mcp_server.tools_dispatch_lane_common import route
from knotica.mcp_server.tools_vault import CADENCE_CHANGE_ARGUMENTS

__all__ = ["RecordingServer", "unit_of"]

_HOME = "home"
_SELECTOR = "action"
#: A lane renames the action parameter of the verb it routes to, so two verbs' actions never collide.
_OWN_ACTION_SUFFIX = "_action"
_CADENCE = ("loop", "cadence")


class RecordingServer(FastMCP):
    """A ``FastMCP`` that records one dispatch per tool call, after the handler."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> Sequence[ContentBlock] | dict[str, Any]:
        """Dispatch as usual, then record what the call actually did.

        A raise is recorded as ``error`` and re-raised unchanged: a tool that
        raises has still been *selected*, and dropping the record would make the
        instrument quietest exactly when something is wrong.
        """
        try:
            result = await super().call_tool(name, arguments)
        except Exception:
            _record(name, arguments, ROUTING_ERROR)
            raise
        _record(name, arguments, _outcome_of(result))
        return result


def unit_of(tool_name: str, arguments: Mapping[str, Any]) -> McpUnit | None:
    """The unit of work a call names, or ``None`` when it names none the classification holds.

    A lane tool is never a unit: a call through it is the unit it routes to, found by
    the same :func:`route` the dispatcher runs, so the two cannot disagree. ``home`` is
    a unit of its own and takes no arguments. A verb with actions reads its action from
    ``<verb>_action`` through a lane and from ``action`` when published flat.
    """
    if tool_name == _HOME:
        return McpUnit(_HOME)
    if tool_name not in LANES:
        return _unit_of_verb(tool_name, arguments, _SELECTOR)
    verb = route(tool_name, arguments)
    if verb is None:
        return None
    return _unit_of_verb(verb, arguments, f"{verb}{_OWN_ACTION_SUFFIX}")


def _unit_of_verb(verb: str, arguments: Mapping[str, Any], action_key: str) -> McpUnit | None:
    if verb not in ACTION_VERBS:
        unit = McpUnit(verb)
    else:
        # Normalised as every dispatcher does before it compares against its actions.
        raw = arguments.get(action_key)
        action = raw.strip().lower() if isinstance(raw, str) else ""
        form = _cadence_form(arguments) if (verb, action) == _CADENCE else None
        unit = McpUnit(verb, action, form)
    return unit if unit in CLASSIFICATION else None


def _cadence_form(arguments: Mapping[str, Any]) -> str:
    """``change`` when any argument that writes the cadence is set, else ``read``."""
    changes = any(arguments.get(name) is not None for name in CADENCE_CHANGE_ARGUMENTS)
    return CADENCE_CHANGE if changes else CADENCE_READ


def _record(name: str, arguments: Mapping[str, Any] | None, outcome: str) -> None:
    """Emit the one dispatch record for this call.

    Deliberately un-guarded: every field is coerced to ``str`` here, so
    ``json.dumps`` in the sink cannot fail on them, and the sink already swallows
    the write errors that telemetry must never turn into tool failures. Wrapping
    this in a bare ``except`` would only hide a programming error in *this*
    function while claiming the same safety.
    """
    args = arguments or {}
    # A dispatcher carries its own `action`; for a flat tool the tool name IS the
    # action, which keeps `tool`/`action` a uniform pair across the whole surface
    # (they differ iff the tool is a dispatcher).
    action = _text(args.get("action")) or name
    record_dispatch(name, action, _text(args.get("topic")), outcome=outcome)


def _outcome_of(result: object) -> str:
    """The routing outcome carried by a tool result.

    Reads the error *code*, not the ``isError`` flag: ``record_dispatch`` buckets
    a raw knotica code into the closed vocabulary, so an unrecognised code lands
    in ``error`` rather than being silently flattened to it here.
    """
    envelope = _envelope_of(result)
    error = envelope.get("error") if envelope is not None else None
    if isinstance(error, Mapping) and (code := error.get("code")):
        return str(code)
    # No code to read. Fall back to the transport's own verdict rather than
    # assuming success: a failure carrying no structured payload is still a
    # failure, and recording it as `ok` would put back the exact dishonesty this
    # class was built to remove -- silently, and only on the paths that break.
    return ROUTING_ERROR if getattr(result, "isError", False) else ROUTING_OK


def _envelope_of(result: object) -> Mapping[str, Any] | None:
    """The knotica envelope inside a tool result, or ``None`` when it carries none.

    Tools return an explicit ``CallToolResult`` (see ``envelope.py``), but the
    plain-mapping case is handled too so a tool that returns a bare envelope is
    measured rather than silently counted as a success.
    """
    if isinstance(result, CallToolResult):
        structured = result.structuredContent
        return structured if isinstance(structured, Mapping) else None
    if isinstance(result, Mapping):
        return result
    return None


def _text(value: Any) -> str:
    """A trimmed string field, or ``""`` when the caller passed none."""
    return value.strip() if isinstance(value, str) else ""
