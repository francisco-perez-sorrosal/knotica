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

**It is also the one edge of the access decision.** The call is the unit of work, so the
decision is taken here, before any handler runs: a refusal comes before the vault is
resolved, a lock is taken, a client is built or a nonce is minted. A refusal is recorded
like every other answer, so the record is the honest one -- ``denied``. Only ``event="dispatch"`` records originate here. The ``rejected`` and
``two_phase`` events stay with the handlers that raise them — they carry
diagnostics (``valid_actions``, the billing ``phase``) that this layer cannot see,
and they are distinct events, so a dispatcher that emits one still emits exactly
one ``dispatch`` record.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ContentBlock

from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, decide
from knotica.core.capabilities import (
    CADENCE_CHANGE,
    CADENCE_READ,
    UNATTENDED_APPLY,
    UNATTENDED_PLAN,
    McpUnit,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.process_model import LANES
from knotica.mcp_server import envelope
from knotica.mcp_server.dispatch_telemetry import ROUTING_ERROR, ROUTING_OK, record_dispatch
from knotica.mcp_server.tools_dispatch_lane_common import (
    published_actions,
    route,
    verb_handler,
)
from knotica.mcp_server.tools_dispatch_vault_health import names_a_plan
from knotica.mcp_server.tools_vault import CADENCE_CHANGE_ARGUMENTS
from knotica.mcp_server.vault_ctx import resolve_principal

__all__ = ["RecordingServer", "unit_of"]

_HOME = "home"
_SELECTOR = "action"
#: A lane renames the action parameter of the verb it routes to, so two verbs' actions never collide.
_OWN_ACTION_SUFFIX = "_action"
_CADENCE = ("loop", "cadence")
_UNATTENDED = ("vault_health", "unattended")
#: The three parameters a caller declares itself with, in the order ``resolve_principal`` takes them.
_DECLARATION = ("principal_kind", "principal_id", "principal_surface")


class RecordingServer(FastMCP):
    """A ``FastMCP`` that decides access, then records one dispatch per tool call."""

    def __init__(self, *args: Any, policy: Policy = SHIPPED_POLICY, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._policy = policy

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> Sequence[ContentBlock] | dict[str, Any]:
        """Answer at the edge when the call is malformed or refused, else dispatch and record.

        A raise is recorded as ``error`` and re-raised unchanged: a tool that
        raises has still been *selected*, and dropping the record would make the
        instrument quietest exactly when something is wrong.
        """
        answer = self._edge_answer(name, arguments)
        if answer is not None:
            _record(name, arguments, _outcome_of(answer))
            # Tools return a CallToolResult too; FastMCP's own annotation just does not say so.
            return cast("dict[str, Any]", answer)
        try:
            result = await super().call_tool(name, arguments)
        except Exception:
            _record(name, arguments, ROUTING_ERROR)
            raise
        _record(name, arguments, _outcome_of(result))
        return result

    def _edge_answer(self, name: str, arguments: Mapping[str, Any]) -> CallToolResult | None:
        """The result that ends the call before any handler runs, or ``None`` to dispatch it.

        A name this server does not publish, and a call that names no unit (an action
        a tool does not offer), are left to the dispatch that answers them today.
        Anything else is decided here, a unit with no class included: a malformed
        declaration is an ``INVALID_ARGUMENT``, a refusal is ``ACCESS_DENIED``.
        """
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            return None
        unit = unit_of(name, arguments, tool.fn)
        if unit is None:
            return None
        try:
            principal = resolve_principal(*(_declared(arguments, key) for key in _DECLARATION))
        except KnoticaError as error:
            return envelope.error_envelope(error)
        request = AccessRequest(
            unit, principal, _text(arguments.get("vault")), _text(arguments.get("topic"))
        )
        refusal = decide(request, self._policy)
        if refusal is None:
            return None
        return envelope.error_envelope(
            KnoticaError(
                ErrorCode.ACCESS_DENIED, refusal.message(name), refusal.fix, retryable=False
            )
        )


def unit_of(
    tool_name: str,
    arguments: Mapping[str, Any],
    handler: Callable[..., Any] | None = None,
) -> McpUnit | None:
    """The unit of work a call names, whether or not the classification holds it.

    ``None`` is only for a call that names no unit: a lane action the lane does not route,
    or an action its verb does not offer -- each is answered by the dispatch that answers
    it today. A tool no handler is known for is a flat unit, refused unless classed; the
    server answers a name it does not publish before it asks. A unit with no class is *named* here so that
    :func:`~knotica.core.access.decide` refuses it; dropping it would delegate the call.

    A lane tool is never a unit: a call through it is the unit it routes to, found by
    the same :func:`route` the dispatcher runs, so the two cannot disagree. ``home`` is
    a unit of its own and takes no arguments. Whether a verb takes actions, and which, is
    read from its live handler -- ``handler`` for a tool the server publishes, else the
    one the lanes route to -- and a verb with actions reads its action from
    ``<verb>_action`` through a lane and from ``action`` when published flat.
    """
    if tool_name == _HOME:
        return McpUnit(_HOME)
    if tool_name not in LANES:
        live = handler if handler is not None else verb_handler(tool_name)
        return _unit_of_verb(tool_name, arguments, _SELECTOR, live)
    verb = route(tool_name, arguments)
    if verb is None:
        return None
    return _unit_of_verb(verb, arguments, f"{verb}{_OWN_ACTION_SUFFIX}", verb_handler(verb))


def _unit_of_verb(
    verb: str,
    arguments: Mapping[str, Any],
    action_key: str,
    handler: Callable[..., Any] | None,
) -> McpUnit | None:
    actions = published_actions(handler) if handler is not None else None
    if actions is None:
        return McpUnit(verb)
    # Normalised as every dispatcher does before it compares against its actions.
    raw = arguments.get(action_key)
    action = raw.strip().lower() if isinstance(raw, str) else ""
    if action not in actions:
        return None
    form_of = _FORM_OF.get((verb, action))
    return McpUnit(verb, action, form_of(arguments) if form_of is not None else None)


def _cadence_form(arguments: Mapping[str, Any]) -> str:
    """``change`` when any argument that writes the cadence is set, else ``read``."""
    changes = any(arguments.get(name) is not None for name in CADENCE_CHANGE_ARGUMENTS)
    return CADENCE_CHANGE if changes else CADENCE_READ


def _unattended_form(arguments: Mapping[str, Any]) -> str:
    """``apply`` when the call names a plan, else ``plan``."""
    return UNATTENDED_APPLY if names_a_plan(arguments.get("plan_id")) else UNATTENDED_PLAN


#: The actions whose arguments select the act, each with how the form is read from them.
_FORM_OF: Mapping[tuple[str, str], Callable[[Mapping[str, Any]], str]] = {
    _CADENCE: _cadence_form,
    _UNATTENDED: _unattended_form,
}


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


def _declared(arguments: Mapping[str, Any], key: str) -> str:
    """A declaration parameter exactly as the caller passed it; ``""`` when absent or not text.

    Not trimmed: the handler receives the raw value, and the edge must judge the same one.
    """
    value = arguments.get(key)
    return value if isinstance(value, str) else ""


def _text(value: Any) -> str:
    """A trimmed string field, or ``""`` when the caller passed none."""
    return value.strip() if isinstance(value, str) else ""
