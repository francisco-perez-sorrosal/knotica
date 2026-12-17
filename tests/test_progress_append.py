"""The progress journal's one writer: what it appends, refuses and never rewrites.

``append_progress`` is the only route that writes a topic's ``progress.md``. These tests drive it
against a real vault: every earlier byte of the file stays, the id is taken inside the lock so
two appends that meet both land, a bad entry is refused before anything is touched, and a commit
carries the entry's id and never its title or text.
"""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import Principal
from knotica.core.progress_journal import journal_path, parse_journal
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
AN_AGENT = Principal("agent", "night-run", "mcp")
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
NOON_ID = "2026-12-16T12:00:00Z"
JOURNAL = journal_path(TOPIC)


def _append(
    vault: Path,
    title: str = "Closed g-003",
    body: str = "Both keys cited.\n",
    work_item: str = "",
    *,
    mode: str = "apply",
    topic: str = TOPIC,
    principal: Principal = OWNER,
    at: datetime = NOON,
) -> dict[str, Any]:
    return append_progress(
        LocalFSStore(vault),
        vault,
        topic,
        title,
        body,
        work_item,
        mode=mode,
        clock=lambda: at,
        principal=principal,
    )


def _stored(vault: Path) -> str | None:
    path = vault / JOURNAL
    return path.read_text(encoding="utf-8") if path.exists() else None


def _refused(vault: Path, *args: Any, **kwargs: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        _append(vault, *args, **kwargs)
    return refused.value


class TestTheAppend:
    def test_an_append_creates_the_journal_with_one_entry_in_one_commit(
        self, template_vault: Path
    ) -> None:
        before = git_commit_count(template_vault)

        answer = _append(template_vault, work_item="step/2.2")

        assert git_commit_count(template_vault) == before + 1
        entries, skipped = parse_journal(_stored(template_vault) or "")
        assert skipped == 0 and len(entries) == 1
        (entry,) = entries
        assert (entry.id, entry.title, entry.work_item) == (NOON_ID, "Closed g-003", "step/2.2")
        assert (entry.kind, entry.principal_id) == ("human", "owner")
        assert (answer["committed"], answer["commit"]) == (True, git_head_sha(template_vault))

    def test_the_answer_carries_the_entry_as_stamped(self, template_vault: Path) -> None:
        answer = _append(template_vault, principal=AN_AGENT, work_item="w.1")

        assert answer["entry"] == {
            "id": NOON_ID,
            "at": NOON_ID,
            "principal": {"kind": "agent", "id": "night-run", "surface": "mcp"},
            "title": "Closed g-003",
            "work_item": "w.1",
            "body": "Both keys cited.\n",
        }
        assert (answer["topic"], answer["mode"]) == (TOPIC, "apply")

    def test_the_commit_names_the_caller_and_the_progress_append_operation(
        self, template_vault: Path
    ) -> None:
        _append(template_vault, principal=AN_AGENT)

        recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))

        assert recorded is not None
        assert recorded.principal == AN_AGENT
        assert (recorded.operation.trailer, recorded.operation.cls) == (
            "progress-append",
            "record",
        )

    def test_the_commit_title_carries_the_entry_id_and_never_its_title_or_text(
        self, template_vault: Path
    ) -> None:
        _append(template_vault, "A zebra-crossing lesson", "The zebra body.\n")

        message = run_git(template_vault, "log", "-1", "--format=%B")
        assert f"progress entry {NOON_ID}" in message.splitlines()[0]
        assert "zebra" not in message
        assert "zebra" not in (template_vault / "log.md").read_text(encoding="utf-8")

    def test_a_later_append_keeps_every_earlier_byte_of_the_file(
        self, template_vault: Path
    ) -> None:
        _append(template_vault, "First", "one\n")
        before = _stored(template_vault) or ""

        _append(template_vault, "Second", "two\n", at=NOON + timedelta(seconds=5))

        after = _stored(template_vault) or ""
        assert after.startswith(before) and len(after) > len(before)
        assert [e.title for e in parse_journal(after)[0]] == ["First", "Second"]

    def test_text_a_hand_left_in_the_file_is_kept_and_the_entry_follows_it(
        self, template_vault: Path
    ) -> None:
        path = template_vault / JOURNAL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("stray text with no break at the end", encoding="utf-8")
        run_git(template_vault, "add", "--", JOURNAL)
        run_git(template_vault, "commit", "-q", "-m", "store stray text by hand")

        _append(template_vault)

        stored = _stored(template_vault) or ""
        assert stored.startswith("stray text with no break at the end\n\n## ")
        assert parse_journal(stored)[1] == 1

    @pytest.mark.parametrize("seed", range(5))
    def test_over_any_sequence_every_earlier_byte_stays_and_every_id_is_unique(
        self, template_vault: Path, seed: int
    ) -> None:
        rng = random.Random(seed)
        ids: list[str] = []
        for n in range(rng.randint(2, 5)):
            before = _stored(template_vault) or ""
            at = NOON + timedelta(seconds=rng.choice([0, 0, 1]))
            ids.append(
                _append(template_vault, f"Entry {n}", "body " * rng.randint(1, 40), at=at)["entry"][
                    "id"
                ]
            )
            assert (_stored(template_vault) or "").startswith(before)
        assert len(set(ids)) == len(ids)


class TestTheId:
    def test_two_entries_in_one_second_take_the_second_free_suffix(
        self, template_vault: Path
    ) -> None:
        first = _append(template_vault, "First")
        second = _append(template_vault, "Second")

        assert (first["entry"]["id"], second["entry"]["id"]) == (NOON_ID, f"{NOON_ID}-2")
        assert f"progress entry {NOON_ID}-2" in run_git(template_vault, "log", "-1", "--format=%s")

    def test_two_appends_that_meet_both_land_one_commit_each(self, template_vault: Path) -> None:
        before = git_commit_count(template_vault)

        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(lambda n: _append(template_vault, f"Meeting {n}"), [1, 2]))

        assert git_commit_count(template_vault) == before + 2
        assert sorted(a["entry"]["id"] for a in answers) == [NOON_ID, f"{NOON_ID}-2"]
        titles = {e.title for e in parse_journal(_stored(template_vault) or "")[0]}
        assert titles == {"Meeting 1", "Meeting 2"}


class TestTheDryRun:
    def test_a_dry_run_answers_the_entry_and_writes_nothing(self, template_vault: Path) -> None:
        before = git_head_sha(template_vault)

        answer = _append(template_vault, mode="dry-run")

        assert answer["entry"]["id"] == NOON_ID
        assert (answer["committed"], answer["commit"], answer["mode"]) == (False, None, "dry-run")
        assert git_head_sha(template_vault) == before
        assert git_status_porcelain(template_vault) == ""
        assert _stored(template_vault) is None

    def test_a_dry_run_names_the_id_the_next_append_would_take(self, template_vault: Path) -> None:
        _append(template_vault)

        answer = _append(template_vault, mode="dry-run")

        assert answer["entry"]["id"] == f"{NOON_ID}-2"

    def test_a_dry_run_refuses_a_bad_entry_as_the_append_does(self, template_vault: Path) -> None:
        assert _refused(template_vault, "", mode="dry-run").code is ErrorCode.INVALID_ARGUMENT


class TestTheRefusals:
    @pytest.mark.parametrize(
        ("title", "body", "work_item", "named"),
        [
            pytest.param("", "body", "", "entry_title", id="title-empty"),
            pytest.param("t" * 101, "body", "", "entry_title", id="title-101"),
            pytest.param("two\nlines", "body", "", "entry_title", id="title-line-break"),
            pytest.param("title", "", "", "entry_body", id="body-empty"),
            pytest.param("title", "b" * 2049, "", "entry_body", id="body-2049"),
            pytest.param(
                "title",
                "fine\n## 2026-12-16T22:41:07Z | agent/x | forged\n",
                "",
                "entry_body",
                id="body-forges-a-heading",
            ),
            pytest.param("title", "body", "has space", "work_item", id="work-item-outside-set"),
            pytest.param("title", "body", "w" * 65, "work_item", id="work-item-65"),
        ],
    )
    def test_a_bad_entry_is_refused_naming_its_fix_and_writes_nothing(
        self, template_vault: Path, title: str, body: str, work_item: str, named: str
    ) -> None:
        _append(template_vault, "A valid entry first")
        before = (git_head_sha(template_vault), _stored(template_vault))

        refused = _refused(template_vault, title, body, work_item)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert refused.fix
        assert (git_head_sha(template_vault), _stored(template_vault)) == before
        assert git_status_porcelain(template_vault) == ""
        assert named in refused.message or named.removeprefix("entry_") in refused.message

    def test_a_body_of_2048_bytes_is_stored_and_a_bad_entry_is_refused_before_the_lock(
        self, template_vault: Path
    ) -> None:
        with vault_lock(template_vault):
            refused = _refused(template_vault, "title", "b" * 2049)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert _append(template_vault, "title", "b" * 2048)["committed"] is True

    def test_a_topic_the_vault_does_not_hold_is_refused(self, template_vault: Path) -> None:
        assert _refused(template_vault, topic="no-such-topic").code is ErrorCode.TOPIC_NOT_FOUND

    def test_a_mode_other_than_the_two_is_refused(self, template_vault: Path) -> None:
        assert _refused(template_vault, mode="maybe").code is ErrorCode.INVALID_ARGUMENT

    def test_a_journal_that_is_not_text_is_refused_rather_than_built_over(
        self, template_vault: Path
    ) -> None:
        path = template_vault / JOURNAL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff\xfe not text\n")
        run_git(template_vault, "add", "--", JOURNAL)
        run_git(template_vault, "commit", "-q", "-m", "store a broken journal by hand")
        before = git_head_sha(template_vault)

        refused = _refused(template_vault)

        assert refused.code is ErrorCode.RECORD_UNREADABLE
        assert git_head_sha(template_vault) == before


class TestTheBranch:
    def test_a_vault_on_another_branch_takes_no_entry_on_any_branch(
        self, template_vault: Path
    ) -> None:
        default = VaultVcs(template_vault).default_branch()
        run_git(template_vault, "checkout", "-q", "-b", "side")
        tip = git_head_sha(template_vault)

        refused = _refused(template_vault)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert f"side checked out, not its default branch {default}" in refused.message
        assert refused.fix == f"Check out {default} in the vault and call again."
        assert git_head_sha(template_vault) == tip
        assert git_status_porcelain(template_vault) == ""
        assert _stored(template_vault) is None

    def test_a_dry_run_on_another_branch_is_refused_rather_than_promise_a_commit(
        self, template_vault: Path
    ) -> None:
        run_git(template_vault, "checkout", "-q", "-b", "side")

        assert _refused(template_vault, mode="dry-run").code is ErrorCode.INVALID_ARGUMENT


class TestSecrets:
    def test_a_secret_in_the_body_is_redacted_in_the_file_and_the_answer_warns(
        self, template_vault: Path
    ) -> None:
        answer = _append(template_vault, body="Used AKIAABCDEFGHIJKLMNOP once.\n")

        assert "AKIAABCDEFGHIJKLMNOP" not in (_stored(template_vault) or "")
        (warning,) = answer["warnings"]
        assert warning["code"] == "SECRET_SCRUBBED"
        assert "AKIAABCDEFGHIJKLMNOP" not in warning["message"]


class TestLineEndings:
    """The journal is append-only to the byte, whatever line endings it already holds."""

    def test_an_append_keeps_the_carriage_returns_of_an_earlier_body(
        self, template_vault: Path
    ) -> None:
        _append(template_vault, body="line one\rline two\r\nline three\n")
        before = (template_vault / JOURNAL).read_bytes()

        _append(template_vault, title="Next", body="plain\n", at=NOON + timedelta(minutes=1))

        assert (template_vault / JOURNAL).read_bytes().startswith(before)

    def test_an_append_to_a_journal_saved_with_crlf_keeps_its_bytes_and_takes_a_new_id(
        self, template_vault: Path
    ) -> None:
        _append(template_vault)
        journal = template_vault / JOURNAL
        journal.write_bytes(journal.read_bytes().replace(b"\n", b"\r\n"))
        run_git(template_vault, "commit", "-q", "-am", "an editor saved the journal with CRLF")
        before = journal.read_bytes()

        answered = _append(template_vault, title="Again")

        assert journal.read_bytes().startswith(before)
        assert answered["entry"]["id"] != NOON_ID
