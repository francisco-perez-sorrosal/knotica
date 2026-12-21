"""The vault charter's two commands: ``knotica vault charter`` and ``... charter approve``."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.cli import vault as vault_cli
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.vault_charter import CHARTER_PATH
from knotica.mcp_server import tools_dispatch_vault_catalog as payloads

VAULT = "main"
NOW = "2026-12-21T10:00:00Z"
DRAFT_FLAGS = [
    "--kind",
    "subject",
    "--summary",
    "Agent memory systems and how they are evaluated.",
    "--covers",
    "agent memory",
    "--covers",
    "retrieval benchmarks",
    "--leaves-out",
    "model training",
    "--owner-words",
    "I keep what I read about agents that remember.",
]
EXIT_OF_THE_CODE = [
    pytest.param(ErrorCode.INVALID_ARGUMENT, 1, id="invalid-argument"),
    pytest.param(ErrorCode.INVALID_FRONTMATTER, 1, id="invalid-frontmatter"),
    pytest.param(ErrorCode.GIT_ERROR, 1, id="git-error"),
    pytest.param(ErrorCode.LOCK_BUSY, 1, id="lock-busy"),
    pytest.param(ErrorCode.WRITER_FLOOR, 1, id="writer-floor"),
    pytest.param(ErrorCode.NOT_CONFIGURED, 3, id="not-configured"),
    pytest.param(ErrorCode.ACCESS_DENIED, 6, id="access-denied"),
]


@pytest.fixture(autouse=True)
def the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    monkeypatch.setattr(payloads, "_clock", lambda: datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC))


def parse(*argv: str) -> argparse.Namespace:
    """The arguments as a private parser holding only these two commands reads them."""
    parser = argparse.ArgumentParser(prog="knotica vault")
    vault_cli.add_charter_commands(parser.add_subparsers(dest="command"))
    return parser.parse_args(["charter", *argv])


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = vault_cli.run_charter(parse(*argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def approve(*extra: str, vault: str = VAULT) -> list[str]:
    return ["approve", "--vault", vault, *extra]


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


# --- the charter's read --------------------------------------------------------------------


def test_a_charter_that_is_set_prints_its_stamp_and_every_field_as_the_interface_shows(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(
        capsys,
        *approve(*DRAFT_FLAGS, "--apply", "--principal-kind", "human", "--principal-id", "fran"),
    )

    code, out, err = run(capsys, "--vault", VAULT)

    assert (code, err) == (0, "")
    assert out == (
        "main  charter set  subject\n"
        f"approved {NOW} by human:fran\n"
        "summary     Agent memory systems and how they are evaluated.\n"
        "covers      - agent memory\n"
        "            - retrieval benchmarks\n"
        "leaves out  - model training\n"
        "owner's words\n"
        "  I keep what I read about agents that remember.\n"
    )


def test_a_charter_with_nothing_left_out_says_none(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, *approve(*DRAFT_FLAGS[:8], "--owner-words", "Mine.", "--apply"))

    out = run(capsys, "--vault", VAULT)[1]

    assert "leaves out  (none)\n" in out


def test_a_vault_with_no_charter_prints_one_line_and_the_note_on_standard_error(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "--vault", VAULT)

    assert (code, out) == (0, "main  no charter\n")
    assert err == (
        "main has no charter. Approving one is a person's act: ask the person to run"
        " /knotica:charter --vault main.\n"
    )


def test_an_unreadable_charter_prints_its_reason_and_the_note_on_standard_error(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (template_vault / CHARTER_PATH).parent.mkdir(exist_ok=True)
    (template_vault / CHARTER_PATH).write_text("{ not json", encoding="utf-8")

    code, out, err = run(capsys, "--vault", VAULT)

    assert (code, out) == (0, "main  charter unreadable (malformed)\n")
    assert "cannot be read (malformed" in err


def test_a_json_read_prints_the_tools_answer_alone_on_standard_output(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, *approve(*DRAFT_FLAGS, "--apply"))
    answer = payloads.charter_read_payload(VAULT)

    code, out, err = run(capsys, "--vault", VAULT, "--json")

    assert (code, err) == (0, "")
    assert out == json.dumps(answer, indent=2, ensure_ascii=False) + "\n"


def test_a_json_read_of_an_absent_charter_keeps_the_note_inside_the_document(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "--vault", VAULT, "--json")

    assert (code, err) == (0, "")
    assert json.loads(out)["state"] == "absent"


# --- the approval --------------------------------------------------------------------------


def test_a_dry_run_prints_the_draft_what_changes_and_that_nothing_was_written(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = head(template_vault)

    code, out, err = run(capsys, *approve(*DRAFT_FLAGS))

    assert (code, err) == (0, "")
    assert out == (
        "main  charter draft  subject\n"
        f"approved {NOW} by human:owner\n"
        "summary     Agent memory systems and how they are evaluated.\n"
        "covers      - agent memory\n"
        "            - retrieval benchmarks\n"
        "leaves out  - model training\n"
        "owner's words\n"
        "  I keep what I read about agents that remember.\n"
        "changes: new\n"
        "dry run: nothing written. Run again with --apply to approve.\n"
    )
    assert head(template_vault) == before


def test_a_dry_run_with_nothing_drafted_prints_each_problem_then_the_rules(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, *approve())

    lines = out.splitlines()
    assert code == 0
    assert lines[0] == "problems (4):"
    assert lines[1].startswith("- kind: ")
    assert " To fix: " in out
    assert lines.index("rules:") > 4
    assert "  kind: Exactly one of subject" in out
    assert lines[-1] == "dry run: nothing written."
    assert "changes:" not in out


def test_an_apply_prints_the_commit_it_made_in_eight_characters(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, *approve(*DRAFT_FLAGS, "--apply"))

    assert code == 0
    assert out.splitlines()[-1] == f"approved: committed {head(template_vault)[:8]}."
    assert (template_vault / CHARTER_PATH).is_file()


def test_an_apply_equal_to_the_stored_charter_says_nothing_changed_and_commits_nothing(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, *approve(*DRAFT_FLAGS, "--apply"))
    before = head(template_vault)

    code, out, _ = run(capsys, *approve(*DRAFT_FLAGS, "--apply"))

    assert code == 0
    assert out.splitlines()[-2:] == [
        "changes: unchanged",
        "approved: nothing changed, nothing committed.",
    ]
    assert head(template_vault) == before


def test_a_revision_names_the_fields_it_replaces(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, *approve(*DRAFT_FLAGS, "--apply"))

    out = run(capsys, *approve(*DRAFT_FLAGS[:4], "--covers", "agent memory", *DRAFT_FLAGS[8:]))[1]

    assert "changes: replaced (covers)\n" in out


def test_a_repeated_covers_flag_keeps_every_entry_in_the_order_given() -> None:
    args = parse(*approve("--covers", "zeta", "--covers", "alpha", "--leaves-out", "mu"))

    assert (args.covers, args.leaves_out) == (["zeta", "alpha"], ["mu"])


@pytest.mark.parametrize("kind", ["team", "Subject"])
def test_a_kind_that_is_not_one_of_the_three_is_a_dry_runs_problem_not_a_misuse(
    vault_config: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    flags = ["--kind", kind, *DRAFT_FLAGS[2:]]

    code, out, _ = run(capsys, *approve(*flags))

    assert code == 0
    assert out.splitlines()[0] == "problems (1):"
    assert out.splitlines()[1].startswith("- kind: ")


def test_a_json_dry_run_prints_the_tools_answer_with_nothing_else(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, *approve(*DRAFT_FLAGS, "--json"))
    answer = payloads.charter_payload(
        VAULT, "dry-run", args_draft(), Principal("human", "owner", "cli")
    )

    assert (code, err) == (0, "")
    assert json.loads(out) == answer
    assert out == json.dumps(answer, indent=2, ensure_ascii=False) + "\n"


def args_draft() -> dict[str, Any]:
    return {
        "kind": "subject",
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ["agent memory", "retrieval benchmarks"],
        "leaves_out": ["model training"],
        "owner_words": "I keep what I read about agents that remember.",
    }


def test_no_line_of_a_text_form_passes_eighty_columns(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    long_words = " ".join(["remember"] * 60)
    flags = ["--kind", "subject", "--summary", long_words, "--covers", long_words[:120]]
    flags += ["--owner-words", long_words]

    out = run(capsys, *approve(*flags, "--apply"))[1] + run(capsys, "--vault", VAULT)[1]
    problems = run(capsys, *approve("--summary", "x" * 2000))[1]

    assert max(len(line) for line in (out + problems).splitlines()) <= 80


def test_the_stamp_names_the_principal_the_flags_declare(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = run(
        capsys, *approve(*DRAFT_FLAGS, "--principal-kind", "human", "--principal-id", "fran")
    )[1]

    assert f"approved {NOW} by human:fran\n" in out


# --- refusals and exits --------------------------------------------------------------------


@pytest.mark.parametrize("argv", [["--json"], approve()[:1]])
def test_a_charter_command_with_no_vault_is_a_misuse_that_exits_two(
    vault_config: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    code, out, err = run(capsys, *argv)

    assert (code, out) == (2, "")
    assert "--vault" in err


def test_no_vault_configured_exits_three_and_prints_no_document(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = run(capsys, "--vault", VAULT)

    assert (code, out) == (3, "")
    assert err.splitlines()[-1].startswith("To fix: ")


def test_a_vault_the_configuration_does_not_name_exits_three(
    vault_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(capsys, "--vault", "nowhere")[0] == 3


@pytest.mark.parametrize(("code", "exit_status"), EXIT_OF_THE_CODE)
@pytest.mark.parametrize("json_flag", [[], ["--json"]])
def test_each_refusal_exits_by_its_code_and_prints_the_message_and_fix_on_standard_error_alone(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code: ErrorCode,
    exit_status: int,
    json_flag: list[str],
) -> None:
    def refuse(*_: object) -> dict[str, Any]:
        raise KnoticaError(code, "The act failed because of a reason.", fix="Do the fix.")

    monkeypatch.setattr(payloads, "charter_payload", refuse)

    status, out, err = run(capsys, *approve(*json_flag))

    assert (status, out) == (exit_status, "")
    assert err == "The act failed because of a reason.\nTo fix: Do the fix.\n"


def test_an_apply_with_a_problem_standing_is_a_refusal_and_writes_nothing(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = head(template_vault)

    code, out, err = run(capsys, *approve("--apply"))

    assert (code, out) == (1, "")
    assert "the dry run answers 4 problems" in err
    assert head(template_vault) == before


def test_an_apply_by_a_principal_that_is_not_a_person_exits_six_and_writes_nothing(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = head(template_vault)
    agent = ["--principal-kind", "agent", "--principal-id", "an-agent"]

    code, out, err = run(capsys, *approve(*DRAFT_FLAGS, "--apply", *agent))

    assert (code, out) == (6, "")
    assert "To fix: Approving a vault's charter is a person's act" in err
    assert head(template_vault) == before


def test_an_apply_over_an_unreadable_charter_is_a_refusal_that_exits_one(
    vault_config: Path, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (template_vault / CHARTER_PATH).parent.mkdir(exist_ok=True)
    (template_vault / CHARTER_PATH).write_text("{ not json", encoding="utf-8")
    run_git(template_vault, "add", "--", CHARTER_PATH)
    run_git(template_vault, "commit", "-q", "-m", "by hand")

    code, out, err = run(capsys, *approve(*DRAFT_FLAGS, "--apply"))

    assert (code, out) == (1, "")
    assert "cannot be read (malformed" in err


# --- the parsers ---------------------------------------------------------------------------


def test_the_vault_may_come_before_or_after_the_approve_word() -> None:
    before = parse("--vault", "alpha", "approve", "--kind", "subject")
    after = parse("approve", "--vault", "alpha", "--kind", "subject")

    assert (before.vault, before.charter_command) == (after.vault, after.charter_command)
    assert (before.vault, before.kind) == ("alpha", "subject")


def test_the_kind_flag_takes_any_text_so_a_wrong_kind_is_never_the_parsers_error() -> None:
    assert parse(*approve("--kind", "anything at all")).kind == "anything at all"


def test_a_dry_run_is_the_default_and_apply_and_json_are_flags_that_default_off() -> None:
    args = parse(*approve())

    assert (args.apply, args.json) == (False, False)
