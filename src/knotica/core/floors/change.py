"""What the floors judge: a change, as two snapshots of the vault and the trials on its base.

A snapshot is git's own list of paths with their object ids, and the text of the Markdown files
among them. Building one is the reader's work; everything after it is computation, so a floor
receives a ``Change`` and can neither read more nor write.

Two rules are held here for every floor. Which files are a topic's pages and its stored sources
is answered once, by ``Snapshot``. And a file below a dot folder is never read: it may be a
machine record, a sealed canary among them, so asking a snapshot for one raises.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property, lru_cache
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Literal

from knotica.core.page import parse_page
from knotica.core.vault_layout import SOURCES_DIR, is_dot_location
from knotica.guillotine.models import Verdict as TrialVerdict
from knotica.guillotine.paths import reports_dir

__all__ = [
    "Another",
    "Applier",
    "Blob",
    "Change",
    "Entry",
    "EntryKind",
    "NotText",
    "Person",
    "Snapshot",
    "Text",
    "Trial",
    "TrialVerdict",
    "Unnamed",
    "citation_key",
    "is_page",
    "may_be_read",
]

_MARKDOWN_SUFFIX = ".md"
_SCHEMA_FILENAME = "SCHEMA.md"


class EntryKind(StrEnum):
    """What git holds at a path."""

    FILE = "file"
    LINK = "link"
    SUBMODULE = "submodule"


#: Why an entry that is no file of its own cannot be read. It is never followed.
_NOT_A_FILE = {
    EntryKind.LINK: "a link stands in for the file",
    EntryKind.SUBMODULE: "another repository stands in for the file",
}


@dataclass(frozen=True)
class Entry:
    """One path of a commit's tree: its kind and git's id of what it holds."""

    kind: EntryKind
    object_id: str


@dataclass(frozen=True)
class Text:
    """A file's text, with its line ends as they are stored."""

    raw: str

    @cached_property
    def body(self) -> str:
        """What follows the line that closes the frontmatter, exactly as stored."""
        return parse_page(self.raw)[2]


@dataclass(frozen=True)
class NotText:
    """A file whose text cannot be had, and why in words.

    ``body`` is the bytes of what follows its frontmatter when git gave the file: they are never
    read as text, only compared with another's. ``None`` when there are no bytes to compare.
    """

    reason: str
    body: bytes | None = None


Blob = Text | NotText


@dataclass(frozen=True)
class Snapshot:
    """The vault at one commit: every entry by path, and its Markdown files' blobs by object id.

    A reader may hand over its whole cache of blobs: the snapshot keeps those its own Markdown
    files need, and refuses to exist without one of them.
    """

    commit: str
    entries: Mapping[str, Entry]
    blobs: Mapping[str, Blob]

    def __post_init__(self) -> None:
        needed = {
            entry.object_id: path
            for path, entry in self.entries.items()
            if entry.kind is EntryKind.FILE and may_be_read(path)
        }
        missing = sorted(path for object_id, path in needed.items() if object_id not in self.blobs)
        if missing:
            raise ValueError(f"the snapshot of {self.commit} lacks the text of {missing[0]}")
        kept = {object_id: self.blobs[object_id] for object_id in needed}
        object.__setattr__(self, "entries", MappingProxyType(dict(self.entries)))
        object.__setattr__(self, "blobs", MappingProxyType(kept))

    def read(self, path: str) -> Blob | None:
        """The Markdown file at ``path``, or ``None`` when nothing stands there."""
        if not may_be_read(path):
            raise ValueError(f"{path} is no Markdown file the floors may read")
        entry = self.entries.get(path)
        if entry is None:
            return None
        if entry.kind is not EntryKind.FILE:
            return NotText(_NOT_A_FILE[entry.kind])
        return self.blobs[entry.object_id]

    def pages(self, topic: str) -> tuple[str, ...]:
        """The paths of the topic's pages, sorted. A path whose text cannot be had is listed all
        the same."""
        return tuple(path for path in sorted(self.entries) if is_page(path, topic))

    def sources(self, topic: str) -> tuple[str, ...]:
        """The paths of the topic's stored sources, sorted."""
        folder = PurePosixPath(SOURCES_DIR, topic)
        return tuple(p for p in sorted(self.source_paths) if PurePosixPath(p).parent == folder)

    @cached_property
    def source_paths(self) -> frozenset[str]:
        """The path of every stored source of the vault, whatever its topic."""
        return frozenset(
            path for path in self.entries if may_be_read(path) and _is_stored_source(path)
        )


@dataclass(frozen=True)
class Person:
    """A person applied the trial: the commit names a ``human`` principal."""


@dataclass(frozen=True)
class Another:
    """A principal that is no person applied the trial."""

    kind: Literal["agent", "gate", "policy"]
    id: str

    def __post_init__(self) -> None:
        if self.kind not in ("agent", "gate", "policy"):
            raise ValueError(f"{self.kind!r} is no principal kind other than a person's")


@dataclass(frozen=True)
class Unnamed:
    """The commit that applied the trial names no principal."""


Applier = Person | Another | Unnamed


@dataclass(frozen=True)
class Trial:
    """One guillotine trial recorded as applied. A dry run clears nothing, so it is no trial here.

    ``name`` is the common stem of the trial's files. The guillotine examines windows of lines
    cut out of a page's file: ``passages`` are the texts of those cut from the topic's pages,
    each as its page shows it within the recorded window, without the lines of the page's
    frontmatter and without what a comment hides. ``unplaced`` are the windows its page did not
    hold where the record says, so neither can be told of one.
    """

    name: str
    verdict: TrialVerdict
    passages: tuple[str, ...]
    applier: Applier
    unplaced: tuple[str, ...] = ()


@dataclass(frozen=True)
class Change:
    """A topic's base and the state that follows it, with the trials that stand on the base.

    ``trials`` may leave out one that could clear no loss this change makes: who applied a trial
    is costly to tell, and is asked only where it matters. ``unreadable_trials`` names the
    records of trials that could not be read: what one of them would have cleared cannot be told.
    """

    topic: str
    base: Snapshot
    after: Snapshot
    trials: tuple[Trial, ...] = ()
    unreadable_trials: tuple[str, ...] = ()

    @cached_property
    def touched_paths(self) -> tuple[str, ...]:
        """Every path added, removed or holding something else, sorted, of any topic and kind."""
        before, after = self.base.entries, self.after.entries
        return tuple(
            path for path in sorted({*before, *after}) if before.get(path) != after.get(path)
        )


def citation_key(source_path: str) -> str:
    """The key a stored source is cited by: its file's name without ``.md``."""
    return PurePosixPath(source_path).name.removesuffix(_MARKDOWN_SUFFIX)


@lru_cache(maxsize=65536)  # asked again for every path of every commit of a history
def may_be_read(path: str) -> bool:
    """Whether ``path`` names a Markdown file with no dot name anywhere in it.

    The one definition of the files a snapshot holds the text of, and so of those its reader
    opens: a second could open what a snapshot refuses to hold.
    """
    return path.endswith(_MARKDOWN_SUFFIX) and not is_dot_location(PurePosixPath(path))


def is_page(path: str, topic: str) -> bool:
    """Whether ``path`` names a page of ``topic``: a Markdown file in its folder that is neither
    its schema file nor a report of a trial, whether or not anything stands there."""
    return (
        path.startswith(f"{topic}/")
        and path != f"{topic}/{_SCHEMA_FILENAME}"
        and not path.startswith(f"{reports_dir(topic)}/")
        and may_be_read(path)
    )


def _is_stored_source(path: str) -> bool:
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == SOURCES_DIR
