"""The vault's two append-mostly files merge with git's union driver.

Every operation adds a line to ``log.md``, and every new page adds one to the catalog in
``index.md``, so branches that forked from one state meet at the same place in both. The
template declares the rules, and the loop's repair gives them to a vault from before them,
before it merges.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_commit_subjects, run_git

from knotica.core.loop import LoopRunner
from knotica.core.operation_classes import MergeOperation
from knotica.core.vcs import VaultVcs

TOPIC = "agentic-systems"
ATTRIBUTES = ".gitattributes"
CATALOG = "index.md"
LOG_ONLY = "# a person's own comment\nlog.md merge=union\n"
CATALOG_RULE = "index.md merge=union\n"
NEW_PAGES = ("page-one", "page-two")


def _no_evaluation(*_: object) -> None:
    raise AssertionError("a repair of the attributes runs no evaluation")


def _repair(vault: Path) -> None:
    runner = LoopRunner(vault, TOPIC, evaluate=_no_evaluation, principal=TEST_PRINCIPAL)
    runner._ensure_union_log_merge()


def _commit_attributes(vault: Path, body: str) -> None:
    (vault / ATTRIBUTES).write_text(body, encoding="utf-8")
    run_git(vault, "add", "--", ATTRIBUTES)
    run_git(vault, "commit", "-q", "-m", "test: the attributes of an older vault")


def _merge_drivers(vault: Path) -> list[str]:
    return run_git(vault, "check-attr", "merge", "--", "log.md", CATALOG).splitlines()


def _branch_adding_a_catalog_line(vault: Path, page: str) -> str:
    default = run_git(vault, "branch", "--show-current").strip()
    run_git(vault, "switch", "-q", "-c", f"adds-{page}")
    with (vault / CATALOG).open("a", encoding="utf-8") as catalog:
        catalog.write(f"- [[{TOPIC}/{page}]]\n")
    run_git(vault, "commit", "-q", "-a", "-m", f"test: add {page}")
    run_git(vault, "switch", "-q", default)
    return f"adds-{page}"


def test_a_vault_made_from_the_template_merges_the_log_and_the_catalog_by_union(
    template_vault: Path,
) -> None:
    assert _merge_drivers(template_vault) == [
        "log.md: merge: union",
        "index.md: merge: union",
    ]


@pytest.mark.parametrize(
    ("before", "after", "named"),
    [
        pytest.param(LOG_ONLY, LOG_ONLY + CATALOG_RULE, CATALOG, id="only-the-logs-rule"),
        pytest.param(
            "# no rules\n",
            "# no rules\nlog.md merge=union\n" + CATALOG_RULE,
            "log.md",
            id="neither-rule",
        ),
    ],
)
def test_the_repair_adds_the_missing_rules_in_one_commit_and_keeps_the_rest(
    template_vault: Path, before: str, after: str, named: str
) -> None:
    _commit_attributes(template_vault, before)
    commits = git_commit_count(template_vault)

    _repair(template_vault)

    assert (template_vault / ATTRIBUTES).read_text(encoding="utf-8") == after
    assert git_commit_count(template_vault) == commits + 1
    assert git_commit_subjects(template_vault)[0].endswith(f"union-merge attribute for {named}")


def test_the_repair_of_a_vault_that_has_both_rules_commits_nothing(template_vault: Path) -> None:
    commits = git_commit_count(template_vault)

    _repair(template_vault)

    assert git_commit_count(template_vault) == commits


def test_two_branches_that_each_add_a_catalog_line_both_merge_after_the_repair(
    template_vault: Path,
) -> None:
    _commit_attributes(template_vault, LOG_ONLY)
    branches = [_branch_adding_a_catalog_line(template_vault, page) for page in NEW_PAGES]

    _repair(template_vault)
    for branch in branches:
        VaultVcs(template_vault).merge_branch(
            branch, principal=TEST_PRINCIPAL, operation=MergeOperation.GATE_MERGE, no_ff=True
        )

    catalog = (template_vault / CATALOG).read_text(encoding="utf-8")
    assert [f"[[{TOPIC}/{page}]]" in catalog for page in NEW_PAGES] == [True, True]
    assert "<<<<<<<" not in catalog
