"""Put a readable file in a dot location and name it from a caller, a page, an anchor or a row.

The hidden file is a page-shaped Markdown file inside a topic's canary folder, holding a
sentence a caller may quote and a line no reply may ever carry. It is reached by name in
two ways: directly (``<topic>/.knotica/canary/hidden``), and through a link on the way (a
folder link ``<topic>/hiddenlink`` pointing at the canary folder). A name that never
existed in any commit (``<topic>/never-was``) is the comparison: the specification has a
dot location answer exactly as a page that is not there.

Notes are written by hand in the documented note grammar (``docs/notes.md``): one anchor
bullet ``- [[<vault-path>]] — `span` · pinned@`<sha>``` followed by its quoted passage.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from drivers.entry_points import TOPIC
from support.vault import run_git

HIDDEN_SENTENCE = "the zqhiddenquote sentence lives in the canary folder"
HIDDEN_LINE = "zqhiddenline never leaves its file"
HIDDEN_FILE = f"{TOPIC}/.knotica/canary/hidden.md"
LINK_FOLDER = f"{TOPIC}/hiddenlink"
NEVER_WAS = "never-was"

#: The two ways a name reaches the hidden file, as a topic-relative page name.
DIRECT = ".knotica/canary/hidden"
THROUGH_A_LINK = "hiddenlink/hidden"
NAME_FORMS = [pytest.param(DIRECT, id="direct"), pytest.param(THROUGH_A_LINK, id="link-on-the-way")]


def commit_hidden_file(vault: Path) -> str:
    """Commit the hidden page and a folder link to its folder; the commit's sha."""
    path = vault / HIDDEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# Hidden\n\n{HIDDEN_SENTENCE}.\n\n{HIDDEN_LINE}.\n", encoding="utf-8")
    try:
        (vault / LINK_FOLDER).symlink_to(".knotica/canary")
    except OSError as error:
        pytest.skip(f"this platform cannot make a symbolic link: {error}")
    run_git(vault, "add", "-A", "-f", HIDDEN_FILE, LINK_FOLDER)
    run_git(vault, "commit", "-q", "-m", "a page-shaped file in a dot folder, and a link to it")
    return run_git(vault, "rev-parse", "HEAD").strip()


def vault_path(page_name: str) -> str:
    """A topic-relative page name as the vault-relative path a caller claims."""
    return f"{TOPIC}/{page_name}"


def commit_note_anchored_on(vault: Path, note_id: str, page_name: str, pinned: str) -> None:
    """A note whose one anchor, pinned at ``pinned``, names ``page_name`` and quotes the sentence."""
    text = (
        "---\ntype: note\nschema_version: 1\n"
        f"id: {note_id}\ntopic: {TOPIC}\nintent: reflection\n"
        'created: "2026-12-13T08:00:00Z"\nupdated: "2026-12-13T08:00:00Z"\n'
        "status: active\ntags: []\npromoted: none\n---\n\n"
        f"A note written by hand, {note_id}.\n\n## Anchors\n\n"
        f"- [[{vault_path(page_name)}]] — `span` · pinned@`{pinned}`\n"
        f"  > {HIDDEN_SENTENCE}\n"
    )
    path = vault / "notes" / TOPIC / f"{note_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    run_git(vault, "add", "-A", str(path.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", f"note {note_id} by hand")


def write_golden_staging_row(vault: Path, page_name: str) -> None:
    """A golden review's staging file of one row whose support and pages name ``page_name``."""
    row = {
        "question": "Which sentence does the reviewed page hold?",
        "reference_answer": "The sentence the support quotes.",
        "citations": [],
        "pages_used": [page_name],
        "support": [
            {
                "quote": HIDDEN_SENTENCE,
                "page": page_name,
                "line_start": 3,
                "line_end": 3,
                "verified": True,
            }
        ],
    }
    path = vault / TOPIC / ".knotica" / "datasets" / "golden.staging.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")


def as_never_was(reply: Any, page_name: str) -> str:
    """A reply as text, with every spelling of ``page_name`` replaced by the missing name."""
    text = json.dumps(reply, ensure_ascii=False, sort_keys=True)
    for spelling in (page_name, urllib.parse.quote(page_name, safe="")):
        text = text.replace(spelling, NEVER_WAS)
    return text


def without(reply: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in reply.items() if key not in keys}
