# ruff: noqa: F401, F811 -- the repair tests' fixture is imported, then used by name as a parameter
"""What the repair reads of a vault, on scratch vaults with a local bare upstream.

``read_facts`` turns a vault's history, its default branch's records and its work tree into the
facts the plan is taken from; ``changes`` says which paths the flagged commits changed and which
of them a person kept. The vault tests drive the first through ``preview``, which reads and
writes nothing else; the ``changes`` tests are pure, on commits built by hand.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
from support.vault import git_head_sha, run_git
from test_unattended_repair import (
    OTHER,
    PERSON,
    TOPIC,
    World,
    _kinds,
    _plan_id,
    _text,
    _unattended_commits,
    world,
)

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_heartbeat import write_heartbeat
from knotica.core.loop_state import loop_state_path
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations import unattended_repair_read
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.vcs import VaultVcs
from knotica.core.vcs_history import HistoryRow

FLAGGED = "f" * 40
PUSHED = "e" * 40
LATER = "a" * 40
BASE = "b" * 40
SIDE = "c" * 40
PERSONS = render_trailer_block(PERSON, TransactionOperation.REPAIR)


def _row(sha: str, *paths: str, parents: tuple[str, ...] = (), trailers: str = "") -> HistoryRow:
    return HistoryRow(sha, 0, parents, trailers, frozenset(path.encode() for path in paths))


def _changes(
    rows: list[HistoryRow], sources: set[str], unpushed: set[str] | None = None
) -> unattended_repair_read.Changes:
    """``changes`` over ``rows``, every one of them unpushed unless ``unpushed`` says which are."""
    return unattended_repair_read.changes(
        rows, sources, {row.sha for row in rows} if unpushed is None else unpushed
    )


class TestWhatThePlanIsTakenFrom:
    def test_a_tracked_file_with_an_uncommitted_change_blocks_the_plan_and_names_the_repair(
        self, world: World
    ) -> None:
        _unattended_commits(world)
        (world.vault / "log.md").write_text("changed by hand\n", encoding="utf-8")

        answer = world.preview()

        assert (answer["scenario"], answer["actions"]) == ("blocked_dirty", [])
        assert "knotica tend doctor repair" in str(answer["left"])

    def test_an_untracked_file_does_not_block_the_plan(self, world: World) -> None:
        _unattended_commits(world)
        (world.vault / "scratch.txt").write_text("not tracked\n", encoding="utf-8")

        assert world.preview()["scenario"] == "undo"

    def test_a_merge_in_progress_blocks_the_plan(self, world: World) -> None:
        _unattended_commits(world)
        (world.vault / ".git" / "MERGE_HEAD").write_text(git_head_sha(world.vault) + "\n")

        assert world.preview()["scenario"] == "blocked_dirty"

    def test_a_runner_alive_on_a_topic_switched_off_blocks_the_plan(self, world: World) -> None:
        _unattended_commits(world)
        write_heartbeat(world.vault, TOPIC, interval_seconds=3600)

        answer = world.preview()

        assert (answer["scenario"], answer["actions"]) == ("blocked_runner", [])
        assert [row["topic"] for row in answer["left"]] == [TOPIC]

    def test_a_loop_state_that_moved_with_no_flagged_commit_gives_a_restore(
        self, world: World
    ) -> None:
        world.loop_state(band=None)

        answer = world.preview()

        assert answer["scenario"] == "restore"
        assert _kinds(answer) == ["restore_band"]
        assert answer["actions"][0]["topic"] == TOPIC

    def test_a_topic_switched_on_is_switched_off_first(self, world: World) -> None:
        switch_autonomy(world.store, world.vault, topic=TOPIC, state="on", principal=PERSON)
        world.push()
        world.loop_state(band=None)

        assert _kinds(world.preview()) == ["switch_off", "restore_band"]

    def test_a_policy_that_moved_is_restored_to_the_references(self, world: World) -> None:
        world.loop_state(baseline_policy="best")

        answer = world.preview()

        assert _kinds(answer) == ["restore_policy"]
        assert answer["actions"][0]["policy"] == "latest"

    def test_a_band_whose_measurement_record_is_gone_is_left_not_restored(
        self, world: World
    ) -> None:
        run_git(world.vault, "rm", "-q", "-r", f"{TOPIC}/.knotica/noise")
        run_git(world.vault, "commit", "-q", "-m", "a record is lost")
        world.loop_state(band=None)

        answer = world.preview()

        assert answer["actions"] == []
        assert (TOPIC, "band") in [(row["topic"], row["kind"]) for row in answer["left"]]

    def test_a_golden_set_that_is_not_the_bands_is_left_not_restored(self, world: World) -> None:
        world.commit({f"{TOPIC}/.knotica/datasets/MANIFEST.json": json.dumps({"sha256": "b" * 64})})
        world.loop_state(band=None)

        answer = world.preview()

        assert answer["actions"] == []
        assert (TOPIC, "band") in [(row["topic"], row["kind"]) for row in answer["left"]]

    def test_a_loop_state_this_build_cannot_read_refuses_the_plan(self, world: World) -> None:
        world.commit({loop_state_path(TOPIC): '{"topic": '})
        before = world.footprint()

        with pytest.raises(KnoticaError) as refused:
            world.preview()

        assert refused.value.code is ErrorCode.RECORD_UNREADABLE
        assert world.footprint() == before

    def test_a_history_that_cannot_be_read_gives_no_plan(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            unattended_repair_read,
            "read_vault_history",
            lambda *_, **__: unattended_repair_read.HistoryUnavailable("git failed"),
        )

        with pytest.raises(KnoticaError) as refused:
            world.preview()

        assert refused.value.code is ErrorCode.GIT_ERROR


class TestWhatTheFlaggedCommitsChanged:
    def test_a_path_a_person_changed_after_a_flagged_commit_is_kept_not_restored(self) -> None:
        rows = [
            _row(LATER, "a/page.md", parents=(FLAGGED,), trailers=PERSONS),
            _row(FLAGGED, "a/page.md", "b/other.md", parents=(BASE,)),
            _row(BASE),
        ]

        found = _changes(rows, {FLAGGED})

        assert dict(found.restored) == {"b/other.md": BASE}
        assert dict(found.kept) == {"a/page.md": FLAGGED}

    def test_a_path_a_person_changed_before_the_flagged_commit_goes_back_to_what_they_left(
        self,
    ) -> None:
        rows = [
            _row(FLAGGED, "a/page.md", parents=(LATER,)),
            _row(LATER, "a/page.md", parents=(BASE,), trailers=PERSONS),
            _row(BASE),
        ]

        found = _changes(rows, {FLAGGED})

        assert dict(found.restored) == {"a/page.md": LATER}
        assert not found.kept

    def test_each_path_goes_back_to_the_parent_of_the_oldest_flagged_commit_that_changed_it(
        self,
    ) -> None:
        newest = "d" * 40
        rows = [
            _row(newest, "a/page.md", "b/other.md", parents=(LATER,)),
            _row(LATER, "a/page.md", parents=(FLAGGED,), trailers=PERSONS),
            _row(FLAGGED, "b/other.md", parents=(BASE,)),
            _row(BASE),
        ]

        found = _changes(rows, {newest, FLAGGED})

        assert dict(found.restored) == {"a/page.md": LATER, "b/other.md": BASE}
        assert not found.kept

    def test_a_path_a_person_changed_on_a_branch_a_flagged_merge_brought_in_is_kept(self) -> None:
        rows = [
            _row(FLAGGED, "a/page.md", "b/loop.md", parents=(BASE, SIDE)),
            _row(SIDE, "a/page.md", parents=(BASE,), trailers=PERSONS),
            _row(BASE),
        ]

        found = _changes(rows, {FLAGGED})

        assert dict(found.restored) == {"b/loop.md": BASE}
        assert dict(found.kept) == {"a/page.md": FLAGGED}

    def test_a_path_a_flagged_commit_made_in_a_history_with_no_parent_goes_back_to_none(
        self,
    ) -> None:
        found = _changes([_row(FLAGGED, "a/page.md")], {FLAGGED})

        assert dict(found.restored) == {"a/page.md": None}

    def test_a_path_a_pushed_commit_without_trailers_changed_after_a_flagged_merge_is_kept(
        self,
    ) -> None:
        rows = [
            _row(FLAGGED, "a/page.md", "a/y.md", parents=(BASE, PUSHED)),
            _row(PUSHED, "a/page.md", "a/y.md", parents=(BASE,)),
            _row(BASE),
        ]

        found = _changes(rows, {FLAGGED}, unpushed={FLAGGED})

        assert not found.restored
        assert dict(found.kept) == {"a/page.md": FLAGGED, "a/y.md": FLAGGED}

    def test_an_unpushed_commit_without_trailers_that_is_not_flagged_keeps_nothing(self) -> None:
        rows = [
            _row(LATER, "a/page.md", parents=(FLAGGED,)),
            _row(FLAGGED, "a/page.md", parents=(BASE,)),
            _row(BASE),
        ]

        found = _changes(rows, {FLAGGED})

        assert dict(found.restored) == {"a/page.md": BASE}
        assert not found.kept

    def test_the_log_and_the_records_only_a_person_sets_are_in_neither_list(self) -> None:
        rows = [_row(FLAGGED, "log.md", ".knotica/format.json", f"{TOPIC}/.knotica/autonomy.json")]

        found = _changes(rows, {FLAGGED})

        assert not found.restored and not found.kept


class TestARevertNeverRewindsAPerson:
    def test_a_page_a_person_created_between_two_flagged_commits_stays_as_they_left_it(
        self, world: World
    ) -> None:
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit({f"{OTHER}/persons-page.md": "a person's page\n"}, by=PERSON)
        world.commit({f"{OTHER}/persons-page.md": "a person's page\nthe loop's line\n"})
        answer = world.preview()
        assert answer["scenario"] == "revert"

        world.apply(_plan_id(answer))

        assert _text(world, f"{OTHER}/persons-page.md") == "a person's page\n"
        assert not (world.vault / TOPIC / "loop.md").exists()

    def test_an_edit_a_person_made_between_two_flagged_commits_is_not_rewound_to_the_pushed_text(
        self, world: World
    ) -> None:
        shared = f"{OTHER}/shared.md"
        world.commit({shared: "base text\n"}, by=PERSON)
        world.push()
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit({shared: "Y\n"}, by=PERSON)
        world.commit({shared: "Y\nthe loop's line\n"})

        world.apply(_plan_id(world.preview()))

        assert _text(world, shared) == "Y\n"
        assert not (world.vault / TOPIC / "loop.md").exists()

    def test_a_page_a_person_made_on_a_branch_a_hand_merge_brought_in_is_kept_and_left_under_paths(
        self, world: World
    ) -> None:
        branch = run_git(world.vault, "branch", "--show-current").strip()
        run_git(world.vault, "checkout", "-q", "-b", "side")
        world.commit({f"{OTHER}/side-page.md": "a person's page\n"}, by=PERSON)
        run_git(world.vault, "checkout", "-q", branch)
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        run_git(world.vault, "merge", "-q", "--no-ff", "-m", "merge by hand", "side")
        answer = world.preview()
        assert answer["scenario"] == "revert"
        assert (OTHER, "paths") in [(row["topic"], row["kind"]) for row in answer["left"]]

        world.apply(_plan_id(answer))

        assert _text(world, f"{OTHER}/side-page.md") == "a person's page\n"
        assert not (world.vault / TOPIC / "loop.md").exists()


class TestAnUndoNeverDropsAnotherMachinesPushedWork:
    def test_a_hand_merge_of_fetched_upstream_commits_previews_revert_and_its_apply_succeeds(
        self, world: World
    ) -> None:
        branch = run_git(world.vault, "branch", "--show-current").strip()
        other = world.origin.parent / "other-machine"
        run_git(world.origin.parent, "clone", "-q", str(world.origin), str(other))
        run_git(other, "config", "user.name", "another machine")
        run_git(other, "config", "user.email", "other@example.invalid")
        (other / OTHER).mkdir(exist_ok=True)
        (other / OTHER / "elsewhere.md").write_text("another machine's page\n", encoding="utf-8")
        run_git(other, "add", "--", OTHER)
        run_git(other, "commit", "-q", "-m", "work on another machine", "-m", PERSONS)
        run_git(other, "push", "-q", "origin", f"HEAD:{branch}")
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        run_git(world.vault, "fetch", "-q", "origin")
        run_git(world.vault, "merge", "-q", "--no-ff", "-m", "merge by hand", f"origin/{branch}")
        pushed = run_git(world.vault, "rev-parse", f"origin/{branch}").strip()

        answer = world.preview()
        assert (answer["scenario"], _kinds(answer)) == ("revert", ["revert"])
        done = world.apply(_plan_id(answer))

        assert [a["kind"] for a in done["done"]] == ["revert"]
        assert _text(world, f"{OTHER}/elsewhere.md") == "another machine's page\n"
        assert not (world.vault / TOPIC / "loop.md").exists()
        assert pushed in run_git(world.vault, "rev-list", "HEAD").split()


def _other_machine_pushes(world: World, files: dict[str, str]) -> str:
    """A clone of the upstream commits ``files`` with no trailer block and pushes; the branch it pushed to."""
    branch = run_git(world.vault, "branch", "--show-current").strip()
    other = world.origin.parent / "other-machine"
    run_git(world.origin.parent, "clone", "-q", str(world.origin), str(other))
    run_git(other, "config", "user.name", "another machine")
    run_git(other, "config", "user.email", "other@example.invalid")
    for name, text in files.items():
        (other / name).parent.mkdir(parents=True, exist_ok=True)
        (other / name).write_text(text, encoding="utf-8")
        run_git(other, "add", "--", name)
    run_git(other, "commit", "-q", "-m", "work on another machine")
    run_git(other, "push", "-q", "origin", f"HEAD:{branch}")
    return branch


class TestARevertNeverRemovesAPushedCommitsWork:
    def test_a_pushed_commit_without_trailers_that_a_flagged_hand_merge_brought_in_is_kept(
        self, world: World
    ) -> None:
        branch = _other_machine_pushes(
            world, {f"{OTHER}/page.md": "edited elsewhere\n", f"{OTHER}/y.md": "added elsewhere\n"}
        )
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        run_git(world.vault, "fetch", "-q", "origin")
        run_git(world.vault, "merge", "-q", "--no-ff", "-m", "merge by hand", f"origin/{branch}")
        answer = world.preview()
        assert answer["scenario"] == "revert"

        world.apply(_plan_id(answer))

        assert _text(world, f"{OTHER}/page.md") == "edited elsewhere\n"
        assert _text(world, f"{OTHER}/y.md") == "added elsewhere\n"
        assert not (world.vault / TOPIC / "loop.md").exists()
        assert world.preview()["scenario"] == "nothing"


def _work_tree_block(answer: dict[str, Any]) -> str:
    """The one row a blocked plan leaves about the work tree: its text, with the row checked."""
    (row,) = answer["left"]
    assert (row["topic"], row["kind"]) == (None, "work_tree")
    return str(row["fix"])


class TestEachCauseOfABlockedWorkTreeIsNamedInItsOwnWords:
    def test_a_work_tree_off_the_default_branch_is_told_to_check_the_branch_out(
        self, world: World
    ) -> None:
        _unattended_commits(world)
        run_git(world.vault, "checkout", "-q", "-b", "draft")

        words = _work_tree_block(world.preview())

        assert "default branch" in words
        assert "uncommitted" not in words and "tracked" not in words

    def test_an_untracked_file_in_the_way_is_told_to_be_moved_not_committed_as_a_change(
        self, world: World
    ) -> None:
        page = f"{TOPIC}/page.md"
        world.commit({page: "a page\n"}, by=PERSON)
        world.push()
        run_git(world.vault, "rm", "-q", page)
        run_git(world.vault, "commit", "-q", "-m", "the loop removes it")
        (world.vault / page).write_text("a person's untracked draft\n", encoding="utf-8")

        words = _work_tree_block(world.preview())

        assert "untracked" in words
        assert "uncommitted" not in words and "restores them" not in words

    def test_a_merge_in_progress_is_told_to_finish_or_abort_the_merge(self, world: World) -> None:
        _unattended_commits(world)
        (world.vault / ".git" / "MERGE_HEAD").write_text(git_head_sha(world.vault) + "\n")

        words = _work_tree_block(world.preview())

        assert "merge" in words
        assert "uncommitted" not in words

    def test_a_tracked_change_keeps_its_words_naming_the_repair_that_restores_it(
        self, world: World
    ) -> None:
        _unattended_commits(world)
        (world.vault / "log.md").write_text("changed by hand\n", encoding="utf-8")

        words = _work_tree_block(world.preview())

        assert "uncommitted changes to tracked files" in words
        assert "knotica tend doctor repair" in words


class TestTheWorkTreeMustBeOnTheDefaultBranch:
    def _a_revert_is_offered(self, world: World) -> str:
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit({f"{OTHER}/persons.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()
        assert answer["scenario"] == "revert"
        return _plan_id(answer)

    def test_a_work_tree_on_another_branch_blocks_the_plan_and_no_commit_lands_there(
        self, world: World
    ) -> None:
        offered = self._a_revert_is_offered(world)
        run_git(world.vault, "checkout", "-q", "-b", "draft")
        draft = world.commit({f"{TOPIC}/loop-0.md": "a person's own page\n"}, by=PERSON)

        answer = world.preview()

        assert (answer["scenario"], answer["actions"]) == ("blocked_dirty", [])
        with pytest.raises(KnoticaError) as refused:
            world.apply(offered)
        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert git_head_sha(world.vault) == draft
        assert _text(world, f"{TOPIC}/loop-0.md") == "a person's own page\n"

    def test_a_detached_head_blocks_the_plan(self, world: World) -> None:
        self._a_revert_is_offered(world)
        run_git(world.vault, "checkout", "-q", "--detach")

        assert world.preview()["scenario"] == "blocked_dirty"

    def test_an_undo_is_not_offered_with_the_work_tree_on_another_branch(
        self, world: World
    ) -> None:
        _unattended_commits(world, 2)
        assert world.preview()["scenario"] == "undo"
        run_git(world.vault, "checkout", "-q", "-b", "work")

        assert world.preview()["scenario"] == "blocked_dirty"


class TestAnUntrackedFileInTheWayBlocksThePlan:
    @pytest.mark.parametrize("a_person_above", [False, True], ids=["undo", "revert"])
    def test_a_file_the_repair_would_bring_back_over_an_untracked_one_is_blocked(
        self, world: World, a_person_above: bool
    ) -> None:
        page = f"{TOPIC}/page.md"
        world.commit({page: "a page\n"}, by=PERSON)
        world.push()
        run_git(world.vault, "rm", "-q", page)
        run_git(world.vault, "commit", "-q", "-m", "the loop removes it")
        if a_person_above:
            world.commit({f"{OTHER}/persons.md": "a person's page\n"}, by=PERSON)
        (world.vault / page).write_text("a person's untracked draft\n", encoding="utf-8")

        answer = world.preview()

        assert (answer["scenario"], answer["actions"]) == ("blocked_dirty", [])
        assert _text(world, page) == "a person's untracked draft\n"

    def test_an_untracked_folder_over_a_path_the_repair_would_bring_back_is_blocked(
        self, world: World
    ) -> None:
        page = f"{TOPIC}/page.md"
        world.commit({page: "a page\n"}, by=PERSON)
        world.push()
        run_git(world.vault, "rm", "-q", page)
        run_git(world.vault, "commit", "-q", "-m", "the loop removes it")
        (world.vault / page).mkdir()
        (world.vault / page / "inside.txt").write_text("not a page\n", encoding="utf-8")

        assert world.preview()["scenario"] == "blocked_dirty"


def _commit_bytes(world: World, files: dict[str, bytes], *, by: bool = False) -> str:
    for name, data in files.items():
        (world.vault / name).parent.mkdir(parents=True, exist_ok=True)
        (world.vault / name).write_bytes(data)
        run_git(world.vault, "add", "--", name)
    messages = ["-m", "work", *(["-m", PERSONS] if by else [])]
    run_git(world.vault, "commit", "-q", "--allow-empty", *messages)
    return git_head_sha(world.vault)


class TestARevertRestoresOnlyWhatATextWriteReproducesExactly:
    def test_a_binary_file_a_flagged_commit_edited_or_deleted_is_left_and_the_rest_is_reverted(
        self, world: World
    ) -> None:
        edited, deleted = f"{TOPIC}/pic.png", f"{TOPIC}/gone.png"
        _commit_bytes(
            world, {edited: b"\x89PNG\xff\x00one", deleted: b"\x89PNG\xff\x00two"}, by=True
        )
        world.push()
        _commit_bytes(world, {edited: b"\x89PNG\xff\x00three"})
        run_git(world.vault, "rm", "-q", deleted)
        run_git(world.vault, "commit", "-q", "-m", "the loop removes a picture")
        world.commit({f"{TOPIC}/loop.md": "the loop's page\n"})
        world.commit({f"{OTHER}/persons.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()
        assert answer["scenario"] == "revert"
        assert [row["kind"] for row in answer["left"]] == ["unrestorable_paths"]
        assert edited in str(answer["left"]) and deleted in str(answer["left"])

        done = world.apply(_plan_id(answer))

        assert [a["kind"] for a in done["done"]] == ["revert"] and "error" not in done
        assert (world.vault / edited).read_bytes() == b"\x89PNG\xff\x00three"
        assert not (world.vault / deleted).exists()
        assert not (world.vault / TOPIC / "loop.md").exists()
        assert world.preview()["scenario"] == "nothing"

    def test_a_path_that_cannot_be_restored_is_not_said_to_be_a_persons_change(
        self, world: World
    ) -> None:
        picture, page = f"{TOPIC}/pic.png", f"{TOPIC}/page.md"
        _commit_bytes(world, {picture: b"\x89PNG\xff\x00one"}, by=True)
        world.commit({page: "a page\n"}, by=PERSON)
        world.push()
        _commit_bytes(world, {picture: b"\x89PNG\xff\x00two"})
        world.commit({page: "the loop's edit\n"})
        world.commit({page: "a person's rewrite\n"}, by=PERSON)

        answer = world.preview()

        by_kind = {row["kind"]: str(row["fix"]) for row in answer["left"]}
        assert set(by_kind) == {"paths", "unrestorable_paths"}
        assert page in by_kind["paths"] and picture not in by_kind["paths"]
        assert (
            picture in by_kind["unrestorable_paths"] and page not in by_kind["unrestorable_paths"]
        )
        assert "a person" not in by_kind["unrestorable_paths"]

    def test_a_file_stored_with_crlf_line_endings_is_not_rewritten_to_lf(
        self, world: World
    ) -> None:
        crlf = f"{TOPIC}/crlf.md"
        _commit_bytes(world, {crlf: b"line1\r\nline2\r\n"}, by=True)
        world.push()
        edited = _commit_bytes(world, {crlf: b"line1\r\nline2\r\nthe loop's line\r\n"})
        world.commit({f"{OTHER}/persons.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()
        assert (answer["scenario"], crlf in str(answer["left"])) == ("revert", True)

        world.apply(_plan_id(answer))

        assert (world.vault / crlf).read_bytes() == b"line1\r\nline2\r\nthe loop's line\r\n"
        assert edited in run_git(world.vault, "rev-list", "HEAD").split()

    def test_a_text_that_holds_a_secret_is_not_restored_scrubbed(self, world: World) -> None:
        secret = f"{TOPIC}/secret.md"
        key = "sk-ant-api03-" + "A" * 40
        world.commit({secret: f"the key is {key}\n"}, by=PERSON)
        world.push()
        world.commit({secret: "edited by the loop\n"})
        world.commit({f"{OTHER}/persons.md": "a person's page\n"}, by=PERSON)
        answer = world.preview()

        world.apply(_plan_id(answer))

        assert _text(world, secret) == "edited by the loop\n"
        assert secret in str(answer["left"])


class TestARevertThatChangesNoPathStillAnswersTheFlaggedCommits:
    def test_the_signal_clears_when_every_path_is_kept_or_already_as_asked(
        self, world: World
    ) -> None:
        page = f"{TOPIC}/p.md"
        world.commit({page: "the person's text\n"}, by=PERSON)
        world.push()
        flagged = world.commit({page: "edited by the loop\n"})
        tip = world.commit({page: "the person's rewrite\n"}, by=PERSON)
        answer = world.preview()
        assert answer["scenario"] == "revert"
        assert [(c["sha"], c["flagged"]) for c in answer["commits"] if c["flagged"]] == [
            (flagged, True)
        ]

        done = world.apply(_plan_id(answer))

        assert [a["kind"] for a in done["done"]] == ["revert"]
        assert world.operations_since(tip) == ["unattended-revert"]
        assert _text(world, page) == "the person's rewrite\n"
        after = world.preview()
        assert after["scenario"] == "nothing"
        assert not any(c["flagged"] for c in after["commits"])


class TestWhenGitTakesTooLong:
    @pytest.mark.parametrize(
        ("method", "done"), [("verify_bundle", []), ("move_branch", ["bundle"])]
    )
    def test_a_git_call_that_times_out_ends_the_apply_with_an_error_and_what_was_done(
        self, world: World, monkeypatch: pytest.MonkeyPatch, method: str, done: list[str]
    ) -> None:
        _unattended_commits(world, 2)
        plan_id = _plan_id(world.preview())
        head = git_head_sha(world.vault)

        def too_slow(*_: object, **__: object) -> None:
            raise subprocess.TimeoutExpired(["git"], 60)

        monkeypatch.setattr(VaultVcs, method, too_slow)

        answer = world.apply(plan_id)

        assert answer["error"]["code"] == "GIT_ERROR"
        assert [a["kind"] for a in answer["done"]] == done
        assert git_head_sha(world.vault) == head
