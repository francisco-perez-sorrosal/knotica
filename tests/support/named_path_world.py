"""The throwaway vault that the named-path tests read, and the names they ask it for.

The world holds an ordinary page, a figure, a page-shaped file in a topic's canary
folder, a link to that folder, a link to an ordinary folder, a link that loops, a link
that leaves the vault from an ordinary folder and one from the canary folder, all
committed once. The seam's own tests and the readers' probe both build it, each through
a three-line fixture, so that the two files cannot disagree about what the world holds.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "topic"
PAGE_TEXT = "An ordinary page.\n"
HIDDEN_TEXT = "A sentence that only the canary folder may hold.\n"
HIDDEN = f"{TOPIC}/.knotica/canary/hidden.md"
ORDINARY = f"{TOPIC}/page.md"
NEVER_WAS = f"{TOPIC}/never-was.md"

#: Every spelling of the hidden file the store resolves: as written, through a folder
#: link, with a single dot, and folded out of an ordinary folder.
HIDDEN_NAMES = (
    pytest.param(HIDDEN, id="direct"),
    pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="folder-link"),
    pytest.param(f"{TOPIC}/./.knotica/canary/hidden.md", id="single-dot"),
    pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="double-dot"),
)
#: Every spelling of an ordinary page the store resolves to a location with no dot segment.
ORDINARY_NAMES = (
    pytest.param(ORDINARY, id="direct"),
    pytest.param(f"{TOPIC}/./page.md", id="single-dot"),
    pytest.param(f"{TOPIC}/pages/../page.md", id="double-dot"),
    pytest.param(f"{TOPIC}/ordinarylink/inner.md", id="folder-link"),
    pytest.param("./topic/page.md", id="leading-single-dot"),
)


@dataclass(frozen=True)
class World:
    store: LocalFSStore
    vcs: VaultVcs
    commit: str
    root: Path


def build_world(tmp_path: Path) -> World:
    """Build the world in a ``vault`` folder under ``tmp_path`` and commit it once."""
    root = tmp_path / "vault"
    (root / TOPIC / ".knotica" / "canary").mkdir(parents=True)
    (root / TOPIC / "pages").mkdir()
    (root / HIDDEN).write_text(HIDDEN_TEXT, encoding="utf-8")
    (root / ORDINARY).write_text(PAGE_TEXT, encoding="utf-8")
    (root / TOPIC / "pages" / "inner.md").write_text(PAGE_TEXT, encoding="utf-8")
    (root / TOPIC / "figure.png").write_bytes(b"\x89PNG")
    (root / TOPIC / "hiddenlink").symlink_to(".knotica/canary")
    (root / TOPIC / "ordinarylink").symlink_to("pages")
    (root / TOPIC / "loop").symlink_to("loop")
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / TOPIC / ".knotica" / "canary" / "out").symlink_to(outside)
    (root / TOPIC / ".knotica" / "alias").symlink_to("canary")
    (root / TOPIC / ".other").mkdir()
    (root / TOPIC / ".other" / "alias").symlink_to("../.knotica/canary")
    (root / TOPIC / ".knotica" / "elsewhere").symlink_to(outside)
    (root / TOPIC / "outlink").symlink_to(outside)
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "the world")
    return World(LocalFSStore(root), VaultVcs(root), git_head_sha(root), root)
