"""What the floors answer, in the scenarios' words: a verdict, a replay, and an audit list.

Scenarios speak the specification's words: a floor's outcome is ``passed``, ``failed``,
``look`` or ``not applicable``; the floors are ``traceability``, ``quotations``, ``structure``
and ``source preservation``; a match is named by one of four rules. The designed interface may
spell each of them, and every field, its own way. ``read_verdict``, ``read_replays`` and
``read_audit`` are the one place that turns its spelling into these words, and they are unbound
until the interface is designed: each raises with the words of what it stands for.

A verdict is one shape wherever it is shown: in a replay's ``--json``, and in full by its id in
the verdicts' read. ``read_verdict`` reads both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from drivers import UnboundDriverError

PASSED, FAILED, LOOK, NOT_APPLICABLE = "passed", "failed", "look", "not applicable"
OUTCOMES = (PASSED, FAILED, LOOK, NOT_APPLICABLE)

TRACEABILITY, QUOTATIONS = "traceability", "quotations"
STRUCTURE, PRESERVATION = "structure", "source preservation"
FLOORS = (TRACEABILITY, QUOTATIONS, STRUCTURE, PRESERVATION)

#: The four rules a quotation is matched by, in the order they are tried.
EXACTLY = "exactly as written"
READS_THE_SAME = "reading the same"
HYPHEN_LEFT_OUT = "a hyphen between two letters left out"
IN_PIECES = "the pieces of an ellipsis, in order"


@dataclass(frozen=True)
class Finding:
    page: str | None  # the page's path in the vault, or None when it concerns no page
    about: str  # the text or the subject at fault, as the answer gives it
    reason: str
    rule: str | None = None  # of a quotation found: the rule that found it

    @property
    def words(self) -> str:
        return " ".join(part for part in (self.page, self.about, self.reason) if part)


@dataclass(frozen=True)
class FloorResult:
    outcome: str
    examined: int
    findings: tuple[Finding, ...]

    @property
    def words(self) -> str:
        return "\n".join(finding.words for finding in self.findings)


@dataclass(frozen=True)
class PageSize:
    """The bytes of a page's text before and after (``None`` where the page is not there)."""

    before: int | None
    after: int | None
    marked: bool


@dataclass(frozen=True)
class TopicSize:
    pages: int
    sources: int
    ratio: float | None  # None when the answer states that there is no ratio


@dataclass(frozen=True)
class Verdict:
    verdict_id: str
    topic: str
    commit: str  # the whole commit id of the state that was judged
    base: str  # the whole commit id it was judged against
    outcome: str
    floors: dict[str, FloorResult]
    page_sizes: dict[str, PageSize]  # by the page's path in the vault
    topic_before: TopicSize
    topic_after: TopicSize
    threshold: float
    rules_version: str
    not_judged: tuple[str, ...]  # files of other topics the change touches
    reason: str  # why the verdict as a whole reads as it does, or "" when nothing is said

    @property
    def outcomes(self) -> dict[str, str]:
        return {name: self.floors[name].outcome for name in self.floors}

    @property
    def failed_floors(self) -> set[str]:
        return {name for name, result in self.floors.items() if result.outcome == FAILED}

    @property
    def marked_pages(self) -> set[str]:
        return {page for page, size in self.page_sizes.items() if size.marked}


@dataclass(frozen=True)
class Audit:
    seed: str
    ids: tuple[str, ...]  # every drawn id, failing and passing, in the order they are given
    failing: tuple[str, ...]
    passing: tuple[str, ...]


@dataclass(frozen=True)
class Replay:
    vault: str
    tip: str
    rules_version: str
    threshold: float
    commits_on_the_line: int
    commits_judged: int
    commits_not_judged: int  # those that change no page, and the first
    by_outcome: dict[str, int]
    by_floor: dict[str, dict[str, int]]  # for each floor, its verdicts by outcome
    verdicts: tuple[Verdict, ...]
    audit: Audit | None

    def of(self, commit: str) -> Verdict:
        found = [verdict for verdict in self.verdicts if verdict.commit == commit]
        assert len(found) == 1, f"{commit} has {len(found)} verdicts in this replay, not one"
        return found[0]


# ---------------------------------------------------------------------------
# Unbound until the interface is designed
# ---------------------------------------------------------------------------


def read_verdict(answered: dict[str, Any]) -> Verdict:
    raise UnboundDriverError(
        "a verdict as an answer gives it in full: its id, topic, commit and base; its outcome; "
        "each of the four floors with its outcome, the number of things it examined and its "
        "findings (page, text or subject, reason, and the rule that matched a quotation); each "
        "changed page's size before and after and whether it is marked; the topic's pages, "
        "sources and their ratio before and after; the threshold; the version of the rules; the "
        "files of other topics not judged"
    )


def read_replays(answered: dict[str, Any]) -> dict[str, Replay]:
    """The replay's ``--json`` answer, one ``Replay`` for each topic it covers."""
    raise UnboundDriverError(
        "the replay's machine-readable answer, for each topic it covers: the vault, the tip, the "
        "version of the rules, the threshold, the counts of commits and of verdicts by outcome "
        "and by floor, every verdict in full, and the audit list when a seed was given"
    )


def read_audit(answered: dict[str, Any]) -> Audit:
    raise UnboundDriverError(
        "an audit list: the seed it was drawn with and the ids drawn, in order, failing and "
        "passing told apart"
    )
