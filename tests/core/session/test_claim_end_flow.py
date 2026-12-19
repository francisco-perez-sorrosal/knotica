"""A session's whole path through the library: claim, write on its handle, end.

Each flow drives ``claim`` and ``end`` as library calls and writes pages through
``resolve_candidate_scope`` (the seam ``write_page`` uses), so it shows what the surfaces will see
before any adapter exists: where the work lies at each point, which handle still finds a copy, and
what the vault's own checkout looks like throughout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.candidate_scope import resolve_candidate_scope, resolve_read_scope
from knotica.core.operations.write_page import write_page
from knotica.core.page import read_page
from knotica.core.session.claim import claim
from knotica.core.session.flight import read_flight
from knotica.core.session.work_item import Outcome, UncleanCondition
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

from .test_candidate_scope_claims import CONTENT
from .test_end_decision import ITEM, TOPIC, _changed_copy, _end

FIRST_PAGE = "first-claimed-page"
SECOND_PAGE = "second-claimed-page"
THE_DEFAULT_BRANCH_HAS_NO = "the default branch must not hold the claim's page"


def _claim(vault: Path, item: str = ITEM) -> dict[str, Any]:
    return claim(LocalFSStore(vault), vault, TOPIC, item, mode="apply")


def _write(vault: Path, handle: str, page: str) -> None:
    """One ``write_page`` on ``handle``: the page lands as one commit on the claim's branch."""
    answer = write_page(
        LocalFSStore(vault),
        vault,
        TOPIC,
        page,
        CONTENT,
        f"wrote {page}",
        candidate=handle,
        principal=TEST_PRINCIPAL,
    )
    assert "error" not in answer, answer


def _publish(vault: Path, item: str = ITEM, *, title: str = "Closed the item") -> dict[str, Any]:
    return _end(vault, item=item, outcome=Outcome.PUBLISH, mode="apply", title=title)


def _keep_open(vault: Path, item: str = ITEM) -> dict[str, Any]:
    return _end(vault, item=item, outcome=Outcome.KEEP_OPEN, mode="apply", title="Paused")


def _tips(vault: Path) -> dict[str, str]:
    rows = run_git(vault, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
    return {name: tip for name, tip in (row.split() for row in rows.splitlines())}


def _commits_of(vault: Path, branch: str) -> list[str]:
    default = VaultVcs(vault).default_branch()
    return run_git(vault, "rev-list", "--reverse", f"{default}..{branch}").split()


def _the_default_branch_holds(vault: Path, page: str) -> bool:
    default = VaultVcs(vault).default_branch()
    listed = run_git(vault, "ls-tree", "-r", "--name-only", default)
    return f"{TOPIC}/{page}.md" in listed.splitlines()


def _refusal(attempt: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        attempt()
    return refused.value


def _the_page_on(vault: Path, handle: str, page: str) -> str:
    return read_page(resolve_read_scope(LocalFSStore(vault), vault, handle), TOPIC, page).raw


class TestClaimWriteAndPublish:
    def test_a_page_written_on_the_claim_waits_on_the_published_branch_and_never_on_the_default(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        _write(template_vault, opened["candidate"], FIRST_PAGE)
        tip = _tips(template_vault)[opened["candidate"]]
        assert not _the_default_branch_holds(template_vault, FIRST_PAGE), THE_DEFAULT_BRANCH_HAS_NO

        ended = _publish(template_vault)

        published = names.published_branch(TOPIC, ITEM, tip)
        assert ended["claim"]["published_branch"] == published
        tips = _tips(template_vault)
        assert tips[published] == tip and opened["candidate"] not in tips
        assert not _the_default_branch_holds(template_vault, FIRST_PAGE), THE_DEFAULT_BRANCH_HAS_NO
        assert not Path(opened["copy"]).exists()
        assert Path(opened["copy"]).name not in run_git(template_vault, "worktree", "list")

    def test_the_session_leaves_one_entry_commit_on_the_default_branch_and_a_clean_checkout(
        self, template_vault: Path
    ) -> None:
        before = git_commit_count(template_vault)
        opened = _claim(template_vault)
        _write(template_vault, opened["candidate"], FIRST_PAGE)
        assert git_commit_count(template_vault) == before  # the claim and the write add none here

        ended = _publish(template_vault, title="Finished the first page")

        assert git_commit_count(template_vault) == before + 1
        assert ended["commit"] == git_head_sha(template_vault)
        assert git_status_porcelain(template_vault) == ""
        assert run_git(template_vault, "symbolic-ref", "--short", "HEAD").strip() == (
            VaultVcs(template_vault).default_branch()
        )

    def test_the_ended_claims_handle_finds_no_copy_for_a_write_or_a_read(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        _write(template_vault, opened["candidate"], FIRST_PAGE)
        _publish(template_vault)
        store = LocalFSStore(template_vault)

        refusals = [
            _refusal(
                lambda: resolve_candidate_scope(
                    store, template_vault, opened["candidate"], topic=TOPIC
                )
            ),
            _refusal(lambda: resolve_read_scope(store, template_vault, opened["candidate"])),
        ]

        assert [r.code for r in refusals] == [ErrorCode.SUGGESTION_NOT_FOUND] * 2

    def test_a_claim_ended_while_empty_is_removed_with_its_copy_and_leaves_nothing_published(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        refs_before_the_claim = _tips(template_vault).keys() - {opened["candidate"]}

        ended = _publish(template_vault)

        assert ended["claim"]["result"] == "removed"
        assert set(_tips(template_vault)) == refs_before_the_claim
        assert not Path(opened["copy"]).exists()
        assert git_status_porcelain(template_vault) == ""
        assert read_flight(VaultVcs(template_vault), TOPIC).open_claims.items == ()


class TestKeepingAClaimOpen:
    def test_the_handle_works_after_keep_open_and_a_later_publish_carries_both_writes(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        handle = opened["candidate"]
        _write(template_vault, handle, FIRST_PAGE)

        paused = _keep_open(template_vault)

        assert paused["claim"]["result"] == "kept_open"
        assert Path(opened["copy"]).is_dir()
        assert _the_page_on(template_vault, handle, FIRST_PAGE) == CONTENT
        _write(template_vault, handle, SECOND_PAGE)
        ended = _publish(template_vault, title="Finished the item")

        published = ended["claim"]["published_branch"]
        assert ended["claim"]["commits"] == 2
        assert len(_commits_of(template_vault, published)) == 2
        assert handle not in _tips(template_vault)
        assert not Path(opened["copy"]).exists()

    def test_a_kept_open_claim_stays_held_and_listed_as_open_until_it_is_published(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        _write(template_vault, opened["candidate"], FIRST_PAGE)
        _keep_open(template_vault)

        held = _refusal(lambda: _claim(template_vault))
        listed = read_flight(VaultVcs(template_vault), TOPIC).open_claims.items

        assert held.code is ErrorCode.CLAIM_HELD
        assert [item.branch for item in listed] == [opened["candidate"]]
        _publish(template_vault)
        assert read_flight(VaultVcs(template_vault), TOPIC).open_claims.items == ()

    def test_an_unclean_copy_refuses_the_publish_until_its_files_are_committed(
        self, template_vault: Path
    ) -> None:
        opened = _claim(template_vault)
        _write(template_vault, opened["candidate"], FIRST_PAGE)
        _changed_copy(Path(opened["copy"]))
        tips_before = _tips(template_vault)

        refused = _refusal(lambda: _publish(template_vault))

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        assert UncleanCondition.CLAIM_UNCOMMITTED.value in refused.message
        assert _tips(template_vault) == tips_before and Path(opened["copy"]).is_dir()
        run_git(Path(opened["copy"]), "add", "-A")
        run_git(Path(opened["copy"]), "commit", "-q", "-m", "keep the file")
        assert _publish(template_vault)["claim"]["result"] == "published"


class TestClaimingWorkAgain:
    def test_a_second_claim_of_a_published_item_starts_clean_and_notes_the_work_awaiting_the_gate(
        self, template_vault: Path
    ) -> None:
        first = _claim(template_vault)
        _write(template_vault, first["candidate"], FIRST_PAGE)
        published = _publish(template_vault)["claim"]["published_branch"]

        second = _claim(template_vault)

        assert second["candidate"] == first["candidate"]
        assert second["base_commit"] == git_head_sha(template_vault)
        assert second["restored_from"] is None
        assert [(note["note"], note["branch"]) for note in second["notes"]] == [
            ("awaiting_gate", published)
        ]
        assert Path(second["copy"]).is_dir()
        assert not (Path(second["copy"]) / TOPIC / f"{FIRST_PAGE}.md").exists()
        assert published in _tips(template_vault)

    def test_a_claim_of_refused_work_reads_the_earlier_pages_and_publishes_them_with_its_own(
        self, template_vault: Path
    ) -> None:
        first = _claim(template_vault)
        _write(template_vault, first["candidate"], FIRST_PAGE)
        tip = _tips(template_vault)[first["candidate"]]
        published = _publish(template_vault)["claim"]["published_branch"]
        refused = names.refused_branch(TOPIC, ITEM, tip)
        run_git(template_vault, "branch", "-m", published, refused)  # the gate kept it for rework

        again = _claim(template_vault)

        assert again["restored_from"] == refused and again["base_commit"] == tip
        handle = again["candidate"]
        assert _the_page_on(template_vault, handle, FIRST_PAGE) == CONTENT
        assert not _the_default_branch_holds(template_vault, FIRST_PAGE)
        assert _tips(template_vault)[refused] == tip
        _write(template_vault, handle, SECOND_PAGE)
        ended = _publish(template_vault)
        assert ended["claim"]["commits"] == 2
        assert len(_commits_of(template_vault, ended["claim"]["published_branch"])) == 2
