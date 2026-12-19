"""Acceptance: which goals are pre-canary, computed from history and the owner's cut commit.

A goal is pre-canary exactly when every key of its ``must_cite`` was first added to the
topic's ``sources`` folder by the cut commit or by an ancestor of it on the default branch's
history. The command that computes it bills nothing, writes nothing in any vault and opens,
lists or names no file under any canary folder.

The specification names no command for this; ``drivers.goals_world.pre_canary_membership``
stands for it and stays unbound until a step binds it there, so the fixture history is
runnable now and every scenario fails on the unbound driver.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from drivers.control_center import footprint
from drivers.goals_world import (
    commit_file_by_hand,
    default_branch,
    head,
    pre_canary_membership,
)
from support.vault import run_git

SOURCES = "sources/agentic-systems"


@dataclass(frozen=True)
class History:
    cut: str
    first: dict[str, str]


def _history(vault: Path) -> History:
    """Keys added before, at and after the cut, on a side branch, and under a renamed name."""
    main = default_branch(vault)
    before = commit_file_by_hand(vault, f"{SOURCES}/early2020a.md", b"early\n")
    run_git(vault, "checkout", "-q", "-b", "side")
    side = commit_file_by_hand(vault, f"{SOURCES}/side2021b.md", b"side\n")
    run_git(vault, "checkout", "-q", main)
    run_git(vault, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    side_merge = head(vault)
    cut = commit_file_by_hand(vault, f"{SOURCES}/atcut2022c.md", b"at the cut\n")
    run_git(vault, "mv", f"{SOURCES}/early2020a.md", f"{SOURCES}/renamed2023d.md")
    run_git(vault, "commit", "-q", "-m", "rename a source")
    renamed = head(vault)
    after = commit_file_by_hand(vault, f"{SOURCES}/late2024e.md", b"late\n")
    del side_merge
    return History(
        cut=cut,
        first={
            "early2020a": before,
            "side2021b": side,
            "atcut2022c": cut,
            "renamed2023d": renamed,
            "late2024e": after,
        },
    )


GOALS = {
    "g-001": ["early2020a", "atcut2022c"],
    "g-002": ["side2021b"],
    "g-003": ["early2020a", "late2024e"],
    "g-004": ["renamed2023d"],
}
EXPECTED = {"g-001": True, "g-002": True, "g-003": False, "g-004": False}


def test_each_keys_first_commit_and_each_goals_membership_are_as_computed_by_hand(
    vault_config: Path, template_vault: Path
) -> None:
    history = _history(template_vault)

    found = pre_canary_membership(template_vault, "agentic-systems", history.cut, GOALS)

    assert {k: found.first_commit[k] for k in history.first} == history.first
    assert found.pre_canary == EXPECTED


def test_the_computation_leaves_the_vault_as_it_was(
    vault_config: Path, template_vault: Path
) -> None:
    history = _history(template_vault)
    before = footprint(template_vault)

    pre_canary_membership(template_vault, "agentic-systems", history.cut, GOALS)

    assert footprint(template_vault) == before


@pytest.mark.parametrize("variable", ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"])
def test_the_computation_needs_no_model_credential(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.delenv(variable, raising=False)
    history = _history(template_vault)

    found = pre_canary_membership(template_vault, "agentic-systems", history.cut, GOALS)

    assert found.pre_canary == EXPECTED
