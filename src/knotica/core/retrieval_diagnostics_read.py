"""The retrieval diagnostic's reader: a topic's generations, each read at its own commit.

A generation's manifest is read from the vault as it stands, because it is a record
that never changes once written. What it is judged against is not: the golden set
it was scored on and the pages that existed when it ran are read from the vault's
history at the commit its ``corpus_ref`` names, so a later freeze or a later ingest
never rewrites an earlier evaluation.

The reader gathers, the pure module computes. Manifests come through the store and
history through :class:`~knotica.core.vcs_history.VaultHistoryQueries`, the only
place a git process starts; a generation costs at most two of them (its golden set,
then every cited page in one batch), plus one to tell a missing commit from a
missing golden set when the first read fails, plus one for each cited name that
cannot travel on a line of git's input. Nothing is written, locked or kept between
calls.

Nothing is read through a symbolic link below the vault's root: a record is data
that was written to its own place, so a link standing where one belongs is a hole to
list, never a record to follow.
"""

from __future__ import annotations

import json
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import page_path
from knotica.core.records import body_sha256
from knotica.core.retrieval_diagnostics import (
    Answer,
    CitedPages,
    Detail,
    Diagnosed,
    GenerationDiagnosis,
    ParsedManifest,
    Skipped,
    SkipReason,
    Window,
    diagnose_question,
    generation_of_folder,
    parse_golden,
    parse_manifest,
)
from knotica.core.topics import require_topic
from knotica.core.vcs_history import VaultHistoryQueries
from knotica.evals.golden import golden_dataset_path
from knotica.store import VaultStore

__all__ = [
    "DEFAULT_DIAGNOSTICS_LIMIT",
    "MAX_DIAGNOSTICS_LIMIT",
    "RefusedArgument",
    "read_diagnostics",
    "refused_argument",
]

#: The window a call gets when it names no ``limit``: the newest 100 generations.
DEFAULT_DIAGNOSTICS_LIMIT = 100

#: The largest window one call may ask for, which bounds a call's git processes.
MAX_DIAGNOSTICS_LIMIT = 100

#: The argument a call gets wrong; each surface phrases the refusal in its own words.
RefusedArgument = Literal["limit", "generation", "generation_and_limit"]

#: Where a topic's evaluations leave one ``gen-<N>`` folder each, and the file in it.
_EVAL_RUNS = ".knotica/eval-runs"
_MANIFEST = "manifest.json"


def refused_argument(generation: int | None, limit: int | None) -> RefusedArgument | None:
    """The argument a call must not be made with, or ``None``; ``None`` means omitted.

    Naming both is refused before either value is looked at: the two choose
    different answers, so no value of either makes the pair right.
    """
    if generation is not None and limit is not None:
        return "generation_and_limit"
    if limit is not None and not 1 <= limit <= MAX_DIAGNOSTICS_LIMIT:
        return "limit"
    if generation is not None and generation < 1:
        return "generation"
    return None


def read_diagnostics(
    store: VaultStore,
    history: VaultHistoryQueries,
    topic: str,
    *,
    generation: int | None = None,
    limit: int = DEFAULT_DIAGNOSTICS_LIMIT,
) -> Answer:
    """Diagnose ``topic``'s newest ``limit`` generations, or the one ``generation`` names.

    Raises :class:`~knotica.core.page.TopicNotFoundError` for a topic the vault does
    not hold (or a name that cannot be a topic's), and :class:`KnoticaError`
    (``INVALID_ARGUMENT``) for a generation ``eval-runs`` holds no entry for. A
    generation that cannot be diagnosed is never an error: it is a
    :class:`Skipped` entry naming why. ``limit`` is ignored when ``generation`` is set.
    """
    if not 1 <= limit <= MAX_DIAGNOSTICS_LIMIT:
        raise ValueError(f"limit must be from 1 to {MAX_DIAGNOSTICS_LIMIT}, got {limit}")
    cleaned = require_topic(store, topic)
    recorded = _recorded_generations(store, cleaned)
    if generation is None:
        entries = tuple(_diagnose(store, history, cleaned, n) for n in recorded[-limit:])
        return Window(topic=cleaned, entries=entries, has_more=len(recorded) > limit)
    if generation not in recorded:
        raise _no_recorded_generation(cleaned, generation)
    return Detail(topic=cleaned, entry=_diagnose(store, history, cleaned, generation))


def _recorded_generations(store: VaultStore, topic: str) -> list[int]:
    """The generation numbers of the topic's ``gen-<N>`` entries, ascending.

    An entry that is a file or a link is listed like a folder, so the hole it leaves is
    visible; an ``eval-runs`` that is not a real folder, or is reached through a link,
    holds none.
    """
    eval_runs = f"{topic}/{_EVAL_RUNS}"
    if store.is_linked(eval_runs):
        return []
    try:
        names = store.list_dir(eval_runs)
    except (FileNotFoundError, NotADirectoryError):
        return []
    numbers = (generation_of_folder(name) for name in names)
    return sorted(number for number in numbers if number is not None)


def _no_recorded_generation(topic: str, generation: int) -> KnoticaError:
    return KnoticaError(
        code=ErrorCode.INVALID_ARGUMENT,
        message=(
            f"diagnostics_read failed because topic '{topic}' has no recorded "
            f"generation {generation}"
        ),
        fix=(
            f"Call improve action=diagnostics_read topic={topic} without generation "
            "to list the recorded generations."
        ),
    )


def _diagnose(
    store: VaultStore, history: VaultHistoryQueries, topic: str, generation: int
) -> GenerationDiagnosis:
    """One generation, read in the order its skip reasons are checked."""
    manifest = _read_manifest(store, topic, generation)
    if not isinstance(manifest, ParsedManifest):
        return Skipped(generation=generation, reason=manifest)
    cited = _read_golden(history, topic, manifest)
    if isinstance(cited, str):
        return Skipped(generation=generation, reason=cited)
    present = _present_pages(history, topic, manifest, cited)
    rows = tuple(diagnose_question(entry, cited, present) for entry in manifest.entries)
    return Diagnosed(generation=generation, manifest=manifest, rows=rows)


def _read_manifest(store: VaultStore, topic: str, generation: int) -> ParsedManifest | SkipReason:
    path = f"{topic}/{_EVAL_RUNS}/gen-{generation}/{_MANIFEST}"
    if store.is_linked(path):  # the entry or its manifest is a link: never read through
        return "manifest_unreadable"
    try:
        raw = json.loads(store.read_text(path))
    except (OSError, ValueError, RecursionError):
        # missing, not a file (an entry that is one included), not text, or not JSON
        # (nested deeper than the parser reads)
        return "manifest_unreadable"
    return parse_manifest(raw)


def _read_golden(
    history: VaultHistoryQueries, topic: str, manifest: ParsedManifest
) -> CitedPages | SkipReason:
    """The golden set the generation was scored on, proven by the manifest's digest."""
    try:
        # The path as the topic is spelled: the cited pages are asked of git exactly, so
        # the golden set must be found under that one name or not at all.
        text = history.read_file_at(
            _as_commit(manifest.commit), golden_dataset_path(topic), exact_unicode=True
        )
    except UnicodeDecodeError:
        return "golden_set_unavailable"
    if text is None:
        present = history.commit_present(manifest.commit)
        return "golden_set_unavailable" if present else "commit_unavailable"
    if body_sha256(text) != manifest.dataset_sha256:
        return "golden_set_unavailable"
    cited = parse_golden(text)
    return "golden_set_unavailable" if cited is None else cited


def _present_pages(
    history: VaultHistoryQueries, topic: str, manifest: ParsedManifest, cited: CitedPages
) -> frozenset[str]:
    """The cited page names that exist at the generation's commit, from one batch."""
    names = dict.fromkeys(page for entry in manifest.entries for page in cited.get(entry.id, ()))
    paths = {name: path for name in names if (path := _page_path(topic, name)) is not None}
    found = history.objects_present_at(
        _as_commit(manifest.commit), list(dict.fromkeys(paths.values()))
    )
    return frozenset(name for name, path in paths.items() if path in found)


def _page_path(topic: str, name: str) -> str | None:
    """A cited name's path, or ``None`` for a name that can never be a page, so is absent."""
    try:
        return page_path(topic, name)
    except ValueError:
        return None


def _as_commit(commit: str) -> str:
    """``commit`` peeled to a commit, so a tree or a blob named in its place reads nothing."""
    return f"{commit}^{{commit}}"
