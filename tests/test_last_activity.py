"""When a vault and its topics were last touched, by kind of author.

The fold is tested on rows built by hand, the read on real git repositories whose commits carry
trailer blocks and committer dates set the way a person's tool would set them. Every expected
time is a hand computation in UTC, written as the string a surface renders.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest

from knotica.core import last_activity
from knotica.core.last_activity import (
    AUTHOR_KINDS,
    ActivityRead,
    ActivityUnavailable,
    AuthorKind,
    Times,
    fold_activity,
    read_last_activity,
)
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import ActivityRow
from support.vault import run_git

#: 2026-03-01T12:00:00Z as seconds since the epoch; the rows below are offsets from it.
NOON_UTC = 1772366400
NOON = "2026-03-01T12:00:00Z"
NO_TIMES: dict[AuthorKind, str | None] = dict.fromkeys(AUTHOR_KINDS)


def _block(kind: PrincipalKind) -> str:
    return render_trailer_block(Principal(kind, f"{kind}-id", "cli"), TransactionOperation.REPAIR)


def _row(
    seconds: int, kind: AuthorKind, *touched: bytes, trailers: str | None = None
) -> ActivityRow:
    if trailers is None:
        trailers = "" if kind == "unattributed" else _block(kind)
    return ActivityRow(f"sha-{seconds}-{kind}", seconds, trailers, frozenset(touched))


def _times(**given: str) -> dict[AuthorKind, str | None]:
    """A total expectation: the kinds named, the rest null."""
    return {**NO_TIMES, **given}  # type: ignore[arg-type]


# --- the kinds ----------------------------------------------------------------------------


def test_the_kinds_are_the_four_principal_kinds_and_unattributed() -> None:
    assert AUTHOR_KINDS == ("human", "agent", "gate", "policy", "unattributed")
    assert AUTHOR_KINDS == get_args(AuthorKind)
    assert set(AUTHOR_KINDS) - {"unattributed"} == set(get_args(PrincipalKind))


def test_times_is_total_over_the_kinds() -> None:
    assert tuple(Times.of({}).by_kind) == AUTHOR_KINDS
    assert Times.of({}).rendered() == NO_TIMES


@pytest.mark.parametrize("kinds", [(), ("human",), ("human", "agent", "gate", "policy")])
def test_times_refuses_a_mapping_that_misses_a_kind(kinds: tuple[AuthorKind, ...]) -> None:
    with pytest.raises(ValueError, match="cover exactly"):
        Times({kind: None for kind in kinds})


def test_times_refuses_a_kind_it_does_not_know() -> None:
    with pytest.raises(ValueError, match="cover exactly"):
        Times({**dict.fromkeys(AUTHOR_KINDS), "robot": None})  # type: ignore[dict-item]


def test_times_cannot_be_changed_after_it_is_built() -> None:
    source: dict[AuthorKind, datetime | None] = dict.fromkeys(AUTHOR_KINDS)
    times = Times(source)
    source["human"] = datetime.fromtimestamp(NOON_UTC, tz=UTC)

    assert times.rendered() == NO_TIMES
    with pytest.raises(TypeError):
        times.by_kind["human"] = None  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        times.by_kind = {}  # type: ignore[misc]


def test_a_time_renders_in_utc_to_the_second() -> None:
    zero = Times.of({"human": datetime.fromtimestamp(0, tz=UTC)})
    last_second = Times.of({"agent": datetime.fromtimestamp(NOON_UTC + 86_399, tz=UTC)})

    assert zero.rendered() == _times(human="1970-01-01T00:00:00Z")
    assert last_second.rendered() == _times(agent="2026-03-02T11:59:59Z")


# --- the fold: which commit is newest, and of which kind ----------------------------------


def test_each_kind_reads_its_own_newest_commit() -> None:
    rows = [
        _row(NOON_UTC + 5, "human"),
        _row(NOON_UTC + 90, "agent"),
        _row(NOON_UTC + 3_600, "gate"),
        _row(NOON_UTC + 86_400, "policy"),
        _row(NOON_UTC - 60, "unattributed"),
    ]

    read = fold_activity(rows, [])

    assert read.vault.rendered() == {
        "human": "2026-03-01T12:00:05Z",
        "agent": "2026-03-01T12:01:30Z",
        "gate": "2026-03-01T13:00:00Z",
        "policy": "2026-03-02T12:00:00Z",
        "unattributed": "2026-03-01T11:59:00Z",
    }


def test_newest_is_the_greatest_date_not_the_last_row() -> None:
    rows = [
        _row(NOON_UTC + 100, "human"),
        _row(NOON_UTC + 900, "human"),
        _row(NOON_UTC + 300, "human"),
        _row(NOON_UTC + 100, "agent"),
    ]

    forward = fold_activity(rows, []).vault.rendered()
    backward = fold_activity(rows[::-1], []).vault.rendered()

    assert forward == backward == _times(human="2026-03-01T12:15:00Z", agent="2026-03-01T12:01:40Z")


def test_a_kind_with_no_commit_is_null() -> None:
    read = fold_activity([_row(NOON_UTC, "agent")], [])

    assert read.vault.rendered() == _times(agent=NOON)


def test_no_commit_at_all_leaves_every_kind_null() -> None:
    read = fold_activity([], ["alpha"])

    assert read.vault.rendered() == NO_TIMES
    assert read.topics["alpha"].rendered() == NO_TIMES


# --- the fold: a trailer block that is not complete ---------------------------------------


def _without_line(block: str, key: str) -> str:
    return "\n".join(line for line in block.splitlines() if not line.startswith(f"{key}:"))


@pytest.mark.parametrize(
    "trailers",
    [
        "",
        "Signed-off-by: someone",
        _without_line(_block("human"), "Knotica-Operation"),
        _without_line(_block("human"), "Knotica-Principal-Id"),
        _block("human") + "\n" + _block("agent"),
        _block("human").replace("human", "robot", 1),
        _block("human").replace("repair", "not-an-operation"),
    ],
    ids=[
        "none",
        "other trailer",
        "no operation",
        "no id",
        "forged second block",
        "bad kind",
        "bad op",
    ],
)
def test_a_trailer_block_that_is_not_complete_and_valid_is_unattributed(trailers: str) -> None:
    read = fold_activity([_row(NOON_UTC, "unattributed", trailers=trailers)], [])

    assert read.vault.rendered() == _times(unattributed=NOON)


def test_a_complete_block_is_read_as_the_kind_it_names() -> None:
    read = fold_activity([_row(NOON_UTC, "policy")], [])

    assert read.vault.rendered() == _times(policy=NOON)


# --- the fold: what a topic counts --------------------------------------------------------


def test_a_topic_counts_only_the_commits_that_touch_its_folder() -> None:
    rows = [
        _row(NOON_UTC + 10, "human", b"alpha"),
        _row(NOON_UTC + 20, "human", b"beta"),
        _row(NOON_UTC + 30, "agent", b"beta", b"alpha"),
        _row(NOON_UTC + 40, "gate", b"index.md"),
    ]

    read = fold_activity(rows, ["alpha", "beta"])

    assert read.topics["alpha"].rendered() == _times(
        human="2026-03-01T12:00:10Z", agent="2026-03-01T12:00:30Z"
    )
    assert read.topics["beta"].rendered() == _times(
        human="2026-03-01T12:00:20Z", agent="2026-03-01T12:00:30Z"
    )
    assert read.vault.rendered()["gate"] == "2026-03-01T12:00:40Z"


def test_a_topic_is_matched_on_the_whole_segment() -> None:
    rows = [_row(NOON_UTC, "human", b"td-096", b"td-09x")]

    read = fold_activity(rows, ["td-09", "td-096"])

    assert read.topics["td-09"].rendered() == NO_TIMES
    assert read.topics["td-096"].rendered() == _times(human=NOON)


def test_a_topic_no_commit_touched_is_still_in_the_answer_in_the_order_asked() -> None:
    read = fold_activity([_row(NOON_UTC, "human", b"alpha")], ["zeta", "alpha", "mid"])

    assert list(read.topics) == ["zeta", "alpha", "mid"]
    assert read.topics["zeta"].rendered() == NO_TIMES


def test_a_name_that_is_not_utf8_is_matched_as_the_bytes_git_stored() -> None:
    odd = os.fsdecode(b"caf\xe9")
    rows = [_row(NOON_UTC, "human", b"caf\xe9"), _row(NOON_UTC + 1, "agent", b"caf\xc3\xa9")]

    read = fold_activity(rows, [odd, "café"])

    assert read.topics[odd].rendered() == _times(human=NOON)
    assert read.topics["café"].rendered() == _times(agent="2026-03-01T12:00:01Z")


def test_a_name_in_history_that_no_topic_has_is_ignored_whatever_its_bytes() -> None:
    rows = [_row(NOON_UTC, "human", b"\xff\xfe", b"\x00odd")]

    read = fold_activity(rows, ["alpha"])

    assert read.topics["alpha"].rendered() == NO_TIMES
    assert read.vault.rendered() == _times(human=NOON)


def test_the_fold_keeps_nothing_between_calls() -> None:
    rows = [_row(NOON_UTC, "human", b"alpha")]

    assert fold_activity(rows, ["alpha"]) == fold_activity(rows, ["alpha"])
    assert fold_activity([], ["alpha"]).topics["alpha"].rendered() == NO_TIMES


# --- the read, against real repositories --------------------------------------------------


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    relative: str,
    when: str,
    kind: PrincipalKind | None = None,
    message: str = "change",
) -> None:
    monkeypatch.setenv("GIT_COMMITTER_DATE", when)
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{relative} {when}", encoding="utf-8")
    run_git(repo, "add", "--", relative)
    body = message if kind is None else f"{message}\n\n{_block(kind)}"
    run_git(repo, "commit", "-q", "-m", body)


def _read(repo: Path, topics: list[str]) -> ActivityRead:
    read = read_last_activity(VaultVcs(repo), topics)
    assert isinstance(read, ActivityRead)
    return read


def test_the_vault_reads_each_kinds_newest_commit_across_zones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T21:00:00+0900", "human")
    _commit(repo, monkeypatch, "a/y.md", "2026-03-01T06:30:00-0530", "agent")
    _commit(repo, monkeypatch, "b/z.md", "2026-03-02T09:30:15+0900", "human")
    _commit(repo, monkeypatch, "b/w.md", "2026-03-02T00:00:00+0000", "gate")
    _commit(repo, monkeypatch, "b/v.md", "2026-03-02T00:00:01+0000", "policy")

    assert _read(repo, ["a", "b"]).vault.rendered() == _times(
        human="2026-03-02T00:30:15Z",
        agent=NOON,
        gate="2026-03-02T00:00:00Z",
        policy="2026-03-02T00:00:01Z",
    )


def test_a_commit_with_no_block_and_one_with_an_incomplete_block_are_unattributed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000")
    incomplete = _without_line(_block("human"), "Knotica-Operation")
    _commit(repo, monkeypatch, "a/y.md", "2026-03-01T11:00:00+0000", message=f"s\n\n{incomplete}")

    assert _read(repo, ["a"]).vault.rendered() == _times(unattributed="2026-03-01T11:00:00Z")


def test_a_topic_counts_only_the_commits_that_touch_its_folder_in_a_real_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")
    _commit(repo, monkeypatch, "b/y.md", "2026-03-01T11:00:00+0000", "human")
    _commit(repo, monkeypatch, "index.md", "2026-03-01T12:00:00+0000", "gate")
    _commit(repo, monkeypatch, "a/deep/z.md", "2026-03-01T09:00:00+0000", "agent")

    read = _read(repo, ["a", "b", "c"])

    assert read.topics["a"].rendered() == _times(
        human="2026-03-01T10:00:00Z", agent="2026-03-01T09:00:00Z"
    )
    assert read.topics["b"].rendered() == _times(human="2026-03-01T11:00:00Z")
    assert read.topics["c"].rendered() == NO_TIMES
    assert read.vault.rendered()["gate"] == NOON


def test_a_gates_merge_counts_for_the_topic_its_branch_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "base.md", "2026-03-01T08:00:00+0000", "human")
    run_git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, monkeypatch, "a/page.md", "2026-03-01T09:00:00+0000", "agent")
    run_git(repo, "checkout", "-q", "main")
    _commit(repo, monkeypatch, "b/page.md", "2026-03-01T10:00:00+0000", "human")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-01T13:00:00+0000")
    run_git(repo, "merge", "-q", "--no-ff", "-m", f"merge\n\n{_block('gate')}", "side")

    read = _read(repo, ["a", "b"])

    assert read.topics["a"].rendered() == _times(
        agent="2026-03-01T09:00:00Z", gate="2026-03-01T13:00:00Z"
    )
    assert read.topics["b"].rendered() == _times(human="2026-03-01T10:00:00Z")


def test_newest_is_the_greatest_date_when_history_order_disagrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-05T00:00:00+0000", "human")
    _commit(repo, monkeypatch, "a/y.md", "2026-03-01T00:00:00+0000", "human")

    assert _read(repo, ["a"]).topics["a"].rendered() == _times(human="2026-03-05T00:00:00Z")


def test_only_the_default_branch_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")
    run_git(repo, "checkout", "-q", "-b", "elsewhere")
    _commit(repo, monkeypatch, "a/y.md", "2026-03-09T10:00:00+0000", "agent")

    read = _read(repo, ["a"])

    assert read.vault.rendered() == _times(human="2026-03-01T10:00:00Z")


def test_a_folder_whose_name_is_not_utf8_is_read_and_matched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")
    odd = os.fsdecode(b"caf\xe9")
    blob = run_git(repo, "hash-object", "-w", "--no-filters", "a/x.md").strip()
    run_git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{odd}/page.md")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-03-02T10:00:00+0000")
    run_git(repo, "commit", "-q", "-m", f"odd\n\n{_block('agent')}")

    read = _read(repo, ["a", odd])

    assert read.topics[odd].rendered() == _times(agent="2026-03-02T10:00:00Z")
    assert read.topics["a"].rendered() == _times(human="2026-03-01T10:00:00Z")


# --- a history that cannot be read --------------------------------------------------------


def test_a_directory_that_is_not_a_repository_is_unavailable(tmp_path: Path) -> None:
    assert read_last_activity(VaultVcs(tmp_path), ["a"]) == ActivityUnavailable()


def test_a_repository_with_no_commit_is_unavailable(tmp_path: Path) -> None:
    assert read_last_activity(VaultVcs(_repo(tmp_path)), ["a"]) == ActivityUnavailable()


def test_a_directory_that_is_gone_is_unavailable(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    vcs = VaultVcs(vault)
    vault.rmdir()

    assert read_last_activity(vcs, ["a"]) == ActivityUnavailable()


def test_a_damaged_repository_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")
    root = run_git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
    loose = repo / ".git" / "objects" / root[:2] / root[2:]
    loose.chmod(0o600)
    loose.unlink()

    assert read_last_activity(VaultVcs(repo), ["a"]) == ActivityUnavailable()


@pytest.mark.parametrize(
    "failure",
    [
        GitError("git failed"),
        PermissionError("denied"),
        FileNotFoundError("git is not installed"),
        ValueError("output did not split into records"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        subprocess.TimeoutExpired("git", 30),
    ],
    ids=lambda failure: type(failure).__name__,
)
def test_an_operating_system_or_git_failure_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")

    def fail(self: VaultVcs, ref: str) -> list[ActivityRow]:
        raise failure

    monkeypatch.setattr(VaultVcs, "activity_rows", fail)

    assert read_last_activity(VaultVcs(repo), ["a"]) == ActivityUnavailable()


def test_a_failure_to_find_the_default_branch_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_branch(self: VaultVcs) -> str:
        raise GitError("could not determine the vault's default branch")

    monkeypatch.setattr(VaultVcs, "default_branch", no_branch)

    assert read_last_activity(VaultVcs(_repo(tmp_path)), ["a"]) == ActivityUnavailable()


def test_a_programming_error_is_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _commit(repo, monkeypatch, "a/x.md", "2026-03-01T10:00:00+0000", "human")

    def broken(self: VaultVcs, ref: str) -> list[ActivityRow]:
        raise TypeError("a bug")

    monkeypatch.setattr(VaultVcs, "activity_rows", broken)

    with pytest.raises(TypeError):
        read_last_activity(VaultVcs(repo), ["a"])


# --- what the module may reach ------------------------------------------------------------

ALLOWED_KNOTICA_IMPORTS = {
    "knotica.core.operation_classes",
    "knotica.core.principal",
    "knotica.core.vcs",
    "knotica.core.vcs_history",
}


def test_the_module_imports_the_standard_library_and_the_history_and_trailer_readers() -> None:
    tree = ast.parse(inspect.getsource(last_activity))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}

    assert {name for name in imported if name.split(".")[0] == "knotica"} == ALLOWED_KNOTICA_IMPORTS
