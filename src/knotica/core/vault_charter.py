"""A vault's charter: what the vault covers and which kind it is, in its owner's words.

A vault keeps ``.knotica/charter.json`` at its root, beside its format record, as a topic
keeps its own charter in its machine folder. Only the charter's own act writes it: the merge
guard refuses any merge that would add, change, delete or link it
(:func:`knotica.core.vault_layout.machine_record_kind`, kind ``vault-charter``).

The format level states the shape of :class:`VaultCharter` (``tests/test_format_level.py``
computes it from these fields and the members of :class:`VaultKind`), so a field added or
renamed here moves that digest and must be stated there in the same change.

A draft and a stored record are valid or not the same way: :func:`validate_draft` and
:func:`validate_fields` check the five fields an owner states (:data:`FIELDS`) and answer the
values or every problem, never an exception; :func:`parse` and :func:`read_in` read a stored
record through that validation, so one that breaks a rule reads ``malformed``; :func:`render`
is the one writer of the text, with every field this build does not know kept as it was read.
It shares the topic charter's limits and JSON helpers with :mod:`knotica.core.goals.record`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, get_args

from knotica.core.goals.record import (
    AREA_MAX,
    AREAS_MAX,
    OWNER_WORDS_MAX,
    SCHEMA_VERSION,
    SUMMARY_MAX,
    Absent,
    Malformed,
    Unreadable,
    UtcSecond,
    _dump,
    _get,
    _load_object,
    _need,
    _parse_utc,
    _principal_from,
    _principal_json,
    _unknown,
    _wire_keys,
)
from knotica.core.principal import Principal
from knotica.store import VaultStore

CHARTER_PATH = ".knotica/charter.json"


class VaultKind(StrEnum):
    """Which kind of vault a charter declares; closed, and spelled in lower case only."""

    SUBJECT = "subject"
    PROJECT = "project"
    PERSONAL = "personal"


@dataclass(frozen=True)
class VaultCharter:
    """What a vault covers and leaves out, and who approved it when; unknown fields in ``extra``."""

    schema_version: int
    kind: VaultKind
    summary: str
    covers: tuple[str, ...]
    leaves_out: tuple[str, ...]
    owner_words: str
    approved_at: UtcSecond
    approved_by: Principal
    extra: Mapping[str, object] = field(default_factory=dict)


# --- what a read may find -----------------------------------------------------------------


@dataclass(frozen=True)
class CharterSet:
    """A charter that reads; ``newer`` says a later knotica wrote it, so no writer may touch it."""

    charter: VaultCharter
    newer: bool


VaultCharterRead = CharterSet | Absent | Unreadable


# --- the five fields an owner states, and the rules they are held to ----------------------

FIELDS = ("kind", "summary", "covers", "leaves_out", "owner_words")

ProblemKind = Literal[
    "field_empty",
    "field_too_long",
    "too_many_items",
    "kind_unknown",
    "item_has_line_break",
    "item_repeated",
    "field_unknown",
]
PROBLEM_KINDS: tuple[ProblemKind, ...] = get_args(ProblemKind)

_ENTRY_LIMITS = f"each one line of at most {AREA_MAX} characters, none twice"

RULES: Mapping[str, str] = MappingProxyType(
    {
        "kind": (
            "Exactly one of subject (a field of knowledge), project (one piece of work) "
            "or personal (one person's own), in lower case."
        ),
        "summary": (
            f"One paragraph of at most {SUMMARY_MAX:,} characters: "
            "what the vault is for and when to ask it."
        ),
        "covers": f"1 to {AREAS_MAX} short phrases, {_ENTRY_LIMITS}: the areas the vault answers.",
        "leaves_out": (
            f"0 to {AREAS_MAX} short phrases, {_ENTRY_LIMITS}: "
            "areas a reader might expect here that the vault does not answer."
        ),
        "owner_words": (
            f"The owner's own sentences, verbatim, at most {OWNER_WORDS_MAX:,} characters; "
            "never the client's paraphrase."
        ),
    }
)


@dataclass(frozen=True)
class DraftProblem:
    """One thing wrong with a draft: where it is, what is wrong and how to put it right."""

    kind: ProblemKind
    where: str
    message: str
    fix: str


@dataclass(frozen=True)
class DraftFields:
    """The five fields an owner states, each of them valid."""

    kind: VaultKind
    summary: str
    covers: tuple[str, ...]
    leaves_out: tuple[str, ...]
    owner_words: str


@dataclass(frozen=True)
class Valid:
    fields: DraftFields


@dataclass(frozen=True)
class Invalid:
    """At least one problem, in the order of :data:`FIELDS`, then the keys a draft may not hold."""

    problems: tuple[DraftProblem, ...]


def validate_draft(raw: Mapping[str, object] | None) -> Valid | Invalid:
    """A draft's fields, or every problem with them; ``None`` is a draft with nothing in it.

    Characters are counted in code points, never bytes. A key outside :data:`FIELDS` is a
    problem of the draft alone: a stored record carries such keys through unchanged.
    """
    draft = raw or {}
    checked = validate_fields(draft)
    unknown = tuple(_unknown_key_problem(key) for key in draft if key not in FIELDS)
    if not unknown:
        return checked
    known = checked.problems if isinstance(checked, Invalid) else ()
    return Invalid((*known, *unknown))


def validate_fields(raw: Mapping[str, object]) -> Valid | Invalid:
    """The five fields of ``raw`` held to the rules; every other key is left alone."""
    kind = _kind(raw.get("kind"))
    summary = _text("summary", raw.get("summary"), SUMMARY_MAX)
    covers = _entries("covers", raw.get("covers"), least=1)
    leaves_out = _entries("leaves_out", raw.get("leaves_out", ()), least=0)
    owner_words = _text("owner_words", raw.get("owner_words"), OWNER_WORDS_MAX)
    match kind, summary, covers, leaves_out, owner_words:
        case VaultKind(), str(), tuple(), tuple(), str():
            return Valid(DraftFields(kind, summary, covers, leaves_out, owner_words))
        case _:
            parts = (kind, summary, covers, leaves_out, owner_words)
            return Invalid(tuple(p for part in parts if isinstance(part, list) for p in part))


def _kind(raw: object) -> VaultKind | list[DraftProblem]:
    if raw is None or raw == "":
        return [_empty("kind", "kind is missing", "Give the kind: subject, project or personal.")]
    for kind in VaultKind:
        if kind == raw:
            return kind
    return [
        DraftProblem(
            "kind_unknown",
            "kind",
            f"kind is {raw!r}, which is not one of {', '.join(VaultKind)}",
            "Use subject, project or personal, in lower case.",
        )
    ]


def _text(name: str, raw: object, most: int) -> str | list[DraftProblem]:
    if not isinstance(raw, str) or not raw.strip():
        return [_empty(name, f"{name} is {_lacking(raw)}", f"Give {name} at least one character.")]
    if len(raw) > most:
        return [
            DraftProblem(
                "field_too_long",
                name,
                f"{name} holds {len(raw):,} characters; at most {most:,} are allowed",
                f"Shorten {name} to {most:,} characters or fewer.",
            )
        ]
    return raw


def _entries(name: str, raw: object, *, least: int) -> tuple[str, ...] | list[DraftProblem]:
    if raw is None and least == 0:
        return ()
    if not isinstance(raw, list | tuple):
        return [_empty(name, f"{name} is {_lacking(raw)}", f"Pass {name} as a list of phrases.")]
    problems = [
        *_size_problems(name, raw, least),
        *(p for index, entry in enumerate(raw) for p in _entry_problems(name, index, entry, raw)),
    ]
    return problems or tuple(raw)


def _size_problems(
    name: str, raw: list[object] | tuple[object, ...], least: int
) -> list[DraftProblem]:
    if len(raw) < least:
        return [_empty(name, f"{name} needs at least {least} entry", f"Name at least {least}.")]
    if len(raw) > AREAS_MAX:
        return [
            DraftProblem(
                "too_many_items",
                name,
                f"{name} holds {len(raw)} entries; at most {AREAS_MAX} are allowed",
                f"Keep {AREAS_MAX} or fewer in {name}.",
            )
        ]
    return []


def _entry_problems(
    name: str, index: int, entry: object, siblings: list[object] | tuple[object, ...]
) -> list[DraftProblem]:
    where = f"{name}[{index}]"
    if not isinstance(entry, str) or not entry.strip():
        return [
            _empty(where, f"{where} is {_lacking(entry)}", f"Give {where} a phrase or drop it.")
        ]
    if len(entry) > AREA_MAX:
        return [
            DraftProblem(
                "field_too_long",
                where,
                f"{where} holds {len(entry)} characters; at most {AREA_MAX} are allowed",
                f"Shorten {where} to {AREA_MAX} characters or fewer.",
            )
        ]
    if entry.splitlines() != [entry]:
        return [
            DraftProblem(
                "item_has_line_break",
                where,
                f"{where} runs over more than one line",
                f"Write {where} on one line.",
            )
        ]
    if entry in siblings[:index]:
        return [
            DraftProblem(
                "item_repeated",
                where,
                f"{where} repeats an earlier entry of {name}",
                f"Name each entry of {name} once.",
            )
        ]
    return []


def _unknown_key_problem(key: str) -> DraftProblem:
    return DraftProblem(
        "field_unknown",
        key,
        f"{key} is not a field a draft may hold",
        f"Remove {key}; a draft holds {', '.join(FIELDS)}.",
    )


def _empty(where: str, message: str, fix: str) -> DraftProblem:
    return DraftProblem("field_empty", where, message, fix)


def _lacking(raw: object) -> str:
    if raw is None:
        return "missing"
    return "empty" if isinstance(raw, str) else f"not text but {type(raw).__name__}"


# --- parsing and rendering a stored record ------------------------------------------------


def parse(text: str) -> CharterSet | Unreadable:
    """A stored record's text read once; a record that cannot be trusted reads ``malformed``."""
    try:
        return _charter_set(_load_object(text))
    except (Malformed, RecursionError) as error:
        return Unreadable("malformed", str(error) or "nested too deeply")


def _charter_set(data: dict[str, object]) -> CharterSet:
    match validate_fields(data):
        case Invalid(problems=(first, *_)):
            raise Malformed(f"{first.where}: {first.message}")
        case Valid(fields=stated):
            pass
    version = _get(data, "schema_version", int)
    if version < 1:
        raise Malformed("schema_version starts at 1")
    charter = VaultCharter(
        schema_version=version,
        kind=stated.kind,
        summary=stated.summary,
        covers=stated.covers,
        leaves_out=stated.leaves_out,
        owner_words=stated.owner_words,
        approved_at=_parse_utc(_need(data, "approved_at")),
        approved_by=_principal_from(_need(data, "approved_by")),
        extra=_unknown(data, _wire_keys(VaultCharter)),
    )
    return CharterSet(charter, newer=version > SCHEMA_VERSION)


def render(charter: VaultCharter) -> str:
    """The record's text: known fields in a fixed order, then every unknown one as it was read."""
    known: dict[str, object] = {
        "schema_version": charter.schema_version,
        "kind": charter.kind.value,
        "summary": charter.summary,
        "covers": list(charter.covers),
        "leaves_out": list(charter.leaves_out),
        "owner_words": charter.owner_words,
        "approved_at": charter.approved_at,
        "approved_by": _principal_json(charter.approved_by),
    }
    return _dump(known, charter.extra)


# --- reading the working tree -------------------------------------------------------------


def read_in(store: VaultStore) -> VaultCharterRead:
    """The vault's charter as the working tree holds it; a file's content never raises.

    A link at the charter's place, or a link on the way to it, is never followed: such a
    charter reads ``read_failed``, whatever it points at.
    """
    if store.is_linked(CHARTER_PATH):
        return Unreadable("read_failed", "a link stands at the charter's place")
    try:
        text = store.read_text(CHARTER_PATH)
    except FileNotFoundError:
        return Absent()
    except UnicodeDecodeError:
        return Unreadable("read_failed", "not valid UTF-8")
    except OSError as error:
        return Unreadable("read_failed", type(error).__name__)
    return parse(text)
