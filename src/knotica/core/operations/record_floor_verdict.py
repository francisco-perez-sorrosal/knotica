"""The one writer of the records of the floors' verdicts, as the ``floors-verdict`` operation.

:func:`record_floor_verdict` keeps a verdict before its candidate is evaluated;
:func:`record_fate` says later what became of the candidate. Each makes one commit on the default
branch, or none when the vault already holds what it was given.

The stored record is read under the lock. One already kept stands, whoever judges the same things
again; only its fate is ever replaced, and fields a newer build stored stay. A record this build
cannot read is refused with ``RECORD_UNREADABLE`` and never written over: it may hold a failure.
The commit's title, and so the log, names the verdict and its outcome and never quotes a finding.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, NoReturn

from pydantic import ValidationError

from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning
from knotica.core.floors.recorded import (
    Fate,
    UnreadableRecord,
    VerdictRecord,
    misplaced,
    record_unreadable,
    verdict_record_path,
)
from knotica.core.floors.verdict import Floor, Outcome
from knotica.core.kept_whole import Absent, Parsed, Unreadable, read_for_rewrite
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.hot_write import refuse_off_default_branch
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.scrub import scrub
from knotica.core.topics import require_topic
from knotica.core.transaction import VaultTransaction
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
            default branch is not checked out, or when hiding a secret would break the record;
            ``RECORD_UNREADABLE``; ``TOPIC_NOT_FOUND``; ``LOCK_BUSY``. Nothing was written.
    """
    topic = _existing_topic(store, record.verdict.topic)
    path = verdict_record_path(topic, record.id)
    title = f"{record.id} {record.verdict.outcome.value}"
    with _transaction(store, vault_root, topic, title, principal) as txn:
        refuse_off_default_branch(vault_root)
        stored = _stored(store, path)
        if isinstance(stored, Absent):
            kept = _write(txn, path, record.model_dump(mode="json"))
        else:
            _refuse_another_verdict(stored.value, record)
            kept = stored.value
    return _recorded(kept, txn)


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
    name = _existing_topic(store, topic)
    path = verdict_record_path(name, verdict_id)
    title = " ".join((verdict_id, fate.state, getattr(fate, "refusal_reason", ""))).strip()
    with _transaction(store, vault_root, name, title, principal) as txn:
        refuse_off_default_branch(vault_root)
        stored = _stored(store, path)
        if isinstance(stored, Absent):
            _refuse_no_such_verdict(verdict_id, name)
        kept = stored.value
        if kept.fate != fate:
            # The mapping as stored, not the model, so what this build does not know stays.
            kept = _write(txn, path, {**stored.raw, "fate": fate.model_dump(mode="json")})
    return _recorded(kept, txn)


def _transaction(
    store: VaultStore, vault_root: str | PurePath, topic: str, title: str, principal: Principal
) -> VaultTransaction:
    return VaultTransaction(
        store, vault_root, TransactionOperation.FLOORS_VERDICT, topic, title, principal=principal
    )


def _existing_topic(store: VaultStore, topic: str) -> str:
    try:
        return require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"record_floor_verdict failed because no topic named '{topic}' exists.",
        ) from missing


def _stored(store: VaultStore, path: str) -> Absent | Parsed[VerdictRecord]:
    """The record at ``path``, or nothing; a file that is not that record is refused."""
    stored = read_for_rewrite(store, path, VerdictRecord)
    if isinstance(stored, Unreadable):
        raise record_unreadable(UnreadableRecord(path, stored.reason))
    if isinstance(stored, Parsed) and (another := misplaced(stored.value, path)):
        raise record_unreadable(another)
    return stored


def _write(txn: VaultTransaction, path: str, body: Mapping[str, Any]) -> VerdictRecord:
    """Declare the record and return it as the vault will hold it, its secrets hidden."""
    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    hidden, spans = scrub(text)
    # Each field has a line of its own, so what is hidden across a line takes fields with it.
    if any("\n" in text[span.start : span.end] for span in spans):
        raise _broken_by_a_secret(path)
    try:
        kept = VerdictRecord.model_validate_json(hidden)
    except ValidationError as broken:
        raise _broken_by_a_secret(path) from broken
    txn.write(path, text)
    return kept


def _broken_by_a_secret(path: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"The verdict was not recorded at {path}: hiding what looks like a secret in its"
        " findings would lose a part of the record.",
        fix="Take the secret out of the candidate's pages, commit and judge it again.",
    )


def _recorded(kept: VerdictRecord, txn: VaultTransaction) -> RecordedVerdict:
    result = txn.result
    return RecordedVerdict(
        kept, result.commit_sha if result.changed else None, tuple(result.warnings())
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
