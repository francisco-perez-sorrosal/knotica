"""The hot layer: a topic's short note that every session reads, capped, stamped and read back.

``<topic>/.knotica/HOT.md`` holds prose of at most ``HARD_LIMIT_BYTES`` UTF-8 bytes, behind a
small server-written stamp (when, and by whom). This one pure module holds the cap, the measure,
the cut and the stamp, so the writer refuses with the same numbers every reader cuts with: the
tool, the command line and the session-start print.

Legal states on disk: absent; a body within the cap, stamped by the writer; a body over the cap
or with no stamp, which a hand edit or a merge can leave. Readers take the last two as they come:
the body is cut at the cap, and an unstamped file has ``written`` of ``None``. The stamp can be
forged by a hand edit; it names a writer, it does not prove one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from knotica.core.principal import Principal, PrincipalError, parse_declaration
from knotica.store import VaultStore

__all__ = [
    "HARD_LIMIT_BYTES",
    "SOFT_LIMIT_BYTES",
    "STAMP_AT_FORMAT",
    "Absent",
    "HotRead",
    "HotStamp",
    "Present",
    "Unreadable",
    "cut",
    "hot_path",
    "measure",
    "read_hot",
    "render_stamped",
    "split_stamp",
]

#: The most a stored body may hold, in UTF-8 bytes; the writer refuses more.
HARD_LIMIT_BYTES = 2048

#: The size past which the writer says the layer is near its cap; success, never a refusal.
SOFT_LIMIT_BYTES = 1536

_LAYER_FILE = ".knotica/HOT.md"
_STAMP_FENCE = "---"
_AT_KEY = "written_at: "
_BY_KEY = "written_by: "
#: How the stamp's time is spelled: in the stored layer, and in every answer that names it.
STAMP_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_FIELD_SEPARATOR = ":"
_STAMP_LINES = 4
_PRINCIPAL_PARTS = 3

UnreadableReason = Literal["not_utf8", "read_failed"]


@dataclass(frozen=True)
class HotStamp:
    """When a layer was written (UTC, to the second) and by whom."""

    at: datetime
    principal: Principal


@dataclass(frozen=True)
class Absent:
    """The topic has no layer."""


@dataclass(frozen=True)
class Present:
    """A layer read: ``body`` cut at the cap when ``size``, the stored body's bytes, exceeds it."""

    body: str
    size: int
    written: HotStamp | None

    @property
    def over_soft_limit(self) -> bool:
        return self.size > SOFT_LIMIT_BYTES

    @property
    def over_limit(self) -> bool:
        return self.size > HARD_LIMIT_BYTES

    @property
    def truncated(self) -> bool:
        """The body shown is a cut of the stored one: exactly when the layer is over its cap."""
        return self.over_limit


@dataclass(frozen=True)
class Unreadable:
    """A layer that exists and cannot be given: not text, or the file system refused."""

    reason: UnreadableReason


HotRead = Absent | Present | Unreadable


def hot_path(topic: str) -> str:
    """The vault-relative path of a topic's layer."""
    return f"{topic}/{_LAYER_FILE}"


def measure(body: str) -> int:
    """The size the cap counts: bytes of UTF-8, of the body without its stamp."""
    return len(body.encode("utf-8"))


def cut(body: str, limit: int) -> str:
    """The longest prefix of ``body`` within ``limit`` bytes that ends at a line boundary.

    A line ending exactly at the limit counts, without its break. A body with no line break
    within the limit cuts to nothing: a boundary is the only place this cuts, which also keeps
    every character whole.
    """
    encoded = body.encode("utf-8")
    if len(encoded) <= limit:
        return body
    room = max(limit, 0)
    last_break = encoded[: room + 1].rfind(b"\n")
    if last_break == -1:
        return ""
    end = last_break + 1 if last_break < room else last_break
    return encoded[:end].decode("utf-8")


def render_stamped(body: str, at: datetime, principal: Principal) -> str:
    """The text stored for ``body``: a two-key front-matter block, then the body as given.

    ``at`` must be timezone-aware; the stamp keeps it in UTC to the second.
    """
    written_at = at.astimezone(UTC).strftime(STAMP_AT_FORMAT)
    written_by = _FIELD_SEPARATOR.join((principal.kind, principal.id, principal.surface))
    return f"{_STAMP_FENCE}\n{_AT_KEY}{written_at}\n{_BY_KEY}{written_by}\n{_STAMP_FENCE}\n{body}"


def split_stamp(text: str) -> tuple[HotStamp | None, str]:
    """The stamp and the body of a stored text; no well-formed stamp leaves the text whole."""
    parts = text.split("\n", _STAMP_LINES)
    if len(parts) <= _STAMP_LINES:
        return None, text
    # An editor that saved the file with CRLF leaves a carriage return on each stamp line.
    fence, at_line, by_line, closing = (line.removesuffix("\r") for line in parts[:_STAMP_LINES])
    body = parts[_STAMP_LINES]
    if fence != _STAMP_FENCE or closing != _STAMP_FENCE:
        return None, text
    stamp = _parse_stamp(at_line, by_line)
    return (stamp, body) if stamp is not None else (None, text)


def read_hot(store: VaultStore, topic: str) -> HotRead:
    """A topic's layer as the store holds it.

    Only the layer's own failures become a state: a missing file is ``Absent``, text that does not
    decode or a path the file system refuses is ``Unreadable``. Anything else is a defect and
    propagates to a caller that guards it.
    """
    try:
        # As stored: the writer compares this body with the text it is given, byte for byte.
        text = store.read_text_as_stored(hot_path(topic))
    except FileNotFoundError:
        return Absent()
    except UnicodeDecodeError:
        return Unreadable("not_utf8")
    except OSError:
        return Unreadable("read_failed")
    written, body = split_stamp(text)
    size = measure(body)
    return Present(body if size <= HARD_LIMIT_BYTES else cut(body, HARD_LIMIT_BYTES), size, written)


def _parse_stamp(at_line: str, by_line: str) -> HotStamp | None:
    if not at_line.startswith(_AT_KEY) or not by_line.startswith(_BY_KEY):
        return None
    try:
        at = datetime.strptime(at_line.removeprefix(_AT_KEY), STAMP_AT_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None
    principal = _parse_principal(by_line.removeprefix(_BY_KEY))
    return HotStamp(at, principal) if principal is not None else None


def _parse_principal(raw: str) -> Principal | None:
    fields = raw.split(_FIELD_SEPARATOR)
    if len(fields) != _PRINCIPAL_PARTS or not all(fields):
        return None
    kind, principal_id, surface = fields
    try:
        return parse_declaration(kind, principal_id, surface=surface)
    except PrincipalError:
        return None
