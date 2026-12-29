"""The closed operation types, the trailer block renderer and the total reader."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

from knotica.core import operation_classes
from knotica.core.operation_classes import (
    OPERATION_BY_TRAILER,
    CommitOperation,
    InitOperation,
    MergeOperation,
    RecordedCommit,
    TransactionOperation,
    read_trailer_block,
    render_trailer_block,
)
from knotica.core.principal import Principal

HUMAN_DECISIONS = frozenset(
    {
        "store-source",
        "write-page",
        "create-topic",
        "curate-example",
        "golden-freeze",
        "golden-review",
        "rebaseline",
        "baseline-policy",
        "band-adopt",
        "canary-freeze",
        "arena-promote",
        "compile-promote",
        "loop-promote",
        "guillotine-verdict",
        "note-capture",
        "note-reanchor",
        "note-detach",
        "note-archive",
        "gap-review",
        "suggestion-review",
        "autonomy",
        "unattended-revert",
        "goals-approve",
        "hot-write",
        "vault-charter-approve",
        "floors-switch",
    }
)
RECORDS = frozenset(
    {
        "loop-state",
        "quarantine-record",
        "gate-outcome",
        "merge-attribute",
        "arena-state",
        "compile-state",
        "eval-record",
        "noise-record",
        "canary-record",
        "canary-noise-record",
        "metrics-record",
        "baseline-probe",
        "gap-record",
        "suggestion-propose",
        "seed-train",
        "gate-merge",
        "observe-merge",
        "source-refresh",
        "migrate",
        "repair",
        "vault-init",
        "goal-verdict",
        "progress-append",
        "catalog-build",
        "floors-verdict",
    }
)
ALL_OPERATIONS: tuple[CommitOperation, ...] = (
    *TransactionOperation,
    *MergeOperation,
    *InitOperation,
)

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "reference.md"
PRINCIPAL = Principal("agent", "worker-7", "mcp")
OTHER_PRINCIPAL = Principal("human", "owner", "cli")
OPERATION = TransactionOperation.WRITE_PAGE


def _block(*, kind="agent", id="worker-7", surface="mcp", operation="write-page") -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {operation}",
    ]


def _id(operation: CommitOperation) -> str:
    return f"{type(operation).__name__}.{operation.name}"


# --- the closed set -----------------------------------------------------------


def test_the_closed_set_equals_the_frozen_set_of_fifty_one_values():
    assert set(OPERATION_BY_TRAILER) == HUMAN_DECISIONS | RECORDS
    assert len(OPERATION_BY_TRAILER) == 51


def test_the_goals_and_session_operations_carry_their_tables():
    assert [
        (member.trailer, member.subject_op, member.cls)
        for member in (
            TransactionOperation.GOALS_APPROVE,
            TransactionOperation.HOT_WRITE,
            TransactionOperation.GOAL_VERDICT,
            TransactionOperation.PROGRESS_APPEND,
        )
    ] == [
        ("goals-approve", "goals_approve", "decision"),
        ("hot-write", "hot_write", "decision"),
        ("goal-verdict", "goal_verdict", "record"),
        ("progress-append", "progress_append", "record"),
    ]


def test_the_vault_charter_approval_and_the_catalog_build_carry_their_tables():
    assert [
        (member.trailer, member.subject_op, member.cls)
        for member in (
            TransactionOperation.VAULT_CHARTER_APPROVE,
            TransactionOperation.CATALOG_BUILD,
        )
    ] == [
        ("vault-charter-approve", "vault_charter_approve", "decision"),
        ("catalog-build", "catalog_build", "record"),
    ]


def test_a_floors_verdict_is_a_record_and_their_switch_a_persons_decision():
    assert [
        (member.trailer, member.subject_op, member.cls)
        for member in (TransactionOperation.FLOORS_VERDICT, TransactionOperation.FLOORS_SWITCH)
    ] == [
        ("floors-verdict", "floors_verdict", "record"),
        ("floors-switch", "floors_switch", "decision"),
    ]


def test_the_autonomy_and_unattended_revert_operations_carry_their_tables():
    assert (
        TransactionOperation.AUTONOMY.trailer,
        TransactionOperation.AUTONOMY.subject_op,
        TransactionOperation.AUTONOMY.cls,
    ) == ("autonomy", "autonomy", "decision")
    assert (
        TransactionOperation.UNATTENDED_REVERT.trailer,
        TransactionOperation.UNATTENDED_REVERT.subject_op,
        TransactionOperation.UNATTENDED_REVERT.cls,
    ) == ("unattended-revert", "unattended_revert", "decision")


def test_the_reference_lists_exactly_the_closed_set_of_trailer_values():
    text = REFERENCE.read_text(encoding="utf-8")
    start = text.index("- **Decisions**:")
    listed = re.findall(r"`([a-z][a-z-]*)`", text[start : text.index("A commit without", start)])

    assert sorted(listed) == sorted(OPERATION_BY_TRAILER)


def test_every_member_is_registered_under_its_own_trailer():
    assert len(OPERATION_BY_TRAILER) == len(ALL_OPERATIONS)
    for operation in ALL_OPERATIONS:
        assert OPERATION_BY_TRAILER[operation.trailer] is operation


@pytest.mark.parametrize("operation", ALL_OPERATIONS, ids=_id)
def test_each_operation_is_classified_as_the_spec_says(operation):
    expected = "decision" if operation.trailer in HUMAN_DECISIONS else "record"
    assert operation.cls == expected, (
        f"operation {operation.trailer!r} is classed {operation.cls!r}, expected {expected!r}"
    )


def test_a_trailer_value_shared_by_two_members_fails_at_import():
    with pytest.raises(AssertionError, match="write-page"):
        operation_classes._index_by_trailer((TransactionOperation.WRITE_PAGE,) * 2)


def test_the_merge_operations_are_exactly_the_five_named_ones():
    assert {member.trailer: member.cls for member in MergeOperation} == {
        "compile-promote": "decision",
        "loop-promote": "decision",
        "gate-merge": "record",
        "observe-merge": "record",
        "source-refresh": "record",
    }


def test_the_init_operation_is_the_one_vault_init_record():
    assert [(member.trailer, member.cls) for member in InitOperation] == [("vault-init", "record")]


def test_every_overloaded_subject_name_splits_into_the_exact_members():
    by_subject: dict[str, set[str]] = {}
    for member in TransactionOperation:
        by_subject.setdefault(member.subject_op, set()).add(member.trailer)
    assert by_subject["loop"] == {
        "rebaseline",
        "baseline-policy",
        "band-adopt",
        "loop-state",
        "quarantine-record",
        "merge-attribute",
    }
    assert by_subject["arena"] == {"arena-promote", "arena-state"}
    assert by_subject["curate_example"] == {"curate-example", "golden-freeze"}


@pytest.mark.parametrize(
    ("member", "subject_op"),
    [
        (TransactionOperation.STORE_SOURCE, "store_source"),
        (TransactionOperation.WRITE_PAGE, "write_page"),
        (TransactionOperation.CREATE_TOPIC, "create_topic"),
        (TransactionOperation.GOLDEN_REVIEW, "golden_review"),
        (TransactionOperation.CANARY_FREEZE, "canary_freeze"),
        (TransactionOperation.CANARY_RECORD, "canary_record"),
        (TransactionOperation.CANARY_NOISE_RECORD, "canary_noise_record"),
        (TransactionOperation.GUILLOTINE_VERDICT, "guillotine"),
        (TransactionOperation.NOTE_CAPTURE, "note_capture"),
        (TransactionOperation.NOTE_REANCHOR, "note_reanchor"),
        (TransactionOperation.NOTE_DETACH, "note_detach"),
        (TransactionOperation.NOTE_ARCHIVE, "note_archive"),
        (TransactionOperation.GAP_REVIEW, "gap_review"),
        (TransactionOperation.SUGGESTION_REVIEW, "suggestion_review"),
        (TransactionOperation.GAP_RECORD, "gap_record"),
        (TransactionOperation.SUGGESTION_PROPOSE, "suggestion_propose"),
        (TransactionOperation.SEED_TRAIN, "seed_train"),
        (TransactionOperation.COMPILE_STATE, "compile"),
        (TransactionOperation.EVAL_RECORD, "eval"),
        (TransactionOperation.MIGRATE, "migrate"),
        (TransactionOperation.REPAIR, "repair"),
    ],
)
def test_the_subject_name_is_the_string_the_writer_passes_today(member, subject_op):
    assert member.subject_op == subject_op


def test_every_subject_name_fits_the_commit_subject_grammar():
    from knotica.core.records import format_commit_subject

    for member in TransactionOperation:
        format_commit_subject(member.subject_op, "topic", "title")


# --- render, then read --------------------------------------------------------


def test_the_block_is_four_key_value_lines_in_the_fixed_order():
    assert render_trailer_block(PRINCIPAL, OPERATION).split("\n") == _block()


@pytest.mark.parametrize("operation", ALL_OPERATIONS, ids=_id)
def test_a_rendered_block_reads_back_to_the_same_principal_and_operation(operation):
    recorded = read_trailer_block(render_trailer_block(PRINCIPAL, operation))
    assert recorded == RecordedCommit(PRINCIPAL, operation)


@pytest.mark.parametrize(
    "principal", [PRINCIPAL, OTHER_PRINCIPAL, Principal("gate", "g.1", "loop")]
)
def test_a_rendered_block_reads_back_for_every_kind_of_principal(principal):
    assert read_trailer_block(render_trailer_block(principal, OPERATION)) == RecordedCommit(
        principal, OPERATION
    )


def test_a_block_below_a_subject_and_body_still_reads():
    message = "knotica(write_page): t — x\n\nsome body\n\n" + render_trailer_block(
        PRINCIPAL, OPERATION
    )
    assert read_trailer_block(message) == RecordedCommit(PRINCIPAL, OPERATION)


def test_a_trailing_newline_after_the_block_is_tolerated():
    assert read_trailer_block(render_trailer_block(PRINCIPAL, OPERATION) + "\n") == RecordedCommit(
        PRINCIPAL, OPERATION
    )


# --- the reader is total ------------------------------------------------------


@pytest.mark.parametrize("text", ["", "\n", "no trailers here", "Knotica-Operation", ":"])
def test_text_without_a_block_reads_as_none(text):
    assert read_trailer_block(text) is None


@pytest.mark.parametrize("missing", range(4))
def test_a_block_missing_any_one_key_reads_as_none(missing):
    lines = _block()
    del lines[missing]
    assert read_trailer_block("\n".join(lines)) is None


@pytest.mark.parametrize("duplicated", range(4))
def test_a_block_repeating_any_key_reads_as_none(duplicated):
    lines = _block()
    lines.insert(duplicated, lines[duplicated])
    assert read_trailer_block("\n".join(lines)) is None


def test_the_same_key_repeated_with_a_different_value_reads_as_none():
    lines = [*_block(), "Knotica-Principal-Kind: human"]
    assert read_trailer_block("\n".join(lines)) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "robot"},
        {"kind": ""},
        {"id": ""},
        {"id": "a b"},
        {"id": "x" * 65},
        {"surface": "telepathy"},
        {"surface": ""},
        {"operation": "not-an-operation"},
        {"operation": ""},
        {"operation": "Write-Page"},
    ],
)
def test_a_value_that_does_not_parse_reads_as_none(bad):
    assert read_trailer_block("\n".join(_block(**bad))) is None


def test_an_operation_outside_the_closed_set_reads_as_none():
    assert read_trailer_block("\n".join(_block(operation="delete-everything"))) is None


def test_a_reordered_block_still_reads_because_the_order_is_a_writing_rule():
    lines = _block()
    assert read_trailer_block("\n".join(reversed(lines))) == RecordedCommit(
        PRINCIPAL, TransactionOperation.WRITE_PAGE
    )


def test_a_value_with_a_carriage_return_does_not_parse():
    lines = _block(id="owner\r")
    assert read_trailer_block("\n".join(lines)) is None


def test_a_block_with_crlf_line_endings_reads_as_none():
    assert read_trailer_block("\r\n".join(_block())) is None


def test_an_injected_second_block_makes_the_whole_message_read_as_none():
    forged = _block(kind="human", id="owner", surface="cli", operation="write-page")
    assert read_trailer_block("\n".join([*_block(), *forged])) is None


def test_a_key_in_the_body_text_counts_as_a_duplicate():
    message = "\n".join(["Knotica-Principal-Kind: human", "", *_block()])
    assert read_trailer_block(message) is None


def test_a_key_with_different_casing_is_not_the_key():
    lines = _block()
    lines[0] = lines[0].replace("Knotica-Principal-Kind", "knotica-principal-kind")
    assert read_trailer_block("\n".join(lines)) is None


def test_values_with_extra_whitespace_around_them_are_trimmed_not_refused():
    lines = _block()
    lines[1] = "Knotica-Principal-Id:    worker-7   "
    assert read_trailer_block("\n".join(lines)) == RecordedCommit(
        PRINCIPAL, TransactionOperation.WRITE_PAGE
    )


# --- the module's import surface ----------------------------------------------


def test_the_module_imports_only_the_standard_library_and_the_principal_module():
    source = Path(operation_classes.__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(
                node.module if node.module.startswith("knotica") else node.module.split(".")[0]
            )
    third_party_or_project = {
        name
        for name in imported
        if name.split(".")[0] not in sys.stdlib_module_names and name != "knotica.core.principal"
    }
    assert third_party_or_project == set()
