"""A vault's writer floor: the lowest format level a build may write it at.

The floor is the vault's ``.knotica/format.json`` (``{"writer_floor": n}``, committed). A build
declares its level in :mod:`knotica.core.format_level`; before it writes anything it reads the
floor and compares the two with :func:`decide`, the one place the comparison is made. A build
below the floor, or one that cannot read the record, refuses (``WRITER_FLOOR``): it may read
the vault and report on it and may not change it. A build above the floor, or one that finds
no record, is admitted and is told the level to raise the floor to, which the write it admits
records in its own commit. No act of knotica lowers a floor.

The record names ``writer_floor`` and nothing else that a reader needs: an unknown field is
kept whole when the record is rewritten (:mod:`knotica.core.kept_whole`) and never relaxes a
refusal. A change to the record's meaning raises ``writer_floor`` instead of versioning it,
so every build, however old, reads the one field that tells it to stop.

:func:`admit` reads the vault's canonical root and must be called while the vault's lock is
held, before the first byte is written; it only reads.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from knotica.core import format_level
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.kept_whole import Absent, Parsed, Unreadable, document, read_for_rewrite
from knotica.store import LocalFSStore

__all__ = [
    "FLOOR_PATH",
    "Admit",
    "Floor",
    "FloorReading",
    "FloorRecord",
    "NoFloor",
    "Refuse",
    "admit",
    "decide",
    "floor_document",
    "read_floor",
]

#: Vault-relative, in the vault root's own machine folder. If the name moves,
#: ``core.vault_layout`` moves with it (``tests/test_writer_floor.py`` pins the two).
FLOOR_PATH = ".knotica/format.json"
_FLOOR_RECORD = "the vault's format record"


class FloorRecord(BaseModel):
    """The record as stored: strict, so ``true``, ``1.0`` and ``"1"`` are not a floor.

    Unknown fields parse and are kept whole on rewrite; a ``writer_floor`` below 1 or of
    another type does not parse, and reads as an unreadable record.
    """

    model_config = ConfigDict(strict=True, frozen=True)

    writer_floor: StrictInt = Field(ge=1)


@dataclass(frozen=True, slots=True)
class NoFloor:
    """The vault has no ``format.json``."""


@dataclass(frozen=True, slots=True)
class Floor:
    """The vault's record holds this floor, a format level."""

    minimum: int


type FloorReading = NoFloor | Floor | Unreadable


@dataclass(frozen=True, slots=True)
class Admit:
    """A write at this level may go ahead; ``raise_to`` is the level the floor is to be raised to, if any."""

    raise_to: int | None


@dataclass(frozen=True, slots=True)
class Refuse:
    """A write at this level may not go ahead; ``floor`` is the vault's floor when it could be read."""

    floor: int | None


def read_floor(root: Path) -> FloorReading:
    """The floor stored under the vault root ``root``; a regular file only, never through a link."""
    store = LocalFSStore(root)
    if store.is_linked(FLOOR_PATH):
        return Unreadable("it is reached through a link")
    match read_for_rewrite(store, FLOOR_PATH, FloorRecord):
        case Absent():
            return NoFloor()
        case Parsed(value=record):
            return Floor(record.writer_floor)
        case Unreadable() as unreadable:
            return unreadable


def decide(level: int, reading: FloorReading) -> Admit | Refuse:
    """Whether a build at ``level`` may write a vault whose floor reads ``reading``."""
    match reading:
        case NoFloor():
            return Admit(raise_to=level)
        case Unreadable():
            return Refuse(floor=None)
        case Floor(minimum=minimum):
            if level < minimum:
                return Refuse(floor=minimum)
            return Admit(raise_to=level if level > minimum else None)
        case _:
            assert_never(reading)


def admit(root: Path) -> int | None:
    """The level to raise the floor to, or ``None`` when it stands; refuses ``WRITER_FLOOR`` below it.

    The build's level is read from :mod:`format_level` at call time, so a test can set it.
    """
    level = format_level.FORMAT_LEVEL
    reading = read_floor(root)
    match decide(level, reading):
        case Admit(raise_to=raise_to):
            return raise_to
        case Refuse(floor=floor):
            raise _refusal(level, floor, reading)
        case never:
            assert_never(never)


def floor_document(stored: Absent | Parsed[FloorRecord], level: int) -> str:
    """The text of ``format.json`` at ``level``, keeping every field the stored record held.

    A floor never falls: ``level`` below the stored floor is a defect in the caller.
    """
    if isinstance(stored, Parsed) and level < stored.value.writer_floor:
        raise ValueError(
            f"the writer floor never falls ({stored.value.writer_floor} cannot become {level})"
        )
    return document(stored, FloorRecord(writer_floor=level))


def _refusal(level: int, floor: int | None, reading: FloorReading) -> KnoticaError:
    if floor is not None:
        return KnoticaError(
            ErrorCode.WRITER_FLOOR,
            f"This build writes at format level {level}, below the vault's writer floor of"
            f" {floor}; nothing was written.",
            fix=f"Run a build at format level {floor} or above; this build may read the vault"
            " and may not change it.",
        )
    why = reading.reason if isinstance(reading, Unreadable) else "it cannot be read"
    return KnoticaError(
        ErrorCode.WRITER_FLOOR,
        f"This build (format level {level}) cannot read {_FLOOR_RECORD} ({FLOOR_PATH}), so it"
        f" cannot tell what it may write: {why}; nothing was written.",
        fix="Run a build at or above the vault's writer floor, or restore the record from the"
        " vault's history; this build may read the vault and may not change it.",
    )
