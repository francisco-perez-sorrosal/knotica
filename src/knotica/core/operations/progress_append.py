"""``append_progress`` -- add one entry to the end of a topic's progress journal, in one commit.

The journal is the topic's ``.knotica/progress.md``; this module is its one writer. An entry is
validated before any lock is waited on. The vault's lock is then held across reading the stored
bytes, taking the next free id and committing, so two appends that meet are serialised, both
land and neither takes the other's id; the commit's title can therefore name the id the entry
really took. The file written is the stored bytes, a separator and the entry, and nothing else,
so every earlier byte stays (``progress_journal.append``).

An entry lands on the vault's default branch or nowhere: the branch is read again inside the lock,
as the last check before the write. The commit's title carries the entry's id and never its title
or text. The secret scrub the transaction applies to what it writes redacts the file, not the
answer, which repeats what the caller sent; the warning says what was redacted.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import PurePath
from typing import Any

from knotica.core.errors import ErrorCode, KnoticaError, KnoticaWarning, ok
from knotica.core.kept_whole import record_unreadable
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.hot_write import (
    held_topic,
    parse_mode,
    refuse_off_default_branch,
)
from knotica.core.principal import Principal
from knotica.core.progress_journal import (
    ENTRY_AT_FORMAT,
    ProgressEntry,
    append,
    journal_path,
    next_entry_id,
    parse_journal,
    validate,
)
from knotica.core.transaction import VaultTransaction, vault_mutation_span
from knotica.store import VaultStore

__all__ = ["append_progress", "entry_wire", "next_entry", "stored_journal"]


def append_progress(  # noqa: PLR0913 -- the writer's whole input: where, what, how, when, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    title: str,
    body: str,
    work_item: str,
    *,
    mode: str,
    clock: Callable[[], datetime],
    principal: Principal,
) -> dict[str, Any]:
    """Append one entry to ``topic``'s journal in one commit, or answer the entry it would add.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose journal grows.
        title: One line, 1 to 100 characters, safe in a commit subject.
        body: 1 to 2,048 bytes, with no line that reads as an entry's heading.
        work_item: Empty, or up to 64 of letters, digits and ``.``, ``_``, ``/``, ``-``.
        mode: ``dry-run`` answers the entry and writes nothing; ``apply`` appends it.
        clock: The time of the call, timezone-aware; the entry's id is taken from it.
        principal: Who acts, written into the entry's heading and recorded in the commit.

    Returns:
        A success envelope ``{topic, mode, entry, committed, commit}``; ``entry`` holds ``id``,
        ``at``, ``principal`` (``kind``, ``id``, ``surface``), ``title``, ``work_item`` and
        ``body``; ``commit`` is ``None`` for a dry run. A ``SECRET_SCRUBBED`` warning rides along
        when the file redacted text.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another mode, a field outside its limits or a
            vault without its default branch checked out; ``TOPIC_NOT_FOUND``;
            ``RECORD_UNREADABLE`` for a journal that is not text; ``LOCK_BUSY``. In each case
            nothing was written.
    """
    asked = parse_mode(mode)
    name = held_topic(store, topic)
    _refuse_a_bad_entry(title, body, work_item)
    path = journal_path(name)
    if asked == "dry-run":
        refuse_off_default_branch(vault_root)
        entry = next_entry(stored_journal(store, path), title, body, work_item, clock(), principal)
        return _answer(name, asked, entry, principal, committed=None)
    with vault_mutation_span(vault_root):
        stored = stored_journal(store, path)
        entry = next_entry(stored, title, body, work_item, clock(), principal)
        with VaultTransaction(
            store,
            vault_root,
            TransactionOperation.PROGRESS_APPEND,
            name,
            f"progress entry {entry.id}",
            principal=principal,
        ) as txn:
            refuse_off_default_branch(vault_root)
            txn.write(path, append(stored, entry))
    result = txn.result
    return _answer(
        name,
        asked,
        entry,
        principal,
        committed=result.commit_sha,
        warnings=result.warnings(),
    )


def _refuse_a_bad_entry(title: str, body: str, work_item: str) -> None:
    problem = validate(title, body, work_item)
    if problem is not None:
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, problem.message, fix=problem.fix)


def stored_journal(store: VaultStore, path: str) -> str:
    """The journal's stored text; an absent file is an empty journal, bytes that are not text a refusal.

    Read with its line endings as stored: the append writes this text back whole, so every byte of
    it must be the byte that was stored.
    """
    try:
        return store.read_text_as_stored(path)
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        record_unreadable(path, "it is not UTF-8 text")
    except OSError:
        record_unreadable(path, "it cannot be read")


def next_entry(  # noqa: PLR0913 -- one entry's fields and its context
    stored: str,
    title: str,
    body: str,
    work_item: str,
    at: datetime,
    principal: Principal,
) -> ProgressEntry:
    """The entry an append at ``at`` would add to the journal as stored: the next free id, no write."""
    taken = {entry.id for entry in parse_journal(stored)[0]}
    return ProgressEntry(
        next_entry_id(taken, at), principal.kind, principal.id, title, work_item, body
    )


def entry_wire(entry: ProgressEntry, principal: Principal) -> dict[str, Any]:
    """The entry as an answer words it, a dry run's and an applied one's alike."""
    return {
        "id": entry.id,
        "at": entry.at.strftime(ENTRY_AT_FORMAT),
        "principal": {"kind": principal.kind, "id": principal.id, "surface": principal.surface},
        "title": entry.title,
        "work_item": entry.work_item,
        "body": entry.body,
    }


def _answer(  # noqa: PLR0913 -- the answer's parts
    name: str,
    mode: str,
    entry: ProgressEntry,
    principal: Principal,
    *,
    committed: str | None,
    warnings: tuple[KnoticaWarning, ...] = (),
) -> dict[str, Any]:
    return ok(
        {
            "topic": name,
            "mode": mode,
            "entry": entry_wire(entry, principal),
            "committed": committed is not None,
            "commit": committed,
        },
        warnings=warnings,
    )
