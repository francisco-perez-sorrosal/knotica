"""A path that something else names is read through one seam, and never in a dot location.

``knotica.core.named_paths`` holds the rule: a path a caller, a page's link, a note's
anchor or a review row names answers exactly as a path that is not there when its
location -- links followed, ``.`` dropped, ``..`` folded -- has a segment beginning with
a dot. At a commit the same fold is lexical, because git follows no link in a tree.

The world is a throwaway vault holding an ordinary page, a figure, a page-shaped file in
a topic's canary folder, a link to that folder, a link to an ordinary folder, a link
that loops and a link inside the canary folder that leaves the vault, all committed once.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from knotica.core.named_paths import is_canary_location, named_exists, read_named, read_named_at
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore, PathOutsideVaultError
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


@pytest.fixture
def world(tmp_path: Path) -> World:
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
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "the world")
    return World(LocalFSStore(root), VaultVcs(root), git_head_sha(root))


# ---------------------------------------------------------------------------
# The head: named_exists and read_named
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", HIDDEN_NAMES)
def test_a_file_in_a_dot_location_does_not_exist_and_reads_as_absent(
    world: World, name: str
) -> None:
    assert world.store.exists(name), "the world must hold the file the seam refuses"

    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None


@pytest.mark.parametrize("name", ORDINARY_NAMES)
def test_an_ordinary_page_exists_and_reads_under_every_spelling_the_store_resolves(
    world: World, name: str
) -> None:
    assert named_exists(world.store, name) is True
    assert read_named(world.store, name) == PAGE_TEXT


def test_a_figure_exists_and_a_missing_name_does_not(world: World) -> None:
    assert named_exists(world.store, f"{TOPIC}/./figure.png") is True
    assert named_exists(world.store, NEVER_WAS) is False
    assert read_named(world.store, NEVER_WAS) is None


def test_a_folder_exists_but_reading_it_raises_what_reading_it_raises_today(
    world: World,
) -> None:
    assert named_exists(world.store, TOPIC) is True
    with pytest.raises(IsADirectoryError):
        read_named(world.store, TOPIC)


def test_a_link_that_loops_is_absent_and_never_raises(world: World) -> None:
    name = f"{TOPIC}/loop"

    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None


@pytest.mark.parametrize("name", ["../outside.md", "/etc/hosts"])
def test_a_path_that_leaves_the_vault_raises_as_the_store_does(world: World, name: str) -> None:
    with pytest.raises(PathOutsideVaultError):
        named_exists(world.store, name)
    with pytest.raises(PathOutsideVaultError):
        read_named(world.store, name)


def test_the_vault_root_is_not_a_dot_location(world: World) -> None:
    assert named_exists(world.store, "") is True


# ---------------------------------------------------------------------------
# At a commit: read_named_at
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(HIDDEN, id="direct"),
        pytest.param(f"./{HIDDEN}", id="leading-single-dot"),
        pytest.param(f"{TOPIC}/./.knotica/canary/hidden.md", id="single-dot"),
        pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="double-dot"),
        pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="folder-link"),
    ],
)
def test_a_file_in_a_dot_location_reads_as_absent_at_a_commit_that_holds_it(
    world: World, name: str
) -> None:
    assert world.vcs.read_file_at(world.commit, HIDDEN) == HIDDEN_TEXT, "git holds the file"

    assert read_named_at(world.vcs, world.commit, name) is None


def test_an_ordinary_page_reads_at_a_commit_as_git_reads_it(world: World) -> None:
    assert read_named_at(world.vcs, world.commit, ORDINARY) == PAGE_TEXT
    assert read_named_at(world.vcs, world.commit, NEVER_WAS) is None


@pytest.mark.parametrize("name", ["../outside.md", f"{TOPIC}/../../outside.md", "/page.md"])
def test_a_path_that_leaves_the_root_reads_as_absent_at_a_commit(world: World, name: str) -> None:
    assert read_named_at(world.vcs, world.commit, name) is None


#: Names that git reads as a revision range, not as a path in a tree, and that fold to a
#: location with no dot segment: the files in dot folders are the text such a read returned.
RANGE_SHAPED_NAMES = (
    pytest.param(f"{TOPIC}/..", id="folder-then-parent"),
    pytest.param(f"{TOPIC}/pages/..", id="nested-folder-then-parent"),
    pytest.param(f"{ORDINARY}..", id="file-then-two-dots"),
    pytest.param(f"{ORDINARY}..HEAD", id="file-to-head"),
    pytest.param(f"{ORDINARY}..main", id="file-to-branch"),
    pytest.param(f"{TOPIC}..HEAD", id="folder-to-head"),
)


@pytest.mark.parametrize("name", RANGE_SHAPED_NAMES)
def test_a_name_git_would_read_as_a_range_reads_as_absent_at_a_commit(
    world: World, name: str
) -> None:
    assert read_named_at(world.vcs, world.commit, name) is None


@pytest.mark.parametrize(
    "name", [f"{TOPIC}/.knotica/canary/out", f"{TOPIC}/.knotica/canary/out/x.md"]
)
def test_a_link_out_of_the_vault_inside_a_dot_folder_answers_as_a_name_that_never_was(
    world: World, name: str
) -> None:
    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None
    assert is_canary_location(world.store, name) is True


# ---------------------------------------------------------------------------
# The canary folder
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/.knotica/canary", id="the-folder-itself"),
        pytest.param(HIDDEN, id="a-file-in-it"),
        pytest.param(f"{TOPIC}/hiddenlink", id="a-link-to-it"),
        pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="a-file-through-the-link"),
        pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="a-folded-name"),
    ],
)
def test_a_name_at_or_under_a_topics_canary_folder_is_a_canary_location(
    world: World, name: str
) -> None:
    assert is_canary_location(world.store, name) is True


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/.knotica/alias", id="a-link-beside-it"),
        pytest.param(f"{TOPIC}/.knotica/alias/hidden.md", id="a-file-through-that-link"),
        pytest.param(f"{TOPIC}/.other/alias", id="a-link-in-another-dot-folder"),
    ],
)
def test_a_link_inside_a_dot_folder_that_leads_to_the_canary_folder_is_a_canary_location(
    world: World, name: str
) -> None:
    assert is_canary_location(world.store, name) is True


@pytest.mark.parametrize(
    "name",
    [
        ORDINARY,
        f"{TOPIC}/.knotica",
        f"{TOPIC}/loop",
        NEVER_WAS,
        "",
        pytest.param(f"{TOPIC}/.knotica/elsewhere", id="a-link-out-of-the-vault"),
        pytest.param("../outside", id="a-name-that-leaves-the-vault"),
    ],
)
def test_any_other_name_is_not_a_canary_location(world: World, name: str) -> None:
    assert is_canary_location(world.store, name) is False
