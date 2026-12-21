"""The listing's types: the vaults and topics a catalog lists, their order, folder names and scored text.

Every other module of the package reads these values and builds none of their own. A vault is
either read (its charter, repository, newest commit and topics) or a hole that carries its reason
and nothing else; a topic carries what a question may match and what the page of what is left out
needs, and never an owner's words nor the name of its vault, so neither can reach a scored page.
A name has one safe folder, a listing never holds two vaults whose folders collide, and
``coverage_text`` is the one definition of what is scored.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from knotica.core.config import VaultProblem

#: Characters a folder keeps as they are; every other character is percent-encoded.
_PLAIN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
#: The folder of the empty name: a lone ``%`` is no encoded byte's spelling, so it is no other name's.
_EMPTY_NAME_FOLDER = "%"
_UNCHARTED_REASONS = ("absent", "unreadable")


def folder_of(name: str) -> str:
    """The one safe path segment that stands for ``name``, and for no other name."""
    if not name:
        return _EMPTY_NAME_FOLDER
    return "".join(char if char in _PLAIN else _percent(char) for char in name)


def _percent(char: str) -> str:
    # surrogatepass keeps a name read from a file system with undecodable bytes injective too.
    return "".join(f"%{byte:02X}" for byte in char.encode("utf-8", errors="surrogatepass"))


def _require_own_folder(name: str, folder: str) -> None:
    if folder != folder_of(name):
        raise ValueError(f"folder {folder!r} is not the folder of {name!r}")


@dataclass(frozen=True)
class CharterCoverage:
    """What a topic's charter says it covers: the only part of the charter that is scored."""

    summary: str
    covers: tuple[str, ...]


@dataclass(frozen=True)
class ListedTopic:
    """One topic as the catalog lists it.

    ``charter_coverage`` is ``None`` unless the topic's charter reads set; ``index_line`` is
    ``None`` when the index gives the topic no description. ``leaves_out`` is for the page of
    what is not scored and is never part of the scored text.
    """

    name: str
    folder: str
    charter_coverage: CharterCoverage | None
    index_line: str | None
    page_entries: tuple[str, ...]
    leaves_out: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_own_folder(self.name, self.folder)


@dataclass(frozen=True)
class Chartered:
    """A vault's approved charter as the catalog lists it, without the owner's words."""

    kind: str
    summary: str
    covers: tuple[str, ...]
    leaves_out: tuple[str, ...]


@dataclass(frozen=True)
class Uncharted:
    """A vault with no usable charter: none was written, or the one there cannot be read."""

    reason: Literal["absent", "unreadable"]

    def __post_init__(self) -> None:
        if self.reason not in _UNCHARTED_REASONS:
            raise ValueError(f"reason must be one of {_UNCHARTED_REASONS}, not {self.reason!r}")


@dataclass(frozen=True)
class ReadVault:
    """A vault read at one commit: every other field came from ``commit``'s tree.

    ``topics`` are in name order, each name once.
    """

    name: str
    folder: str
    charter: Chartered | Uncharted
    repository: str | None
    commit: str
    topics: tuple[ListedTopic, ...]

    def __post_init__(self) -> None:
        _require_own_folder(self.name, self.folder)
        names = [topic.name for topic in self.topics]
        if names != sorted(set(names)):
            raise ValueError(f"the topics of {self.name!r} must be in name order, each name once")


@dataclass(frozen=True)
class UnreadableVault:
    """A vault that cannot be read: its reason, one of the closed five, and nothing else."""

    name: str
    folder: str
    reason: VaultProblem

    def __post_init__(self) -> None:
        _require_own_folder(self.name, self.folder)
        if not isinstance(self.reason, VaultProblem):
            raise ValueError(f"reason must be a VaultProblem, not {self.reason!r}")


ListedVault = ReadVault | UnreadableVault


@dataclass(frozen=True)
class FolderCollision:
    """Two configured names that would share a folder, even where letter case is ignored.

    The build and the creation of the catalog render it as an invalid argument. A name repeated
    collides with itself.
    """

    first: str
    second: str


@dataclass(frozen=True)
class Listing:
    """Every knowledge vault the catalog lists, in name order, with no two sharing a folder.

    ``Listing.of`` builds one from vaults in any order; a value made any other way is checked
    against the same two rules and refused when it breaks one.
    """

    vaults: tuple[ListedVault, ...]

    def __post_init__(self) -> None:
        names = [vault.name for vault in self.vaults]
        if names != sorted(names):
            raise ValueError("the listing's vaults must be in name order")
        if _collision_in(self.vaults) is not None:
            raise ValueError("two of the listing's vaults collide on one folder")

    @classmethod
    def of(cls, vaults: Iterable[ListedVault]) -> Listing | FolderCollision:
        """The listing of ``vaults`` in name order by code point, or the first collision."""
        ordered = tuple(sorted(vaults, key=lambda vault: vault.name))
        collision = _collision_in(ordered)
        return collision if collision is not None else cls(ordered)


def _collision_in(vaults: tuple[ListedVault, ...]) -> FolderCollision | None:
    """The first vault, in the order given, whose folder an earlier one has when case is folded."""
    owner_of: dict[str, str] = {}
    for vault in vaults:
        folded = vault.folder.casefold()
        if folded in owner_of:
            return FolderCollision(first=owner_of[folded], second=vault.name)
        owner_of[folded] = vault.name
    return None


def coverage_text(entry: ListedVault | ListedTopic) -> str:
    """What a question is scored against for ``entry``, as the page that holds it reads.

    A vault: its name, then its charter's summary and each of its covers. A topic: its name,
    its charter's summary and covers, its index description, then its page entries in order.
    Never what an entry leaves out, an owner's words, a repository, a commit, nor the name of
    the vault a topic belongs to.
    """
    match entry:
        case ReadVault(charter=Chartered(summary=summary, covers=covers)):
            lines = [summary, *covers]
        case ListedTopic():
            lines = _topic_lines(entry)
        case _:
            lines = []
    return "".join(f"{line}\n" for line in (f"# {entry.name}", *lines))


def _topic_lines(topic: ListedTopic) -> list[str]:
    charter = topic.charter_coverage
    described = [charter.summary, *charter.covers] if charter is not None else []
    if topic.index_line is not None:
        described.append(topic.index_line)
    return [*described, *topic.page_entries]
