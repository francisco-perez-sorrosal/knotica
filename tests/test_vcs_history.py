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


# One tree, built under a prefix that travels on a line and under one that cannot (it holds
# a line feed), so each kind of answer is pinned on both routes with the same expectations.
ROUTE_PREFIXES = [
    pytest.param("plain", id="asked-in-the-batch"),
    pytest.param("line\nfeed", id="asked-alone"),
]
NO_COMMIT = "f" * 40


def _tree_of_every_kind(repo: Path, prefix: str) -> str:
    """Commit, under ``prefix``, a file, a link to nowhere, a folder and two submodule entries."""
    folder = repo / prefix
    (folder / "dir").mkdir(parents=True)
    (folder / "file.md").write_text("page", encoding="utf-8")
    (folder / "dir" / "inner.md").write_text("inner", encoding="utf-8")
    (folder / "link.md").symlink_to("nowhere.md")
    (folder / "ln").symlink_to("dir")
    (folder / "caf\u00e9.md").write_text("nfc", encoding="utf-8")
    run_git(repo, "add", "--", prefix)
    run_git(repo, "commit", "-q", "-m", "tree")
    for name, sha in (("held", git_head_sha(repo)), ("lacking", NO_COMMIT)):
        run_git(repo, "update-index", "--add", "--cacheinfo", f"160000,{sha},{prefix}/sub-{name}")
    run_git(repo, "commit", "-q", "-m", "submodules")
    return git_head_sha(repo)


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("file.md", True, id="a-file"),
        pytest.param("link.md", True, id="a-link-to-nowhere"),
        pytest.param("dir", True, id="a-folder"),
        pytest.param("dir/inner.md", True, id="a-file-in-a-folder"),
        pytest.param("sub-held", False, id="a-submodule-naming-a-commit-the-repository-holds"),
        pytest.param("sub-lacking", False, id="a-submodule-naming-a-commit-it-lacks"),
        pytest.param("nothing.md", False, id="nothing"),
        pytest.param("ln/inner.md", False, id="a-path-beyond-a-folder-that-is-a-link"),
        pytest.param("FILE.md", False, id="another-letter-case"),
        pytest.param("cafe\u0301.md", False, id="another-unicode-form"),
        pytest.param("caf\u00e9.md", True, id="the-unicode-form-as-committed"),
    ],
)
def test_a_path_is_present_only_where_the_commit_holds_a_file_a_link_or_a_folder_at_it(
    tmp_path: Path, prefix: str, name: str, expected: bool
) -> None:
    repo = _repo(tmp_path)
    head = _tree_of_every_kind(repo, prefix)

    present = VaultVcs(repo).objects_present_at(head, [f"{prefix}/{name}"])

    assert (f"{prefix}/{name}" in present) is expected


@pytest.mark.parametrize("name", ["a\nb.md", "tail\r", "mid\rdle.md", "a\r\nb.md", "trail\n"])
def test_a_name_holding_a_line_feed_or_a_carriage_return_is_asked_alone_and_read_exactly(
    tmp_path: Path, name: str
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", name)

    present = VaultVcs(repo).objects_present_at(head, ["a.md", name, f"gone-{name}", "b.md"])

    assert present == frozenset({"a.md", name})


def test_answers_are_read_by_position_with_present_and_absent_names_mixed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", "ends missing", "ends ambiguous", "0 blob 3")
    asked = ["x.md", "ends missing", "gone missing", "a.md", "0 blob 3", "ends ambiguous", "y"]

    assert VaultVcs(repo).objects_present_at(head, asked) == frozenset(
        {"ends missing", "a.md", "0 blob 3", "ends ambiguous"}
    )


def test_the_batch_never_passes_the_nul_option_so_no_minimum_version_of_git_is_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[list[str]] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append(list(arguments))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.objects_present_at(head, ["a.md", "b.md", "x\ny.md"])
    vcs.commit_present(head)

    assert [a for a in seen if "cat-file" in a and "-z" in a] == []
    assert any("--batch-check" in arguments for arguments in seen)


def test_one_batch_starts_one_process_and_each_name_asked_alone_starts_one_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", "b.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    counted: list[object] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        counted.append(arguments)
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.objects_present_at(head, ["a.md", "b.md", "c.md", "x\ny.md", "tail\r"])

    assert len(counted) == 1 + 2


def test_a_path_holding_a_nul_is_absent_and_never_asked_about(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # git reads a name only up to a NUL, so it would answer for the file before it.
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md", "line\nfeed.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[tuple[list[str], str]] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append((list(arguments), options.get("input_text") or ""))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    present = vcs.objects_present_at(head, ["a.md\0x.md", "line\nfeed.md\0x", "a.md"])

    assert present == frozenset({"a.md"})
    assert all("\0" not in text for call in seen for text in (*call[0], call[1]))


def test_a_batch_of_only_names_that_cannot_travel_on_a_line_starts_no_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[list[str]] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append(list(arguments))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.objects_present_at(head, ["x\ny.md"])

    assert [a for a in seen if "--batch-check" in a] == []
    assert len(seen) == 1


def test_a_name_asked_alone_is_read_without_folding_the_unicode_form(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "caf\u00e9\n.md")

    present = VaultVcs(repo).objects_present_at(
        head, ["caf\u00e9\n.md", "cafe\u0301\n.md", "CAF\u00c9\n.md"]
    )

    assert present == frozenset({"caf\u00e9\n.md"})


def test_a_path_no_utf8_text_can_hold_is_absent_beside_a_present_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A lone surrogate cannot be written to a process, so it cannot name a tree entry.
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[str] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append("".join(arguments) + (options.get("input_text") or ""))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    present = vcs.objects_present_at(head, ["pa\ud800ge.md", "a.md", "x\n\udfff.md"])

    assert present == frozenset({"a.md"})
    assert all("\ud800" not in text and "\udfff" not in text for text in seen)


def test_a_file_is_read_under_the_exact_unicode_form_when_asked(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "caf\u00e9.md")
    vcs = VaultVcs(repo)

    assert vcs.read_file_at(head, "caf\u00e9.md", exact_unicode=True) == "caf\u00e9.md"
    assert vcs.read_file_at(head, "cafe\u0301.md", exact_unicode=True) is None


def test_a_file_is_read_as_before_when_the_unicode_form_is_not_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[list[str]] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append(list(arguments))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    assert vcs.read_file_at(head, "a.md") == "a.md"
    assert seen == [["show", f"{head}:a.md"]]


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
