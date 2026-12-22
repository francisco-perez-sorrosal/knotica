"""``knotica improve session claim`` and ``end``: the two writing acts on the command line.

Each case parses through the ``improve`` lane's own registration (the same ``run`` fixture the
bare group's cases use) against a configured scratch vault with real git history, and reads the
exit status and both streams. The core decides every refusal and every answer; these cases hold
what the command adds: the arguments, the preview that writes nothing, the time it reads, the
document ``--json`` prints (the tool's answer, field for field) and the text of each state.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from support.dispatch import payload_of
from support.vault import git_commit_count, git_head_sha, run_git
from test_cli_work_session import Ran, RunCommand
from test_cli_work_session import run as bare_group_run  # noqa: F401  (a fixture)

from knotica.core.errors import ErrorCode
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tools_dispatch_work_session as tool
from knotica.mcp_server.lane_next import next_stage

TOPIC = "agentic-systems"
ITEM = "g-002"
CLAIM_BRANCH = f"work/claim/{TOPIC}/{ITEM}"
NOON = datetime(2026, 12, 18, 10, 2, 3, tzinfo=UTC)
ENTRY_AT = "2026-12-18T10:02:03Z"
CLI_CLOCK = "knotica.cli.session_layer._clock"
TOOL_CLOCK = "knotica.mcp_server.tools_dispatch_session._clock"
WIDTH = 80
GOALS_RECORD = f"{TOPIC}/.knotica/goals.json"
ENTRY = ["--entry-title", "Closed the item", "--entry-body", "Both keys cited."]


@pytest.fixture
def run(bare_group_run: RunCommand) -> RunCommand:  # noqa: F811
    """The bare group's runner: ``knotica improve <arguments>`` with the module as the lane's member."""
    return bare_group_run


def _end(*arguments: str, run_: RunCommand, at: datetime = NOON) -> Ran:
    with patch(CLI_CLOCK, return_value=at):
        return run_("session", "end", "--topic", TOPIC, *ENTRY, *arguments)


def _claimed(commits: int = 0, *, path: str = "claimed") -> Path:
    """An open claim of ``ITEM`` made through the tool, holding ``commits`` commits; its copy."""
    answer = payload_of(tool.claim(TOPIC, ITEM, "apply"))
    copy = Path(answer["copy"])
    for number in range(commits):
        _commit_in(copy, f"{TOPIC}/{path}-{number}.md", f"claimed {number}\n")
    return copy


def _commit_in(checkout: Path, relative: str, text: str) -> None:
    (checkout / relative).parent.mkdir(parents=True, exist_ok=True)
    (checkout / relative).write_text(text, encoding="utf-8")
    run_git(checkout, "add", "--", relative)
    run_git(checkout, "commit", "-q", "-m", f"by hand: {relative}")


def _everything_git_holds(vault: Path) -> tuple[str, ...]:
    return (
        run_git(vault, "for-each-ref"),
        run_git(vault, "status", "--porcelain"),
        run_git(vault, "worktree", "list", "--porcelain"),
        run_git(vault, "rev-parse", "HEAD"),
    )


def _one_line(text: str) -> str:
    """``text`` with its wrapping undone: the words, one space apart."""
    return " ".join(text.split())


def _within_the_column(text: str) -> bool:
    return all(len(line) <= WIDTH for line in text.splitlines())


def _without_next_stage(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "next_stage"}


def _is_the_lanes_next_stage(document: dict[str, Any]) -> bool:
    """A document carries the lane's ``next_stage`` block exactly when the lane gives one."""
    return document.get("next_stage") == next_stage("improve", "session")


# --- claim: the text and the preview ----------------------------------------------------------


def test_a_claim_dry_run_says_what_it_would_claim_and_writes_nothing(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    before = _everything_git_holds(template_vault)
    default = VaultVcs(template_vault).default_branch()

    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM)

    assert ran.code == 0
    assert _one_line(ran.out) == (
        f"Would claim {ITEM} on {TOPIC}: candidate {CLAIM_BRANCH}, from {default} at "
        f"{git_head_sha(template_vault)[:7]}. Nothing written; add --apply to claim it."
    )
    assert _within_the_column(ran.out)
    assert ran.err == ""
    assert _everything_git_holds(template_vault) == before


def test_a_claim_apply_makes_the_claim_and_names_the_command_that_ends_it(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    commits = git_commit_count(template_vault)

    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--apply")

    assert ran.code == 0
    text = _one_line(ran.out)
    assert text.startswith(f"Claimed {ITEM} on {TOPIC}: candidate {CLAIM_BRANCH}, from ")
    assert f"write_page candidate={CLAIM_BRANCH}" in text
    assert f"knotica improve session end --topic {TOPIC} --work-item {ITEM} ..." in text
    assert _within_the_column(ran.out)
    assert run_git(template_vault, "rev-parse", CLAIM_BRANCH).strip() == git_head_sha(
        template_vault
    )
    assert git_commit_count(template_vault) == commits


def test_the_command_that_ends_the_claim_carries_the_vault_it_was_made_in(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run(
        "session", "claim", "--topic", TOPIC, "--vault", "main", "--work-item", ITEM, "--apply"
    )

    assert ran.code == 0
    assert f"end --topic {TOPIC} --vault main --work-item {ITEM} ..." in _one_line(ran.out)


def test_a_published_work_of_the_item_is_a_note_on_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _claimed(commits=1)
    with patch(TOOL_CLOCK, return_value=NOON):
        tool.end(TOPIC, "Closed", "Done.\n", ITEM, "publish", "apply")

    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--apply")

    assert ran.code == 0
    assert ran.err.startswith(f"note: {ITEM} has published work awaiting the gate on loop/c/")
    assert "this claim starts without it." in ran.err
    assert "note:" not in ran.out


# --- claim: --json, flags, refusals -----------------------------------------------------------


def test_a_claim_json_answer_equals_the_handlers_for_the_same_arguments(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    handled = dict(payload_of(tool.claim(TOPIC, ITEM, "dry-run")))

    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--json")

    document = json.loads(ran.out)
    assert ran.code == 0
    assert _without_next_stage(document) == handled
    assert list(_without_next_stage(document)) == list(handled)
    assert _is_the_lanes_next_stage(document)


def test_a_claim_apply_json_carries_the_copy_the_tool_carries(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--apply", "--json")

    document = json.loads(ran.out)
    assert ran.code == 0
    assert document["mode"] == "apply"
    assert Path(document["copy"]).is_dir()
    assert list(_without_next_stage(document))[-1] == "copy"


@pytest.mark.parametrize("act", ["claim", "end"])
def test_the_flags_typed_before_the_subcommand_survive_it(
    vault_config: Path, template_vault: Path, run: RunCommand, act: str
) -> None:
    rest = ["--work-item", ITEM] if act == "claim" else ENTRY

    # One clock for both runs: a dry-run `end` answers the entry's time, and two calls can
    # fall a second apart.
    with patch(CLI_CLOCK, return_value=NOON):
        before = run("session", "--topic", TOPIC, "--vault", "main", "--json", act, *rest)
        after = run("session", act, *rest, "--topic", TOPIC, "--vault", "main", "--json")

    assert before.code == after.code == 0
    assert json.loads(before.out) == json.loads(after.out)
    assert before.out.lstrip().startswith("{")


def test_a_claim_without_a_work_item_is_misuse_and_prints_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--topic", TOPIC, "--json")

    assert (ran.code, ran.out) == (2, "")
    assert "--work-item" in ran.err


def test_a_claim_without_a_topic_is_misuse_and_prints_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--work-item", ITEM)

    assert (ran.code, ran.out) == (2, "")
    assert "--topic is required" in ran.err


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_a_held_item_is_refused_with_its_message_and_its_fix_and_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand, extra: list[str]
) -> None:
    _claimed()
    before = _everything_git_holds(template_vault)

    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--apply", *extra)

    assert (ran.code, ran.out) == (1, "")
    assert CLAIM_BRANCH in ran.err
    assert "To fix:" in ran.err
    assert _everything_git_holds(template_vault) == before


def test_a_name_no_branch_can_carry_is_refused_naming_its_rule_and_exits_one(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--topic", TOPIC, "--work-item", "a..b", "--apply")

    assert (ran.code, ran.out) == (1, "")
    assert "To fix:" in ran.err


def test_a_claim_on_an_unknown_topic_is_refused(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--topic", "no-such-topic", "--work-item", ITEM)

    assert (ran.code, ran.out) == (1, "")
    assert "no-such-topic" in ran.err


def test_a_claim_with_no_vault_configured_exits_three(
    unconfigured_env: Path, run: RunCommand
) -> None:
    ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM)

    assert (ran.code, ran.out) == (3, "")


def test_a_claim_reads_no_clock(vault_config: Path, template_vault: Path, run: RunCommand) -> None:
    with patch(CLI_CLOCK, side_effect=AssertionError("clock read")):
        ran = run("session", "claim", "--topic", TOPIC, "--work-item", ITEM, "--apply")

    assert ran.code == 0, ran.err


# --- end: the preview ------------------------------------------------------------------------


def test_an_end_dry_run_prints_the_entry_it_would_append_and_writes_nothing(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    before = _everything_git_holds(template_vault)
    default = VaultVcs(template_vault).default_branch()

    ran = _end(run_=run)

    assert ran.code == 0, ran.err
    lines = ran.out.splitlines()
    assert _one_line("\n".join(lines[:2])).startswith(
        f"Would append entry {ENTRY_AT} and commit it on {default}."
    )
    assert lines[1].startswith(f"{ENTRY_AT}  human:")
    assert "Closed the item" in lines[1]
    assert "  Both keys cited." in lines
    assert lines[-1] == "Nothing written."
    assert _everything_git_holds(template_vault) == before


def test_an_end_dry_run_lists_the_conditions_first_and_still_exits_zero(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    (template_vault / TOPIC / "a-page-in-progress.md").write_text("Not committed.\n")

    ran = _end(run_=run)

    lines = ran.out.splitlines()
    assert ran.code == 0, ran.err
    assert lines[0] == "--apply would refuse: 1 condition of an unclean exit holds."
    assert lines[1].startswith("  uncommitted_changes  ")
    assert "a-page-in-progress.md" in ran.out
    assert any(line.startswith("    fix: ") for line in lines)
    assert lines.index("Nothing written.") > 1
    assert _within_the_column(ran.out)


def test_an_end_dry_run_says_what_publishing_would_do_to_the_claim(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _claimed(commits=3)

    ran = _end("--work-item", ITEM, "--claim-outcome", "publish", run_=run)

    text = " ".join(ran.out.split())
    assert ran.code == 0, ran.err
    assert f"Would publish {ITEM}'s claim (3 commits) as loop/c/{TOPIC}/work-{ITEM}." in text
    assert "; the gate judges it at its next run." in text
    assert _within_the_column(ran.out)
    assert "  work item: g-002" in ran.out


def test_an_end_dry_run_says_what_removing_and_keeping_would_do(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _claimed()

    removing = _end("--work-item", ITEM, "--claim-outcome", "publish", run_=run)
    keeping = _end("--work-item", ITEM, "--claim-outcome", "keep_open", run_=run)

    assert f"Would remove {ITEM}'s claim; it holds no commit." in removing.out
    assert f"Would keep {ITEM}'s claim open on {CLAIM_BRANCH} (0 commits);" in keeping.out
    assert "the next begin recommends it first." in " ".join(keeping.out.split())


# --- end: the apply --------------------------------------------------------------------------


def test_an_end_apply_commits_the_entry_stamped_by_the_command_lines_clock(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    commits = git_commit_count(template_vault)
    default = VaultVcs(template_vault).default_branch()

    ran = _end("--apply", run_=run)

    head = git_head_sha(template_vault)
    assert ran.code == 0, ran.err
    assert _one_line(ran.out) == (
        f"Ended the session on {TOPIC}: entry {ENTRY_AT}, commit {head[:7]} on {default}."
    )
    assert _within_the_column(ran.out)
    assert git_commit_count(template_vault) == commits + 1
    assert ENTRY_AT in (template_vault / TOPIC / ".knotica" / "progress.md").read_text("utf-8")


def test_an_end_apply_over_an_unclean_exit_is_refused_naming_the_condition_and_its_fix(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    (template_vault / TOPIC / "a-page-in-progress.md").write_text("Not committed.\n")
    before = _everything_git_holds(template_vault)

    ran = _end("--apply", run_=run)

    assert (ran.code, ran.out) == (1, "")
    assert "uncommitted_changes" in ran.err
    assert "To fix:" in ran.err
    assert _everything_git_holds(template_vault) == before


@pytest.mark.parametrize(
    ("outcome", "commits", "sentence"),
    [
        ("publish", 2, f"Published {ITEM} (2 commits) as loop/c/{TOPIC}/work-{ITEM}."),
        ("publish", 0, f"Removed {ITEM}'s claim; it held no commit."),
        ("keep_open", 1, f"Kept {ITEM}'s claim open on {CLAIM_BRANCH} (1 commit);"),
    ],
)
def test_an_end_apply_says_what_became_of_the_claim(
    vault_config: Path,
    template_vault: Path,
    run: RunCommand,
    outcome: str,
    commits: int,
    sentence: str,
) -> None:
    _claimed(commits=commits)

    ran = _end("--apply", "--work-item", ITEM, "--claim-outcome", outcome, run_=run)

    assert ran.code == 0, ran.err
    assert sentence in " ".join(ran.out.split())
    assert _within_the_column(ran.out)


def test_keeping_a_claim_open_over_a_guarded_file_is_a_note_on_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    copy = _claimed()
    _commit_in(copy, GOALS_RECORD, "{}\n")

    ran = _end("--apply", "--work-item", ITEM, "--claim-outcome", "keep_open", run_=run)

    assert ran.code == 0, ran.err
    assert ran.err.startswith("note: ")
    assert "goals.json" in ran.err
    assert "note:" not in ran.out


def test_an_end_files_the_entry_under_the_declared_principal(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = _end("--json", "--principal-kind", "agent", "--principal-id", "night-run", run_=run)

    assert json.loads(ran.out)["entry"]["principal"] == {
        "kind": "agent",
        "id": "night-run",
        "surface": "cli",
    }


# --- end: --json and refusals ----------------------------------------------------------------


@pytest.mark.parametrize("claimed", [False, True])
def test_an_end_json_answer_equals_the_handlers_under_the_same_clock(
    vault_config: Path, template_vault: Path, run: RunCommand, claimed: bool
) -> None:
    if claimed:
        _claimed(commits=1)
    item, outcome = (ITEM, "publish") if claimed else ("", "")
    with patch(TOOL_CLOCK, return_value=NOON):
        handled = dict(
            payload_of(tool.end(TOPIC, "Closed the item", "Both keys cited.", item, outcome))
        )
    flags = ["--work-item", item, "--claim-outcome", outcome] if claimed else []

    ran = _end("--json", *flags, run_=run)

    document = json.loads(ran.out)
    handled["entry"]["principal"]["surface"] = "cli"
    assert ran.code == 0, ran.err
    assert _without_next_stage(document) == handled
    assert list(_without_next_stage(document)) == list(handled)
    assert _is_the_lanes_next_stage(document)


def test_an_end_json_apply_answers_the_commit_the_text_names(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = _end("--apply", "--json", run_=run)

    document = json.loads(ran.out)
    assert document["committed"] is True
    assert document["commit"] == git_head_sha(template_vault)


@pytest.mark.parametrize("missing", ["--entry-title", "--entry-body"])
def test_an_end_without_its_entry_is_misuse_and_prints_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand, missing: str
) -> None:
    arguments = list(ENTRY)
    at = arguments.index(missing)
    del arguments[at : at + 2]

    ran = run("session", "end", "--topic", TOPIC, *arguments, "--json")

    assert (ran.code, ran.out) == (2, "")
    assert missing in ran.err


def test_an_outcome_the_tool_does_not_have_is_misuse_naming_the_two(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = _end("--claim-outcome", "keep-open", run_=run)

    assert (ran.code, ran.out) == (2, "")
    assert "publish" in ran.err
    assert "keep_open" in ran.err


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_an_open_claim_named_with_no_outcome_is_refused_with_its_fix_and_no_document(
    vault_config: Path, template_vault: Path, run: RunCommand, extra: list[str]
) -> None:
    _claimed()

    ran = _end("--work-item", ITEM, *extra, run_=run)

    assert (ran.code, ran.out) == (1, "")
    assert "claim_outcome" in ran.err
    assert "To fix:" in ran.err


def test_an_outcome_with_no_open_claim_is_refused_exit_one(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = _end("--work-item", ITEM, "--claim-outcome", "publish", run_=run)

    assert (ran.code, ran.out) == (1, "")
    assert ErrorCode.INVALID_ARGUMENT not in ran.err
    assert "no open claim" in ran.err


def test_an_end_with_no_vault_configured_exits_three(
    unconfigured_env: Path, run: RunCommand
) -> None:
    ran = _end(run_=run)

    assert (ran.code, ran.out) == (3, "")


def test_the_help_of_each_act_names_its_arguments(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    claim_help = run("session", "claim", "--help")
    end_help = run("session", "end", "--help")

    assert claim_help.code == end_help.code == 0
    assert "--work-item" in claim_help.out
    assert "--apply" in claim_help.out
    for flag in ("--entry-title", "--entry-body", "--claim-outcome", "--work-item", "--apply"):
        assert flag in end_help.out
    assert "{publish,keep_open}" in end_help.out
