"""The single mutation path never writes or deletes through a symbolic link.

A branch may bring a link in among a topic's pages: the merge guard lets it land
(``agentic-systems/handy.md`` -> ``.knotica/loop-state.json``). If the store followed it,
an agent's ordinary ``write_page(topic, "handy")`` would overwrite the loop state, the
band and the baseline would then read as absent, and the transaction would commit only
the path it declared (the link), leaving the real change outside any commit. So the
store refuses a write or a delete whose path, or a folder on the way to it below the
vault's root, is a link; a transaction holding such a write commits none of its writes;
and the MCP envelope carries the store's refusal. A vault whose root is itself reached
through a link is written as before.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.operations.write_page import write_page
from knotica.store import LocalFSStore, PathOutsideVaultError
from support.bands import put_a_band_in_use
from support.baseline_moved import set_by_hand
from support.bound import VaultTransaction
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git
from test_merge_guard_golden_set import _band_in_use
from test_mcp_write import VALID_PAGE, call_tool, error_of

TOPIC = "agentic-systems"
LINKED_PAGE = f"{TOPIC}/handy.md"
LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"


def _a_merged_link_to_the_loop_state(vault: Path) -> None:
    (vault / LINKED_PAGE).symlink_to(".knotica/loop-state.json")
    run_git(vault, "add", "--", LINKED_PAGE)
    run_git(vault, "commit", "-m", "merged: a page link")


def test_an_agents_page_write_through_a_link_to_the_loop_state_is_refused_over_mcp(
    vault_config: Path, template_vault: Path
) -> None:
    set_by_hand(template_vault, 0.50)
    put_a_band_in_use(template_vault)
    _a_merged_link_to_the_loop_state(template_vault)
    before = (template_vault / LOOP_STATE).read_bytes()
    head = git_head_sha(template_vault)

    result = call_tool(
        "write_page",
        {
            "topic": TOPIC,
            "page": "handy",
            "content": VALID_PAGE,
            "summary": "an ordinary page write",
            "principal_kind": "agent",
            "principal_id": "claude-code",
        },
    )

    error = error_of(result)
    assert error["code"] == "INVALID_ARGUMENT", error
    assert LINKED_PAGE in error["message"] and "symbolic link" in error["message"], error
    assert (template_vault / LOOP_STATE).read_bytes() == before
    assert _band_in_use(template_vault)
    assert (git_head_sha(template_vault), git_status_porcelain(template_vault)) == (head, "")


def test_a_transaction_holding_a_write_through_a_link_commits_none_of_its_writes(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, 0.50)
    _a_merged_link_to_the_loop_state(template_vault)
    store = LocalFSStore(template_vault)
    before = (template_vault / LOOP_STATE).read_bytes()
    commits = git_commit_count(template_vault)

    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        with VaultTransaction(store, template_vault, "write_page", TOPIC, "Two") as txn:
            txn.write(f"{TOPIC}/a-real-page.md", "# a real page\n")
            txn.write(LINKED_PAGE, "# through the link\n")

    assert not (template_vault / TOPIC / "a-real-page.md").exists()
    assert (template_vault / LOOP_STATE).read_bytes() == before
    assert git_commit_count(template_vault) == commits
    assert git_status_porcelain(template_vault) == ""


def test_a_page_write_with_its_index_line_lands_on_a_vault_reached_through_a_link(
    template_vault: Path, tmp_path: Path
) -> None:
    linked_root = tmp_path / "linked-vault"
    linked_root.symlink_to(template_vault)
    commits = git_commit_count(template_vault)

    result = write_page(
        LocalFSStore(linked_root),
        linked_root,
        TOPIC,
        "planning-loops",
        VALID_PAGE,
        "add planning loops",
        index_entry="Planning loops: deliberate interleaving of planning and acting",
        principal=TEST_PRINCIPAL,
    )

    assert result.get("error") is None, result
    assert (template_vault / TOPIC / "planning-loops.md").is_file()
    assert "Planning loops" in (template_vault / "index.md").read_text(encoding="utf-8")
    assert "add planning loops" in (template_vault / "log.md").read_text(encoding="utf-8")
    assert git_commit_count(template_vault) == commits + 1
    assert git_status_porcelain(template_vault) == ""
