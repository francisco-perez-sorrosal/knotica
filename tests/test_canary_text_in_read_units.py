"""The two read units that look at a topic's history return nothing of its canary.

``improve action=diagnostics_read`` (why each golden question lost marks, read from the commit a
generation evaluated) and ``gaps_read`` (the open gaps waiting on a source) are called on a topic
whose frozen canary, its band, a look, a measurement and its two local files all exist, and which
has main evaluations recorded. Whatever either returns, serialised whole as a client receives it,
holds no word of a canary question, answer or quote, no canary question id and no path at or
under the canary's folder. The canary's words appear nowhere else in the vault, so a search of
the payload can only find them if the unit reached the canary. Every name here is invented.
"""

from pathlib import Path
from typing import Any

import pytest
from support.bound import VaultTransaction
from support.dispatch import build_full_server, build_verb_server, call_tool, payload_of
from support.diagnostic_history import (
    TOPIC,
    commit_all,
    commit_corpus,
    entry,
    manifest,
    record,
)
from test_canary_text_in_dataset_units import (
    CanaryText,
    put,
    write_canary_records,
    write_local_files,
)

from knotica.core.gap_classifier import gaps_path
from knotica.core.metrics import metrics_path
from knotica.core.records import GapEvidence, GapRecord, MetricsComponents, MetricsRecord
from knotica.store import LocalFSStore

GENERATIONS = (1, 2)
GAP_STATUSES = ("open", "resolved", "dismissed", "all")
GAP_IDS = {"open": "g-open", "resolved": "g-resolved", "dismissed": "g-dismissed"}


def _gap(gap_id: str, status: str) -> GapRecord:
    return GapRecord(
        gap_id=gap_id,
        topic=TOPIC,
        qa_id=f"golden-{gap_id}",
        fault_class="genuine_gap",
        status=status,
        classifier_version=1,
        detected_generation=2,
        detected_at="2026-12-10T07:30:00Z",
        scalar_at_detection=0.5,
        baseline_scalar=0.6,
        question=f"What does {gap_id} fail to answer?",
        reference_pages=("alpha",),
        reference_pages_exist=True,
        evidence=GapEvidence(
            quality_delta=-0.1,
            qa_accuracy_delta=-0.1,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=1,
        ),
        manifest_ref="",
        origin="measured",
    )


def _evaluation_line(generation: int, corpus_sha: str) -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp=f"2026-12-1{generation}T10:00:00Z",
        generation=generation,
        harness_version="harness-1",
        scalar=0.9,
        components=MetricsComponents(
            qa_accuracy=0.9, citation_validity=0.9, lint_violations=0, token_cost=1.0
        ),
        n_examples=2,
        corpus_ref=f"git:{corpus_sha}",
        artifact_ref=f".knotica/eval-runs/gen-{generation}/manifest.json",
    )


@pytest.fixture
def world(template_vault: Path, vault_config: Path) -> CanaryText:
    """The configured vault: a canary frozen and committed first, so every evaluated commit
    holds it, then two recorded generations, three gaps and the canary's two local files."""
    del vault_config
    canary = write_canary_records(template_vault, TOPIC)
    commit_all(template_vault, "freeze the canary")
    corpus = commit_corpus(template_vault, {"q1": ["alpha"], "q2": ["beta"]}, pages=["alpha"])
    losing = [entry("q1", ["alpha"]), entry("q2", ["x"], qa=0.5)]
    record(template_vault, 1, manifest(corpus, losing))
    record(template_vault, 2, manifest(corpus, losing[:1]))
    lines = "".join(_evaluation_line(g, corpus.sha).to_json_line() + "\n" for g in GENERATIONS)
    put(template_vault, metrics_path(TOPIC), lines)
    store = LocalFSStore(template_vault)
    gaps = "".join(_gap(gap_id, status).to_json_line() + "\n" for status, gap_id in GAP_IDS.items())
    with VaultTransaction(store, template_vault, "test_seed", TOPIC, "seed gaps") as txn:
        txn.write(gaps_path(TOPIC), gaps)
    write_local_files(template_vault, canary)
    return canary


def _improve(**arguments: Any) -> Any:
    server = build_full_server()
    return call_tool(server, "improve", {"action": "diagnostics_read", "topic": TOPIC, **arguments})


def _gaps(**arguments: Any) -> Any:
    return call_tool(build_verb_server(), "gaps_read", {"topic": TOPIC, **arguments})


def _on_the_wire(result: Any) -> list[object]:
    """Everything a client receives of one call: the structured payload and each text block."""
    assert result.isError is False, result
    return [payload_of(result), [getattr(block, "text", None) for block in result.content or []]]


# --- diagnostics_read ------------------------------------------------------------------------


def test_the_window_of_generations_names_each_one_and_holds_nothing_of_the_canary(
    world: CanaryText,
) -> None:
    result = _improve()

    window = payload_of(result)
    assert {row["generation"] for row in window["generations"]} == set(GENERATIONS)
    assert world.found_in(_on_the_wire(result)) == []


@pytest.mark.parametrize("generation", GENERATIONS)
def test_one_generation_read_in_detail_lists_its_golden_questions_and_none_of_the_canary(
    world: CanaryText, generation: int
) -> None:
    result = _improve(generation=generation)

    detail = payload_of(result)
    assert "q1" in str(detail), "the detail did not list the golden questions it was read for"
    assert world.found_in(_on_the_wire(result)) == []


def test_a_window_of_one_generation_holds_nothing_of_the_canary(world: CanaryText) -> None:
    assert world.found_in(_on_the_wire(_improve(limit=1))) == []


# --- gaps_read -------------------------------------------------------------------------------


@pytest.mark.parametrize("status", GAP_STATUSES)
def test_the_gaps_read_returns_the_queue_it_holds_and_none_of_the_canary_for_each_status(
    world: CanaryText, status: str
) -> None:
    result = _gaps(status=status)

    body = payload_of(result)
    expected = len(GAP_IDS) if status == "all" else 1
    assert body["total_count"] == expected
    assert world.found_in(_on_the_wire(result)) == []


def test_a_small_page_of_gaps_holds_nothing_of_the_canary_in_its_cursor_either(
    world: CanaryText,
) -> None:
    result = _gaps(status="all", limit=1)

    assert payload_of(result)["next_cursor"] != ""
    assert world.found_in(_on_the_wire(result)) == []
