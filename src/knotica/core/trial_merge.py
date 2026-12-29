"""What merging a candidate into the wiki would leave, tried in a clone that is thrown away.

:func:`trial_merge` makes the merge the gate lands a candidate with, its guard included, on the
default branch's newest commit, and hands over the clone that holds the result while the caller
reads it. The vault is only read: nothing of it is written, checked out or locked.
:func:`wiki_digest` names the state of the wiki a judgement of that result stands on.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from knotica.core.operation_classes import MergeOperation
from knotica.core.principal import Principal
from knotica.core.transaction import LOG_PATH
from knotica.core.vcs import GitError, MachineRecordMergeError, VaultVcs, discarded_clone
from knotica.evals.harness.scratch import new_scratch_directory

__all__ = [
    "AlreadyIn",
    "CannotMerge",
    "Merged",
    "Trial",
    "TrialMergeError",
    "trial_merge",
    "wiki_digest",
]

_SCRATCH_PREFIX = "knotica-trial-"
_CLONE_NAME = "vault"


@dataclass(frozen=True)
class Merged:
    """The candidate merges. ``commit`` is the merge, and only ``vcs``, the clone's, holds it."""

    vcs: VaultVcs
    commit: str
    base: str


@dataclass(frozen=True)
class AlreadyIn:
    """The default branch holds the candidate, so there is nothing to merge."""

    base: str


@dataclass(frozen=True)
class CannotMerge:
    """The candidate can never be merged as it stands.

    ``paths`` are what conflicts or what the merge guard refuses, empty only when the candidate
    shares no history with the default branch.
    """

    reason: Literal["merge_conflicted", "merge_guarded"]
    paths: tuple[str, ...]
    base: str


#: ``base`` is always the default branch's newest commit, the one the candidate was tried on.
Trial = Merged | AlreadyIn | CannotMerge


class TrialMergeError(Exception):
    """No trial could be made, which says nothing about the candidate.

    The message never holds git's own, which names the clone's place on disk: a verdict may
    quote it. The cause carries that one.
    """

    def __init__(self) -> None:
        super().__init__("the trial merge could not be made")


@contextmanager
def trial_merge(vcs: VaultVcs, commit: str, *, run: Principal) -> Iterator[Trial]:
    """Try the gate's merge of ``commit``, a whole id, and delete the clone when the block ends.

    ``run`` is recorded on a merge nobody keeps. Raises :class:`TrialMergeError` before the block
    starts when git could not make the trial; what the block itself raises passes as it is.
    """
    with _faults_named():
        base = _default_tip(vcs)
        answered = _answer_without_a_merge(vcs, commit, base)
    if answered is not None:
        yield answered
        return
    with _faults_named():
        scratch = new_scratch_directory(_SCRATCH_PREFIX)
    with discarded_clone(scratch):
        with _faults_named():
            trial = _merge_in(vcs.clone_to(scratch / _CLONE_NAME, base), commit, base, run)
        yield trial


def wiki_digest(vcs: VaultVcs, commit: str) -> str:
    """Name the wiki's state at ``commit``: SHA-256 over its tree as git lists it, in git's order.

    Every entry counts with its mode, object id and path, but for the log and whatever stands at
    or below a dot name. So a record of the loop, of a verdict or of a measurement never moves it,
    and any other file does, the guillotine's trials among them. Raises ``GitError`` when git
    cannot list the tree.
    """
    # The exact listing: ``tree_entries`` answers a kind in place of the mode.
    listing = vcs._run_bytes(["ls-tree", "-r", "-z", "--full-tree", commit])
    digest = hashlib.sha256()
    for entry in listing.split(b"\0")[:-1]:
        _, _, path = entry.partition(b"\t")
        if _is_of_the_wiki(path):
            digest.update(entry + b"\0")
    return digest.hexdigest()


def _is_of_the_wiki(path: bytes) -> bool:
    if path == LOG_PATH.encode():
        return False
    return not any(part.startswith(b".") for part in path.split(b"/"))


@contextmanager
def _faults_named() -> Iterator[None]:
    """Raise whatever git, its process or the disk fails with as a :class:`TrialMergeError`."""
    try:
        yield
    except (GitError, OSError, ValueError, subprocess.SubprocessError) as error:
        raise TrialMergeError from error


def _default_tip(vcs: VaultVcs) -> str:
    tip = vcs.default_tip()
    if tip is None:
        raise TrialMergeError
    return tip


def _answer_without_a_merge(vcs: VaultVcs, commit: str, base: str) -> Trial | None:
    """The answer the two histories alone give, or ``None`` when only a merge can tell."""
    # Read first: it fails on a commit git cannot read, which has no merge base to show either.
    if not vcs.commits_beyond(commit, base):
        return AlreadyIn(base)
    if not vcs.merge_bases(base, commit):
        return CannotMerge("merge_conflicted", (), base)
    return None


def _merge_in(clone: VaultVcs, commit: str, base: str, run: Principal) -> Trial:
    """Merge ``commit`` where ``clone`` stands, on ``base``, by the call the gate lands work with."""
    try:
        merged = clone.merge_branch(
            commit, principal=run, operation=MergeOperation.GATE_MERGE, no_ff=True
        )
    except MachineRecordMergeError as refusal:
        return CannotMerge("merge_guarded", refusal.paths, base)
    except GitError:
        conflicted = tuple(clone.unmerged_paths())
        if not conflicted:
            raise
        return CannotMerge("merge_conflicted", conflicted, base)
    return Merged(clone, merged, base)
