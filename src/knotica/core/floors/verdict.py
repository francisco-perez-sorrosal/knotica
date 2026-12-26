"""What the floors answer: findings, a floor's result, the sizes, and the verdict over them.

No outcome is stored. A floor's follows from its findings and a verdict's from its floors, its
sizes and what was not judged, so neither can disagree with what it shows. ``document`` is the
one place a verdict becomes the published shape.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction

__all__ = [
    "RULES_VERSION",
    "SHRINK_THRESHOLD",
    "Finding",
    "Floor",
    "FloorResult",
    "MatchRule",
    "Outcome",
    "PageSize",
    "Sizes",
    "TopicSize",
    "Verdict",
    "document",
    "replay_id",
]

#: The version of the rules that judge. Raise it by hand whenever an outcome can move: a rule
#: of a floor, of the folding, of the parser or of lint, or the threshold below.
RULES_VERSION = 1

#: The share of its text a page loses, from which it is marked for a person to look at.
SHRINK_THRESHOLD = Fraction(1, 5)

_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_COMMIT_CHARS_IN_AN_ID = 12


class Outcome(StrEnum):
    """What a floor, or a verdict, comes to; the order is the one findings are listed in."""

    FAILED = "failed"
    DOUBTFUL = "doubtful"
    PASSED = "passed"
    NOT_APPLICABLE = "not_applicable"


_LISTED_ORDER = {outcome: place for place, outcome in enumerate(Outcome)}


class Floor(StrEnum):
    TRACEABILITY = "traceability"
    QUOTATIONS = "quotations"
    STRUCTURE = "structure"
    SOURCE_PRESERVATION = "source_preservation"


class MatchRule(StrEnum):
    """The rule that found a quotation's words in a stored source, in the order they are tried."""

    EXACT = "exact"
    NORMALIZED = "normalized"
    DEHYPHENATED = "dehyphenated"
    ELIDED = "elided"


@dataclass(frozen=True)
class Finding:
    """One thing a floor has to say: where, about what, and why in words.

    ``page`` is ``None`` when the finding concerns no single page. ``matched_by`` is set only
    where a quotation's words were found in a stored source, the cited one or another.
    """

    outcome: Outcome
    page: str | None
    about: str
    reason: str
    matched_by: MatchRule | None = None

    def __post_init__(self) -> None:
        if self.outcome is Outcome.NOT_APPLICABLE:
            raise ValueError("a finding is never not applicable")
        if not self.reason.strip():
            raise ValueError("a finding says its reason in words")
        if self.outcome is Outcome.FAILED and self.matched_by is not None:
            raise ValueError("a quotation found by a rule has not failed")


@dataclass(frozen=True)
class FloorResult:
    """How many things a floor examined, and its findings in the order it made them."""

    examined: int
    findings: tuple[Finding, ...] = ()

    def __post_init__(self) -> None:
        if self.examined < 0:
            raise ValueError(f"a floor cannot examine {self.examined} things")
        if self.examined == 0 and self.of(Outcome.PASSED):
            raise ValueError("a floor that examined nothing has nothing that passed")

    @property
    def outcome(self) -> Outcome:
        for outcome in (Outcome.FAILED, Outcome.DOUBTFUL):
            if self.of(outcome):
                return outcome
        return Outcome.PASSED if self.examined else Outcome.NOT_APPLICABLE

    def of(self, outcome: Outcome) -> tuple[Finding, ...]:
        """The findings of one outcome."""
        return tuple(finding for finding in self.findings if finding.outcome is outcome)


@dataclass(frozen=True)
class PageSize:
    """The bytes of one page's body on each side; ``None`` where the page is not there.

    A page that stands on a side and cannot be measured there gets no ``PageSize``.
    """

    page: str
    before: int | None
    after: int | None

    def __post_init__(self) -> None:
        if self.before is None and self.after is None:
            raise ValueError(f"{self.page} stands on neither side of the change")

    @property
    def lost_share(self) -> Fraction:
        """The share of its text the page lost: 0 when it lost none, 1 when it was removed."""
        if self.after is None:
            return Fraction(1)
        if self.before is None or self.after >= self.before:
            return Fraction(0)
        return Fraction(self.before - self.after, self.before)

    def is_marked(self, threshold: Fraction) -> bool:
        return self.lost_share >= threshold


@dataclass(frozen=True)
class TopicSize:
    """The bytes of all of a topic's page bodies, and of all of its stored sources' bodies."""

    pages_bytes: int
    sources_bytes: int

    @property
    def ratio(self) -> Fraction | None:
        """Pages over sources, or ``None`` when the topic stores no source's text."""
        return Fraction(self.pages_bytes, self.sources_bytes) if self.sources_bytes else None


@dataclass(frozen=True)
class Sizes:
    """The size of each touched page, and of the topic on each side.

    A side of the topic is ``None`` when a file of it cannot be measured: unknown, never zero.
    ``fault`` says in words why nothing was measured, when the measure itself failed: no page
    can then be marked, so the verdict asks for a look.
    """

    pages: tuple[PageSize, ...]
    before: TopicSize | None
    after: TopicSize | None
    fault: str | None = None

    def __post_init__(self) -> None:
        if self.fault is None:
            return
        if not self.fault.strip():
            raise ValueError("a measure that failed says why in words")
        if self.pages or self.before or self.after:
            raise ValueError("a measure that failed gives no size")


@dataclass(frozen=True, kw_only=True)
class Verdict:
    """The four floors' results and the sizes of one change to one topic.

    ``not_judged`` names the pages and stored sources of other topics the change touches.
    """

    topic: str
    commit: str
    base: str
    traceability: FloorResult
    quotations: FloorResult
    structure: FloorResult
    source_preservation: FloorResult
    sizes: Sizes
    not_judged: tuple[str, ...] = ()
    shrink_threshold: Fraction = SHRINK_THRESHOLD
    rules_version: int = RULES_VERSION

    def __post_init__(self) -> None:
        for commit in (self.commit, self.base):
            if _COMMIT.fullmatch(commit) is None:
                raise ValueError(f"{commit!r} is not a whole commit id")

    @property
    def id(self) -> str:
        return replay_id(self.topic, self.commit)

    @property
    def floors(self) -> Mapping[Floor, FloorResult]:
        return {
            Floor.TRACEABILITY: self.traceability,
            Floor.QUOTATIONS: self.quotations,
            Floor.STRUCTURE: self.structure,
            Floor.SOURCE_PRESERVATION: self.source_preservation,
        }

    @property
    def marked_pages(self) -> tuple[PageSize, ...]:
        return tuple(page for page in self.sizes.pages if page.is_marked(self.shrink_threshold))

    @property
    def outcome(self) -> Outcome:
        outcomes = {result.outcome for result in self.floors.values()}
        if Outcome.FAILED in outcomes:
            return Outcome.FAILED
        if Outcome.DOUBTFUL in outcomes or self.sizes.fault or self.marked_pages or self.not_judged:
            return Outcome.DOUBTFUL
        return Outcome.PASSED if Outcome.PASSED in outcomes else Outcome.NOT_APPLICABLE

    @property
    def reason(self) -> str:
        """One line that says why the verdict reads as it does."""
        match self.outcome:
            case Outcome.FAILED:
                return _why_failed(self)
            case Outcome.DOUBTFUL:
                return _why_doubtful(self)
            case Outcome.PASSED:
                return f"{_floors_reading(self, Outcome.PASSED)} passed"
            case Outcome.NOT_APPLICABLE:
                return "the change holds nothing for a floor to judge"


def replay_id(topic: str, commit: str) -> str:
    """The id of a replayed verdict: the same at every replay and under every rules' version."""
    return f"{topic}.{commit[:_COMMIT_CHARS_IN_AN_ID]}"


def document(verdict: Verdict) -> dict[str, object]:
    """The verdict in full, in the published shape: plain JSON values, every key present."""
    return {
        "id": verdict.id,
        "topic": verdict.topic,
        "commit": verdict.commit,
        "base": verdict.base,
        "outcome": verdict.outcome.value,
        "reason": verdict.reason,
        "floors": {floor.value: _floor_shown(result) for floor, result in verdict.floors.items()},
        "page_sizes": [_page_shown(page, verdict) for page in verdict.sizes.pages],
        "topic_size": {
            "before": _topic_shown(verdict.sizes.before),
            "after": _topic_shown(verdict.sizes.after),
        },
        "not_judged": sorted(verdict.not_judged),
        "shrink_threshold": float(verdict.shrink_threshold),
        "rules_version": verdict.rules_version,
    }


def _floor_shown(result: FloorResult) -> dict[str, object]:
    listed = sorted(result.findings, key=lambda finding: _LISTED_ORDER[finding.outcome])
    return {
        "outcome": result.outcome.value,
        "examined": result.examined,
        "findings": [
            {
                "outcome": finding.outcome.value,
                "page": finding.page,
                "about": finding.about,
                "reason": finding.reason,
                "matched_by": finding.matched_by.value if finding.matched_by else None,
            }
            for finding in listed
        ],
    }


def _page_shown(page: PageSize, verdict: Verdict) -> dict[str, object]:
    return {
        "page": page.page,
        "before_bytes": page.before,
        "after_bytes": page.after,
        "lost_share": float(page.lost_share),
        "marked": page.is_marked(verdict.shrink_threshold),
    }


def _topic_shown(size: TopicSize | None) -> dict[str, object] | None:
    if size is None:
        return None
    return {
        "pages_bytes": size.pages_bytes,
        "sources_bytes": size.sources_bytes,
        "ratio": None if size.ratio is None else float(size.ratio),
    }


# ---------------------------------------------------------------------------
# A verdict's reason, in words
# ---------------------------------------------------------------------------


def _why_failed(verdict: Verdict) -> str:
    return "; ".join(
        f"{_words(floor)} failed: {_failures(floor, result)}"
        for floor, result in verdict.floors.items()
        if result.outcome is Outcome.FAILED
    )


def _failures(floor: Floor, result: FloorResult) -> str:
    failed = result.of(Outcome.FAILED)
    match floor:
        case Floor.TRACEABILITY:
            return f"{len(failed)} of {_counted(result.examined, 'claim')}"
        case Floor.QUOTATIONS:
            return f"{len(failed)} of {_counted(result.examined, 'quotation')}"
        case Floor.STRUCTURE:
            return _counted(len(failed), "new finding")
        case Floor.SOURCE_PRESERVATION:
            # A source both lost and damaged has two findings and is still one source.
            sources = {finding.about for finding in failed}
            return f"{len(sources)} of {_counted(result.examined, 'source')}"


def _why_doubtful(verdict: Verdict) -> str:
    floors_by_doubt: dict[str, list[Floor]] = {}
    for floor, result in verdict.floors.items():
        if result.outcome is Outcome.DOUBTFUL:
            floors_by_doubt.setdefault(_doubt(result), []).append(floor)
    causes = [f"{_listed(floors)} doubtful: {doubt}" for doubt, floors in floors_by_doubt.items()]
    if verdict.sizes.fault:
        causes.append(verdict.sizes.fault)
    if verdict.marked_pages:
        causes.append(f"{_counted(len(verdict.marked_pages), 'page')} marked for size")
    if verdict.not_judged:
        causes.append(f"{_counted(len(verdict.not_judged), 'file')} of other topics not judged")
    return "; ".join(causes)


def _doubt(result: FloorResult) -> str:
    first, *others = result.of(Outcome.DOUBTFUL)
    said = " ".join(first.reason.split()).removesuffix(".")
    return f"{said}, and {len(others)} more" if others else said


def _floors_reading(verdict: Verdict, outcome: Outcome) -> str:
    return _listed(floor for floor, result in verdict.floors.items() if result.outcome is outcome)


def _listed(floors: Iterable[Floor]) -> str:
    *others, last = [_words(floor) for floor in floors]
    return f"{', '.join(others)} and {last}" if others else last


def _words(floor: Floor) -> str:
    return floor.value.replace("_", " ")


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
