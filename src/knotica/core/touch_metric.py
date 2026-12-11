"""Human touches per merged change, computed from the vault's own git history.

A merged change is one commit on the default branch's first-parent line, together
with every commit that merge brought in which was not already on that line; so a
change landed directly and a branch a gate merged each count once. A change is
*attributed* when its main-line commit carries a complete, valid trailer block.
A *touch* is a commit in an attributed change whose recorded kind is ``human`` and
whose recorded operation is a person's decision (not the record of a run).

The computation is pure and linear in the number of commits: ``read_touch_metric``
makes one history read and hands the rows to ``compute_touch_metric``, so there is
no cache and no state beyond git. A history that cannot be read gives
``Unavailable`` and never an exception, so a status surface can always render.
The module imports only the standard library and knotica's own core.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, assert_never

from knotica.core.operation_classes import read_trailer_block
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import CommitRow

_LABEL = "Human touches per merged change"


@dataclass(frozen=True)
class Measured:
    """The counts over a readable history."""

    touches: int
    attributed: int
    unattributed: int

    @property
    def touches_per_change(self) -> float | None:
        """Touches divided by attributed changes; ``None`` when no change is attributed."""
        return self.touches / self.attributed if self.attributed else None


@dataclass(frozen=True)
class Unavailable:
    """The history could not be read; ``reason`` is for logs, not for display."""

    reason: str


TouchMetric = Measured | Unavailable


def read_touch_metric(vcs: VaultVcs) -> TouchMetric:
    """Measure the vault's default branch with one history read."""
    try:
        rows = vcs.commit_rows(vcs.default_branch())
    except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        return Unavailable(str(error))
    return compute_touch_metric(rows, rows[0].sha) if rows else Measured(0, 0, 0)


def compute_touch_metric(rows: Sequence[CommitRow], tip: str) -> Measured:
    """Count touches and changes over ``rows``, walking back from ``tip``.

    Changes are taken oldest first so that a merge's change is exactly the
    commits no earlier change has already claimed. A parent absent from ``rows``
    (a shallow history) ends its walk rather than failing.
    """
    by_sha = {row.sha: row for row in rows}
    claimed: set[str] = set()
    touches = attributed = unattributed = 0
    for main_line in reversed(_first_parent_chain(by_sha, tip)):
        change = _claim_change(by_sha, main_line, claimed)
        if read_trailer_block(main_line.trailers) is None:
            unattributed += 1
            continue
        attributed += 1
        touches += sum(_is_human_decision(commit) for commit in change)
    return Measured(touches, attributed, unattributed)


def render_touch_metric(metric: TouchMetric) -> str:
    """The one line every text surface shows."""
    match metric:
        case Measured(touches=touches, attributed=attributed, unattributed=unattributed):
            ratio = metric.touches_per_change
            if ratio is None:
                return f"{_LABEL}: no change is attributed yet ({unattributed} unattributed)"
            return (
                f"{_LABEL}: {ratio:.2f} "
                f"({touches} touches over {attributed} attributed changes; "
                f"{unattributed} unattributed)"
            )
        case Unavailable():
            return f"{_LABEL}: unavailable (history could not be read)"
        case _ as unreachable:
            assert_never(unreachable)


def touch_metric_payload(metric: TouchMetric) -> dict[str, Any]:
    """The ``human_touch`` block a status payload carries, measured or unavailable."""
    match metric:
        case Measured(touches=touches, attributed=attributed, unattributed=unattributed):
            return {
                "state": "measured",
                "touches": touches,
                "attributed_changes": attributed,
                "unattributed_changes": unattributed,
                "touches_per_change": metric.touches_per_change,
            }
        case Unavailable(reason=reason):
            return {"state": "unavailable", "reason": reason}
        case _ as unreachable:
            assert_never(unreachable)


def touch_metric_from_payload(block: dict[str, Any]) -> TouchMetric:
    """Read a ``human_touch`` block back, so a text surface renders what a payload carries."""
    if block["state"] == "measured":
        return Measured(
            block["touches"], block["attributed_changes"], block["unattributed_changes"]
        )
    return Unavailable(block["reason"])


def _first_parent_chain(by_sha: dict[str, CommitRow], tip: str) -> list[CommitRow]:
    """The commits from ``tip`` back along first parents, newest first."""
    chain: list[CommitRow] = []
    visited: set[str] = set()
    row = by_sha.get(tip)
    while row is not None and row.sha not in visited:
        visited.add(row.sha)
        chain.append(row)
        row = by_sha.get(row.parents[0]) if row.parents else None
    return chain


def _claim_change(
    by_sha: dict[str, CommitRow], main_line: CommitRow, claimed: set[str]
) -> list[CommitRow]:
    """The main-line commit plus every ancestor of its merged-in parents not yet claimed."""
    claimed.add(main_line.sha)
    change = [main_line]
    pending = list(main_line.parents[1:])
    while pending:
        row = by_sha.get(pending.pop())
        if row is None or row.sha in claimed:
            continue
        claimed.add(row.sha)
        change.append(row)
        pending.extend(row.parents)
    return change


def _is_human_decision(commit: CommitRow) -> bool:
    recorded = read_trailer_block(commit.trailers)
    return (
        recorded is not None
        and recorded.principal.kind == "human"
        and recorded.operation.cls == "decision"
    )
