"""The seam's own rule: a path something else names is read, and never in a dot location.

``knotica.core.named_paths`` holds the rule: a path a caller, a page's link, a note's
anchor or a review row names answers exactly as a path that is not there when its
location -- links followed, ``.`` dropped, ``..`` folded -- has a segment beginning with
a dot. At a commit the same fold is lexical, because git follows no link in a tree.

The world is the throwaway vault of ``support.named_path_world``. What each unit that
reads a named path answers for such a name is held in ``test_named_path_readers.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.named_paths import (
    is_canary_location,
    is_dot_location,
    named_commits,
    named_exists,
    read_named,
    read_named_at,
)
from knotica.store import PathOutsideVaultError
from support.named_path_world import (
    HIDDEN,
    HIDDEN_NAMES,
    HIDDEN_TEXT,
    NEVER_WAS,
    ORDINARY,
    ORDINARY_NAMES,
    PAGE_TEXT,
    TOPIC,
    World,
    build_world,
)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build_world(tmp_path)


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


@pytest.mark.parametrize("name", ["../outside.md", f"{TOPIC}/../../outside.md", "/etc/hosts"])
def test_a_path_that_leaves_the_vault_raises_as_the_store_does(world: World, name: str) -> None:
    with pytest.raises(PathOutsideVaultError):
        named_exists(world.store, name)
    with pytest.raises(PathOutsideVaultError):
        read_named(world.store, name)


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/hiddenlink/out", id="a-link-out-in-the-canary-folder"),
        pytest.param(f"{TOPIC}/hiddenlink/out/x.md", id="a-file-through-that-link"),
        pytest.param(f"{TOPIC}/outlink", id="an-ordinary-link-out"),
        pytest.param(f"{TOPIC}/outlink/x.md", id="a-file-through-an-ordinary-link-out"),
    ],
)
def test_a_link_that_leaves_the_vault_leads_nowhere_in_it_so_the_name_is_absent(
    world: World, name: str
) -> None:
    with pytest.raises(PathOutsideVaultError):
        world.store.exists(name)

    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None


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
def test_the_history_of_a_file_in_a_dot_location_is_empty_though_git_holds_it(
    world: World, name: str
) -> None:
    assert world.vcs.path_commit_shas(HIDDEN) == [world.commit], "git holds the history"

    assert named_commits(world.vcs, name) == []


def test_the_history_of_an_ordinary_page_is_what_git_answers(world: World) -> None:
    assert named_commits(world.vcs, ORDINARY) == [world.commit]
    assert named_commits(world.vcs, ORDINARY, limit=1) == world.vcs.path_commit_shas(
        ORDINARY, limit=1
    )


@pytest.mark.parametrize("name", [NEVER_WAS, "../outside.md", "/page.md"])
def test_the_history_of_a_name_that_never_existed_or_leaves_the_root_is_empty(
    world: World, name: str
) -> None:
    assert named_commits(world.vcs, name) == []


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


# ---------------------------------------------------------------------------
# Any dot location: asked of a name, never of the file behind it
# ---------------------------------------------------------------------------

NAMES_THAT_NEVER_EXISTED_IN_A_DOT_LOCATION = (
    pytest.param(f"{TOPIC}/.knotica/canary/never-was.png", id="in-a-dot-folder"),
    pytest.param(f"{TOPIC}/hiddenlink/never-was.png", id="through-the-folder-link"),
    pytest.param(f"{TOPIC}/./.knotica/never-was.png", id="single-dot"),
    pytest.param(f"{TOPIC}/pages/../.knotica/never-was.png", id="double-dot"),
)


@pytest.mark.parametrize("name", [*HIDDEN_NAMES, *NAMES_THAT_NEVER_EXISTED_IN_A_DOT_LOCATION])
def test_a_name_in_a_dot_location_is_one_whether_or_not_a_file_is_there(
    world: World, name: str
) -> None:
    assert is_dot_location(world.store, name) is True


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/.knotica/alias/hidden.md", id="a-link-beside-the-canary-folder"),
        pytest.param(f"{TOPIC}/.other/alias", id="a-link-in-another-dot-folder"),
        pytest.param(f"{TOPIC}/.knotica/elsewhere", id="a-link-out-of-the-vault-in-a-dot-folder"),
    ],
)
def test_a_name_written_in_a_dot_folder_is_one_though_its_link_leaves_the_vault(
    world: World, name: str
) -> None:
    assert is_dot_location(world.store, name) is True


@pytest.mark.parametrize(
    "name", [*ORDINARY_NAMES, f"{TOPIC}/figure.png", NEVER_WAS, "./figure.png", ""]
)
def test_an_ordinary_name_is_not_a_dot_location(world: World, name: str) -> None:
    assert is_dot_location(world.store, name) is False


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/loop", id="a-link-that-loops"),
        pytest.param(f"{TOPIC}/outlink", id="an-ordinary-link-out"),
        pytest.param(f"{TOPIC}/outlink/x.md", id="a-file-through-it"),
        pytest.param(
            f"{TOPIC}/hiddenlink/out/x.md", id="a-file-through-a-link-out-of-the-canary-folder"
        ),
        pytest.param("../outside.md", id="a-written-escape"),
        pytest.param(f"{TOPIC}/../../outside.md", id="a-folded-escape"),
        pytest.param("/etc/hosts", id="an-absolute-name"),
    ],
)
def test_a_name_that_leads_nowhere_in_the_vault_is_decided_by_its_written_name_and_never_raises(
    world: World, name: str
) -> None:
    assert is_dot_location(world.store, name) is False
