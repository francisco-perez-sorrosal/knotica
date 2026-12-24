"""The vault dispatcher's charter, catalog and coverage actions: their answers, built from core.

Each answer is here, as a function of the call's plain values, so the ``vault`` tool and
``knotica vault`` print the one answer in the field order the interface fixes. The charter's two
answers resolve their vault by name (the catalog is declined by resolution) and read or approve
through :mod:`knotica.core.operations.vault_charter_approve`. The build's and the creation's
answers read the configuration afresh and list the knowledge vaults with the real gather; the
principal reaches them resolved, as every act of the dispatcher receives it. The check's answer
reads the configuration afresh and asks the catalog alone: it takes no principal and writes
nothing. The dispatcher (:mod:`tools_dispatch_vault`) and ``cli/vault.py`` are its two callers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import Annotated, Any

from knotica.core.catalog import build
from knotica.core.catalog.build import BuildMode, BuildPlan, Built, Changes, NoCatalog
from knotica.core.catalog.coverage import (
    Answered,
    CannotBeRead,
    Covered,
    NoneBuilt,
    NoTopic,
    ReadyGapReport,
    Uncovered,
    Verdict,
    check,
)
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
from knotica.core.catalog.state import Freshness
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
    "coverage_payload",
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
_NOT_BUILT_MESSAGE = (
    "No catalog is built on this machine, so knotica cannot say which vault covers a question."
)
_UNREADABLE_MESSAGE = "The registered catalog {name} cannot be read."
# The next act of a check with no catalog to answer from: route with one vault meanwhile.
_SCOPE_ONE_VAULT = {
    "act": "scope_one_vault",
    "message": (
        "Call wiki_status(view='scope') to learn one vault's topics. Creating the catalog is a"
        " person's act: ask the person to run knotica vault catalog create --name NAME"
        " --path PATH."
    ),
}
# A message names this many vaults of a list and counts the rest, so sixty vaults stay small.
_NAMED_AT_MOST = 5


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


def coverage_payload(question: str) -> dict[str, Any]:
    """The answer of ``coverage``: which vault and topic cover ``question``, or why none can say.

    The check refuses a question that breaks its rule and a machine with no knowledge vault; a
    machine with no catalog, or one whose catalog cannot be read, is an answer, never a refusal.
    """
    match check(configured_vaults(), question):
        case NoneBuilt(offer=offer):
            offered = {} if offer is None else {"offer": offer_payload(offer)}
            return ok(
                {"state": "no_catalog", "reason": "not_built", "message": _NOT_BUILT_MESSAGE}
                | offered
                | {"next": dict(_SCOPE_ONE_VAULT)}
            )
        case CannotBeRead(catalog=catalog):
            return ok(
                {
                    "state": "no_catalog",
                    "reason": "unreadable",
                    "catalog": catalog,
                    "message": _UNREADABLE_MESSAGE.format(name=catalog),
                    "next": dict(_SCOPE_ONE_VAULT),
                }
            )
        case Answered() as answered:
            return ok(_answered(answered))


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


def _answered(answered: Answered) -> dict[str, Any]:
    """The check's answer from a catalog, in the interface's order; a covered one holds no report."""
    verdict = answered.verdict
    answer: dict[str, Any] = {
        "state": "answered",
        "verdict": _verdict_name(verdict),
        "message": verdict.message,
        **_where(verdict),
        "entries": [
            {
                "vault": entry.vault,
                "topic": entry.topic,
                "level": entry.level.value,
                "score": entry.score,
                "share": entry.share,
                "configured": entry.configured,
                "unread_reason": None if entry.unreadable is None else str(entry.unreadable),
            }
            for entry in answered.entries
        ],
        "further_entries": answered.further,
        "thresholds": {
            "cover_share": answered.thresholds.cover_share,
            "close": answered.thresholds.close,
        },
        "catalog": _catalog_field(answered),
    }
    if not isinstance(verdict, Covered):
        answer.update(gap_report=_report_fields(verdict.report), wanted=verdict.report.wanted.word)
    answer["next"] = {"act": verdict.next.act, "message": verdict.next.message}
    return answer


def _verdict_name(verdict: Verdict) -> str:
    match verdict:
        case Covered():
            return "covered"
        case NoTopic():
            return "no_topic"
        case Uncovered():
            return "uncovered"


def _where(verdict: Verdict) -> dict[str, Any]:
    """``covered_by``, ``home`` and ``nearest``: exactly one is meaningful, the others are null."""
    match verdict:
        case Covered(vault=vault, topic=topic):
            return {"covered_by": {"vault": vault, "topic": topic}, "home": None, "nearest": None}
        case NoTopic(home=home):
            return {"covered_by": None, "home": home, "nearest": None}
        case Uncovered(nearest=nearest):
            return {"covered_by": None, "home": None, "nearest": nearest}


def _report_fields(report: ReadyGapReport) -> dict[str, Any]:
    """The report as ``gap_report`` takes it."""
    return {
        "vault": report.vault,
        "topic": report.topic,
        "question": report.question,
        "reason": report.reason,
    }


def _catalog_field(answered: Answered) -> dict[str, Any]:
    read = answered.freshness
    lists = read.freshness
    return {
        "name": answered.catalog,
        "state": read.state.value,
        "built_at": read.built_at,
        "commit": read.built_commit,
        "changed_by_hand": read.changed_by_hand,
        "listed_older": list(lists.listed_older),
        "not_listed": list(lists.not_listed),
        "no_longer_configured": list(lists.no_longer_configured),
        "message": _bounded_message(answered),
    }


def _bounded_message(answered: Answered) -> str | None:
    """The core's freshness message with each list cut to its first names and a count of the rest.

    The core words the message once; a list past the bound has its tail replaced by one item,
    ``15 more vaults``, so the same sentence reads on and a long list cannot swell the answer.
    """
    lists = answered.freshness.freshness
    cut = Freshness(
        _first_names(lists.listed_older),
        _first_names(lists.not_listed),
        _first_names(lists.no_longer_configured),
    )
    return replace(answered, freshness=replace(answered.freshness, freshness=cut)).freshness_message


def _first_names(names: tuple[str, ...]) -> tuple[str, ...]:
    if len(names) <= _NAMED_AT_MOST:
        return names
    return (*names[:_NAMED_AT_MOST], f"{len(names) - _NAMED_AT_MOST} more vaults")
