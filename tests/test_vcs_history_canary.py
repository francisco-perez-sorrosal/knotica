"""The first-parent line and who stored each record: ``first_parent_line`` and ``records_added``.

Both run against real temporary repositories, so the git arguments are checked against git
itself: a name a caller supplies is only ever read as the name it is.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import AddedRecord
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

FOLDER = "topic/sources"
BLOCK = render_trailer_block(TEST_PRINCIPAL, TransactionOperation.REPAIR)
COMMITTED_ON = "2025-03-04"
READ_ONLY_SUBCOMMANDS = frozenset({"rev-parse", "rev-list", "log", "cat-file", "diff-tree"})


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, *names: str, message: str = "files") -> str:
    for name in names:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(name, encoding="utf-8")
    run_git(repo, "add", "--", *names)
    run_git(repo, "commit", "-q", "-m", message)
    return git_head_sha(repo)


def _commit_with_block(repo: Path, name: str, block: str) -> str:
    return _commit(repo, name, message=f"stored\n\n{block}")


def _merge_of_a_side_branch(repo: Path) -> tuple[str, str, str]:
    """A base, a side commit and a main commit, then a merge: ``(side, main, merge)``."""
    _commit(repo, f"{FOLDER}/base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, f"{FOLDER}/side.md")
    run_git(repo, "checkout", "-q", "main")
    main = _commit(repo, f"{FOLDER}/main.md")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    return side, main, git_head_sha(repo)


# --- the first-parent line ----------------------------------------------------------------


def test_the_line_is_every_commit_reached_by_first_parents_newest_first(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, "a.md")
    second = _commit(repo, "b.md")
    third = _commit(repo, "c.md")

    assert VaultVcs(repo).first_parent_line("main") == [third, second, first]


def test_a_side_branch_commit_is_off_the_line_and_the_merge_is_on_it(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    side, main, merge = _merge_of_a_side_branch(repo)

    line = VaultVcs(repo).first_parent_line("main")

    assert merge in line and main in line
    assert side not in line


def test_a_commit_reachable_only_through_a_merges_second_parent_is_off_the_line(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "one.md")
    deeper = _commit(repo, "two.md")
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, "main.md")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    assert deeper not in VaultVcs(repo).first_parent_line("main")


def test_the_line_of_an_older_commit_stops_there(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, "a.md")
    _commit(repo, "b.md")

    assert VaultVcs(repo).first_parent_line(first) == [first]


def test_a_branch_a_tag_and_a_commit_id_name_the_same_line(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")
    head = _commit(repo, "b.md")
    run_git(repo, "tag", "-a", "-m", "release", "v1")
    vcs = VaultVcs(repo)

    assert vcs.first_parent_line("v1") == vcs.first_parent_line(head)
    assert vcs.first_parent_line("main") == vcs.first_parent_line(head)


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("main..side", id="a-range"),
        pytest.param("^main", id="an-exclusion"),
        pytest.param("--all", id="an-option"),
        pytest.param("main^!", id="a-parent-exclusion"),
        pytest.param("no-such-name", id="an-unknown-name"),
        pytest.param("main:topic", id="a-folder-of-the-tree"),
    ],
)
def test_a_name_that_is_not_one_commit_is_refused_by_both_queries(
    tmp_path: Path, name: str
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a.md")
    run_git(repo, "branch", "side")
    vcs = VaultVcs(repo)

    with pytest.raises(GitError):
        vcs.first_parent_line(name)
    with pytest.raises(GitError):
        vcs.records_added(name, FOLDER)


# --- who stored each record, and when -----------------------------------------------------


def test_a_record_reads_its_path_its_commit_its_date_and_the_principal_of_its_trailers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    monkeypatch.setenv("GIT_COMMITTER_DATE", f"{COMMITTED_ON}T12:00:00+0000")
    stored = _commit_with_block(repo, f"{FOLDER}/a.md", BLOCK)

    added = VaultVcs(repo).records_added("main", FOLDER)

    assert added == [AddedRecord(f"{FOLDER}/a.md", stored, COMMITTED_ON, TEST_PRINCIPAL)]


def test_a_commit_with_no_trailer_block_reads_unknown(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a.md", message="by hand")

    (record,) = VaultVcs(repo).records_added("main", FOLDER)

    assert record.principal is None


def test_a_commit_with_an_incomplete_trailer_block_reads_unknown(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    incomplete = "\n".join(BLOCK.splitlines()[:2])
    _commit_with_block(repo, f"{FOLDER}/a.md", incomplete)

    (record,) = VaultVcs(repo).records_added("main", FOLDER)

    assert record.principal is None


def test_a_commit_that_repeats_a_trailer_key_reads_unknown(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first_key = BLOCK.splitlines()[0].partition(":")[0]
    _commit_with_block(repo, f"{FOLDER}/a.md", f"{BLOCK}\n{first_key}: agent")

    (record,) = VaultVcs(repo).records_added("main", FOLDER)

    assert record.principal is None


def test_each_record_reads_the_principal_of_the_commit_that_added_it(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    other = Principal("agent", "librarian", "mcp")
    other_block = render_trailer_block(other, TransactionOperation.REPAIR)
    _commit_with_block(repo, f"{FOLDER}/a.md", BLOCK)
    _commit_with_block(repo, f"{FOLDER}/b.md", other_block)

    by_path = {r.path: r.principal for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path == {f"{FOLDER}/a.md": TEST_PRINCIPAL, f"{FOLDER}/b.md": other}


def test_a_record_added_on_a_side_branch_reads_that_commits_principal_and_date_not_the_merges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    agent = Principal("agent", "librarian", "mcp")
    _commit(repo, f"{FOLDER}/base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2025-03-01T12:00:00+0000")
    side = _commit_with_block(
        repo, f"{FOLDER}/side.md", render_trailer_block(agent, TransactionOperation.REPAIR)
    )
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, f"{FOLDER}/main.md")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2025-03-09T12:00:00+0000")
    run_git(repo, "merge", "-q", "--no-ff", "-m", f"merge side\n\n{BLOCK}", "side")

    by_path = {r.path: r for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path[f"{FOLDER}/side.md"] == AddedRecord(
        f"{FOLDER}/side.md", side, "2025-03-01", agent
    )


def test_a_record_added_directly_on_the_line_reads_as_before_beside_a_merge(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    _, main, _ = _merge_of_a_side_branch(repo)

    by_path = {r.path: r.commit for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path[f"{FOLDER}/main.md"] == main


def test_a_merge_is_not_the_adder_of_what_a_parent_already_added(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    side, main, merge = _merge_of_a_side_branch(repo)

    commits = {r.commit for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert merge not in commits
    assert {side, main} <= commits


def test_a_path_added_on_both_sides_of_a_merge_reads_the_earlier_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    run_git(repo, "checkout", "-q", "main")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2025-03-09T12:00:00+0000")
    _commit(repo, f"{FOLDER}/both.md")
    run_git(repo, "checkout", "-q", "side")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2025-03-01T12:00:00+0000")
    earlier = _commit(repo, f"{FOLDER}/both.md")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    by_path = {r.path: r.commit for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path[f"{FOLDER}/both.md"] == earlier


def test_a_path_that_neither_parent_held_is_added_by_the_merge_that_brought_it(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, f"{FOLDER}/side.md")
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, f"{FOLDER}/main.md")
    run_git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    (repo / FOLDER / "extra.md").write_text("extra", encoding="utf-8")
    run_git(repo, "add", "--", f"{FOLDER}/extra.md")
    run_git(repo, "commit", "-q", "-m", f"merge side with a record\n\n{BLOCK}")
    merge = git_head_sha(repo)

    by_path = {r.path: r for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path[f"{FOLDER}/extra.md"].commit == merge
    assert by_path[f"{FOLDER}/extra.md"].principal == TEST_PRINCIPAL


def test_a_commit_the_ref_does_not_reach_is_absent_until_it_is_merged(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, f"{FOLDER}/side.md")
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, f"{FOLDER}/main.md")

    paths = {r.path for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert paths == {f"{FOLDER}/base.md", f"{FOLDER}/main.md"}


def test_a_record_removed_and_stored_again_counts_at_its_first_add(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, f"{FOLDER}/a.md")
    run_git(repo, "rm", "-q", "--", f"{FOLDER}/a.md")
    run_git(repo, "commit", "-q", "-m", "removed")
    _commit(repo, f"{FOLDER}/a.md")

    (record,) = VaultVcs(repo).records_added("main", FOLDER)

    assert record.commit == first


def test_a_renamed_record_is_a_new_path_added_where_it_was_renamed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/old.md")
    run_git(repo, "mv", f"{FOLDER}/old.md", f"{FOLDER}/new.md")
    run_git(repo, "commit", "-q", "-m", "renamed")
    renamed_at = git_head_sha(repo)

    by_path = {r.path: r.commit for r in VaultVcs(repo).records_added("main", FOLDER)}

    assert by_path[f"{FOLDER}/new.md"] == renamed_at


def test_the_records_are_read_as_of_the_commit_named(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, f"{FOLDER}/a.md")
    _commit(repo, f"{FOLDER}/b.md")

    paths = [r.path for r in VaultVcs(repo).records_added(first, FOLDER)]

    assert paths == [f"{FOLDER}/a.md"]


def test_a_folder_with_no_record_returns_nothing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "elsewhere/a.md")

    assert VaultVcs(repo).records_added("main", FOLDER) == []


def test_a_folder_name_is_a_path_and_never_a_pattern(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a.md")

    vcs = VaultVcs(repo)

    assert vcs.records_added("main", "*") == []
    assert vcs.records_added("main", ":(top)topic") == []


def test_a_name_that_git_quotes_is_read_as_it_is_stored(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    name = f'{FOLDER}/café "q".md'
    _commit(repo, name)

    (record,) = VaultVcs(repo).records_added("main", FOLDER)

    assert record.path == name


def test_the_records_of_one_commit_all_read_that_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    stored = _commit(repo, f"{FOLDER}/a.md", f"{FOLDER}/b.md")

    added = VaultVcs(repo).records_added("main", FOLDER)

    assert sorted((r.path, r.commit) for r in added) == [
        (f"{FOLDER}/a.md", stored),
        (f"{FOLDER}/b.md", stored),
    ]


# --- read-only ---------------------------------------------------------------------------


def test_every_query_runs_only_read_git_subcommands_with_optional_locks_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "side/b.md")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[tuple[str, object]] = []

    def spy(arguments: Sequence[str], **options: Any) -> Any:
        seen.append((_subcommand(arguments), options.get("optional_locks")))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.first_parent_line("main")
    vcs.records_added("main", FOLDER)
    vcs.history_rows("main")
    vcs.read_blobs_at([("main", f"{FOLDER}/a.md")])

    assert {"log", "diff-tree", "cat-file"} <= {name for name, _ in seen}
    assert {name for name, _ in seen} <= READ_ONLY_SUBCOMMANDS
    assert {locks for _, locks in seen} == {False}


def test_neither_query_changes_the_repository(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{FOLDER}/a.md")
    before = run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain")
    vcs = VaultVcs(repo)

    vcs.first_parent_line("main")
    vcs.records_added("main", FOLDER)

    assert run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain") == before


def _subcommand(arguments: Sequence[str]) -> str:
    """The git subcommand of an argument list, past any leading ``-c <setting>`` pairs."""
    position = 0
    while arguments[position] == "-c":
        position += 2
    return arguments[position]
