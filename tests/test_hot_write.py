"""The hot layer's one writer: what it stores, refuses and leaves alone.

``write_hot`` is the only route that writes a topic's ``HOT.md``. These tests drive it against a
real vault: the cap is judged before any lock is waited on, a dry run touches nothing, an
unchanged text and an absent layer's removal make no commit, and a commit carries the caller and
the operation but never the layer's text.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.hot_layer import (
    HARD_LIMIT_BYTES,
    SOFT_LIMIT_BYTES,
    Absent,
    HotStamp,
    Present,
    Unreadable,
    hot_path,
    read_hot,
)
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations.hot_write import write_hot
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
AN_AGENT = Principal("agent", "night-run", "mcp")
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
LAYER = hot_path(TOPIC)


def _write(
    vault: Path,
    text: str,
    *,
    mode: str = "apply",
    topic: str = TOPIC,
    principal: Principal = OWNER,
    at: datetime = NOON,
) -> dict[str, Any]:
    return write_hot(
        LocalFSStore(vault),
        vault,
        topic,
        text,
        mode=mode,
        clock=lambda: at,
        principal=principal,
    )


def _stored(vault: Path) -> str | None:
    path = vault / LAYER
    return path.read_text(encoding="utf-8") if path.exists() else None


def _head_files(vault: Path) -> set[str]:
    listing = run_git(vault, "show", "--name-only", "--format=", "HEAD")
    return {line.strip() for line in listing.splitlines() if line.strip()}


def _refused(vault: Path, text: str = "A note.\n", **kwargs: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        _write(vault, text, **kwargs)
    return refused.value


class TestTheAct:
    def test_a_write_stores_the_text_behind_its_stamp_in_one_commit(
        self, template_vault: Path
    ) -> None:
        before = git_commit_count(template_vault)

        answer = _write(template_vault, "Read the build journal first.\n")

        assert git_commit_count(template_vault) == before + 1
        read = read_hot(LocalFSStore(template_vault), TOPIC)
        assert read == Present("Read the build journal first.\n", 30, HotStamp(NOON, OWNER))
        assert (answer["committed"], answer["commit"]) == (True, git_head_sha(template_vault))

    def test_the_commit_changes_the_layer_and_no_other_page(self, template_vault: Path) -> None:
        _write(template_vault, "A note.\n")

        files = _head_files(template_vault)

        assert LAYER in files
        assert not {f for f in files if f.startswith(TOPIC) and f != LAYER}

    def test_the_commit_names_the_caller_and_the_hot_write_operation(
        self, template_vault: Path
    ) -> None:
        _write(template_vault, "A note.\n", principal=AN_AGENT)

        recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))

        assert recorded is not None
        assert recorded.principal == AN_AGENT
        assert (recorded.operation.trailer, recorded.operation.cls) == ("hot-write", "decision")

    def test_the_stamp_names_the_principal_and_the_time_of_the_call(
        self, template_vault: Path
    ) -> None:
        later = NOON + timedelta(hours=3)

        _write(template_vault, "A note.\n", principal=AN_AGENT, at=later)

        read = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(read, Present)
        assert read.written == HotStamp(later, AN_AGENT)

    def test_the_commit_title_carries_the_size_and_never_the_text(
        self, template_vault: Path
    ) -> None:
        text = "Remember the zebra-crossing rule.\n"

        _write(template_vault, text)

        message = run_git(template_vault, "log", "-1", "--format=%B")
        assert f"hot layer {len(text.encode())} bytes" in message.splitlines()[0]
        assert "zebra" not in message
        assert "zebra" not in (template_vault / "log.md").read_text(encoding="utf-8")

    def test_a_new_text_replaces_the_layer_whole(self, template_vault: Path) -> None:
        _write(template_vault, "First note.\n")

        _write(template_vault, "Second note.\n", at=NOON + timedelta(minutes=1))

        read = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(read, Present) and read.body == "Second note.\n"

    def test_a_write_of_an_agent_is_accepted_because_the_layer_is_a_decision_not_an_instrument(
        self, template_vault: Path
    ) -> None:
        answer = _write(template_vault, "An agent's note.\n", principal=AN_AGENT)

        assert answer["committed"] is True


class TestTheCap:
    def test_a_text_of_2048_bytes_is_stored_and_one_of_2049_is_refused_naming_both_sizes(
        self, template_vault: Path
    ) -> None:
        stored = _write(template_vault, "é" * 1024)
        refused = _refused(template_vault, "é" * 1024 + "x")

        assert stored["bytes"] == HARD_LIMIT_BYTES
        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert "2,049" in refused.message and "2,048" in refused.message
        assert "progress" in (refused.fix or "")

    def test_the_refusal_comes_before_the_lock_is_waited_on_and_writes_nothing(
        self, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        with vault_lock(template_vault):
            refused = _refused(template_vault, "x" * (HARD_LIMIT_BYTES + 1))

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert git_head_sha(template_vault) == before
        assert git_status_porcelain(template_vault) == ""
        assert _stored(template_vault) is None

    def test_the_size_is_measured_without_the_stamp(self, template_vault: Path) -> None:
        answer = _write(template_vault, "x" * HARD_LIMIT_BYTES)

        read = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(read, Present)
        assert (answer["bytes"], read.size, read.over_limit) == (2048, 2048, False)

    @pytest.mark.parametrize(
        ("size", "over"), [(SOFT_LIMIT_BYTES, False), (SOFT_LIMIT_BYTES + 1, True)]
    )
    def test_the_soft_level_is_reported_at_its_edge(
        self, template_vault: Path, size: int, over: bool
    ) -> None:
        answer = _write(template_vault, "h" * size, mode="dry-run")

        assert (answer["bytes"], answer["over_soft_limit"]) == (size, over)
        assert (answer["limit_bytes"], answer["soft_limit_bytes"]) == (2048, 1536)

    def test_a_dry_run_of_a_text_over_the_cap_says_it_would_not_commit(
        self, template_vault: Path
    ) -> None:
        answer = _write(template_vault, "x" * (HARD_LIMIT_BYTES + 1), mode="dry-run")

        assert answer["bytes"] == HARD_LIMIT_BYTES + 1
        assert (answer["would_change"], answer["would_commit"]) == (True, False)

    def test_the_cap_counts_the_text_after_a_secret_is_redacted(self, template_vault: Path) -> None:
        key = "-----BEGIN PRIVATE KEY-----\n" + "A" * 3000 + "\n-----END PRIVATE KEY-----"

        answer = _write(template_vault, f"Key follows.\n{key}\n")

        assert answer["bytes"] < HARD_LIMIT_BYTES
        assert answer["committed"] is True
        assert "AAAA" not in (_stored(template_vault) or "")


class TestTheDryRun:
    def test_a_dry_run_writes_nothing_and_says_what_a_write_would_do(
        self, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        answer = _write(template_vault, "A note.\n", mode="dry-run")

        assert (answer["would_change"], answer["would_commit"]) == (True, True)
        assert (answer["mode"], answer["topic"]) == ("dry-run", TOPIC)
        assert "committed" not in answer
        assert git_head_sha(template_vault) == before
        assert git_status_porcelain(template_vault) == ""
        assert _stored(template_vault) is None

    def test_a_dry_run_of_the_stored_text_says_it_would_change_nothing(
        self, template_vault: Path
    ) -> None:
        _write(template_vault, "A note.\n")

        answer = _write(template_vault, "A note.\n", mode="dry-run")

        assert (answer["would_change"], answer["would_commit"]) == (False, False)

    def test_an_apply_answers_the_same_fields_plus_what_it_committed(
        self, template_vault: Path
    ) -> None:
        answer = _write(template_vault, "A note.\n")

        assert answer["mode"] == "apply"
        assert (answer["would_change"], answer["would_commit"]) == (True, True)
        assert answer["limit_bytes"] == HARD_LIMIT_BYTES


class TestWhatChangesNothing:
    def test_the_stored_text_asked_again_makes_no_commit_and_keeps_its_stamp(
        self, template_vault: Path
    ) -> None:
        _write(template_vault, "Same note.\n")
        before = git_head_sha(template_vault)

        answer = _write(
            template_vault, "Same note.\n", principal=AN_AGENT, at=NOON + timedelta(days=1)
        )

        assert git_head_sha(template_vault) == before
        assert (answer["committed"], answer["commit"]) == (False, None)
        read = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(read, Present) and read.written == HotStamp(NOON, OWNER)

    def test_an_empty_text_removes_the_layer_in_one_commit(self, template_vault: Path) -> None:
        _write(template_vault, "To be removed.\n")
        before = git_commit_count(template_vault)

        answer = _write(template_vault, "")

        assert git_commit_count(template_vault) == before + 1
        assert read_hot(LocalFSStore(template_vault), TOPIC) == Absent()
        assert answer["committed"] is True
        subject = run_git(template_vault, "log", "-1", "--format=%s")
        assert "remove hot layer" in subject

    def test_an_empty_text_on_a_topic_with_no_layer_makes_no_commit(
        self, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        answer = _write(template_vault, "")

        assert git_head_sha(template_vault) == before
        assert (answer["committed"], answer["would_change"]) == (False, False)

    def test_a_layer_that_is_not_text_takes_no_new_text_but_an_empty_one_removes_it(
        self, template_vault: Path
    ) -> None:
        path = template_vault / LAYER
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff\xfe not text\n")
        run_git(template_vault, "add", "--", LAYER)
        run_git(template_vault, "commit", "-q", "-m", "store a broken layer by hand")
        assert read_hot(LocalFSStore(template_vault), TOPIC) == Unreadable("not_utf8")
        before = git_head_sha(template_vault)

        refused = _refused(template_vault, "Rewritten.\n")
        dry = _refused(template_vault, "Rewritten.\n", mode="dry-run")
        removed = _write(template_vault, "")

        assert (refused.code, dry.code) == (ErrorCode.RECORD_UNREADABLE,) * 2
        assert "empty hot_text" in refused.message
        assert removed["committed"] is True and git_head_sha(template_vault) != before
        assert read_hot(LocalFSStore(template_vault), TOPIC) == Absent()

    def test_a_layer_a_hand_left_over_the_cap_is_replaced_even_by_its_own_first_lines(
        self, template_vault: Path
    ) -> None:
        long = "short line\n" * 300
        path = template_vault / LAYER
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(long, encoding="utf-8")
        run_git(template_vault, "add", "--", LAYER)
        run_git(template_vault, "commit", "-q", "-m", "store a long layer by hand")
        shown = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(shown, Present) and shown.truncated

        answer = _write(template_vault, shown.body)

        assert answer["committed"] is True
        again = read_hot(LocalFSStore(template_vault), TOPIC)
        assert isinstance(again, Present) and not again.over_limit


class TestSecrets:
    def test_a_secret_is_redacted_before_it_is_stored_and_the_answer_warns(
        self, template_vault: Path
    ) -> None:
        answer = _write(template_vault, "Use AKIAABCDEFGHIJKLMNOP for the bucket.\n")

        assert "AKIAABCDEFGHIJKLMNOP" not in (_stored(template_vault) or "")
        assert "[REDACTED:aws-access-key-id]" in (_stored(template_vault) or "")
        (warning,) = answer["warnings"]
        assert warning["code"] == "SECRET_SCRUBBED"
        assert "aws-access-key-id" in warning["message"]
        assert "AKIAABCDEFGHIJKLMNOP" not in warning["message"]

    def test_a_dry_run_warns_of_the_redaction_and_writes_nothing(
        self, template_vault: Path
    ) -> None:
        answer = _write(template_vault, "Use AKIAABCDEFGHIJKLMNOP.\n", mode="dry-run")

        assert answer["warnings"][0]["code"] == "SECRET_SCRUBBED"
        assert _stored(template_vault) is None

    def test_a_text_with_no_secret_carries_no_warning(self, template_vault: Path) -> None:
        assert "warnings" not in _write(template_vault, "Nothing secret.\n")


class TestTheBranch:
    def test_a_vault_on_another_branch_takes_no_layer_on_any_branch(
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
        assert not (template_vault / LAYER).exists()

    def test_a_detached_head_takes_no_layer_either(self, template_vault: Path) -> None:
        run_git(template_vault, "checkout", "-q", "--detach")

        refused = _refused(template_vault)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert "detached head" in refused.message

    def test_a_dry_run_on_another_branch_is_refused_rather_than_promise_a_commit(
        self, template_vault: Path
    ) -> None:
        run_git(template_vault, "checkout", "-q", "-b", "side")

        assert _refused(template_vault, mode="dry-run").code is ErrorCode.INVALID_ARGUMENT


class TestTheRefusals:
    def test_a_topic_the_vault_does_not_hold_is_refused(self, template_vault: Path) -> None:
        refused = _refused(template_vault, topic="no-such-topic")

        assert refused.code is ErrorCode.TOPIC_NOT_FOUND

    def test_a_mode_other_than_the_two_is_refused_naming_them(self, template_vault: Path) -> None:
        refused = _refused(template_vault, mode="maybe")

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert "dry-run" in (refused.fix or "") and "apply" in (refused.fix or "")


class TestLineEndings:
    def test_the_same_text_holding_carriage_returns_commits_nothing_the_second_time(
        self, template_vault: Path
    ) -> None:
        _write(template_vault, "first\r\nsecond\rthird\n")
        commits = git_commit_count(template_vault)

        answered = _write(template_vault, "first\r\nsecond\rthird\n", at=NOON + timedelta(hours=1))

        assert (answered["committed"], git_commit_count(template_vault)) == (False, commits)

    def test_the_stored_layer_keeps_the_carriage_returns_it_was_given(
        self, template_vault: Path
    ) -> None:
        _write(template_vault, "first\r\nsecond\rthird\n")

        assert (template_vault / LAYER).read_bytes().endswith(b"first\r\nsecond\rthird\n")
