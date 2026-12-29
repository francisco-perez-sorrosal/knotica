"""A topic's floors' switch: whether a failed floor refuses a candidate, or only reports.

The switch is the topic's ``.knotica/floors.json``, read at the default branch's tip and never in
the checkout. A topic reads ``on`` for one document alone: version 1 with the state ``on``.
Whatever else stands there, and nothing at all, reads ``off``, so a state this build does not
know never refuses work; :func:`read_switches` keeps the cause for whoever must say it.

This module only reads. The one writer is the person-only ``floors-switch`` operation.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from knotica.core.floors.recorded import SwitchState
from knotica.core.kept_whole import Absent, Parsed, Stored, Unreadable

if TYPE_CHECKING:
    from knotica.core.vcs import VaultVcs

__all__ = ["SCHEMA_VERSION", "SwitchRecord", "floors_switch_path", "read_switches", "state_of"]

SCHEMA_VERSION = 1
_RECORD_FILE = ".knotica/floors.json"


class SwitchRecord(BaseModel):
    """The switch as stored. A field this build does not know parses, and is kept on a rewrite."""

    model_config = ConfigDict(strict=True, frozen=True)

    schema_version: Annotated[StrictInt, Field(ge=SCHEMA_VERSION, le=SCHEMA_VERSION)]
    state: SwitchState


def floors_switch_path(topic: str) -> str:
    """The vault-relative path of ``topic``'s switch."""
    return f"{topic}/{_RECORD_FILE}"


def state_of(stored: Stored[SwitchRecord]) -> SwitchState:
    """What a topic reads as, given what is stored of its switch."""
    return stored.value.state if isinstance(stored, Parsed) else "off"


def read_switches(vcs: VaultVcs, topics: Iterable[str]) -> dict[str, Stored[SwitchRecord]]:
    """What the default branch's tip stores of the switch of each of ``topics``.

    One listing of the tree and one batch of files, however many topics are asked for. Git's own
    failure is a ``GitError``, never a topic that reads ``off``.
    """
    asked = list(dict.fromkeys(topics))
    tree = vcs.tree_entries(vcs.ref_sha(vcs.default_ref()))
    standing = {topic: tree.get(floors_switch_path(topic)) for topic in asked}
    contents = vcs.read_objects(
        entry.object_id for entry in standing.values() if entry is not None and entry.kind == "file"
    )
    read: dict[str, Stored[SwitchRecord]] = {}
    for topic, entry in standing.items():
        if entry is None:
            read[topic] = Absent()
        elif entry.kind != "file":
            read[topic] = Unreadable(f"it is a {entry.kind}")
        else:
            read[topic] = _parsed(contents[entry.object_id])
    return read


def _parsed(content: bytes | None) -> Stored[SwitchRecord]:
    if content is None:
        return Unreadable("git has lost it")
    try:
        return Parsed(SwitchRecord.model_validate_json(content), json.loads(content))
    except ValidationError as error:
        fault = error.errors(include_input=False, include_url=False, include_context=False)[0]
        where = ".".join(map(str, fault["loc"])) or "the file"
        return Unreadable(f"{where} is not as this build reads it ({fault['type']})")
