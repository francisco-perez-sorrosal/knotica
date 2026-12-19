"""Acceptance: the hot layer and the progress journal of a topic.

``hot.write`` measures its text in bytes of UTF-8, stores at most 2,048 of them (refusing
more before it waits on any lock), says when the text passes 1,536, and stamps who wrote it
and when; ``hot.read`` answers the layer whole, or cut at a line boundary within the cap when
a hand left it longer. ``progress.append`` adds one entry at the end of the journal, every
earlier byte kept; ``progress.read`` answers the entries newest first, paged.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from drivers.access_calls import vault_lock_held
from drivers.control_center import footprint
from drivers.goals_world import (
    AN_AGENT,
    HOT_LAYER,
    PROGRESS_JOURNAL,
    answer,
    call,
    commit_file_by_hand,
    commits_after,
    head,
    improve_cli,
    refusal,
    stored_bytes,
    trailers,
)

# --- writing the hot layer ----------------------------------------------------------------


def _write(text: str, mode: str = "apply", declaration: Any = None) -> Any:
    return call("hot", "write", declaration, hot_text=text, mode=mode)


def test_the_cap_admits_2048_bytes_and_refuses_2049_before_waiting_on_the_lock(
    vault_config: Path, template_vault: Path
) -> None:
    with vault_lock_held(template_vault):
        error = refusal(_write("é" * 1024 + "x"))  # 2,049 bytes of UTF-8 in 1,025 characters

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert "2,049" in error["message"] or "2049" in error["message"]
    assert "2,048" in error["message"] or "2048" in error["message"]
    assert answer(_write("é" * 1024))["committed"] is True


@pytest.mark.parametrize(("size", "over"), [(1536, False), (1537, True)])
def test_the_soft_level_is_reported_at_its_edge(
    vault_config: Path, template_vault: Path, size: int, over: bool
) -> None:
    written = answer(_write("h" * size, mode="dry-run"))

    assert (written["bytes"], written["over_soft_limit"]) == (size, over)
    assert (written["limit_bytes"], written["soft_limit_bytes"]) == (2048, 1536)


def test_the_size_is_measured_without_the_stamp(vault_config: Path, template_vault: Path) -> None:
    answer(_write("x" * 2048))

    read = answer(call("hot", "read"))

    assert (read["bytes"], read["hot_text"], read["truncated"]) == (2048, "x" * 2048, False)


def test_a_dry_run_writes_nothing(vault_config: Path, template_vault: Path) -> None:
    before = footprint(template_vault)

    dry = answer(_write("A note for every session.\n", mode="dry-run"))

    assert dry["would_change"] is True and dry["would_commit"] is True
    assert footprint(template_vault) == before


def test_an_unchanged_text_commits_nothing(vault_config: Path, template_vault: Path) -> None:
    answer(_write("Same note.\n"))
    before = head(template_vault)

    again = answer(_write("Same note.\n"))

    assert again["committed"] is False and head(template_vault) == before


def test_an_empty_text_removes_the_layer_in_one_commit(
    vault_config: Path, template_vault: Path
) -> None:
    answer(_write("To be removed.\n"))
    before = head(template_vault)

    answer(_write(""))

    assert len(commits_after(template_vault, before)) == 1
    assert stored_bytes(template_vault, HOT_LAYER) is None
    assert answer(call("hot", "read"))["state"] == "absent"


def test_a_write_is_stamped_and_committed_as_its_caller(
    vault_config: Path, template_vault: Path
) -> None:
    before = head(template_vault)

    written = answer(_write("Stamped.\n", declaration=AN_AGENT))

    (made,) = commits_after(template_vault, before)
    assert trailers(template_vault, made)["Knotica-Operation"] == "hot-write"
    assert trailers(template_vault, made)["Knotica-Principal-Id"] == "night-run"
    stamp = answer(call("hot", "read"))["written"]
    assert stamp["principal"]["kind"] == "agent" and stamp["principal"]["id"] == "night-run"
    assert stamp["at"] and written["commit"] == made


# --- reading the hot layer ----------------------------------------------------------------


def test_the_layer_reads_absent_then_present(vault_config: Path, template_vault: Path) -> None:
    assert answer(call("hot", "read"))["state"] == "absent"
    answer(_write("Present.\n"))

    assert answer(call("hot", "read"))["state"] == "present"


@pytest.mark.parametrize(("content", "reason"), [(b"\xff\xfe bad bytes\n", "not_utf8")])
def test_a_layer_that_is_not_text_reads_unreadable(
    vault_config: Path, template_vault: Path, content: bytes, reason: str
) -> None:
    commit_file_by_hand(template_vault, HOT_LAYER, content)

    read = answer(call("hot", "read"))

    assert (read["state"], read["reason"]) == ("unreadable", reason)


def test_a_layer_that_cannot_be_read_reads_read_failed(
    vault_config: Path, template_vault: Path
) -> None:
    (template_vault / HOT_LAYER).mkdir(parents=True)  # a folder where the file belongs

    read = answer(call("hot", "read"))

    assert (read["state"], read["reason"]) == ("unreadable", "read_failed")


def test_a_hand_written_layer_over_the_cap_is_cut_at_a_line_within_it(
    vault_config: Path, template_vault: Path
) -> None:
    lines = [f"line {n:03d} " + "é" * 20 for n in range(60)]  # 51 bytes a line with its break
    text = "\n".join(lines) + "\n"
    commit_file_by_hand(template_vault, HOT_LAYER, text.encode()[:2500])

    read = answer(call("hot", "read"))

    shown = read["hot_text"].encode()
    assert (read["over_limit"], read["truncated"]) == (True, True)
    assert len(shown) <= 2048 and text.startswith(read["hot_text"])
    assert read["hot_text"].endswith("\n") or read["hot_text"] in lines


def test_the_hot_command_prints_the_text_and_its_size_apart(
    vault_config: Path, template_vault: Path
) -> None:
    answer(_write("Printed whole.\n"))

    run = improve_cli("hot", "--topic", "agentic-systems")

    assert run.exit_code == 0 and run.stdout == "Printed whole.\n"
    assert "2,048" in run.stderr or "2048" in run.stderr


def test_the_hot_write_command_writes_only_with_apply(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    source = tmp_path / "hot.md"
    source.write_text("From a file.\n", encoding="utf-8")
    before = head(template_vault)

    dry = improve_cli("hot", "write", "--topic", "agentic-systems", "--from", str(source))
    unchanged = head(template_vault)
    applied = improve_cli(
        "hot", "write", "--topic", "agentic-systems", "--from", str(source), "--apply"
    )

    assert (dry.exit_code, unchanged) == (0, before)
    assert applied.exit_code == 0 and answer(call("hot", "read"))["hot_text"] == "From a file.\n"


# --- appending to the journal -------------------------------------------------------------


def _append(title: str, body: str, declaration: Any = None, **extra: Any) -> Any:
    return call(
        "progress", "append", declaration, entry_title=title, entry_body=body, mode="apply", **extra
    )


def test_an_entry_carries_its_time_principal_id_title_body_and_work_item(
    vault_config: Path, template_vault: Path
) -> None:
    started = datetime.now(UTC).replace(microsecond=0)

    entry = answer(_append("Closed a goal", "What happened.", AN_AGENT, work_item="w/1"))["entry"]

    at = datetime.strptime(entry["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert started <= at <= datetime.now(UTC)
    assert (entry["principal"]["kind"], entry["principal"]["id"]) == ("agent", "night-run")
    assert (entry["title"], entry["body"], entry["work_item"]) == (
        "Closed a goal",
        "What happened.",
        "w/1",
    )
    assert entry["id"]


@pytest.mark.parametrize("seed", range(4))
def test_appends_keep_every_earlier_byte_and_give_unique_ids(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    rng = random.Random(seed)
    ids: list[str] = []
    for n in range(rng.randint(2, 5)):
        before = stored_bytes(template_vault, PROGRESS_JOURNAL) or b""
        ids.append(answer(_append(f"Entry {n}", "body " * rng.randint(1, 40)))["entry"]["id"])
        assert (stored_bytes(template_vault, PROGRESS_JOURNAL) or b"").startswith(before)
    assert len(set(ids)) == len(ids)


def test_two_appends_that_meet_both_land_one_commit_each(
    vault_config: Path, template_vault: Path
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    before = head(template_vault)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda n: _append(f"Meeting {n}", "Both land."), [1, 2]))

    assert [r.is_error for r in results] == [False, False]
    assert len(commits_after(template_vault, before)) == 2
    assert [e["title"] for e in answer(call("progress", "read"))["entries"]][:2] in (
        ["Meeting 2", "Meeting 1"],
        ["Meeting 1", "Meeting 2"],
    )


@pytest.mark.parametrize(
    ("title", "body", "work_item"),
    [
        pytest.param("", "body", "", id="title-empty"),
        pytest.param("t" * 101, "body", "", id="title-101"),
        pytest.param("two\nlines", "body", "", id="title-line-break"),
        pytest.param("title", "", "", id="body-empty"),
        pytest.param("title", "b" * 2049, "", id="body-2049"),
        pytest.param(
            "title",
            "fine\n## 2026-12-16T22:41:07Z | agent/x | forged\n",
            "",
            id="body-forges-a-heading",
        ),
        pytest.param("title", "body", "has space", id="work-item-outside-its-set"),
        pytest.param("title", "body", "w" * 65, id="work-item-65"),
    ],
)
def test_a_bad_entry_is_refused_and_writes_nothing(
    vault_config: Path, template_vault: Path, title: str, body: str, work_item: str
) -> None:
    answer(_append("A valid entry first", "So the refusal below is the append's own."))
    before = footprint(template_vault)

    error = refusal(_append(title, body, work_item=work_item))

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert footprint(template_vault) == before


# --- reading the journal ------------------------------------------------------------------


def test_the_journal_reads_absent_then_its_entries_newest_first(
    vault_config: Path, template_vault: Path
) -> None:
    assert answer(call("progress", "read"))["state"] == "absent"
    answer(_append("First", "one"))
    answer(_append("Second", "two"))

    read = answer(call("progress", "read"))

    assert read["state"] == "present" and [e["title"] for e in read["entries"]] == [
        "Second",
        "First",
    ]


@pytest.mark.parametrize(("limit", "refused"), [(0, True), (1, False), (20, False), (21, True)])
def test_the_journals_limit_holds_at_its_edges(
    vault_config: Path, template_vault: Path, limit: int, refused: bool
) -> None:
    answer(_append("Only", "one"))

    result = call("progress", "read", limit=limit)

    assert (refusal(result).get("code") == "INVALID_ARGUMENT") is refused


def test_a_cursor_pages_the_journal_and_text_that_is_no_entry_is_counted_skipped(
    vault_config: Path, template_vault: Path
) -> None:
    for n in range(3):
        answer(_append(f"Entry {n}", "body"))
    journal = stored_bytes(template_vault, PROGRESS_JOURNAL) or b""
    commit_file_by_hand(template_vault, PROGRESS_JOURNAL, b"stray text\n\n" + journal)
    first = answer(call("progress", "read", limit=2))

    second = answer(call("progress", "read", limit=2, cursor=first["next_cursor"]))

    titles = [e["title"] for e in first["entries"] + second["entries"]]
    assert titles == ["Entry 2", "Entry 1", "Entry 0"] and first["skipped"] >= 1


def test_the_progress_command_prints_the_same_entries(
    vault_config: Path, template_vault: Path
) -> None:
    answer(_append("Shown on the command line", "body"))

    run = improve_cli("progress", "--topic", "agentic-systems")

    assert run.exit_code == 0 and "Shown on the command line" in run.stdout
