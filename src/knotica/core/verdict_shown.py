"""What an answer shows of the floors' verdict on one candidate.

:func:`shown` is the object every answer carries under ``floors_verdict``: the verdict's id, its
outcome and each failed floor with its first findings; the whole record is read by the id.
:func:`outcome_shown` puts it beside the outcome stamped on a source's suggestion. The stamp holds
no verdict, so it is found among the committed records.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from knotica.core.floors.recorded import (
    MergedFate,
    SourceSubject,
    VerdictRecord,
    WaitingFate,
    read_verdicts,
)
from knotica.core.floors.verdict import Floor, Outcome
from knotica.core.gate_inputs import REFUSAL_REASON_KEY
from knotica.core.vcs import GitError, VaultVcs

__all__ = ["FLOORS_VERDICT_KEY", "outcome_shown", "shown", "verdict_behind", "verdicts_of"]

FLOORS_VERDICT_KEY = "floors_verdict"

_FINDINGS_SHOWN = 5
_ABOUT_CHARS_SHOWN = 200


def shown(record: VerdictRecord | None) -> dict[str, Any] | None:
    """The verdict as an answer carries it; ``None`` where no floor judged."""
    if record is None:
        return None
    return {
        "id": record.id,
        "outcome": record.verdict.outcome.value,
        "failures": [_failure(record, floor) for floor in record.failed_floors],
    }


def _failure(record: VerdictRecord, floor: Floor) -> dict[str, Any]:
    failed = [one for one in record.verdict.of(floor).findings if one.outcome is Outcome.FAILED]
    return {
        "floor": floor.value,
        "total_count": len(failed),
        "findings": [
            {"page": one.page, "about": _cut(one.about), "reason": one.reason}
            for one in failed[:_FINDINGS_SHOWN]
        ],
    }


def _cut(about: str) -> str:
    if len(about) <= _ABOUT_CHARS_SHOWN:
        return about
    return f"{about[: _ABOUT_CHARS_SHOWN - 1]}…"


def outcome_shown(
    gate_outcome: Mapping[str, Any] | None, suggestion_id: str, records: Iterable[VerdictRecord]
) -> dict[str, Any] | None:
    """A stamped ``gate_outcome`` with the floors' verdict behind it and why it was refused.

    Both are ``None`` where there is none: an outcome stamped before the floors judged, a merge.
    """
    if gate_outcome is None:
        return None
    return {
        REFUSAL_REASON_KEY: None,
        **gate_outcome,
        FLOORS_VERDICT_KEY: shown(verdict_behind(gate_outcome, suggestion_id, records)),
    }


def verdict_behind(
    gate_outcome: Mapping[str, Any], suggestion_id: str, records: Iterable[VerdictRecord]
) -> VerdictRecord | None:
    """The newest of ``records``, newest first, whose source ended as ``gate_outcome`` says."""
    return next((one for one in records if _ended_so(one, gate_outcome, suggestion_id)), None)


def _ended_so(record: VerdictRecord, gate_outcome: Mapping[str, Any], suggestion_id: str) -> bool:
    subject, fate = record.subject, record.fate
    if not isinstance(subject, SourceSubject) or subject.suggestion_id != suggestion_id:
        return False
    if isinstance(fate, WaitingFate):
        return False
    reason = None if isinstance(fate, MergedFate) else fate.refusal_reason
    stamped = (gate_outcome.get(key) for key in ("verdict", REFUSAL_REASON_KEY, "scalar"))
    return (fate.state, reason, fate.scalar) == tuple(stamped)


def verdicts_of(vault_path: Path, topic: str) -> Sequence[VerdictRecord]:
    """The readable verdicts of ``topic``, newest first; none when git cannot read them.

    They only add to an answer, which must not fail for want of them.
    """
    try:
        return read_verdicts(VaultVcs(vault_path), [topic])[topic].records
    except GitError:
        return ()
