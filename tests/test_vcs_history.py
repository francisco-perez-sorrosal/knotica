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


def _commit_files(repo: Path, *names: str) -> str:
    for name in names:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(name, encoding="utf-8")
    run_git(repo, "add", "--", *names)
    run_git(repo, "commit", "-q", "-m", "files")
    return git_head_sha(repo)


def test_objects_present_at_names_the_paths_that_exist_and_leaves_out_the_rest(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", "b.md")

    present = VaultVcs(repo).objects_present_at(head, ["a.md", "gone.md", "b.md"])

    assert present == frozenset({"a.md", "b.md"})


def test_objects_present_at_is_empty_when_no_path_exists(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")

    assert VaultVcs(repo).objects_present_at(head, ["x.md", "y/z.md"]) == frozenset()


def test_objects_present_at_reads_a_path_with_spaces_and_a_non_ascii_name(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "topic/a page.md", "topic/café über.md")

    present = VaultVcs(repo).objects_present_at(
        head, ["topic/a page.md", "topic/café über.md", "topic/a page missing"]
    )

    assert present == frozenset({"topic/a page.md", "topic/café über.md"})


def test_objects_present_at_reads_each_path_at_the_commit_it_is_given(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit_files(repo, "old.md")
    run_git(repo, "rm", "-q", "--", "old.md")
    second = _commit_files(repo, "new.md")

    vcs = VaultVcs(repo)

    assert vcs.objects_present_at(first, ["old.md", "new.md"]) == frozenset({"old.md"})
    assert vcs.objects_present_at(second, ["old.md", "new.md"]) == frozenset({"new.md"})


def test_objects_present_at_agrees_with_file_exists_at(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "dir/a.md")
    vcs = VaultVcs(repo)
    paths = ["dir/a.md", "dir", "nope.md"]

    assert vcs.objects_present_at(head, paths) == frozenset(
        path for path in paths if vcs.file_exists_at(head, path)
    )


def test_an_empty_list_starts_no_git_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)
    calls: list[object] = []
    monkeypatch.setattr(vcs, "_run", lambda *args, **options: calls.append(args))

    assert vcs.objects_present_at(head, []) == frozenset()
    assert calls == []


def test_a_path_with_a_newline_is_refused_not_split_into_two_lookups(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")

    with pytest.raises(ValueError, match="newline"):
        VaultVcs(repo).objects_present_at(head, ["a.md\nb.md"])


LINE_BREAKS_BUT_NEWLINE = [
    "\r",
    "\f",
    "\v",
    "\x1c",
    "\x1d",
    "\x1e",
    "\x85",
    "\u2028",
    "\u2029",
]


@pytest.mark.parametrize("character", LINE_BREAKS_BUT_NEWLINE)
def test_a_missing_path_holding_a_line_break_other_than_newline_is_absent_beside_a_present_one(
    tmp_path: Path, character: str
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")

    present = VaultVcs(repo).objects_present_at(
        head, [f"gone{character}x.md", "a.md", f"gone{character}"]
    )

    assert present == frozenset({"a.md"})


@pytest.mark.parametrize("name", ["mid\rdle.md", "tail\r", "line\u2028break.md", "form\ffeed.md"])
def test_a_tracked_path_holding_a_line_break_other_than_newline_is_present(
    tmp_path: Path, name: str
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", name)

    present = VaultVcs(repo).objects_present_at(head, ["gone.md", name, "a.md"])

    assert present == frozenset({name, "a.md"})


def test_every_batch_read_goes_with_optional_locks_off_and_in_one_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", "b.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[dict[str, object]] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append(options)
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.objects_present_at(head, ["a.md", "b.md", "c.md"])
    vcs.commit_present(head)

    assert [options["optional_locks"] for options in seen] == [False, False]


def test_commit_present_is_true_for_a_commit_and_false_for_a_ref_that_names_none(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)

    assert vcs.commit_present(head) is True
    assert vcs.commit_present("main") is True
    assert vcs.commit_present("f" * 40) is False
    assert vcs.commit_present("no-such-ref") is False


def test_a_ref_that_names_a_tree_is_not_a_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit_files(repo, "a.md")
    tree = run_git(repo, "rev-parse", "HEAD^{tree}").strip()

    assert VaultVcs(repo).commit_present(tree) is False
