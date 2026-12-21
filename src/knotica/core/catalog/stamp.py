"""The catalog's own record, .knotica/catalog.json: what each build listed, a commit or a reason per vault.

The stamp is rendered from the listing in the same transaction as the pages, so the two never
disagree in a build's commit, and it holds no time. It is also the one place a folder of the
catalog is mapped back to a vault's name: no caller decodes a path. A stamp of a higher schema
version or layout than this build writes reads as newer, which the check and the overview treat
as a catalog that cannot be read and the build refuses to overwrite; a stamp that breaks a rule
of its shape reads as malformed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

from knotica.core.catalog.listing import Listing, ReadVault, folder_of
from knotica.core.config import VaultProblem

STAMP_PATH = ".knotica/catalog.json"
SCHEMA_VERSION = 1
LAYOUT = 1

_READ = "read"
_UNAVAILABLE = "unavailable"
_TOP_KEYS = frozenset({"schema_version", "layout", "vaults"})
_ENTRY_KEYS = {
    _READ: frozenset({"name", "folder", "state", "commit"}),
    _UNAVAILABLE: frozenset({"name", "folder", "state", "reason"}),
}


def _require_own_folder(name: str, folder: str) -> None:
    if folder != folder_of(name):
        raise ValueError(f"folder {folder!r} is not the folder of {name!r}")


@dataclass(frozen=True)
class ReadEntry:
    """A vault that was listed, at the commit its listing was read from."""

    name: str
    folder: str
    commit: str

    def __post_init__(self) -> None:
        _require_own_folder(self.name, self.folder)


@dataclass(frozen=True)
class HoleEntry:
    """A vault that could not be listed, and why."""

    name: str
    folder: str
    reason: VaultProblem

    def __post_init__(self) -> None:
        _require_own_folder(self.name, self.folder)


StampEntry = ReadEntry | HoleEntry


@dataclass(frozen=True)
class Stamp:
    """What one build listed: each vault once, in name order."""

    vaults: tuple[StampEntry, ...]

    def __post_init__(self) -> None:
        names = [entry.name for entry in self.vaults]
        if names != sorted(set(names)):
            raise ValueError("the stamp's vaults must be in name order, each name once")

    def entry(self, name: str) -> StampEntry | None:
        """The vault ``name``'s entry, or ``None`` when the build listed no such vault."""
        return next((entry for entry in self.vaults if entry.name == name), None)

    def name_of(self, folder: str) -> str | None:
        """The name of the vault whose folder this is, or ``None`` when the build listed none."""
        return next((entry.name for entry in self.vaults if entry.folder == folder), None)


@dataclass(frozen=True)
class NewerStamp:
    """A stamp of a higher schema version or layout than this build understands."""


@dataclass(frozen=True)
class MalformedStamp:
    """Text that is no stamp of a version this build understands."""


StampRead = Stamp | NewerStamp | MalformedStamp


def stamp_of(listing: Listing) -> Stamp:
    """The stamp of ``listing``: a commit for each vault that was read, a reason for each hole."""
    return Stamp(
        tuple(
            ReadEntry(vault.name, vault.folder, vault.commit)
            if isinstance(vault, ReadVault)
            else HoleEntry(vault.name, vault.folder, vault.reason)
            for vault in listing.vaults
        )
    )


def render_stamp(stamp: Stamp) -> str:
    """The stamp's bytes: the same text for the same stamp, ASCII, and no time."""
    document = {
        "schema_version": SCHEMA_VERSION,
        "layout": LAYOUT,
        "vaults": [_entry_json(entry) for entry in stamp.vaults],
    }
    return json.dumps(document, indent=2) + "\n"


def _entry_json(entry: StampEntry) -> dict[str, str]:
    if isinstance(entry, ReadEntry):
        return {"name": entry.name, "folder": entry.folder, "state": _READ, "commit": entry.commit}
    return {
        "name": entry.name,
        "folder": entry.folder,
        "state": _UNAVAILABLE,
        "reason": entry.reason.value,
    }


def parse_stamp(text: str) -> StampRead:
    """Read ``text`` as a stamp: newer when a version or layout is above this build's, else
    malformed when it breaks a rule of the shape."""
    try:
        fields = _object(json.loads(text))
        if _whole(fields.get("schema_version")) > SCHEMA_VERSION or (
            _whole(fields.get("layout")) > LAYOUT
        ):
            return NewerStamp()
        if set(fields) != _TOP_KEYS:
            raise ValueError("the stamp's fields are not the ones it holds")
        vaults = fields["vaults"]
        if not isinstance(vaults, list):
            raise ValueError("vaults is not a list")
        return Stamp(tuple(_entry(raw) for raw in vaults))
    except (ValueError, RecursionError):
        return MalformedStamp()


def _object(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def _whole(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("not a whole number of one or more")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("not text")
    return value


def _entry(raw: object) -> StampEntry:
    fields = _object(raw)
    state = fields.get("state")
    keys = _ENTRY_KEYS.get(state) if isinstance(state, str) else None
    if keys is None or set(fields) != keys:
        raise ValueError("an entry's fields are not those of its state")
    name, folder = _text(fields["name"]), _text(fields["folder"])
    if state == _READ:
        return ReadEntry(name, folder, _text(fields["commit"]))
    return HoleEntry(name, folder, VaultProblem(_text(fields["reason"])))
