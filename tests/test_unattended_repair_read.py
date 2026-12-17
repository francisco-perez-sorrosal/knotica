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
from test_unattended_repair import PERSON, TOPIC, World, _kinds, _unattended_commits, world

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_heartbeat import write_heartbeat
from knotica.core.loop_state import loop_state_path
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations import unattended_repair_read
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.vcs_history import HistoryRow

FLAGGED = "f" * 40
LATER = "a" * 40
PERSONS = render_trailer_block(PERSON, TransactionOperation.REPAIR)


def _row(sha: str, *paths: str, trailers: str = "") -> HistoryRow:
    return HistoryRow(sha, 0, (), trailers, frozenset(path.encode() for path in paths))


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
            _row(LATER, "a/page.md", trailers=PERSONS),
            _row(FLAGGED, "a/page.md", "b/other.md"),
        ]

        found = unattended_repair_read.changes(rows, {FLAGGED})

        assert found.restored == ("b/other.md",)
        assert dict(found.kept) == {"a/page.md": FLAGGED}

    def test_a_path_a_person_changed_before_the_flagged_commit_is_restored(self) -> None:
        rows = [_row(FLAGGED, "a/page.md"), _row(LATER, "a/page.md", trailers=PERSONS)]

        found = unattended_repair_read.changes(rows, {FLAGGED})

        assert found.restored == ("a/page.md",)
        assert not found.kept

    def test_the_log_and_the_records_only_a_person_sets_are_in_neither_list(self) -> None:
        rows = [_row(FLAGGED, "log.md", ".knotica/format.json", f"{TOPIC}/.knotica/autonomy.json")]

        found = unattended_repair_read.changes(rows, {FLAGGED})

        assert found.restored == () and not found.kept
