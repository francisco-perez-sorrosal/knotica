"""``record_canary`` -- commit a canary look as an immutable record, the only writer of one.

A look is a canary evaluation (one reading) or one repeat of a canary measurement. Each
act commits its record in one :class:`~knotica.core.transaction.VaultTransaction` before
anything of the look is shown, so the caller prints only what this module returns.

The number of a look is taken inside the transaction, with the vault's lock held: the
looks already taken at the canary set (read through :mod:`knotica.core.canary_looks`) plus
one, so two writers of one vault get consecutive numbers and neither passes the other's.
The record therefore cannot be built before the lock; the caller hands over a builder that
is given the number its record takes (for a measurement, the number of its first run, each
later run taking the next). A record that exists is never rewritten: a path already taken
is refused, not merged.

Both operations are instrument operations, which the transaction refuses to a principal that
is not a person. The commit's subject and the log entry carry the topic and the record's id
and nothing else: the id is a moment and a hash, never a question.
"""

from collections.abc import Callable
from pathlib import PurePath

from knotica.core.canary_looks import next_look, read_measurements, read_readings
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records.canary import CanaryReading, RecordPrincipal
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.core.schema import validated_topic
from knotica.core.transaction import VaultTransaction
from knotica.store import VaultStore

__all__ = ["commit_measurement", "commit_reading"]

_READING = "reading"
_MEASUREMENT = "measurement"


def commit_reading(  # noqa: PLR0913 -- the writer's whole input: where, which, who
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    canary_manifest_sha: str,
    reading_id: str,
    build: Callable[[int], CanaryReading],
    principal: Principal,
) -> CanaryReading:
    """Commit one reading, numbered inside the lock; return the record as committed.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic the canary belongs to.
        canary_manifest_sha: The digest of the canary set the look is taken at; looks are
            counted per set.
        reading_id: The id the record will carry (it names the commit).
        build: Given the look number the lock assigned, the reading that takes it.
        principal: Who acted, recorded in the commit's trailer block.

    Raises:
        KnoticaError: ``ACCESS_DENIED`` for a principal that is not a person,
            ``TOPIC_NOT_FOUND`` or ``INVALID_ARGUMENT`` for a topic the vault cannot take,
            ``INVALID_ARGUMENT`` when the built record is not the one asked for, names another
            principal than ``principal``, or its path is taken. Nothing is written in any of these cases.
    """
    return _commit(
        store,
        vault_root,
        operation=TransactionOperation.CANARY_RECORD,
        kind=_READING,
        topic=topic,
        canary_manifest_sha=canary_manifest_sha,
        record_id=reading_id,
        build=build,
        principal=principal,
    )


def commit_measurement(  # noqa: PLR0913 -- the writer's whole input: where, which, who
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    canary_manifest_sha: str,
    measurement_id: str,
    build: Callable[[int], CanaryMeasurement],
    principal: Principal,
) -> CanaryMeasurement:
    """Commit one measurement; its runs take consecutive looks from the number given.

    Arguments and refusals are those of :func:`commit_reading`; ``build`` is given the number
    of the measurement's first run.
    """
    return _commit(
        store,
        vault_root,
        operation=TransactionOperation.CANARY_NOISE_RECORD,
        kind=_MEASUREMENT,
        topic=topic,
        canary_manifest_sha=canary_manifest_sha,
        record_id=measurement_id,
        build=build,
        principal=principal,
    )


def _commit[R: (CanaryReading, CanaryMeasurement)](  # noqa: PLR0913 -- shared by both writers
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    operation: TransactionOperation,
    kind: str,
    topic: str,
    canary_manifest_sha: str,
    record_id: str,
    build: Callable[[int], R],
    principal: Principal,
) -> R:
    topic = _held_topic(store, topic)
    title = f"Record canary {kind} {record_id}"
    with VaultTransaction(store, vault_root, operation, topic, title, principal=principal) as txn:
        # Read inside the lock: a count taken before it could be passed by another writer.
        offered = next_look(
            read_readings(store, topic), read_measurements(store, topic), canary_manifest_sha
        )
        record = build(offered)
        _refuse_unless_asked_for(record, record_id, topic, canary_manifest_sha, offered)
        _refuse_another_looker(record, principal)
        _refuse_an_existing_record(store, record.record_path)
        txn.write(record.record_path, record.to_json())
    return record


def _held_topic(store: VaultStore, topic: str) -> str:
    try:
        held = validated_topic(topic)
    except ValueError as invalid:
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, f"record_canary failed because {invalid}")
    if not store.exists(held):
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"record_canary failed because no topic named '{held}' exists.",
        )
    return held


def _refuse_unless_asked_for(
    record: CanaryReading | CanaryMeasurement,
    record_id: str,
    topic: str,
    canary_manifest_sha: str,
    offered: int,
) -> None:
    if isinstance(record, CanaryReading):
        identity = (record.reading_id, record.look)
    else:
        identity = (record.measurement_id, record.runs[0].look)
    if (identity, record.topic, record.canary_manifest_sha) != (
        (record_id, offered),
        topic,
        canary_manifest_sha,
    ):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "record_canary failed because the record built is not the one asked for: its id,"
            " topic, canary set and first look must be those given to the writer.",
            fix="Build the record from the look number the writer offers, with the id given.",
        )


def _refuse_another_looker(record: CanaryReading | CanaryMeasurement, principal: Principal) -> None:
    """A record says who took the look; it must be the one the commit's trailers name."""
    if record.principal != RecordPrincipal.of(principal):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "record_canary failed because the record names another principal than the one"
            " committing it.",
            fix="Build the record with the principal that is handed to the writer.",
        )


def _refuse_an_existing_record(store: VaultStore, path: str) -> None:
    if store.exists(path):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"record_canary failed because '{path}' already exists; canary records are"
            " immutable and never rewritten.",
            fix="Look again: every look draws a new id and so a new path.",
        )
