"""Source preservation: no stored source is lost from the topic's pages, or damaged.

A source is lost when a page of the topic cited it on the base and none does after the change.
It is damaged when the text it stores differs, or when it is gone. Only a trial a person applied
clears a loss, and nothing clears a damage.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping

from knotica.core.floors.change import (
    Another,
    Blob,
    Change,
    EntryKind,
    NotText,
    Person,
    Snapshot,
    Text,
    Trial,
    TrialVerdict,
    Unnamed,
    citation_key,
)
from knotica.core.floors.passages import parse_page
from knotica.core.floors.verdict import Finding, FloorResult, Outcome
from knotica.core.page import parse_page as split_page
from knotica.core.vault_layout import SOURCES_DIR

__all__ = ["check"]

#: Each page of the topic with the paths of the sources it cites, or why it cannot be read.
_CitedByPage = Mapping[str, frozenset[str] | NotText]

_CLEAR_NOTHING = (TrialVerdict.KEEP, TrialVerdict.QUALIFY)


def check(change: Change) -> FloorResult:
    """Judge the sources the topic stores, or cites, on the base against what the change leaves."""
    stored = change.base.sources(change.topic)
    if not stored or not _touches_the_topic(change):
        return FloorResult(examined=0)
    before, after = _cited_by_page(change, change.base), _cited_by_page(change, change.after)
    pages_citing = _pages_citing(before, change.base.source_paths)
    still_cited = _pages_citing(after)
    lost = [source for source in sorted(pages_citing) if source not in still_cited]
    findings = [
        *(finding for source in stored if (finding := _damage(change, source))),
        *(_loss(change, source, pages_citing[source], after) for source in lost),
    ]
    if change.base.source_paths - still_cited.keys() - pages_citing.keys():
        findings += _unknown_losses(change, before)
    return FloorResult(examined=len({*stored, *pages_citing}), findings=tuple(findings))


def _touches_the_topic(change: Change) -> bool:
    of_the_topic = {
        path
        for snapshot in (change.base, change.after)
        for path in (*snapshot.pages(change.topic), *snapshot.sources(change.topic))
    }
    return not of_the_topic.isdisjoint(change.touched_paths)


# ---------------------------------------------------------------------------
# Which sources each page cites
# ---------------------------------------------------------------------------


def _cited_by_page(change: Change, snapshot: Snapshot) -> _CitedByPage:
    """What each page of ``snapshot`` cites, among the sources stored on either side: a page that
    still names a source the change deletes has not dropped it."""
    source_paths = change.base.source_paths | change.after.source_paths
    cited: dict[str, frozenset[str] | NotText] = {}
    for page in snapshot.pages(change.topic):
        blob = snapshot.read(page)
        if isinstance(blob, Text):
            declared = _cited_by_the_frontmatter(blob, change.topic, source_paths)
            cited[page] = declared | _cited_in(blob.body, change.topic, source_paths)
        elif blob is not None:
            cited[page] = blob
    return cited


def _cited_in(text: str, topic: str, source_paths: frozenset[str]) -> frozenset[str]:
    passages = parse_page(text, topic, source_paths).passages
    return frozenset(cited.path for passage in passages for cited in passage.citations)


def _cited_by_the_frontmatter(
    page: Text, topic: str, source_paths: frozenset[str]
) -> frozenset[str]:
    """What the page's ``sources`` field cites: by key, whatever the key's shape, or by a link.

    Frontmatter that does not parse has no fields, so every source it names counts.
    """
    fields, broken, body = split_page(page.raw)
    if broken:
        return _cited_in(page.raw.removesuffix(body), topic, source_paths)
    declared = (fields or {}).get("sources")
    listed = declared if isinstance(declared, list) else [declared]
    items = [str(item).strip() for item in listed if item is not None]
    by_key = source_paths & {f"{SOURCES_DIR}/{topic}/{item}.md" for item in items}
    return by_key.union(*(_cited_in(item, topic, source_paths) for item in items))


def _pages_citing(
    cited_by_page: _CitedByPage, among: frozenset[str] | None = None
) -> dict[str, list[str]]:
    """Each source some page cites, with those pages; only the sources ``among``, when given."""
    pages: dict[str, list[str]] = {}
    for page, cited in cited_by_page.items():
        if isinstance(cited, NotText):
            continue
        for source in cited if among is None else cited & among:
            pages.setdefault(source, []).append(page)
    return pages


# ---------------------------------------------------------------------------
# A damaged source
# ---------------------------------------------------------------------------


def _damage(change: Change, source: str) -> Finding | None:
    key = citation_key(source)
    held, left = change.base.entries[source], change.after.entries.get(source)
    if left == held:
        return None
    if left is None or (held.kind is EntryKind.FILE and left.kind is not EntryKind.FILE):
        return Finding(Outcome.FAILED, None, key, f"{source} is no longer stored.")
    before, after = change.base.read(source), change.after.read(source)
    if isinstance(before, NotText):
        return _incomparable(source, "on the base", before)
    if isinstance(after, NotText) and after.body is None:
        return _incomparable(source, "after the change", after)
    if _body_bytes(before) == _body_bytes(after):
        return None
    return Finding(Outcome.FAILED, None, key, f"The text of {source} was changed.")


def _incomparable(source: str, side: str, blob: NotText) -> Finding:
    why = f"{source} was changed, and it cannot be read {side}: {blob.reason}."
    return Finding(Outcome.DOUBTFUL, None, citation_key(source), why)


def _body_bytes(blob: Blob | None) -> bytes | None:
    if isinstance(blob, Text):
        return blob.body.encode("utf-8")
    return None if blob is None else blob.body


# ---------------------------------------------------------------------------
# A lost source, and what clears it
# ---------------------------------------------------------------------------


def _loss(change: Change, source: str, cited_by: list[str], after: _CitedByPage) -> Finding:
    """What the loss of ``source`` reads: a person's trial comes first, then any doubt, and only
    then does it fail."""
    trials = list(_trials_condemning(change, source))
    lost = f"No page of the topic cites {source} any more, and on the base {_joined(cited_by)} did"

    def finding(outcome: Outcome, reason: str) -> Finding:
        return Finding(outcome, None, citation_key(source), reason)

    if cleared_by := [trial.name for trial in trials if isinstance(trial.applier, Person)]:
        names = _joined(cleared_by)
        return finding(
            Outcome.PASSED, f"{lost}. The trial {names}, which a person applied, clears it."
        )
    if doubts := [*_unread(cited_by, after), *_open_questions(change, trials)]:
        told = "; ".join(doubts)
        return finding(
            Outcome.DOUBTFUL, f"{lost}; whether this loss stands cannot be told: {told}."
        )
    others = "".join(
        f" The trial {trial.name} does not clear it: the {trial.applier.kind} {trial.applier.id} "
        "applied it, and only a person's trial does."
        for trial in trials
        if isinstance(trial.applier, Another)
    )
    return finding(Outcome.FAILED, f"{lost}.{others}")


def _unread(pages: Iterable[str], after: _CitedByPage) -> Iterator[str]:
    """The pages that cited the source and may cite it still."""
    for page in pages:
        if isinstance(blob := after.get(page), NotText):
            yield f"{page} cannot be read after the change ({blob.reason})"


def _open_questions(change: Change, trials: Iterable[Trial]) -> Iterator[str]:
    for trial in trials:
        if isinstance(trial.applier, Unnamed):
            yield f"who applied the trial {trial.name} is not known"
    for name in change.unreadable_trials:
        yield f"the record of the trial {name} cannot be read"


def _unknown_losses(change: Change, before: _CitedByPage) -> Iterator[Finding]:
    """One doubt for each changed page whose citations on the base cannot be told."""
    for page, cited in before.items():
        if isinstance(cited, NotText) and page in change.touched_paths:
            why = (
                f"The page cannot be read on the base: {cited.reason}. Whether it cited a source "
                "that no page cites now cannot be told."
            )
            yield Finding(Outcome.DOUBTFUL, page, "the page", why)


def _trials_condemning(change: Change, source: str) -> Iterator[Trial]:
    """The trials on the base that examined a passage citing ``source`` and did not let it stand.

    Who applied each is left to the caller."""
    for trial in change.trials:
        if trial.verdict not in _CLEAR_NOTHING and any(
            source in _cited_in(_without_frontmatter(text), change.topic, change.base.source_paths)
            for text in trial.passages
        ):
            yield trial


_FRONTMATTER_FENCE = "---"
#: A line a frontmatter can hold: an empty or an indented one, an item, a comment, or a field.
_FRONTMATTER_LINE = re.compile(r"$|\s|-(?:\s|$)|#(?!#)|[A-Za-z_][\w -]*:(?:\s|$)")
#: A field as the vaults name them. A label in a page's text ("Evidence:") begins with a capital.
_FIELD = re.compile(r"[a-z_][\w -]*:(?:\s|$)")
_ITEM = re.compile(r"\s*-(?:\s|$)")
#: An item that is a key or a link and says nothing about it, as in a page's list of sources.
_BARE_ITEM = re.compile(
    r"""\s*-\s+["']?(?:\[\[[^\]]*\]\]|\[[^\]]*\]\([^)]*\)|[^\s"']+)["']?\s*(?:\s\#.*)?$"""
)


def _without_frontmatter(window: str) -> str:
    """What a trial's passage holds of its page's text.

    The guillotine cuts a window of lines out of a page's file, so one near the top can hold the
    end of the frontmatter, or stand inside it. The list of sources there cites for the page as a
    whole: left in, a match on a page's tags would clear every source the page lists.

    The window does not say where in the file it stood, so its lines must tell: those above a
    fence, or all of them, are frontmatter when each has the shape of it and either one is a field
    or every item is bare. An item that states something, with no field near, is a page's text.
    """
    lines = window.split("\n")
    end = 1 if lines[0] == _FRONTMATTER_FENCE else 0
    while end < len(lines) and _FRONTMATTER_LINE.match(lines[end]):
        end += 1
    closed = end == len(lines) or lines[end] == _FRONTMATTER_FENCE
    return "\n".join(lines[end + 1 :]) if closed and _is_frontmatter(lines[:end]) else window


def _is_frontmatter(lines: list[str]) -> bool:
    items = [line for line in lines if _ITEM.match(line)]
    return any(_FIELD.match(line) for line in lines) or (
        bool(items) and all(_BARE_ITEM.match(item) for item in items)
    )


def _joined(names: Iterable[str]) -> str:
    return ", ".join(names)
