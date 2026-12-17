"""The exact names a topic's stored sources hold at a commit: ``stored_names_at``.

Each test runs against a real temporary repository, because the point of the listing is that
it comes from the commit's tree: never from the working tree, and never through the file
system's folding of case.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.goals.source_names import stored_names_at
from knotica.core.vcs import GitError, VaultVcs
from support.vault import git_head_sha, run_git

TOPIC = "memory-core"
FOLDER = f"sources/{TOPIC}"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, *names: str) -> str:
    for name in names:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(name, encoding="utf-8")
    run_git(repo, "add", "--", *names)
    run_git(repo, "commit", "-q", "-m", "files")
    return git_head_sha(repo)


def test_a_name_ending_in_md_is_listed_without_its_extension(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/wang2024awm.md", f"{FOLDER}/lewis2020rag.md")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"wang2024awm", "lewis2020rag"}


def test_a_file_without_the_md_extension_is_not_a_stored_source(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/kept2024a.md", f"{FOLDER}/notes.txt", f"{FOLDER}/figure.png")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"kept2024a"}


def test_a_file_in_a_folder_below_the_topic_is_not_a_stored_source(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/top2024a.md", f"{FOLDER}/assets/inner2024b.md")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"top2024a"}


def test_a_folder_whose_name_ends_in_md_is_not_a_stored_source(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/real2024a.md", f"{FOLDER}/fake2024b.md/inside.txt")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"real2024a"}


def test_another_topics_sources_are_not_listed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/mine2024a.md", "sources/other-topic/theirs2024b.md")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"mine2024a"}


def test_the_listing_is_the_commits_not_the_heads(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    early = _commit(repo, f"{FOLDER}/first2024a.md")
    _commit(repo, f"{FOLDER}/second2024b.md")

    assert stored_names_at(VaultVcs(repo), early, TOPIC) == {"first2024a"}


def test_a_file_in_the_working_tree_but_not_in_the_commit_is_not_listed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/committed2024a.md")
    (repo / FOLDER / "untracked2024b.md").write_text("draft", encoding="utf-8")
    (repo / FOLDER / "committed2024a.md").unlink()

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == {"committed2024a"}


def test_two_names_that_differ_only_in_letter_case_are_two_names(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "README.md")
    for name in ("Key2024a.md", "key2024a.md"):
        object_id = _hash_object(repo, name)
        run_git(repo, "update-index", "--add", "--cacheinfo", f"100644,{object_id},{FOLDER}/{name}")
    run_git(repo, "commit", "-q", "-m", "two spellings")

    names = stored_names_at(VaultVcs(repo), git_head_sha(repo), TOPIC)

    assert names == {"Key2024a", "key2024a"}


def _hash_object(repo: Path, content: str) -> str:
    source = repo.parent / f"blob-{content}"
    source.write_text(content, encoding="utf-8")
    return run_git(repo, "hash-object", "-w", str(source)).strip()


def test_a_name_is_kept_exactly_as_the_tree_holds_it(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/MixedCase2024A.md", f"{FOLDER}/has space 2024.md")

    names = stored_names_at(VaultVcs(repo), head, TOPIC)

    assert "MixedCase2024A" in names and "mixedcase2024a" not in names
    assert "has space 2024" in names


def test_a_topic_with_no_sources_folder_at_the_commit_lists_nothing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, "README.md")

    assert stored_names_at(VaultVcs(repo), head, TOPIC) == frozenset()


def test_a_commit_that_does_not_exist_is_an_error_not_an_empty_listing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a2024.md")

    with pytest.raises(GitError):
        stored_names_at(VaultVcs(repo), "0" * 40, TOPIC)


def test_listing_changes_nothing_in_the_repository(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, f"{FOLDER}/a2024.md")
    before = (run_git(repo, "for-each-ref"), run_git(repo, "status", "--porcelain"))

    stored_names_at(VaultVcs(repo), head, TOPIC)

    assert (run_git(repo, "for-each-ref"), run_git(repo, "status", "--porcelain")) == before
