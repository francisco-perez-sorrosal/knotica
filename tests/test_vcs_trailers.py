"""The commit writer records who acted: the trailer block on `commit_paths` and `VaultTransaction`.

Everything runs against a real temporary git repository (the ``template_vault``
fixture) and reads the block back with git's own ``interpret-trailers``, so the
block is checked as git parses it, not as knotica renders it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from knotica.core.operation_classes import (
    RecordedCommit,
    TransactionOperation,
    read_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.principal import TEST_OPERATION, TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, parse_log_entries, run_git

TRAILER_KEYS = [
    "Knotica-Principal-Kind",
    "Knotica-Principal-Id",
    "Knotica-Surface",
    "Knotica-Operation",
]
A_SUBJECT = "knotica(write_page): agentic-systems — Agent Memory"
PAGE = "agentic-systems/trailer-page.md"
PAGE_CONTENT = "---\ntitle: Trailer page\n---\n\nBody.\n"
# Differs from `TEST_PRINCIPAL` in every field, so a block that carries the
# wrong principal cannot read back as the expected one.
AN_AGENT = Principal("agent", "worker-7", "mcp")


@pytest.fixture
def vcs(template_vault: Path) -> VaultVcs:
    return VaultVcs(template_vault)


def _commit_message(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%B")


def _parsed_trailers(vault: Path) -> list[tuple[str, str]]:
    """The HEAD message's trailers as git's ``interpret-trailers --parse`` reads them."""
    parsed = subprocess.run(
        ["git", "-C", str(vault), "interpret-trailers", "--parse"],
        input=_commit_message(vault),
        capture_output=True,
        text=True,
        check=True,
    )
    return [tuple(line.split(": ", 1)) for line in parsed.stdout.splitlines() if line]  # type: ignore[misc]


def _identity(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%an <%ae> | %cn <%ce>").strip()


def _stage_page(vault: Path, name: str = "trailer-page.md") -> str:
    path = vault / "agentic-systems" / name
    path.write_text(PAGE_CONTENT, encoding="utf-8")
    return f"agentic-systems/{name}"


def _write_with_transaction(
    vault: Path, op: str | TransactionOperation, *, principal: Principal | None = None
) -> None:
    with VaultTransaction(
        LocalFSStore(vault), vault, op, "agentic-systems", "Trailer page", principal=principal
    ) as txn:
        txn.write(PAGE, PAGE_CONTENT)


# ---------------------------------------------------------------------------
# commit_paths
# ---------------------------------------------------------------------------


def test_the_block_reads_back_as_the_four_keys_once_each_in_order(
    vcs: VaultVcs, template_vault: Path
) -> None:
    vcs.commit_paths(
        [_stage_page(template_vault)],
        A_SUBJECT,
        principal=AN_AGENT,
        operation=TransactionOperation.WRITE_PAGE,
    )

    assert _parsed_trailers(template_vault) == [
        ("Knotica-Principal-Kind", "agent"),
        ("Knotica-Principal-Id", "worker-7"),
        ("Knotica-Surface", "mcp"),
        ("Knotica-Operation", "write-page"),
    ]


def test_the_block_is_the_last_paragraph_after_a_blank_line(
    vcs: VaultVcs, template_vault: Path
) -> None:
    vcs.commit_paths(
        [_stage_page(template_vault)], A_SUBJECT, principal=TEST_PRINCIPAL, operation=TEST_OPERATION
    )

    subject, blank, *block = _commit_message(template_vault).rstrip("\n").split("\n")
    assert (subject, blank) == (A_SUBJECT, "")
    assert [line.split(":", 1)[0] for line in block] == TRAILER_KEYS


def test_the_total_reader_recovers_the_recorded_commit(vcs: VaultVcs, template_vault: Path) -> None:
    vcs.commit_paths(
        [_stage_page(template_vault)], A_SUBJECT, principal=AN_AGENT, operation=TEST_OPERATION
    )

    assert read_trailer_block(_commit_message(template_vault)) == RecordedCommit(
        AN_AGENT, TEST_OPERATION
    )


def test_a_commit_with_a_principal_keeps_the_subject_and_the_identity(
    vcs: VaultVcs, template_vault: Path
) -> None:
    vcs.commit_paths([_stage_page(template_vault, "plain.md")], A_SUBJECT)
    plain_subject = run_git(template_vault, "log", "-1", "--format=%s").strip()
    plain_identity = _identity(template_vault)

    vcs.commit_paths(
        [_stage_page(template_vault, "attributed.md")],
        A_SUBJECT,
        principal=AN_AGENT,
        operation=TEST_OPERATION,
    )

    assert run_git(template_vault, "log", "-1", "--format=%s").strip() == plain_subject
    assert _identity(template_vault) == plain_identity


def test_a_call_with_neither_principal_nor_operation_writes_no_block(
    vcs: VaultVcs, template_vault: Path
) -> None:
    vcs.commit_paths([_stage_page(template_vault)], A_SUBJECT)

    assert _commit_message(template_vault).strip() == A_SUBJECT
    assert read_trailer_block(_commit_message(template_vault)) is None


@pytest.mark.parametrize(
    ("principal", "operation"), [(TEST_PRINCIPAL, None), (None, TEST_OPERATION)]
)
def test_half_a_pair_is_refused_before_any_git_command_runs(
    vcs: VaultVcs,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    principal: Principal | None,
    operation: TransactionOperation | None,
) -> None:
    paths = [_stage_page(template_vault)]
    before = git_commit_count(template_vault)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("git ran before the pair was checked")

    monkeypatch.setattr(VaultVcs, "_run", refuse)

    with pytest.raises(ValueError, match="principal"):
        vcs.commit_paths(paths, A_SUBJECT, principal=principal, operation=operation)

    monkeypatch.undo()
    assert git_commit_count(template_vault) == before


# ---------------------------------------------------------------------------
# VaultTransaction
# ---------------------------------------------------------------------------


def test_a_transaction_with_a_member_writes_the_block_under_the_subject_name(
    template_vault: Path,
) -> None:
    _write_with_transaction(template_vault, TransactionOperation.WRITE_PAGE, principal=AN_AGENT)

    assert run_git(template_vault, "log", "-1", "--format=%s").strip() == (
        "knotica(write_page): agentic-systems — Trailer page"
    )
    assert read_trailer_block(_commit_message(template_vault)) == RecordedCommit(
        AN_AGENT, TransactionOperation.WRITE_PAGE
    )
    assert _parsed_trailers(template_vault)[-1] == ("Knotica-Operation", "write-page")


# `REBASELINE` is a member whose subject name ("loop") is not derivable from its
# own name, so a wiring that derives the subject from the member name fails here.
@pytest.mark.parametrize(
    "member",
    [TEST_OPERATION, TransactionOperation.REBASELINE],
    ids=lambda member: member.trailer,
)
def test_a_member_leaves_the_subject_the_log_entry_and_the_commit_count_as_its_name_does(
    template_vault: Path, member: TransactionOperation
) -> None:
    before = git_commit_count(template_vault)
    _write_with_transaction(template_vault, member.subject_op)
    plain_subject = run_git(template_vault, "log", "-1", "--format=%s").strip()
    plain_entry = parse_log_entries((template_vault / "log.md").read_text(encoding="utf-8"))[0]
    run_git(template_vault, "reset", "--hard", "HEAD~1")

    _write_with_transaction(template_vault, member, principal=TEST_PRINCIPAL)

    assert git_commit_count(template_vault) == before + 1
    assert run_git(template_vault, "log", "-1", "--format=%s").strip() == plain_subject
    entry = parse_log_entries((template_vault / "log.md").read_text(encoding="utf-8"))[0]
    assert (entry.op, entry.topic, entry.title) == (
        plain_entry.op,
        plain_entry.topic,
        plain_entry.title,
    )


def test_a_member_without_a_principal_writes_no_block(template_vault: Path) -> None:
    _write_with_transaction(template_vault, TEST_OPERATION)

    assert read_trailer_block(_commit_message(template_vault)) is None


def test_a_principal_with_a_plain_name_is_refused_at_construction(template_vault: Path) -> None:
    before = git_head_sha(template_vault)

    with pytest.raises(ValueError, match="operation"):
        _write_with_transaction(template_vault, "write_page", principal=TEST_PRINCIPAL)

    assert git_head_sha(template_vault) == before


def test_a_no_op_transaction_still_makes_no_commit(template_vault: Path) -> None:
    _write_with_transaction(template_vault, TEST_OPERATION, principal=TEST_PRINCIPAL)
    before = git_commit_count(template_vault)

    _write_with_transaction(template_vault, TEST_OPERATION, principal=AN_AGENT)

    assert git_commit_count(template_vault) == before
