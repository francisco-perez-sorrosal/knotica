"""The vault dispatcher's charter and catalog actions: their payloads, built from core and unregistered.

The charter's two answers are here, as functions of the call's plain values, so the ``vault``
tool and ``knotica vault`` print the one answer: each resolves its vault by name (the catalog is
declined by resolution), reads or approves through :mod:`knotica.core.operations.vault_charter_approve`
and answers in the field order the interface fixes. Nothing imports this module until the surfaces
are registered.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any

from knotica.core.config import ResolvedVault, resolve
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.operations import vault_charter_approve as approval
from knotica.core.principal import Principal
from knotica.core.vault_charter import CharterSet, VaultCharter, read_in
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tool_params
from knotica.store import LocalFSStore

__all__ = ["VaultCharterDraft", "charter_payload", "charter_read_payload"]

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

_DRY_RUN = "dry-run"
_APPLY = "apply"
_MODES = (_DRY_RUN, _APPLY)
_ASK_THE_PERSON = "/knotica:charter --vault"


def _clock() -> datetime:
    """The time of the call; a seam the tests replace, the one clock this module reads."""
    return datetime.now(UTC)


def charter_payload(
    name: str, mode: str, drafted: Mapping[str, object] | None, principal: Principal
) -> dict[str, Any]:
    """The answer of ``charter``: the dry run, or the apply, which also says what it committed."""
    if mode not in _MODES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"vault action=charter failed because mode must be one of {'|'.join(_MODES)}, got {mode!r}.",
            fix=f"Pass mode={_DRY_RUN} or mode={_APPLY}.",
        )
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
