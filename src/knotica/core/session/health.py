"""The health checks of a topic, each decided from the vault's own state.

A check is ``Ok`` or ``Failing``. Every check names whose act clears it (``CLEARED_BY``), and a
failing one carries its fix in words; the fix of a check only a person clears says so. Nothing
here writes, runs a lint pass, reads a page's body, contacts a remote or asks a model.

Checks 7 to 12 are the attention rule's own signals of six kinds, read through the seam the
attention view reads them through, so the two cannot disagree about a topic.

A source that cannot be read makes the whole health ``HealthUnreadable``: a partial list would
need a state the twelve-check list does not have.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from knotica.core import format_level
from knotica.core.attention_signals import Signal, SignalKind
from knotica.core.branch_namespaces import claim_branch
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.kept_whole import Unreadable
from knotica.core.loop_state import read_loop_state
from knotica.core.progress_journal import PAGE_MIN
from knotica.core.session.checkout import CheckoutFacts, OffDefaultBranch, checkout_facts
from knotica.core.session.flight import Listed, RefusedWork, read_flight
from knotica.core.session.layer_answers import progress_read_answer
from knotica.core.session.work_item import CLEARED_BY, CheckId, ClearedBy
from knotica.core.status_attention import attention_row
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.writer_floor import Admit, Floor, NoFloor, decide, read_floor
from knotica.store import VaultStore

__all__ = [
    "PERSON_FIX_OPENING",
    "CheckResult",
    "Failing",
    "HealthChecked",
    "HealthUnreadable",
    "Ok",
    "check_all",
    "check_attention",
    "check_local",
    "read_attention",
]

#: How the fix of a check only a person clears opens, so no caller is told to do it itself.
PERSON_FIX_OPENING = "This is a person's act: ask the person to "

#: The most paths a failing check lists.
PATHS_LISTED = 10

#: What a read of the vault's own state turns into ``HealthUnreadable``: git or the operating
#: system gave no answer, a text did not decode, a git process outlived its limit.
_READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)


@dataclass(frozen=True)
class Ok:
    """The check's condition does not hold."""

    check: CheckId


@dataclass(frozen=True)
class Failing:
    """The check's condition holds: what it is, how many things it counts, and how to clear it.

    ``count`` is ``None`` where the check counts nothing; ``paths`` lists the first of the files
    a check names, sorted, and is empty where it names none.
    """

    check: CheckId
    message: str
    fix: str
    count: int | None = None
    paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.message or not self.fix:
            raise ValueError(f"a failing check states its condition and its fix: {self.check}")
        if self.count is not None and self.count < 1:
            raise ValueError(f"a failing check counts at least 1, got {self.count}: {self.check}")
        if self.cleared_by == "human" and not self.fix.startswith(PERSON_FIX_OPENING):
            raise ValueError(f"the fix of {self.check} must open with {PERSON_FIX_OPENING!r}")

    @property
    def cleared_by(self) -> ClearedBy:
        return CLEARED_BY[self.check]


type CheckResult = Ok | Failing


@dataclass(frozen=True)
class HealthChecked:
    """The twelve results, one per check, in the list's order."""

    results: tuple[CheckResult, ...]

    def __post_init__(self) -> None:
        placed = tuple(result.check for result in self.results)
        if placed != tuple(CheckId):
            raise ValueError(f"the health holds the twelve checks in order; got {placed}")

    @property
    def failing(self) -> tuple[Failing, ...]:
        return tuple(result for result in self.results if isinstance(result, Failing))


@dataclass(frozen=True)
class HealthUnreadable:
    """A source of the checks could not be read; ``reason`` names the first check it feeds."""

    reason: str


def check_all(store: VaultStore, vcs: VaultVcs, topic: str) -> HealthChecked | HealthUnreadable:
    """The twelve checks in the list's order, or ``HealthUnreadable`` naming the first source lost.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold.
    """
    local = check_local(store, vcs, topic)
    if isinstance(local, HealthUnreadable):
        return local
    signals = read_attention(store, vcs, topic)
    if isinstance(signals, HealthUnreadable):
        return signals
    return HealthChecked((*local, *check_attention(signals)))


def check_local(
    store: VaultStore, vcs: VaultVcs, topic: str
) -> tuple[CheckResult, ...] | HealthUnreadable:
    """Checks 1 to 6, in order, from the checkout, the writer floor, the journal and the flight.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold.
    """
    try:
        facts = checkout_facts(vcs, topic)
    except _READ_FAILURES as failure:
        return _unreadable(CheckId.OFF_DEFAULT_BRANCH, failure)
    try:
        awaiting_rework = read_flight(vcs, topic).awaiting_rework
    except _READ_FAILURES as failure:
        return _unreadable(CheckId.WORK_AWAITING_REWORK, failure)
    return (
        _off_default(facts),
        _merge(facts),
        _uncommitted(facts),
        _writer_floor(vcs.root),
        _journal(store, topic),
        _rework(topic, awaiting_rework),
    )


def _unreadable(check: CheckId, failure: BaseException) -> HealthUnreadable:
    return HealthUnreadable(f"{check.value}: {failure}")


def _off_default(facts: CheckoutFacts) -> CheckResult:
    check = CheckId.OFF_DEFAULT_BRANCH
    match facts.off_default:
        case None:
            return Ok(check)
        case OffDefaultBranch(branch=None):
            where = "detached"
        case OffDefaultBranch(branch=branch):
            where = f"on branch {branch!r}"
    return Failing(
        check,
        message=f"The vault's own checkout is {where}, not on its default branch.",
        fix="Return the vault's own checkout to its default branch, once the work on it is "
        "committed or set aside.",
    )


def _merge(facts: CheckoutFacts) -> CheckResult:
    check = CheckId.MERGE_IN_PROGRESS
    if not facts.merge_in_progress and not facts.unmerged_paths:
        return Ok(check)
    left = len(facts.unmerged_paths)
    return Failing(
        check,
        message=(
            f"A merge is in progress in the vault's own checkout; {left} file(s) are unmerged."
            if facts.merge_in_progress
            else f"{left} file(s) of the vault's own checkout are left unmerged."
        ),
        fix="Settle each unmerged file and commit the merge, or abort the merge.",
    )


def _uncommitted(facts: CheckoutFacts) -> CheckResult:
    check = CheckId.UNCOMMITTED_CHANGES
    changes = facts.topic_changes
    if not changes:
        return Ok(check)
    return Failing(
        check,
        message=f"{len(changes)} file(s) of the topic hold a change that is not committed.",
        fix="Commit the topic's changed files, or discard the changes, before starting work.",
        count=len(changes),
        paths=tuple(sorted(changes))[:PATHS_LISTED],
    )


def _writer_floor(root: Path) -> CheckResult:
    check = CheckId.BELOW_WRITER_FLOOR
    level = format_level.FORMAT_LEVEL
    reading = read_floor(root)
    if isinstance(decide(level, reading), Admit):
        return Ok(check)
    match reading:
        case Floor(minimum=minimum):
            detail = f"writer floor is {minimum}, above this build's format level {level}"
        case Unreadable(reason=reason):
            detail = f"format record cannot be read ({reason})"
        case NoFloor():
            raise ValueError("a vault with no format record admits every build")
    return Failing(
        check,
        message=f"The vault's {detail}: this build may read the vault and may not change it.",
        fix=f"{PERSON_FIX_OPENING}run a build of knotica at or above the vault's writer "
        "floor, or repair the format record.",
    )


def _journal(store: VaultStore, topic: str) -> CheckResult:
    check = CheckId.JOURNAL_UNREADABLE
    answer = progress_read_answer(store, topic, PAGE_MIN, "")
    if answer["state"] != "unreadable":
        return Ok(check)
    return Failing(
        check,
        message=f"The topic's progress journal cannot be read ({answer['reason']}).",
        fix="Repair the journal file so it holds valid UTF-8 text; until then no entry can be "
        "appended and a session cannot end.",
    )


def _rework(topic: str, awaiting: Listed[RefusedWork]) -> CheckResult:
    check = CheckId.WORK_AWAITING_REWORK
    if awaiting.total == 0:
        return Ok(check)
    first = awaiting.items[0].item
    return Failing(
        check,
        message=f"{awaiting.total} work item(s) of the topic await rework: the gate refused "
        "them or their evaluation failed.",
        fix=f"Claim {first!r} again (claim branch {claim_branch(topic, first)!r}) to rework "
        "it from the work that came back.",
        count=awaiting.total,
    )


# ---------------------------------------------------------------------------
# Checks 7 to 12: the attention rule's signals
# ---------------------------------------------------------------------------


class _Words(NamedTuple):
    """What a failing attention check says; ``{count}`` is the signal's count where it has one."""

    message: str
    fix: str
    counted: bool


#: Checks 7 to 12 in the list's order, each named as the signal it reads is.
_ATTENTION_CHECKS = tuple(CheckId)[6:]

_ATTENTION_WORDS: Mapping[CheckId, _Words] = MappingProxyType(
    {
        CheckId.REFUSED_REWORK: _Words(
            "{count} source candidate(s) of the topic were refused at the gate and await rework.",
            "Rework the refused candidates from the fill lane so the gate can judge them again.",
            counted=True,
        ),
        CheckId.ARENA_ABORTED: _Words(
            "The topic's last arena race aborted, so its pipeline is stopped.",
            "Read why the race stopped and run it again from the improve lane.",
            counted=False,
        ),
        CheckId.BASELINE_UNREACHABLE: _Words(
            "The topic's frozen baseline is out of reach of the default branch, so every "
            "candidate would fail against it.",
            f"{PERSON_FIX_OPENING}set the topic's baseline again from a measurement the default "
            "branch can reach.",
            counted=False,
        ),
        CheckId.INSTRUMENT_CHANGED: _Words(
            "{count} part(s) of the topic's instrument changed without a person's act.",
            f"{PERSON_FIX_OPENING}review the changed baseline, band, golden set or canary and "
            "repair or accept it.",
            counted=True,
        ),
        CheckId.CANARY_ALARM: _Words(
            "The topic's canary alarm has fired.",
            f"{PERSON_FIX_OPENING}look at the canary's alarm and decide whether the measuring "
            "instrument is still sound.",
            counted=False,
        ),
        CheckId.UNATTENDED_COMMITS: _Words(
            "{count} unpushed commit(s) of the topic are flagged: no one's act is on record "
            "for them.",
            f"{PERSON_FIX_OPENING}review the flagged commits and repair them or push them.",
            counted=True,
        ),
    }
)


def check_attention(signals: Sequence[Signal]) -> tuple[CheckResult, ...]:
    """Checks 7 to 12 from a topic's attention rows; a row of any other kind is no check."""
    counts = {signal.kind: signal.count for signal in signals}
    return tuple(
        _attention_result(check, counts.get(SignalKind(check.value))) for check in _ATTENTION_CHECKS
    )


def _attention_result(check: CheckId, count: int | None) -> CheckResult:
    if count is None:
        return Ok(check)
    words = _ATTENTION_WORDS[check]
    return Failing(
        check,
        message=words.message.format(count=count),
        fix=words.fix,
        count=count if words.counted else None,
    )


def read_attention(
    store: VaultStore, vcs: VaultVcs, topic: str
) -> tuple[Signal, ...] | HealthUnreadable:
    """The topic's attention rows, read as the attention view reads them: no lint, no page body.

    The vault's history is read once, in at most eight git processes. A history that cannot be
    read is not "nothing found": it would hide a changed instrument and flagged commits.
    """
    try:
        history = read_vault_history(vcs, (topic,))
        if isinstance(history, HistoryUnavailable):
            return HealthUnreadable(f"{CheckId.INSTRUMENT_CHANGED.value}: {history.reason}")
        row = attention_row(
            store,
            vcs.root,
            topic,
            loop_state=read_loop_state(store, topic),
            golden_in_force=read_golden_manifest_sha(store, topic),
            history=history,
        )
    except _READ_FAILURES as failure:
        return _unreadable(CheckId.REFUSED_REWORK, failure)
    return row.signals
