"""A transaction or a span asked to refuse a merge in progress leaves it to the person who began it.

Without the option both entries clear a merge they find once they hold the lock, as the remnant
of a crash it normally is. With it they look before the lock and again under it, so a merge begun
while they waited is refused and left in progress, and the lock is released. Nested in a live
span the option changes nothing: the span's own merge may be in flight.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from support.bound import VaultTransaction
from support.vault import git_commit_count, git_status_porcelain, run_git

from knotica.core import transaction
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import LOCK_RELATIVE_PATH, LockBusyError, span_is_active, vault_lock
from knotica.core.transaction import MergeRefusal, vault_mutation_span
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CONTESTED = f"{TOPIC}/contested.md"
PAGE = f"{TOPIC}/reflexion.md"
REFUSAL = MergeRefusal("Writing a page", "keel")
REFUSED_WORDS = "Writing a page failed because a merge is in progress in keel."


def begin_a_merge(vault: Path) -> None:
    """A person's merge of another branch, stopped on a conflict in one page."""
    default = VaultVcs(vault).default_branch()
    page = vault / CONTESTED
    page.write_text("base\n", encoding="utf-8")
    run_git(vault, "add", CONTESTED)
    run_git(vault, "commit", "-q", "-m", "add the contested page")
    run_git(vault, "switch", "-q", "-c", "scratch/theirs")
    page.write_text("theirs\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "theirs")
    run_git(vault, "switch", "-q", default)
    page.write_text("ours\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "ours")
    with pytest.raises(RuntimeError):
        run_git(vault, "merge", "scratch/theirs")
    assert merging(vault), "the merge was meant to stop on its conflict"


def begin_and_abort_a_merge(vault: Path) -> None:
    begin_a_merge(vault)
    run_git(vault, "merge", "--abort")


def merging(vault: Path) -> bool:
    return (vault / ".git" / "MERGE_HEAD").exists()


def what_a_person_sees(vault: Path) -> tuple[str, ...]:
    """The conflicted paths, the index, the refs and the contested page's bytes."""
    return (
        git_status_porcelain(vault),
        run_git(vault, "ls-files", "--stage"),
        run_git(vault, "for-each-ref"),
        (vault / CONTESTED).read_text(encoding="utf-8"),
    )


def lock_is_free(vault: Path) -> bool:
    """No span is live here, and a fresh thread can take the lock at once.

    This thread would pass a lock it leaked itself (the span's depth is the thread's own), so
    the probe runs in another.
    """
    taken: list[bool] = []

    def probe() -> None:
        try:
            with vault_lock(vault, 0):
                taken.append(True)
        except LockBusyError:
            taken.append(False)

    thread = threading.Thread(target=probe)
    thread.start()
    thread.join()
    return taken == [True] and not span_is_active(vault)


@contextlib.contextmanager
def at_the_lock(
    monkeypatch: pytest.MonkeyPatch, lock_name: str, act: Callable[[], object]
) -> Iterator[None]:
    """Run ``act`` after the entry's first look, exactly as it goes to take ``lock_name``."""
    taking = getattr(transaction, lock_name)

    def acting_then_taking(root: Any, **kwargs: Any) -> Any:
        act()
        return taking(root, **kwargs)

    monkeypatch.setattr(transaction, lock_name, acting_then_taking)
    yield


@contextlib.contextmanager
def after_the_look_under_the_lock(
    monkeypatch: pytest.MonkeyPatch, act: Callable[[], object]
) -> Iterator[None]:
    """Run ``act`` in the floor's read that follows the entry's second look, the lock held."""
    reading = transaction.writer_floor.admit
    reads: list[Any] = []

    def acting_on_the_second_read(root: Any) -> Any:
        reads.append(root)
        if len(reads) == 2:  # the first read is the early look's, before the lock
            act()
        return reading(root)

    monkeypatch.setattr(transaction.writer_floor, "admit", acting_on_the_second_read)
    yield


def write_a_page(vault: Path, refusal: MergeRefusal | None = REFUSAL) -> Any:
    with VaultTransaction(
        LocalFSStore(vault), vault, "write_page", TOPIC, "a page", refuse_a_merge=refusal
    ) as txn:
        txn.write(PAGE, "# Reflexion\n")
    return txn.result


def refusal_of(act: Callable[[], object]) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        act()
    return refused.value


def enter_a_span(vault: Path, refusal: MergeRefusal | None = REFUSAL) -> None:
    with vault_mutation_span(vault, refuse_a_merge=refusal):
        pass


# --- the transaction ------------------------------------------------------------------------


def test_a_merge_begun_while_a_transaction_waits_for_the_lock_is_refused_and_left_in_progress(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []

    def begin() -> None:
        begin_a_merge(template_vault)
        seen.append(what_a_person_sees(template_vault))

    with at_the_lock(monkeypatch, "vault_lock", begin):
        refused = refusal_of(lambda: write_a_page(template_vault))
    commits = git_commit_count(template_vault)

    assert refused.code is ErrorCode.GIT_ERROR
    assert refused.message == REFUSED_WORDS
    assert merging(template_vault), "the merge was aborted"
    assert what_a_person_sees(template_vault) == seen[0]
    assert not (template_vault / PAGE).exists()
    assert git_commit_count(template_vault) == commits
    assert lock_is_free(template_vault)


def test_a_merge_present_before_a_transaction_is_refused_before_any_lock_file_exists(
    template_vault: Path,
) -> None:
    begin_a_merge(template_vault)
    before = what_a_person_sees(template_vault)

    refused = refusal_of(lambda: write_a_page(template_vault))

    assert refused.code is ErrorCode.GIT_ERROR
    assert not (template_vault / LOCK_RELATIVE_PATH).exists()
    assert what_a_person_sees(template_vault) == before


def test_the_refusal_says_the_merge_is_a_persons_to_finish_or_abort(template_vault: Path) -> None:
    begin_a_merge(template_vault)

    refused = refusal_of(lambda: write_a_page(template_vault))

    assert refused.message == REFUSED_WORDS
    assert refused.fix == "Finish or abort the merge (a person's act), then run it again."


def test_a_merge_that_ends_while_the_transaction_waits_lets_it_write(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with at_the_lock(monkeypatch, "vault_lock", lambda: begin_and_abort_a_merge(template_vault)):
        result = write_a_page(template_vault)

    assert result.changed and result.touched_paths == (PAGE,)


def test_with_the_option_and_no_merge_a_transaction_commits_as_before(
    template_vault: Path,
) -> None:
    commits = git_commit_count(template_vault)

    result = write_a_page(template_vault)

    assert result.changed
    assert git_commit_count(template_vault) == commits + 1


def test_without_the_option_a_transaction_heals_a_merge_begun_while_it_waited(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with at_the_lock(monkeypatch, "vault_lock", lambda: begin_a_merge(template_vault)):
        result = write_a_page(template_vault, refusal=None)

    assert result.changed
    assert not merging(template_vault), "the transaction no longer heals a crash's remnant"


def test_inside_a_live_span_a_transaction_with_the_option_refuses_nothing(
    template_vault: Path,
) -> None:
    with vault_mutation_span(template_vault):
        begin_a_merge(template_vault)
        with VaultTransaction(
            LocalFSStore(template_vault),
            template_vault,
            "write_page",
            TOPIC,
            "nothing",
            refuse_a_merge=REFUSAL,
        ) as txn:
            pass

    assert not txn.result.changed
    assert merging(template_vault), "a nested transaction healed the span's own merge"


def test_a_merge_begun_after_the_look_under_the_lock_is_kept_and_the_write_fails(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []

    def begin() -> None:
        begin_a_merge(template_vault)
        seen.append(what_a_person_sees(template_vault))

    with after_the_look_under_the_lock(monkeypatch, begin):
        refused = refusal_of(lambda: write_a_page(template_vault))

    assert refused.code is ErrorCode.GIT_ERROR
    assert merging(template_vault), "the heal aborted a merge the caller asked to refuse"
    assert what_a_person_sees(template_vault) == seen[0]
    assert not (template_vault / PAGE).exists()
    assert lock_is_free(template_vault)


# --- the span -------------------------------------------------------------------------------


def test_a_merge_begun_while_a_span_waits_for_its_lock_is_refused_and_left_in_progress(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []

    def begin() -> None:
        begin_a_merge(template_vault)
        seen.append(what_a_person_sees(template_vault))

    with at_the_lock(monkeypatch, "vault_span_lock", begin):
        refused = refusal_of(lambda: enter_a_span(template_vault))

    assert refused.code is ErrorCode.GIT_ERROR
    assert refused.message == REFUSED_WORDS
    assert merging(template_vault), "the merge was aborted"
    assert what_a_person_sees(template_vault) == seen[0]
    assert lock_is_free(template_vault)


def test_a_merge_present_before_a_span_is_refused_before_any_lock_file_exists(
    template_vault: Path,
) -> None:
    begin_a_merge(template_vault)
    before = what_a_person_sees(template_vault)

    refused = refusal_of(lambda: enter_a_span(template_vault))

    assert refused.code is ErrorCode.GIT_ERROR
    assert not (template_vault / LOCK_RELATIVE_PATH).exists()
    assert what_a_person_sees(template_vault) == before


def test_a_merge_that_ends_while_the_span_waits_lets_it_enter(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered: list[bool] = []

    with at_the_lock(
        monkeypatch, "vault_span_lock", lambda: begin_and_abort_a_merge(template_vault)
    ):
        with vault_mutation_span(template_vault, refuse_a_merge=REFUSAL):
            entered.append(True)

    assert entered == [True]


def test_without_the_option_a_span_heals_a_merge_as_before(template_vault: Path) -> None:
    begin_a_merge(template_vault)

    enter_a_span(template_vault, refusal=None)

    assert not merging(template_vault), "the span no longer heals a crash's remnant"


def test_a_span_nested_in_a_live_span_refuses_nothing_with_the_option(
    template_vault: Path,
) -> None:
    entered: list[bool] = []

    with vault_mutation_span(template_vault):
        begin_a_merge(template_vault)
        with vault_mutation_span(template_vault, refuse_a_merge=REFUSAL):
            entered.append(True)

    assert entered == [True]
    assert merging(template_vault), "a nested span healed the outer span's own merge"


def test_a_merge_begun_after_a_spans_look_under_the_lock_is_kept(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with after_the_look_under_the_lock(monkeypatch, lambda: begin_a_merge(template_vault)):
        enter_a_span(template_vault)

    assert merging(template_vault), "the heal aborted a merge the caller asked to refuse"
    assert lock_is_free(template_vault)
