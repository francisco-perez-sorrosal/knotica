"""The health checks that read the vault's own checkout, floor, journal and work in flight."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from knotica.core import branch_namespaces as names
from knotica.core import format_level
from knotica.core.progress_journal import journal_path
from knotica.core.session.health import (
    PERSON_FIX_OPENING,
    CheckResult,
    Failing,
    HealthUnreadable,
    Ok,
    check_all,
    check_local,
)
from knotica.core.session.work_item import CLEARED_BY, CheckId
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"
ANOTHER_TOPIC = "second-topic"
FIRST_SIX = tuple(CheckId)[:6]


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


def results_of(vault: Path) -> tuple[CheckResult, ...]:
    answer = check_local(LocalFSStore(vault), VaultVcs(vault), TOPIC)
    assert not isinstance(answer, HealthUnreadable), answer
    return answer


def failing_checks(vault: Path) -> list[CheckId]:
    return [result.check for result in results_of(vault) if isinstance(result, Failing)]


def only_failure(vault: Path) -> Failing:
    failures = [result for result in results_of(vault) if isinstance(result, Failing)]
    assert len(failures) == 1, failures
    return failures[0]


def commit_file(vault: Path, rel_path: str, content: bytes) -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    run_git(vault, "add", rel_path)
    run_git(vault, "commit", "-q", "-m", f"set {rel_path}")


def keep_refused_work(vault: Path, item: str, *, root: Callable[..., str]) -> str:
    """Branch of one commit not on the default branch, renamed for the tip it holds."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "switch", "-q", "-c", f"scratch-{item}")
    commit_file(vault, f"{TOPIC}/rework-{item}.md", f"{item}\n".encode())
    tip = run_git(vault, "rev-parse", "HEAD").strip()
    run_git(vault, "switch", "-q", default)
    kept = root(TOPIC, item, tip)
    run_git(vault, "branch", "-m", f"scratch-{item}", kept)
    return kept


def stop_a_merge_on_the_schema(vault: Path) -> None:
    """A merge that stops on a conflict in the vault's own ``SCHEMA.md``, not a file of the topic."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "switch", "-q", "-c", "theirs")
    commit_file(vault, "SCHEMA.md", b"Theirs.\n")
    run_git(vault, "switch", "-q", default)
    commit_file(vault, "SCHEMA.md", b"Ours.\n")
    stopped = subprocess.run(
        ["git", "-C", str(vault), "merge", "-q", "theirs"], capture_output=True, check=False
    )
    assert stopped.returncode != 0, "the merge was meant to stop on its conflict"


# ---------------------------------------------------------------------------
# The clean vault, and the shape of a result
# ---------------------------------------------------------------------------


def test_a_clean_vault_answers_checks_one_to_six_ok_in_the_list_order(vault: Path) -> None:
    assert results_of(vault) == tuple(Ok(check) for check in FIRST_SIX)


def test_a_failing_check_names_who_clears_it_from_the_table() -> None:
    failing = Failing(CheckId.BELOW_WRITER_FLOOR, "m", f"{PERSON_FIX_OPENING}x.")

    assert failing.cleared_by == CLEARED_BY[CheckId.BELOW_WRITER_FLOOR] == "human"


@pytest.mark.parametrize(
    "build",
    [
        lambda: Failing(CheckId.OFF_DEFAULT_BRANCH, "", "fix"),
        lambda: Failing(CheckId.OFF_DEFAULT_BRANCH, "message", ""),
        lambda: Failing(CheckId.UNCOMMITTED_CHANGES, "message", "fix", count=0),
        lambda: Failing(CheckId.CANARY_ALARM, "message", "Ask a person to look."),
    ],
    ids=["no-message", "no-fix", "count-below-one", "person-only-fix-not-worded-as-a-person's"],
)
def test_a_failing_check_that_states_no_condition_no_fix_or_a_wrong_fix_cannot_be_built(
    build: Callable[[], Failing],
) -> None:
    with pytest.raises(ValueError):
        build()


# ---------------------------------------------------------------------------
# One vault per condition: only that check fails, in its place
# ---------------------------------------------------------------------------


def test_a_checkout_on_another_branch_fails_only_check_one(vault: Path) -> None:
    run_git(vault, "switch", "-q", "-c", "elsewhere")

    failure = only_failure(vault)

    assert failure.check is CheckId.OFF_DEFAULT_BRANCH
    assert "'elsewhere'" in failure.message
    assert failure.cleared_by == "anyone"


def test_a_detached_checkout_fails_check_one_and_names_no_branch(vault: Path) -> None:
    run_git(vault, "switch", "-q", "--detach")

    failure = only_failure(vault)

    assert failure.check is CheckId.OFF_DEFAULT_BRANCH
    assert "detached" in failure.message


def test_a_merge_stopped_on_a_conflict_fails_only_check_two(vault: Path) -> None:
    stop_a_merge_on_the_schema(vault)

    failure = only_failure(vault)

    assert failure.check is CheckId.MERGE_IN_PROGRESS
    assert failure.cleared_by == "anyone"
    assert "1 file(s) are unmerged" in failure.message


def test_an_uncommitted_page_of_the_topic_fails_only_check_three_with_its_count(
    vault: Path,
) -> None:
    (vault / TOPIC / "draft.md").write_text("Not committed.\n", encoding="utf-8")

    failure = only_failure(vault)

    assert failure.check is CheckId.UNCOMMITTED_CHANGES
    assert failure.count == 1
    assert failure.paths == (f"{TOPIC}/draft.md",)


def test_check_three_lists_the_first_ten_paths_sorted_and_counts_all(vault: Path) -> None:
    for number in (12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1):
        (vault / TOPIC / f"draft-{number:02d}.md").write_text("x\n", encoding="utf-8")

    failure = only_failure(vault)

    assert failure.count == 12
    assert failure.paths == tuple(f"{TOPIC}/draft-{number:02d}.md" for number in range(1, 11))


def test_a_change_of_another_topic_and_an_ignored_file_leave_check_three_ok(vault: Path) -> None:
    (vault / ANOTHER_TOPIC).mkdir()
    (vault / ANOTHER_TOPIC / "page.md").write_text("Another topic.\n", encoding="utf-8")
    (vault / TOPIC / ".obsidian").mkdir()
    (vault / TOPIC / ".obsidian" / "workspace.json").write_text("{}\n", encoding="utf-8")

    assert failing_checks(vault) == []


def test_a_floor_above_the_build_fails_only_check_four_as_a_persons_act(vault: Path) -> None:
    above = int(format_level.FORMAT_LEVEL) + 1
    commit_file(vault, ".knotica/format.json", json.dumps({"writer_floor": above}).encode())

    failure = only_failure(vault)

    assert failure.check is CheckId.BELOW_WRITER_FLOOR
    assert failure.cleared_by == "human"
    assert failure.fix.startswith(PERSON_FIX_OPENING)
    assert f"writer floor is {above}" in failure.message


def test_a_format_record_that_cannot_be_read_fails_check_four(vault: Path) -> None:
    commit_file(vault, ".knotica/format.json", b"not json")

    failure = only_failure(vault)

    assert failure.check is CheckId.BELOW_WRITER_FLOOR
    assert "cannot be read" in failure.message


def test_a_vault_with_no_format_record_admits_the_build(vault: Path) -> None:
    run_git(vault, "rm", "-q", "-f", ".knotica/format.json")
    run_git(vault, "commit", "-q", "-m", "no record")

    assert failing_checks(vault) == []


def test_a_journal_that_is_not_utf8_fails_only_check_five(vault: Path) -> None:
    commit_file(vault, journal_path(TOPIC), b"\xff\xfe not text")

    failure = only_failure(vault)

    assert failure.check is CheckId.JOURNAL_UNREADABLE
    assert "not_utf8" in failure.message
    assert failure.cleared_by == "anyone"


def test_an_absent_journal_is_not_a_failure(vault: Path) -> None:
    assert not (vault / journal_path(TOPIC)).exists()

    assert failing_checks(vault) == []


@pytest.mark.parametrize(
    ("root", "item"),
    [(names.refused_branch, "g-001"), (names.failed_branch, "g-002")],
    ids=["refused", "evaluation-failed"],
)
def test_work_kept_for_rework_fails_only_check_six_with_its_count_and_no_item_named(
    vault: Path, root: Callable[..., str], item: str
) -> None:
    keep_refused_work(vault, item, root=root)

    failure = only_failure(vault)

    assert failure.check is CheckId.WORK_AWAITING_REWORK
    assert failure.count == 1
    assert item not in failure.fix


def test_refused_and_failed_work_are_counted_together(vault: Path) -> None:
    keep_refused_work(vault, "g-001", root=names.refused_branch)
    keep_refused_work(vault, "g-002", root=names.failed_branch)

    assert only_failure(vault).count == 2


def test_rework_that_the_default_branch_already_holds_awaits_nothing(vault: Path) -> None:
    kept = keep_refused_work(vault, "g-001", root=names.refused_branch)
    run_git(vault, "merge", "-q", "--no-ff", "-m", "rework merged", kept)

    assert failing_checks(vault) == []


def test_every_failing_check_names_a_fix_and_the_person_checks_say_so(vault: Path) -> None:
    run_git(vault, "switch", "-q", "-c", "elsewhere")
    (vault / TOPIC / "draft.md").write_text("x\n", encoding="utf-8")
    commit_file(vault, ".knotica/format.json", b"not json")
    commit_file(vault, journal_path(TOPIC), b"\xff")
    keep_refused_work(vault, "g-001", root=names.refused_branch)

    failures = [result for result in results_of(vault) if isinstance(result, Failing)]

    assert [failure.check for failure in failures] == [
        CheckId.OFF_DEFAULT_BRANCH,
        CheckId.UNCOMMITTED_CHANGES,
        CheckId.BELOW_WRITER_FLOOR,
        CheckId.JOURNAL_UNREADABLE,
        CheckId.WORK_AWAITING_REWORK,
    ]
    assert all(failure.fix for failure in failures)
    assert all(
        failure.fix.startswith(PERSON_FIX_OPENING)
        for failure in failures
        if failure.cleared_by == "human"
    )


# ---------------------------------------------------------------------------
# A source that cannot be read, and a read that writes nothing
# ---------------------------------------------------------------------------


def test_a_checkout_git_cannot_read_makes_the_health_unreadable_naming_the_check(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vcs = VaultVcs(vault)

    def refuse(*_arguments: object, **_options: object) -> object:
        raise GitError("status refused")

    monkeypatch.setattr(vcs, "list_dirty_entries", refuse)

    answer = check_local(LocalFSStore(vault), vcs, TOPIC)

    assert isinstance(answer, HealthUnreadable)
    assert answer.reason.startswith(CheckId.OFF_DEFAULT_BRANCH.value)


def test_a_work_in_flight_git_cannot_read_makes_the_health_unreadable_naming_check_six(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vcs = VaultVcs(vault)

    def refuse(*_arguments: object, **_options: object) -> object:
        raise GitError("for-each-ref refused")

    monkeypatch.setattr(vcs, "timed_branch_tips", refuse)

    answer = check_local(LocalFSStore(vault), vcs, TOPIC)

    assert isinstance(answer, HealthUnreadable)
    assert answer.reason.startswith(CheckId.WORK_AWAITING_REWORK.value)


def test_the_checks_change_nothing_in_the_vault(vault: Path) -> None:
    keep_refused_work(vault, "g-001", root=names.refused_branch)
    (vault / TOPIC / "draft.md").write_text("x\n", encoding="utf-8")

    def state() -> tuple[str, str, str]:
        return (
            run_git(vault, "for-each-ref"),
            run_git(vault, "status", "--porcelain=v1", "--ignored"),
            run_git(vault, "rev-parse", "HEAD"),
        )

    before = state()
    results_of(vault)

    assert state() == before


# ---------------------------------------------------------------------------
# The cost: check six reads the work awaiting rework and nothing else of the flight
# ---------------------------------------------------------------------------


def open_claim(vault: Path, item: str) -> None:
    """A claim holding one commit, whose commits a full read of the flight would read."""
    keep_refused_work(vault, item, root=lambda topic, item, _tip: names.claim_branch(topic, item))


def publish_work(vault: Path, item: str) -> None:
    keep_refused_work(vault, item, root=names.published_branch)


def git_processes_of_check_all(vault: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    started: list[Sequence[str]] = []
    real = VaultVcs._run

    def counting(self: VaultVcs, arguments: Sequence[str], **options: object):  # type: ignore[no-untyped-def]
        started.append(arguments)
        return real(self, arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(VaultVcs, "_run", counting)
    answer = check_all(LocalFSStore(vault), VaultVcs(vault), TOPIC)
    monkeypatch.undo()
    assert not isinstance(answer, HealthUnreadable), answer
    return len(started)


def test_check_all_starts_no_more_git_processes_for_open_claims_and_published_work(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    without = git_processes_of_check_all(vault, monkeypatch)
    for number in range(1, 6):
        open_claim(vault, f"g-0{number}")
        publish_work(vault, f"g-1{number}")

    with_flight = git_processes_of_check_all(vault, monkeypatch)

    assert with_flight == without


def test_check_six_does_not_read_a_claims_commits_or_a_published_works_tip(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_claim(vault, "g-001")
    publish_work(vault, "g-002")

    def refuse(*_arguments: object, **_options: object) -> object:
        raise AssertionError("check six read a claim's commits or a published work's tip")

    monkeypatch.setattr(VaultVcs, "branch_work", refuse)
    monkeypatch.setattr(VaultVcs, "tip_committer_iso", refuse)

    assert failing_checks(vault) == []
