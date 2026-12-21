"""Read each knowledge vault at its default branch's newest commit, and map every failure to one closed reason.

``gather_vault`` reads a vault through git at one commit, never its working tree, so a file changed
and not committed, a claim's branch and a checkout left elsewhere change nothing. It follows no
link: a charter or an index that is a link says nothing, and a topic whose own charter cannot be
used is listed from the index alone. What it reads costs the same git processes for two topics as
for two hundred. It is the one place a vault that cannot be read becomes a closed reason: the
configured path's problem, a default branch git cannot name, or a failure part way through the
read, and no raw git or decoding error leaves it.
"""

from __future__ import annotations

import subprocess
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from knotica.core.catalog.address import listed_address
from knotica.core.catalog.index_sections import IndexSection, sections_of
from knotica.core.catalog.listing import (
    CharterCoverage,
    Chartered,
    FolderCollision,
    ListedTopic,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem
from knotica.core.goals.record import Charter, charter_path, parse_charter
from knotica.core.index_catalog import INDEX_PATH
from knotica.core.vault_charter import CHARTER_PATH, CharterSet, parse
from knotica.core.vault_layout import RESERVED_TOP_LEVEL_NAMES
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_content import TextRead, TextUnreadable

#: The folder that holds the vault's charter; a link in its place hides the charter behind it.
_MACHINE_FOLDER = CHARTER_PATH.partition("/")[0]
#: The modes of a regular file in a tree: a link (``120000``) or a gitlink is no file to read.
_FILE_MODES = frozenset({"100644", "100755"})
_NO_SECTION = IndexSection(None, ())
#: What reading one vault can raise beyond what each read already maps: git failing, the file
#: system failing, a name or a value git holds that is not UTF-8, a git process past its time.
#: A ``ValueError`` of any other kind is a defect and is not hidden as an unreadable vault.
_READ_FAILURES = (GitError, OSError, UnicodeDecodeError, subprocess.TimeoutExpired)


@dataclass(frozen=True)
class SecondCatalog:
    """A knowledge vault whose default tip holds a catalog's stamp: a catalog made by hand.

    The listing never holds it, so no catalog lists another catalog's pages as topics.
    """

    name: str


def gather_listing(configured: ConfiguredVaults) -> Listing | FolderCollision:
    """The listing of every knowledge vault ``configured`` names, or the first folder collision.

    The registered catalog and an entry on its folder under another name are never read; a
    vault holding a stamp is left out.
    """
    gathered = (gather_vault(entry) for entry in configured.knowledge)
    return Listing.of(vault for vault in gathered if not isinstance(vault, SecondCatalog))


def gather_vault(entry: ConfiguredVault) -> ListedVault | SecondCatalog:
    """Return ``entry``'s vault as the catalog lists it, read at its default branch's tip.

    A vault that cannot be read is listed with its reason alone: the configured path's problem,
    or ``unreadable`` when git cannot name a default branch with a commit, or fails part way.
    A vault whose tip holds a stamp answers ``SecondCatalog``.
    """
    if entry.root is None or entry.problem is not None:
        return _unreadable(entry.name, entry.problem or VaultProblem.NO_PATH)
    try:
        return _read(entry.name, VaultVcs(entry.root))
    except _READ_FAILURES:
        return _unreadable(entry.name, VaultProblem.UNREADABLE)


def _read(name: str, vcs: VaultVcs) -> ListedVault | SecondCatalog:
    tip = vcs.default_tip()
    if tip is None:
        return _unreadable(name, VaultProblem.UNREADABLE)
    tracked = vcs.entry_names_under(tip, "")
    if STAMP_PATH in tracked:
        return SecondCatalog(name)
    return ReadVault(
        name=name,
        folder=folder_of(name),
        charter=_vault_charter(vcs, tip),
        repository=listed_address(vcs.origin_address()),
        commit=tip,
        topics=_topics(vcs, tip, tracked, _index_sections(vcs, tip)),
    )


def _unreadable(name: str, reason: VaultProblem) -> UnreadableVault:
    return UnreadableVault(name=name, folder=folder_of(name), reason=reason)


def _vault_charter(vcs: VaultVcs, tip: str) -> Chartered | Uncharted:
    text = vcs.text_at(tip, CHARTER_PATH)
    if isinstance(text, str):
        return _chartered(text)
    if isinstance(text, TextUnreadable):
        return Uncharted("unreadable")
    return Uncharted("unreadable" if vcs.is_link_at(tip, _MACHINE_FOLDER) else "absent")


def _chartered(text: str) -> Chartered | Uncharted:
    match parse(text):
        case CharterSet(charter=charter):
            summary, covers, leaves_out = charter.summary, charter.covers, charter.leaves_out
            return Chartered(charter.kind.value, summary, covers, leaves_out)
        case _:
            return Uncharted("unreadable")


def _index_sections(vcs: VaultVcs, tip: str) -> Mapping[str, IndexSection]:
    text = vcs.text_at(tip, INDEX_PATH)
    return sections_of(text) if isinstance(text, str) else {}


def _topics(
    vcs: VaultVcs, tip: str, names: Collection[str], sections: Mapping[str, IndexSection]
) -> tuple[ListedTopic, ...]:
    """The topics among ``names``, the tree at ``tip``, in name order, each with what describes it."""
    topics = sorted(_topic_names(names))
    charters = _topic_charters(vcs, tip, [t for t in topics if charter_path(t) in names])
    return tuple(
        _listed_topic(topic, sections.get(topic, _NO_SECTION), charters.get(topic))
        for topic in topics
    )


def _topic_names(names: Collection[str]) -> set[str]:
    """The top-level folders among ``names`` that knotica lists as topics.

    A name is a folder when something is listed below it; a link is listed as an entry of its own
    and nothing below it, so a linked folder is never a topic.
    """
    folders = {name.split("/", 1)[0] for name in names if "/" in name}
    return {f for f in folders if not f.startswith(".") and f not in RESERVED_TOP_LEVEL_NAMES}


def _topic_charters(vcs: VaultVcs, tip: str, topics: Sequence[str]) -> dict[str, Charter]:
    """The charters of ``topics`` that read set, from one listing and one batched read."""
    by_path = {charter_path(topic): topic for topic in topics}
    charters: dict[str, Charter] = {}
    for path, text in _file_texts(vcs, tip, list(by_path)).items():
        match parse_charter(text):
            case Charter() as charter:
                charters[by_path[path]] = charter
    return charters


def _file_texts(vcs: VaultVcs, tip: str, paths: Sequence[str]) -> dict[str, str]:
    """The text of each of ``paths`` that is a regular file holding UTF-8, in one batched read."""
    if not paths:
        return {}
    regular = _regular_files(vcs, tip, paths)
    files = [path for path in paths if path in regular]
    if not files:
        return {}
    try:
        answers = vcs.read_blobs_at([(tip, path) for path in files])
    except ValueError:
        # Bytes that are not UTF-8 fail the whole batch; the damaged file alone is then unread.
        answers = [_text_of(vcs.text_at(tip, path)) for path in files]
    return {path: text for path, text in zip(files, answers, strict=True) if text is not None}


def _regular_files(vcs: VaultVcs, tip: str, paths: Sequence[str]) -> frozenset[str]:
    """Which of ``paths`` are regular files at ``tip``, from one ``git ls-tree``.

    A path git does not list is left out, so a name the listing cannot match is never trusted.
    """
    listing = vcs._run(["ls-tree", "-z", tip, "--", *paths], optional_locks=False)  # noqa: SLF001
    records = (record.partition("\t") for record in listing.stdout.split("\0") if record)
    return frozenset(path for meta, _, path in records if meta.split(" ", 1)[0] in _FILE_MODES)


def _text_of(read: TextRead) -> str | None:
    return read if isinstance(read, str) else None


def _listed_topic(name: str, section: IndexSection, charter: Charter | None) -> ListedTopic:
    return ListedTopic(
        name=name,
        folder=folder_of(name),
        charter_coverage=None
        if charter is None
        else CharterCoverage(charter.summary, charter.covers),
        index_line=section.description,
        page_entries=section.entries,
        leaves_out=() if charter is None else charter.leaves_out,
    )
