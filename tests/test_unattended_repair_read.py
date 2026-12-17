# ruff: noqa: F401, F811 -- the repair tests' fixture is imported, then used by name as a parameter
"""What the repair reads of a vault, on scratch vaults with a local bare upstream.

``read_facts`` turns a vault's history, its default branch's records and its work tree into the
facts the plan is taken from; ``changes`` says which paths the flagged commits changed and which
of them a person kept. The vault tests drive the first through ``preview``, which reads and
writes nothing else; the ``changes`` tests are pure, on commits built by hand.
"""

from __future__ import annotations

import json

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
from knotica.core.vcs_history import HistoryRow

FLAGGED = "f" * 40
LATER = "a" * 40
BASE = "b" * 40
SIDE = "c" * 40
PERSONS = render_trailer_block(PERSON, TransactionOperation.REPAIR)


def _row(sha: str, *paths: str, parents: tuple[str, ...] = (), trailers: str = "") -> HistoryRow:
    return HistoryRow(sha, 0, parents, trailers, frozenset(path.encode() for path in paths))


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

        found = unattended_repair_read.changes(rows, {FLAGGED})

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

        found = unattended_repair_read.changes(rows, {FLAGGED})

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

        found = unattended_repair_read.changes(rows, {newest, FLAGGED})

        assert dict(found.restored) == {"a/page.md": LATER, "b/other.md": BASE}
        assert not found.kept

    def test_a_path_a_person_changed_on_a_branch_a_flagged_merge_brought_in_is_kept(self) -> None:
        rows = [
            _row(FLAGGED, "a/page.md", "b/loop.md", parents=(BASE, SIDE)),
            _row(SIDE, "a/page.md", parents=(BASE,), trailers=PERSONS),
            _row(BASE),
        ]

        found = unattended_repair_read.changes(rows, {FLAGGED})

        assert dict(found.restored) == {"b/loop.md": BASE}
        assert dict(found.kept) == {"a/page.md": FLAGGED}

    def test_a_path_a_flagged_commit_made_in_a_history_with_no_parent_goes_back_to_none(
        self,
    ) -> None:
        found = unattended_repair_read.changes([_row(FLAGGED, "a/page.md")], {FLAGGED})

        assert dict(found.restored) == {"a/page.md": None}

    def test_the_log_and_the_records_only_a_person_sets_are_in_neither_list(self) -> None:
        rows = [_row(FLAGGED, "log.md", ".knotica/format.json", f"{TOPIC}/.knotica/autonomy.json")]

        found = unattended_repair_read.changes(rows, {FLAGGED})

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
