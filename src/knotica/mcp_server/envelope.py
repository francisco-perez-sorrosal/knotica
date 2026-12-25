"""Tool-result formatting -- every outcome rides IN the result, never as an exception.

The MCP adapter must let the model *see* actionable text: a success is the read
payload (optionally with warnings); a failure is the ``{"error": {...}}`` object
from the shared error contract. This layer renders both shapes and maps the
core read layer's typed lookup exceptions onto the enum codes the model branches
on -- so a missing topic, a missing page, or a stale search cursor surface as
structured data, never a transport-level traceback.

Success and failure are distinguished exactly as :mod:`knotica.core.errors`
defines it: the presence of an ``error`` key means failure; its absence means
success. A success is a plain dict -- FastMCP serializes it and leaves
``isError=False``. A failure is returned as an explicit
:class:`~mcp.types.CallToolResult` with ``isError=True``: that is the
MCP-idiomatic in-band tool-error signal (exactly what "errors in result content,
never transport exceptions" means), and it stops a client mistaking, say, a
``NOT_CONFIGURED`` envelope for success. The structured ``{code, message, fix,
retryable}`` object rides in both ``structuredContent`` and the JSON text
content so every client shape can read it.
"""

import json
from collections.abc import Mapping
from typing import Any

from mcp.types import CallToolResult, TextContent

from knotica.core.errors import (
    ErrorCode,
    KnoticaError,
    NotConfiguredCause,
    err,
    ok,
    transport_safe,
)
from knotica.core.page import PageNotFoundError, TopicNotFoundError
from knotica.mcp_server.running_build import RUNNING_BUILD
from knotica.search import InvalidCursorError


#: The key, in a tool result's protocol metadata, of the answering server's build.
#: It rides beside the payload and never in it: no answer changes shape, a client that
#: shows its model only the content shows it none of this, and the dashboard reads it
#: from whatever it already asked.
SERVER_BUILD_META_KEY = "knotica/server"


def _result_meta() -> dict[str, Any]:
    return {SERVER_BUILD_META_KEY: RUNNING_BUILD.as_payload()}


def read_ok(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Render a successful read as a success envelope dict (reads carry no warnings)."""
    return ok(payload)


def success_result(payload: Mapping[str, Any]) -> CallToolResult:
    """Wrap a success envelope as an ``isError=False`` tool result.

    Mirrors :func:`_error_result` so every tool returns a uniform
    :class:`~mcp.types.CallToolResult` (FastMCP forbids a ``dict | CallToolResult``
    union return annotation). The payload rides in ``structuredContent`` and,
    mirrored, in the JSON text content -- a success is distinguished from a
    failure exactly by the absence of an ``error`` key and ``isError=False``.
    Text no UTF-8 stream can carry is written out as its escape first
    (:func:`~knotica.core.errors.transport_safe`), so both forms carry the same text.
    """
    envelope = transport_safe(payload)
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(envelope))],
        structuredContent=envelope,
        isError=False,
        _meta=_result_meta(),
    )


def error_envelope(error: KnoticaError) -> CallToolResult:
    """Render a raised :class:`KnoticaError` (e.g. ``NOT_CONFIGURED``) as a failure result."""
    return _error_result(error.envelope())


def error_with_fields(failure: Mapping[str, Any]) -> CallToolResult:
    """Render a failure envelope that carries named fields beside its ``error`` as a failure result.

    An operation that stops part-way answers what it did next to why it stopped
    (``{"error": {...}, "done": [...], ...}``). Rendered as a success that payload
    reads ``isError=False`` while carrying an error; here the whole payload rides
    in ``structuredContent`` and the text with ``isError=True``, so a client reads
    the stop and what was done from the same result.

    Raises:
        ValueError: ``failure`` has no ``error`` object -- it is a success, not a failure.
    """
    if not isinstance(failure.get("error"), dict):
        raise ValueError("error_with_fields needs a payload carrying an 'error' object")
    return _error_result(dict(failure))


def map_read_exception(exc: Exception) -> CallToolResult:
    """Map a core read exception to its ``isError=True`` failure result.

    ``KnoticaError`` already carries a code (e.g. ``NOT_CONFIGURED`` from config
    resolution, or the typed ``NOT_CONFIGURED`` a scoped lint surfaces); the
    read layer's own lookup exceptions map onto the read codes: a missing topic
    directory is ``TOPIC_NOT_FOUND``, a missing page is ``PAGE_NOT_FOUND`` (its
    message already lists nearest matches), and a malformed/stale search cursor
    is ``INVALID_CURSOR``. Anything else is a genuine bug and is re-raised.
    """
    if isinstance(exc, KnoticaError):
        return _error_result(exc.envelope())
    if isinstance(exc, TopicNotFoundError):
        return _error_result(err(ErrorCode.TOPIC_NOT_FOUND, str(exc)))
    if isinstance(exc, PageNotFoundError):
        return _error_result(err(ErrorCode.PAGE_NOT_FOUND, str(exc)))
    if isinstance(exc, InvalidCursorError):
        return _error_result(err(ErrorCode.INVALID_CURSOR, str(exc)))
    raise exc


def map_write_exception(exc: Exception) -> CallToolResult:
    """Map an exception escaping a mutating operation to its failure result.

    The write-side counterpart to :func:`map_read_exception`, and it exists
    because the write path had no equivalent at all: mutating tools rendered
    the envelopes their operations *returned*, but anything an operation
    *raised* went straight out of the tool, where FastMCP stringifies it. The
    result contradicted this module's own contract for exactly one class of
    input -- argument validation. ``write_page`` answered a missing topic with
    a typed ``TOPIC_NOT_FOUND`` and an empty one with the bare text
    ``Error executing tool write_page: Topic must not be empty.`` (td-041).

    ``ValueError`` is the argument-validation signal across ``core``: the
    topic/citation-key guards in :mod:`knotica.core.page`,
    :mod:`knotica.core.schema`, and ``operations.store_source`` all raise it
    for an empty or path-bearing name. It maps to ``INVALID_ARGUMENT``, whose
    published fix -- "Correct the named argument and call again" -- is exactly
    the remediation the raw string could not carry.

    Anything else is re-raised, matching the read side: an unrecognized
    exception is a genuine bug and must not be dressed up as a user error.

    **Ordering hazard if this grows.** ``InvalidCursorError`` subclasses
    ``ValueError``, so any future branch for it must sit *above* the
    ``ValueError`` one or it will silently render as ``INVALID_ARGUMENT``. No
    write path takes a cursor today, which is why no such branch exists yet.
    """
    if isinstance(exc, KnoticaError):
        return _error_result(exc.envelope())
    if isinstance(exc, ValueError):
        return _error_result(err(ErrorCode.INVALID_ARGUMENT, str(exc)))
    raise exc


def raise_if_error(result: Mapping[str, Any]) -> None:
    """Re-raise a returned failure envelope so the adapter renders ``isError=True``.

    Operations that return their typed failures as envelopes rather than raising
    would otherwise ride back on an ``isError=False`` result and let a client
    mistake, say, a ``TOPIC_NOT_FOUND`` for a success.
    """
    error = result.get("error")
    if not isinstance(error, dict):
        return
    code = ErrorCode(error["code"])
    raise KnoticaError(
        code,
        str(error["message"]),
        fix=str(error["fix"]),
        retryable=bool(error["retryable"]),
        cause=_carried_cause(code, error.get("cause")),
    )


def _carried_cause(code: ErrorCode, cause: object) -> NotConfiguredCause | None:
    """The cause a returned refusal names, or ``None`` for one this build cannot carry.

    A value outside the closed set, or one on any code but ``NOT_CONFIGURED``, reads as a
    refusal that names none: the refusal is raised again as the server's, never turned into
    a mistake of the caller's.
    """
    if code is not ErrorCode.NOT_CONFIGURED or not isinstance(cause, str):
        return None
    return next((known for known in NotConfiguredCause if known.value == cause), None)


def with_deprecation_note(result: CallToolResult, replacement_action: str) -> CallToolResult:
    """Attach a ``deprecation`` note to a success envelope; leave a failure untouched.

    Used by a lane dispatcher when a caller's action string has been
    superseded by ``replacement_action``: the caller still gets the
    replacement's correct payload, plus a note naming what to pass next time.
    A failure envelope is returned unchanged -- its own ``fix=`` is already
    the actionable next step, and a deprecation note would only compete with it.
    """
    if result.isError or result.structuredContent is None:
        return result
    payload = dict(result.structuredContent)
    payload["deprecation"] = (
        f"This action has been superseded by {replacement_action!r}; call it with "
        f"action={replacement_action!r} instead."
    )
    return success_result(payload)


def with_next_stage(result: CallToolResult, next_step: Mapping[str, Any] | None) -> CallToolResult:
    """Attach a ``next_stage`` block to a success envelope; leave a failure untouched.

    The success-side counterpart to the ``fix`` an error envelope carries. A
    failure is returned unchanged for the same reason
    :func:`with_deprecation_note` leaves it alone: its ``fix=`` is already the
    one actionable next step, and a second "what next" would compete with it.
    ``next_step`` of ``None`` -- a read, which advanced nothing -- adds nothing
    rather than claiming a transition that did not happen.

    The key is ``next_stage``, not ``next``: ``session_status`` already
    publishes a ``next`` of its own (``{actor, do}`` -- per-session human
    guidance, a different shape and a different question). One key carrying two
    incompatible shapes across one surface would force a model to discriminate
    by shape, so the rail position gets a name that says what it is.

    The block itself is projected in :mod:`knotica.mcp_server.lane_next`; this
    function only decides *whether* it rides.
    """
    if next_step is None or result.isError or result.structuredContent is None:
        return result
    return success_result({**result.structuredContent, "next_stage": dict(next_step)})


def _error_result(envelope: dict[str, Any]) -> CallToolResult:
    """Wrap a ``{"error": {...}}`` envelope as an ``isError=True`` tool result.

    The envelope rides in ``structuredContent`` (for clients that read it) and,
    mirrored, in the JSON text content (for clients that read only text) -- the
    model sees the actionable ``{code, message, fix, retryable}`` object either
    way, never a transport-level exception. Its text is made safe for the transport
    first, as :func:`success_result` makes a success's.
    """
    envelope = transport_safe(envelope)
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(envelope))],
        structuredContent=envelope,
        isError=True,
        _meta=_result_meta(),
    )
