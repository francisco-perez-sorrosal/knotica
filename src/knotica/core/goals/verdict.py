"""The verdict rule and the moves of a goal's check state.

Two pure functions are the only way a goal's standing changes:

* ``decide`` turns an answer's citations into a verdict. It reads the citations, the goal's
  ``must_cite`` and the names of the sources stored at the commit the answer read, and nothing
  else: no judge, no score, no threshold, so the same answer gives the same verdict anywhere.
* ``advance`` takes a check state and the evidence of one more check and returns the next state
  with what it did to the goal. It has no branch that replaces a ``Closed`` closure, so the time
  of a goal's first close and the sibling stored beside it never change once set.

``cap_answer`` bounds the answer text a record keeps, so the goals file stays a small read.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal

from knotica.core.goals.record import (
    CheckState,
    Closed,
    Evidence,
    NeverClosed,
    Reason,
    SiblingOutcome,
    Verdict,
)

# A stored answer holds at most this many code points; the check's own reply keeps the full text.
ANSWER_CAP = 2000

Effect = Literal["closed", "reopened", "stayed_open", "stayed_closed"]


@dataclass(frozen=True)
class Decision:
    """What the verdict rule made of one answer; ``reasons`` is empty exactly on a pass."""

    verdict: Verdict
    reasons: tuple[Reason, ...]
    unresolved: tuple[str, ...]
    matched: tuple[str, ...]


def decide(
    cited: Sequence[str], must_cite: Sequence[str], stored_names: Collection[str]
) -> Decision:
    """Pass when the answer cites only stored sources and at least one valid key of ``must_cite``.

    Names are compared by exact string equality: no case or Unicode folding. A key cited twice
    counts once. With no citation at all that is the only reason reported.
    """
    if not cited:
        return Decision("fail", ("no_citations",), (), ())
    stored = frozenset(stored_names)
    distinct = tuple(dict.fromkeys(cited))
    unresolved = tuple(key for key in distinct if key not in stored)
    matched = tuple(key for key in must_cite if key in distinct)
    reasons: list[Reason] = []
    if unresolved:
        reasons.append("unresolved_citation")
    if not any(key in stored for key in matched):
        reasons.append("must_cite_not_cited")
    return Decision("fail" if reasons else "pass", tuple(reasons), unresolved, matched)


def advance(
    check: CheckState, evidence: Evidence, sibling: SiblingOutcome | None
) -> tuple[CheckState, Effect]:
    """The state after one more check, and whether the goal closed, reopened or stayed as it was.

    ``sibling`` is given exactly at a goal's first pass, where it is stored beside the first
    close; any other check passes ``None``. A sibling's own verdict never reaches ``passes``.
    """
    passed = evidence.verdict == "pass"
    first_pass = isinstance(check.closure, NeverClosed) and passed
    if first_pass != (sibling is not None):
        raise ValueError("a sibling is given at a goal's first pass and at no other check")
    closure = Closed(evidence.at, sibling) if first_pass and sibling is not None else check.closure
    state = CheckState(
        checks_run=check.checks_run + 1,
        checks_passed=check.checks_passed + passed,
        last_check=evidence,
        closure=closure,
    )
    return state, _effect(check.passes, passed)


def _effect(was_passing: bool, now_passing: bool) -> Effect:
    if was_passing:
        return "stayed_closed" if now_passing else "reopened"
    return "closed" if now_passing else "stayed_open"


def cap_answer(text: str) -> tuple[str, bool]:
    """The text a record stores and whether it was cut.

    A longer text is cut at the last whitespace within the cap (at the cap when there is none),
    so no word is left half there; a word that ends exactly at the cap is kept whole.
    """
    if len(text) <= ANSWER_CAP:
        return text, False
    window = text[:ANSWER_CAP]
    if not text[ANSWER_CAP].isspace():
        window = window[: _last_whitespace(window)]
    return window.rstrip() or text[:ANSWER_CAP], True


def _last_whitespace(text: str) -> int:
    for index in range(len(text) - 1, -1, -1):
        if text[index].isspace():
            return index
    return len(text)
