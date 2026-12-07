"""One read of a ref's whole history: ``commit_rows`` against real git repositories.

The trailer text is compared with what git itself prints, so the format string
is checked against git's own trailer parsing, not against a string the test builds.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import CommitRow
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

BLOCK = render_trailer_block(TEST_PRINCIPAL, TransactionOperation.REPAIR)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, name: str, *messages: str) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    run_git(repo, "add", "--", name)
    arguments = [part for message in messages for part in ("-m", message)]
    run_git(repo, "commit", "-q", *arguments)
    return git_head_sha(repo)


def test_rows_are_newest_first_and_name_their_parents(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, "a.md", "first")
    second = _commit(repo, "b.md", "second")

    rows = VaultVcs(repo).commit_rows("main")

    assert [row.sha for row in rows] == [second, first]
    assert rows[0].parents == (first,)
    assert rows[1].parents == ()


def test_a_merge_row_lists_both_parents_in_order(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md", "base")
    run_git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, "side.md", "side")
    run_git(repo, "checkout", "-q", "main")
    main = _commit(repo, "main.md", "main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    merge = VaultVcs(repo).commit_rows("main")[0]

    assert merge.parents == (main, side)


def test_trailers_are_the_trailer_paragraph_alone(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "subject", f"Body text.\n\n{BLOCK}")

    row = VaultVcs(repo).commit_rows("main")[0]

    assert row.trailers.splitlines() == BLOCK.splitlines()


def test_a_commit_without_trailers_has_empty_trailer_text(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "subject", "A body that is not a trailer paragraph.")

    assert VaultVcs(repo).commit_rows("main")[0].trailers == ""


def test_the_separator_is_pinned_against_user_configuration(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    run_git(repo, "config", "trailer.separators", "=")
    _commit(repo, "a.md", "subject", BLOCK)

    row = VaultVcs(repo).commit_rows("main")[0]

    assert row.trailers.splitlines() == BLOCK.splitlines()


def test_a_missing_ref_raises_the_git_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "subject")

    with pytest.raises(GitError, match="bad revision"):
        VaultVcs(repo).commit_rows("no-such-ref")


def test_a_record_that_does_not_split_into_three_fields_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "subject")
    vcs = VaultVcs(repo)
    real_run = vcs._run

    def forged(arguments, **options):  # type: ignore[no-untyped-def]
        result = real_run(arguments, **options)
        result.stdout = "abc\x1fonly-two-fields\x1e\n"
        return result

    monkeypatch.setattr(vcs, "_run", forged)

    with pytest.raises(ValueError, match="malformed"):
        vcs.commit_rows("main")


def test_a_row_is_an_immutable_value() -> None:
    row = CommitRow("a" * 40, (), "")

    with pytest.raises(AttributeError):
        row.sha = "b" * 40  # type: ignore[misc]
