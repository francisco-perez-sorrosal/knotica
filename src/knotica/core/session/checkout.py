"""The three facts of a topic's checkout that a session's health and its end both decide from."""

from __future__ import annotations

from dataclasses import dataclass

from knotica.core.vault_layout import family_of, topic_of
from knotica.core.vcs import VaultVcs

__all__ = ["CheckoutFacts", "OffDefaultBranch", "checkout_facts"]

_PROBE_FILE = "x"


@dataclass(frozen=True)
class OffDefaultBranch:
    """The checkout is not on the default branch: on ``branch``, or detached (``None``)."""

    branch: str | None


@dataclass(frozen=True)
class CheckoutFacts:
    """What the vault's own checkout shows, at one moment.

    ``off_default`` is ``None`` when the checkout is on the default branch. ``topic_changes``
    are the porcelain paths of the topic's files that are changed, deleted or new and not
    ignored, as git lists them: a wholly untracked folder is the one path of the folder.
    """

    off_default: OffDefaultBranch | None
    merge_in_progress: bool
    unmerged_paths: tuple[str, ...]
    topic_changes: tuple[str, ...]


def checkout_facts(vcs: VaultVcs, topic: str) -> CheckoutFacts:
    """Read the three facts from ``vcs``'s own checkout. Read-only; one ``git status``."""
    return CheckoutFacts(
        off_default=_off_default(vcs),
        merge_in_progress=vcs.is_merge_in_progress(),
        unmerged_paths=tuple(vcs.unmerged_paths()),
        topic_changes=tuple(
            path
            for path in (str(entry["path"]) for entry in vcs.list_dirty_entries())
            if _is_a_file_of(topic, path)
        ),
    )


def _off_default(vcs: VaultVcs) -> OffDefaultBranch | None:
    current = vcs.current_branch()
    if current is None:
        return OffDefaultBranch(None)
    return None if current == vcs.default_branch() else OffDefaultBranch(current)


def _is_a_file_of(topic: str, path: str) -> bool:
    """Whether ``path`` is a page, a source or a record of ``topic``; the note family is not.

    Git lists a wholly untracked folder as one path (``sources/<topic>``), which names no topic
    on its own, so every path is judged by a file placed under it. A folder that is not the
    topic's own (``sources``) names no topic and is not counted.
    """
    probe = f"{path}/{_PROBE_FILE}"
    return family_of(probe) != "note" and topic_of(probe) == topic
