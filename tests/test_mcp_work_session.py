"""The session verb's handlers at the tool edge: what the edge parses, answers and refuses.

The core decides every bearing and the recommendation; these cases hold what the edge adds:
the call shape, the principal it resolves, the answer it returns unchanged and the refusals it
renders. A handler is a plain function of the call's arguments, so a case calls it as the lane
does, with no server in between; the census and the lane's wiring are pinned where they land.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from support.dispatch import build_dispatch_server, call_tool, payload_of
from support.vault import git_commit_count, git_head_sha, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.session import bearings
from knotica.core.session import claim as session_claim
from knotica.core.session.work_item import Outcome
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tools_dispatch_work_session as work_session
from knotica.mcp_server.tools_dispatch_lane_common import published_actions
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
ITEM = "g-002"
CLOCK = "knotica.mcp_server.tools_dispatch_session._clock"
NOON = datetime(2026, 12, 18, 10, 2, 3, tzinfo=UTC)
ENTRY_AT = "2026-12-18T10:02:03Z"
EIGHT_BEARINGS = [
    "work_in_flight",
    "health",
    "goals",
    "gaps",
    "hot",
    "progress",
    "commits",
    "budget",
]


def _begin(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    result = work_session.begin(**{"topic": TOPIC, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _claim(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    result = work_session.claim(**{"topic": TOPIC, "work_item": ITEM, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _end(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    given = {"topic": TOPIC, "entry_title": "Closed it", "entry_body": "Both keys cited.\n"}
    with patch(CLOCK, return_value=NOON):
        result = work_session.end(**{**given, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _claimed(commits: int = 0) -> Path:
    """The claim of ``ITEM`` made through the handler, holding ``commits`` commits; its copy."""
    failed, answer = _claim(mode="apply")
    assert not failed, answer
    copy = Path(answer["copy"])
    for number in range(commits):
        page = f"{TOPIC}/claimed-{number}.md"
        (copy / page).write_text(f"claimed {number}\n", encoding="utf-8")
        run_git(copy, "add", "--", page)
        run_git(copy, "commit", "-q", "-m", f"by hand: {page}")
    return copy


def _is_runtime_state(relative: Path) -> bool:
    """Git's own folder and the lock file an operation takes, which no refusal leaves different."""
    return ".git" in relative.parts or relative.parts[:2] == (".knotica", "locks")


def _snapshot(vault: Path) -> tuple[str, str, dict[str, str]]:
    """The vault's head, its refs and every file but its runtime state: what a refusal leaves alone."""
    head = run_git(vault, "rev-parse", "HEAD").strip()
    refs = run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)")
    files = {
        str(path.relative_to(vault)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file() and not _is_runtime_state(path.relative_to(vault))
    }
    return head, refs, files


def test_begin_answers_the_recommendation_before_the_eight_bearings(
    vault_config: Path,
) -> None:
    failed, answer = _begin(vault="main")

    assert not failed, answer
    assert list(answer) == ["topic", "recommendation", "bearings"]
    assert answer["topic"] == TOPIC
    assert list(answer["bearings"]) == EIGHT_BEARINGS


def test_begin_answers_what_the_assembler_answers_for_the_same_vault_and_principal(
    vault_config: Path, template_vault: Path
) -> None:
    _failed, answer = _begin(principal_kind="agent", principal_id="night-run")

    expected = bearings.assemble(
        LocalFSStore(template_vault),
        VaultVcs(template_vault),
        TOPIC,
        Principal("agent", "night-run", "mcp"),
    )
    assert answer == expected


def test_begin_carries_no_next_stage(vault_config: Path) -> None:
    _failed, answer = _begin()

    assert "next_stage" not in answer


def test_begin_writes_nothing(vault_config: Path, template_vault: Path) -> None:
    before = _snapshot(template_vault)

    failed, answer = _begin()

    assert not failed, answer
    assert _snapshot(template_vault) == before
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_begin_reads_no_clock(vault_config: Path) -> None:
    with patch(
        "knotica.mcp_server.tools_dispatch_session._clock", side_effect=AssertionError("clock read")
    ):
        failed, answer = _begin()

    assert not failed, answer


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_every_principal_kind_gets_the_bearings(vault_config: Path, kind: str) -> None:
    failed, answer = _begin(principal_kind=kind, principal_id="someone")

    assert not failed, answer
    assert list(answer["bearings"]) == EIGHT_BEARINGS


def test_an_unknown_topic_is_refused_topic_not_found_writing_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _begin(topic="no-such-topic")

    assert failed
    assert answer["error"]["code"] == ErrorCode.TOPIC_NOT_FOUND
    assert _snapshot(template_vault) == before


def test_no_vault_configured_is_refused_not_configured(unconfigured_env: Path) -> None:
    failed, answer = _begin()

    assert failed
    assert answer["error"]["code"] == ErrorCode.NOT_CONFIGURED


def test_a_malformed_principal_declaration_is_refused_invalid_argument(
    vault_config: Path,
) -> None:
    failed, answer = _begin(principal_id="night-run")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT


# --- the claim outcome, parsed once at the edge --------------------------------------------


def test_no_outcome_is_none_not_a_default() -> None:
    assert work_session.parse_outcome("") is None


@pytest.mark.parametrize(
    ("raw", "outcome"), [("publish", Outcome.PUBLISH), ("keep_open", Outcome.KEEP_OPEN)]
)
def test_each_outcome_of_the_wire_parses_to_its_member(raw: str, outcome: Outcome) -> None:
    assert work_session.parse_outcome(raw) is outcome


@pytest.mark.parametrize("raw", ["Publish", "keep-open", "merge", " publish"])
def test_a_spelling_the_wire_does_not_have_is_refused_naming_the_two(raw: str) -> None:
    with pytest.raises(KnoticaError) as refused:
        work_session.parse_outcome(raw)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert repr(raw) in refused.value.message
    assert "publish" in refused.value.fix
    assert "keep_open" in refused.value.fix


# --- the claim --------------------------------------------------------------------------------


CLAIM_FIELDS = ["topic", "mode", "work_item", "candidate", "base_commit", "restored_from", "notes"]


def test_a_claim_dry_run_answers_the_claim_it_would_make_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _claim()

    assert not failed, answer
    assert list(answer) == CLAIM_FIELDS
    assert answer["mode"] == "dry-run"
    assert answer["work_item"] == ITEM
    assert _snapshot(template_vault) == before
    assert "work/claim" not in run_git(template_vault, "branch", "--list", "--all")


def test_a_claim_apply_answers_the_handle_and_its_copy_and_commits_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    default_tip = git_head_sha(template_vault)
    commits = git_commit_count(template_vault)

    failed, answer = _claim(mode="apply")

    assert not failed, answer
    assert list(answer) == [*CLAIM_FIELDS, "copy"]
    assert answer["candidate"] == f"work/claim/{TOPIC}/{ITEM}"
    assert answer["base_commit"] == default_tip
    assert Path(answer["copy"]).is_dir()
    assert run_git(template_vault, "rev-parse", answer["candidate"]).strip() == default_tip
    assert git_head_sha(template_vault) == default_tip
    assert git_commit_count(template_vault) == commits


def test_a_claim_answers_what_the_core_claim_answers_for_the_same_vault(
    vault_config: Path, template_vault: Path
) -> None:
    _failed, answer = _claim()

    expected = session_claim.claim(
        LocalFSStore(template_vault), template_vault, TOPIC, ITEM, mode="dry-run"
    )
    assert answer == expected


def test_a_second_claim_of_a_held_item_is_refused_claim_held_naming_its_candidate(
    vault_config: Path, template_vault: Path
) -> None:
    _claimed()
    before = _snapshot(template_vault)

    failed, answer = _claim(mode="apply")

    assert failed
    assert answer["error"]["code"] == ErrorCode.CLAIM_HELD
    assert f"work/claim/{TOPIC}/{ITEM}" in answer["error"]["message"]
    assert _snapshot(template_vault) == before


@pytest.mark.parametrize("name", ["", "a..b", "x" * 65, "has space", "ends/"])
def test_a_name_no_work_item_can_carry_is_refused_invalid_argument_writing_nothing(
    vault_config: Path, template_vault: Path, name: str
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _claim(work_item=name, mode="apply")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT
    assert _snapshot(template_vault) == before


def test_a_mode_outside_the_two_is_refused_invalid_argument(vault_config: Path) -> None:
    failed, answer = _claim(mode="merge")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT


def test_a_claim_on_an_unknown_topic_is_refused_topic_not_found(vault_config: Path) -> None:
    failed, answer = _claim(topic="no-such-topic", mode="apply")

    assert failed
    assert answer["error"]["code"] == ErrorCode.TOPIC_NOT_FOUND


def test_a_claim_with_no_vault_configured_is_refused_not_configured(
    unconfigured_env: Path,
) -> None:
    failed, answer = _claim()

    assert failed
    assert answer["error"]["code"] == ErrorCode.NOT_CONFIGURED


def test_a_claim_reads_no_clock(vault_config: Path) -> None:
    with patch(CLOCK, side_effect=AssertionError("clock read")):
        failed, answer = _claim(mode="apply")

    assert not failed, answer


# --- end ---------------------------------------------------------------------------------------

END_FIELDS = ["topic", "mode", "unclean", "entry", "committed", "commit", "claim", "notes"]
JOURNAL = f"{TOPIC}/.knotica/progress.md"


def _uncommitted_topic_page(vault: Path) -> None:
    (vault / TOPIC / "a-page-in-progress.md").write_text("Not committed yet.\n", encoding="utf-8")


def test_an_end_dry_run_answers_the_entry_at_the_injected_time_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _end()

    assert not failed, answer
    assert list(answer)[: len(END_FIELDS)] == END_FIELDS
    assert answer["mode"] == "dry-run"
    assert answer["unclean"] == []
    assert answer["entry"]["id"] == ENTRY_AT
    assert answer["entry"]["at"] == ENTRY_AT
    assert (answer["committed"], answer["commit"]) == (False, None)
    assert answer["claim"] == {"result": "none"}
    assert answer["notes"] == []
    assert _snapshot(template_vault) == before


def test_an_end_dry_run_lists_the_unclean_conditions_structurally_and_answers(
    vault_config: Path, template_vault: Path
) -> None:
    _uncommitted_topic_page(template_vault)

    failed, answer = _end()

    assert not failed, answer
    [unclean] = answer["unclean"]
    assert unclean["condition"] == "uncommitted_changes"
    assert unclean["count"] == 1
    assert unclean["paths"] == [f"{TOPIC}/a-page-in-progress.md"]
    assert unclean["message"]
    assert unclean["fix"]
    assert answer["entry"]["id"] == ENTRY_AT


def test_an_end_apply_over_an_unclean_exit_is_refused_naming_each_condition_with_its_fix(
    vault_config: Path, template_vault: Path
) -> None:
    _uncommitted_topic_page(template_vault)
    before = _snapshot(template_vault)

    failed, answer = _end(mode="apply")

    assert failed
    assert answer["error"]["code"] == ErrorCode.UNCLEAN_EXIT
    assert "uncommitted_changes" in answer["error"]["message"]
    assert "a-page-in-progress.md" in answer["error"]["message"]
    assert "discard the change" in answer["error"]["fix"]
    assert _snapshot(template_vault) == before


def test_an_end_apply_appends_the_entry_in_one_commit_stamped_by_the_injected_clock(
    vault_config: Path, template_vault: Path
) -> None:
    commits = git_commit_count(template_vault)

    failed, answer = _end(mode="apply", work_item=ITEM)

    assert not failed, answer
    assert (answer["committed"], answer["unclean"]) == (True, [])
    assert answer["commit"] == git_head_sha(template_vault)
    assert answer["entry"]["id"] == ENTRY_AT
    assert git_commit_count(template_vault) == commits + 1
    journal = (template_vault / JOURNAL).read_text(encoding="utf-8")
    assert ENTRY_AT in journal
    assert "Closed it" in journal


def test_an_end_reads_its_time_through_the_session_layers_seam_at_the_call(
    vault_config: Path,
) -> None:
    later = datetime(2026, 12, 19, 7, 8, 9, tzinfo=UTC)

    with patch(CLOCK, return_value=later) as seam:
        result = work_session.end(TOPIC, "Closed it", "Both keys cited.\n")

    assert seam.called
    assert payload_of(result)["entry"]["id"] == "2026-12-19T07:08:09Z"


def test_an_end_files_the_entry_under_the_declared_principal(vault_config: Path) -> None:
    _failed, answer = _end(principal_kind="agent", principal_id="night-run")

    assert answer["entry"]["principal"] == {"kind": "agent", "id": "night-run", "surface": "mcp"}


def test_an_end_with_a_malformed_principal_declaration_is_refused_invalid_argument(
    vault_config: Path,
) -> None:
    failed, answer = _end(principal_id="night-run")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT


@pytest.mark.parametrize("raw", ["Publish", "merge"])
def test_an_outcome_the_wire_does_not_have_is_refused_before_anything_is_written(
    vault_config: Path, template_vault: Path, raw: str
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _end(mode="apply", claim_outcome=raw)

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT
    assert "keep_open" in answer["error"]["fix"]
    assert _snapshot(template_vault) == before


def test_an_open_claim_named_with_no_outcome_is_refused_invalid_argument(
    vault_config: Path,
) -> None:
    _claimed()

    failed, answer = _end(work_item=ITEM)

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT
    assert "claim_outcome" in answer["error"]["message"]


def test_an_outcome_with_no_open_claim_is_refused_invalid_argument(vault_config: Path) -> None:
    failed, answer = _end(work_item=ITEM, claim_outcome="publish")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT


def test_publishing_a_claim_with_commits_answers_its_published_branch(
    vault_config: Path, template_vault: Path
) -> None:
    candidate = f"work/claim/{TOPIC}/{ITEM}"
    _claimed(commits=2)

    failed, answer = _end(mode="apply", work_item=ITEM, claim_outcome="publish")

    assert not failed, answer
    published = answer["claim"]
    assert list(published) == ["result", "work_item", "candidate", "commits", "published_branch"]
    assert (published["result"], published["commits"]) == ("published", 2)
    assert published["candidate"] == candidate
    assert published["published_branch"].startswith(f"loop/c/{TOPIC}/work-{ITEM}.")
    assert run_git(template_vault, "branch", "--list", candidate) == ""


def test_publishing_a_claim_holding_no_commit_removes_it(
    vault_config: Path, template_vault: Path
) -> None:
    copy = _claimed()

    failed, answer = _end(mode="apply", work_item=ITEM, claim_outcome="publish")

    assert not failed, answer
    assert answer["claim"]["result"] == "removed"
    assert answer["claim"]["commits"] == 0
    assert not copy.exists()


def test_keeping_a_claim_open_leaves_it_held_and_its_copy_in_place(
    vault_config: Path, template_vault: Path
) -> None:
    copy = _claimed(commits=1)

    failed, answer = _end(mode="apply", work_item=ITEM, claim_outcome="keep_open")

    assert not failed, answer
    assert (answer["claim"]["result"], answer["claim"]["commits"]) == ("kept_open", 1)
    assert copy.is_dir()
    refused, held = _claim(mode="apply")
    assert refused
    assert held["error"]["code"] == ErrorCode.CLAIM_HELD


# --- the verb's registration -------------------------------------------------------------------


def _session_server() -> Any:
    return build_dispatch_server(work_session.register_dispatch_work_session_tools)


def _tool_handler() -> Any:
    class _Capture:
        handler: Any = None

        def tool(self, *, name: str, **_ignored: Any) -> Any:
            assert name == "session"

            def keep(function: Any) -> Any:
                self.handler = function
                return function

            return keep

    capture = _Capture()
    work_session.register_dispatch_work_session_tools(capture)  # type: ignore[arg-type]
    return capture.handler


def test_the_verb_publishes_its_three_actions_in_the_order_of_a_session() -> None:
    assert published_actions(_tool_handler()) == ("begin", "claim", "end")


def test_the_verb_routes_each_action_to_its_handler(vault_config: Path) -> None:
    server = _session_server()

    begun = payload_of(call_tool(server, "session", {"action": "begin", "topic": TOPIC}))
    claimed = payload_of(
        call_tool(server, "session", {"action": "claim", "topic": TOPIC, "work_item": ITEM})
    )
    ended = payload_of(
        call_tool(
            server,
            "session",
            {"action": "end", "topic": TOPIC, "entry_title": "Closed it", "entry_body": "Done.\n"},
        )
    )

    assert list(begun) == ["topic", "recommendation", "bearings"]
    assert list(claimed) == CLAIM_FIELDS
    assert list(ended)[: len(END_FIELDS)] == END_FIELDS


def test_the_verb_answers_an_unknown_action_as_an_invalid_argument_envelope(
    vault_config: Path,
) -> None:
    result = call_tool(_session_server(), "session", {"action": "finish", "topic": TOPIC})

    assert result.isError
    assert payload_of(result)["error"]["code"] == ErrorCode.INVALID_ARGUMENT
    assert "begin|claim|end" in payload_of(result)["error"]["message"]
