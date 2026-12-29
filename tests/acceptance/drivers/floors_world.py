"""Build the sound vault the floors are judged on, and the edits a change is planted with.

Everything here is bound at the base: files written in the vault's documented layout and
commits made by hand with git, as a person outside knotica makes them. Nothing calls a floor.

``sound_vault`` replaces the template's demo pages with a topic of four pages and three stored
sources that ``lint_check`` finds nothing in. No page or source here leaves a blank line after
its frontmatter, so "the text that follows the frontmatter" is one string whoever measures it.
Every commit carries a fixed date in the past, so nothing the replay prints of the history is
the day the suite runs.

An ``Edit`` changes a working tree and commits nothing. The same edit is planted either way:
``plant`` commits it on the default branch, and ``drivers.floors_gate`` commits it on a claim's
copy and publishes it.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from drivers.session_world import SECOND, TOPIC
from drivers.vault_states import _git_dated, commit_all, redate_head
from support.vault import run_git

#: An edit of a working tree: it writes, changes or removes files under the given root.
Edit = Callable[[Path], None]

SLOW, SHARED, PRUNING, PLAIN = "slow-writing", "shared-stores", "pruning", "plain-notes"
RIVERA, OKAFOR, LIND = "rivera2021tides", "okafor2019ledger", "lind2018silence"

#: The day of the sound vault's own commits, and the day a change is planted by default.
BUILT_AT, PLANTED_AT = "2026-11-01T10:00:00+00:00", "2026-11-20T10:00:00+00:00"

#: ``PRUNING`` alone cites ``OKAFOR``; ``SLOW`` and ``SHARED`` cite ``RIVERA``; no page cites
#: ``LIND``, which is stored all the same.
SOURCE_TEXTS = {
    RIVERA: (
        "# Tides of a small memory\n\n"
        "The agent kept 42 notes in its store after the first week of the trial.\n\n"
        "Every note was read again before the agent wrote another one beside it.\n\n"
        "The reviewers' summary says small stores win - and they are faster to read.\n\n"
        "A long store is expen-\nsive to search when nobody prunes the entries.\n\n"
        "The *quiet* store was read by nobody for a whole month.\n\n"
        "The \ufb01nal count was taken twice by the same reader.\n\n"
        "Zoe\u0308 counted the entries again on the last evening.\n\n"
        "The error fell to 10\u00b2 units once the pruning pass was switched on.\n\n"
        "A second trial repeated the first with fresh agents and found the same drift, "
        + "which the authors trace to entries that were copied from one page to the next "
        * 5
        + "until the last week.\n\n"
        "In the end the smaller store answered more questions than the larger one did.\n"
    ),
    OKAFOR: (
        "# The ledger study\n\n"
        "A ledger that drops its oldest rows keeps its balance and loses its history.\n\n"
        "Auditors asked for the dropped rows in nine reviews out of ten.\n"
    ),
    LIND: (
        "# On silence\n\n"
        "A memory that never answers is indistinguishable from an empty one.\n\n"
        "Silence was reported by the third group of readers only.\n"
    ),
}


def source_path(key: str, topic: str = TOPIC) -> str:
    return f"sources/{topic}/{key}.md"


def page_path(page: str, topic: str = TOPIC) -> str:
    return f"{topic}/{page}.md"


def link(key: str, shown: str | None = None, topic: str = TOPIC) -> str:
    """A link to a stored source, showing ``shown`` when given."""
    target = f"sources/{topic}/{key}"
    return f"[[{target}|{shown}]]" if shown is not None else f"[[{target}]]"


def stored_source(key: str, body: str, topic: str = TOPIC, title: str = "") -> str:
    """A stored source's file: its provenance frontmatter, then ``body`` at once."""
    return (
        "---\n"
        "schema_version: 1\n"
        "type: source\n"
        f"topic: {topic}\n"
        f"title: {title or key}\n"
        f"citation_key: {key}\n"
        'retrieved: "2026-11-01T09:00:00Z"\n'
        f"origin_url: https://example.org/{key}\n"
        f"sha256: {hashlib.sha256(body.encode('utf-8')).hexdigest()}\n"
        "source_type: markdown\n"
        "ingested_by: acceptance\n"
        "---\n" + body
    )


def page_text(
    page: str,
    *,
    sources: Sequence[str],
    summary: str,
    claims: Sequence[str] = (),
    notes: str = "Nothing more is noted here.",
    topic: str = TOPIC,
) -> str:
    """A page's file: frontmatter the vault's constitution asks for, then its text at once."""
    title = page.replace("-", " ").capitalize()
    listed = "".join(f"- {claim}\n" for claim in claims)
    return (
        "---\n"
        "type: concept\n"
        f"title: {title}\n"
        f"description: About {page.replace('-', ' ')}.\n"
        'timestamp: "2026-11-01T09:00:00Z"\n'
        f"topic: {topic}\n"
        'created: "2026-11-01T09:00:00Z"\n'
        'updated: "2026-11-01T09:00:00Z"\n'
        "confidence: medium\n"
        f"sources: [{', '.join(sources)}]\n"
        "status: active\n"
        "tags: [acceptance]\n"
        "---\n"
        f"# {title}\n\n## Summary\n\n{summary}\n\n"
        + (f"## Key claims\n\n{listed}\n" if claims else "")
        + f"## Notes\n\n{notes}\n"
    )


def body_of(text: str) -> str:
    """The text of a page or a stored source: what follows its frontmatter."""
    return text.split("\n---\n", 1)[1]


def body_bytes(vault: Path, relative: str) -> int:
    return len(body_of((vault / relative).read_text(encoding="utf-8")).encode("utf-8"))


SLOW_CLAIM = f"A store that grows without a pause fills with copies ({RIVERA})."
SHARED_CLAIM = f"Agents that share one store read more than they write ({RIVERA})."
PRUNING_CLAIM = f"Dropping old rows always keeps the balance ({OKAFOR})."


def _pages() -> dict[str, str]:
    others = f"See [[{SHARED}]], [[{PRUNING}]] and [[{PLAIN}]]."
    back = f"See [[{SLOW}]]."
    return {
        page_path(SLOW): page_text(
            SLOW,
            sources=[RIVERA],
            summary="Slow writing is a habit of small agents.",
            claims=[SLOW_CLAIM],
            notes=others,
        ),
        page_path(SHARED): page_text(
            SHARED,
            sources=[RIVERA],
            summary="Several agents can hold one store together.",
            claims=[SHARED_CLAIM],
            notes=back,
        ),
        page_path(PRUNING): page_text(
            PRUNING,
            sources=[OKAFOR],
            summary="Pruning takes rows away from a store.",
            claims=[PRUNING_CLAIM],
            notes=back,
        ),
        page_path(PLAIN): page_text(
            PLAIN,
            sources=[],
            summary="Remarks always rest on no source at all.",
            notes=back,
        ),
    }


def sound_vault(vault: Path) -> Path:
    """Give the template vault the sound topic described above. Its history is one commit, the
    first, which no replay judges."""
    run_git(vault, "rm", "-q", "-r", "--", f"sources/{TOPIC}")
    for demo in ("agent-memory", "workflow-induction", "agent-workflow-memory"):
        (vault / page_path(demo)).unlink()
    for relative, text in _pages().items():
        writes(relative, text)(vault)
    for key, body in SOURCE_TEXTS.items():
        writes(source_path(key), stored_source(key, body))(vault)
    listed = "".join(f"- [[{TOPIC}/{page}]]\n" for page in (SLOW, SHARED, PRUNING, PLAIN))
    writes("index.md", f"# Index\n\n## {TOPIC}\n\n{listed}")(vault)
    writes("log.md", "# Directory Update Log\n")(vault)
    run_git(vault, "add", "-A")
    _git_dated(vault, BUILT_AT, "commit", "--amend", "-q", "-m", "a sound vault")
    redate_head(vault, BUILT_AT)
    return vault


def second_topic(vault: Path, *, sources: Sequence[str] = (LIND,)) -> Path:
    """A second topic of one page, storing ``sources`` (none when empty), in one commit."""
    for key in sources:
        writes(source_path(key, SECOND), stored_source(key, SOURCE_TEXTS[key], SECOND))(vault)
    writes(
        page_path("only-page", SECOND),
        page_text(
            "only-page", sources=sources, summary="The only page of its topic.", topic=SECOND
        ),
    )(vault)
    commit(vault, "a second topic", at=BUILT_AT)
    return vault


# ---------------------------------------------------------------------------
# Edits of a working tree
# ---------------------------------------------------------------------------


def writes(relative: str, content: str | bytes) -> Edit:
    def edit(root: Path) -> None:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    return edit


def deletes(relative: str) -> Edit:
    return lambda root: (root / relative).unlink()


def replaces(relative: str, old: str, new: str) -> Edit:
    """The one occurrence of ``old`` in a file, replaced; anything but one is a broken test."""

    def edit(root: Path) -> None:
        text = (root / relative).read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{relative} holds {old!r} {text.count(old)} times, not once"
        (root / relative).write_text(text.replace(old, new), encoding="utf-8")

    return edit


def together(*edits: Edit) -> Edit:
    def edit(root: Path) -> None:
        for one in edits:
            one(root)

    return edit


def adds_claim(text: str, page: str = SLOW, topic: str = TOPIC) -> Edit:
    """A new bullet, first in the page's "Key claims" section."""
    return replaces(page_path(page, topic), "## Key claims\n\n", f"## Key claims\n\n- {text}\n")


def adds_passage(text: str, page: str = SLOW, topic: str = TOPIC) -> Edit:
    """A new paragraph (or block) of the page, outside its "Key claims" section."""
    return replaces(page_path(page, topic), "## Notes\n\n", f"## Notes\n\n{text}\n\n")


def adds_prose(page: str = SLOW, topic: str = TOPIC) -> Edit:
    """One sentence of plain prose: no claim, no quotation, no citation, no link."""
    return adds_passage("One more plain remark stands here.", page, topic)


def quotes(words: str, key: str = RIVERA, page: str = SLOW) -> Edit:
    """A passage that offers ``words``, marks included, as the words of the stored ``key``."""
    return adds_passage(f"The study puts it so: {words} ({key}).", page)


def alters_source(key: str, topic: str = TOPIC) -> Edit:
    """One character of a stored source's body changed, its frontmatter left as it is."""
    first = body_of(stored_source(key, SOURCE_TEXTS[key], topic)).splitlines()[0]
    return replaces(source_path(key, topic), f"---\n{first}\n", f"---\n{first[:-1]}X\n")


#: What takes the last citation of ``OKAFOR`` out of the topic: ``PRUNING``'s claim and its
#: frontmatter's list. The page keeps nearly all of its text.
DROPS_THE_LAST_CITATION: Edit = together(
    replaces(page_path(PRUNING), f"sources: [{OKAFOR}]", f"sources: [{RIVERA}]"),
    replaces(
        page_path(PRUNING), f"- {PRUNING_CLAIM}", f"- Pruned stores stay small in time ({RIVERA})."
    ),
)


# ---------------------------------------------------------------------------
# Commits
# ---------------------------------------------------------------------------


def commit(
    vault: Path,
    subject: str,
    *,
    at: str = PLANTED_AT,
    trailers: Sequence[tuple[str, str]] = (),
) -> str:
    """Commit the whole working tree, dated ``at``; the new commit."""
    run_git(vault, "add", "-A")
    message = subject + ("\n\n" + "\n".join(f"{k}: {v}" for k, v in trailers) if trailers else "")
    _git_dated(vault, at, "commit", "-q", "--allow-empty", "-m", message)
    return head(vault)


def plant(
    vault: Path,
    edit: Edit,
    subject: str = "a planted change",
    *,
    at: str = PLANTED_AT,
    trailers: Sequence[tuple[str, str]] = (),
) -> str:
    """``edit`` as one commit on the checked-out branch; the new commit."""
    edit(vault)
    return commit(vault, subject, at=at, trailers=trailers)


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def merged_side_branch(vault: Path, edits: Sequence[Edit], *, at: str = PLANTED_AT) -> list[str]:
    """``edits``, one commit each on a side branch, brought in by one merge commit.

    The merge's commit first, then the side branch's commits, oldest first."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-b", "side")
    side = [plant(vault, edit, f"side {n}", at=at) for n, edit in enumerate(edits, start=1)]
    run_git(vault, "checkout", "-q", default)
    _git_dated(vault, at, "merge", "--no-ff", "-q", "-m", "merge the side branch", "side")
    return [head(vault), *side]


def lose_the_text_of(vault: Path, sha: str, relative: str) -> None:
    """Remove from git's store the blob that ``sha`` holds at ``relative``: that commit, and
    the one after it, can no longer be compared. Later commits must hold other bytes there."""
    blob = run_git(vault, "rev-parse", f"{sha}:{relative}").strip()
    loose = vault / ".git" / "objects" / blob[:2] / blob[2:]
    assert loose.is_file(), f"expected the blob {blob} as a loose object"
    loose.unlink()
    gone = subprocess.run(
        ["git", "-C", str(vault), "cat-file", "-e", blob], capture_output=True, check=False
    )
    assert gone.returncode != 0, "the commit was meant to be unreadable"


def large_topic(vault: Path, pages: int, sources: int, *, source_bytes: int = 0) -> None:
    """``pages`` more pages, each with a claim, and ``sources`` more stored sources, each of
    ``source_bytes`` at least."""
    for n in range(sources):
        key = f"bulk{2000 + n}x"
        body = f"# Bulk {n}\n\nRow {n} of the bulk store says that nothing else happened.\n"
        line = f"\nLine of row {n} that repeats what the row says about its own store.\n"
        body += line * (source_bytes // len(line) + 1 if source_bytes else 0)
        writes(source_path(key), stored_source(key, body))(vault)
    for n in range(pages):
        key = f"bulk{2000 + n % sources}x"
        text = page_text(
            f"bulk-{n:04d}",
            sources=[key],
            summary=f"Page {n} of a large topic.",
            claims=[f"Row {n} is one row of many ({key})."],
        )
        writes(page_path(f"bulk-{n:04d}"), text)(vault)
    commit_all(vault, "a large topic")


# ---------------------------------------------------------------------------
# What lint finds, read through the existing unit: the premise of a structure scenario
# ---------------------------------------------------------------------------


def lint_pages(topic: str = TOPIC) -> list[str]:
    """The file of each finding ``lint_check`` answers for ``topic`` as the vault stands."""
    from drivers.entry_points import McpClient

    result = McpClient().call("tend", {"action": "lint_check", "topic": topic})
    assert not result.is_error, result.payload
    return [finding["path"] for finding in result.payload["violations"]]
