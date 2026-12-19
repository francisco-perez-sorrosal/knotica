"""One read of a ref's activity: ``activity_rows`` against real git repositories.

Every parse runs on what git itself prints, so the format strings and the quoting of names are
checked against git, not against lines the test builds. Dates are set through the committer
environment variable, as a person's tool would, and compared with hand-computed instants.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import ActivityRow
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

BLOCK = render_trailer_block(TEST_PRINCIPAL, TransactionOperation.REPAIR)
#: 2026-03-01T12:00:00Z as seconds since the epoch.
NOON_UTC = 1772366400
AWKWARD_FOLDER = 'sp ace "quoted" é 日本'


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, relative: str, *messages: str) -> str:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(relative, encoding="utf-8")
    run_git(repo, "add", "--", relative)
    arguments = [part for message in messages for part in ("-m", message or "commit")]
    run_git(repo, "commit", "-q", *(arguments or ["-m", "commit"]))
    return git_head_sha(repo)


def _by_sha(repo: Path, ref: str = "main") -> dict[str, ActivityRow]:
    return {row.sha: row for row in VaultVcs(repo).activity_rows(ref)}


def _branch_and_merge(repo: Path, side_path: str, main_path: str) -> tuple[str, str, str]:
    """Fork, commit ``side_path`` on a branch and ``main_path`` on main, merge; return all three."""
    _commit(repo, "base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, side_path)
    run_git(repo, "checkout", "-q", "main")
    main = _commit(repo, main_path)
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    return side, main, git_head_sha(repo)


# --- what a row carries ----------------------------------------------------------------


def test_rows_are_newest_first_and_carry_the_commit_and_its_first_path_segments(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    first = _commit(repo, "alpha/deep/page.md")
    run_git(repo, "mv", "alpha/deep/page.md", "alpha/moved.md")
    (repo / "top.md").write_text("top", encoding="utf-8")
    run_git(repo, "add", "top.md")
    run_git(repo, "commit", "-q", "-m", "two changes")
    second = git_head_sha(repo)

    rows = VaultVcs(repo).activity_rows("main")

    assert [row.sha for row in rows] == [second, first]
    assert rows[0].touched == {b"alpha", b"top.md"}
    assert rows[1].touched == {b"alpha"}


def test_a_rename_counts_both_its_sides(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "old/page.md")
    (repo / "new").mkdir()
    run_git(repo, "mv", "old/page.md", "new/page.md")
    run_git(repo, "commit", "-q", "-m", "move")

    assert VaultVcs(repo).activity_rows("main")[0].touched == {b"old", b"new"}


def test_a_commit_that_changes_no_path_has_none(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", "empty")

    assert VaultVcs(repo).activity_rows("main")[0].touched == frozenset()


def test_the_trailer_text_is_the_trailer_paragraph_alone(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md", "subject", f"Body text.\n\n{BLOCK}")
    _commit(repo, "b.md", "subject", "A body that is not a trailer paragraph.")

    without, with_block = VaultVcs(repo).activity_rows("main")

    assert with_block.trailers.splitlines() == BLOCK.splitlines()
    assert without.trailers == ""


def test_the_trailer_separator_is_pinned_against_user_configuration(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    run_git(repo, "config", "trailer.separators", "=")
    _commit(repo, "a.md", "subject", BLOCK)

    assert VaultVcs(repo).activity_rows("main")[0].trailers.splitlines() == BLOCK.splitlines()


# --- the committer's date ---------------------------------------------------------------


def test_a_committer_date_is_seconds_since_the_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-01T12:00:00+0000")
    _commit(repo, "a.md")

    assert VaultVcs(repo).activity_rows("main")[0].committed_at == NOON_UTC


@pytest.mark.parametrize(
    "local_time",
    ["2026-03-01T21:00:00+0900", "2026-03-01T06:30:00-0530", "2026-03-01T12:00:00+0000"],
)
def test_one_instant_in_any_zone_reads_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_time: str
) -> None:
    repo = _repo(tmp_path)
    monkeypatch.setenv("GIT_COMMITTER_DATE", local_time)
    _commit(repo, "a.md")

    assert VaultVcs(repo).activity_rows("main")[0].committed_at == NOON_UTC


def test_the_committer_date_is_read_not_the_author_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2020-01-01T00:00:00+0000")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-01T12:00:00+0000")
    _commit(repo, "a.md")

    assert VaultVcs(repo).activity_rows("main")[0].committed_at == NOON_UTC


# --- merges -----------------------------------------------------------------------------


def test_the_change_of_a_merge_is_taken_against_its_first_parent(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    side, main, merge = _branch_and_merge(repo, "side/page.md", "main/page.md")

    rows = _by_sha(repo)

    assert rows[merge].touched == {b"side"}
    assert rows[side].touched == {b"side"}
    assert rows[main].touched == {b"main"}


def test_a_merged_branchs_own_commits_are_rows(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    side, main, merge = _branch_and_merge(repo, "side/page.md", "main/page.md")

    assert set(_by_sha(repo)) >= {side, main, merge}
    assert len(VaultVcs(repo).activity_rows("main")) == 4


def test_a_merge_that_changes_nothing_has_no_names(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "same.md")
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, "same.md", "same file on main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    assert VaultVcs(repo).activity_rows("main")[0].touched == frozenset()


def test_every_merge_of_a_history_gets_its_own_change(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md")
    merges = []
    for name in ("one", "two"):
        run_git(repo, "checkout", "-q", "-b", name)
        _commit(repo, f"{name}/page.md")
        run_git(repo, "checkout", "-q", "main")
        _commit(repo, f"main-{name}.md")
        run_git(repo, "merge", "-q", "--no-ff", "-m", f"merge {name}", name)
        merges.append(git_head_sha(repo))

    rows = _by_sha(repo)

    assert [rows[sha].touched for sha in merges] == [{b"one"}, {b"two"}]


# --- names git quotes, read back as the bytes it stored ----------------------------------


def test_a_path_with_a_space_a_quote_and_a_non_ascii_name_reads_back_as_its_bytes(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    sha = _commit(repo, f"{AWKWARD_FOLDER}/page.md")

    assert _by_sha(repo)[sha].touched == {os.fsencode(AWKWARD_FOLDER)}


def test_the_same_name_reads_back_through_a_merge(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    *_, merge = _branch_and_merge(repo, f"{AWKWARD_FOLDER}/page.md", "main/page.md")

    assert _by_sha(repo)[merge].touched == {os.fsencode(AWKWARD_FOLDER)}


def test_a_name_holding_a_backslash_a_tab_and_a_newline_reads_back_whole(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    folder = "back\\slash\ttab\nline"
    sha = _commit(repo, f"{folder}/page.md")

    assert _by_sha(repo)[sha].touched == {os.fsencode(folder)}


def test_a_name_that_is_not_utf8_reads_back_as_the_bytes_git_stored(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md")
    raw = b"caf\xe9"
    blob = run_git(repo, "rev-parse", "HEAD:base.md")
    try:
        run_git(
            repo,
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob.strip()},{os.fsdecode(raw)}/page.md",
        )
    except RuntimeError:
        pytest.skip("this filesystem or git refuses a name that is not UTF-8")
    run_git(repo, "commit", "-q", "-m", "raw name")

    assert VaultVcs(repo).activity_rows("main")[0].touched == {raw}


# --- the number of git processes, and what they are told ----------------------------------


def _count_git(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Record the environment of every process the code under test starts from here on."""
    real_run = subprocess.run
    environments: list[dict[str, str]] = []

    def counting(command, **options):  # type: ignore[no-untyped-def]
        environments.append(options.get("env") or {})
        return real_run(command, **options)

    monkeypatch.setattr(subprocess, "run", counting)
    return environments


def test_a_history_without_a_merge_costs_one_git_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    for index in range(5):
        _commit(repo, f"topic-{index}/page.md")
    vcs = VaultVcs(repo)
    started = _count_git(monkeypatch)

    vcs.activity_rows("main")

    assert len(started) == 1


def test_a_history_with_merges_costs_two_git_processes_however_many_merges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "base.md")
    for index in range(4):
        run_git(repo, "checkout", "-q", "-b", f"side-{index}")
        _commit(repo, f"side-{index}/page.md")
        run_git(repo, "checkout", "-q", "main")
        _commit(repo, f"main-{index}.md")
        run_git(repo, "merge", "-q", "--no-ff", "-m", f"merge {index}", f"side-{index}")
    vcs = VaultVcs(repo)
    started = _count_git(monkeypatch)

    vcs.activity_rows("main")

    assert len(started) == 2


def test_the_read_takes_no_optional_locks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    _branch_and_merge(repo, "side/page.md", "main/page.md")
    vcs = VaultVcs(repo)
    started = _count_git(monkeypatch)

    vcs.activity_rows("main")

    assert [env.get("GIT_OPTIONAL_LOCKS") for env in started] == ["0", "0"]


def test_the_read_changes_nothing_in_the_repository(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _branch_and_merge(repo, "side/page.md", "main/page.md")
    before = run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain")

    VaultVcs(repo).activity_rows("main")

    assert run_git(repo, "for-each-ref") + run_git(repo, "status", "--porcelain") == before


# --- what it refuses ----------------------------------------------------------------------


def test_a_missing_ref_raises_the_git_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")

    with pytest.raises(GitError, match="bad revision"):
        VaultVcs(repo).activity_rows("no-such-ref")


def _forged(repo: Path, monkeypatch: pytest.MonkeyPatch, stdout: str) -> VaultVcs:
    vcs = VaultVcs(repo)
    real_run = vcs._run

    def forged(arguments, **options):  # type: ignore[no-untyped-def]
        result = real_run(arguments, **options)
        result.stdout = stdout
        return result

    monkeypatch.setattr(vcs, "_run", forged)
    return vcs


@pytest.mark.parametrize(
    "stdout",
    [
        "\x1eabc\x1fonly-two-fields\x1e\n",
        "\x1eabc\x1fnot-a-number\x1fparent\x1f\x1f\n\nname\n",
    ],
    ids=["too few fields", "date that is not a number"],
)
def test_a_record_that_does_not_parse_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: str
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")

    with pytest.raises(ValueError):
        _forged(repo, monkeypatch, stdout).activity_rows("main")


def test_a_malformed_quoted_name_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")
    record = '\x1eabc\x1f1\x1f\x1f\x1f\n\n"unterminated\n'

    with pytest.raises(ValueError, match="malformed quoted name"):
        _forged(repo, monkeypatch, record).activity_rows("main")


def test_a_merge_record_for_a_commit_nobody_asked_about_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _branch_and_merge(repo, "side/page.md", "main/page.md")
    vcs = VaultVcs(repo)
    real_run: Callable[..., object] = vcs._run

    def forged(arguments, **options):  # type: ignore[no-untyped-def]
        result = real_run(arguments, **options)
        if "diff-tree" in arguments:
            result.stdout = "\x1e" + "0" * 40 + "\nname\n"  # type: ignore[attr-defined]
        return result

    monkeypatch.setattr(vcs, "_run", forged)

    with pytest.raises(ValueError, match="malformed merge change"):
        vcs.activity_rows("main")


# --- history_rows: the same read, keeping full paths and parents, in topological order ------


def test_a_history_row_keeps_the_full_paths_a_commit_changed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    sha = _commit(repo, "alpha/deep/page.md")

    row = VaultVcs(repo).history_rows("main")[0]

    assert (row.sha, row.parents) == (sha, ())
    assert row.paths == {b"alpha/deep/page.md"}


def test_a_history_row_carries_the_committer_time_and_the_trailer_paragraph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-01T12:00:00+0000")
    _commit(repo, "a.md", f"subject\n\n{BLOCK}")

    row = VaultVcs(repo).history_rows("main")[0]

    assert row.committed_at == NOON_UTC
    assert row.trailers.splitlines() == BLOCK.splitlines()


def test_a_rename_lists_both_full_paths(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "old/page.md")
    (repo / "new").mkdir()
    run_git(repo, "mv", "old/page.md", "new/page.md")
    run_git(repo, "commit", "-q", "-m", "move")

    assert VaultVcs(repo).history_rows("main")[0].paths == {b"old/page.md", b"new/page.md"}


def test_a_merge_row_names_both_parents_and_the_full_paths_against_the_first(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    side, main, merge = _branch_and_merge(repo, "side/deep/page.md", "main/page.md")

    rows = {row.sha: row for row in VaultVcs(repo).history_rows("main")}

    assert rows[merge].parents == (main, side)
    assert rows[merge].paths == {b"side/deep/page.md"}
    assert rows[side].paths == {b"side/deep/page.md"}


def test_a_full_path_with_awkward_characters_reads_back_as_the_bytes_git_stored(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, f"{AWKWARD_FOLDER}/page.md")

    row = VaultVcs(repo).history_rows("main")[0]

    assert row.paths == {os.fsencode(f"{AWKWARD_FOLDER}/page.md")}


def test_no_row_precedes_a_commit_that_has_it_as_a_parent_whatever_the_dates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    for day, name in ((9, "base.md"), (1, "old-clock-one.md"), (5, "old-clock-two.md")):
        monkeypatch.setenv("GIT_COMMITTER_DATE", f"2026-03-0{day}T12:00:00+0000")
        _commit(repo, name)
    run_git(repo, "checkout", "-q", "-b", "side", "HEAD~1")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-02T12:00:00+0000")
    _commit(repo, "side.md")
    run_git(repo, "checkout", "-q", "main")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-03T12:00:00+0000")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    rows = VaultVcs(repo).history_rows("main")

    position = {row.sha: index for index, row in enumerate(rows)}
    assert all(position[parent] > position[row.sha] for row in rows for parent in row.parents)


def test_the_activity_rows_are_the_first_segments_of_the_history_rows(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _branch_and_merge(repo, "side/deep/page.md", "main/page.md")
    vcs = VaultVcs(repo)

    history = {row.sha: row for row in vcs.history_rows("main")}
    activity = {row.sha: row for row in vcs.activity_rows("main")}

    assert set(activity) == set(history)
    for sha, row in activity.items():
        assert row.touched == {path.split(b"/", 1)[0] for path in history[sha].paths}
        assert (row.committed_at, row.trailers) == (
            history[sha].committed_at,
            history[sha].trailers,
        )


def test_the_history_read_costs_one_process_and_a_second_only_for_merges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a/page.md")
    vcs = VaultVcs(repo)
    started = _count_git(monkeypatch)
    vcs.history_rows("main")
    assert len(started) == 1

    _branch_and_merge(repo, "side/page.md", "main/page.md")
    started.clear()
    vcs.history_rows("main")

    assert len(started) == 2


def test_a_missing_ref_raises_the_git_error_for_the_history_read(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "a.md")

    with pytest.raises(GitError):
        VaultVcs(repo).history_rows("nope")
