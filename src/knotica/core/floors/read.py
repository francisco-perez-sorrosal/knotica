"""Read a change from git: the only place where the floors' judge meets a vault.

A change is read by object id, from commits alone: nothing is checked out, written or locked,
and what stands uncommitted in the work tree is never seen. Two kinds of file are opened and no
other: the Markdown files a snapshot holds the text of, and the records of the topic's own
trials. Nothing at or below a dot name is opened, so no machine record is, a sealed canary
included.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from knotica.core.floors.change import (
    Another,
    Applier,
    Blob,
    Change,
    Entry,
    EntryKind,
    NotText,
    Person,
    Snapshot,
    Text,
    Trial,
    TrialVerdict,
    Unnamed,
    is_page,
    may_be_read,
)
from knotica.core.operation_classes import RecordedCommit, TransactionOperation
from knotica.core.vault_layout import is_dot_location
from knotica.core.vcs import GitError, VaultVcs
from knotica.guillotine.paths import reports_dir

__all__ = ["ChangeReader", "UnreadableChangeError"]

_RECORD_SUFFIX = ".json"
_SHOWN_ID_LENGTH = 12
#: A change needs two snapshots, and the next one on a line usually starts where it ended.
_SNAPSHOTS_KEPT = 4


class UnreadableChangeError(Exception):
    """The change cannot be read at all. The message says why, and never names the vault's place
    on disk: a verdict quotes it, and two clones of one vault are judged alike."""


class ChangeReader:
    """Reads the changes of one vault, each file's text once however many commits hold it."""

    def __init__(self, vcs: VaultVcs) -> None:
        self._vcs = vcs
        self._blobs: dict[str, Blob] = {}
        self._snapshot = lru_cache(maxsize=_SNAPSHOTS_KEPT)(self._read_snapshot)

    def commit(self, topic: str, commit: str, parent: str) -> Change:
        """The change ``commit`` made to ``topic`` against ``parent``, both given by whole id.

        Its trials are those recorded as applied on the parent: one the commit itself brings
        is not among them. Raises :class:`UnreadableChangeError` when git cannot list either
        commit or cannot answer for its files.
        """
        base, after = self._snapshot(parent), self._snapshot(commit)
        trials: list[Trial] = []
        unreadable: list[str] = []
        for name, path in _trial_records(topic, base):
            try:
                trial = self._trial(topic, name, path, base)
            except (_UnreadableRecordError, GitError, ValueError):
                unreadable.append(name)
                continue
            if trial is not None:
                trials.append(trial)
        return Change(topic, base, after, tuple(trials), tuple(unreadable))

    def _read_snapshot(self, commit: str) -> Snapshot:
        shown = commit[:_SHOWN_ID_LENGTH]
        try:
            listed = self._vcs.tree_entries(commit)
            entries = {
                path: Entry(EntryKind(entry.kind), entry.object_id)
                for path, entry in listed.items()
            }
            texts = [
                entry.object_id
                for path, entry in entries.items()
                if entry.kind is EntryKind.FILE and may_be_read(path)
            ]
        except (GitError, ValueError) as error:
            raise UnreadableChangeError(f"git cannot list the files of commit {shown}") from error
        try:
            self._fetch(texts)
        except (GitError, ValueError) as error:
            raise UnreadableChangeError(f"git cannot read the files of commit {shown}") from error
        return Snapshot(commit, entries, self._blobs)

    def _trial(self, topic: str, name: str, path: str, base: Snapshot) -> Trial | None:
        """The trial recorded at ``path``, or ``None`` for a dry run."""
        record = _parse_record(self._record(base.entries[path]))
        if isinstance(record, _DryRun):
            return None
        # Told by the path alone: a page may be gone from the base since its trial.
        passages = tuple(one.text for one in record.passages if is_page(one.path, topic))
        writer = self._vcs.last_writer(base.commit, path)
        applier = _applier(None if writer is None else writer.recorded)
        return Trial(name, record.recommendation, passages, applier)

    def _record(self, entry: Entry) -> Blob:
        if entry.kind is not EntryKind.FILE:
            return NotText("the record is no file of its own")
        self._fetch([entry.object_id])
        return self._blobs[entry.object_id]

    def _fetch(self, object_ids: Iterable[str]) -> None:
        """Hold the text of each object, asking git only for those not held yet."""
        missing = [object_id for object_id in object_ids if object_id not in self._blobs]
        for object_id, content in self._vcs.read_objects(missing).items():
            self._blobs[object_id] = _blob(content)


def _blob(content: bytes | None) -> Blob:
    if content is None:
        return NotText("git can no longer read the file's content")
    try:
        return Text(content.decode("utf-8"))
    except UnicodeDecodeError:
        # The bytes that are no text stand as escapes, so the one rule for a body cuts it here too.
        escaped = Text(content.decode("utf-8", errors="surrogateescape"))
        body = escaped.body.encode("utf-8", errors="surrogateescape")
        return NotText("the file is not UTF-8 text", body)


# The records of trials


class _DryRun(BaseModel):
    """A trial that changed nothing. Nothing else of its record is read, for it clears nothing."""

    status: Literal["dry-run"]


class _Passage(BaseModel):
    path: str
    text: str


class _Applied(BaseModel):
    """What the floors need of an applied trial's record; its other fields are left alone."""

    status: Literal["applied"]
    recommendation: TrialVerdict
    passages: tuple[_Passage, ...]


_Record = _DryRun | _Applied
_RECORD: TypeAdapter[_Record] = TypeAdapter(Annotated[_Record, Field(discriminator="status")])


class _UnreadableRecordError(Exception):
    """A trial's record cannot be read as one."""


def _trial_records(topic: str, base: Snapshot) -> Iterator[tuple[str, str]]:
    """The name and path of each trial recorded for ``topic``, by name."""
    folder = PurePosixPath(reports_dir(topic))
    for path in sorted(base.entries):
        location = PurePosixPath(path)
        if location.parent != folder or location.suffix != _RECORD_SUFFIX:
            continue
        if not is_dot_location(location):
            yield location.stem, path


def _parse_record(blob: Blob) -> _Record:
    if isinstance(blob, NotText):
        raise _UnreadableRecordError(blob.reason)
    try:
        return _RECORD.validate_json(blob.raw)
    except ValidationError as error:
        raise _UnreadableRecordError("the record does not parse") from error


def _applier(recorded: RecordedCommit | None) -> Applier:
    """Who applied the trial whose record a commit wrote, by what the commit's block says.

    Only the guillotine applies a trial. A commit of another operation (a repair that restores
    the record, a page's write the record was squashed into) does not say who did.
    """
    if recorded is None or recorded.operation is not TransactionOperation.GUILLOTINE_VERDICT:
        return Unnamed()
    principal = recorded.principal
    if principal.kind == "human":
        return Person()
    return Another(principal.kind, principal.id)
