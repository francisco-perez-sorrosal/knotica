"""What the floors answer, in the scenarios' words: a verdict, a replay, and an audit list.

Scenarios speak the specification's words: a floor's outcome is ``passed``, ``failed``,
``look`` or ``not applicable``; the floors are ``traceability``, ``quotations``, ``structure``
and ``source preservation``; a match is named by one of four rules. The interface spells each
of them, and every field, its own way. ``read_verdict``, ``read_replays`` and ``read_audit`` are
the one place that turns its spelling into these words; a value outside a closed set raises, so
no scenario passes on an answer that was not understood. ``read_audit`` is unbound until the
verdicts' read is built: it raises with the words of what it stands for.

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

#: The interface's spelling of each closed set, and the scenarios' word for each value.
_OUTCOME_WORDS = {
    "passed": PASSED,
    "failed": FAILED,
    "doubtful": LOOK,
    "not_applicable": NOT_APPLICABLE,
}
_FLOOR_WORDS = {
    "traceability": TRACEABILITY,
    "quotations": QUOTATIONS,
    "structure": STRUCTURE,
    "source_preservation": PRESERVATION,
}
_RULE_WORDS = {
    "exact": EXACTLY,
    "normalized": READS_THE_SAME,
    "dehyphenated": HYPHEN_LEFT_OUT,
    "elided": IN_PIECES,
}
#: A finding says something of one thing, so it is never ``not_applicable``.
_FINDING_OUTCOMES = ("failed", "doubtful", "passed")
_SCHEMA_VERSION = 1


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
    topic_before: TopicSize | None  # None when the answer says it is unknown
    topic_after: TopicSize | None
    threshold: float
    rules_version: str
    not_judged: tuple[str, ...]  # files of other topics the change touches
    reason: str  # why the verdict as a whole reads as it does, never empty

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
# From the interface's spelling to these words
# ---------------------------------------------------------------------------


def read_verdict(answered: dict[str, Any]) -> Verdict:
    """One verdict in full, whichever answer holds it; fields beside it are left unread."""
    floors = _in_words(_FLOOR_WORDS, answered["floors"])
    page_sizes = {
        row["page"]: PageSize(row["before_bytes"], row["after_bytes"], row["marked"])
        for row in answered["page_sizes"]
    }
    assert len(page_sizes) == len(answered["page_sizes"]), "a page has two rows of sizes"
    reason = answered["reason"]
    assert isinstance(reason, str) and reason, f"a verdict's reason is never empty: {reason!r}"
    return Verdict(
        verdict_id=answered["id"],
        topic=answered["topic"],
        commit=answered["commit"],
        base=answered["base"],
        outcome=_OUTCOME_WORDS[answered["outcome"]],
        floors={floor: _floor_result(found) for floor, found in floors.items()},
        page_sizes=page_sizes,
        topic_before=_topic_size(answered["topic_size"]["before"]),
        topic_after=_topic_size(answered["topic_size"]["after"]),
        threshold=answered["shrink_threshold"],
        rules_version=_rules_version(answered["rules_version"]),
        not_judged=tuple(answered["not_judged"]),
        reason=reason,
    )


def read_replays(answered: dict[str, Any]) -> dict[str, Replay]:
    """The replay's ``--json`` answer, one ``Replay`` for each topic it covers."""
    assert answered["schema_version"] == _SCHEMA_VERSION, answered["schema_version"]
    replays = {}
    for found in answered["topics"]:
        commits, audit = found["commits"], found["audit"]
        by_floor = _in_words(_FLOOR_WORDS, found["floors_by_outcome"])
        replays[found["topic"]] = Replay(
            vault=answered["vault"],
            tip=answered["tip"],
            rules_version=_rules_version(answered["rules_version"]),
            threshold=answered["shrink_threshold"],
            commits_on_the_line=commits["on_line"],
            commits_judged=commits["judged"],
            commits_not_judged=commits["not_judged"],
            by_outcome=_in_words(_OUTCOME_WORDS, found["verdicts_by_outcome"]),
            by_floor={
                floor: _in_words(_OUTCOME_WORDS, counts) for floor, counts in by_floor.items()
            },
            verdicts=tuple(read_verdict(verdict) for verdict in found["verdicts"]),
            audit=None if audit is None else _audit_of(audit),
        )
    assert len(replays) == len(answered["topics"]), "a topic is answered twice"
    return replays


def read_audit(answered: dict[str, Any]) -> Audit:
    raise UnboundDriverError(
        "an audit list: the seed it was drawn with and the ids drawn, in order, failing and "
        "passing told apart"
    )


def _in_words(words: dict[str, str], answered: dict[str, Any]) -> dict[str, Any]:
    """``answered``, which has a key for every value of a closed set, keyed by the words."""
    assert set(answered) == set(words), f"expected {sorted(words)}, got {sorted(answered)}"
    return {words[value]: answered[value] for value in words}


def _floor_result(found: dict[str, Any]) -> FloorResult:
    return FloorResult(
        outcome=_OUTCOME_WORDS[found["outcome"]],
        examined=found["examined"],
        findings=tuple(_finding(finding) for finding in found["findings"]),
    )


def _finding(found: dict[str, Any]) -> Finding:
    assert found["outcome"] in _FINDING_OUTCOMES, f"a finding's outcome: {found['outcome']!r}"
    matched_by = found["matched_by"]
    return Finding(
        page=found["page"],
        about=found["about"],
        reason=found["reason"],
        rule=None if matched_by is None else _RULE_WORDS[matched_by],
    )


def _topic_size(side: dict[str, Any] | None) -> TopicSize | None:
    if side is None:
        return None
    return TopicSize(side["pages_bytes"], side["sources_bytes"], side["ratio"])


def _rules_version(answered: object) -> str:
    assert isinstance(answered, int), f"the rules' version is a whole number: {answered!r}"
    return str(answered)


def _audit_of(block: dict[str, Any]) -> Audit:
    """The block an answer gives when it drew an audit list; failing is read before passing."""
    failing, passing = tuple(block["failed"]), tuple(block["passed"])
    return Audit(block["seed"], failing + passing, failing, passing)
