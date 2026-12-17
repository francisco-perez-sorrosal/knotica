"""The exact names a topic's stored sources hold at a commit, read from the commit's own tree.

A citation key is valid when it is, character for character, the name of a stored source.
The listing is therefore one read of the tree under ``sources/<topic>/`` at the commit, kept as
the tree holds it: letter case and Unicode form included, never asked of the file system (which
folds case on macOS) and never of the working tree (which may hold what the commit does not).
"""

from __future__ import annotations

from knotica.core.vcs import GitError, VaultVcs

SOURCE_SUFFIX = ".md"
_FOLDER_SEPARATOR = "/"


def sources_folder(topic: str) -> str:
    return f"sources/{topic}"


def stored_names_at(vcs: VaultVcs, commit: str, topic: str) -> frozenset[str]:
    """The names, without ``.md``, of the files directly under the topic's sources at ``commit``.

    A topic with no sources folder at the commit holds no names. A commit git cannot read
    raises ``GitError``: an unreadable commit is not an empty topic.
    """
    folder = sources_folder(topic)
    try:
        entries = vcs.entry_names_under(commit, folder)
    except GitError:
        if vcs.commit_present(commit) and not vcs.file_exists_at(commit, folder):
            return frozenset()
        raise
    # The listing names a folder and everything below it, so a folder is a name something sits
    # under: one called ``x.md`` holds no stored source.
    folders = {
        entry.partition(_FOLDER_SEPARATOR)[0] for entry in entries if _FOLDER_SEPARATOR in entry
    }
    return frozenset(
        entry.removesuffix(SOURCE_SUFFIX)
        for entry in entries
        if entry.endswith(SOURCE_SUFFIX)
        and entry != SOURCE_SUFFIX
        and _FOLDER_SEPARATOR not in entry
        and entry not in folders
    )
