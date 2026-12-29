"""The one writer of the records of the floors' verdicts, as the ``floors-verdict`` operation.

:func:`record_floor_verdict` keeps a verdict before its candidate is evaluated;
:func:`record_fate` says later what became of the candidate. Each makes one commit on the default
branch, or none when the default branch already holds what it was given.

What is kept is what the branch's tip holds, which is all a reader sees, and it is read under the
lock. One already kept stands, whoever judges the same things again; only its fate is ever
replaced, and fields a newer build stored stay. A record this build cannot read is refused with
``RECORD_UNREADABLE`` and never written over: it may hold a failure. So is one the work tree does
not hold as it was committed. Two things alone may differ there, because a writer killed before
its commit leaves them: a verdict no commit holds, and another fate. The next call commits its own.
The commit's title, and so the log, names the verdict and its outcome and never quotes a finding.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import Any, NoReturn

from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning, secret_scrubbed_warning
from knotica.core.floors.recorded import (
    FATE_FIELDS,
    Fate,
    UnreadableRecord,
    VerdictRecord,
    committed_record,
    parsed_record,
    record_unreadable,
    verdict_record_path,
)
from knotica.core.floors.verdict import Floor, Outcome
from knotica.core.kept_whole import Parsed
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.hot_write import refuse_off_default_branch
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.scrub import scrub
from knotica.core.topics import require_topic
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = ["RecordedVerdict", "record_fate", "record_floor_verdict"]


@dataclass(frozen=True)
class RecordedVerdict:
    """The record as the vault now holds it, and the commit that wrote it, if one was needed."""

    record: VerdictRecord
    commit: str | None
    warnings: tuple[KnoticaWarning, ...]


def record_floor_verdict(
    store: VaultStore,
    vault_root: str | PurePath,
    record: VerdictRecord,
    *,
    principal: Principal,
) -> RecordedVerdict:
    """Keep ``record`` in one commit, or answer the one already kept under its id.

    ``principal`` is who commits, the gate; who judged is the record's own field.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` when another verdict is kept under the id, when the
            record does not name its topic as the vault does, when the default branch is not
            checked out, or when hiding a secret would break the record; ``RECORD_UNREADABLE``;
            ``TOPIC_NOT_FOUND``; ``LOCK_BUSY``. Nothing was written.
    """
    topic = _existing_topic(store, vault_root, record.verdict.topic)
    if topic != record.verdict.topic:
        _refuse_a_topic_misspelled(record, topic)
    path = verdict_record_path(topic, record.id)
    title = f"{record.id} {record.verdict.outcome.value}"
    with _transaction(store, vault_root, topic, title, principal) as txn:
        refuse_off_default_branch(vault_root)
        kept, left = _stored(store, vault_root, topic, record.id)
        if kept is None:
            if left is not None:
                _refuse_another_verdict(left.value, record)
            written = _write(txn, store, path, record.model_dump(mode="json"), held={})
        else:
            _refuse_another_verdict(kept.value, record)
            written = _Written(kept.value)
    return _recorded(written, txn)


def record_fate(
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    verdict_id: str,
    fate: Fate,
    *,
    principal: Principal,
) -> RecordedVerdict:
    """Say what became of the candidate of a kept verdict, in one commit; none when it says so.

    Raises:
        KnoticaError: as :func:`record_floor_verdict`, and ``INVALID_ARGUMENT`` when no verdict
            of that id is kept. Nothing was written.
    """
    name = _existing_topic(store, vault_root, topic)
    path = verdict_record_path(name, verdict_id)
    title = " ".join((verdict_id, fate.state, getattr(fate, "refusal_reason", ""))).strip()
    with _transaction(store, vault_root, name, title, principal) as txn:
        refuse_off_default_branch(vault_root)
        kept, _ = _stored(store, vault_root, name, verdict_id)
        if kept is None:
            _refuse_no_such_verdict(verdict_id, name)
        written = _Written(kept.value)
        if kept.value.fate != fate:
            # The mapping as stored, not the model, so what this build does not know stays.
            later = {key: kept.raw["fate"][key] for key in kept.raw["fate"].keys() - FATE_FIELDS}
            body = {**kept.raw, "fate": {**fate.model_dump(mode="json"), **later}}
            written = _write(txn, store, path, body, held=kept.raw)
    return _recorded(written, txn)


def _transaction(
    store: VaultStore, vault_root: str | PurePath, topic: str, title: str, principal: Principal
) -> VaultTransaction:
    return VaultTransaction(
        store, vault_root, TransactionOperation.FLOORS_VERDICT, topic, title, principal=principal
    )


def _existing_topic(store: VaultStore, vault_root: str | PurePath, topic: str) -> str:
    """The topic's name, when the default branch holds a folder spelled so.

    The disk alone may find a folder under another spelling (its letter case, its Unicode form),
    and a record named by that spelling is one no reader looks for.
    """
    try:
        name = require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise _no_such_topic(topic) from missing
    vcs = VaultVcs(vault_root)
    held = vcs.tree_entries(vcs.ref_sha(vcs.default_ref()))
    if not any(path.partition("/")[0] == name for path in held):
        raise _no_such_topic(topic)
    return name


# --- what is stored -----------------------------------------------------------------------------------


def _stored(
    store: VaultStore, vault_root: str | PurePath, topic: str, verdict_id: str
) -> tuple[Parsed[VerdictRecord] | None, Parsed[VerdictRecord] | None]:
    """The record the tip holds and the one in the work tree, which differ in the fate at most."""
    path = verdict_record_path(topic, verdict_id)
    kept = committed_record(VaultVcs(vault_root), topic, verdict_id)
    if kept is None:
        way_out = f"No commit holds {path}: look at it, move it elsewhere and call again."
        return None, _in_work_tree(store, path, way_out)
    way_out = f"Put {path} back as the default branch holds it and call again."
    left = _in_work_tree(store, path, way_out)
    if left is None:
        gone = UnreadableRecord(path, "its file is gone from the work tree", way_out)
        raise record_unreadable(gone)
    if _but_for_the_fate(left.raw) != _but_for_the_fate(kept.raw):
        changed = UnreadableRecord(path, "its file holds changes no commit has", way_out)
        raise record_unreadable(changed)
    return kept, left


def _in_work_tree(store: VaultStore, path: str, way_out: str) -> Parsed[VerdictRecord] | None:
    """The record in the file at ``path``, or nothing; a file that is not that record is refused."""
    if store.is_linked(path):
        raise record_unreadable(UnreadableRecord(path, "it is a link, or lies behind one", way_out))
    try:
        text = store.read_text(path)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        fault = f"it cannot be read as text ({type(error).__name__})"
        raise record_unreadable(UnreadableRecord(path, fault, way_out)) from error
    record = parsed_record(path, text)
    if isinstance(record, UnreadableRecord):
        raise record_unreadable(replace(record, way_out=record.way_out or way_out))
    return Parsed(record, json.loads(text))


def _but_for_the_fate(stored: Mapping[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in stored.items() if name != "fate"}


# --- what is written ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Written:
    """A record as the vault will hold it, and what its writing has to say."""

    record: VerdictRecord
    warnings: tuple[KnoticaWarning, ...] = ()


def _write(
    txn: VaultTransaction,
    store: VaultStore,
    path: str,
    body: Mapping[str, Any],
    *,
    held: Mapping[str, Any],
) -> _Written:
    """Declare the record, its secrets hidden, unless the tip already holds it, as ``held``."""
    given = parsed_record(path, _as_text(body))
    if isinstance(given, UnreadableRecord):
        raise _no_record(given)
    # Each value as it reads, before JSON escapes the quotes and line breaks a secret is known by.
    clean, hidden = _without_secrets(body)
    text = _as_text(clean)
    record = parsed_record(path, text)
    # What is still found spans two values, so hiding it would take what lies between with it.
    if isinstance(record, UnreadableRecord) or scrub(text)[1]:
        raise _broken_by_a_secret(path)
    if clean != held:
        # The transaction compares with the disk, not with the tip: text a killed writer left there
        # would never be committed, so it is written once more with a blank line after it.
        left_there = store.exists(path) and store.read_text(path) == text
        txn.write(path, f"{text}\n" if left_there else text)
    return _Written(record, _warnings(path, hidden))


def _as_text(body: Mapping[str, Any]) -> str:
    return json.dumps(body, ensure_ascii=False, indent=2) + "\n"


def _without_secrets(value: Any) -> tuple[Any, tuple[str, ...]]:
    """``value`` with the secrets in each of its texts hidden, and the kinds that were."""
    if isinstance(value, str):
        clean, spans = scrub(value)
        return clean, tuple(span.pattern for span in spans)
    if isinstance(value, Mapping):
        parts = {name: _without_secrets(part) for name, part in value.items()}
        kinds = tuple(kind for _, found in parts.values() for kind in found)
        return {name: clean for name, (clean, _) in parts.items()}, kinds
    if isinstance(value, list):
        items = [_without_secrets(item) for item in value]
        return [clean for clean, _ in items], tuple(kind for _, found in items for kind in found)
    return value, ()


def _warnings(path: str, hidden: tuple[str, ...]) -> tuple[KnoticaWarning, ...]:
    if not hidden:
        return ()
    kinds = ", ".join(hidden)
    return (secret_scrubbed_warning(f"Content written to {path} had secrets redacted: {kinds}."),)


def _recorded(written: _Written, txn: VaultTransaction) -> RecordedVerdict:
    result = txn.result
    return RecordedVerdict(
        written.record, result.commit_sha if result.changed else None, written.warnings
    )


# --- what is refused ----------------------------------------------------------------------------------


def _no_such_topic(topic: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.TOPIC_NOT_FOUND,
        f"record_floor_verdict failed because no topic named '{topic}' exists.",
    )


def _refuse_a_topic_misspelled(record: VerdictRecord, topic: str) -> NoReturn:
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"The verdict {record.id!r} was not recorded: it names its topic"
        f" {record.verdict.topic!r}, and the vault names it {topic!r}.",
        fix=f"Judge the candidate again under the topic {topic}.",
    )


def _no_record(given: UnreadableRecord) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"The verdict was not recorded at {given.path}, for it could not be read back:"
        f" {given.reason}.",
        fix="Report this: a record was built that holds what no record may.",
    )


def _broken_by_a_secret(path: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"The verdict was not recorded at {path}: hiding what looks like a secret in its"
        " findings would lose a part of the record.",
        fix="Take the secret out of the candidate's pages, commit and judge it again.",
    )


def _refuse_another_verdict(kept: VerdictRecord, record: VerdictRecord) -> None:
    """The same things judged by the same rules give the same outcomes; only wording may differ."""
    if _outcomes(kept) != _outcomes(record):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"The verdict {record.id} was not recorded: another verdict, with other outcomes, is"
            " kept under that id.",
            fix="Report this: the rules changed what they decide and kept their version.",
        )


def _outcomes(record: VerdictRecord) -> tuple[Outcome, ...]:
    verdict = record.verdict
    return (verdict.outcome, *(verdict.of(floor).outcome for floor in Floor))


def _refuse_no_such_verdict(verdict_id: str, topic: str) -> NoReturn:
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"No verdict {verdict_id} is kept in {topic}, so nothing can be said of its candidate.",
        fix="Record the verdict first.",
    )
