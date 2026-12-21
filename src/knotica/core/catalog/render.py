"""The catalog's pages, byte for byte: what a build writes for a listing, and nothing else.

``render`` is the one producer of the catalog's files and ``generated_paths`` the one function
that names the set a build writes and deletes by. The scored folder holds only scored pages (an
entry's ``coverage_text``, nothing added), so the search's corpus statistics are those texts
alone; everything else a reader needs is on the page of what is not scored, under ``about/``.
Nothing here reads a clock: the same listing renders the same bytes.
"""

from __future__ import annotations

from knotica.core.catalog.listing import (
    Chartered,
    ListedTopic,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    coverage_text,
)
from knotica.core.catalog.stamp import STAMP_PATH, render_stamp, stamp_of
from knotica.core.lock import LOCK_RELATIVE_PATH
from knotica.core.vault_layout import FORMAT_RECORD_PATH

CONSTITUTION_PATH = "SCHEMA.md"
GITIGNORE_PATH = ".gitignore"
LOG_PATH = "log.md"
#: The two tracked files a build neither writes nor deletes: the transaction appends the log's
#: entry and raises the format record, and a build that deleted either would never settle.
EXEMPT_PATHS = (LOG_PATH, FORMAT_RECORD_PATH)

#: The only folder the search scans for the check: nothing but scored pages lives under it.
SCORED_FOLDER = "vaults"
#: What is not scored: everything a reader needs that no question should match.
ABOUT_FOLDER = "about"

#: The one folder a transaction makes in the catalog that git must not see, named by the
#: lock's own module: the lock's folder is that module's to move.
GITIGNORE = f"{LOCK_RELATIVE_PATH.parent.as_posix()}/\n"
CONSTITUTION = f"""# Catalog

This vault is generated. A knotica catalog build lists the knowledge vaults configured on this
machine here and writes nothing else; a change made by hand is replaced by the next build.

- `{SCORED_FOLDER}/<folder>/vault.md` and `{SCORED_FOLDER}/<folder>/topics/<folder>.md`: what a
  vault and each of its topics cover, and nothing else (the pages a question is scored against).
- `{ABOUT_FOLDER}/<folder>.md`: everything else the catalog says of a vault (its kind, repository,
  newest commit, charter, what it leaves out), never scored.
- `{STAMP_PATH}`: which commit of each vault was listed, or why it could not be read.
"""

_CHARTER_WORDS = {"absent": "no charter", "unreadable": "its charter cannot be read"}


def render(listing: Listing) -> dict[str, str]:
    """Every file a build writes for ``listing``, by path, in path order."""
    files = {
        CONSTITUTION_PATH: CONSTITUTION,
        GITIGNORE_PATH: GITIGNORE,
        STAMP_PATH: render_stamp(stamp_of(listing)),
    }
    for vault in listing.vaults:
        files.update(_pages_of(vault))
    return dict(sorted(files.items()))


def generated_paths(listing: Listing) -> frozenset[str]:
    """The set a build writes and the only tracked files it keeps; the exempt two are apart."""
    return frozenset(render(listing))


def _pages_of(vault: ListedVault) -> dict[str, str]:
    pages = {
        f"{SCORED_FOLDER}/{vault.folder}/vault.md": coverage_text(vault),
        f"{ABOUT_FOLDER}/{vault.folder}.md": _about(vault),
    }
    if isinstance(vault, ReadVault):
        for topic in vault.topics:
            pages[f"{SCORED_FOLDER}/{vault.folder}/topics/{topic.folder}.md"] = coverage_text(topic)
    return pages


def _about(vault: ListedVault) -> str:
    if isinstance(vault, UnreadableVault):
        return f"# {vault.name}\n\n{vault.name} cannot be read: {vault.reason.value}\n"
    charter = vault.charter
    lines = [f"# {vault.name}", ""]
    if isinstance(charter, Chartered):
        lines.append(f"Kind: {charter.kind}")
    lines += [
        f"Repository: {vault.repository or 'no remote'}",
        f"Newest commit: {vault.commit}",
        f"Charter: {_charter_state(charter)}",
    ]
    if isinstance(charter, Chartered):
        lines += _leaves_out(charter.leaves_out, before=[""])
    if vault.topics:
        lines += ["", "## Topics"]
        for topic in vault.topics:
            lines += ["", *_topic_about(topic)]
    return "\n".join(lines) + "\n"


def _charter_state(charter: Chartered | Uncharted) -> str:
    match charter:
        case Chartered():
            return "set"
        case Uncharted(reason=reason):
            return _CHARTER_WORDS[reason]


def _leaves_out(items: tuple[str, ...], before: list[str] | None = None) -> list[str]:
    if not items:
        return []
    return [*(before or []), "Leaves out:", *(f"- {item}" for item in items)]


def _topic_about(topic: ListedTopic) -> list[str]:
    return [
        f"### {topic.name}",
        f"Description: {_description_sources(topic)}",
        *_leaves_out(topic.leaves_out),
    ]


def _description_sources(topic: ListedTopic) -> str:
    sources = [
        words
        for present, words in (
            (topic.charter_coverage is not None, "its charter"),
            (topic.index_line is not None, "the index line"),
            (bool(topic.page_entries), "its page entries"),
        )
        if present
    ]
    return ", ".join(sources) or "no description"
