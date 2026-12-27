"""Structure: a change brings the topic no lint finding it did not have.

The base and the change are linted by the rules of ``lint_check``, read through a store over
each snapshot. A finding fails the floor when the change holds it more often than the base, so
a fault that was there refuses nobody, and one that was fixed pays for no new one.

Where a file cannot be read, lint may miss a link that stands in it, or call missing what stands
behind it. A finding that could come from that is a doubt, never a failure and never passed
over, on whichever side the file stands.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath

from knotica.core.errors import KnoticaError
from knotica.core.floors.change import (
    Change,
    Entry,
    EntryKind,
    NotText,
    Snapshot,
    Text,
    may_be_read,
)
from knotica.core.floors.verdict import Finding, FloorResult, Outcome
from knotica.core.lint import LintCheck, Violation, lint_vault, topic_of_violation
from knotica.core.vault_layout import is_dot_location
from knotica.store.tree import Opaque, TreeStore

__all__ = ["check"]

#: A change needs two trees, and the next one on a line usually starts from the last.
_TREES_KEPT = 4

#: Findings that say no link was found: one may stand in a file that cannot be read.
_NO_LINK_FOUND = frozenset({LintCheck.PAGE_ORPHANED, LintCheck.INDEX_MISSING_ENTRY})
#: Findings that say a named file is missing: it may stand behind a link that is not followed.
_NO_FILE_FOUND = frozenset({LintCheck.LINK_UNRESOLVED, LintCheck.CITATION_UNRESOLVED})

#: Where the parser of frontmatter says its line, always ahead of any text it quotes.
_LINE_NUMBER = re.compile(r"\bline \d+")

_OPAQUE = {EntryKind.LINK: Opaque.LINK, EntryKind.SUBMODULE: Opaque.REPOSITORY}

_Tree = tuple[tuple[str, str | Opaque], ...]


@dataclass(frozen=True)
class _Fault:
    """What makes two findings the same one. The line is no part of it."""

    check: LintCheck
    page: str
    message: str


_Held = Mapping[_Fault, tuple[Violation, ...]]


@dataclass(frozen=True)
class _Unlinted:
    """A tree lint cannot read, and why."""

    reason: str


def check(change: Change) -> FloorResult:
    """Compare the topic's lint findings on the base with those after the change."""
    touched = frozenset(change.touched_paths)
    if not touched:
        return FloorResult(examined=0)
    examined = sum(topic_of_violation(path) == change.topic for path in touched)
    before = _held(change.topic, _tree(change.base))
    after = _held(change.topic, _tree(change.after))
    if isinstance(before, _Unlinted) or isinstance(after, _Unlinted):
        sides = (("the base", before), ("the change", after))
        return FloorResult(examined, tuple(_unlinted(sides)))
    unread = _unread(change.after)
    findings = (
        *_unread_in_the_topic(change.topic, unread, touched),
        *_brought(before, after, base_unread=_unread(change.base), unread=unread, touched=touched),
    )
    return FloorResult(examined, findings)


def _unlinted(sides: tuple[tuple[str, _Held | _Unlinted], ...]) -> Iterator[Finding]:
    for side, held in sides:
        if isinstance(held, _Unlinted):
            reason = f"lint cannot read {side}: {held.reason}"
            yield Finding(Outcome.DOUBTFUL, None, side, reason)


def _unread_in_the_topic(
    topic: str, unread: Mapping[str, str], touched: Collection[str]
) -> Iterator[Finding]:
    """A doubt for each page lint could not read, and for each link the change puts in the
    topic's folder: one may lead to pages."""
    for path, reason in unread.items():
        if path.startswith(f"{topic}/") and (may_be_read(path) or path in touched):
            yield Finding(Outcome.DOUBTFUL, path, path, f"lint cannot read this file: {reason}")


def _brought(
    before: _Held,
    after: _Held,
    *,
    base_unread: Mapping[str, str],
    unread: Mapping[str, str],
    touched: Collection[str],
) -> Iterator[Finding]:
    """The findings the change holds more often than the base, or may."""
    base_unread_and_touched = [path for path in base_unread if path in touched]
    for fault, found in after.items():
        now, then = len(found), len(before.get(fault, ()))
        side = "on the base"
        if now > then:
            blind = _on_the_way_to(fault.page, base_unread)
            if blind is None:
                side, blind = "after the change", _may_come_from(fault, unread)
        else:
            blind = _may_come_from(fault, base_unread_and_touched)
            if blind is None:
                continue
        if blind is None:
            outcome = Outcome.FAILED
            reason = (
                f"The change brings this lint finding ({fault.check.value}): "
                f"held {_times(now)} after it, {_times(then)} before."
            )
        else:
            outcome = Outcome.DOUBTFUL
            reason = (
                f"{blind} cannot be read {side}, so whether this lint finding "
                f"({fault.check.value}) is new cannot be told"
            )
        yield Finding(outcome, fault.page, found[0].message, reason)


def _on_the_way_to(page: str, unread: Collection[str]) -> str | None:
    """The one of the files that cannot be read which is ``page``, or a folder it stands in."""
    return next((path for path in unread if f"{page}/".startswith(f"{path}/")), None)


def _may_come_from(fault: _Fault, unread: Collection[str]) -> str | None:
    """The first of the files that cannot be read which may be all there is to ``fault``."""
    if fault.check in _NO_LINK_FOUND:
        return min(unread, default=None)
    if fault.check in _NO_FILE_FOUND:
        behind = (
            path
            for path in unread
            if f"exists at '{path}/" in fault.message or f"exists at {path}/" in fault.message
        )
        return min(behind, default=None)
    return None


def _times(count: int) -> str:
    return {0: "never", 1: "once"}.get(count, f"{count} times")


# ---------------------------------------------------------------------------
# One side, linted
# ---------------------------------------------------------------------------


def _tree(snapshot: Snapshot) -> _Tree:
    """All that lint may see of a snapshot. What stands below a dot name is left out: lint reads
    none of it, and bookkeeping that moves there leaves the tree the same."""
    return tuple(
        (path, _text(snapshot, path, entry))
        for path, entry in snapshot.entries.items()
        if _is_visible(path)
    )


def _text(snapshot: Snapshot, path: str, entry: Entry) -> str | Opaque:
    if entry.kind is not EntryKind.FILE:
        return _OPAQUE[entry.kind]
    blob = snapshot.read(path) if may_be_read(path) else None
    return blob.raw if isinstance(blob, Text) else Opaque.FILE


def _unread(snapshot: Snapshot) -> dict[str, str]:
    """Why, for each visible path whose pages cannot be read: a Markdown file with no text to
    give, or an entry that is not followed."""
    unread: dict[str, str] = {}
    for path, entry in snapshot.entries.items():
        if may_be_read(path):
            blob = snapshot.read(path)
            if isinstance(blob, NotText):
                unread[path] = blob.reason
        elif entry.kind is not EntryKind.FILE and _is_visible(path):
            unread[path] = f"{_OPAQUE[entry.kind].value} is not followed"
    return unread


@lru_cache(maxsize=65536)  # asked again for every path of every commit of a history
def _is_visible(path: str) -> bool:
    return not is_dot_location(PurePosixPath(path))


@lru_cache(maxsize=_TREES_KEPT)
def _held(topic: str, tree: _Tree) -> _Held | _Unlinted:
    """The findings the topic's own lint count holds in ``tree``: none where it has no topic.

    Kept by the tree's texts and not by their ids in git, so no answer is another vault's.
    """
    store = TreeStore(dict(tree))
    if not store.exists(topic):
        return {}
    try:
        violations = lint_vault(store, topic)
    except (KnoticaError, OSError, ValueError) as error:
        return _Unlinted(str(error))
    held: dict[_Fault, tuple[Violation, ...]] = {}
    for violation in violations:
        if topic_of_violation(violation.path) == topic:
            fault = _fault(violation)
            held[fault] = (*held.get(fault, ()), violation)
    return held


def _fault(violation: Violation) -> _Fault:
    message = violation.message
    if violation.check is LintCheck.FRONTMATTER_MALFORMED:
        message = _LINE_NUMBER.sub("a line", message, count=1)
    return _Fault(violation.check, violation.path, message)
