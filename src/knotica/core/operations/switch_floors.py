"""``switch_floors`` -- a person turns a topic's floors' switch on or off, a preview first.

The switch is the topic's ``.knotica/floors.json``; this module is its one writer, as the
person-only ``floors-switch`` operation. A preview writes nothing and refuses what an apply would
refuse, but for a held lock. An apply makes one commit, or none when the topic already reads as
asked.

Both answer with what bears on the decision: the topic's recorded verdicts, and each condition of
the written rule with whether it is met. knotica counts the failures it recorded and checks
nothing else, and no condition ever blocks an apply: the person decides. The commit's title keeps
what the person stated of the audits.

What the default branch's tip holds decides, since the tip is all the gate reads. The work tree is
only checked: a file there that is no switch is refused with ``RECORD_UNREADABLE`` and left, as an
unreadable switch on the tip is.
"""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, Literal, get_args

from knotica.core import writer_floor
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.floors.recorded import SwitchState, TopicVerdicts, read_verdicts
from knotica.core.floors.switch import (
    SCHEMA_VERSION,
    SwitchRecord,
    floors_switch_path,
    read_switches,
    state_of,
)
from knotica.core.floors.verdict import RULES_VERSION, Floor, Outcome
from knotica.core.kept_whole import Absent, Parsed, Unreadable, document, read_for_rewrite
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.hot_write import refuse_off_default_branch
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.running_build import RUNNING_BUILD
from knotica.core.topics import require_topic
from knotica.core.transaction import MergeRefusal, VaultTransaction
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import VaultStore

__all__ = [
    "MODES",
    "STATES",
    "StatedAudits",
    "SwitchMode",
    "SwitchRequest",
    "switch_floors",
    "switch_request",
]

SwitchMode = Literal["dry-run", "apply"]
STATES: tuple[SwitchState, ...] = get_args(SwitchState)
MODES: tuple[SwitchMode, ...] = get_args(SwitchMode)

_PLANTED_FAULTS = (
    "tests/acceptance/test_floors_planted_faults.py tests/core/floors/test_quotations.py"
)


# --- what is asked ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StatedAudits:
    """What the person says of the audits: how many failed verdicts were read, how many wrong."""

    audited: int
    wrong: int


@dataclass(frozen=True)
class SwitchRequest:
    """A call's own arguments, checked: made by :func:`switch_request` alone."""

    state: SwitchState
    mode: SwitchMode
    audits: StatedAudits | None


def switch_request(
    *, state: str, mode: str, audited: int | None = None, wrong: int | None = None
) -> SwitchRequest:
    """The request these arguments make, or ``INVALID_ARGUMENT``. It reads no vault."""
    return SwitchRequest(
        _one_of("state", state, STATES), _one_of("mode", mode, MODES), _audits(audited, wrong)
    )


def _one_of[Word: str](name: str, given: str, words: tuple[Word, ...]) -> Word:
    for word in words:
        if given == word:
            return word
    raise _invalid(
        f"{name} must be one of {'|'.join(words)}, got {given!r}",
        f"Pass {name} as one of: {', '.join(words)}.",
    )


def _audits(audited: int | None, wrong: int | None) -> StatedAudits | None:
    if audited is None and wrong is None:
        return None
    if audited is None or wrong is None:
        raise _invalid(
            "audited and wrong are given together",
            "State both numbers, or neither.",
        )
    if not 0 <= wrong <= audited:
        raise _invalid(
            f"wrong counts some of the audited verdicts, got {wrong} wrong of {audited} audited",
            "State how many failed verdicts were audited, and how many of those were wrong.",
        )
    return StatedAudits(audited, wrong)


def _invalid(why: str, fix: str) -> KnoticaError:
    return KnoticaError(ErrorCode.INVALID_ARGUMENT, f"switch_floors failed because {why}.", fix=fix)


# --- the act ------------------------------------------------------------------------------------------


def switch_floors(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    request: SwitchRequest,
    principal: Principal,
) -> dict[str, Any]:
    """Show, or make, the switch of ``topic`` that ``request`` asks for.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND``, ``WRITER_FLOOR``, ``RECORD_UNREADABLE`` or, with the
            default branch not checked out, ``INVALID_ARGUMENT``, in both modes; for an apply also
            ``ACCESS_DENIED`` for a principal that is not a person and ``LOCK_BUSY``. Nothing was
            written.
    """
    name = _existing_topic(store, vault_root, topic)
    writer_floor.admit(Path(vault_root))
    before = state_of(_stored(store, vault_root, name))
    refuse_off_default_branch(vault_root)
    verdicts = _verdicts(vault_root, name)
    commit = None
    if request.mode == "apply":
        before, commit = _apply(store, vault_root, name, request, principal)
    return ok(
        {
            "topic": name,
            "mode": request.mode,
            "before": before,
            "asked": request.state,
            "would_commit": before != request.state,
            "committed": commit is not None,
            "commit": commit,
            "verdicts": _verdicts_shown(verdicts),
            "rules_version": RULES_VERSION,
            "build": RUNNING_BUILD.version,
            "conditions": _conditions(name, verdicts, request.audits),
            "condition": _written_rule(name),
            "message": _message(name, before, request),
        }
    )


def _apply(
    store: VaultStore,
    vault_root: str | PurePath,
    topic: str,
    request: SwitchRequest,
    principal: Principal,
) -> tuple[SwitchState, str | None]:
    """The state read under the lock, and the commit that changed it, if one was needed."""
    path = floors_switch_path(topic)
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.FLOORS_SWITCH,
        topic,
        _title(request),
        principal=principal,
        refuse_a_merge=MergeRefusal(f"Switching {topic}'s floors", PurePath(vault_root).name),
    ) as txn:
        refuse_off_default_branch(vault_root)
        stored = _stored(store, vault_root, topic)
        before = state_of(stored)
        if before != request.state:
            record = SwitchRecord(schema_version=SCHEMA_VERSION, state=request.state)
            text = document(stored, record)
            # The transaction compares with the disk, not with the tip: the same text left there
            # by a writer killed before its commit would never be committed, so it gets a blank
            # line at its end.
            left_there = store.exists(path) and store.read_text(path) == text
            txn.write(path, f"{text}\n" if left_there else text)
    return before, txn.result.commit_sha if txn.result.changed else None


def _title(request: SwitchRequest) -> str:
    switched = f"floors switched {request.state}"
    if request.audits is not None:
        stated = f"{request.audits.audited} audited, {request.audits.wrong} wrong"
        return f"{switched}: {stated}, rules {RULES_VERSION}"
    return f"{switched}: audits not stated" if request.state == "on" else switched


# --- what is stored -----------------------------------------------------------------------------------


def _existing_topic(store: VaultStore, vault_root: str | PurePath, topic: str) -> str:
    """The topic's name, when the default branch holds a folder spelled so: the disk may find one
    under another letter case, and a switch named by that spelling is one the gate never reads."""
    try:
        name = require_topic(store, topic)
    except TopicNotFoundError as missing:
        raise _no_such_topic(topic) from missing
    vcs = VaultVcs(vault_root)
    held = vcs.tree_entries(vcs.ref_sha(vcs.default_ref()))
    if not any(path.startswith(f"{name}/") for path in held):
        raise _no_such_topic(topic)
    return name


def _no_such_topic(topic: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.TOPIC_NOT_FOUND,
        f"switch_floors failed because no topic named '{topic}' exists.",
    )


def _stored(
    store: VaultStore, vault_root: str | PurePath, topic: str
) -> Absent | Parsed[SwitchRecord]:
    """The switch the tip holds; refused when it, or what lies in the work tree, cannot be read."""
    path = floors_switch_path(topic)
    kept = read_switches(VaultVcs(vault_root), [topic])[topic]
    if isinstance(kept, Unreadable):
        raise _unreadable(
            path,
            kept.reason,
            f"Restore {path} from the vault's history, commit it on the default branch and call"
            " again; until then the topic reads off.",
        )
    left = (
        Unreadable("it is a link, or lies behind one")
        if store.is_linked(path)
        else read_for_rewrite(store, path, SwitchRecord)
    )
    if isinstance(left, Unreadable):
        raise _unreadable(
            path,
            f"no commit holds what stands there, and {left.reason}",
            f"Put {path} back as the default branch holds it, or move it elsewhere when the"
            " branch holds none, and call again.",
        )
    return kept


def _unreadable(path: str, reason: str, fix: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.RECORD_UNREADABLE,
        f"The floors' switch at {path} cannot be read: {reason}. It was left as it is.",
        fix=fix,
    )


@dataclass(frozen=True)
class _Unknown:
    """The topic's verdicts cannot be read, so nothing is known of them."""

    reason: Literal["malformed", "read_failed"]


def _verdicts(vault_root: str | PurePath, topic: str) -> TopicVerdicts | _Unknown:
    try:
        found = read_verdicts(VaultVcs(vault_root), [topic])[topic]
    except GitError:
        return _Unknown("read_failed")
    return _Unknown("malformed") if found.unreadable else found


# --- what is shown ------------------------------------------------------------------------------------


def _verdicts_shown(verdicts: TopicVerdicts | _Unknown) -> dict[str, Any]:
    """Every recorded verdict, whatever version of the rules gave it."""
    if isinstance(verdicts, _Unknown):
        return {"state": "unreadable", "reason": verdicts.reason}
    outcomes = [record.verdict.outcome for record in verdicts.records]
    failed = [floor for record in verdicts.records for floor in record.failed_floors]
    return {
        "state": "counted",
        "total": len(outcomes),
        **{outcome.value: outcomes.count(outcome) for outcome in Outcome},
        "failed_by_floor": {floor.value: failed.count(floor) for floor in Floor},
    }


def _failed_candidates(verdicts: TopicVerdicts) -> int:
    """The candidates that failed under these rules, each counted once however often judged."""
    return len(
        {
            record.verdict.commit
            for record in verdicts.records
            if record.verdict.rules_version == RULES_VERSION
            and record.verdict.outcome is Outcome.FAILED
        }
    )


def _conditions(
    topic: str, verdicts: TopicVerdicts | _Unknown, audits: StatedAudits | None
) -> list[Mapping[str, Any]]:
    """The written rule, one condition at a time, in the order the rule states them."""
    return [
        {
            "name": "planted_faults",
            "state": "not_checked",
            "says": (
                f"The planted faults pass on the installed build, {RUNNING_BUILD.version} with"
                f" version {RULES_VERSION} of the rules. Their suite is not installed with"
                " knotica: run `uv run --extra evals pytest"
                f" {_PLANTED_FAULTS}` in a checkout of the same build."
            ),
        },
        _audits_condition(topic, verdicts, audits),
        {
            "name": "falsifier",
            "state": "not_checked",
            "says": (
                "No stream of the falsifier reads fired. Its readings are kept in knotica's own"
                " repository, not in a vault."
            ),
        },
        {
            "name": "installs",
            "state": "not_checked",
            "says": (
                "Every install that writes this vault is on a release that knows the floors. An"
                " older build ignores the switch, and its merge can bring in a forged switch or"
                " verdict that a newer build then obeys."
            ),
        },
    ]


def _audits_condition(
    topic: str, verdicts: TopicVerdicts | _Unknown, audits: StatedAudits | None
) -> dict[str, Any]:
    failed = None if isinstance(verdicts, _Unknown) else _failed_candidates(verdicts)
    if failed is None:
        state, recorded = "unreadable", "The recorded verdicts cannot be read"
    else:
        state = _audits_state(failed, audits)
        recorded = f"Candidates with a failed verdict recorded under these rules: {failed}"
    return {
        "name": "audits",
        "state": state,
        "failed": failed,
        "audited": None if audits is None else audits.audited,
        "wrong": None if audits is None else audits.wrong,
        "says": (
            f"Every failed verdict of the topic under version {RULES_VERSION} of the rules is"
            f" audited, and none was wrong. {recorded}. The replay's failures count too:"
            f" `{_replay_command(topic)}` lists them."
        ),
    }


def _audits_state(failed: int, audits: StatedAudits | None) -> str:
    if audits is None:
        return "not_stated"
    return "met" if audits.audited >= failed and audits.wrong == 0 else "not_met"


def _written_rule(topic: str) -> str:
    return (
        "Turn the switch on when the falsifier's reading supports it. While that reading is"
        ' "cannot tell yet", turn it on only when all of these hold: the planted faults pass on'
        " the installed build; every failed verdict of this topic under the current rules, those"
        f" of its replay (`{_replay_command(topic)}`) included, is audited and none was wrong; no"
        " stream of the falsifier reads fired; and every install that writes this vault is on a"
        " release that knows the floors, because an older build ignores the switch. knotica"
        " counts the failures it recorded and checks nothing else. No condition blocks an apply:"
        " the person decides."
    )


def _replay_command(topic: str) -> str:
    return f"knotica improve floors replay --topic {shlex.quote(topic)}"


def _message(topic: str, before: SwitchState, request: SwitchRequest) -> str:
    its_switch = f"The floors' switch of {topic}"
    if before == request.state:
        return f"{its_switch} already reads {before}: nothing to change."
    effect = (
        "a candidate that fails a floor is refused"
        if request.state == "on"
        else "a failed floor only reports, and refuses nothing"
    )
    if request.mode == "apply":
        return f"{its_switch} is now {request.state}: {effect}."
    return f"{its_switch} reads {before}. Turned {request.state}, {effect}."
