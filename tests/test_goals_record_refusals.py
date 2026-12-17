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
