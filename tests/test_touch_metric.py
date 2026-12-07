"""The human-touch metric: touches per merged change, from forged histories and a real repository.

The pure computation is driven with hand-built rows (every shape of history the
definition has to settle); the I/O shell is driven against real git, including a
repository whose history cannot be read.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.operation_classes import (
    CommitOperation,
    InitOperation,
    MergeOperation,
    TransactionOperation,
    render_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.touch_metric import (
    Measured,
    Unavailable,
    compute_touch_metric,
    read_touch_metric,
    render_touch_metric,
)
from knotica.core.vcs import VaultVcs
from knotica.core.vcs_history import CommitRow
from support.vault import git_head_sha, run_git

A_PERSON = Principal("human", "owner", "cli")
A_WORKER = Principal("agent", "worker-7", "mcp")
A_GATE = Principal("gate", "candidate-gate", "loop")

# Decision, record: the two classes a touch is told apart by.
A_DECISION = TransactionOperation.WRITE_PAGE
A_RECORD = TransactionOperation.REPAIR


def _block(principal: Principal, operation: CommitOperation) -> str:
    return render_trailer_block(principal, operation) + "\n"


def _row(name: str, parents: tuple[str, ...] = (), trailers: str = "") -> CommitRow:
    return CommitRow(name, parents, trailers)


def _history(*rows: CommitRow) -> list[CommitRow]:
    """Rows newest first, as ``git log`` returns them, from rows given oldest first."""
    return list(reversed(rows))


def _measure(rows: list[CommitRow]) -> Measured:
    return compute_touch_metric(rows, rows[0].sha)


class TestWhatAMergedChangeIs:
    def test_each_commit_on_a_straight_line_is_one_change(self) -> None:
        rows = _history(
            _row("a", (), _block(A_PERSON, A_DECISION)),
            _row("b", ("a",), _block(A_PERSON, A_DECISION)),
            _row("c", ("b",), _block(A_PERSON, A_RECORD)),
        )

        assert _measure(rows) == Measured(touches=2, attributed=3, unattributed=0)

    def test_a_branch_merged_by_a_gate_counts_once_and_holds_its_commits(self) -> None:
        # Two decisions a person made on a branch, then a gate merged it: one
        # change, two touches, however many commits the branch holds.
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("base",), _block(A_PERSON, A_DECISION)),
            _row("side-2", ("side-1",), _block(A_PERSON, A_DECISION)),
            _row("merge", ("base", "side-2"), _block(A_GATE, MergeOperation.GATE_MERGE)),
        )

        assert _measure(rows) == Measured(touches=2, attributed=2, unattributed=0)

    def test_a_commit_already_on_the_line_is_not_counted_again_through_a_merge(self) -> None:
        # `shared` is on the main line and also an ancestor of the merged branch.
        rows = _history(
            _row("shared", (), _block(A_PERSON, A_DECISION)),
            _row("main-1", ("shared",), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("shared",), _block(A_PERSON, A_DECISION)),
            _row("merge", ("main-1", "side-1"), _block(A_GATE, MergeOperation.GATE_MERGE)),
        )

        assert _measure(rows) == Measured(touches=2, attributed=3, unattributed=0)

    def test_a_branch_merged_twice_is_held_by_the_first_merge_only(self) -> None:
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("base",), _block(A_PERSON, A_DECISION)),
            _row("merge-1", ("base", "side-1"), _block(A_GATE, MergeOperation.GATE_MERGE)),
            _row("merge-2", ("merge-1", "side-1"), _block(A_GATE, MergeOperation.GATE_MERGE)),
        )

        assert _measure(rows) == Measured(touches=1, attributed=3, unattributed=0)

    def test_a_history_that_stops_short_of_its_root_is_still_measured(self) -> None:
        rows = _history(_row("b", ("missing-parent",), _block(A_PERSON, A_DECISION)))

        assert _measure(rows) == Measured(touches=1, attributed=1, unattributed=0)


class TestWhatATouchIs:
    def test_initialization_is_attributed_and_not_a_touch(self) -> None:
        rows = _history(_row("init", (), _block(A_PERSON, InitOperation.VAULT_INIT)))

        assert _measure(rows) == Measured(touches=0, attributed=1, unattributed=0)

    def test_a_worker_decision_is_attributed_and_not_a_touch(self) -> None:
        rows = _history(_row("a", (), _block(A_WORKER, A_DECISION)))

        assert _measure(rows) == Measured(touches=0, attributed=1, unattributed=0)

    def test_a_person_recording_a_run_is_attributed_and_not_a_touch(self) -> None:
        rows = _history(_row("a", (), _block(A_PERSON, A_RECORD)))

        assert _measure(rows) == Measured(touches=0, attributed=1, unattributed=0)

    def test_a_person_promoting_a_branch_by_a_merge_is_a_touch(self) -> None:
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("merge", ("base",), _block(A_PERSON, MergeOperation.COMPILE_PROMOTE)),
        )

        assert _measure(rows) == Measured(touches=1, attributed=2, unattributed=0)

    def test_a_commit_inside_a_change_with_no_recorded_block_is_not_a_touch(self) -> None:
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("base",), ""),
            _row("merge", ("base", "side-1"), _block(A_GATE, MergeOperation.GATE_MERGE)),
        )

        assert _measure(rows) == Measured(touches=0, attributed=2, unattributed=0)


class TestWhatReadsAsUnattributed:
    @pytest.mark.parametrize(
        "trailers",
        [
            pytest.param("", id="no-trailers"),
            pytest.param(
                "Knotica-Principal-Kind: human\nKnotica-Principal-Id: owner\n", id="partial-block"
            ),
            pytest.param(
                "Knotica-Principal-Kind: wizard\n"
                "Knotica-Principal-Id: owner\n"
                "Knotica-Surface: cli\n"
                "Knotica-Operation: write-page\n",
                id="wrong-kind",
            ),
            pytest.param(
                "Knotica-Principal-Kind: human\n"
                "Knotica-Principal-Id: owner\n"
                "Knotica-Surface: toaster\n"
                "Knotica-Operation: write-page\n",
                id="wrong-surface",
            ),
            pytest.param(
                "Knotica-Principal-Kind: human\n"
                "Knotica-Principal-Id: owner\n"
                "Knotica-Surface: cli\n"
                "Knotica-Operation: made-up-operation\n",
                id="unknown-operation",
            ),
        ],
    )
    def test_a_change_without_a_complete_valid_block_is_unattributed(self, trailers: str) -> None:
        rows = _history(_row("a", (), trailers))

        assert _measure(rows) == Measured(touches=0, attributed=0, unattributed=1)

    def test_a_change_is_attributed_by_its_main_line_commit_not_by_a_side_commit(self) -> None:
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("base",), _block(A_PERSON, A_DECISION)),
            _row("merge", ("base", "side-1"), ""),
        )

        assert _measure(rows) == Measured(touches=0, attributed=1, unattributed=1)

    def test_an_unattributed_change_does_not_count_its_decisions(self) -> None:
        rows = _history(
            _row("base", (), _block(A_PERSON, A_RECORD)),
            _row("side-1", ("base",), _block(A_PERSON, A_DECISION)),
            _row("merge", ("base", "side-1"), ""),
        )

        assert _measure(rows) == Measured(touches=0, attributed=1, unattributed=1)


class TestTheRatio:
    def test_touches_per_change_divides_touches_by_attributed_changes(self) -> None:
        assert Measured(touches=2, attributed=3, unattributed=1).touches_per_change == (
            pytest.approx(2 / 3)
        )

    def test_touches_per_change_is_empty_when_no_change_is_attributed(self) -> None:
        assert Measured(touches=0, attributed=0, unattributed=4).touches_per_change is None

    def test_a_history_with_no_commits_measures_nothing(self) -> None:
        assert compute_touch_metric([], "no-tip") == Measured(0, 0, 0)


class TestRendering:
    def test_a_measured_ratio_names_its_counts(self) -> None:
        line = render_touch_metric(Measured(touches=2, attributed=3, unattributed=1))

        assert line == (
            "Human touches per merged change: 0.67 "
            "(2 touches over 3 attributed changes; 1 unattributed)"
        )

    def test_no_attributed_change_says_so_and_counts_the_rest(self) -> None:
        line = render_touch_metric(Measured(touches=0, attributed=0, unattributed=5))

        assert (
            line == "Human touches per merged change: no change is attributed yet (5 unattributed)"
        )

    def test_an_unreadable_history_says_so_without_the_reason(self) -> None:
        line = render_touch_metric(Unavailable("git exploded"))

        assert line == "Human touches per merged change: unavailable (history could not be read)"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, name: str, principal: Principal, operation: CommitOperation) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    run_git(repo, "add", "--", name)
    run_git(repo, "commit", "-q", "-m", f"change {name}", "-m", _block(principal, operation))
    return git_head_sha(repo)


class TestReadingARealHistory:
    def test_a_real_branch_merged_without_fast_forward_is_one_change(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        _commit(repo, "base.md", A_PERSON, InitOperation.VAULT_INIT)
        run_git(repo, "checkout", "-q", "-b", "side")
        _commit(repo, "one.md", A_PERSON, A_DECISION)
        _commit(repo, "two.md", A_PERSON, A_DECISION)
        run_git(repo, "checkout", "-q", "main")
        _commit(repo, "main.md", A_PERSON, A_RECORD)
        message = "merge side\n\n" + _block(A_GATE, MergeOperation.GATE_MERGE)
        run_git(repo, "merge", "-q", "--no-ff", "-m", message, "side")

        metric = read_touch_metric(VaultVcs(repo))

        assert metric == Measured(touches=2, attributed=3, unattributed=0)

    def test_a_history_made_by_hand_is_unattributed(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        (repo / "a.md").write_text("a", encoding="utf-8")
        run_git(repo, "add", "--", "a.md")
        run_git(repo, "commit", "-q", "-m", "by hand")

        assert read_touch_metric(VaultVcs(repo)) == Measured(0, 0, 1)

    def test_a_repository_with_no_commit_is_unavailable(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)

        metric = read_touch_metric(VaultVcs(repo))

        assert isinstance(metric, Unavailable)

    def test_a_directory_that_is_not_a_repository_is_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Pin discovery to the directory so no enclosing repository can answer.
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        plain = tmp_path / "plain"
        plain.mkdir()

        metric = read_touch_metric(VaultVcs(plain))

        assert isinstance(metric, Unavailable)

    def test_a_history_git_cannot_be_parsed_from_is_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _repo(tmp_path)
        _commit(repo, "a.md", A_PERSON, A_DECISION)
        vcs = VaultVcs(repo)

        def unparsable(ref: str) -> list[CommitRow]:
            raise ValueError("malformed history record")

        monkeypatch.setattr(vcs, "commit_rows", unparsable)

        assert read_touch_metric(vcs) == Unavailable("malformed history record")

    def test_a_git_that_cannot_run_is_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _repo(tmp_path)
        _commit(repo, "a.md", A_PERSON, A_DECISION)
        monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))

        assert isinstance(read_touch_metric(VaultVcs(repo)), Unavailable)
