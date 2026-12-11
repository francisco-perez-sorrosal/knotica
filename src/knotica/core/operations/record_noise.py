"""``record_noise`` -- commit one noise measurement as an immutable record.

A repeat run keeps its scores in memory and hands the finished
:class:`~knotica.core.records.NoiseMeasurement` here. The operation opens exactly
one :class:`~knotica.core.transaction.VaultTransaction` and writes the one file at
the record's own path, under the topic's machine folder, so the commit changes
nothing else besides the activity log: never ``metrics.jsonl``, an eval-run
manifest or the loop state. The measurement id is unique by construction, and a
path that already exists is refused rather than overwritten, so a record, once
written, is never rewritten.

The existence check runs inside the transaction, under the vault lock, so two
writers of the same id cannot both pass it. A topic the vault does not hold is
refused before the transaction opens, as the other writing operations refuse it.
A record is a record of what a run produced, not a decision: any principal the
access decision lets operate may write one.
"""

from pathlib import PurePath

from knotica.core.errors import ErrorCode, KnoticaError, err, ok
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement
from knotica.core.schema import validated_topic
from knotica.core.transaction import VaultTransaction
from knotica.store import VaultStore


def record_noise(
    store: VaultStore,
    vault_root: str | PurePath,
    measurement: NoiseMeasurement,
    *,
    principal: Principal,
) -> dict[str, object]:
    """Write one measurement record on the live vault's default branch, in one commit.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root (operations are config-agnostic).
        measurement: The finished record; its ``record_path`` names where it lands.
        principal: Who acted, recorded in the commit's trailer block.

    Returns:
        A success envelope with pointer ``{path, commit_sha, changed}`` (plus any
        secret-scrub warnings), a ``TOPIC_NOT_FOUND`` failure envelope when the vault
        holds no such topic, or an ``INVALID_ARGUMENT`` one when the topic is not
        topic-shaped or a record already exists at the path.
    """
    try:
        topic = validated_topic(measurement.topic)
    except ValueError as invalid:
        return err(ErrorCode.INVALID_ARGUMENT, f"record_noise failed because {invalid}")
    if not store.exists(topic):
        return err(
            ErrorCode.TOPIC_NOT_FOUND,
            f"record_noise failed because no topic named '{topic}' exists.",
        )
    path = measurement.record_path
    try:
        with VaultTransaction(
            store,
            vault_root,
            TransactionOperation.NOISE_RECORD,
            measurement.topic,
            f"Record noise measurement {measurement.measurement_id}",
            principal=principal,
        ) as txn:
            _refuse_an_existing_record(store, path)
            txn.write(path, measurement.to_json())
    except KnoticaError as refused:
        return refused.envelope()
    result = txn.result
    pointer = {"path": path, "commit_sha": result.commit_sha, "changed": result.changed}
    return ok(pointer, warnings=result.warnings())


def _refuse_an_existing_record(store: VaultStore, path: str) -> None:
    if store.exists(path):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"record_noise failed because '{path}' already exists; measurement records are"
            " immutable and never rewritten.",
            fix="Measure again: every run draws a new measurement id and so a new path.",
        )
