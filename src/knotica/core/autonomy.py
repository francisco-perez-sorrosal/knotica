"""A topic's autonomy: the one switch that lets unattended work touch it, read the one way.

The switch is the topic's ``.knotica/autonomy.json``, read at the default branch's tip and
nowhere else (not ``config.toml``, not the configured default, not any other record of the
topic). A topic reads ``on`` exactly when that record exists, is JSON, holds
``schema_version`` 1 and holds ``state`` ``on``; every other shape reads ``off``, so a value an
older build does not know never reads as permission. Who switched it and when are the commit's
own trailers and date, so the record repeats neither.

Parsing is total (:func:`parse_autonomy` never raises) and consumers branch on :class:`On`
alone: the four ways of being off collapse to one behaviour, and the cause only informs a
message. :func:`refuse_if_switched_off` is the write path's refusal, called while the vault's
lock is held, so a pass already running when a person switched its topic off makes no commit
after the switch. This module only reads; the one writer of the record is the person-only
``autonomy`` operation.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    COMPILE_BRANCH_PREFIX,
    QUARANTINE_BRANCH_PREFIX,
    RESULT_BRANCH_PREFIX,
    WIP_BRANCH_PREFIX,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.vault_layout import RESERVED_TOP_LEVEL_NAMES
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_refs import LOCAL_BRANCHES

__all__ = [
    "Acting",
    "AutonomyReading",
    "AutonomyRecord",
    "Off",
    "OffCause",
    "On",
    "autonomy_path",
    "parse_autonomy",
    "read_switches",
    "reads_on",
    "refuse_if_switched_off",
]

SCHEMA_VERSION = 1
_UNATTENDED_SURFACE = "loop"
_RECORD_FILE = ".knotica/autonomy.json"
_WORK_BRANCH_PREFIXES = (
    CANDIDATE_BRANCH_PREFIX,
    RESULT_BRANCH_PREFIX,
    QUARANTINE_BRANCH_PREFIX,
    WIP_BRANCH_PREFIX,
    COMPILE_BRANCH_PREFIX,
)

type OffCause = Literal["absent", "switched_off", "unreadable"]


class AutonomyRecord(BaseModel):
    """The record as stored: strict, so ``1.0``, ``true`` and ``"1"`` are not version 1
    (a ``Literal[1]`` would accept the first two, since ``1.0 == 1`` and ``True == 1``).

    Unknown fields parse (they are kept whole on rewrite by :mod:`knotica.core.kept_whole`);
    an unknown ``state`` or ``schema_version`` does not, and reads ``off``.
    """

    model_config = ConfigDict(strict=True, frozen=True)

    schema_version: Annotated[StrictInt, Field(ge=SCHEMA_VERSION, le=SCHEMA_VERSION)]
    state: Literal["on", "off"]


@dataclass(frozen=True, slots=True)
class On:
    """The topic's person switched it on."""


@dataclass(frozen=True, slots=True)
class Off:
    """The topic is not switched on; ``cause`` says why, for a message and nothing else."""

    cause: OffCause


type AutonomyReading = On | Off


@dataclass(frozen=True, slots=True)
class Acting:
    """Who acts, and for which topic: what a span that may merge is handed.

    The topic slot is the commit subject's: a slot that names no existing topic (the vault's
    root files) is no topic's.
    """

    principal: Principal
    topic: str

    @property
    def unattended(self) -> bool:
        """Only the scheduled loop's surface acts unattended."""
        return self.principal.surface == _UNATTENDED_SURFACE


def autonomy_path(topic: str) -> str:
    """The vault-relative path of ``topic``'s switch."""
    return f"{topic}/{_RECORD_FILE}"


def parse_autonomy(text: str | None) -> AutonomyReading:
    """The reading of a stored record's text (``None`` when there is no record); never raises."""
    if text is None:
        return Off("absent")
    try:
        record = AutonomyRecord.model_validate_json(text)
    except ValidationError:
        return Off("unreadable")
    return On() if record.state == "on" else Off("switched_off")


def read_switches(vcs: VaultVcs, ref: str, topics: Sequence[str]) -> Mapping[str, AutonomyReading]:
    """Each topic's reading at ``ref``, from one batched blob read (no process for no topic).

    Raises what :meth:`VaultVcs.read_blobs_at` raises (``GitError``; ``ValueError`` when a
    blob is not UTF-8 text): the caller cannot tell a topic's reading from a vault it cannot
    read, so it does not guess.
    """
    names = list(dict.fromkeys(topics))
    texts = vcs.read_blobs_at([(ref, autonomy_path(name)) for name in names])
    return {name: parse_autonomy(text) for name, text in zip(names, texts, strict=True)}


def reads_on(vcs: VaultVcs, topic: str) -> bool:
    """Whether ``topic``'s switch reads ``on`` at the default branch's tip, read fresh each call.

    Raises what :func:`read_switches` raises: a caller that holds work back on a switch that
    cannot be read treats the failure as no permission.
    """
    return isinstance(read_switches(vcs, vcs.default_ref(), [topic])[topic], On)


def refuse_if_switched_off(vcs: VaultVcs, acting: Acting) -> None:
    """Refuse ``ACCESS_DENIED`` an unattended write for a topic that reads ``off``; else return.

    Call it under the vault's lock, before any byte is written. The switch is read at the
    default branch's tip, never ``HEAD``, so a pass with a loop branch checked out still reads
    what a person committed; a default that cannot be told from a work branch refuses. An
    attended principal is not held to the switch, and a topic slot that names no existing
    topic is no topic's.
    """
    if not acting.unattended:
        return
    tip = vcs.default_ref()
    if tip.removeprefix(LOCAL_BRANCHES).startswith(_WORK_BRANCH_PREFIXES):
        # A vault with no ``main``, ``master`` or remote head names its checked-out branch the
        # default: when that is a work branch the default is unknown, and a switch read there
        # would be whatever a person committed on it.
        raise _switched_off(acting.topic, Off("unreadable"))
    reading = read_switches(vcs, tip, [acting.topic])[acting.topic]
    if isinstance(reading, On):
        return
    if reading.cause == "absent" and not _is_topic_at(vcs, tip, acting.topic):
        return
    raise _switched_off(acting.topic, reading)


def _is_topic_at(vcs: VaultVcs, ref: str, name: str) -> bool:
    """Whether ``name`` is a topic folder at ``ref``: a visible, unreserved tree."""
    if not name or name.startswith(".") or name in RESERVED_TOP_LEVEL_NAMES:
        return False
    try:
        vcs.entry_names_under(ref, name)
    except GitError:
        return False
    return True


def _switched_off(topic: str, reading: Off) -> KnoticaError:
    return KnoticaError(
        ErrorCode.ACCESS_DENIED,
        f"An unattended write for {topic} was refused because the topic's autonomy reads off"
        f" ({reading.cause.replace('_', ' ')}); nothing was written.",
        fix=f"A person switches the topic on with `knotica improve loop --topic {topic}"
        " --autonomy on`; no unattended work touches it until then.",
    )
