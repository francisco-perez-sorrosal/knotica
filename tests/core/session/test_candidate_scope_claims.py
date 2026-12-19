"""A claim's handle finds its copy for a write and for a read, and an ended claim's handle finds none.

A claim's copy is a registered worktree on the claim's branch, so one lookup serves the write scope
(``write_page``, ``store_source``) and its read-only sibling (``read_page``). A handle that names
no registered worktree (an unknown branch, a claim an ``end`` has ended) is refused, writing nothing.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import vault_lock
from knotica.core.operations.candidate_scope import resolve_candidate_scope, resolve_read_scope
from knotica.core.operations.store_source import store_source
from knotica.core.operations.write_page import write_page
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CLAIM = names.claim_branch(TOPIC, "g-003")
AN_INGEST_BRANCH = f"loop/wip/{TOPIC}/source-deadbeef"
PAGE = "claimed-page"
PAGE_PATH = f"{TOPIC}/{PAGE}.md"
SOURCE_PATH = f"sources/{TOPIC}/claimed-source.md"
CONTENT = """\
---
type: concept
topic: agentic-systems
created: 2026-07-03
updated: 2026-07-03
confidence: high
sources: [yao2022react]
status: active
tags: [reasoning, acting]
---

# Claimed

Written on a claim.
"""


def _open_copy(vault: Path, branch: str) -> Path:
    """Register a copy of the vault on a new ``branch``, where a claim's or a session's copy lies."""
    copy = vault / ".knotica" / "worktrees" / branch.replace("/", "-")
    VaultVcs(vault).add_worktree(copy, branch=branch)
    return copy.resolve()


def _end_the_claim(vault: Path, copy: Path) -> None:
    """Remove the copy and keep the branch, as a closed claim leaves them."""
    VaultVcs(vault).remove_worktree(copy)


def _refs_and_copies(vault: Path) -> tuple[str, str]:
    return run_git(vault, "for-each-ref"), run_git(vault, "worktree", "list")


def _refusal(attempt: Callable[[], object]) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        attempt()
    return refused.value


class TestTheHandleOfAnOpenCopy:
    @pytest.mark.parametrize("branch", [CLAIM, AN_INGEST_BRANCH])
    def test_the_write_scope_is_the_copy_for_a_claim_and_for_an_ingest_session(
        self, template_vault: Path, branch: str
    ) -> None:
        copy = _open_copy(template_vault, branch)

        scoped, work_dir = resolve_candidate_scope(
            LocalFSStore(template_vault), template_vault, branch, topic=TOPIC
        )

        assert work_dir == copy
        assert isinstance(scoped, LocalFSStore) and scoped.root == copy

    @pytest.mark.parametrize("branch", [CLAIM, AN_INGEST_BRANCH])
    def test_the_read_scope_is_the_copy_for_a_claim_and_for_an_ingest_session(
        self, template_vault: Path, branch: str
    ) -> None:
        copy = _open_copy(template_vault, branch)

        scoped = resolve_read_scope(LocalFSStore(template_vault), template_vault, branch)

        assert isinstance(scoped, LocalFSStore) and scoped.root == copy

    def test_an_empty_handle_leaves_both_scopes_on_the_default_branch(
        self, template_vault: Path
    ) -> None:
        store = LocalFSStore(template_vault)

        assert resolve_candidate_scope(store, template_vault, "", topic=TOPIC) == (store, None)
        assert resolve_read_scope(store, template_vault, "") is store

    def test_the_read_scope_waits_on_no_lock(self, template_vault: Path) -> None:
        _open_copy(template_vault, CLAIM)

        with vault_lock(template_vault, timeout=0.0):
            scoped = resolve_read_scope(LocalFSStore(template_vault), template_vault, CLAIM)

        assert isinstance(scoped, LocalFSStore)
        assert scoped.root != LocalFSStore(template_vault).root


class TestAHandleThatNamesNoOpenCopy:
    @pytest.fixture
    def ended_claim(self, template_vault: Path) -> str:
        _end_the_claim(template_vault, _open_copy(template_vault, CLAIM))
        return CLAIM

    @pytest.mark.parametrize("handle", ["work/claim/agentic-systems/never-made", "nonsense", " "])
    def test_an_unknown_handle_is_refused_by_both_scopes_writing_nothing(
        self, template_vault: Path, handle: str
    ) -> None:
        store = LocalFSStore(template_vault)
        before = _refs_and_copies(template_vault)

        for attempt in (
            lambda: resolve_candidate_scope(store, template_vault, handle, topic=TOPIC),
            lambda: resolve_read_scope(store, template_vault, handle),
        ):
            assert _refusal(attempt).code is ErrorCode.SUGGESTION_NOT_FOUND
        assert _refs_and_copies(template_vault) == before

    def test_a_copy_folder_removed_by_hand_names_no_open_copy_though_git_still_lists_it(
        self, template_vault: Path
    ) -> None:
        copy = _open_copy(template_vault, CLAIM)
        shutil.rmtree(copy)
        store = LocalFSStore(template_vault)

        assert CLAIM in run_git(template_vault, "worktree", "list", "--porcelain")
        for attempt in (
            lambda: resolve_candidate_scope(store, template_vault, CLAIM, topic=TOPIC),
            lambda: resolve_read_scope(store, template_vault, CLAIM),
        ):
            assert _refusal(attempt).code is ErrorCode.SUGGESTION_NOT_FOUND

    def test_an_ended_claims_handle_is_refused_by_both_scopes(
        self, template_vault: Path, ended_claim: str
    ) -> None:
        store = LocalFSStore(template_vault)

        refusals = [
            _refusal(
                lambda: resolve_candidate_scope(store, template_vault, ended_claim, topic=TOPIC)
            ),
            _refusal(lambda: resolve_read_scope(store, template_vault, ended_claim)),
        ]

        assert [r.code for r in refusals] == [ErrorCode.SUGGESTION_NOT_FOUND] * 2

    def test_the_write_refusal_says_no_open_claim_has_the_handle_and_how_work_continues(
        self, template_vault: Path
    ) -> None:
        refused = _refusal(
            lambda: resolve_candidate_scope(
                LocalFSStore(template_vault), template_vault, CLAIM, topic=TOPIC
            )
        )

        assert "no open claim and no open ingest session has that handle" in refused.message
        assert CLAIM in refused.message
        assert "a claim is how work continues" in refused.fix.lower()
        assert "source_ingest_open" in refused.fix

    def test_the_read_refusal_names_the_handle_and_what_a_handle_must_be(
        self, template_vault: Path
    ) -> None:
        refused = _refusal(
            lambda: resolve_read_scope(LocalFSStore(template_vault), template_vault, CLAIM)
        )

        assert "no open claim or ingest session has that handle" in refused.message
        assert CLAIM in refused.message
        assert "a claim is how work continues" in refused.fix.lower()

    def test_a_write_on_an_ended_claims_handle_writes_nothing(
        self, template_vault: Path, ended_claim: str
    ) -> None:
        before = (_refs_and_copies(template_vault), git_commit_count(template_vault))

        answer = write_page(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            PAGE,
            CONTENT,
            "a late write",
            candidate=ended_claim,
            principal=TEST_PRINCIPAL,
        )

        assert answer["error"]["code"] == "SUGGESTION_NOT_FOUND"  # type: ignore[index]
        assert (_refs_and_copies(template_vault), git_commit_count(template_vault)) == before
        assert git_status_porcelain(template_vault) == ""


class TestWritingAndReadingOnAClaim:
    def test_write_page_on_a_claim_makes_one_commit_there_and_leaves_both_trees_clean(
        self, template_vault: Path
    ) -> None:
        copy = _open_copy(template_vault, CLAIM)
        vcs = VaultVcs(template_vault)
        default_tip, claim_tip = git_head_sha(template_vault), vcs.ref_sha(CLAIM)

        answer = write_page(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            PAGE,
            CONTENT,
            "claimed page",
            candidate=CLAIM,
            principal=TEST_PRINCIPAL,
        )

        assert "error" not in answer, answer
        assert (
            run_git(template_vault, "rev-list", "--count", f"{claim_tip}..{CLAIM}").strip() == "1"
        )
        assert git_head_sha(template_vault) == default_tip
        assert git_status_porcelain(template_vault) == ""
        assert git_status_porcelain(copy) == ""
        assert (copy / PAGE_PATH).read_text(encoding="utf-8") == CONTENT
        assert not (template_vault / PAGE_PATH).exists()

    def test_store_source_then_write_page_on_a_claim_make_one_commit_each(
        self, template_vault: Path
    ) -> None:
        copy = _open_copy(template_vault, CLAIM)
        claim_tip = VaultVcs(template_vault).ref_sha(CLAIM)
        default_tip = git_head_sha(template_vault)
        scope = (LocalFSStore(template_vault), template_vault, TOPIC)

        stored = store_source(
            *scope,
            "claimed-source",
            "A claimed source",
            "# Source\n\nBody.\n",
            "https://example.org/source",
            candidate=CLAIM,
            principal=TEST_PRINCIPAL,
        )
        written = write_page(
            *scope, PAGE, CONTENT, "claimed page", candidate=CLAIM, principal=TEST_PRINCIPAL
        )

        assert "error" not in stored and "error" not in written, (stored, written)
        assert (
            run_git(template_vault, "rev-list", "--count", f"{claim_tip}..{CLAIM}").strip() == "2"
        )
        assert git_head_sha(template_vault) == default_tip
        assert (copy / SOURCE_PATH).is_file() and (copy / PAGE_PATH).is_file()
        assert git_status_porcelain(copy) == ""

    def test_a_page_kept_on_a_claim_reads_there_and_not_on_the_default_branch(
        self, template_vault: Path
    ) -> None:
        _open_copy(template_vault, CLAIM)
        write_page(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            PAGE,
            CONTENT,
            "claimed page",
            candidate=CLAIM,
            principal=TEST_PRINCIPAL,
        )
        store = LocalFSStore(template_vault)

        on_the_claim = resolve_read_scope(store, template_vault, CLAIM)
        on_the_default = resolve_read_scope(store, template_vault, "")

        assert on_the_claim.read_text(PAGE_PATH) == CONTENT
        assert not on_the_default.exists(PAGE_PATH)
