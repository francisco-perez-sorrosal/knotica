"""A merge begun while a claim waits for the vault's lock is refused and left to its person.

The claim looks for a merge before its span, in both modes; its apply also asks the span to look
again under the lock, so a merge begun between the two is neither aborted nor claimed over.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core import transaction
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import LockBusyError, span_is_active, vault_lock
from knotica.core.session.claim import claim
from knotica.core.vault_layout import WORKTREES_FOLDER
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
ITEM = "g-001"
BRANCH = names.claim_branch(TOPIC, ITEM)
CONTESTED = f"{TOPIC}/contested.md"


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


def merging(vault: Path) -> bool:
    return (vault / ".git" / "MERGE_HEAD").exists()


def what_a_person_sees(vault: Path) -> tuple[str, ...]:
    return (
        git_status_porcelain(vault),
        run_git(vault, "ls-files", "--stage"),
        run_git(vault, "for-each-ref"),
        (vault / CONTESTED).read_text(encoding="utf-8"),
    )


@contextlib.contextmanager
def at_the_spans_lock(monkeypatch: pytest.MonkeyPatch, act: Callable[[], object]) -> Iterator[None]:
    """Run ``act`` after the claim's own look, exactly as its span goes to take the lock."""
    taking = transaction.vault_span_lock

    def acting_then_taking(root: Any, **kwargs: Any) -> Any:
        act()
        return taking(root, **kwargs)

    monkeypatch.setattr(transaction, "vault_span_lock", acting_then_taking)
    yield


def lock_is_free(vault: Path) -> bool:
    """No span is live here, and a fresh thread can take the lock at once (this one would pass
    a lock it leaked itself)."""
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


def apply_the_claim(vault: Path) -> dict[str, Any]:
    return claim(LocalFSStore(vault), vault, TOPIC, ITEM, mode="apply")


def test_a_merge_begun_while_the_claim_waits_for_the_lock_is_refused_and_left_in_progress(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []

    def begin() -> None:
        begin_a_merge(template_vault)
        seen.append(what_a_person_sees(template_vault))

    with at_the_spans_lock(monkeypatch, begin), pytest.raises(KnoticaError) as refused:
        apply_the_claim(template_vault)

    assert refused.value.code is ErrorCode.GIT_ERROR
    assert refused.value.message == (
        f"claim of {ITEM} on {TOPIC} failed because a merge is in progress in"
        f" {template_vault.name}."
    )
    assert merging(template_vault), "the claim's span aborted the person's merge"
    assert what_a_person_sees(template_vault) == seen[0], "a branch was made"
    assert not (template_vault / WORKTREES_FOLDER).exists(), "a copy was made"
    assert lock_is_free(template_vault), "the refusal under the lock kept it"


def test_a_merge_that_ends_while_the_claim_waits_lets_the_claim_be_made(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def begin_and_abort() -> None:
        begin_a_merge(template_vault)
        run_git(template_vault, "merge", "--abort")

    with at_the_spans_lock(monkeypatch, begin_and_abort):
        answer = apply_the_claim(template_vault)

    assert answer["candidate"] == BRANCH
    assert Path(str(answer["copy"])).is_dir()
