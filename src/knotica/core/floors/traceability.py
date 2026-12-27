"""Traceability: every claim a change adds or alters can be followed to a stored source.

Only new claims are judged: those that no page of the topic held on the base, in the same words
and citing the same sources. Whether a source supports the claim is not asked here.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from knotica.core.floors.change import Change, EntryKind, NotText, Snapshot, Text
from knotica.core.floors.folding import fold
from knotica.core.floors.passages import Citation, parse_page
from knotica.core.floors.verdict import Finding, FloorResult, Outcome

__all__ = ["check"]


@dataclass(frozen=True)
class _Claim:
    """A claim as one snapshot holds it. Two of the same ``identity`` are one claim, wherever
    they stand."""

    page: str
    text: str
    citations: tuple[Citation, ...]
    identity: tuple[str, frozenset[str]]


def check(change: Change) -> FloorResult:
    """Judge the claims of the topic that the change adds or alters."""
    doubts: list[Finding] = []
    claims: list[_Claim] = []
    for page in _touched_pages(change):
        if why := _why_unreadable(change, page):
            doubts.append(Finding(Outcome.DOUBTFUL, page, "the page", why))
        else:
            claims += _claims(change, change.after, page)
    if claims:
        held = _held_on_the_base(change)
        claims = [claim for claim in claims if claim.identity not in held]
    findings = [finding for claim in claims if (finding := _finding(change, claim))]
    return FloorResult(examined=len(claims), findings=(*doubts, *findings))


def _touched_pages(change: Change) -> Iterator[str]:
    pages = {*change.base.pages(change.topic), *change.after.pages(change.topic)}
    return (path for path in change.touched_paths if path in pages)


def _why_unreadable(change: Change, page: str) -> str | None:
    """Why what is new on the page cannot be told, or ``None`` when both sides can be read."""
    for snapshot, side in ((change.base, "on the base"), (change.after, "after the change")):
        blob = snapshot.read(page)
        if isinstance(blob, NotText):
            return f"The page cannot be read {side}: {blob.reason}."
    return None


# ---------------------------------------------------------------------------
# Which claims are new
# ---------------------------------------------------------------------------


def _held_on_the_base(change: Change) -> frozenset[tuple[str, frozenset[str]]]:
    return frozenset(
        claim.identity
        for page in change.base.pages(change.topic)
        for claim in _claims(change, change.base, page)
    )


def _claims(change: Change, snapshot: Snapshot, page: str) -> list[_Claim]:
    """The claims of one page of ``snapshot``; none where it holds no text there.

    A key counts as a citation only while its source is stored. So identities are taken against
    the sources of both sides: a claim its author left alone stays the same claim when the change
    stores or deletes the source it names.
    """
    blob = snapshot.read(page)
    if not isinstance(blob, Text):
        return []
    of_either_side = change.base.source_paths | change.after.source_paths
    as_held = parse_page(blob.body, change.topic, snapshot.source_paths).claims
    as_compared = parse_page(blob.body, change.topic, of_either_side).claims
    return [
        _Claim(
            page=page,
            text=held.text,
            citations=held.citations,
            identity=(fold(held.text), frozenset(cited.path for cited in compared.citations)),
        )
        for held, compared in zip(as_held, as_compared, strict=True)
    ]


# ---------------------------------------------------------------------------
# What a new claim reads
# ---------------------------------------------------------------------------


def _finding(change: Change, claim: _Claim) -> Finding | None:
    """What is wrong with a new claim, or in doubt about it; ``None`` when it passes."""
    if fault := _fault(claim):
        unread = _unreadable_pages_of_the_base(change)
        if not unread:
            return Finding(Outcome.FAILED, claim.page, claim.text, f"{fault}.")
        return Finding(
            Outcome.DOUBTFUL,
            claim.page,
            claim.text,
            f"{fault}, and whether it is new cannot be told: "
            f"{', '.join(unread)} cannot be read on the base.",
        )
    sources = [cited.path for cited in claim.citations]
    if any(change.after.entries[path].kind is EntryKind.FILE for path in sources):
        return None
    return Finding(
        Outcome.DOUBTFUL,
        claim.page,
        claim.text,
        f"No source the claim cites is a file of its own: {', '.join(sources)}.",
    )


def _fault(claim: _Claim) -> str | None:
    """Why the claim cannot be followed to a stored source, if it cannot."""
    not_stored = [cited.path for cited in claim.citations if not cited.stored]
    if not_stored:
        return f"The claim links to a source that is not stored: {', '.join(not_stored)}"
    return None if claim.citations else "The claim cites no stored source"


def _unreadable_pages_of_the_base(change: Change) -> list[str]:
    """The pages that may hold any claim, so that none can be called new for certain."""
    base = change.base
    return [page for page in base.pages(change.topic) if isinstance(base.read(page), NotText)]
