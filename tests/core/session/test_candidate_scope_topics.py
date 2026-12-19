"""A claim takes writes of its own topic only, and a handle is a claim's or an ingest session's.

A claim's branch names its topic. A write that names another topic on that claim would put that
topic's files under the first topic's verdict at the gate, so the write path refuses it. And the
lookup behind a handle answers only for the two families of branch that own a copy on purpose:
the default branch and a worktree a person registered are no handle.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.bound import create_topic
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.candidate_scope import resolve_candidate_scope, resolve_read_scope
from knotica.core.operations.store_source import store_source
from knotica.core.operations.write_page import write_page
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OTHER_TOPIC = "robotics"
CLAIM = names.claim_branch(TOPIC, "g-003")
CONTENT = """\
---
type: concept
topic: robotics
created: 2026-07-03
updated: 2026-07-03
confidence: high
sources: [yao2022react]
status: active
tags: [reasoning, acting]
---

# Elsewhere

A page of another topic.
"""


@pytest.fixture
def claim_copy(template_vault: Path) -> Path:
    """A second topic on the default branch, then an open claim of the first topic."""
    create_topic(LocalFSStore(template_vault), template_vault, OTHER_TOPIC)
    copy = template_vault / ".knotica" / "worktrees" / "claim-g-003"
    VaultVcs(template_vault).add_worktree(copy, branch=CLAIM)
    return copy.resolve()


def _state(vault: Path, copy: Path) -> tuple[str, str, str, str]:
    return (
        run_git(vault, "for-each-ref"),
        git_head_sha(vault),
        git_status_porcelain(vault),
        git_status_porcelain(copy),
    )


class TestAClaimTakesItsOwnTopicsWrites:
    def test_a_page_of_another_topic_is_refused_on_a_claim_writing_nothing(
        self, template_vault: Path, claim_copy: Path
    ) -> None:
        before = _state(template_vault, claim_copy)

        answer = write_page(
            LocalFSStore(template_vault),
            template_vault,
            OTHER_TOPIC,
            "elsewhere",
            CONTENT,
            "a page of another topic",
            candidate=CLAIM,
            principal=TEST_PRINCIPAL,
        )

        error = answer["error"]  # type: ignore[index]
        assert error["code"] == "INVALID_ARGUMENT"
        assert TOPIC in error["message"] and OTHER_TOPIC in error["message"]
        assert error["fix"]
        assert _state(template_vault, claim_copy) == before

    def test_a_source_of_another_topic_is_refused_on_a_claim_writing_nothing(
        self, template_vault: Path, claim_copy: Path
    ) -> None:
        before = _state(template_vault, claim_copy)

        answer = store_source(
            LocalFSStore(template_vault),
            template_vault,
            OTHER_TOPIC,
            "elsewhere2026",
            "Elsewhere",
            "A source of another topic.",
            "https://example.org/elsewhere",
            candidate=CLAIM,
            principal=TEST_PRINCIPAL,
        )

        error = answer["error"]  # type: ignore[index]
        assert error["code"] == "INVALID_ARGUMENT"
        assert TOPIC in error["message"] and OTHER_TOPIC in error["message"]
        assert _state(template_vault, claim_copy) == before

    def test_the_write_scope_of_a_claim_is_given_for_its_own_topic_spaces_around_it_or_not(
        self, template_vault: Path, claim_copy: Path
    ) -> None:
        store = LocalFSStore(template_vault)

        for spelled in (TOPIC, f"  {TOPIC} "):
            _scoped, work_dir = resolve_candidate_scope(store, template_vault, CLAIM, topic=spelled)
            assert work_dir == claim_copy

    def test_a_read_through_a_claim_is_not_tied_to_the_claims_topic(
        self, template_vault: Path, claim_copy: Path
    ) -> None:
        scoped = resolve_read_scope(LocalFSStore(template_vault), template_vault, CLAIM)

        assert isinstance(scoped, LocalFSStore) and scoped.root == claim_copy

    def test_a_handle_that_names_no_open_claim_is_not_found_whatever_topic_its_name_carries(
        self, template_vault: Path, claim_copy: Path
    ) -> None:
        never_made = names.claim_branch(TOPIC, "never-made")

        with pytest.raises(KnoticaError) as refused:
            resolve_candidate_scope(
                LocalFSStore(template_vault), template_vault, never_made, topic=OTHER_TOPIC
            )

        assert refused.value.code is ErrorCode.SUGGESTION_NOT_FOUND


class TestOnlyAClaimOrAnIngestSessionIsAHandle:
    def test_the_default_branchs_name_is_no_handle_for_a_write_or_a_read(
        self, template_vault: Path
    ) -> None:
        default = VaultVcs(template_vault).default_branch()
        store = LocalFSStore(template_vault)

        for attempt in (
            lambda: resolve_candidate_scope(store, template_vault, default, topic=TOPIC),
            lambda: resolve_read_scope(store, template_vault, default),
        ):
            with pytest.raises(KnoticaError) as refused:
                attempt()
            assert refused.value.code is ErrorCode.SUGGESTION_NOT_FOUND

    def test_a_worktree_a_person_registered_on_another_branch_is_no_handle(
        self, template_vault: Path, tmp_path: Path
    ) -> None:
        VaultVcs(template_vault).add_worktree(tmp_path / "outside", branch="feature/outside")
        store = LocalFSStore(template_vault)

        for attempt in (
            lambda: resolve_candidate_scope(store, template_vault, "feature/outside", topic=TOPIC),
            lambda: resolve_read_scope(store, template_vault, "feature/outside"),
        ):
            with pytest.raises(KnoticaError) as refused:
                attempt()
            assert refused.value.code is ErrorCode.SUGGESTION_NOT_FOUND
