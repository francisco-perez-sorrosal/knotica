"""A vault's content at a commit: a text, a link, the remote and the default tip.

Every case builds a real repository, so the reads are checked against git itself: what a link at
a commit answers, what a remote's address looks like in each form git accepts, and what the
default branch's tip is when the checkout is detached, a clone has lost its local default or no
commit exists.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from knotica.core.vcs import VaultVcs
from knotica.core.vcs_content import TextAbsent, TextUnreadable
from support.vault import git_head_sha, run_git

NOT_UTF8 = b"\xff\xfe not text \x00\x80"


def _repo(parent: Path, name: str = "repo", branch: str = "master") -> Path:
    repo = parent / name
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", branch)
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit_all(repo: Path, message: str = "commit") -> str:
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", message)
    return git_head_sha(repo)


def _world(tmp_path: Path) -> tuple[Path, str]:
    """A repository holding a file, a folder, three links, a gitlink and bytes not UTF-8."""
    repo = _repo(tmp_path)
    (repo / "real.md").write_text("hello\nworld\n", encoding="utf-8")
    (repo / "folder").mkdir()
    (repo / "folder" / "inner.md").write_text("inside\n", encoding="utf-8")
    (repo / "binary.md").write_bytes(NOT_UTF8)
    os.symlink("real.md", repo / "lnk.md")
    os.symlink("nowhere-at-all", repo / "dangling.md")
    os.symlink("folder", repo / "linkdir")
    (repo / ".knotica").mkdir()
    os.symlink("../real.md", repo / ".knotica" / "charter.json")
    run_git(repo, "add", "-A")
    # Staged after ``add -A``, which would drop an entry with no repository behind it.
    run_git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'a' * 40},submodule")
    run_git(repo, "commit", "-q", "-m", "world")
    return repo, git_head_sha(repo)


# --- is_link_at -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "is_link"),
    [
        ("real.md", False),
        ("folder", False),
        ("folder/inner.md", False),
        ("lnk.md", True),
        ("dangling.md", True),
        ("linkdir", True),
        (".knotica/charter.json", True),
        ("submodule", True),
        ("linkdir/inner.md", False),
        ("missing.md", False),
    ],
    ids=[
        "file",
        "folder",
        "file-in-folder",
        "link",
        "dangling-link",
        "linked-folder",
        "link-at-a-record-path",
        "gitlink",
        "path-below-a-linked-folder",
        "missing-path",
    ],
)
def test_a_path_is_a_link_at_a_commit_when_git_lists_it_with_a_link_mode(
    tmp_path: Path, path: str, is_link: bool
) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).is_link_at(commit, path) is is_link


def test_only_regular_files_are_named_among_the_paths_asked_at_a_commit(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)
    asked = [
        "real.md",
        "folder/inner.md",
        "binary.md",
        "folder",
        "lnk.md",
        "dangling.md",
        "linkdir",
        ".knotica/charter.json",
        "submodule",
        "missing.md",
    ]

    regular = VaultVcs(repo).regular_files_at(commit, asked)

    assert regular == {"real.md", "folder/inner.md", "binary.md"}


def test_no_path_asked_names_no_regular_file_and_never_lists_the_whole_tree(
    tmp_path: Path,
) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).regular_files_at(commit, []) == frozenset()


def test_a_file_made_executable_is_still_a_regular_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tool.sh").write_text("echo\n", encoding="utf-8")
    run_git(repo, "add", "-A")
    run_git(repo, "update-index", "--chmod=+x", "tool.sh")
    run_git(repo, "commit", "-q", "-m", "tool")

    assert VaultVcs(repo).regular_files_at(git_head_sha(repo), ["tool.sh"]) == {"tool.sh"}


def test_a_link_is_read_at_the_commit_and_not_in_the_working_tree(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)
    (repo / "lnk.md").unlink()
    (repo / "lnk.md").write_text("now a file\n", encoding="utf-8")

    assert VaultVcs(repo).is_link_at(commit, "lnk.md") is True


def test_a_ref_that_names_no_commit_holds_no_link(tmp_path: Path) -> None:
    repo, _ = _world(tmp_path)

    assert VaultVcs(repo).is_link_at("no-such-ref", "lnk.md") is False


# --- text_at ----------------------------------------------------------------------------------


def test_a_file_reads_as_its_text(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "real.md") == "hello\nworld\n"


def test_a_path_that_is_not_there_is_absent(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "missing.md") == TextAbsent()


def test_a_folder_is_absent_and_never_its_listing(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "folder") == TextAbsent()


def test_a_link_is_unreadable_and_never_its_targets_text(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "lnk.md") == TextUnreadable("read_failed")
    assert VaultVcs(repo).text_at(commit, ".knotica/charter.json") == TextUnreadable()


def test_a_dangling_link_is_unreadable(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "dangling.md") == TextUnreadable()


def test_bytes_that_are_not_utf8_are_unreadable_and_raise_nothing(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "binary.md") == TextUnreadable()


def test_a_path_below_a_linked_folder_is_absent(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)

    assert VaultVcs(repo).text_at(commit, "linkdir/inner.md") == TextAbsent()


def test_the_text_is_the_commits_and_not_the_working_trees(tmp_path: Path) -> None:
    repo, commit = _world(tmp_path)
    (repo / "real.md").write_text("edited, not committed\n", encoding="utf-8")

    assert VaultVcs(repo).text_at(commit, "real.md") == "hello\nworld\n"


def test_a_ref_that_names_no_commit_holds_no_text(tmp_path: Path) -> None:
    repo, _ = _world(tmp_path)

    assert VaultVcs(repo).text_at("no-such-ref", "real.md") == TextAbsent()


# --- origin_address ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "https://user:token@host.example/x.git",
        "https://token@host.example/x.git",
        "ssh://git@host.example/x.git",
        "git@host.example:x.git",
        "/srv/git/x.git",
    ],
    ids=["https-user-and-password", "https-user", "ssh-url", "scp-form", "local-path"],
)
def test_origin_is_the_address_as_git_holds_it_credentials_included(
    tmp_path: Path, address: str
) -> None:
    repo = _repo(tmp_path)
    run_git(repo, "remote", "add", "origin", address)

    assert VaultVcs(repo).origin_address() == address


def test_a_repository_with_no_remote_has_no_origin(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    assert VaultVcs(repo).origin_address() is None


def test_a_repository_with_only_another_remote_has_no_origin(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    run_git(repo, "remote", "add", "upstream", "https://host.example/x.git")

    assert VaultVcs(repo).origin_address() is None


# --- default_tip ------------------------------------------------------------------------------


def _one_commit(repo: Path) -> str:
    (repo / "page.md").write_text("page\n", encoding="utf-8")
    return _commit_all(repo)


def test_the_tip_of_a_checkout_on_the_default_branch_is_its_head(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _one_commit(repo)

    assert VaultVcs(repo).default_tip() == head


def test_the_tip_is_the_default_branchs_while_another_branch_is_checked_out(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    default_head = _one_commit(repo)
    run_git(repo, "checkout", "-q", "-b", "side")
    (repo / "side.md").write_text("side\n", encoding="utf-8")
    _commit_all(repo, "side")

    assert VaultVcs(repo).default_tip() == default_head


def test_a_detached_head_still_finds_the_default_branch_named_master(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _one_commit(repo)
    run_git(repo, "checkout", "-q", "--detach")

    assert VaultVcs(repo).default_tip() == head


def test_a_detached_head_with_no_branch_the_resolver_knows_has_no_tip(tmp_path: Path) -> None:
    repo = _repo(tmp_path, branch="trunk")
    _one_commit(repo)
    run_git(repo, "checkout", "-q", "--detach")

    assert VaultVcs(repo).default_tip() is None


def test_a_checkout_on_its_only_branch_takes_that_branch_as_the_default(tmp_path: Path) -> None:
    repo = _repo(tmp_path, branch="trunk")
    head = _one_commit(repo)

    assert VaultVcs(repo).default_tip() == head


def _clone_of_a_develop_repository(tmp_path: Path) -> tuple[Path, str]:
    origin = _repo(tmp_path, name="origin", branch="develop")
    head = _one_commit(origin)
    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "-q", str(origin), str(clone))
    return clone, head


def test_a_clone_takes_the_default_branch_its_remote_names(tmp_path: Path) -> None:
    clone, head = _clone_of_a_develop_repository(tmp_path)

    assert VaultVcs(clone).default_tip() == head


def test_a_clone_that_deleted_its_local_default_branch_has_no_tip(tmp_path: Path) -> None:
    clone, _ = _clone_of_a_develop_repository(tmp_path)
    run_git(clone, "checkout", "-q", "-b", "side")
    run_git(clone, "branch", "-q", "-D", "develop")

    assert VaultVcs(clone).default_tip() is None


def test_a_repository_with_no_commit_has_no_tip(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    assert VaultVcs(repo).default_tip() is None
