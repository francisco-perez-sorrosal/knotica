"""Source preservation: no stored source is lost from the topic's pages, or damaged.

A source is lost when a page of the topic cited it on the base and none does after the change.
It is damaged when the text it stores differs, or when it is gone. Only a trial a person applied
clears a loss, and nothing clears a damage.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from urllib.parse import unquote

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

__all__ = ["check", "could_clear", "lost_sources"]

#: Each page of the topic with the paths of the sources it cites, or why it cannot be read.
_CitedByPage = Mapping[str, frozenset[str] | NotText]

_CLEAR_NOTHING = (TrialVerdict.KEEP, TrialVerdict.QUALIFY)


def check(change: Change) -> FloorResult:
    """Judge the sources the topic stores, or cites, on the base against what the change leaves."""
    if not _is_judged(change):
        return FloorResult(examined=0)
    stored = change.base.sources(change.topic)
    before, after = _cited_by_page(change, change.base), _cited_by_page(change, change.after)
    pages_citing = _pages_citing(before, change.base.source_paths)
    still_cited = _pages_citing(after)
    findings = [
        *(finding for source in stored if (finding := _damage(change, source))),
        *(
            _loss(change, source, pages_citing[source], after)
            for source in _lost(pages_citing, still_cited)
        ),
    ]
    if change.base.source_paths - still_cited.keys() - pages_citing.keys():
        findings += _unknown_losses(change, before)
    return FloorResult(examined=len({*stored, *pages_citing}), findings=tuple(findings))


def lost_sources(change: Change) -> tuple[str, ...]:
    """The stored sources this change leaves with no page of the topic citing them, sorted.

    The floor's own rule, for the reader: only a trial that could clear one of these is worth
    asking git about."""
    if not _is_judged(change):
        return ()
    before, after = _cited_by_page(change, change.base), _cited_by_page(change, change.after)
    return _lost(_pages_citing(before, change.base.source_paths), _pages_citing(after))


def could_clear(verdict: TrialVerdict, windows: Iterable[str], lost: Iterable[str]) -> bool:
    """Whether a trial with this verdict could clear the loss of a source of ``lost``, going by
    its windows as they were recorded, frontmatter included.

    It never says no to a trial the floor would count: what a window cites can be read only once
    its frontmatter is cut, but every citation holds the source's key, as it is or escaped in a
    link's address."""
    if verdict in _CLEAR_NOTHING:
        return False
    keys = [citation_key(source) for source in lost]
    return any(key in text or key in unquote(text) for text in windows for key in keys)


def _lost(
    pages_citing: Mapping[str, list[str]], still_cited: Mapping[str, list[str]]
) -> tuple[str, ...]:
    return tuple(source for source in sorted(pages_citing) if source not in still_cited)


def _is_judged(change: Change) -> bool:
    """Whether the topic stored a source on the base and the change touches a page or a source."""
    if not change.base.sources(change.topic):
        return False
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

    cleared_by = [
        trial.name
        for trial in trials
        if isinstance(trial.applier, Person) and _cited_by_any(trial.passages, source, change)
    ]
    if cleared_by:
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
        elif isinstance(trial.applier, Person):  # one that cleared the loss ends it before this
            yield (
                f"the page the trial {trial.name} examined did not read as its record says when "
                "the trial was committed"
            )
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
    """The trials on the base that examined a passage citing ``source`` and did not let it stand,
    those whose passage cannot be placed in its page included.

    Who applied each is left to the caller."""
    for trial in change.trials:
        if trial.verdict not in _CLEAR_NOTHING and _cited_by_any(
            (*trial.passages, *trial.unplaced), source, change
        ):
            yield trial


def _cited_by_any(texts: Iterable[str], source: str, change: Change) -> bool:
    source_paths = change.base.source_paths
    return any(source in _cited_in(text, change.topic, source_paths) for text in texts)


def _joined(names: Iterable[str]) -> str:
    return ", ".join(names)
