"""The retrieval diagnostic's reader: a topic's generations, each read at its own commit.

A generation's manifest is read from the vault as it stands, because it is a record
that never changes once written. What it is judged against is not: the golden set
it was scored on and the pages that existed when it ran are read from the vault's
history at the commit its ``corpus_ref`` names, so a later freeze or a later ingest
never rewrites an earlier evaluation.

The reader gathers, the pure module computes. Manifests come through the store and
history through :class:`~knotica.core.vcs_history.VaultHistoryQueries`, the only
place a git process starts; a generation costs at most three of them: its golden set,
the one listing of the topic's tree that every cited name is looked up in, whatever
the names hold, and one more only to tell a missing commit from a missing golden set
when the golden read finds nothing. Nothing is written, locked or kept between calls.

A generation is read in three steps, its manifest, its golden set and its tree's
listing, and a failure of the operating system or of git in one of them is that
generation's skip reason, never the call's: the window lists it and goes on. The
computation between the reads is not guarded, so a defect in it still surfaces.

Nothing is read through a symbolic link below the vault's root: a record is data
that was written to its own place, so a link standing where one belongs is a hole to
list, never a record to follow.
"""

from __future__ import annotations

import json
from typing import Literal

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import normalize_page_name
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
from knotica.core.vcs import GitError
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

#: What reading one generation's files or objects can fail with: the operating system,
#: git, or text that does not decode. Each read turns these into its own skip reason; a
#: timeout of git is none of them, and is not caught.
_READ_FAILURES = (OSError, GitError, ValueError)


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
    at_commit = _read_at_commit(history, topic, manifest)
    if isinstance(at_commit, str):
        return Skipped(generation=generation, reason=at_commit)
    golden_text, listed = at_commit
    cited = _verified_golden(golden_text, manifest)
    if isinstance(cited, str):
        return Skipped(generation=generation, reason=cited)
    present = _present_pages(manifest, cited, listed)
    rows = tuple(diagnose_question(entry, cited, present) for entry in manifest.entries)
    return Diagnosed(generation=generation, manifest=manifest, rows=rows)


def _read_manifest(store: VaultStore, topic: str, generation: int) -> ParsedManifest | SkipReason:
    path = f"{topic}/{_EVAL_RUNS}/gen-{generation}/{_MANIFEST}"
    try:
        if store.is_linked(path):  # the entry or its manifest is a link: never read through
            return "manifest_unreadable"
        raw = json.loads(store.read_text(path))
    except (*_READ_FAILURES, RecursionError):
        # not to be read (a folder it may not search included), missing, not a file (an
        # entry that is one included), not text, or not JSON (nested deeper than the
        # parser reads)
        return "manifest_unreadable"
    return parse_manifest(raw)


def _read_at_commit(
    history: VaultHistoryQueries, topic: str, manifest: ParsedManifest
) -> tuple[str, frozenset[str]] | SkipReason:
    """The golden set's text and the listing of the topic's tree, at the generation's commit.

    Both are read before the golden set is verified, so a commit whose tree cannot be
    listed reads ``commit_unavailable`` whatever its golden set holds.
    """
    commit = _as_commit(manifest.commit)
    # The path as the topic is spelled: the cited pages are looked up in the listing of
    # that one name, so the golden set must be found under it or not at all.
    path = golden_dataset_path(topic)
    try:
        text = history.read_file_at(commit, path, exact_unicode=True)
        if text is None:
            present = history.commit_present(manifest.commit)
            return "golden_set_unavailable" if present else "commit_unavailable"
    except _READ_FAILURES:
        return "golden_set_unavailable"
    try:
        return text, history.entry_names_under(commit, topic)
    except _READ_FAILURES:
        return "commit_unavailable"


def _verified_golden(text: str, manifest: ParsedManifest) -> CitedPages | SkipReason:
    """The golden set the generation was scored on, proven by the manifest's digest."""
    if body_sha256(text) != manifest.dataset_sha256:
        return "golden_set_unavailable"
    cited = parse_golden(text)
    return "golden_set_unavailable" if cited is None else cited


def _present_pages(
    manifest: ParsedManifest, cited: CitedPages, listed: frozenset[str]
) -> frozenset[str]:
    """The cited page names whose page path the commit's tree holds, exactly as written.

    No other test is made: a name holding a NUL or text that does not encode equals no
    listed name, because a listed name is text git wrote and that decoded strictly.
    """
    names = {page for entry in manifest.entries for page in cited.get(entry.id, ())}
    return frozenset(name for name in names if _page_name(name) in listed)


def _page_name(name: str) -> str | None:
    """A cited name's path below the topic, or ``None`` for one that can never be a page."""
    try:
        return normalize_page_name(name)
    except ValueError:
        return None


def _as_commit(commit: str) -> str:
    """``commit`` peeled to a commit, so a tree or a blob named in its place reads nothing."""
    return f"{commit}^{{commit}}"
