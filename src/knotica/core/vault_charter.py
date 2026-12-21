"""A vault's charter: what the vault covers and which kind it is, in its owner's words.

A vault keeps ``.knotica/charter.json`` at its root, beside its format record, as a topic
keeps its own charter in its machine folder. Only the charter's own act writes it: the merge
guard refuses any merge that would add, change, delete or link it
(:func:`knotica.core.vault_layout.machine_record_kind`, kind ``vault-charter``).

The format level states the shape of :class:`VaultCharter` (``tests/test_format_level.py``
computes it from these fields and the members of :class:`VaultKind`), so a field added or
renamed here moves that digest and must be stated there in the same change.

Pure: imports the standard library, ``principal`` and the topic charter's timestamp type.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from knotica.core.goals.record import UtcSecond
from knotica.core.principal import Principal

__all__ = ["VaultCharter", "VaultKind"]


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
