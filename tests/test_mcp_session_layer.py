"""The hot layer and the progress journal as actions of the ``improve`` lane.

Each case drives the published server through an in-memory client, so what is pinned is what a
client sees: the action's answer, the refusal's code, and the commit a write leaves behind. The
writers' own rules (the cap, the entry grammar, the lock) are pinned beside the writers; these
cases hold what the edge adds: the call shape, the answers of the two reads, the principal and
the time the edge stamps, and the class each action is granted under.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of, tool_schema
from support.vault import git_commit_count, git_head_sha

from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES
from knotica.core.hot_layer import hot_path
from knotica.core.lock import vault_lock
from knotica.core.progress_journal import journal_path
from knotica.mcp_server import server as server_mod
from knotica.mcp_server import tools_dispatch_session

TOPIC = "agentic-systems"
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
AN_AGENT = {"principal_kind": "agent", "principal_id": "night-run"}


def _call(
    verb: str, action: str, *, server: Any = None, **arguments: Any
) -> tuple[bool, dict[str, Any]]:
    request = {
        "action": verb,
        f"{verb}_action": action,
        "topic": TOPIC,
        "vault": "main",
        **arguments,
    }
    result = call_tool(server or build_full_server(), "improve", request)
    return bool(result.isError), dict(payload_of(result))


def _answer(verb: str, action: str, **arguments: Any) -> dict[str, Any]:
    """The verb's own answer, without the lane's ``next_stage`` block (pinned below)."""
    failed, payload = _call(verb, action, **arguments)
    assert not failed, payload
    payload.pop("next_stage", None)
    return payload


@pytest.mark.parametrize("verb", ["hot", "progress"])
def test_a_session_verbs_success_names_where_the_lane_goes_next(
    verb: str, vault_config: Path, template_vault: Path
) -> None:
    failed, payload = _call(verb, "read")

    assert not failed, payload
    assert payload["next_stage"]["lane"] == "improve"


def _refusal(verb: str, action: str, **arguments: Any) -> dict[str, Any]:
    failed, payload = _call(verb, action, **arguments)
    assert failed, payload
    return dict(payload["error"])


def _hot(text: str, **arguments: Any) -> dict[str, Any]:
    return _answer("hot", "write", hot_text=text, mode="apply", **arguments)


def _append(title: str, body: str, **arguments: Any) -> dict[str, Any]:
    return _answer(
        "progress", "append", entry_title=title, entry_body=body, mode="apply", **arguments
    )


# --- the hot layer's reads -------------------------------------------------------------------


def test_the_hot_layer_reads_absent_before_any_write(
    vault_config: Path, template_vault: Path
) -> None:
    assert _answer("hot", "read") == {"topic": TOPIC, "state": "absent"}


def test_a_written_layer_reads_back_with_its_size_and_its_stamp(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_dispatch_session, "_clock", lambda: NOON)
    _hot("Keep the notes short.\n", **AN_AGENT)

    read = _answer("hot", "read")

    assert read["state"] == "present" and read["hot_text"] == "Keep the notes short.\n"
    assert (read["bytes"], read["limit_bytes"], read["soft_limit_bytes"]) == (22, 2048, 1536)
    assert (read["over_soft_limit"], read["over_limit"], read["truncated"]) == (False,) * 3
    assert read["written"] == {
        "at": "2026-12-16T12:00:00Z",
        "principal": {"kind": "agent", "id": "night-run", "surface": "mcp"},
    }


def test_a_layer_with_no_stamp_reads_with_a_null_stamp(
    vault_config: Path, template_vault: Path
) -> None:
    (template_vault / hot_path(TOPIC)).write_text("Written by hand.\n", encoding="utf-8")

    read = _answer("hot", "read")

    assert (read["state"], read["written"]) == ("present", None)


def test_a_layer_that_is_not_text_reads_unreadable_with_its_reason(
    vault_config: Path, template_vault: Path
) -> None:
    (template_vault / hot_path(TOPIC)).write_bytes(b"\xff\xfe not text\n")

    assert _answer("hot", "read") == {"topic": TOPIC, "state": "unreadable", "reason": "not_utf8"}


def test_a_layer_over_its_cap_is_cut_and_says_so(vault_config: Path, template_vault: Path) -> None:
    lines = "".join(f"line {n:03d} {'x' * 40}\n" for n in range(60))
    (template_vault / hot_path(TOPIC)).write_text(lines, encoding="utf-8")

    read = _answer("hot", "read")

    assert (read["over_limit"], read["truncated"]) == (True, True)
    assert read["bytes"] == len(lines) and len(read["hot_text"].encode()) <= 2048
    assert read["hot_text"].endswith("\n")


def test_a_read_of_an_unknown_topic_is_refused(vault_config: Path, template_vault: Path) -> None:
    failed, payload = _call("hot", "read", **{"topic": "no-such-topic"})

    assert failed and payload["error"]["code"] == "TOPIC_NOT_FOUND"


# --- the hot layer's write -------------------------------------------------------------------


def test_a_dry_run_measures_and_writes_nothing(vault_config: Path, template_vault: Path) -> None:
    before = (git_head_sha(template_vault), git_commit_count(template_vault))

    dry = _answer("hot", "write", hot_text="h" * 1537)

    assert dry["mode"] == "dry-run" and dry["over_soft_limit"] is True
    assert (dry["would_change"], dry["would_commit"]) == (True, True)
    assert (git_head_sha(template_vault), git_commit_count(template_vault)) == before
    assert not (template_vault / hot_path(TOPIC)).exists()


def test_an_applied_write_makes_one_commit_and_the_call_names_it(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    written = _hot("A note for every session.\n")

    assert written["committed"] is True and written["commit"] == git_head_sha(template_vault)
    assert git_commit_count(template_vault) == before + 1


def test_an_empty_text_removes_the_layer(vault_config: Path, template_vault: Path) -> None:
    _hot("To be removed.\n")

    _hot("")

    assert _answer("hot", "read")["state"] == "absent"


def test_a_write_that_names_no_text_is_refused_and_removes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    _hot("Kept.\n")

    error = _refusal("hot", "write", mode="apply")

    assert error["code"] == "INVALID_ARGUMENT" and "hot_text" in error["message"]
    assert _answer("hot", "read")["hot_text"] == "Kept.\n"


@pytest.mark.parametrize("text", ["[]", "true", "null", '{"a": 1}', "123"])
def test_a_text_that_reads_as_json_is_stored_as_the_text_it_is(
    vault_config: Path, template_vault: Path, text: str
) -> None:
    _hot(text)

    assert _answer("hot", "read")["hot_text"] == text


def test_a_text_over_the_cap_is_refused_before_waiting_on_the_lock(
    vault_config: Path, template_vault: Path
) -> None:
    with vault_lock(template_vault):
        error = _refusal("hot", "write", hot_text="é" * 1024 + "x", mode="apply")

    assert error["code"] == "INVALID_ARGUMENT"
    assert "2,049" in error["message"] and "2,048" in error["message"]


def test_a_mode_that_is_neither_is_refused(vault_config: Path, template_vault: Path) -> None:
    error = _refusal("hot", "write", hot_text="x", mode="maybe")

    assert error["code"] == "INVALID_ARGUMENT" and "dry-run" in error["fix"]


# --- the progress journal --------------------------------------------------------------------


def test_the_journal_reads_absent_before_any_entry(
    vault_config: Path, template_vault: Path
) -> None:
    assert _answer("progress", "read") == {"topic": TOPIC, "state": "absent"}


def test_an_appended_entry_carries_the_time_and_the_caller_the_edge_stamped(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_dispatch_session, "_clock", lambda: NOON)

    appended = _append("Closed a goal", "What happened.", work_item="w/1", **AN_AGENT)

    assert appended["committed"] is True and appended["commit"] == git_head_sha(template_vault)
    assert appended["entry"] == {
        "id": "2026-12-16T12:00:00Z",
        "at": "2026-12-16T12:00:00Z",
        "principal": {"kind": "agent", "id": "night-run", "surface": "mcp"},
        "title": "Closed a goal",
        "work_item": "w/1",
        "body": "What happened.",
    }


def test_a_dry_run_answers_the_entry_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    dry = _answer("progress", "append", entry_title="Planned", entry_body="Not yet.")

    assert dry["mode"] == "dry-run" and dry["committed"] is False
    assert git_commit_count(template_vault) == before
    assert not (template_vault / journal_path(TOPIC)).exists()


def test_an_entry_with_no_title_is_refused_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    error = _refusal("progress", "append", entry_body="A body.", mode="apply")

    assert error["code"] == "INVALID_ARGUMENT"
    assert git_commit_count(template_vault) == before


def test_the_entries_read_newest_first_without_a_surface(
    vault_config: Path, template_vault: Path
) -> None:
    _append("First", "one")
    _append("Second", "two", **AN_AGENT)

    read = _answer("progress", "read")

    assert read["state"] == "present" and [e["title"] for e in read["entries"]] == [
        "Second",
        "First",
    ]
    assert read["entries"][0]["principal"] == {"kind": "agent", "id": "night-run"}
    assert (read["total_count"], read["has_more"], read["next_cursor"], read["skipped"]) == (
        2,
        False,
        None,
        0,
    )


@pytest.mark.parametrize(("limit", "refused"), [(0, True), (1, False), (20, False), (21, True)])
def test_the_page_size_holds_at_its_edges(
    vault_config: Path, template_vault: Path, limit: int, refused: bool
) -> None:
    _append("Only", "one")

    failed, payload = _call("progress", "read", limit=limit)

    assert failed is refused
    if refused:
        assert (
            payload["error"]["code"] == "INVALID_ARGUMENT"
            and "1 to 20" in payload["error"]["message"]
        )


def test_a_cursor_pages_the_journal_and_text_that_is_no_entry_is_counted(
    vault_config: Path, template_vault: Path
) -> None:
    for number in range(3):
        _append(f"Entry {number}", "body")
    journal = template_vault / journal_path(TOPIC)
    journal.write_text("stray text\n\n" + journal.read_text(encoding="utf-8"), encoding="utf-8")

    first = _answer("progress", "read", limit=2)
    second = _answer("progress", "read", limit=2, cursor=first["next_cursor"])

    assert first["has_more"] is True and second["has_more"] is False
    titles = [e["title"] for e in first["entries"] + second["entries"]]
    assert titles == ["Entry 2", "Entry 1", "Entry 0"] and first["skipped"] == 1


def test_a_cursor_that_names_no_entry_is_refused_as_a_cursor(
    vault_config: Path, template_vault: Path
) -> None:
    _append("Only", "one")

    error = _refusal("progress", "read", cursor="not-a-cursor")

    assert error["code"] == "INVALID_CURSOR" and "without a cursor" in error["fix"]


def test_a_journal_that_is_not_text_reads_unreadable(
    vault_config: Path, template_vault: Path
) -> None:
    (template_vault / journal_path(TOPIC)).write_bytes(b"\xff\xfe not text\n")

    assert _answer("progress", "read") == {
        "topic": TOPIC,
        "state": "unreadable",
        "reason": "not_utf8",
    }


# --- the class each action is granted under --------------------------------------------------

#: A policy only a test builds: an agent is granted every class but writing.
_NO_WRITING_FOR_AN_AGENT = Policy(
    {"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"write"}}
)


@pytest.mark.parametrize(
    ("verb", "action", "arguments"),
    [
        ("hot", "write", {"hot_text": "x", "mode": "apply"}),
        ("progress", "append", {"entry_title": "t", "entry_body": "b", "mode": "apply"}),
    ],
)
def test_a_write_is_refused_to_a_caller_whose_kind_is_not_granted_writing(
    vault_config: Path,
    template_vault: Path,
    verb: str,
    action: str,
    arguments: Mapping[str, Any],
) -> None:
    server = server_mod.build_server(policy=_NO_WRITING_FOR_AN_AGENT)
    before = git_commit_count(template_vault)

    failed, payload = _call(verb, action, server=server, **AN_AGENT, **arguments)

    assert failed and payload["error"]["code"] == "ACCESS_DENIED"
    assert git_commit_count(template_vault) == before


@pytest.mark.parametrize("verb", ["hot", "progress"])
def test_a_read_is_granted_to_the_kind_that_may_not_write(
    vault_config: Path, template_vault: Path, verb: str
) -> None:
    server = server_mod.build_server(policy=_NO_WRITING_FOR_AN_AGENT)

    failed, payload = _call(verb, "read", server=server, **AN_AGENT)

    assert not failed and payload["state"] == "absent"


# --- the call shape --------------------------------------------------------------------------


def test_the_lane_publishes_each_verbs_own_actions_and_parameters() -> None:
    properties = tool_schema(build_full_server(), "improve")["properties"]

    assert properties["hot_action"]["enum"] == ["read", "write"]
    assert properties["progress_action"]["enum"] == ["read", "append"]
    for name in ("hot_text", "entry_title", "entry_body", "work_item"):
        assert properties[name]["type"] == "string" or "string" in str(properties[name]["anyOf"])
