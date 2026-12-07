"""The principal recorded by the gap-fill writers: gap and suggestion records, and their reviews.

Each writer takes the principal as an argument and records it, with its own exact
operation, as the commit's trailer block, leaving the subject as it was. Over MCP
each handler resolves the call's declaration once, before any vault is opened: an
undeclared call records the owner, a declared one records itself for that call
only, and a malformed one is refused with no commit. The billed drain keeps its
two-phase confirm; only its confirmed phase commits.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.gap_classifier import gaps_path, write_gap_records
from knotica.core.gapfill import (
    apply_decision,
    apply_gap_decision,
    apply_gate_outcome,
    build_suggestion_records,
    file_retracted_gap,
    refresh_suggestions_for_gaps,
    report_gap,
    suggestions_path,
)
from knotica.core.records import GapEvidence, GapRecord, SuggestionRecord
from knotica.core.transaction import VaultTransaction
from knotica.discovery.records import SourceCandidate
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_OPERATION, TEST_PRINCIPAL
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
GAP_ID = "gap-one"
QUESTION = "What is the retrieval augmentation story?"
STAMP = "2026-07-19T00:00:00Z"
EXPECTED_GAP_COMMIT_TITLE = "1 knowledge gaps at gen-"


# --- seeding: records committed under the test principal -------------------------


def _gap_record(*, gap_id: str = GAP_ID, qa_id: str = "golden-one") -> GapRecord:
    return GapRecord(
        gap_id=gap_id,
        topic=TOPIC,
        qa_id=qa_id,
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-07-18T23:01:00Z",
        scalar_at_detection=0.9493,
        baseline_scalar=0.96,
        question=QUESTION,
        reference_pages=("speculative-decoding",),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=-0.5,
            qa_accuracy_delta=-0.5,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=4,
        ),
        manifest_ref="agentic-systems/.knotica/eval-runs/gen-5/manifest.json",
    )


def _candidate() -> SourceCandidate:
    return SourceCandidate(
        url="https://arxiv.org/abs/2302.01318",
        title="Accelerating LLM Inference with Speculative Decoding",
        snippet="We propose a novel decoding scheme...",
        source_provider="fake",
        doi=None,
        citation_count=412,
    )


class _FakeDiscoveryService:
    """A zero-network stand-in for the discovery service: one canned candidate."""

    def discover(self, query: object) -> list[SourceCandidate]:
        return [_candidate()]


def _seed(vault: Path, path: str, records: list[Any], title: str) -> None:
    body = "\n".join(record.to_json_line() for record in records) + "\n"
    with VaultTransaction(
        LocalFSStore(vault), vault, TEST_OPERATION, TOPIC, title, principal=TEST_PRINCIPAL
    ) as txn:
        txn.write(path, body)


def _seed_gap(vault: Path) -> None:
    _seed(vault, gaps_path(TOPIC), [_gap_record()], "seed gap")


def _seed_suggestion(vault: Path, *, status: str = "pending") -> SuggestionRecord:
    record = build_suggestion_records(
        _gap_record(), [_candidate()], proposer_version=1, clock=lambda: STAMP
    )[0]
    record = replace(record, status=status)
    _seed(vault, suggestions_path(TOPIC), [record], "seed suggestion")
    return record


# --- reading a commit back ---------------------------------------------------------


def _head_trailers(vault: Path) -> list[str]:
    """The HEAD commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)")
    return [line for line in out.splitlines() if line]


def _head_subject(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%s").strip()


def _block(kind: str, principal_id: str, surface: str, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {principal_id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {operation}",
    ]


def _subject(subject_op: str, title: str) -> str:
    return f"knotica({subject_op}): {TOPIC} — {title}"


# --- the writers, called directly --------------------------------------------------
# Each case seeds what it needs, calls its writer, and returns the commit subject the
# writer has always produced.


def _write_gap_records(vault: Path, **extra: Any) -> str:
    write_gap_records(LocalFSStore(vault), vault, TOPIC, [_gap_record()], **extra)
    return _subject("gap_record", f"{EXPECTED_GAP_COMMIT_TITLE}5")


def _report_gap(vault: Path, **extra: Any) -> str:
    report_gap(LocalFSStore(vault), vault, TOPIC, QUESTION, clock=lambda: STAMP, **extra)
    return _subject("gap_record", f"{EXPECTED_GAP_COMMIT_TITLE}0")


def _file_retracted_gap(vault: Path, **extra: Any) -> str:
    file_retracted_gap(
        LocalFSStore(vault),
        vault,
        TOPIC,
        "A claim the guillotine weakened",
        verdict="RETRACT",
        report_path="report.md",
        clock=lambda: STAMP,
        **extra,
    )
    return _subject("gap_record", f"{EXPECTED_GAP_COMMIT_TITLE}0")


def _refresh_suggestions(vault: Path, **extra: Any) -> str:
    _seed_gap(vault)
    refresh_suggestions_for_gaps(
        LocalFSStore(vault), vault, TOPIC, service=_FakeDiscoveryService(), **extra
    )
    return _subject("suggestion_propose", f"refresh suggestions for {TOPIC} (1 staged, 0 closed)")


def _decide_suggestion(vault: Path, **extra: Any) -> str:
    record = _seed_suggestion(vault)
    apply_decision(
        LocalFSStore(vault), vault, TOPIC, record.suggestion_id, decision="approve", **extra
    )
    return _subject("suggestion_review", f"approve suggestion {record.suggestion_id[:8]}")


def _stamp_gate_outcome(vault: Path, **extra: Any) -> str:
    _seed_gap(vault)
    record = _seed_suggestion(vault, status="approved")
    apply_gate_outcome(
        LocalFSStore(vault),
        vault,
        TOPIC,
        record.suggestion_id,
        verdict="merged",
        gate_outcome={"verdict": "merged"},
        **extra,
    )
    return _subject("suggestion_review", f"gate merged suggestion {record.suggestion_id[:8]}")


def _decide_gap(vault: Path, **extra: Any) -> str:
    _seed_gap(vault)
    apply_gap_decision(
        LocalFSStore(vault),
        vault,
        TOPIC,
        GAP_ID,
        decision="dismiss",
        reason="not worth sourcing",
        **extra,
    )
    return _subject("gap_review", f"dismiss gap {GAP_ID[:8]}")


DIRECT_WRITERS: dict[str, tuple[Callable[..., str], str]] = {
    "write_gap_records": (_write_gap_records, "gap-record"),
    "report_gap": (_report_gap, "gap-record"),
    "file_retracted_gap": (_file_retracted_gap, "gap-record"),
    "refresh_suggestions_for_gaps": (_refresh_suggestions, "suggestion-propose"),
    "apply_decision": (_decide_suggestion, "suggestion-review"),
    "apply_gate_outcome": (_stamp_gate_outcome, "gate-outcome"),
    "apply_gap_decision": (_decide_gap, "gap-review"),
}


@pytest.mark.parametrize("writer", sorted(DIRECT_WRITERS))
def test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject(
    writer: str, template_vault: Path
) -> None:
    act, operation = DIRECT_WRITERS[writer]

    expected_subject = act(template_vault, principal=TEST_PRINCIPAL)

    assert _head_trailers(template_vault) == _block("human", "test-owner", "cli", operation)
    assert _head_subject(template_vault) == expected_subject


def test_a_gap_writer_given_no_principal_is_refused_and_commits_nothing(
    template_vault: Path,
) -> None:
    before = git_commit_count(template_vault)

    with pytest.raises(TypeError, match="principal"):
        _write_gap_records(template_vault)

    assert git_commit_count(template_vault) == before


# --- the handlers, called over MCP -------------------------------------------------


@pytest.fixture
def hermetic_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the drain's search service, so a confirmed drain can never bill."""
    monkeypatch.setattr(
        "knotica.mcp_server.tools_gaps.build_default_discovery_service",
        lambda *args, **kwargs: _FakeDiscoveryService(),
    )


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


def _invoke(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Call a tool; the billed drain is called twice, the second time confirming its preview."""
    errored, body = _call(tool, arguments)
    if tool != "gapfill_discover" or errored:
        return errored, body
    return _call(tool, {**arguments, "confirm": body["confirm_nonce"]})


def _gap_report_arguments(vault: Path) -> dict[str, Any]:
    return {"topic": TOPIC, "question": QUESTION}


def _review_gap_arguments(vault: Path) -> dict[str, Any]:
    _seed_gap(vault)
    return {"topic": TOPIC, "gap_id": GAP_ID, "decision": "dismiss", "reason": "not worth it"}


def _suggestions_review_arguments(vault: Path) -> dict[str, Any]:
    record = _seed_suggestion(vault)
    return {
        "topic": TOPIC,
        "suggestion_id": record.suggestion_id,
        "action": "approve",
        "mode": "apply",
    }


def _discover_arguments(vault: Path) -> dict[str, Any]:
    _seed_gap(vault)
    return {"topic": TOPIC}


# Each tool: the arguments it is called with (seeding what it needs first), and the
# operation its commit is recorded under.
MCP_CALLS: dict[str, tuple[Callable[[Path], dict[str, Any]], str]] = {
    "gap_report": (_gap_report_arguments, "gap-record"),
    "review_gap": (_review_gap_arguments, "gap-review"),
    "suggestions_review": (_suggestions_review_arguments, "suggestion-review"),
    "gapfill_discover": (_discover_arguments, "suggestion-propose"),
}


@pytest.mark.parametrize("tool", sorted(MCP_CALLS))
def test_a_tool_called_without_a_declaration_records_the_owner_through_mcp(
    tool: str, vault_config: Path, template_vault: Path, hermetic_discovery: None
) -> None:
    arguments, operation = MCP_CALLS[tool][0](template_vault), MCP_CALLS[tool][1]

    errored, _ = _invoke(tool, arguments)

    assert not errored
    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", operation)


@pytest.mark.parametrize("tool", sorted(MCP_CALLS))
def test_a_declared_agent_is_recorded_on_its_own_call(
    tool: str, vault_config: Path, template_vault: Path, hermetic_discovery: None
) -> None:
    arguments, operation = MCP_CALLS[tool][0](template_vault), MCP_CALLS[tool][1]
    declaration = {"principal_kind": "agent", "principal_id": "worker-1"}

    errored, _ = _invoke(tool, {**arguments, **declaration})

    assert not errored
    assert _head_trailers(template_vault) == _block("agent", "worker-1", "mcp", operation)


def test_a_declared_agent_does_not_carry_over_to_the_next_undeclared_call(
    vault_config: Path, template_vault: Path
) -> None:
    declaration = {"principal_kind": "agent", "principal_id": "worker-1"}
    _invoke("gap_report", {"topic": TOPIC, "question": QUESTION, **declaration})

    _invoke("gap_report", {"topic": TOPIC, "question": "Another question entirely?"})

    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", "gap-record")


@pytest.mark.parametrize("tool", sorted(MCP_CALLS))
def test_an_invalid_declaration_is_refused_naming_the_value_with_no_commit(
    tool: str, vault_config: Path, template_vault: Path, hermetic_discovery: None
) -> None:
    arguments = MCP_CALLS[tool][0](template_vault)
    before = git_commit_count(template_vault)

    errored, body = _invoke(tool, {**arguments, "principal_kind": "robot"})

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before


def test_the_drain_preview_commits_nothing_and_still_offers_its_nonce(
    vault_config: Path, template_vault: Path, hermetic_discovery: None
) -> None:
    arguments = _discover_arguments(template_vault)
    before = git_commit_count(template_vault)

    _, preview = _call(
        "gapfill_discover", {**arguments, "principal_kind": "agent", "principal_id": "worker-1"}
    )

    assert git_commit_count(template_vault) == before
    assert preview["confirm_nonce"], "the two-phase confirm is unchanged"
