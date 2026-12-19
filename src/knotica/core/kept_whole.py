"""Machine records rewritten whole: keep what this build does not know, refuse what it cannot read.

A writer that rebuilds a record from its own model drops every field a newer build stored, and
one that reads an unparseable record as absent builds a fresh one over it. Both are how a
record is silently reset. This module is the one overlay under every such writer:
:func:`read_for_rewrite` says whether the stored record is absent, readable or unreadable, and
:func:`document` writes the new record's fields over the stored mapping at every nesting level
the model declares.

The overlay works on the stored mapping, not on the model: Pydantic's ``extra="allow"`` would
carry unknown keys too, but it cannot survive a field whose type an older model cannot parse,
and it re-emits a forged key on every model it is set on. Here a key is kept only when the
model declares no field of that name, and the record's own fields always come from the new
record -- so an act that removes a field (``exclude``) removes exactly that field.

Fields are read and written under their own names (no aliases). A list of objects is matched
element by element on the element model's ``KEEP_IDENTITY`` class variable (the name of its
identifying field), or by position when it declares none.
"""

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NoReturn

from pydantic import BaseModel, ValidationError

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.store import VaultStore

_IDENTITY_ATTRIBUTE = "KEEP_IDENTITY"
_REPORTED_FAILURES = 3


@dataclass(frozen=True, slots=True)
class Absent:
    """No record is stored: a writer builds the first one."""


@dataclass(frozen=True, slots=True)
class Parsed[M: BaseModel]:
    """A readable stored record: the model it parsed to and the mapping it was stored as."""

    value: M
    raw: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Unreadable:
    """A stored record this build cannot read: a writer refuses, never builds over it."""

    reason: str


type Stored[M: BaseModel] = Absent | Parsed[M] | Unreadable


def read_for_rewrite[M: BaseModel](store: VaultStore, path: str, model: type[M]) -> Stored[M]:
    """The record at ``path`` as a writer that is about to rewrite it must see it.

    Only a path that holds nothing is ``Absent``. Text that is not JSON, JSON that is not an
    object, a ``schema_version`` the model does not know and a known field of the wrong type
    are all ``Unreadable``; the reason names the fields that failed and never a stored value.
    """
    try:
        text = store.read_text(path)
    except FileNotFoundError:
        return Absent()
    except (OSError, UnicodeDecodeError) as error:
        return Unreadable(f"it cannot be read as text ({type(error).__name__})")
    try:
        raw = json.loads(text)
    except ValueError:
        return Unreadable("it is not JSON")
    if not isinstance(raw, dict):
        return Unreadable("it is not a JSON object")
    try:
        value = model.model_validate_json(text)
    except ValidationError as error:
        return Unreadable(f"this build cannot read these fields: {_failures(error)}")
    return Parsed(value=value, raw=raw)


def document[M: BaseModel](
    stored: Absent | Parsed[M], new: M, *, exclude: set[str] | None = None
) -> str:
    """The text to store for ``new``: its JSON with every key the stored record held that the model does not know.

    ``exclude`` names top-level fields the act leaves out of the record; no stored key
    brings one back, because the stored value of a known field is never carried.
    """
    dumped = new.model_dump(mode="json", exclude=exclude)
    body = dumped if isinstance(stored, Absent) else _overlay(stored.raw, new, dumped)
    return json.dumps(body, ensure_ascii=False, indent=2) + "\n"


def record_unreadable(path: str, reason: str) -> NoReturn:
    """Refuse the rewrite of the unreadable record at ``path``; nothing was written."""
    raise KnoticaError(
        ErrorCode.RECORD_UNREADABLE,
        f"Rewriting {path} failed because {reason}; nothing was written and the record"
        " is as it was.",
        fix=f"Restore {path} from the vault's history, or remove it by hand, then call again.",
    )


def _failures(error: ValidationError) -> str:
    reported = error.errors(include_input=False, include_url=False)[:_REPORTED_FAILURES]
    return ", ".join(
        f"{'.'.join(str(part) for part in failure['loc']) or 'the record'} ({failure['type']})"
        for failure in reported
    )


def _overlay(stored: Mapping[str, Any], node: Any, dumped: dict[str, Any]) -> dict[str, Any]:
    """``dumped`` with each nested value overlaid, then the stored keys ``node`` has no field for."""
    fields = _field_names(node)
    kept = {
        name: _carry(stored.get(name), getattr(node, name), value) if name in fields else value
        for name, value in dumped.items()
    }
    unknown = {key: value for key, value in stored.items() if key not in fields and key not in kept}
    return {**kept, **unknown}


def _carry(stored: Any, value: Any, dumped: Any) -> Any:
    """``dumped`` for one field, with the stored object's or list's unknown keys put back."""
    if _is_node(value) and isinstance(stored, Mapping):
        return _overlay(stored, value, dumped)
    if isinstance(value, list | tuple) and isinstance(stored, list):
        return [
            _carry(_stored_element(stored, position, element), element, dumped_element)
            for position, (element, dumped_element) in enumerate(zip(value, dumped, strict=True))
        ]
    return dumped


def _stored_element(stored: list[Any], position: int, element: Any) -> Any:
    """The stored list element ``element`` replaces: same identity when declared, else same position."""
    identity = getattr(type(element), _IDENTITY_ATTRIBUTE, None)
    if identity is None:
        return stored[position] if position < len(stored) else None
    wanted = getattr(element, identity)
    return next(
        (item for item in stored if isinstance(item, Mapping) and item.get(identity) == wanted),
        None,
    )


def _is_node(value: Any) -> bool:
    return isinstance(value, BaseModel) or (
        dataclasses.is_dataclass(value) and not isinstance(value, type)
    )


def _field_names(node: Any) -> frozenset[str]:
    if isinstance(node, BaseModel):
        return frozenset(type(node).model_fields)
    return frozenset(field.name for field in dataclasses.fields(node))
