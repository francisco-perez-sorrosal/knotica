"""``switch_autonomy`` -- a person switches a topic's unattended work on or off.

The switch is the topic's ``.knotica/autonomy.json``; this module is its one writer, as the
person-only ``autonomy`` operation. The stored record is read inside the transaction (so the
lock holds while it is judged), and a record this build cannot read is refused rather than
built over. Asking for the state a topic already reads as makes no write and no commit; a
topic with no record reads as off. Fields a newer build stored are kept.

A refusal raises: the transaction refuses a principal that is not a person before anything is
touched, a topic the vault does not hold is ``TOPIC_NOT_FOUND`` and an unreadable record is
``RECORD_UNREADABLE``.
"""

from pathlib import PurePath
from typing import Any, Literal, get_args

from knotica.core.autonomy import SCHEMA_VERSION, AutonomyRecord, autonomy_path
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.kept_whole import (
    Absent,
    Parsed,
    Stored,
    Unreadable,
    read_for_rewrite,
    record_unreadable,
)
from knotica.core.kept_whole import document as kept_whole_document
from knotica.core.operation_classes import TransactionOperation
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.topics import require_topic
from knotica.core.transaction import MergeRefusal, VaultTransaction
from knotica.store import VaultStore

__all__ = ["AutonomyState", "switch_autonomy"]

type AutonomyState = Literal["on", "off"]

STATES: tuple[str, ...] = get_args(AutonomyState.__value__)


def switch_autonomy(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    state: str,
    principal: Principal,
) -> dict[str, Any]:
    """Set ``topic``'s autonomy to ``state`` in one ``autonomy`` commit, or none when it already reads so.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic to switch.
        state: ``on`` or ``off``.
        principal: Who acts; the transaction refuses anyone but a person.

    Returns:
        A success envelope ``{topic, autonomy, changed, commit_sha, message}``; ``commit_sha``
        is ``None`` when nothing changed.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another state, ``TOPIC_NOT_FOUND``,
            ``ACCESS_DENIED`` for a principal that is not a person, or
            ``RECORD_UNREADABLE``, or ``GIT_ERROR`` while a merge is in progress, which is
            left as it stands; in each case nothing was written.
    """
    asked = _asked_state(state)
    name = _existing_topic(store, topic)
    path = autonomy_path(name)
    # Refuse before the lock is taken, so a refusal leaves not even the lock file behind; the
    # record is read again under the lock, which is the reading the act is decided on.
    _readable(read_for_rewrite(store, path, AutonomyRecord), path)
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.AUTONOMY,
        name,
        f"switch {name} {asked}",
        principal=principal,
        refuse_a_merge=MergeRefusal(f"Switching {name}'s loop", PurePath(vault_root).name),
    ) as txn:
        stored = _readable(read_for_rewrite(store, path, AutonomyRecord), path)
        if _reading(stored) != asked:
            record = AutonomyRecord(schema_version=SCHEMA_VERSION, state=asked)
            txn.write(path, kept_whole_document(stored, record))
    result = txn.result
    return ok(
        {
            "topic": name,
            "autonomy": asked,
            "changed": result.changed,
            "commit_sha": result.commit_sha if result.changed else None,
            "message": _message(name, asked, changed=result.changed),
        }
    )


def _asked_state(state: str) -> AutonomyState:
    if state == "on":
        return "on"
    if state == "off":
        return "off"
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"switch_autonomy failed because the state must be one of {'|'.join(STATES)}, got {state!r}.",
        fix=f"Pass state as one of: {', '.join(STATES)}.",
    )


def _existing_topic(store: VaultStore, topic: str) -> str:
    try:
        return require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"switch_autonomy failed because no topic named '{topic}' exists.",
        ) from missing


def _readable(stored: Stored[AutonomyRecord], path: str) -> Absent | Parsed[AutonomyRecord]:
    if isinstance(stored, Unreadable):
        record_unreadable(path, stored.reason)
    return stored


def _reading(stored: Absent | Parsed[AutonomyRecord]) -> AutonomyState:
    """What the stored record reads as: no record is off."""
    return "off" if isinstance(stored, Absent) else stored.value.state


def _message(topic: str, state: AutonomyState, *, changed: bool) -> str:
    held = "is now" if changed else "already reads"
    if state == "off":
        return f"Autonomy of {topic} {held} off: no unattended work touches it."
    return (
        f"Autonomy of {topic} {held} on: the loop daemon works on it from its next cycle,"
        " and its passes may bill."
    )
