"""The claim with apply: the branch, its own copy, the start from refused work, and the race.

A claim makes a branch and a registered copy of the vault on it, and nothing else: no commit, no
move of the default branch, no change in the vault's own checkout. When the item has refused (or
failed) work awaiting rework the claim starts from that work's newest commit and names it; the
kept branch itself never moves. Two processes claiming one item at once leave exactly one winner.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core import format_level
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.session import claim as claim_module
from knotica.core.session.claim import claim
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
COPY_ROOT = (".knotica", "worktrees")
WHEN = "2026-12-10T10:00:00+0000"
LATER = "2026-12-12T10:00:00+0000"
SHORT_WAIT = 0.3
CONTENDERS = 3

# One contender of a race: it says it is ready, waits to be released, then claims once.
_CONTENDER = textwrap.dedent(
    """
    import json, sys
    from knotica.core.errors import KnoticaError
    from knotica.core.session.claim import claim
    from knotica.store import LocalFSStore

    vault, topic, item = sys.argv[1:4]
    print("ready", flush=True)
    sys.stdin.readline()
    try:
        answer = claim(LocalFSStore(vault), vault, topic, item, mode="apply")
        print(json.dumps({"code": None, "copy": answer["copy"]}))
    except KnoticaError as refused:
        print(json.dumps({"code": refused.code.value, "copy": None}))
    """
)


def _apply(vault: Path, item: str, topic: str = TOPIC) -> dict[str, Any]:
    return claim(LocalFSStore(vault), vault, topic, item, mode="apply")


def _refusal(vault: Path, item: str, *, topic: str = TOPIC, mode: str = "apply") -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        claim(LocalFSStore(vault), vault, topic, item, mode=mode)
    return refused.value


def _vault_as_a_person_sees_it(vault: Path) -> tuple[str, ...]:
    """What the vault's own checkout shows: where HEAD is, what it holds, what git lists as new."""
    return (
        run_git(vault, "symbolic-ref", "HEAD"),
        git_head_sha(vault),
        str(git_commit_count(vault)),
        run_git(vault, "ls-files", "-s"),
        git_status_porcelain(vault),
    )


def _every_ref(vault: Path) -> str:
    return run_git(vault, "for-each-ref")


def _at(monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    monkeypatch.setenv("GIT_AUTHOR_DATE", when)
    monkeypatch.setenv("GIT_COMMITTER_DATE", when)


def _commit(vault: Path, name: str, body: str) -> str:
    page = vault / TOPIC / f"{name}.md"
    page.write_text(f"{body}\n", encoding="utf-8")
    run_git(vault, "add", str(page.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", f"add {name}")
    return run_git(vault, "rev-parse", "HEAD").strip()


def _kept_work(
    vault: Path,
    item: str,
    *,
    builder: Callable[[str, str, str], str] = names.refused_branch,
    pages: tuple[str, ...] = ("kept-page",),
) -> str:
    """Work kept for rework: ``pages`` committed off the default branch, under a kept name."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "switch", "-q", "-c", "scratch/kept", default)
    tip = ""
    for page in pages:
        tip = _commit(vault, page, f"kept {page}")
    run_git(vault, "switch", "-q", default)
    kept = builder(TOPIC, item, tip)
    run_git(vault, "branch", "-m", "scratch/kept", kept)
    return kept


def _a_commit_off_the_default_branch(vault: Path) -> str:
    default = VaultVcs(vault).default_branch()
    run_git(vault, "switch", "-q", "-c", "scratch/one", default)
    tip = _commit(vault, "shared-page", "shared")
    run_git(vault, "switch", "-q", default)
    run_git(vault, "branch", "-D", "scratch/one")
    return tip


def _copy_of(vault: Path, branch: str) -> Path:
    for worktree in VaultVcs(vault).list_worktrees():
        if worktree.get("branch") == branch:
            return Path(worktree["path"])
    raise AssertionError(f"no worktree of the vault is on {branch}")


class TestTheBranchAndItsCopy:
    def test_the_claim_is_a_branch_at_the_default_tip_with_a_registered_copy_on_it(
        self, template_vault: Path
    ) -> None:
        vcs = VaultVcs(template_vault)
        default_tip = vcs.ref_sha(vcs.default_branch())

        answer = _apply(template_vault, "g-001")

        branch = names.claim_branch(TOPIC, "g-001")
        assert answer["candidate"] == branch
        assert answer["mode"] == "apply"
        assert answer["base_commit"] == default_tip
        assert answer["restored_from"] is None
        assert answer["notes"] == []
        assert vcs.ref_sha(branch) == default_tip
        assert Path(answer["copy"]).resolve() == _copy_of(template_vault, branch).resolve()
        assert (
            run_git(Path(answer["copy"]), "symbolic-ref", "HEAD").strip() == f"refs/heads/{branch}"
        )

    def test_the_copy_is_an_absolute_path_under_the_folder_copies_lie_in(
        self, template_vault: Path
    ) -> None:
        copy = Path(_apply(template_vault, "g-001")["copy"])

        assert copy.is_absolute() and copy.is_dir()
        assert copy.parent == template_vault.resolve().joinpath(*COPY_ROOT, TOPIC)

    def test_the_claim_leaves_the_vaults_own_checkout_and_the_default_branch_as_they_were(
        self, template_vault: Path
    ) -> None:
        before = _vault_as_a_person_sees_it(template_vault)

        _apply(template_vault, "g-001")

        assert _vault_as_a_person_sees_it(template_vault) == before
        assert git_status_porcelain(template_vault) == ""

    def test_the_claim_makes_no_commit_so_the_branch_holds_none_of_its_own(
        self, template_vault: Path
    ) -> None:
        branch = _apply(template_vault, "g-001")["candidate"]

        default = VaultVcs(template_vault).default_branch()
        assert run_git(template_vault, "rev-list", f"{default}..{branch}").strip() == ""

    def test_a_name_with_slashes_and_dots_gets_a_copy_directly_under_the_topics_folder(
        self, template_vault: Path
    ) -> None:
        copy = Path(_apply(template_vault, "team/g.1")["copy"])

        assert copy.parent == template_vault.resolve().joinpath(*COPY_ROOT, TOPIC)
        assert "team" not in copy.name and "g.1" not in copy.name

    def test_a_longest_name_gets_a_copy_all_the_same(self, template_vault: Path) -> None:
        assert Path(_apply(template_vault, "w" * 64)["copy"]).is_dir()

    def test_the_folder_derives_from_the_folded_name_not_from_the_name_as_given(
        self, template_vault: Path
    ) -> None:
        upper = _apply(template_vault, "G-001")
        upper_folder = Path(upper["copy"]).name
        run_git(template_vault, "worktree", "remove", upper["copy"])
        run_git(template_vault, "branch", "-D", upper["candidate"])

        lower = _apply(template_vault, "g-001")

        assert Path(lower["copy"]).name == upper_folder
        assert lower["candidate"] != upper["candidate"]

    def test_two_items_get_two_folders(self, template_vault: Path) -> None:
        first = Path(_apply(template_vault, "g-001")["copy"])
        second = Path(_apply(template_vault, "g-002")["copy"])

        assert first != second

    def test_a_claim_of_another_topic_does_not_get_this_topics_folder(
        self, template_vault: Path
    ) -> None:
        (template_vault / "agentic").mkdir()

        other = Path(_apply(template_vault, "g-001", topic="agentic")["copy"])

        assert other.parent.name == "agentic"

    def test_the_dry_run_names_no_copy_and_makes_none(self, template_vault: Path) -> None:
        before = _every_ref(template_vault)

        answer = claim(LocalFSStore(template_vault), template_vault, TOPIC, "g-001", mode="dry-run")

        assert "copy" not in answer
        assert _every_ref(template_vault) == before
        assert not template_vault.joinpath(*COPY_ROOT).exists()


class TestWhatTheApplyRefuses:
    def test_a_second_claim_of_the_item_is_refused_as_held_and_changes_nothing(
        self, template_vault: Path
    ) -> None:
        first = _apply(template_vault, "g-001")
        refs, seen = _every_ref(template_vault), _vault_as_a_person_sees_it(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.CLAIM_HELD
        assert first["candidate"] in refused.message
        assert (_every_ref(template_vault), _vault_as_a_person_sees_it(template_vault)) == (
            refs,
            seen,
        )

    def test_a_name_differing_only_in_letter_case_is_refused_as_held(
        self, template_vault: Path
    ) -> None:
        _apply(template_vault, "g-001")

        assert _refusal(template_vault, "G-001").code is ErrorCode.CLAIM_HELD

    @pytest.mark.parametrize(("held", "asked"), [("team", "team/x"), ("team/x", "team")])
    def test_a_name_that_cannot_lie_beside_the_claims_is_refused_as_held(
        self, held: str, asked: str, template_vault: Path
    ) -> None:
        _apply(template_vault, held)

        assert _refusal(template_vault, asked).code is ErrorCode.CLAIM_HELD

    @pytest.mark.parametrize("name", ["", "w" * 65, "has space", "two..dots", "trailing/"])
    def test_a_bad_name_is_refused_writing_nothing(self, name: str, template_vault: Path) -> None:
        before = _every_ref(template_vault)

        refused = _refusal(template_vault, name)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert _every_ref(template_vault) == before
        assert not template_vault.joinpath(*COPY_ROOT).exists()

    def test_an_unknown_topic_is_refused_writing_nothing(self, template_vault: Path) -> None:
        before = _every_ref(template_vault)

        refused = _refusal(template_vault, "g-001", topic="no-such-topic")

        assert refused.code is ErrorCode.TOPIC_NOT_FOUND
        assert _every_ref(template_vault) == before
        assert not template_vault.joinpath(*COPY_ROOT).exists()

    def test_a_build_below_the_writer_floor_is_refused_writing_nothing(
        self, template_vault: Path
    ) -> None:
        above = int(format_level.FORMAT_LEVEL) + 1
        (template_vault / ".knotica" / "format.json").write_text(
            json.dumps({"writer_floor": above}), encoding="utf-8"
        )
        before = _every_ref(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.WRITER_FLOOR
        assert _every_ref(template_vault) == before
        assert not template_vault.joinpath(*COPY_ROOT).exists()

    def test_a_vault_whose_lock_is_held_past_the_wait_is_refused_as_busy_writing_nothing(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        held, release = threading.Event(), threading.Event()

        def hold() -> None:
            with vault_mutation_span(template_vault):
                held.set()
                release.wait(timeout=10)

        def span_with_a_short_wait(vault_root: Path, **options: Any) -> Any:
            return vault_mutation_span(vault_root, lock_timeout=SHORT_WAIT, **options)

        monkeypatch.setattr(claim_module, "vault_mutation_span", span_with_a_short_wait)
        holder = threading.Thread(target=hold)
        holder.start()
        try:
            assert held.wait(timeout=10)
            before = _every_ref(template_vault)

            refused = _refusal(template_vault, "g-001")

            assert refused.code is ErrorCode.LOCK_BUSY
            assert _every_ref(template_vault) == before
        finally:
            release.set()
            holder.join()

    def test_a_branch_the_decision_missed_is_still_refused_as_held_by_git_itself(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch = names.claim_branch(TOPIC, "g-001")
        run_git(template_vault, "branch", branch, VaultVcs(template_vault).default_branch())
        monkeypatch.setattr(claim_module, "open_claim_names", lambda vcs, topic: [])
        before = _every_ref(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.CLAIM_HELD
        assert branch in refused.message
        assert _every_ref(template_vault) == before
        assert not template_vault.joinpath(*COPY_ROOT).exists()

    def test_any_other_failure_to_make_the_copy_is_a_git_error_that_leaves_no_branch(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def cannot(*_args: object, **_kwargs: object) -> VaultVcs:
            raise GitError("fatal: could not create work tree dir")

        monkeypatch.setattr(VaultVcs, "add_worktree", cannot)
        before = _every_ref(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.GIT_ERROR
        assert "could not create work tree dir" in refused.message
        assert refused.fix.strip()
        assert _every_ref(template_vault) == before


class TestTwoClaimsAtOnce:
    def _race(self, vault: Path, items: list[str]) -> list[dict[str, Any]]:
        """One process per item name, all released together; each one's answer."""
        children = [
            subprocess.Popen(  # noqa: S603 -- this interpreter running a fixed script
                [sys.executable, "-c", _CONTENDER, str(vault), TOPIC, item],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            for item in items
        ]
        for child in children:
            assert child.stdout is not None and child.stdout.readline().strip() == "ready"
        for child in children:
            assert child.stdin is not None
            child.stdin.write("\n")
            child.stdin.flush()
        answers = []
        for child in children:
            out, _ = child.communicate(timeout=60)
            assert child.returncode == 0, out
            answers.append(json.loads(out.strip().splitlines()[-1]))
        return answers

    @pytest.mark.parametrize("round_", range(2))
    def test_of_several_processes_claiming_one_item_exactly_one_wins_and_the_rest_are_held(
        self, round_: int, template_vault: Path
    ) -> None:
        item = f"race-{round_}"
        answers = self._race(template_vault, [item, item.upper(), item])

        winners = [answer for answer in answers if answer["code"] is None]
        assert len(winners) == 1
        assert [answer["code"] for answer in answers if answer["code"]] == [
            ErrorCode.CLAIM_HELD.value
        ] * (CONTENDERS - 1)
        claims = run_git(template_vault, "for-each-ref", "--format=%(refname)", "refs/heads/work/")
        assert len(claims.split()) == 1
        assert len(VaultVcs(template_vault).list_worktrees()) == 2
        assert Path(winners[0]["copy"]).is_dir()


class TestTheStartFromRefusedWork:
    def test_refused_work_awaiting_rework_is_where_the_claim_starts_and_the_answer_says_so(
        self, template_vault: Path
    ) -> None:
        refused = _kept_work(template_vault, "g-001", pages=("p1", "p2"))
        refused_tip = VaultVcs(template_vault).ref_sha(refused)

        answer = _apply(template_vault, "g-001")

        branch = answer["candidate"]
        assert answer["restored_from"] == refused
        assert answer["base_commit"] == refused_tip
        assert VaultVcs(template_vault).ref_sha(branch) == refused_tip
        copy = Path(answer["copy"])
        assert (copy / TOPIC / "p1.md").is_file() and (copy / TOPIC / "p2.md").is_file()

    def test_the_refused_works_branch_and_commits_stay_as_they_were(
        self, template_vault: Path
    ) -> None:
        refused = _kept_work(template_vault, "g-001", pages=("p1", "p2"))
        tip = VaultVcs(template_vault).ref_sha(refused)

        _apply(template_vault, "g-001")

        assert VaultVcs(template_vault).ref_sha(refused) == tip
        assert (
            run_git(template_vault, "rev-list", "--count", refused).strip()
            == run_git(template_vault, "rev-list", "--count", tip).strip()
        )

    def test_the_vaults_own_checkout_is_untouched_by_a_claim_that_starts_from_refused_work(
        self, template_vault: Path
    ) -> None:
        _kept_work(template_vault, "g-001")
        before = _vault_as_a_person_sees_it(template_vault)

        _apply(template_vault, "g-001")

        assert _vault_as_a_person_sees_it(template_vault) == before

    def test_the_dry_run_names_the_refused_work_and_writes_nothing(
        self, template_vault: Path
    ) -> None:
        refused = _kept_work(template_vault, "g-001")
        refs = _every_ref(template_vault)

        answer = claim(LocalFSStore(template_vault), template_vault, TOPIC, "g-001", mode="dry-run")

        assert answer["restored_from"] == refused
        assert answer["base_commit"] == VaultVcs(template_vault).ref_sha(refused)
        assert _every_ref(template_vault) == refs

    def test_work_whose_evaluation_failed_is_a_start_all_the_same(
        self, template_vault: Path
    ) -> None:
        failed = _kept_work(template_vault, "g-001", builder=names.failed_branch)

        assert _apply(template_vault, "g-001")["restored_from"] == failed

    def test_of_two_kept_works_the_claim_starts_from_the_newer(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _at(monkeypatch, WHEN)
        _kept_work(template_vault, "g-001", pages=("old-page",))
        _at(monkeypatch, LATER)
        newer = _kept_work(template_vault, "g-001", builder=names.failed_branch, pages=("new",))

        assert _apply(template_vault, "g-001")["restored_from"] == newer

    def test_the_refused_work_is_found_whatever_the_letter_case_of_either_name(
        self, template_vault: Path
    ) -> None:
        refused = _kept_work(template_vault, "G-001")

        assert _apply(template_vault, "g-001")["restored_from"] == refused

    def test_refused_work_of_another_item_is_not_a_start(self, template_vault: Path) -> None:
        _kept_work(template_vault, "g-002")
        vcs = VaultVcs(template_vault)

        answer = _apply(template_vault, "g-001")

        assert answer["restored_from"] is None
        assert answer["base_commit"] == vcs.ref_sha(vcs.default_branch())

    def test_refused_work_the_default_branch_already_holds_is_not_a_start(
        self, template_vault: Path
    ) -> None:
        refused = _kept_work(template_vault, "g-001")
        default = VaultVcs(template_vault).default_branch()
        run_git(template_vault, "merge", "-q", "--ff-only", refused)

        answer = _apply(template_vault, "g-001")

        assert answer["restored_from"] is None
        assert answer["base_commit"] == VaultVcs(template_vault).ref_sha(default)

    def test_with_more_awaiting_rework_than_a_listing_shows_the_item_is_still_found(
        self, template_vault: Path
    ) -> None:
        tip = _a_commit_off_the_default_branch(template_vault)
        for number in range(25):
            run_git(
                template_vault, "branch", names.refused_branch(TOPIC, f"item-{number:02}", tip), tip
            )

        answer = _apply(template_vault, "item-24")

        assert answer["restored_from"] == names.refused_branch(TOPIC, "item-24", tip)


class TestPublishedWorkAwaitingTheGate:
    def test_an_item_with_published_work_starts_from_the_default_tip_and_notes_the_work(
        self, template_vault: Path
    ) -> None:
        published = _kept_work(template_vault, "g-001", builder=names.published_branch)
        vcs = VaultVcs(template_vault)

        answer = _apply(template_vault, "g-001")

        assert answer["restored_from"] is None
        assert answer["base_commit"] == vcs.ref_sha(vcs.default_branch())
        assert answer["notes"] == [
            {
                "note": "awaiting_gate",
                "branch": published,
                "message": (
                    f"g-001 has published work awaiting the gate on {published}; "
                    "this claim starts without it."
                ),
            }
        ]

    def test_refused_work_of_an_item_that_has_published_work_is_not_a_start(
        self, template_vault: Path
    ) -> None:
        _kept_work(template_vault, "g-001", pages=("old",))
        published = _kept_work(
            template_vault, "g-001", builder=names.published_branch, pages=("new",)
        )

        answer = _apply(template_vault, "g-001")

        assert answer["restored_from"] is None
        assert [note["branch"] for note in answer["notes"]] == [published]

    def test_the_dry_run_gives_the_same_note(self, template_vault: Path) -> None:
        published = _kept_work(template_vault, "g-001", builder=names.published_branch)

        answer = claim(LocalFSStore(template_vault), template_vault, TOPIC, "g-001", mode="dry-run")

        assert [note["branch"] for note in answer["notes"]] == [published]

    def test_published_work_of_another_item_gives_no_note(self, template_vault: Path) -> None:
        _kept_work(template_vault, "g-002", builder=names.published_branch)

        assert _apply(template_vault, "g-001")["notes"] == []

    def test_with_more_published_work_than_a_listing_shows_the_item_is_still_noted(
        self, template_vault: Path
    ) -> None:
        tip = _a_commit_off_the_default_branch(template_vault)
        for number in range(25):
            run_git(
                template_vault,
                "branch",
                names.published_branch(TOPIC, f"item-{number:02}", tip),
                tip,
            )

        notes = _apply(template_vault, "item-24")["notes"]

        assert [note["branch"] for note in notes] == [names.published_branch(TOPIC, "item-24", tip)]
