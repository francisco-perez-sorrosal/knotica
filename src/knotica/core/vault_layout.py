"""Vault folder families -- the single source of truth for top-level layout.

Zero-dependency leaf module: imports nothing from ``knotica`` (deliberately, so
every layer -- ``core``, ``search``, ``cli``, ``service`` -- can depend on it
without a cycle). Pure string functions over vault-relative paths; no
:class:`~knotica.store.VaultStore`, no filesystem, no git.

A *folder family* answers "what kind of thing does this path hold?".
``sources/<topic>/`` holds the ``source`` family, ``notes/<topic>/`` holds the
``note`` family, and everything else is an ordinary ``page``.
:data:`SCORED_FAMILIES` names the two families that feed the eval scalar --
``note`` is absent, which is the entire point of the concept.

**Load-bearing contract: ``notes`` is a member of
:data:`RESERVED_TOP_LEVEL_NAMES`, and that membership is what keeps notes out
of topic enumeration.** Every consumer that enumerates a vault's topics does so
through :func:`knotica.core.topics.is_topic`, whose reserved-name check has the
shape ``if name.startswith(".") or name in RESERVED_TOP_LEVEL_NAMES: return
False``. Because ``notes`` is reserved, ``notes/`` is skipped for free --
exclusion by omission rather than by a filter list that must be grown and kept
correct. This is a *contract*, not a happy accident: a future simplification of
that reserved-name check would silently re-admit personal notes into the scored
topic corpus, with no error and no failing test elsewhere. Keep ``notes``
reserved, or replace the guarantee before removing it.

:func:`family_of` and :func:`topic_of` preserve the positional rules that
``search.ripgrep._classify`` has always applied -- a family directory needs a
third path segment before a topic can be derived from it, and a bare
vault-root file has no topic at all. Dot-prefixed segments do not change that
classification: every call site already filters dot-folders out of its own walk
(see :func:`knotica.core.links.iter_page_paths`), so this module does not
re-implement that filtering. Whether a *location* sits in a dot folder is a
separate question, answered by :func:`is_dot_location`, and whether it sits in a
topic's canary folder by :func:`is_canary_location`.
"""

from pathlib import PurePosixPath
from typing import Literal

__all__ = [
    "CANARY_DIR",
    "NOISE_RECORDS_FOLDER",
    "NOTES_DIR",
    "RESERVED_TOP_LEVEL_NAMES",
    "SCORED_FAMILIES",
    "SOURCES_DIR",
    "TOP_LEVEL_FAMILY_DIRS",
    "VERDICT_RECORDS_FOLDER",
    "WORKTREES_FOLDER",
    "Family",
    "Landing",
    "MachineRecord",
    "family_of",
    "is_canary_location",
    "is_dot_location",
    "is_protected_machine_record",
    "machine_record_kind",
    "merge_refusal",
    "topic_of",
]

#: What kind of content a vault path holds (see module docs).
Family = Literal["page", "source", "note"]

#: Vault-root directory holding stored source documents, by topic.
SOURCES_DIR = "sources"

#: Vault-root directory holding personal notes, by topic.
NOTES_DIR = "notes"

#: Family of each vault-root directory that is not an ordinary topic.
_FAMILY_BY_DIR: dict[str, Family] = {SOURCES_DIR: "source", NOTES_DIR: "note"}

#: Vault-root directories whose children are topics rather than content --
#: reserved names that legitimately exist, never a lint violation.
TOP_LEVEL_FAMILY_DIRS: frozenset[str] = frozenset(_FAMILY_BY_DIR)

#: Families that feed the eval scalar. ``note`` is deliberately absent: the
#: unscored layer must not be able to move a KB quality measurement.
SCORED_FAMILIES: frozenset[Family] = frozenset({"page", "source"})

#: Top-level names that may never be used as topic names (root constitution
#: § Reserved names). The single declaration -- ``core.lint`` re-exports it and
#: ``core.vault_scaffold`` aliases it, so every consumer shares one set.
RESERVED_TOP_LEVEL_NAMES: frozenset[str] = frozenset(
    {
        SOURCES_DIR,
        NOTES_DIR,
        "index.md",
        "log.md",
        "SCHEMA.md",
        "START_HERE.md",
        ".knotica",
        ".git",
    }
)

#: Segments a family path needs before a topic can be derived from it:
#: ``sources/<topic>/<file>``. Two segments name the topic *directory* itself,
#: which carries no content and therefore no topic attribution.
_MIN_FAMILY_PARTS_FOR_TOPIC = 3


def family_of(rel_path: str) -> Family:
    """Return the folder family of vault-relative ``rel_path``.

    Raises ``ValueError`` if ``rel_path`` is not a legitimate vault-relative
    path (see :func:`topic_of`).
    """
    return _classify(rel_path)[0]


def topic_of(rel_path: str) -> str:
    """Return the topic vault-relative ``rel_path`` belongs to, ``""`` if none.

    A family path (``sources/<topic>/x.md``) yields its second segment; any
    other path yields its first, except a bare vault-root file which has no
    topic. For a note the topic is the *filing* location, which a cross-topic
    anchor may legitimately disagree with.

    Raises ``ValueError`` if ``rel_path`` is empty, absolute, or contains a
    ``..`` segment -- fail fast rather than derive a garbage topic such as
    ``".."`` and propagate it into a scored surface.
    """
    return _classify(rel_path)[1]


#: A topic's machine folder, and the records in it that only knotica writes on the default
#: branch -- each by its own writer, under the vault lock. If a name moves, its writer moves
#: with it (``core.loop_state``, ``core.autonomy``, ``core.goals.record``; the tests pin each
#: against this table); every reader of the measurement records reads
#: :data:`NOISE_RECORDS_FOLDER`.
_MACHINE_DIR = ".knotica"
#: The vault's own records, in the vault root's machine folder: its format record and its
#: charter, the two record kinds that are not a topic's. The vault's charter shares its name
#: with a topic's (``charter.json``) and differs by depth alone.
_FORMAT_FILENAME = "format.json"
_VAULT_CHARTER_FILENAME = "charter.json"
#: The format record's path, for a reader that must leave the record alone (the catalog's
#: build exempts it from its delete rule). Its writers name it by ``writer_floor.FLOOR_PATH``.
FORMAT_RECORD_PATH = f"{_MACHINE_DIR}/{_FORMAT_FILENAME}"
_NOISE_DIR = "noise"
_VERDICTS_DIR = "verdicts"
#: The name of a topic's canary folder, below its machine folder: the one name every
#: reader of the canary imports.
CANARY_DIR = "canary"
#: The topic's frozen golden set: its questions and its manifest, in the datasets folder,
#: written only by a person's freeze. If a name moves, ``evals.golden.contract`` moves
#: with it (``tests/test_vault_layout.py`` pins the two against each other). Case-folded,
#: as every name here is compared.
_DATASETS_DIR = "datasets"
_GOLDEN_SET_FILENAMES = frozenset({"golden.jsonl", "manifest.json"})
#: The golden review's reviewed file, which only the review's own save writes. If the name
#: moves, ``core.golden_review`` moves with it (``tests/test_vault_layout.py`` pins the two).
_GOLDEN_REVIEWED_FILENAME = "golden.staging.reviewed.jsonl"

#: Where a topic's measurement records live, relative to the topic's folder.
NOISE_RECORDS_FOLDER = f"{_MACHINE_DIR}/{_NOISE_DIR}"

#: Where the records of the verdicts on a topic's candidates live, relative to the topic's folder.
VERDICT_RECORDS_FOLDER = f"{_MACHINE_DIR}/{_VERDICTS_DIR}"

#: Where every copy of the vault that a session or an ingest works in lies, relative to the
#: vault's root: inside the vault and gitignored, so a copy shows no new file in the vault's own
#: checkout. A copy is ``<topic>/<folder>`` below it.
WORKTREES_FOLDER = f"{_MACHINE_DIR}/worktrees"


#: Which record only knotica writes a path is: a topic's loop state, a measurement record,
#: one of the two files of its frozen golden set, the golden review's reviewed file, a file
#: of its canary folder, its autonomy switch, its goals, its charter, the vault's format
#: record, the vault's charter, the record of a verdict on one of its candidates, or its
#: floors' switch.
MachineRecord = Literal[
    "loop-state",
    "measurement",
    "golden-set",
    "golden-review",
    "canary",
    "autonomy",
    "goals",
    "charter",
    "format",
    "vault-charter",
    "verdict",
    "floors-switch",
]

#: The record files of a topic's machine folder, by their case-folded names: one row each.
_TOPIC_RECORD_FILES: dict[str, MachineRecord] = {
    "loop-state.json": "loop-state",
    "autonomy.json": "autonomy",
    "floors.json": "floors-switch",
    "goals.json": "goals",
    "charter.json": "charter",
}


def is_protected_machine_record(rel_path: str) -> bool:
    """Return whether ``rel_path`` is one of the records only knotica writes (:data:`MachineRecord`).

    ``<topic>/.knotica/loop-state.json``, ``autonomy.json``, ``floors.json``, ``goals.json``
    and ``charter.json``, any path under ``<topic>/.knotica/noise/``,
    ``<topic>/.knotica/verdicts/`` or ``<topic>/.knotica/canary/``, ``golden.jsonl``,
    ``MANIFEST.json`` and ``golden.staging.reviewed.jsonl`` in ``<topic>/.knotica/datasets/``,
    and the vault's own ``.knotica/format.json`` and ``.knotica/charter.json``. No merge may
    bring one in: a branch built outside knotica could otherwise carry a baseline, a band or a
    measurement past every writer's guard, replace the golden set a band in use was measured on
    (which takes that band out of use with no person's act), write the canary or the review a
    person signed, turn a topic's autonomy or its floors on or off, forge an approval of its
    goals or a verdict on one, write or remove a verdict on itself, lower the floor a vault's
    newer writers raised, or forge the approval of the vault's charter. The other files of the
    datasets folder (the review's staging file, the training set) are not protected.

    Names compare case-folded: on a case-insensitive filesystem (the macOS default)
    ``.KNOTICA/LOOP-STATE.JSON`` is written onto the real record.

    Raises ``ValueError`` if ``rel_path`` is not a legitimate vault-relative path.
    """
    return machine_record_kind(rel_path) is not None


def machine_record_kind(rel_path: str) -> MachineRecord | None:
    """Return which protected record ``rel_path`` is (see :func:`is_protected_machine_record`).

    Raises ``ValueError`` if ``rel_path`` is not a legitimate vault-relative path.
    """
    parts = tuple(part.casefold() for part in _vault_relative_parts(rel_path))
    match parts:
        case (folder, name) if folder == _MACHINE_DIR and name == _FORMAT_FILENAME:
            return "format"
        case (folder, name) if folder == _MACHINE_DIR and name == _VAULT_CHARTER_FILENAME:
            return "vault-charter"
        case (_, folder, name) if folder == _MACHINE_DIR and name in _TOPIC_RECORD_FILES:
            return _TOPIC_RECORD_FILES[name]
        case (_, folder, subfolder, _, *_) if folder == _MACHINE_DIR and subfolder == _NOISE_DIR:
            return "measurement"
        case (_, folder, subfolder, _, *_) if folder == _MACHINE_DIR and subfolder == _VERDICTS_DIR:
            return "verdict"
        case (_, folder, subfolder, _, *_) if folder == _MACHINE_DIR and subfolder == CANARY_DIR:
            return "canary"
        case (_, folder, subfolder, name) if folder == _MACHINE_DIR and subfolder == _DATASETS_DIR:
            return _dataset_record_kind(name)
        case _:
            return None


def _dataset_record_kind(name: str) -> MachineRecord | None:
    """Which protected record the case-folded ``name`` is in a topic's datasets folder."""
    if name in _GOLDEN_SET_FILENAMES:
        return "golden-set"
    return "golden-review" if name == _GOLDEN_REVIEWED_FILENAME else None


def is_dot_location(location: PurePosixPath) -> bool:
    """Return whether any segment of vault-relative ``location`` begins with a dot.

    A location is where a file sits once every link on the way is resolved. ``.`` segments
    are already folded away by ``PurePosixPath``, so ``./figure.png`` is not a dot location.

    Raises ``ValueError`` if ``location`` is empty, absolute, or holds a ``..`` segment
    (a location has none).
    """
    return any(part.startswith(".") for part in _vault_relative_parts(location.as_posix()))


def is_canary_location(location: PurePosixPath) -> bool:
    """Return whether vault-relative ``location`` is at or under a topic's canary folder.

    ``<topic>/.knotica/canary/...``, three segments or more. Names compare case-folded, as
    in :func:`machine_record_kind`: on a case-insensitive filesystem ``.KNOTICA/CANARY`` is
    the same folder.

    Raises ``ValueError`` if ``location`` is empty, absolute, or holds a ``..`` segment.
    """
    parts = tuple(part.casefold() for part in _vault_relative_parts(location.as_posix()))
    match parts:
        case (_, folder, subfolder, *_):
            return folder == _MACHINE_DIR and subfolder == CANARY_DIR
        case _:
            return False


#: What a merge leaves at a path: nothing (the branch deletes the entry), a regular
#: file, or a link -- a symbolic link or a gitlink, which the store reads through to
#: wherever it points rather than as the path it stands at.
Landing = Literal["nothing", "file", "link"]

_RECORD_NAMES: dict[MachineRecord, str] = {
    "loop-state": "a topic's loop state",
    "measurement": "a measurement record",
    "golden-set": "a topic's frozen golden set",
    "golden-review": "a topic's reviewed golden candidates",
    "canary": "a file of a topic's canary folder",
    "autonomy": "a topic's autonomy switch",
    "goals": "a topic's goals record",
    "charter": "a topic's charter",
    "format": "the vault's format record",
    "vault-charter": "a vault's charter",
    "verdict": "the record of a candidate's verdict",
    "floors-switch": "a topic's floors switch",
}
_TOP_LEVEL_LINK = "a link at the vault's top level, where a topic's folder belongs"
_LINK_IN_MACHINE_FOLDER = "a link inside a topic's machine folder"
_LINK_IN_ROOT_MACHINE_FOLDER = "a link inside the vault's machine folder"
#: Git's own control files, by name at any depth: each changes how git reads, writes and
#: tracks the files around it (an attribute can re-encode the loop state on its next
#: write, an ignore rule can keep a record from its first commit).
_GIT_CONTROL_FILES = frozenset({".gitattributes", ".gitignore", ".gitmodules"})
_GIT_CONTROL_FILE = (
    "one of git's own control files, which change how git reads, writes and tracks "
    "the vault's files"
)
#: The folders the records are read through, by their segments below a topic's
#: machine folder: nothing but a folder may stand at any of them.
_FOLDERS_READ_THROUGH = {
    (): "machine folder",
    (_NOISE_DIR,): "records folder",
    (_VERDICTS_DIR,): "verdicts folder",
    (_DATASETS_DIR,): "datasets folder",
    (CANARY_DIR,): "canary folder",
}


def merge_refusal(rel_path: str, landing: Landing) -> str | None:
    """Return what no merge may leave at ``rel_path``, or ``None`` when ``landing`` may land.

    Beyond the records themselves (:func:`is_protected_machine_record`, whatever lands
    there, a deletion included), a merge may leave no stand-in for a folder they are read
    through: a link at the vault's top level (where a topic's folder belongs), at a
    topic's machine folder or anywhere in it, or a file where the machine folder, its
    records folder, its verdicts folder, its datasets folder or its canary folder belongs.
    Nor a link anywhere under the vault root's own machine folder: the ingest journal, the
    loop's markers and the nonces are written there directly, not through the store, and such
    a write follows a link. Through a link the store reads a forged state or record kept
    under a name no guard protects; a file there leaves the writers nowhere to write. A link elsewhere in a topic's pages still merges, though it
    may point at a record: what keeps that safe is that the store never writes or deletes
    through a link (``store.local.LocalFSStore``), so writing the page cannot reach the
    record. Nor may a merge add, change or delete one of git's own control files
    (``.gitattributes``, ``.gitignore``, ``.gitmodules``) anywhere in the vault: they change
    how git reads, writes and tracks every other file. They are written on the default
    branch directly, never by a merge: by a person's own commit, by the scaffold and the
    migration that install the vault template's, and by the loop's own repair of the log's
    ``merge=union`` rule in ``.gitattributes`` (``LoopRunner._ensure_union_log_merge``).
    Names compare case-folded, as in :func:`is_protected_machine_record`.

    Raises ``ValueError`` if ``rel_path`` is not a legitimate vault-relative path.
    """
    record = machine_record_kind(rel_path)
    if record is not None:
        return _RECORD_NAMES[record]
    parts = tuple(part.casefold() for part in _vault_relative_parts(rel_path))
    if parts[-1] in _GIT_CONTROL_FILES:
        return _GIT_CONTROL_FILE
    if landing == "nothing":
        return None
    if len(parts) == 1:
        return _TOP_LEVEL_LINK if landing == "link" else None
    if parts[0] == _MACHINE_DIR:
        return _LINK_IN_ROOT_MACHINE_FOLDER if landing == "link" else None
    if parts[1] != _MACHINE_DIR:
        return None
    folder = _FOLDERS_READ_THROUGH.get(parts[2:])
    if folder is not None:
        return f"a {landing} where a topic's {folder} belongs"
    return _LINK_IN_MACHINE_FOLDER if landing == "link" else None


def _classify(rel_path: str) -> tuple[Family, str]:
    """Derive ``(family, topic)`` from a validated vault-relative path."""
    parts = _vault_relative_parts(rel_path)
    family = _FAMILY_BY_DIR.get(parts[0])
    if family is not None:
        topic = parts[1] if len(parts) >= _MIN_FAMILY_PARTS_FOR_TOPIC else ""
        return (family, topic)
    if len(parts) == 1:
        return ("page", "")
    return ("page", parts[0])


def _vault_relative_parts(rel_path: str) -> tuple[str, ...]:
    """Split ``rel_path`` into segments, rejecting anything not vault-relative."""
    path = PurePosixPath(rel_path)
    if path.is_absolute():
        raise ValueError(f"path must be vault-relative, got absolute: {rel_path!r}")
    parts = path.parts
    if not parts:
        raise ValueError("path must be a non-empty vault-relative path")
    if ".." in parts:
        # PurePosixPath does not normalize `..`, so an embedded parent segment
        # would otherwise survive into a derived topic.
        raise ValueError(f"path must not escape the vault via '..': {rel_path!r}")
    return parts
