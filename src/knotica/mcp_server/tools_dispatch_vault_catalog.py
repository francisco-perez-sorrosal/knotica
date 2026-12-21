"""The vault dispatcher's charter and catalog actions: their payloads, built from core and unregistered.

Each answer is here, as a function of the call's plain values, so the ``vault`` tool and
``knotica vault`` print the one answer in the field order the interface fixes. The charter's two
answers resolve their vault by name (the catalog is declined by resolution) and read or approve
through :mod:`knotica.core.operations.vault_charter_approve`. The build's and the creation's
answers read the configuration afresh and list the knowledge vaults with the real gather; the
principal reaches them resolved, as every act of the dispatcher receives it. Nothing imports this
module until the surfaces are registered.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any

from knotica.core.catalog import build
from knotica.core.catalog.build import BuildMode, BuildPlan, Built, Changes, NoCatalog
from knotica.core.catalog.create import Created, WouldCreate, create_catalog
from knotica.core.catalog.gather import gather_listing
from knotica.core.catalog.listing import (
    Chartered,
    ListedVault,
    Listing,
    Uncharted,
    UnreadableVault,
)
from knotica.core.catalog.offer import offer_payload
from knotica.core.config import (
    ConfigProblem,
    ConfiguredVaults,
    ResolvedVault,
    config_file_path,
    configured_vaults,
    resolve,
)
from knotica.core.errors import DEFAULT_FIX, ErrorCode, KnoticaError, ok
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.operations import vault_charter_approve as approval
from knotica.core.principal import Principal
from knotica.core.vault_charter import CharterSet, VaultCharter, read_in
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tool_params
from knotica.store import LocalFSStore

__all__ = [
    "VaultCharterDraft",
    "catalog_build_payload",
    "catalog_create_payload",
    "charter_payload",
    "charter_read_payload",
]

#: Not ``CharterDraft``: there an omitted draft keeps the stored charter; here it is an empty one.
VaultCharterDraft = Annotated[
    dict[str, Any],
    tool_params.grounded(
        "For charter: the vault's charter as one object with 'kind' (subject, project or "
        "personal), 'summary', 'covers', 'leaves_out' and 'owner_words' (the owner's sentences, "
        "verbatim). It replaces the stored charter whole. Omitted, nothing is drafted, and the "
        "dry run answers the rules and what is missing."
    ),
]

_DRY_RUN: BuildMode = "dry-run"
_APPLY: BuildMode = "apply"
_MODES: tuple[BuildMode, ...] = (_DRY_RUN, _APPLY)
_ASK_THE_PERSON = "/knotica:charter --vault"
_NO_CATALOG_MESSAGE = "This machine has no catalog, so the build listed nothing and wrote nothing."


def _clock() -> datetime:
    """The time of the call; a seam the tests replace, the one clock this module reads."""
    return datetime.now(UTC)


def charter_payload(
    name: str, mode: str, drafted: Mapping[str, object] | None, principal: Principal
) -> dict[str, Any]:
    """The answer of ``charter``: the dry run, or the apply, which also says what it committed."""
    mode = _checked_mode("charter", mode)
    vault = _resolved("charter", name)
    store, vcs = LocalFSStore(vault.path), VaultVcs(vault.path)
    if mode == _DRY_RUN:
        planned = approval.plan(store, vcs, drafted, principal, _clock, vault=vault.name)
        return ok(_draft_answer(vault.name, mode, planned))
    applied = approval.apply(store, vcs, drafted, principal, _clock, vault=vault.name)
    answer = _draft_answer(vault.name, mode, applied.plan)
    answer.update(committed=applied.committed, commit=applied.commit)
    return ok(answer, applied.warnings)


def charter_read_payload(name: str) -> dict[str, Any]:
    """The answer of ``charter_read``: the charter as stored, or why there is none to read."""
    vault = _resolved("charter_read", name)
    return ok(_read_answer(vault.name, read_in(LocalFSStore(vault.path))))


def catalog_build_payload(name: str, path: str, mode: str, principal: Principal) -> dict[str, Any]:
    """The answer of ``catalog_build``: the offer when no catalog is registered, else the build's.

    The build takes no name and no folder: ``name`` and ``path`` are the tool's shared arguments,
    ignored here, and the answer names the registered catalog.
    """
    del name, path
    checked = _checked_mode("catalog_build", mode)
    configured = _configured()
    answered: NoCatalog | BuildPlan | Built
    if checked == _DRY_RUN:
        answered = build.plan_build(configured, gather_listing, checked)
    else:
        answered = build.apply_build(configured, gather_listing, principal)
    match answered:
        case NoCatalog(offer=offer):
            return ok(
                {
                    "state": "no_catalog",
                    "reason": "not_built",
                    "message": _NO_CATALOG_MESSAGE,
                    "offer": offer_payload(offer),
                }
            )
        case BuildPlan():
            return ok(_planned_answer(answered))
        case Built(plan=plan, commit=commit):
            return ok({**_planned_answer(plan), "committed": answered.committed, "commit": commit})


def catalog_create_payload(name: str, path: str, mode: str, principal: Principal) -> dict[str, Any]:
    """The answer of ``catalog_create``: what it would make, or what it made and its first build."""
    checked = _checked_mode("catalog_create", mode)
    made = create_catalog(
        config_file_path(), name.strip(), path.strip(), principal, checked, gather_listing
    )
    head = {"mode": checked, "name": made.name, "path": str(made.path)}
    if isinstance(made, WouldCreate):
        return ok({**head, "would_create": True, "message": made.message})
    return ok({**head, "created": True, "commit": made.commit, "build": _first_build(made)})


def _checked_mode(action: str, mode: str) -> BuildMode:
    for known in _MODES:
        if mode == known:
            return known
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"vault action={action} failed because mode must be one of {'|'.join(_MODES)}, got {mode!r}.",
        fix=f"Pass mode={_DRY_RUN} or mode={_APPLY}.",
    )


def _resolved(action: str, name: str) -> ResolvedVault:
    cleaned = name.strip()
    if not cleaned:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"vault action={action} failed because it names no vault.",
            fix="Pass name=<configured vault>; vault action=list names them.",
        )
    return resolve(vault=cleaned)


def _draft_answer(vault: str, mode: str, planned: approval.CharterPlan) -> dict[str, Any]:
    return {
        "vault": vault,
        "mode": mode,
        "problems": [asdict(problem) for problem in planned.problems],
        "rules": dict(planned.rules),
        "draft": None if planned.draft is None else _charter_fields(planned.draft),
        "changes": {"state": planned.changes.state, "fields": list(planned.changes.fields)},
        "would_commit": planned.would_commit,
    }


def _charter_fields(charter: VaultCharter) -> dict[str, Any]:
    return {
        "kind": charter.kind.value,
        "summary": charter.summary,
        "covers": list(charter.covers),
        "leaves_out": list(charter.leaves_out),
        "owner_words": charter.owner_words,
        "approved_at": charter.approved_at,
        "approved_by": {"kind": charter.approved_by.kind, "id": charter.approved_by.id},
    }


def _read_answer(vault: str, read: CharterSet | Absent | Unreadable) -> dict[str, Any]:
    match read:
        case CharterSet(charter=charter, newer=newer):
            answer: dict[str, Any] = {"vault": vault, "state": "set", **_charter_fields(charter)}
            return {**answer, "newer": True} if newer else answer
        case Absent():
            note = (
                f"{vault} has no charter. Approving one is a person's act: ask the person to run"
                f" {_ASK_THE_PERSON} {vault}."
            )
            return {"vault": vault, "state": "absent", "note": note}
        case Unreadable(reason=reason):
            note = (
                f"{vault}'s charter cannot be read ({reason}). A person approves it again with"
                f" {_ASK_THE_PERSON} {vault}; an apply over it is refused until the file is"
                " restored or removed by hand."
            )
            return {"vault": vault, "state": "unreadable", "reason": reason, "note": note}


def _configured() -> ConfiguredVaults:
    configured = configured_vaults()
    if isinstance(configured, ConfigProblem):
        raise KnoticaError(
            ErrorCode.NOT_CONFIGURED,
            "Building the catalog failed because the configuration cannot be used:"
            f" {configured.detail.rstrip('.')}.",
            fix=DEFAULT_FIX[ErrorCode.NOT_CONFIGURED],
            cause=configured.kind,
        )
    return configured


def _planned_answer(plan: BuildPlan) -> dict[str, Any]:
    return _build_answer(
        plan.catalog,
        plan.mode,
        plan.catalog_state.value,
        plan.uncommitted,
        plan.changes,
        plan.would_commit,
        plan.listing,
    )


def _first_build(made: Created) -> dict[str, Any]:
    """The creation's first build, answered as a build's apply. No catalog stood before the call,
    so ``catalog_state`` is null, every listed vault is added, and its one commit is the creation's.
    """
    added = Changes(tuple(vault.name for vault in made.listing.vaults), (), ())
    answer = _build_answer(made.name, _APPLY, None, (), added, True, made.listing)
    return {**answer, "committed": True, "commit": made.commit}


def _build_answer(
    catalog: str,
    mode: BuildMode,
    catalog_state: str | None,
    uncommitted: tuple[str, ...],
    changes: Changes,
    would_commit: bool,
    listing: Listing,
) -> dict[str, Any]:
    """The build's answer in the interface's order; the one place that order is written."""
    return {
        "catalog": catalog,
        "mode": mode,
        "catalog_state": catalog_state,
        "uncommitted": list(uncommitted),
        "changes": {
            "added": list(changes.added),
            "changed": list(changes.changed),
            "removed": list(changes.removed),
        },
        "would_commit": would_commit,
        "vaults": [_listed(vault) for vault in listing.vaults],
    }


def _listed(vault: ListedVault) -> dict[str, Any]:
    if isinstance(vault, UnreadableVault):
        return {"name": vault.name, "status": "unavailable", "reason": vault.reason.value}
    chartered_kind: str | None
    match vault.charter:
        case Chartered(kind=kind):
            charter, chartered_kind = "set", kind
        case Uncharted(reason=reason):
            charter, chartered_kind = reason, None
    return {
        "name": vault.name,
        "status": "read",
        "charter": charter,
        "kind": chartered_kind,
        "repository": vault.repository,
        "commit": vault.commit,
        "topics": [topic.name for topic in vault.topics],
    }
