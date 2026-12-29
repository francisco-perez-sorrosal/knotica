"""The audit list: which verdicts a person reads, of a replay or of those recorded, drawn with a
seed.

The draw orders the ids by the SHA-256 of the seed and each id and takes the first ones. There
is no random generator, so one seed over one set of verdicts gives one list, in one order, on
every platform and Python version.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from knotica.core.floors.verdict import Outcome

__all__ = ["AuditList", "draw"]

_MOST_FAILED = 30
_MOST_PASSED = 10
#: Stands between the seed and the id in what is hashed. No command-line argument can hold a NUL,
#: so no seed can run into an id and give another pair's text.
_SEPARATOR = "\0"


@dataclass(frozen=True)
class AuditList:
    """The ids drawn with ``seed``, in the order drawn: failed verdicts, and passed ones."""

    seed: str
    failed: tuple[str, ...]
    passed: tuple[str, ...]


def draw(verdicts: Iterable[tuple[str, Outcome]], seed: str) -> AuditList:
    """Up to 30 of the failed verdicts and up to 10 of the passed ones, in the seed's order,
    of verdicts given each by its id and its outcome."""
    judged = tuple(verdicts)
    return AuditList(
        seed,
        failed=_drawn(judged, Outcome.FAILED, _MOST_FAILED, seed),
        passed=_drawn(judged, Outcome.PASSED, _MOST_PASSED, seed),
    )


def _drawn(
    verdicts: tuple[tuple[str, Outcome], ...], outcome: Outcome, most: int, seed: str
) -> tuple[str, ...]:
    def place(verdict_id: str) -> bytes:
        # A command line hands over bytes that are not UTF-8 as surrogates: hash the bytes.
        hashed = f"{seed}{_SEPARATOR}{verdict_id}".encode("utf-8", errors="surrogateescape")
        return hashlib.sha256(hashed).digest()

    ids = [verdict_id for verdict_id, its in verdicts if its is outcome]
    return tuple(sorted(ids, key=place)[:most])
