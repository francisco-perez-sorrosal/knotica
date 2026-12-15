"""Each topic row of the attention view answers its ``signals``, decided by the server.

A row's ``signals`` are the rule of ``core.attention_signals`` over the facts that row's own
fields hold, so the two are one read: a topic built into each kind's state answers that kind's
row, a reader that would answer differently on a second call cannot set the fields and the
signals apart, and the canary's alarm is the one its report gives, and nothing else.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bound import (
    ArenaStage,
    ArenaState,
    append_metrics_record,
    create_topic,
    gapfill,
    report_gap,
    seed_baseline,
    write_arena_state,
)
from support.source_candidate import gap_record
from support.trainset import populate_query_trainset
from test_canary_alarm_on_read import fired
from test_status_canary import build, put

from knotica.core import status_attention, status_canary
from knotica.core.attention_signals import Signal, SignalKind, render_signals, signals_of
from knotica.core.gap_classifier import gaps_path
from knotica.core.loop_heartbeat import write_heartbeat
from knotica.core.loop_state import empty_loop_state, loop_state_path
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.status import gather_wiki_status
from knotica.core.status_attention import AttentionReading, attention_row
from knotica.discovery.records import SourceCandidate
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CANARY_TOPIC = "memory-core"
HARNESS = "test-harness"
BASE_FIELDS = {
    "topic",
    "suggestions",
    "gaps",
    "compile_ready",
    "runner",
    "arena",
    "gate",
    "canary_alarm",
}
FIRED_REPORT = {"alarm": {"state": "fired", "message": "the canary fell", "fix": "look"}}


def _attention(vault: Path) -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, view="attention")


def _row(vault: Path, topic: str = TOPIC) -> dict[str, Any]:
    return next(row for row in _attention(vault)["topics"] if row["topic"] == topic)


def _signals_of_kind(row: dict[str, Any], kind: SignalKind) -> list[dict[str, object]]:
    return [signal for signal in row["signals"] if signal["kind"] == kind.value]


# --- each kind's state, built on a topic -------------------------------------------------------


def _suggestions(vault: Path, *, pending: int = 0, refused: int = 0) -> str:
    """``pending`` suggestions awaiting review and ``refused`` approved ones the gate refused."""
    records = []
    for index in range(pending + refused):
        gap = gap_record(gap_id=f"gap-{index}", qa_id=f"qa-{index}")
        source = SourceCandidate(
            url=f"https://example.org/source-{index}",
            title=f"Source {index}",
            snippet="A snippet.",
            source_provider="fake",
        )
        (record,) = gapfill.build_suggestion_records(
            gap, [source], proposer_version=1, clock=lambda: "2026-11-19T00:00:00Z"
        )
        if index >= pending:
            record = dataclasses.replace(
                record, status="approved", gate_outcome={"verdict": "refused"}
            )
        records.append(record)
    put(vault, gapfill.suggestions_path(TOPIC), "".join(r.to_json_line() + "\n" for r in records))
    return TOPIC


def _open_gap(vault: Path) -> str:
    report_gap(LocalFSStore(vault), vault, TOPIC, question="what does the wiki say of recall?")
    return TOPIC


def _answered_gaps(vault: Path) -> str:
    stamped = [
        dataclasses.replace(
            gap_record(gap_id=f"gap-{index}", qa_id=f"qa-{index}"),
            answered_in_vault_at="2026-11-19T00:00:00Z",
        )
        for index in range(2)
    ]
    put(vault, gaps_path(TOPIC), "".join(gap.to_json_line() + "\n" for gap in stamped))
    return TOPIC


def _aborted_race(vault: Path) -> str:
    state = ArenaState(topic=TOPIC, race_id="race-aborted", stage=ArenaStage.aborted)
    write_arena_state(LocalFSStore(vault), vault, state, title="seed an aborted race")
    return TOPIC


def _baseline_out_of_reach(vault: Path) -> str:
    """A newest reading of 0.2 under a baseline of 0.5 on the same instrument, with no band."""
    store = LocalFSStore(vault)
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-08-08T05:41:01Z",
        generation=1,
        harness_version=HARNESS,
        scalar=0.2,
        components=MetricsComponents(
            qa_accuracy=0.2, citation_validity=0.2, lint_violations=0.0, token_cost=1.0
        ),
        n_examples=21,
        corpus_ref="git:" + "b" * 40,
        artifact_ref=None,
    )
    append_metrics_record(store, vault, TOPIC, record, operation="loop", title="seed metrics")
    state = empty_loop_state(TOPIC).model_copy(
        update={"baseline_scalar": 0.5, "baseline_harness_version": HARNESS}
    )
    seed_baseline(store, vault, state, title="seed baseline")
    return TOPIC


def _compile_ready(vault: Path) -> str:
    populate_query_trainset(LocalFSStore(vault), vault, TOPIC)
    return TOPIC


def _live_runner(vault: Path) -> str:
    write_heartbeat(vault, TOPIC, interval_seconds=3600)
    return TOPIC


def _fired_canary(vault: Path) -> str:
    """A second topic holding a frozen canary with a band in use and a fired look."""
    create_topic(LocalFSStore(vault), vault, CANARY_TOPIC)
    world = build(vault)
    assert world.loop is not None
    put(vault, loop_state_path(CANARY_TOPIC), world.loop.model_dump_json())
    world.look(fired(1, 7, canary_manifest_sha=world.sha, standard_errors=-3.37))
    return CANARY_TOPIC


EACH_KIND: list[Any] = [
    pytest.param(lambda v: _suggestions(v, refused=2), SignalKind.REFUSED_REWORK, 2, id="refused"),
    pytest.param(
        lambda v: _suggestions(v, pending=3), SignalKind.PENDING_SUGGESTIONS, 3, id="pending"
    ),
    pytest.param(_open_gap, SignalKind.GAPS_AWAITING_DISCOVERY, 1, id="undiscovered"),
    pytest.param(_answered_gaps, SignalKind.GAPS_ANSWERED_IN_VAULT, 2, id="answered"),
    pytest.param(_aborted_race, SignalKind.ARENA_ABORTED, 1, id="arena"),
    pytest.param(_baseline_out_of_reach, SignalKind.BASELINE_UNREACHABLE, 1, id="baseline"),
    pytest.param(_fired_canary, SignalKind.CANARY_ALARM, 1, id="canary"),
    pytest.param(_compile_ready, SignalKind.COMPILE_READY, 1, id="compile-ready"),
    pytest.param(_live_runner, SignalKind.RUNNER_ACTIVE, 1, id="runner"),
]


@pytest.mark.parametrize(("make", "kind", "count"), EACH_KIND)
def test_a_topic_built_into_a_kinds_state_answers_that_kinds_one_row(
    make: Callable[[Path], str], kind: SignalKind, count: int, template_vault: Path
) -> None:
    topic = make(template_vault)

    row = _row(template_vault, topic)

    assert _signals_of_kind(row, kind) == render_signals([Signal(kind, count)])


def test_a_topic_in_no_kinds_state_answers_no_signal(template_vault: Path) -> None:
    assert _row(template_vault)["signals"] == []


def test_a_row_keeps_every_field_it_answered_and_gains_only_signals(template_vault: Path) -> None:
    _suggestions(template_vault, pending=1)

    assert set(_row(template_vault)) == BASE_FIELDS | {"signals"}


# --- one read: the fields and the signals come from the same values ------------------------------


def test_a_reader_that_answers_anew_on_each_call_cannot_set_the_signals_apart_from_the_fields(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = status_attention.suggestion_block
    calls: list[int] = []

    def counting(store: Any, topic: str) -> dict[str, Any]:
        calls.append(1)
        return {**real(store, topic), "pending": len(calls)}

    monkeypatch.setattr(status_attention, "suggestion_block", counting)

    row = _row(template_vault)

    assert calls == [1]
    assert _signals_of_kind(row, SignalKind.PENDING_SUGGESTIONS) == render_signals(
        [Signal(SignalKind.PENDING_SUGGESTIONS, row["suggestions"]["pending"])]
    )


def test_the_reading_holds_the_rules_rows_over_its_facts_and_answers_them_with_its_fields(
    template_vault: Path,
) -> None:
    _suggestions(template_vault, pending=2, refused=1)
    _live_runner(template_vault)

    reading = attention_row(
        LocalFSStore(template_vault), template_vault, TOPIC, loop_state=None, golden_in_force=None
    )

    assert isinstance(reading, AttentionReading)
    assert reading.signals == signals_of(reading.facts)
    assert reading.rendered["signals"] == render_signals(reading.signals)
    assert (reading.facts.pending, reading.facts.refused_awaiting_rework) == (
        reading.rendered["suggestions"]["pending"],
        reading.rendered["suggestions"]["refused_awaiting_rework"],
    )


# --- the canary's alarm: the one object its report gives ----------------------------------------


def test_the_alarm_and_its_row_come_from_the_one_canary_report_read_once_per_topic(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, CANARY_TOPIC)
    topics_read: list[str] = []

    def one_report(store: Any, topic: str, loop_state: Any) -> dict[str, object]:
        topics_read.append(topic)
        return FIRED_REPORT

    monkeypatch.setattr(status_canary, "canary_report", one_report)

    rows = _attention(template_vault)["topics"]

    assert sorted(topics_read) == sorted(row["topic"] for row in rows)
    assert [row["canary_alarm"] for row in rows] == [FIRED_REPORT["alarm"]] * len(rows)
    assert [_signals_of_kind(row, SignalKind.CANARY_ALARM) for row in rows] == [
        render_signals([Signal(SignalKind.CANARY_ALARM, 1)])
    ] * len(rows)


def test_a_fired_alarm_on_a_real_canary_gives_one_row_beside_the_alarm_it_carries(
    template_vault: Path,
) -> None:
    row = _row(template_vault, _fired_canary(template_vault))

    assert row["canary_alarm"]["state"] == "fired"
    assert _signals_of_kind(row, SignalKind.CANARY_ALARM) == render_signals(
        [Signal(SignalKind.CANARY_ALARM, 1)]
    )
