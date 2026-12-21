"""A draft with problems is refused before the vault lock is taken, and again under it.

The second refusal covers a draft that was clean when first read and had problems by the time
the lock was held; the first keeps a refused apply from touching the vault at all, so the
lock file a writer creates is not left behind by an approval that was never going to write.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.vault import git_head_sha, run_git
from test_goals_record_operation import (
    GOALS,
    TOPIC,
    a_charter,
    a_goal,
    refused_approval,
    store_sources,
)

from knotica.core.errors import ErrorCode
from knotica.core.lock import LOCK_RELATIVE_PATH
from knotica.core.operations import goals_record
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs

PROBLEM_FIX = "Run mode=dry-run and correct every listed problem."


def test_an_apply_with_problems_is_refused_before_the_vault_lock_is_taken(
    template_vault: Path,
) -> None:
    store_sources(template_vault)
    lock_file = template_vault / LOCK_RELATIVE_PATH
    assert not lock_file.exists()

    refused = refused_approval(
        template_vault, charter=a_charter(), goal_list=[a_goal(1, ("nowhere2099",))]
    )

    assert refused.code is ErrorCode.INVALID_ARGUMENT and refused.fix == PROBLEM_FIX
    assert not lock_file.exists()


def test_an_apply_whose_problems_appear_under_the_lock_is_refused_and_writes_nothing(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_sources(template_vault)

    class SourceGoesWhileWaiting(VaultTransaction):
        def __enter__(self) -> VaultTransaction:
            entered = super().__enter__()
            relative = f"sources/{TOPIC}/wang2024awm.md"
            run_git(template_vault, "rm", "-q", "--", relative)
            run_git(template_vault, "commit", "-q", "-m", "by hand: remove a source")
            return entered

    monkeypatch.setattr(goals_record, "VaultTransaction", SourceGoesWhileWaiting)

    refused = refused_approval(template_vault, charter=a_charter(), goal_list=[a_goal(1)])
    removed = git_head_sha(template_vault)

    assert refused.code is ErrorCode.INVALID_ARGUMENT and refused.fix == PROBLEM_FIX
    assert refused.message.startswith("1 problem; the first: ")
    assert not (template_vault / GOALS).exists()
    assert run_git(template_vault, "rev-parse", "HEAD").strip() == removed


def test_a_vault_on_its_default_branch_has_no_checkout_standing(template_vault: Path) -> None:
    assert goals_record.checkout_standing(VaultVcs(template_vault), template_vault) is None


def test_a_vault_on_another_branch_is_told_which_one_and_what_to_do(template_vault: Path) -> None:
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", "-b", "side")

    standing = goals_record.checkout_standing(VaultVcs(template_vault), template_vault)

    assert standing is not None
    assert standing.message == (
        f"{template_vault.name} has side checked out, not its default branch {default}."
    )
    assert standing.fix == f"Check out {default} in the vault and call again."


def test_a_vault_on_a_detached_head_is_told_so_and_what_to_do(template_vault: Path) -> None:
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", "--detach")

    standing = goals_record.checkout_standing(VaultVcs(template_vault), template_vault)

    assert standing is not None
    assert standing.message == (
        f"{template_vault.name} has a detached head, not its default branch {default}."
    )
    assert standing.fix == f"Check out {default} in the vault and call again."
