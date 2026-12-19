"""``knotica improve hot`` and ``improve progress``: the session layer on the command line.

Each case runs ``knotica.cli.main`` in process against a configured scratch vault with real git
history and reads the exit status and both streams. The commands print what the two reads answer
(the text to standard output, the measure to standard error), so these cases hold what the command
adds: its streams, its exit statuses, the preview that writes nothing, and the one commit an
apply leaves.
"""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of
from support.vault import git_commit_count, git_head_sha

import knotica.cli as cli_mod
from knotica.cli import session_layer
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_NOT_CONFIGURED
from knotica.core.access import Policy
from knotica.core.capabilities import CLASSES
from knotica.core.hot_layer import HARD_LIMIT_BYTES, hot_path
from knotica.core.operations.hot_write import write_hot
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import parse_declaration
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
OWNER = parse_declaration("", "", surface="cli")
AN_AGENT = ["--principal-kind", "agent", "--principal-id", "night-run"]


class Ran:
    """One run of the command line: its exit status and what it said on each stream."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err


type RunCommand = Callable[..., Ran]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> RunCommand:
    def _run(*arguments: str) -> Ran:
        capsys.readouterr()
        try:
            code = cli_mod.main(["improve", *arguments])
        except SystemExit as refused:  # a parser refusal carries its exit status
            code = refused.code if isinstance(refused.code, int) else 2
        captured = capsys.readouterr()
        return Ran(code, captured.out, captured.err)

    return _run


def _hot(vault: Path, text: str) -> None:
    write_hot(
        LocalFSStore(vault), vault, TOPIC, text, mode="apply", clock=lambda: NOON, principal=OWNER
    )


def _entry(vault: Path, title: str, body: str, work_item: str = "") -> None:
    append_progress(
        LocalFSStore(vault),
        vault,
        TOPIC,
        title,
        body,
        work_item,
        mode="apply",
        clock=lambda: NOON,
        principal=OWNER,
    )


# --- improve hot ---------------------------------------------------------------------------


def test_the_hot_command_prints_the_text_whole_and_its_size_on_the_other_stream(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _hot(template_vault, "Read the charter first.\nThen the journal.\n")

    ran = run("hot", "--topic", TOPIC)

    assert (ran.code, ran.out) == (0, "Read the charter first.\nThen the journal.\n")
    assert f"of {HARD_LIMIT_BYTES:,}" in ran.err


def test_a_quiet_hot_command_keeps_the_size_off_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _hot(template_vault, "Short.\n")

    ran = run("hot", "--topic", TOPIC, "--quiet")

    assert (ran.code, ran.out, ran.err) == (0, "Short.\n", "")


def test_a_topic_with_no_layer_prints_nothing_and_says_so_on_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("hot", "--topic", TOPIC)

    assert (ran.code, ran.out) == (0, "")
    assert "no hot layer" in ran.err and TOPIC in ran.err


def test_a_control_character_in_the_layer_reaches_the_terminal_as_its_escape(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    layer = template_vault / hot_path(TOPIC)
    layer.write_bytes(b"clear\x1b[2J then \ttab\n")

    ran = run("hot", "--topic", TOPIC)

    assert ran.out == "clear\\x1b[2J then \ttab\n"
    assert "\x1b" not in ran.out


def test_a_layer_saved_with_crlf_prints_plain_line_breaks(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    layer = template_vault / hot_path(TOPIC)
    layer.write_bytes(b"first\r\nsecond\r\n")

    ran = run("hot", "--topic", TOPIC)

    assert ran.out == "first\nsecond\n"


def test_a_lone_carriage_return_in_the_layer_reaches_the_terminal_as_its_escape(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    layer = template_vault / hot_path(TOPIC)
    layer.write_bytes(b"shown\rhidden\n")

    ran = run("hot", "--topic", TOPIC)

    assert ran.out == "shown\\x0dhidden\n"


def test_a_layer_that_is_not_text_is_an_error_naming_the_reason(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    (template_vault / hot_path(TOPIC)).write_bytes(b"\xff\xfe\x00")

    ran = run("hot", "--topic", TOPIC)

    assert (ran.code, ran.out) == (1, "")
    assert "not UTF-8" in ran.err


def test_a_topic_the_vault_does_not_hold_is_an_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("hot", "--topic", "no-such-topic")

    assert (ran.code, ran.out) == (1, "")
    assert "no-such-topic" in ran.err


def test_a_hot_command_with_no_topic_is_misuse(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("hot")

    assert (ran.code, ran.out) == (2, "")
    assert "--topic" in ran.err


# --- improve hot write ---------------------------------------------------------------------


def _source(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "hot.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_hot_write_without_apply_previews_and_commits_nothing(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    before = git_head_sha(template_vault)

    ran = run("hot", "write", "--topic", TOPIC, "--from", str(_source(tmp_path, "New.\n")))

    assert ran.code == 0 and git_head_sha(template_vault) == before
    assert not (template_vault / hot_path(TOPIC)).exists()
    assert "nothing written" in ran.out.lower() and "--apply" in ran.out


def test_a_hot_write_with_apply_commits_the_layer_once(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    commits = git_commit_count(template_vault)

    ran = run(
        "hot", "write", "--topic", TOPIC, "--from", str(_source(tmp_path, "New.\n")), "--apply"
    )

    assert ran.code == 0 and git_commit_count(template_vault) == commits + 1
    assert run("hot", "--topic", TOPIC).out == "New.\n"
    assert git_head_sha(template_vault)[:7] in ran.out


def test_a_hot_write_of_an_empty_file_with_apply_removes_the_layer(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    _hot(template_vault, "To go.\n")

    ran = run("hot", "write", "--topic", TOPIC, "--from", str(_source(tmp_path, "")), "--apply")

    assert ran.code == 0 and not (template_vault / hot_path(TOPIC)).exists()


def test_an_apply_over_the_cap_is_refused_with_nothing_written(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    before = git_head_sha(template_vault)
    too_long = _source(tmp_path, "x" * (HARD_LIMIT_BYTES + 1))

    ran = run("hot", "write", "--topic", TOPIC, "--from", str(too_long), "--apply")

    assert ran.code == 1 and git_head_sha(template_vault) == before
    assert f"{HARD_LIMIT_BYTES:,}" in ran.err and "To fix:" in ran.err


def test_a_preview_over_the_cap_says_an_apply_would_be_refused(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    too_long = _source(tmp_path, "x" * (HARD_LIMIT_BYTES + 1))

    ran = run("hot", "write", "--topic", TOPIC, "--from", str(too_long))

    assert ran.code == 0 and "refuse" in ran.out


def test_a_source_file_that_is_missing_or_not_text_is_misuse(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    binary = tmp_path / "binary.md"
    binary.write_bytes(b"\xff\xfe\x00")

    missing = run("hot", "write", "--topic", TOPIC, "--from", str(tmp_path / "absent.md"))
    not_text = run("hot", "write", "--topic", TOPIC, "--from", str(binary))

    assert (missing.code, not_text.code) == (2, 2)
    assert "absent.md" in missing.err and "binary.md" in not_text.err


def test_a_hot_write_with_no_source_is_misuse(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    assert run("hot", "write", "--topic", TOPIC).code == 2


def test_the_topic_and_vault_flags_may_come_before_the_write_word(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    source = str(_source(tmp_path, "Order.\n"))

    ran = run("hot", "--topic", TOPIC, "--vault", "main", "write", "--from", source, "--apply")

    assert ran.code == 0 and run("hot", "--topic", TOPIC).out == "Order.\n"


def test_a_write_by_an_agent_is_stamped_with_the_principal_it_declared(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    source = str(_source(tmp_path, "By a night run.\n"))

    run("hot", "write", "--topic", TOPIC, "--from", source, "--apply", *AN_AGENT)

    assert "written_by: agent:night-run:cli" in (template_vault / hot_path(TOPIC)).read_text()


# --- improve progress ----------------------------------------------------------------------


def test_the_progress_command_prints_each_entry_newest_first_with_its_parts(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _entry(template_vault, "First entry", "Body of the first.")
    _entry(template_vault, "Second entry", "Body of the second.", work_item="w/2")

    ran = run("progress", "--topic", TOPIC)

    assert ran.code == 0
    assert ran.out.index("Second entry") < ran.out.index("First entry")
    assert "Body of the second." in ran.out and "w/2" in ran.out
    assert "owner" in ran.out


def test_a_topic_with_no_journal_prints_nothing_and_says_so_on_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("progress", "--topic", TOPIC)

    assert (ran.code, ran.out) == (0, "")
    assert "no progress" in ran.err


def test_a_limit_shows_that_many_entries_and_says_how_many_are_left(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    for number in range(3):
        _entry(template_vault, f"Entry {number}", "body")

    ran = run("progress", "--topic", TOPIC, "--limit", "2")

    assert ran.code == 0 and "Entry 2" in ran.out and "Entry 1" in ran.out
    assert "Entry 0" not in ran.out
    assert "1 more" in ran.err


@pytest.mark.parametrize("limit", ["0", "21", "-1"])
def test_a_limit_outside_its_range_is_misuse_naming_the_range(
    limit: str, vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("progress", "--topic", TOPIC, "--limit", limit)

    assert (ran.code, ran.out) == (2, "")
    assert "1 to 20" in ran.err


def test_a_control_character_in_an_entry_reaches_the_terminal_as_its_escape(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _entry(template_vault, "Plain title", "line\x1b[31m red\x07")

    ran = run("progress", "--topic", TOPIC)

    assert "\x1b" not in ran.out and "\x07" not in ran.out
    assert "\\x1b" in ran.out


def test_a_progress_command_for_a_topic_the_vault_does_not_hold_is_an_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("progress", "--topic", "no-such-topic")

    assert (ran.code, ran.out) == (1, "")
    assert "no-such-topic" in ran.err


# --- no vault, access ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["hot", "--topic", TOPIC], id="hot"),
        pytest.param(["hot", "write", "--topic", TOPIC, "--from", "x.md"], id="hot-write"),
        pytest.param(["progress", "--topic", TOPIC], id="progress"),
    ],
)
def test_a_command_with_no_vault_configured_exits_not_configured(
    arguments: list[str], unconfigured_env: Path, run: RunCommand
) -> None:
    assert run(*arguments).code == EXIT_NOT_CONFIGURED


def test_a_vault_the_configuration_does_not_hold_exits_not_configured(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("hot", "--topic", TOPIC, "--vault", "elsewhere")

    assert ran.code == EXIT_NOT_CONFIGURED and "elsewhere" in ran.err


def test_a_policy_that_withholds_writes_refuses_the_write_and_lets_both_reads_through(
    vault_config: Path, template_vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    no_writes = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"write"}})
    source = str(_source(tmp_path, "Refused.\n"))
    before = git_head_sha(template_vault)

    refused = cli_mod.main(
        ["improve", "hot", "write", "--topic", TOPIC, "--from", source, "--apply", *AN_AGENT],
        policy=no_writes,
    )
    hot = cli_mod.main(["improve", "hot", "--topic", TOPIC, *AN_AGENT], policy=no_writes)
    progress = cli_mod.main(["improve", "progress", "--topic", TOPIC, *AN_AGENT], policy=no_writes)

    assert (refused, hot, progress) == (EXIT_ACCESS_DENIED, 0, 0)
    assert git_head_sha(template_vault) == before


def test_the_command_module_reads_the_time_from_one_seam() -> None:
    assert callable(session_layer._clock)  # noqa: SLF001 -- the seam a test replaces


# --- improve hot write --from - ------------------------------------------------------------


@pytest.fixture
def stdin(monkeypatch: pytest.MonkeyPatch) -> Callable[[bytes], None]:
    """Replace standard input with these bytes; the command reads its ``buffer``, as it reads a file."""

    def _feed(data: bytes) -> None:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))

    return _feed


def test_a_hot_write_from_standard_input_previews_and_commits_nothing(
    vault_config: Path, template_vault: Path, run: RunCommand, stdin: Callable[[bytes], None]
) -> None:
    before = git_head_sha(template_vault)
    stdin(b"Piped.\n")

    ran = run("hot", "write", "--topic", TOPIC, "--from", "-")

    assert ran.code == 0 and git_head_sha(template_vault) == before
    assert not (template_vault / hot_path(TOPIC)).exists()
    assert "nothing written" in ran.out.lower() and "--apply" in ran.out


def test_a_hot_write_from_standard_input_with_apply_writes_the_text_as_it_came(
    vault_config: Path, template_vault: Path, run: RunCommand, stdin: Callable[[bytes], None]
) -> None:
    commits = git_commit_count(template_vault)
    stdin("Café\r\nsecond line\n".encode())

    ran = run("hot", "write", "--topic", TOPIC, "--from", "-", "--apply")

    assert ran.code == 0 and git_commit_count(template_vault) == commits + 1
    assert b"Caf\xc3\xa9\r\nsecond line\n" in (template_vault / hot_path(TOPIC)).read_bytes()


def test_standard_input_that_is_not_text_is_misuse_and_writes_nothing(
    vault_config: Path, template_vault: Path, run: RunCommand, stdin: Callable[[bytes], None]
) -> None:
    before = git_head_sha(template_vault)
    stdin(b"\xff\xfe\x00")

    ran = run("hot", "write", "--topic", TOPIC, "--from", "-", "--apply")

    assert (ran.code, ran.out) == (2, "")
    assert "--from -" in ran.err and "UTF-8" in ran.err
    assert git_head_sha(template_vault) == before


# --- --json --------------------------------------------------------------------------------


def _mcp_answer(verb: str, action: str, **arguments: Any) -> dict[str, Any]:
    """What ``improve action=<verb>`` answers for the scratch vault, ``next_stage`` included."""
    request = {
        "action": verb,
        f"{verb}_action": action,
        "topic": TOPIC,
        "vault": "main",
        **arguments,
    }
    result = call_tool(build_full_server(), "improve", request)
    assert not result.isError, payload_of(result)
    return dict(payload_of(result))


def test_the_json_of_hot_is_the_answer_of_the_hot_read_before_and_after_a_write(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    absent = run("hot", "--topic", TOPIC, "--json")
    _hot(template_vault, "Read the charter first.\n")
    present = run("hot", "--topic", TOPIC, "--json")

    assert (absent.code, present.code) == (0, 0)
    assert json.loads(present.out) == _mcp_answer("hot", "read")
    assert json.loads(present.out)["state"] == "present"
    assert json.loads(absent.out) == {
        "topic": TOPIC,
        "state": "absent",
        "next_stage": json.loads(present.out)["next_stage"],
    }


def test_the_json_of_a_hot_layer_prints_nothing_else_on_standard_output(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    _hot(template_vault, "Read the charter first.\n")

    ran = run("hot", "--topic", TOPIC, "--json")

    assert json.loads(ran.out)["hot_text"] == "Read the charter first.\n"
    assert ran.out.count("\n") > 1 and ran.out.endswith("}\n")  # one document, no text before it
    assert f"of {HARD_LIMIT_BYTES:,}" in ran.err


def test_the_json_of_a_hot_write_preview_is_the_answer_of_the_write_in_dry_run(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    source = str(_source(tmp_path, "New.\n"))

    ran = run("hot", "write", "--topic", TOPIC, "--from", source, "--json")

    assert ran.code == 0
    assert json.loads(ran.out) == _mcp_answer("hot", "write", hot_text="New.\n", mode="dry-run")
    assert not (template_vault / hot_path(TOPIC)).exists()


def test_the_json_of_a_hot_write_with_apply_names_the_commit_it_made(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    source = str(_source(tmp_path, "New.\n"))

    ran = run("hot", "write", "--topic", TOPIC, "--from", source, "--apply", "--json")

    shown = json.loads(ran.out)
    assert ran.code == 0 and shown["mode"] == "apply" and shown["committed"] is True
    assert shown["commit"] == git_head_sha(template_vault)
    assert "next_stage" in shown


def test_the_json_flag_may_come_before_the_write_word(
    vault_config: Path, template_vault: Path, tmp_path: Path, run: RunCommand
) -> None:
    source = str(_source(tmp_path, "Order.\n"))

    ran = run("hot", "--json", "write", "--topic", TOPIC, "--from", source)

    assert json.loads(ran.out)["mode"] == "dry-run"


def test_the_json_of_progress_is_the_answer_of_the_progress_read(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    for number in range(3):
        _entry(template_vault, f"Entry {number}", "body", work_item="w/1")

    ran = run("progress", "--topic", TOPIC, "--limit", "2", "--json")

    assert ran.code == 0
    assert json.loads(ran.out) == _mcp_answer("progress", "read", limit=2)
    assert len(json.loads(ran.out)["entries"]) == 2


def test_the_json_of_a_refusal_is_no_document_and_the_message_on_standard_error(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("hot", "--topic", "no-such-topic", "--json")

    assert (ran.code, ran.out) == (1, "")
    assert "no-such-topic" in ran.err


def test_the_json_of_a_layer_that_is_not_text_is_the_answer_and_still_exit_one(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    (template_vault / hot_path(TOPIC)).write_bytes(b"\xff\xfe\x00")

    ran = run("hot", "--topic", TOPIC, "--json")

    assert ran.code == 1
    assert json.loads(ran.out)["reason"] == "not_utf8"
    assert "not UTF-8" in ran.err
