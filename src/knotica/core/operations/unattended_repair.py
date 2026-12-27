"""The repair of unattended writes: a preview for anyone, an apply for a person.

:func:`preview` reads one vault (``unattended_repair_read``) into
:class:`~knotica.core.repair_plan.RepairFacts`, takes the
plan :func:`~knotica.core.repair_plan.plan_of` gives them and answers it rendered. It writes
nothing and takes no lock, so it answers a caller of any principal kind.

:func:`apply` is a person's. It refuses anyone else before reading anything, then takes the
vault's mutation span, reads the facts again and computes the plan again: the plan's id binds
the confirm to the plan that was shown, so a vault that moved since is refused with nothing
done. The actions are made in the plan's order, each its own act recorded as the person's and
each all or nothing; the first that fails stops the apply, leaving those made as made.

Every write is a person-only operation: the switch, the band's adoption and the baseline
policy are the existing ones, so the band, the baseline and the policy come back only by the
acts that made them; the revert is the one transaction this module opens, under its own
operation, and it never writes the instrument, the log or a record only a person's own act
sets. Undoing the tip run is no commit: a bundle of the run is written inside the vault's git
directory and read back with git, and only then is the default branch moved to the run's base.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Any, assert_never, cast

from knotica.core.autonomy import Acting
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.loop_state import write_baseline_policy
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.adopt_band import adopt_band
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.operations.unattended_repair_read import (
    history_of,
    is_never_restored,
    read_facts,
    restoration,
)
from knotica.core.principal import Principal
from knotica.core.repair_plan import (
    Action,
    Bundle,
    MoveBranch,
    Plan,
    RestoreBand,
    RestorePolicy,
    Revert,
    SwitchOff,
    plan_of,
    render_plan,
)
from knotica.core.transaction import LOG_PATH, VaultTransaction, vault_mutation_span
from knotica.core.unattended_facts import Attended
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import HistoryRow
from knotica.store import VaultStore

__all__ = ["apply", "preview", "revert"]

#: Where a bundle goes, under the vault's git directory (never its work tree).
_BUNDLES_FOLDER = "knotica/bundles"
#: Stands in for the bundle's time in a preview: the name is made when the apply makes it.
_TIME_PENDING = "<UTC time>"
#: The time in a bundle's name; it sorts as it reads.
_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
#: The topic slot of the revert's commit: it spans every topic a flagged commit touched.
_VAULT_SLOT = "vault"


# --- the preview ------------------------------------------------------------------------------


def preview(store: VaultStore, vault_root: str | PurePath) -> dict[str, Any]:
    """The plan for ``vault_root`` as it stands, rendered; writes nothing, takes no lock.

    Returns:
        ``{scenario, plan_id, commits, actions, left}`` and, when an action writes a bundle,
        ``bundle``: where it would be written (its name carries the time it is made at).

    Raises:
        KnoticaError: ``GIT_ERROR`` when the vault's history or records cannot be read,
            ``RECORD_UNREADABLE`` when a topic's loop state cannot be.
    """
    root = Path(vault_root)
    plan = plan_of(read_facts(store, root))
    answer = render_plan(plan)
    bundle = next((action for action in plan.actions if isinstance(action, Bundle)), None)
    if bundle is not None:
        answer["bundle"] = _relative(root, _bundle_place(VaultVcs(root), bundle, _TIME_PENDING))
    return ok(answer)


def _bundle_place(vcs: VaultVcs, bundle: Bundle, stamp: str) -> Path:
    return vcs.git_dir() / _BUNDLES_FOLDER / f"{stamp}-{bundle.head}-{bundle.base}.bundle"


def _relative(root: Path, place: Path) -> str:
    """``place`` relative to the vault's root: the answer never carries the machine's own path."""
    return os.path.relpath(place, root.resolve())


# --- the apply ----------------------------------------------------------------------------------


def apply(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    plan_id: str,
    principal: Principal,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Make the actions of the plan ``plan_id`` names, as ``principal``, a person.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        plan_id: The id of the plan a person was shown.
        principal: Who confirms; refused unless of kind ``human``, before anything is read.
        now: When a restored band is put into use (the wall clock when not given).

    Returns:
        ``{scenario, plan_id, done}``: ``done`` the actions made, in order, and ``bundle`` the
        place of the tip run's bundle once it is written. When an action fails the answer is that
        error's envelope with the same fields beside it.

    Raises:
        KnoticaError: ``ACCESS_DENIED`` for a principal that is not a person;
            ``INVALID_ARGUMENT`` when the vault no longer gives ``plan_id``; nothing was done.
    """
    _require_a_person(principal)
    root = Path(vault_root)
    stamp = now if now is not None else datetime.now(UTC)
    with vault_mutation_span(root, acting=Acting(principal, "")):
        plan = plan_of(read_facts(store, root))
        if plan.plan_id != plan_id:
            raise _vault_moved(plan_id)
        unattended = frozenset(
            each.commit.sha for each in plan.commits if not isinstance(each.commit.author, Attended)
        )
        unpushed = frozenset(each.commit.sha for each in plan.commits)
        apply_ = _Apply(store, root, principal, stamp, unattended, unpushed)
        made: list[Action] = []
        left_behind: dict[str, str] = {}
        for action in plan.actions:
            try:
                if isinstance(action, MoveBranch):
                    # The one act that moves the default branch with no commit: it is made here,
                    # beside the span that holds the lock, once its range is checked.
                    branch = _branch_to_move(action, apply_)
                    VaultVcs(root).move_branch(
                        branch, expected_head=action.from_sha, to=action.to_sha, principal=principal
                    )
                else:
                    left_behind |= _make(action, apply_)
            except KnoticaError as failure:
                return {**failure.envelope(), **_answer(plan, made), **left_behind}
            except (GitError, OSError, subprocess.TimeoutExpired) as failure:
                stopped = _stopped(action, failure).envelope()
                return {**stopped, **_answer(plan, made), **left_behind}
            made.append(action)
        return ok({**_answer(plan, made), **left_behind})


def _stopped(
    action: Action, failure: GitError | OSError | subprocess.TimeoutExpired
) -> KnoticaError:
    """What git or the disk refused, or git took too long over, as the error the apply answers with."""
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"Applying the repair stopped at {action.kind.value} because git or the disk refused"
        f" ({type(failure).__name__}: {failure}); the actions before it stay made.",
        fix="Fix what the message names, then preview the plan again and apply the plan it gives.",
    )


@dataclass(frozen=True, slots=True)
class _Apply:
    """What one apply holds: who confirms, when, the shas of the plan's commits no person made and
    the shas of all its commits (the unpushed ones)."""

    store: VaultStore
    root: Path
    principal: Principal
    now: datetime
    unattended: frozenset[str]
    unpushed: frozenset[str]


def _answer(plan: Plan, made: Sequence[Action]) -> dict[str, Any]:
    """The plan's id and the first ``len(made)`` of its actions, rendered: those made."""
    actions: list[Any] = render_plan(plan)["actions"]  # type: ignore[assignment]
    return {"scenario": plan.scenario.value, "plan_id": plan.plan_id, "done": actions[: len(made)]}


def _make(action: Action, apply_: _Apply) -> dict[str, str]:
    """Make one action but the branch's move; what it leaves for the answer (the bundle's place) is returned."""
    store, root, principal = apply_.store, apply_.root, apply_.principal
    match action:
        case SwitchOff(topic=topic):
            switch_autonomy(store, root, topic=topic, state="off", principal=principal)
        case Bundle():
            return {"bundle": _bundle(action, apply_)}
        case MoveBranch():
            raise AssertionError("apply moves the branch itself, inside its span")
        case Revert():
            _revert(action, apply_)
        case RestoreBand():
            _restore_band(action, store, root, principal, apply_.now)
        case RestorePolicy(topic=topic, policy=policy):
            write_baseline_policy(store, root, topic, policy, principal)
        case unhandled:
            assert_never(unhandled)
    return {}


# --- the undo: a bundle that verifies, then the branch back to its base ---------------------------


def _bundle(action: Bundle, apply_: _Apply) -> str:
    """Write the tip run's bundle inside the git directory and read it back with git."""
    vcs = VaultVcs(apply_.root)
    place = _bundle_place(vcs, action, apply_.now.strftime(_STAMP_FORMAT))
    try:
        vcs.create_bundle(place, vcs.default_branch(), action.base)
        vcs.verify_bundle(place)
    except GitError as failure:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            "Keeping the tip run's bundle failed because git could not write it and read it back"
            f" ({failure}); nothing moved.",
            fix="Look at the vault's git directory and its free space, then preview again.",
        ) from failure
    return _relative(apply_.root, place)


def _branch_to_move(action: MoveBranch, apply_: _Apply) -> str:
    """The default branch, once every commit the move leaves is one the plan showed as unattended."""
    vcs = VaultVcs(apply_.root)
    branch = vcs.default_branch()
    leaving = _commits_between(history_of(vcs, vcs.default_ref()), action.from_sha, action.to_sha)
    if strangers := sorted(leaving - apply_.unattended):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "Moving the branch was refused because commits it would leave are attended or pushed"
            f" ({', '.join(each[:12] for each in strangers)}); nothing moved.",
            fix="Preview the plan again; no repair removes a commit a person made or a push kept.",
        )
    return branch


def _commits_between(rows: Sequence[HistoryRow], head: str, base: str) -> frozenset[str]:
    """The commits reachable from ``head`` and not from ``base``."""
    parents = {row.sha: row.parents for row in rows}

    def reachable(start: str) -> set[str]:
        seen: set[str] = set()
        pending = [start]
        while pending:
            sha = pending.pop()
            if sha not in seen and sha in parents:
                seen.add(sha)
                pending.extend(parents[sha])
        return seen

    return frozenset(reachable(head) - reachable(base))


# --- the revert: what the flagged commits changed, put back forward --------------------------------


def revert(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    restore: Mapping[str, str | None],
    base: str | None,
    principal: Principal,
) -> dict[str, Any]:
    """Put each path of ``restore`` back to the text it maps to, in one ``unattended-revert`` commit.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        restore: Each path and its text at ``base``; ``None`` when it did not exist there, so
            the path is removed.
        base: The commit the texts are from, named in the commit's title (none: there was none).
        principal: Who acts; the transaction refuses anyone but a person before anything else.

    Returns:
        ``{changed, commit_sha, paths}``. The commit is always made, though no path differs: it
        is the act that answers the flagged commits, and the mark must come even when each path
        was kept or already read as asked.

    Raises:
        KnoticaError: ``ACCESS_DENIED`` for a principal that is not a person, and
            ``INVALID_ARGUMENT`` for a path only a person's own act writes; in each case
            nothing was written.
    """
    title = f"restore {len(restore)} path(s) to {base[:12] if base else 'before the first commit'}"
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.UNATTENDED_REVERT,
        _VAULT_SLOT,
        title,
        principal=principal,
    ) as txn:
        if kept_apart := sorted(path for path in restore if is_never_restored(path)):
            raise KnoticaError(
                ErrorCode.INVALID_ARGUMENT,
                f"The revert was refused because {', '.join(kept_apart)} is set only by a person's"
                " own act; nothing was written.",
                fix="Leave it out: the plan lists it under left, with the act that remedies it.",
            )
        for path, text in sorted(restore.items()):
            if text is None:
                txn.delete(path)
            else:
                txn.write(path, text)
        # The log's own text, declared as a re-render, makes the transaction effective when no
        # path differs, so its one commit (and its mark) is made all the same.
        txn.rewrite_log(store.read_text(LOG_PATH) if store.exists(LOG_PATH) else "")
    return ok({"changed": True, "commit_sha": txn.result.commit_sha, "paths": sorted(restore)})


def _revert(action: Revert, apply_: _Apply) -> None:
    """Put each path a flagged commit changed back to its text before the oldest one that changed it."""
    vcs = VaultVcs(apply_.root)
    rows = history_of(vcs, vcs.default_ref())
    revert(
        apply_.store,
        apply_.root,
        restore=restoration(vcs, rows, action.sources, apply_.unpushed).texts,
        base=action.restore_to,
        principal=apply_.principal,
    )


def _restore_band(
    action: RestoreBand, store: VaultStore, root: Path, principal: Principal, now: datetime
) -> None:
    """Put the reference's band back through the band's own operation, whose refusal is raised."""
    band = action.band
    answer = adopt_band(
        store,
        root,
        topic=action.topic,
        ids=band.measurement_ids,
        baseline_from=action.baseline_from,
        multiples={"better": band.better, "worse": band.worse, "alarm": band.alarm},
        principal=principal,
        now=now,
    )
    if "error" in answer:
        body = cast("Mapping[str, Any]", answer["error"])
        raise KnoticaError(ErrorCode(body["code"]), body["message"], fix=body.get("fix"))


def _require_a_person(principal: Principal) -> None:
    if principal.kind != "human":
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            f"Applying the repair was refused because a principal of kind {principal.kind} may"
            " not make it; nothing was read or written.",
            fix="Applying the repair is a person's act: ask the person who owns this vault.",
        )


def _vault_moved(plan_id: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"Applying the repair was refused because the vault no longer gives the plan {plan_id[:12]}"
        " (it moved since the preview); nothing was done.",
        fix="Preview the plan again, read it, and apply the plan it now gives.",
    )
