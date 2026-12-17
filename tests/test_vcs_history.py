"""One read of a ref's whole history: ``commit_rows`` against real git repositories.

The trailer text is compared with what git itself prints, so the format string
is checked against git's own trailer parsing, not against a string the test builds.
"""

from __future__ import annotations

import os
import random
import subprocess
from collections.abc import Callable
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


# --- the names a commit's tree holds below a folder -------------------------------------

NO_COMMIT = "f" * 40
FOLDER = "topic"


def _tree_of_every_kind(repo: Path) -> str:
    """Commit, below ``FOLDER``, every kind of entry a tree holds, and a file beside it."""
    folder = repo / FOLDER
    (folder / "dir").mkdir(parents=True)
    (folder / "file.md").write_text("page", encoding="utf-8")
    (folder / "dir" / "inner.md").write_text("inner", encoding="utf-8")
    (folder / "alias.md").symlink_to("file.md")
    (folder / "nowhere.md").symlink_to("missing.md")
    (folder / "ln").symlink_to("dir")
    (folder / "café 日本.md").write_text("non-ascii", encoding="utf-8")
    (repo / "beside.md").write_text("outside", encoding="utf-8")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "tree")
    for name, sha in (("held", git_head_sha(repo)), ("lacking", NO_COMMIT)):
        run_git(repo, "update-index", "--add", "--cacheinfo", f"160000,{sha},{FOLDER}/sub-{name}")
    run_git(repo, "commit", "-q", "-m", "submodules")
    return git_head_sha(repo)


def test_the_listing_names_each_file_folder_and_link_below_the_folder_and_no_submodule(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    head = _tree_of_every_kind(repo)

    names = VaultVcs(repo).entry_names_under(head, FOLDER)

    # a link is listed itself, never followed: nothing below ``ln`` is listed
    assert names == frozenset(
        {"file.md", "dir", "dir/inner.md", "alias.md", "nowhere.md", "ln", "café 日本.md"}
    )


#: Names git writes out quoted (a control character, a quote, a backslash), and line breaks
#: that ``str.splitlines`` would split at: each is listed whole, as committed.
AWKWARD_NAMES = [
    "line\nfeed.md",
    "trailing\n",
    "carriage\rreturn.md",
    "trailing\r",
    "both\r\nends.md",
    "tab\tname.md",
    'quo"te.md',
    '"leading-quote.md',
    "back\\slash.md",
    "delete\x7f.md",
    "form\ffeed.md",
    "vertical\vtab.md",
    "separator\x1c.md",
    "next\x85line.md",
    "line separator.md",
    "two  spaces .md",
]


@pytest.mark.parametrize("name", AWKWARD_NAMES)
def test_a_name_holding_a_line_break_or_a_character_git_quotes_is_listed_whole(
    tmp_path: Path, name: str
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, f"{FOLDER}/a.md", f"{FOLDER}/{name}")

    assert VaultVcs(repo).entry_names_under(head, FOLDER) == frozenset({"a.md", name})


def test_each_commit_lists_its_own_tree(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _commit_files(repo, f"{FOLDER}/old.md")
    run_git(repo, "rm", "-q", "--", f"{FOLDER}/old.md")
    second = _commit_files(repo, f"{FOLDER}/new.md")
    vcs = VaultVcs(repo)

    assert (vcs.entry_names_under(first, FOLDER), vcs.entry_names_under(second, FOLDER)) == (
        frozenset({"old.md"}),
        frozenset({"new.md"}),
    )


def _a_folder_the_commit_does_not_hold(repo: Path, head: str) -> tuple[str, str]:
    return head, "gone"


def _a_file_named_as_the_folder(repo: Path, head: str) -> tuple[str, str]:
    return head, "beside.md"


def _the_folder_in_another_letter_case(repo: Path, head: str) -> tuple[str, str]:
    return head, FOLDER.upper()


def _a_tree_in_place_of_a_commit(repo: Path, head: str) -> tuple[str, str]:
    tree = run_git(repo, "rev-parse", f"{head}^{{tree}}").strip()
    return f"{tree}^{{commit}}", FOLDER


def _an_unknown_commit(repo: Path, head: str) -> tuple[str, str]:
    return f"{NO_COMMIT}^{{commit}}", FOLDER


@pytest.mark.parametrize(
    "asked",
    [
        _a_folder_the_commit_does_not_hold,
        _a_file_named_as_the_folder,
        _the_folder_in_another_letter_case,
        _a_tree_in_place_of_a_commit,
        _an_unknown_commit,
    ],
)
def test_a_listing_git_cannot_make_raises_the_git_error(
    tmp_path: Path, asked: Callable[[Path, str], tuple[str, str]]
) -> None:
    repo = _repo(tmp_path)
    ref, folder = asked(repo, _tree_of_every_kind(repo))

    with pytest.raises(GitError):
        VaultVcs(repo).entry_names_under(ref, folder)


def test_a_folder_is_listed_only_in_the_unicode_form_the_tree_holds(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "café/a.md")
    vcs = VaultVcs(repo)

    assert vcs.entry_names_under(head, "café") == frozenset({"a.md"})
    with pytest.raises(GitError):
        vcs.entry_names_under(head, "café")


def _git_bytes(repo: Path, *arguments: str, given: bytes) -> bytes:
    """Run git on bytes, for an entry no text can name; blind to the developer's config."""
    blind = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    command = ["git", "-C", str(repo), *arguments]
    return subprocess.run(command, input=given, capture_output=True, check=True, env=blind).stdout


#: What generated names are drawn from: every control character but NUL, the characters
#: git's quoting is made of, and letters outside ASCII (one of them in decomposed form).
AWKWARD_ALPHABET = [
    *(chr(code) for code in range(1, 32)),
    *"\x7f \"\\'abnrtvf0137x-.",
    *("é", "ñ", "中", "é", " ", " ", "﻿", "😀"),
]
#: A name git refuses in any tree.
REFUSED_BY_GIT = {".", "..", ".git"}


def _generated_names(seed: int, count: int) -> set[str]:
    drawn = random.Random(seed)
    names = {
        "".join(drawn.choice(AWKWARD_ALPHABET) for _ in range(drawn.randint(1, 12)))
        for _ in range(count)
    }
    return {name for name in names if name.lower() not in REFUSED_BY_GIT}


def test_the_listing_equals_gits_own_raw_answer_for_generated_awkward_names(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    blob = _git_bytes(repo, "hash-object", "-w", "--stdin", given=b"page").strip()
    names = _generated_names(seed=20261213, count=300)
    nested = {f"folder {name}/{name}" for name in sorted(names)[:30]}
    records = (
        b"100644 " + blob + b"\t" + f"{FOLDER}/{name}".encode() + b"\0" for name in names | nested
    )
    _git_bytes(repo, "update-index", "-z", "--index-info", given=b"".join(records))
    run_git(repo, "commit", "-q", "-m", "names no filesystem has to hold")
    head = git_head_sha(repo)
    raw = _git_bytes(
        repo, "ls-tree", "-r", "-t", "-z", "--name-only", f"{head}:{FOLDER}", given=b""
    )

    listed = VaultVcs(repo).entry_names_under(head, FOLDER)

    assert listed == {name.decode() for name in raw.split(b"\0") if name}
    assert len(listed) > len(names)


def test_a_tree_holding_a_name_that_is_not_utf8_cannot_be_listed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit_files(repo, f"{FOLDER}/a.md")
    blob = _git_bytes(repo, "hash-object", "-w", "--stdin", given=b"page").strip()
    path = FOLDER.encode("utf-8") + b"/not-utf8-\xff.md"
    _git_bytes(
        repo, "update-index", "-z", "--index-info", given=b"100644 " + blob + b"\t" + path + b"\0"
    )
    run_git(repo, "commit", "-q", "-m", "a name that is not UTF-8")

    with pytest.raises(ValueError):
        VaultVcs(repo).entry_names_under(git_head_sha(repo), FOLDER)


@pytest.mark.parametrize(
    "output",
    [
        pytest.param("100644 blob abc name\n", id="no-tab"),
        pytest.param("100644 blob\tname\n", id="two-fields"),
        pytest.param("100644 blob abc\t\n", id="no-name"),
        pytest.param("100644 blob abc\tname", id="no-final-newline"),
        pytest.param('100644 blob abc\t"unterminated\n', id="an-unterminated-quote"),
        pytest.param('100644 blob abc\t"bad\\qescape"\n', id="an-unknown-escape"),
    ],
)
def test_a_listing_that_does_not_split_into_records_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, f"{FOLDER}/a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run

    def forged(arguments, **options):  # type: ignore[no-untyped-def]
        result = real_run(arguments, **options)
        result.stdout = output
        return result

    monkeypatch.setattr(vcs, "_run", forged)

    with pytest.raises(ValueError, match="malformed"):
        vcs.entry_names_under(head, FOLDER)


def test_each_read_is_one_git_process_with_optional_locks_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, f"{FOLDER}/a.md")
    vcs = VaultVcs(repo)
    real_run = vcs._run
    seen: list[object] = []

    def spy(arguments, **options):  # type: ignore[no-untyped-def]
        seen.append(options["optional_locks"])
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", spy)

    vcs.entry_names_under(head, FOLDER)
    vcs.commit_present(head)

    assert seen == [False, False]


# --- whether a name is a commit ---------------------------------------------------------


def test_commit_present_is_true_for_a_commit_and_false_for_any_other_name(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    tree = run_git(repo, "rev-parse", "HEAD^{tree}").strip()
    blob = run_git(repo, "rev-parse", "HEAD:a.md").strip()
    vcs = VaultVcs(repo)
    names = [head, "main", tree, blob, NO_COMMIT, "no-such-ref"]

    assert {name: vcs.commit_present(name) for name in names} == {
        head: True,
        "main": True,
        tree: False,
        blob: False,
        NO_COMMIT: False,
        "no-such-ref": False,
    }


def test_a_damaged_commit_object_is_not_present_and_raises_nothing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "a.md")
    stored = repo / ".git" / "objects" / head[:2] / head[2:]
    stored.chmod(0o644)
    stored.write_bytes(b"this is not a compressed git object\n")

    assert VaultVcs(repo).commit_present(head) is False


# --- a file at a ref --------------------------------------------------------------------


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
    assert seen == [["cat-file", "blob", f"{head}:a.md"]]


# --- a path that is not a path in the tree ----------------------------------------------

HIDDEN_FILE = "topic/.knotica/canary/hidden.md"
RANGE_SHAPED_NAMES = (
    pytest.param("topic/..", id="folder-then-parent"),
    pytest.param("topic/pages/..", id="nested-folder-then-parent"),
    pytest.param("topic/page.md..", id="file-then-two-dots"),
    pytest.param("topic/page.md..HEAD", id="file-to-head"),
    pytest.param("topic/page.md..main", id="file-to-branch"),
    pytest.param("topic..HEAD", id="folder-to-head"),
)


def _repo_with_a_hidden_file(tmp_path: Path) -> tuple[VaultVcs, str]:
    repo = _repo(tmp_path)
    head = _commit_files(repo, "topic/page.md", "topic/pages/inner.md", HIDDEN_FILE)
    return VaultVcs(repo), head


@pytest.mark.parametrize("name", RANGE_SHAPED_NAMES)
def test_a_name_that_is_not_a_path_in_the_tree_reads_as_absent_at_a_commit(
    tmp_path: Path, name: str
) -> None:
    vcs, head = _repo_with_a_hidden_file(tmp_path)

    assert vcs.read_file_at(head, name) is None


def test_an_ordinary_file_reads_byte_for_byte_at_a_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "plain.md").write_bytes("café — no final break".encode())
    (repo / "lines.md").write_bytes(b"one\n\ntwo\n\n")
    run_git(repo, "add", "--", "plain.md", "lines.md")
    run_git(repo, "commit", "-q", "-m", "bytes")
    head = git_head_sha(repo)
    vcs = VaultVcs(repo)

    assert vcs.read_file_at(head, "plain.md") == "café — no final break"
    assert vcs.read_file_at(head, "lines.md") == "one\n\ntwo\n\n"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("topic/missing.md", id="missing-path"),
        pytest.param("topic", id="folder"),
        pytest.param("topic/pages/", id="folder-with-trailing-slash"),
        pytest.param("", id="the-root"),
    ],
)
def test_a_missing_path_and_a_folder_read_as_absent_at_a_commit(tmp_path: Path, name: str) -> None:
    vcs, head = _repo_with_a_hidden_file(tmp_path)

    assert vcs.read_file_at(head, name) is None


def test_a_bad_ref_reads_as_absent(tmp_path: Path) -> None:
    vcs, _ = _repo_with_a_hidden_file(tmp_path)

    assert vcs.read_file_at("no-such-ref", "topic/page.md") is None


# --- Where git reads the repository's own ignore rules, and whether it ignores a path ---


def test_the_exclude_file_of_a_plain_repository_is_the_one_beside_its_objects(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)

    assert VaultVcs(repo).local_exclude_path().resolve() == (repo / ".git/info/exclude").resolve()


def test_the_exclude_file_of_a_linked_worktree_is_where_git_reads_it(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "first")
    linked = tmp_path / "linked"
    run_git(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    assert (linked / ".git").is_file()

    exclude = VaultVcs(linked).local_exclude_path()
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("*.scratch\n", encoding="utf-8")

    assert exclude.resolve() == (repo / ".git/info/exclude").resolve()
    assert VaultVcs(linked).is_ignored("x.scratch")


def test_the_exclude_file_path_is_asked_of_git_whether_or_not_the_file_exists(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    exclude = VaultVcs(repo).local_exclude_path()
    if exclude.exists():
        exclude.unlink()

    assert VaultVcs(repo).local_exclude_path() == exclude
    assert not exclude.exists()


def test_a_path_no_rule_names_is_not_ignored_and_need_not_exist(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    assert not VaultVcs(repo).is_ignored("topic/.knotica/canary/canary.staging.jsonl")


def test_a_path_a_gitignore_names_is_ignored(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("**/.knotica/canary/canary.review.md\n", encoding="utf-8")

    vcs = VaultVcs(repo)

    assert vcs.is_ignored("topic/.knotica/canary/canary.review.md")
    assert not vcs.is_ignored("topic/.knotica/canary/canary.jsonl")


def test_a_path_the_exclude_file_names_is_ignored_with_no_tracked_change(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _commit(repo, "a.md", "first")
    vcs = VaultVcs(repo)
    exclude = vcs.local_exclude_path()
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("**/staged.jsonl\n", encoding="utf-8")

    assert vcs.is_ignored("topic/staged.jsonl")
    assert git_head_sha(repo) == head
    assert run_git(repo, "status", "--porcelain") == ""


def test_a_path_that_looks_like_an_option_is_asked_about_as_a_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    assert not VaultVcs(repo).is_ignored("--help")


def test_a_path_outside_the_repository_is_an_error_not_an_answer(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    with pytest.raises(GitError):
        VaultVcs(repo).is_ignored("../outside.md")


# --- read_blobs_at: many blobs, one process ----------------------------------------------


def _write_commit(repo: Path, files: dict[str, bytes]) -> str:
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        run_git(repo, "add", "--", name)
    run_git(repo, "commit", "-q", "-m", "files")
    return git_head_sha(repo)


def _processes(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    real_run = subprocess.run
    started: list[list[str]] = []

    def counting(command, **options):  # type: ignore[no-untyped-def]
        started.append(list(command))
        return real_run(command, **options)

    monkeypatch.setattr(subprocess, "run", counting)
    return started


def test_blobs_answer_in_request_order_from_one_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a/autonomy.json": b'{"state": "on"}\n', "b/autonomy.json": b"{}\n"})
    vcs = VaultVcs(repo)
    started = _processes(monkeypatch)

    answers = vcs.read_blobs_at(
        [("main", "b/autonomy.json"), ("main", "a/autonomy.json"), ("main", "b/autonomy.json")]
    )

    assert answers == ["{}\n", '{"state": "on"}\n', "{}\n"]
    assert len(started) == 1
    assert "cat-file" in started[0]


def test_a_missing_blob_is_none_and_the_others_still_answer(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a/autonomy.json": b"first\n", "c/autonomy.json": b"third\n"})

    answers = VaultVcs(repo).read_blobs_at(
        [("main", "a/autonomy.json"), ("main", "b/autonomy.json"), ("main", "c/autonomy.json")]
    )

    assert answers == ["first\n", None, "third\n"]


def test_a_missing_ref_is_none_not_an_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a/autonomy.json": b"x\n"})

    answers = VaultVcs(repo).read_blobs_at(
        [("nope", "a/autonomy.json"), ("main", "a/autonomy.json")]
    )

    assert answers == [None, "x\n"]


@pytest.mark.parametrize("path", ["t/binary.json", "t"])
def test_a_blob_that_is_not_utf8_text_and_a_folder_raise_value_error(
    tmp_path: Path, path: str
) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"t/binary.json": b"\xff\xfe\x00"})

    with pytest.raises(ValueError):
        VaultVcs(repo).read_blobs_at([("main", path)])


def test_no_request_starts_no_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a.md": b"x"})
    vcs = VaultVcs(repo)
    started = _processes(monkeypatch)

    assert vcs.read_blobs_at([]) == []
    assert started == []


def test_one_batch_reads_different_commits_of_the_same_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = _write_commit(repo, {"t/autonomy.json": b"one\n"})
    second = _write_commit(repo, {"t/autonomy.json": b"two\n"})

    answers = VaultVcs(repo).read_blobs_at(
        [(first, "t/autonomy.json"), (second, "t/autonomy.json")]
    )

    assert answers == ["one\n", "two\n"]


def test_an_empty_blob_is_the_empty_string_not_none(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"t/empty.json": b"", "t/next.json": b"next\n"})

    answers = VaultVcs(repo).read_blobs_at([("main", "t/empty.json"), ("main", "t/next.json")])

    assert answers == ["", "next\n"]


@pytest.mark.parametrize(
    "content",
    [
        b"caf\xc3\xa9 \xe6\x97\xa5\xe6\x9c\xac\n",
        b"windows\r\nline endings\r\n",
        b"a lone\rreturn\n",
        b"no final newline",
        b"\n\n\n",
        b"\xe6\x97\xa5\r\n" * 7,
    ],
)
def test_a_blob_reads_as_the_single_read_does_whatever_its_bytes_and_line_endings(
    tmp_path: Path, content: bytes
) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"t/one.json": content, "t/two.json": b"after\n"})
    vcs = VaultVcs(repo)

    batch = vcs.read_blobs_at(
        [("main", "t/one.json"), ("main", "t/two.json"), ("main", "t/gone.json")]
    )

    assert batch == [vcs.read_file_at("main", "t/one.json"), "after\n", None]


def test_a_blob_that_looks_like_the_next_header_does_not_end_the_read_early(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    lookalike = ("0" * 40 + " blob 3\n").encode()
    _write_commit(repo, {"t/one.json": b"x\r\n" + lookalike + b"tail\r\n", "t/two.json": b"y\n"})

    batch = VaultVcs(repo).read_blobs_at([("main", "t/one.json"), ("main", "t/two.json")])

    assert batch == ["x\n" + "0" * 40 + " blob 3\ntail\n", "y\n"]


def test_a_path_with_spaces_and_non_ascii_characters_is_asked_as_written(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    name = "sp ace/\u65e5\u672c/autonomy.json"
    _write_commit(repo, {name: b"ok\n"})

    assert VaultVcs(repo).read_blobs_at([("main", name)]) == ["ok\n"]


def test_a_request_holding_a_line_break_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a.md": b"x"})

    with pytest.raises(ValueError, match="line break"):
        VaultVcs(repo).read_blobs_at([("main", "a\nb.md")])


def test_the_batch_changes_nothing_in_the_repository(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _write_commit(repo, {"a.md": b"x"})
    before = run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain")

    VaultVcs(repo).read_blobs_at([("main", "a.md"), ("main", "b.md")])

    assert run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain") == before


def test_a_branch_with_no_upstream_reads_none_and_one_with_it_reads_its_commit(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    base = _commit(repo, "a.md", "first")
    assert VaultVcs(repo).upstream_sha("main") is None
    run_git(repo, "branch", "base")
    run_git(repo, "branch", "--set-upstream-to=base", "main")
    _commit(repo, "b.md", "second")

    assert VaultVcs(repo).upstream_sha("main") == base


def test_the_commits_beyond_a_base_are_listed_newest_first_and_the_base_is_not_one(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    base = _commit(repo, "a.md", "first")
    second = _commit(repo, "b.md", "second")
    third = _commit(repo, "c.md", "third")

    assert VaultVcs(repo).commits_beyond("main", base) == [third, second]
    assert VaultVcs(repo).commits_beyond("main", third) == []


def test_an_upstream_git_cannot_resolve_is_an_error_not_no_upstream(tmp_path: Path) -> None:
    not_a_repository = tmp_path / "plain"
    not_a_repository.mkdir()

    with pytest.raises(GitError, match="main's upstream"):
        VaultVcs(not_a_repository).upstream_sha("main")
