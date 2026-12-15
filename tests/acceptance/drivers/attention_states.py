"""Put a topic into the state each signal of what needs attention reads.

Each builder writes the records the attention view (``wiki_status`` with ``view``
``attention``) already reads at the base, in the vault's layout, and commits them: the
gap-fill queue (a pending suggestion, or an approved one whose gate refused it), the gap
records (open, or open and answered in the vault), the arena's last stage, a gate whose
baseline the newest reading cannot reach, a compile-ready training set, and a live
runner's heartbeat. The canary's fired alarm is built by step 1.4's own acts in
``drivers.canary_world``. Nothing here calls a model.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from drivers.vault_states import HARNESS, BandSpec, Record, commit_all, write_band, write_records
from support.vault import run_git


def _gap(topic: str, index: int, *, answered: bool = False) -> str:
    from knotica.core.records import GapEvidence, GapRecord

    record = GapRecord(
        gap_id=f"gap-{topic}-{index}",
        topic=topic,
        qa_id=f"golden-{index}",
        fault_class="genuine_gap",
        status="open",
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-11-18T23:01:00Z",
        scalar_at_detection=0.9,
        baseline_scalar=0.96,
        question=f"What does the wiki say about case {index}?",
        reference_pages=("a-page",),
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
        manifest_ref=f"{topic}/.knotica/eval-runs/gen-5/manifest.json",
    )
    if answered:
        record = dataclasses.replace(record, answered_in_vault_at="2026-11-19T00:00:00Z")
    return record.to_json_line()


def open_gaps(vault: Path, topic: str, count: int, *, answered: int = 0) -> None:
    """``count`` open gaps, of which the first ``answered`` the vault already answers."""
    from knotica.core.gap_classifier import gaps_path

    lines = [_gap(topic, index, answered=index < answered) for index in range(count)]
    path = vault / gaps_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    commit_all(vault, f"record {count} gaps")


def suggestions(
    vault: Path, topic: str, *, pending: int = 0, refused: int = 0, old: int = 0
) -> None:
    """Gap-fill suggestions: ``pending`` waiting for review, ``refused`` approved and refused
    at the gate, ``old`` long since rejected (a queue that once ran)."""
    from knotica.core.gapfill import build_suggestion_records, suggestions_path
    from knotica.core.records import GapRecord
    from knotica.discovery.records import SourceCandidate

    records = []
    for index in range(pending + refused + old):
        gap = GapRecord.from_json_line(_gap(topic, 100 + index))
        source = SourceCandidate(
            url=f"https://example.org/source-{index}",
            title=f"Source {index}",
            snippet="A snippet.",
            source_provider="fake",
        )
        (record,) = build_suggestion_records(
            gap, [source], proposer_version=1, clock=lambda: "2026-11-19T00:00:00Z"
        )
        if index >= pending + refused:
            record = dataclasses.replace(record, status="rejected")
        elif index >= pending:
            record = dataclasses.replace(
                record, status="approved", gate_outcome={"verdict": "refused"}
            )
        records.append(record)
    path = vault / suggestions_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(r.to_json_line() + "\n" for r in records), encoding="utf-8")
    commit_all(vault, "record suggestions")


def arena_stage(vault: Path, topic: str, stage: str) -> None:
    from knotica.core.arena import arena_state_path

    path = vault / arena_state_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "topic": topic, "stage": stage}), "utf-8")
    commit_all(vault, f"arena {stage}")


def baseline_out_of_reach(vault: Path, topic: str) -> None:
    """A baseline of 0.5 on the instrument of a newest reading of 0.2, with no band."""
    write_band(vault, topic, BandSpec(state="none"))
    write_records(vault, topic, [Record(1, 0.2, HARNESS)])
    commit_all(vault, "a baseline the newest reading cannot reach")


def compile_ready(vault: Path, topic: str) -> None:
    from knotica.store import LocalFSStore
    from support.trainset import populate_query_trainset

    populate_query_trainset(LocalFSStore(vault), vault, topic)


def runner_alive(vault: Path, topic: str) -> None:
    """This process's heartbeat as the topic's runner, written now (a file git ignores)."""
    from knotica.core.loop_heartbeat import write_heartbeat

    write_heartbeat(vault, topic, interval_seconds=3600)


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


#: Each kind, the urgency and lane the specification gives it, in the specification's order.
SIGNAL_TABLE = [
    ("refused_rework", "blocked", "fill"),
    ("pending_suggestions", "waiting", "fill"),
    ("gaps_awaiting_discovery", "waiting", "fill"),
    ("gaps_answered_in_vault", "waiting", "fill"),
    ("arena_aborted", "blocked", "improve"),
    ("baseline_unreachable", "blocked", "improve"),
    ("canary_alarm", "waiting", "improve"),
    ("compile_ready", "waiting", "improve"),
    ("runner_active", "running", "improve"),
]
ORDER = [kind for kind, _, _ in SIGNAL_TABLE]
URGENCY = {kind: urgency for kind, urgency, _ in SIGNAL_TABLE}
LANE = {kind: lane for kind, _, lane in SIGNAL_TABLE}


def require_signal_kinds(vault_name: str, topic: str, kinds: list[str]) -> None:
    """A fixture's own check: by the specification's rule over the attention view's fields
    (an existing surface), ``topic`` holds exactly ``kinds``, in that order."""
    from drivers.control_center import wiki_status
    from drivers.entry_points import _data

    result = wiki_status("attention", vault=vault_name)
    assert not result.is_error, result.payload
    rows = {row["topic"]: row for row in _data(result.payload)["topics"]}
    found = [signal["kind"] for signal in expected_signals(rows[topic])]
    assert found == kinds, f"the fixture's {topic} holds {found}, not {kinds}"


def expected_signals(row: dict) -> list[dict]:
    """The signals the specification's rule gives one row of the attention view.

    This is the rule as the specification states it, written once here so a scenario can
    hold every surface to it on any fixture.
    """
    suggestions_block = row.get("suggestions") or {}
    gaps = row.get("gaps") or {}
    found: list[tuple[str, int]] = []
    if suggestions_block.get("refused_awaiting_rework", 0) > 0:
        found.append(("refused_rework", suggestions_block["refused_awaiting_rework"]))
    if suggestions_block.get("pending", 0) > 0:
        found.append(("pending_suggestions", suggestions_block["pending"]))
    if gaps.get("open_total", 0) > 0 and suggestions_block.get("total", 0) == 0:
        found.append(("gaps_awaiting_discovery", gaps["open_total"]))
    if gaps.get("answered_in_vault", 0) > 0:
        found.append(("gaps_answered_in_vault", gaps["answered_in_vault"]))
    if (row.get("arena") or {}).get("stage") == "aborted":
        found.append(("arena_aborted", 1))
    if (row.get("gate") or {}).get("baseline_unreachable") is not None:
        found.append(("baseline_unreachable", 1))
    if row.get("canary_alarm") is not None:
        found.append(("canary_alarm", 1))
    if row.get("compile_ready"):
        found.append(("compile_ready", 1))
    if (row.get("runner") or {}).get("alive"):
        found.append(("runner_active", 1))
    return [
        {"kind": kind, "urgency": URGENCY[kind], "lane": LANE[kind], "count": count}
        for kind, count in found
    ]
