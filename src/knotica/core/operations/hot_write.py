"""``write_hot`` -- replace, remove or leave alone a topic's hot layer, in one ``hot-write`` commit.

The layer is the topic's ``.knotica/HOT.md``; this module is its one writer. The text is
secret-scrubbed and measured before any lock is waited on, so the cap is judged on the bytes
that would be stored and a refusal costs the caller no wait. One transaction then stamps and
writes the layer, deletes it for an empty text, or commits nothing when the stored text already
reads the same (the stamp is not part of that comparison, so the same text asked again keeps its
first writer and time). A dry run measures and says what a write would do, and touches nothing.

The layer lands on the vault's default branch or nowhere: the branch is read again inside the
lock, as the last check before the write. The commit's title carries the layer's size and never
its text.

This module also holds the few edges the session writers share (the mode, the topic, the branch
refusal, the redaction warning); ``progress_append`` takes them from here.
"""

from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal, get_args

from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning, ok, secret_scrubbed_warning
from knotica.core.hot_layer import (
    HARD_LIMIT_BYTES,
    SOFT_LIMIT_BYTES,
    Absent,
    HotRead,
    Present,
    Unreadable,
    hot_path,
    measure,
    read_hot,
    render_stamped,
)
from knotica.core.kept_whole import record_unreadable
from knotica.core.operation_classes import TransactionOperation
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.scrub import RedactedSpan, scrub
from knotica.core.topics import require_topic
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = [
    "WriteMode",
    "held_topic",
    "parse_mode",
    "redaction_warnings",
    "refuse_off_default_branch",
    "write_hot",
]

type WriteMode = Literal["dry-run", "apply"]

MODES: tuple[str, ...] = get_args(WriteMode.__value__)

_REMOVE_TITLE = "remove hot layer"
_DETACHED = "a detached head"


def write_hot(  # noqa: PLR0913 -- the writer's whole input: where, what, how, when, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    hot_text: str,
    *,
    mode: str,
    clock: Callable[[], datetime],
    principal: Principal,
) -> dict[str, Any]:
    """Write ``hot_text`` as ``topic``'s hot layer in one commit, or say what writing it would do.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose layer is written.
        hot_text: The whole new layer; an empty text removes it.
        mode: ``dry-run`` measures and writes nothing; ``apply`` writes.
        clock: The time of the call, timezone-aware, stamped into the layer.
        principal: Who acts, stamped into the layer and recorded in the commit.

    Returns:
        A success envelope ``{topic, mode, bytes, limit_bytes, soft_limit_bytes,
        over_soft_limit, would_change, would_commit}``; with ``apply`` also ``committed`` and
        ``commit`` (``None`` when nothing changed), and a ``SECRET_SCRUBBED`` warning when text
        was redacted. A dry run over the cap answers ``would_commit`` false.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another mode, for ``apply`` of a text over the
            cap (naming the measured size and the cap), or when the vault does not have its
            default branch checked out; ``TOPIC_NOT_FOUND``. In each case nothing was written.
    """
    asked = parse_mode(mode)
    name = held_topic(store, topic)
    body, spans = scrub(hot_text)
    size = measure(body)
    if asked == "apply" and size > HARD_LIMIT_BYTES:
        raise _over_the_cap(size)
    if asked == "dry-run":
        refuse_off_default_branch(vault_root)
        changes = _would_change(_stored(store, name, body), body, size)
        return _answer(name, asked, size, changes, spans)
    return _apply(store, vault_root, name, body, size, spans, clock, principal)


def parse_mode(mode: str) -> WriteMode:
    """``mode`` as one of the two a writer takes, or an ``INVALID_ARGUMENT`` naming them."""
    if mode == "dry-run":
        return "dry-run"
    if mode == "apply":
        return "apply"
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"mode must be one of {'|'.join(MODES)}, got {mode!r}.",
        fix=f"Pass mode as one of: {', '.join(MODES)}.",
    )


def held_topic(store: VaultStore, topic: str) -> str:
    """The normalized name of a topic the vault holds, or ``TOPIC_NOT_FOUND``."""
    try:
        return require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND, f"no topic named '{topic}' exists."
        ) from missing


def refuse_off_default_branch(vault_root: str | PurePath) -> None:
    """Refuse, writing nothing, unless the vault has its default branch checked out now."""
    vcs = VaultVcs(vault_root)
    default = vcs.default_branch()
    checked_out = vcs.current_branch()
    if checked_out == default:
        return
    standing = _DETACHED if checked_out is None else f"{checked_out} checked out"
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{PurePath(vault_root).name} has {standing}, not its default branch {default}.",
        fix=f"Check out {default} in the vault and call again.",
    )


def redaction_warnings(path: str, spans: Sequence[RedactedSpan]) -> tuple[KnoticaWarning, ...]:
    """The one warning naming what the scrub redacted in ``path``, without the secret itself."""
    if not spans:
        return ()
    located = ", ".join(f"{span.pattern} (line {span.line})" for span in spans)
    return (secret_scrubbed_warning(f"Content written to {path} had secrets redacted: {located}."),)


def _apply(  # noqa: PLR0913 -- one transaction's whole input
    store: VaultStore,
    vault_root: str | PurePath,
    name: str,
    body: str,
    size: int,
    spans: Sequence[RedactedSpan],
    clock: Callable[[], datetime],
    principal: Principal,
) -> dict[str, Any]:
    path = hot_path(name)
    title = f"hot layer {size} bytes" if body else _REMOVE_TITLE
    with VaultTransaction(
        store, vault_root, TransactionOperation.HOT_WRITE, name, title, principal=principal
    ) as txn:
        refuse_off_default_branch(vault_root)
        changes = _would_change(_stored(store, name, body), body, size)
        if changes and body:
            txn.write(path, render_stamped(body, clock(), principal))
        elif changes:
            txn.delete(path)
    result = txn.result
    answer = _answer(name, "apply", size, changes, spans)
    answer["committed"] = result.changed
    answer["commit"] = result.commit_sha if result.changed else None
    return answer


def _stored(store: VaultStore, name: str, body: str) -> HotRead:
    """The layer as it stands; a layer no text can be read from is refused a new text.

    The transaction compares what it writes with the stored bytes and cannot read bytes that are
    not text, so only the removal (an empty ``body``) can proceed, which leaves the topic free
    to write again.
    """
    stored = read_hot(store, name)
    if isinstance(stored, Unreadable) and body:
        reason = "it is not UTF-8 text" if stored.reason == "not_utf8" else "it cannot be read"
        record_unreadable(hot_path(name), f"{reason}; write an empty hot_text to remove it first")
    return stored


def _would_change(stored: HotRead, body: str, size: int) -> bool:
    """Whether storing ``body`` differs from the layer as it stands; the stamp is not compared."""
    if not body:
        return not isinstance(stored, Absent)
    return not (isinstance(stored, Present) and stored.size == size and stored.body == body)


def _answer(
    name: str, mode: WriteMode, size: int, changes: bool, spans: Sequence[RedactedSpan]
) -> dict[str, Any]:
    return ok(
        {
            "topic": name,
            "mode": mode,
            "bytes": size,
            "limit_bytes": HARD_LIMIT_BYTES,
            "soft_limit_bytes": SOFT_LIMIT_BYTES,
            "over_soft_limit": size > SOFT_LIMIT_BYTES,
            "would_change": changes,
            "would_commit": changes and size <= HARD_LIMIT_BYTES,
        },
        warnings=redaction_warnings(hot_path(name), spans),
    )


def _over_the_cap(size: int) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"HOT.md would be {size:,} bytes, over its {HARD_LIMIT_BYTES:,}-byte cap.",
        fix=(
            f"Shorten it to {HARD_LIMIT_BYTES:,} bytes or fewer: move detail into the progress"
            " journal (improve action=progress progress_action=append) or into a page, and"
            " leave a one-line pointer behind."
        ),
    )
