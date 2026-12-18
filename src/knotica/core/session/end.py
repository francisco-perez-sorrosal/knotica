"""A session's end: the refusal of an unclean exit, the progress entry, and the claim's fate.

``end`` refuses by argument first, in one order: the entry's own rules (the journal's), the topic,
the journal's readability, the writer floor, then the outcome against the open claim of the named
item. Only then does it ask which of the five conditions of an unclean exit hold. ``judge_exit``
is that question over facts already read; ``end`` reads them: the vault's own checkout (three
conditions), and, when the named item has an open claim, its own copy of the vault (the fourth)
and what the merge guard would refuse among its commits (the fifth, a refusal only when the claim
is published and a note when it is kept open).

A dry run answers the conditions, the entry that would be appended, what would become of the
claim and the notes, and writes nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePath
from typing import Any

from knotica.core import writer_floor
from knotica.core.branch_namespaces import WORK_CLAIM_PREFIX, published_branch
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.kept_whole import record_unreadable
from knotica.core.operations.hot_write import held_topic, parse_mode
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import Principal
from knotica.core.progress_journal import (
    ENTRY_AT_FORMAT,
    ProgressEntry,
    journal_path,
    next_entry_id,
    parse_journal,
    validate,
)
from knotica.core.session.checkout import CheckoutFacts, OffDefaultBranch, checkout_facts
from knotica.core.session.claim import ClaimName
from knotica.core.session.work_item import Outcome, UncleanCondition, fold, parse_work_item
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import VaultStore

__all__ = ["Exit", "Finding", "OpenClaim", "end", "judge_exit"]

#: How many of a condition's files an answer lists; its count is always whole.
LISTED_PATHS = 10


@dataclass(frozen=True)
class Finding:
    """One condition that holds, or one note: what it is, the way out, and the files it names.

    ``paths`` is ``None`` for a finding that names no files; the conditions that do name them
    (uncommitted changes, the copy's changes, the guarded files) give every one.
    """

    condition: UncleanCondition
    message: str
    fix: str
    paths: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Exit:
    """What stands between a session and its end: the conditions that refuse it, and the notes."""

    unclean: tuple[Finding, ...]
    notes: tuple[Finding, ...]


@dataclass(frozen=True)
class OpenClaim:
    """An open claim as the end reads it, at one moment.

    ``copy`` is where git has the claim's own copy of the vault registered, ``None`` when none is;
    its folder may be gone (deleted by hand), and then ``copy_changes``, its uncommitted paths,
    is empty; ``guarded`` pairs each file the claim's commits
    changed that no merge may bring in with what the guard calls it.
    """

    name: ClaimName
    tip: str
    commits: int
    copy: Path | None
    copy_changes: tuple[str, ...]
    guarded: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _Request:
    """The caller's arguments, as they reach the plan and, with ``apply``, the entry."""

    topic: str
    title: str
    body: str
    work_item: str
    outcome: Outcome | None


@dataclass(frozen=True)
class _Plan:
    topic: str
    stored_journal: str
    claim: OpenClaim | None
    exit: Exit


def end(  # noqa: PLR0913 -- the end's whole input: where, what, how, when, who
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    entry_title: str,
    entry_body: str,
    work_item: str,
    claim_outcome: Outcome | None,
    *,
    mode: str,
    clock: Callable[[], datetime],
    principal: Principal,
) -> dict[str, Any]:
    """Answer the end of a session on ``topic``; ``dry-run`` writes nothing.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose journal the entry joins.
        entry_title: One line, 1 to 100 characters.
        entry_body: 1 to 2,048 bytes.
        work_item: Empty, or the item the session worked on (the entry's own work item). When
            it names an open claim the session must say what becomes of it.
        claim_outcome: ``publish`` or ``keep_open``; ``None`` when the item has no open claim.
        mode: ``dry-run`` answers; ``apply`` ends the session.
        clock: The time of the call, timezone-aware; the entry's id is taken from it.
        principal: Who acts.

    Returns:
        A success envelope ``{topic, mode, unclean, entry, committed, commit, claim, notes}``.
        ``unclean`` lists each condition that holds (``condition``, ``message``, ``fix``, and
        ``count`` and ``paths`` where it names files); ``claim`` is ``{result: none}`` or the
        claim's fate (``published``, ``removed`` or ``kept_open``) with its work item,
        candidate and commits, and the published branch's name for ``published``.

    Raises:
        KnoticaError: ``INVALID_ARGUMENT`` for another mode, an entry the journal refuses, an
            open claim with no outcome or an outcome with no open claim; ``TOPIC_NOT_FOUND``;
            ``RECORD_UNREADABLE``; ``WRITER_FLOOR``. Each comes before any condition is judged
            and before anything is written. With ``apply``: ``UNCLEAN_EXIT`` naming every
            condition that holds (nothing is written), ``LOCK_BUSY``, and ``GIT_ERROR`` when the
            claim could not be published after the entry was committed: the entry stands and
            the claim is still open.
    """
    asked = parse_mode(mode)
    request = _Request(topic, entry_title, entry_body, work_item, claim_outcome)
    if asked == "apply":
        return _apply(store, vault_root, request, clock, principal)
    plan = _plan(store, VaultVcs(vault_root), request)
    entry = _preview_entry(plan, request, clock(), principal)
    previewed = {"entry": _entry_wire(entry, principal), "committed": False, "commit": None}
    return _answer(plan, asked, _fate(plan.claim, claim_outcome), previewed)


def _apply(
    store: VaultStore,
    vault_root: str | PurePath,
    request: _Request,
    clock: Callable[[], datetime],
    principal: Principal,
) -> dict[str, Any]:
    """End the session: the entry in one commit, then the claim's ref move, under one lock.

    The plan is judged under the lock, as the last look before anything is written, and the lock
    is the first thing refused: a lock held past its wait is answered before any condition. One
    look comes before it, because entering a span heals (aborts) a merge in progress, which
    would lose a person's merge and hide the condition; it refuses only for that condition. With
    a merge in progress and the lock held, the merge is what is reported.

    The order is the entry's commit, then the claim's copy is removed, then its branch is
    renamed to the published name (or deleted, for a claim holding nothing). Removing the copy
    first is the order any git accepts, and a fault between the steps leaves a recoverable
    state: the entry stands, the branch is still the open claim, and calling ``end`` again
    finishes the publication. A copy whose folder a person deleted is still registered with git,
    which refuses to delete a branch it holds; removing the registration is the same step.
    """
    vcs = VaultVcs(vault_root)
    first = _plan(store, vcs, request)
    if _holds_a_merge(first):
        _refuse_if_unclean(request.topic, first)
    with vault_mutation_span(vault_root):
        plan = _plan(store, vcs, request)
        _refuse_if_unclean(request.topic, plan)
        fate = _fate(plan.claim, request.outcome)
        written = append_progress(
            store,
            vault_root,
            plan.topic,
            request.title,
            request.body,
            request.work_item,
            mode="apply",
            clock=clock,
            principal=principal,
        )
        if plan.claim is not None and request.outcome is Outcome.PUBLISH:
            try:
                if plan.claim.copy is not None:
                    vcs.remove_worktree(plan.claim.copy)
                if plan.claim.commits:
                    vcs.publish_branch(plan.claim.name.branch, fate["published_branch"])
                else:
                    vcs.delete_branch(plan.claim.name.branch)
            except GitError as failed:
                raise _claim_left_open(plan.topic, plan.claim, written, failed) from failed
    return _answer(plan, "apply", fate, written)


def _holds_a_merge(plan: _Plan) -> bool:
    return any(found.condition is UncleanCondition.MERGE_IN_PROGRESS for found in plan.exit.unclean)


def _refuse_if_unclean(topic: str, plan: _Plan) -> None:
    """``UNCLEAN_EXIT`` naming every condition that holds, each with its fix; nothing written."""
    found = plan.exit.unclean
    if not found:
        return
    verb = "holds" if len(found) == 1 else "hold"
    named = "; ".join(f"`{one.condition.value}`: {one.message}" for one in found)
    fixes = " ".join(f"{number}. {one.fix}" for number, one in enumerate(found, start=1))
    raise KnoticaError(
        ErrorCode.UNCLEAN_EXIT,
        f"end on {topic} failed because {_counted(len(found), 'condition')} of an unclean exit "
        f"{verb}: {named}.",
        f"{fixes} Nothing was written; call end again once they are fixed. A dry run lists the "
        "same conditions.",
    )


def _claim_left_open(
    topic: str, claim: OpenClaim, written: Mapping[str, Any], failed: GitError
) -> KnoticaError:
    """The window between the entry's commit and the ref move: the entry stands, the claim is open."""
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"end on {topic} committed its entry {written['entry']['id']} as {written['commit']} "
        f"but could not publish the claim on {claim.name.branch}: {failed}. The entry stands "
        "and the claim is still open.",
        "Fix what git names, then call end again with the same work_item and "
        "claim_outcome=publish (it appends one more entry); begin lists the claim as open work "
        "until then.",
    )


def judge_exit(
    topic: str,
    default: str,
    checkout: CheckoutFacts,
    claim: OpenClaim | None,
    outcome: Outcome | None,
) -> Exit:
    """The conditions of an unclean exit that hold, in the list's order, and the notes.

    Pure. The fifth condition applies to ``publish`` alone; for a claim being kept open the same
    fact is a note.
    """
    unclean = [
        found
        for found in (
            _off_default(checkout, default),
            _merge_unfinished(checkout),
            _uncommitted(topic, checkout),
        )
        if found is not None
    ]
    notes: list[Finding] = []
    if claim is not None:
        if claim.copy_changes:
            unclean.append(_claim_uncommitted(claim))
        if claim.guarded:
            publishing = outcome is Outcome.PUBLISH
            (unclean if publishing else notes).append(_guarded(claim, default, publishing))
    return Exit(tuple(unclean), tuple(notes))


# --- reading the world ------------------------------------------------------------------------


def _plan(store: VaultStore, vcs: VaultVcs, request: _Request) -> _Plan:
    """Refuse by argument in the order the specification gives, then judge the exit."""
    problem = validate(request.title, request.body, request.work_item)
    if problem is not None:
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, problem.message, fix=problem.fix)
    name = held_topic(store, request.topic)
    stored = _stored_journal(store, journal_path(name))
    writer_floor.admit(vcs.root)
    named = _open_claim_named(vcs, name, request.work_item)
    _refuse_the_outcome(vcs, name, request.work_item, named, request.outcome)
    default = vcs.default_branch()
    claim = None if named is None else _read_claim(vcs, named, default)
    return _Plan(
        name,
        stored,
        claim,
        judge_exit(name, default, checkout_facts(vcs, name), claim, request.outcome),
    )


def _stored_journal(store: VaultStore, path: str) -> str:
    """The journal's stored text; an absent file is an empty journal, bytes that are not text a refusal."""
    try:
        return store.read_text_as_stored(path)
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        record_unreadable(path, "it is not UTF-8 text")
    except OSError:
        record_unreadable(path, "it cannot be read")


def _open_claim_named(vcs: VaultVcs, topic: str, work_item: str) -> ClaimName | None:
    """The open claim of ``topic`` whose item is ``work_item``, letter case folded, if any.

    A name the journal accepts and a branch cannot carry names no claim.
    """
    if not work_item:
        return None
    try:
        wanted = fold(parse_work_item(work_item))
    except KnoticaError:
        return None
    prefix = f"{WORK_CLAIM_PREFIX}{topic}/"
    for branch, _tip in vcs.list_branch_tips(prefix):
        try:
            claimed = parse_work_item(branch.removeprefix(prefix))
        except KnoticaError:
            continue
        if fold(claimed) == wanted:
            return ClaimName(claimed, branch)
    return None


def _read_claim(vcs: VaultVcs, named: ClaimName, default: str) -> OpenClaim:
    copy = _copy_of(vcs, named.branch)
    return OpenClaim(
        name=named,
        tip=vcs.ref_sha(named.branch),
        commits=vcs.branch_work(named.branch).commits,
        copy=copy,
        copy_changes=_changes_in(copy),
        guarded=tuple(vcs.predicted_merge_refusals(named.branch, into=default)),
    )


def _copy_of(vcs: VaultVcs, branch: str) -> Path | None:
    """The claim's own copy as the worktree registry has it, whether or not its folder remains."""
    for worktree in vcs.list_worktrees():
        if worktree["branch"] == branch:
            return Path(worktree["path"])
    return None


def _changes_in(copy: Path | None) -> tuple[str, ...]:
    """The copy's changed, deleted and new files that git does not ignore."""
    if copy is None or not copy.is_dir():
        return ()
    return tuple(str(entry["path"]) for entry in VaultVcs(copy).list_dirty_entries())


# --- the outcome against the open claim -------------------------------------------------------


def _refuse_the_outcome(
    vcs: VaultVcs, topic: str, work_item: str, named: ClaimName | None, outcome: Outcome | None
) -> None:
    """All four cases of ``(an open claim, an outcome)``: two are refused."""
    match (named, outcome):
        case (ClaimName() as held, None):
            commits = vcs.branch_work(held.branch).commits
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"end on {topic} names work_item {work_item}, which has an open claim on "
                f"{held.branch} holding {_counted(commits, 'commit')}, and gives no "
                "claim_outcome.",
                "Pass claim_outcome=publish to hand its commits to the gate as one change (a "
                "claim with no commit is removed), or claim_outcome=keep_open to leave it as it "
                "is for a later session. Neither is chosen for you.",
            )
        case (None, Outcome() as given):
            whose = (
                f"work_item {work_item} has no open claim to publish or keep"
                if work_item
                else "names no work_item, so there is no open claim to publish or keep"
            )
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"end on {topic} gives claim_outcome={given.value} but {whose}.",
                "Call end without claim_outcome; nothing is open to publish or keep. If you "
                "claimed it earlier, another session may have ended it: begin lists the open "
                "claims.",
            )


def _fate(claim: OpenClaim | None, outcome: Outcome | None) -> dict[str, Any]:
    """What the end does to the claim, as the answer words it."""
    if claim is None:
        return {"result": "none"}
    held = {"work_item": claim.name.item, "candidate": claim.name.branch}
    match outcome:
        case Outcome.KEEP_OPEN:
            return {"result": "kept_open", **held, "commits": claim.commits}
        case Outcome.PUBLISH if claim.commits:
            return {
                "result": "published",
                **held,
                "commits": claim.commits,
                "published_branch": published_branch(
                    _topic_of(claim.name.branch), claim.name.item, claim.tip
                ),
            }
        case Outcome.PUBLISH:
            return {"result": "removed", **held, "commits": 0}
        case _:
            raise ValueError("an open claim is ended with an outcome")


def _topic_of(claim_branch: str) -> str:
    """The topic a claim's branch names: ``work/claim/<topic>/<item>``."""
    return claim_branch.removeprefix(WORK_CLAIM_PREFIX).partition("/")[0]


# --- the five conditions, in words ------------------------------------------------------------


def _off_default(checkout: CheckoutFacts, default: str) -> Finding | None:
    off = checkout.off_default
    if off is None:
        return None
    where = _on_branch(off)
    return Finding(
        UncleanCondition.OFF_DEFAULT_BRANCH,
        f"the vault's own checkout is {where}, not on its default branch {default}",
        f"Check out {default} in the vault (git switch {default}) after committing or setting "
        "aside what is in progress there, then call end again.",
    )


def _on_branch(off: OffDefaultBranch) -> str:
    return "detached (on no branch)" if off.branch is None else f"on {off.branch}"


def _merge_unfinished(checkout: CheckoutFacts) -> Finding | None:
    parts = []
    if checkout.merge_in_progress:
        parts.append("a merge is in progress in the vault's own checkout")
    if checkout.unmerged_paths:
        parts.append(
            f"{_counted(len(checkout.unmerged_paths), 'file')} left unmerged "
            f"({_listed(checkout.unmerged_paths)})"
        )
    if not parts:
        return None
    return Finding(
        UncleanCondition.MERGE_IN_PROGRESS,
        "; ".join(parts),
        "Finish the merge (resolve the conflicts and commit it) or abort it with "
        "git merge --abort, then call end again.",
    )


def _uncommitted(topic: str, checkout: CheckoutFacts) -> Finding | None:
    changes = checkout.topic_changes
    if not changes:
        return None
    return Finding(
        UncleanCondition.UNCOMMITTED_CHANGES,
        f"{_counted(len(changes), 'file')} of {topic} hold changes not committed "
        f"({_listed(changes)})",
        "Commit each (write_page commits one page) or discard the change by hand, then call "
        "end again.",
        changes,
    )


def _claim_uncommitted(claim: OpenClaim) -> Finding:
    changes = claim.copy_changes
    return Finding(
        UncleanCondition.CLAIM_UNCOMMITTED,
        f"the claim's own copy of the vault, at {claim.copy}, holds "
        f"{_counted(len(changes), 'file')} with changes not committed ({_listed(changes)})",
        f"Commit them on the claim (write_page or store_source with candidate={claim.name.branch}) "
        "or discard them in the copy, then call end again.",
        changes,
    )


def _guarded(claim: OpenClaim, default: str, publishing: bool) -> Finding:
    paths = tuple(path for path, _what in claim.guarded)
    named = ", ".join(f"{path}: {what}" for path, what in claim.guarded[:LISTED_PATHS])
    message = (
        f"the claim's commits change {_counted(len(paths), 'file')} that no merge may bring "
        f"into {default} ({named})"
    )
    if publishing:
        fix = (
            "Remove those changes from the claim (commit their reversal on it), then call end "
            "again; or end with claim_outcome=keep_open and publish once they are gone."
        )
        return Finding(UncleanCondition.MERGE_GUARDED_FILES, message, fix, paths)
    return Finding(
        UncleanCondition.MERGE_GUARDED_FILES,
        f"{message}, so publishing it would be refused; keeping it open is not",
        "Remove those changes before publishing.",
        paths,
    )


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _listed(paths: tuple[str, ...]) -> str:
    more = ", ..." if len(paths) > LISTED_PATHS else ""
    return ", ".join(paths[:LISTED_PATHS]) + more


# --- the answer -------------------------------------------------------------------------------


def _answer(
    plan: _Plan, mode: str, fate: dict[str, Any], written: Mapping[str, Any]
) -> dict[str, Any]:
    """The answer both modes give; ``written`` holds the entry, ``committed`` and ``commit``."""
    answer = ok(
        {
            "topic": plan.topic,
            "mode": mode,
            "unclean": [_wire(found, "condition") for found in plan.exit.unclean],
            "entry": written["entry"],
            "committed": written["committed"],
            "commit": written["commit"],
            "claim": fate,
            "notes": [_wire(found, "note") for found in plan.exit.notes],
        }
    )
    if "warnings" in written:
        answer["warnings"] = written["warnings"]
    return answer


def _wire(found: Finding, key: str) -> dict[str, Any]:
    wire: dict[str, Any] = {key: found.condition.value, "message": found.message, "fix": found.fix}
    if found.paths is not None:
        wire |= {"count": len(found.paths), "paths": list(found.paths[:LISTED_PATHS])}
    return wire


def _preview_entry(
    plan: _Plan, request: _Request, at: datetime, principal: Principal
) -> ProgressEntry:
    """The entry an apply would append, from the journal as it stands."""
    taken = {entry.id for entry in parse_journal(plan.stored_journal)[0]}
    return ProgressEntry(
        next_entry_id(taken, at),
        principal.kind,
        principal.id,
        request.title,
        request.work_item,
        request.body,
    )


def _entry_wire(entry: ProgressEntry, principal: Principal) -> dict[str, Any]:
    return {
        "id": entry.id,
        "at": entry.at.strftime(ENTRY_AT_FORMAT),
        "principal": {"kind": principal.kind, "id": principal.id, "surface": principal.surface},
        "title": entry.title,
        "work_item": entry.work_item,
        "body": entry.body,
    }
