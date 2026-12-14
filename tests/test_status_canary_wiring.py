"""What the status summary, the attention view and ``metrics_read`` carry of the canary.

The first half pins, key for key and value for value, what each returns today for a topic with
no canary and for a vault with none anywhere, so that wiring the report in adds the keys the
specification lists and changes nothing else. The second half drives the same three surfaces
over a vault whose canary is frozen, with a band in use and looks on record: each carries the
report the one builder made, as built. Every question, answer and id here is invented.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from support.bound import create_topic
from test_canary_alarm_on_read import QUESTION, fired, quiet
from test_canary_in_force import QUESTIONS
from test_canary_measurement_record import DIGEST, FIRST, OTHER_DIGEST, SECOND, measurement
from test_status_canary import CountingStore, World, build, put

from knotica.cli.common import Console
from knotica.cli.status import render_nudge
from knotica.core.canary_words import nudge_clause
from knotica.core.config import ResolvedVault
from knotica.core.loop_state import loop_state_path
from knotica.core.status import gather_wiki_status
from knotica.core.status_canary import attention_alarm, canary_report, metrics_canary
from knotica.mcp_server.tools_status import _metrics_payload
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CANARY_TOPIC = "memory-core"

# --- what each surface returns today for a topic with no canary -----------------------------

TODAYS_SUMMARY_ROW = json.loads(
    """
{
 "band": {
  "state": "none"
 },
 "compile_ready": false,
 "compiled": null,
 "curated": 0,
 "gaps": {
  "answered_in_vault": 0,
  "measured": 0,
  "open_total": 0,
  "reported": 0,
  "retracted": 0
 },
 "golden_n": 0,
 "lanes": {
  "answer": [
   {
    "id": "ask",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "cite",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "react",
    "reason": null,
    "state": "pending"
   }
  ],
  "fill": [
   {
    "id": "gap",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "discover",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "approve",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "ingest",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "gate",
    "reason": null,
    "state": "pending"
   }
  ],
  "improve": [
   {
    "id": "instrument",
    "reason": null,
    "state": "unknown"
   },
   {
    "id": "observe",
    "reason": null,
    "state": "unknown"
   },
   {
    "id": "gate",
    "reason": null,
    "state": "unknown"
   },
   {
    "id": "heal",
    "reason": null,
    "state": "unknown"
   },
   {
    "id": "promote",
    "reason": null,
    "state": "unknown"
   },
   {
    "id": "prove",
    "reason": null,
    "state": "unknown"
   }
  ],
  "learn": [
   {
    "id": "source",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "fetch_parse",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "pages",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "curate",
    "reason": null,
    "state": "pending"
   }
  ],
  "tend": [
   {
    "id": "doctor",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "lint",
    "reason": null,
    "state": "complete"
   },
   {
    "id": "okf",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "migrate",
    "reason": null,
    "state": "pending"
   },
   {
    "id": "drift",
    "reason": null,
    "state": "complete"
   }
  ]
 },
 "last_eval": null,
 "lint_violations": 0,
 "notes": {
  "drifted": 0,
  "total": 0
 },
 "pages": 3,
 "suggestions": {
  "approved_awaiting_ingest": 0,
  "deferred": 0,
  "ingested": 0,
  "newest_proposed_at": null,
  "pending": 0,
  "refused_awaiting_rework": 0,
  "rejected": 0,
  "total": 0
 },
 "to_compile_ready": 30,
 "topic": "agentic-systems",
 "trainset_n": 0
}
"""
)

TODAYS_ATTENTION_ROW = json.loads(
    """
{
 "arena": {
  "stage": null
 },
 "compile_ready": false,
 "gaps": {
  "answered_in_vault": 0,
  "open_total": 0
 },
 "gate": {
  "baseline_unreachable": null
 },
 "runner": {
  "alive": false,
  "beat_at": null,
  "interval_seconds": null,
  "pid": null
 },
 "suggestions": {
  "approved_awaiting_ingest": 0,
  "deferred": 0,
  "ingested": 0,
  "newest_proposed_at": null,
  "pending": 0,
  "refused_awaiting_rework": 0,
  "rejected": 0,
  "total": 0
 },
 "topic": "agentic-systems"
}
"""
)

TODAYS_METRICS = json.loads(
    """
{
 "band": {
  "state": "none"
 },
 "has_more": false,
 "next_before_generation": null,
 "records": [],
 "skipped_malformed": 0,
 "topic": "agentic-systems"
}
"""
)

TODAYS_SUMMARY_KEYS = [
    "available_vaults",
    "compile",
    "compile_ready_threshold",
    "default_vault",
    "eval_min_golden",
    "gate",
    "human_touch",
    "last_lint",
    "llm",
    "loop",
    "schema_version",
    "topics",
    "totals",
    "unpushed",
    "vault",
    "vault_name",
    "vault_path",
]
TODAYS_SUMMARY_TOTALS = {
    "curated": 0,
    "lint_violations": 0,
    "lint_violations_vault_level": 0,
    "notes": {"drifted": 0, "total": 0},
    "pages": 3,
    "topics": 1,
}
TODAYS_ATTENTION_KEYS = [
    "drift",
    "human_touch",
    "last_lint",
    "schema_version",
    "topics",
    "totals",
    "vault_name",
]
TODAYS_ATTENTION_TOTALS = {
    "compile_ready": 0,
    "pending": 0,
    "refused_awaiting_rework": 0,
    "runners_alive": 0,
    "topics": 1,
}


def _wire(payload: object) -> Any:
    """The payload as a client receives it: through JSON, which makes a tuple a list."""
    return json.loads(json.dumps(payload))


def _without(payload: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in _wire(payload).items() if key not in keys}


def _summary(vault: Path, topic: str = "") -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, topic=topic)


def _attention(vault: Path) -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, view="attention")


def _metrics(vault: Path, topic: str = TOPIC) -> dict[str, Any]:
    return _metrics_payload(LocalFSStore(vault), topic, limit=100, before_generation=None)


# --- a topic with no canary: today's payloads, whatever keys the canary adds -----------------


def test_the_summary_row_of_a_topic_with_no_canary_is_todays_but_for_the_canary_key(
    template_vault: Path,
) -> None:
    row = _summary(template_vault, TOPIC)["topics"][0]

    assert _without(row, "canary") == TODAYS_SUMMARY_ROW


def test_the_summary_of_a_vault_with_no_canary_anywhere_is_todays_but_for_the_rows_canary_key(
    template_vault: Path,
) -> None:
    payload = _summary(template_vault)

    assert sorted(set(payload)) == TODAYS_SUMMARY_KEYS
    assert _wire(payload["totals"]) == TODAYS_SUMMARY_TOTALS
    assert [_without(row, "canary") for row in payload["topics"]] == [TODAYS_SUMMARY_ROW]


def test_the_attention_row_of_a_topic_with_no_canary_is_todays_but_for_the_alarm_key(
    template_vault: Path,
) -> None:
    row = _attention(template_vault)["topics"][0]

    assert _without(row, "canary_alarm") == TODAYS_ATTENTION_ROW


def test_the_attention_view_of_a_vault_with_no_canary_anywhere_changes_nothing_else(
    template_vault: Path,
) -> None:
    payload = _attention(template_vault)

    assert sorted(payload) == TODAYS_ATTENTION_KEYS
    assert _wire(payload["totals"]) == TODAYS_ATTENTION_TOTALS


def test_metrics_read_of_a_topic_with_no_canary_is_todays_but_for_the_canary_key(
    template_vault: Path,
) -> None:
    assert _without(_metrics(template_vault), "canary") == TODAYS_METRICS


# --- and the keys it does gain, with the values the specification lists ----------------------


def test_a_topic_with_no_canary_reads_state_none_in_the_summary_whole_or_scoped(
    template_vault: Path,
) -> None:
    whole = _summary(template_vault)["topics"][0]["canary"]
    scoped = _summary(template_vault, TOPIC)["topics"][0]["canary"]

    assert whole == scoped == {"state": "none"}


def test_the_attention_row_of_a_topic_with_no_canary_carries_a_null_alarm(
    template_vault: Path,
) -> None:
    assert _attention(template_vault)["topics"][0]["canary_alarm"] is None


def test_metrics_read_of_a_topic_with_no_canary_reads_state_none(template_vault: Path) -> None:
    assert _metrics(template_vault)["canary"] == {"state": "none"}


# --- a topic with a frozen canary, a band in use and looks on record ---------------------------


def _armed(vault: Path, *, band: bool = True) -> World:
    """A topic holding a frozen canary and the main side's state, written where each surface
    reads it, beside the template's own topic."""
    create_topic(LocalFSStore(vault), vault, CANARY_TOPIC)
    world = build(vault, band=band)
    assert world.loop is not None
    put(vault, loop_state_path(CANARY_TOPIC), world.loop.model_dump_json())
    return world


def _store(world: World) -> LocalFSStore:
    return LocalFSStore(world.root)


def _row(payload: dict[str, Any], topic: str = CANARY_TOPIC) -> dict[str, Any]:
    return next(row for row in payload["topics"] if row["topic"] == topic)


def test_a_frozen_canary_reaches_the_summary_row_as_the_one_builder_made_it(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))

    built = canary_report(_store(world), CANARY_TOPIC, world.loop, measurements=True)
    row = _row(_summary(template_vault, CANARY_TOPIC))

    assert row["canary"] == _wire(built)
    assert row["canary"]["state"] == "frozen"
    assert row["canary"]["alarm"]["state"] == "quiet"


def test_recorded_measurements_come_with_a_one_topic_summary_and_not_a_whole_vault_one(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    record = measurement(topic=CANARY_TOPIC, canary_manifest_sha=world.sha)
    put(template_vault, record.record_path, record.to_json())

    scoped = _row(_summary(template_vault, CANARY_TOPIC))["canary"]
    whole = _row(_summary(template_vault))["canary"]

    assert [m["measurement_id"] for m in scoped["recorded_measurements"]] == [record.measurement_id]
    assert "recorded_measurements" not in whole


def test_metrics_read_lists_every_reading_oldest_first_with_the_conservative_loss_only(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    for number, generation in ((3, 7), (1, 5), (2, 6)):
        world.look(quiet(number, generation, canary_manifest_sha=world.sha))

    canary = _metrics(template_vault, CANARY_TOPIC)["canary"]

    assert canary == _wire(metrics_canary(_store(world), CANARY_TOPIC, world.loop))
    ids = [reading["reading_id"] for reading in canary["readings"]]
    assert ids == sorted(ids) and len(ids) == 3
    assert all("detectable_loss_upper" in reading for reading in canary["readings"])
    assert '"detectable_loss"' not in json.dumps(canary)


def test_a_fired_alarm_reaches_the_attention_row_with_its_message_and_its_fix(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    world.look(fired(1, 7, canary_manifest_sha=world.sha, standard_errors=-3.37))

    alarm = _row(_attention(template_vault))["canary_alarm"]

    report = canary_report(_store(world), CANARY_TOPIC, world.loop)
    assert alarm == _wire(attention_alarm(report))
    assert alarm["state"] == "fired" and alarm["message"] and alarm["fix"]


def test_a_quiet_alarm_reaches_the_attention_row_as_nothing(template_vault: Path) -> None:
    world = _armed(template_vault)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))

    assert _row(_attention(template_vault))["canary_alarm"] is None


def test_an_unarmed_alarm_reaches_the_attention_row_as_nothing(template_vault: Path) -> None:
    _armed(template_vault, band=False)

    assert _row(_attention(template_vault))["canary_alarm"] is None


def test_an_unloadable_canary_reads_unloadable_with_its_first_reason_in_the_summary_and_metrics(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    canary_file = template_vault / CANARY_TOPIC / ".knotica" / "canary" / "canary.jsonl"
    canary_file.write_text(canary_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    summary = _row(_summary(template_vault, CANARY_TOPIC))["canary"]
    metrics = _metrics(template_vault, CANARY_TOPIC)["canary"]

    assert (summary["state"], summary["reason"]) == ("unloadable", "seal")
    assert (metrics["state"], metrics["reason"]) == ("unloadable", "seal")
    assert _row(_attention(template_vault))["canary_alarm"] is None
    assert world.sha


def test_the_nudge_counts_a_fired_alarm_read_through_the_real_attention_view(
    template_vault: Path,
) -> None:
    world = _armed(template_vault)
    world.look(fired(1, 7, canary_manifest_sha=world.sha))
    out = io.StringIO()
    console = Console(quiet=False, verbose=False, use_color=False, out=out, err=io.StringIO())

    render_nudge(console, _attention(template_vault), ResolvedVault("main", template_vault))

    assert nudge_clause(rose=0, held=1) in out.getvalue()


def test_no_text_of_the_canary_reaches_any_surface(template_vault: Path) -> None:
    world = _armed(template_vault)
    world.look(fired(1, 7, canary_manifest_sha=world.sha))
    record = measurement(topic=CANARY_TOPIC, canary_manifest_sha=world.sha)
    put(template_vault, record.record_path, record.to_json())
    payloads = (
        _summary(template_vault, CANARY_TOPIC),
        _attention(template_vault),
        _metrics(template_vault, CANARY_TOPIC),
    )
    planted = [
        text
        for q in QUESTIONS
        for text in (q.id, q.question, q.reference_answer, q.citation_key, q.support)
    ] + [FIRST, SECOND, DIGEST, OTHER_DIGEST, QUESTION]
    assert _row(payloads[1])["canary_alarm"] is not None  # the scan reads a surface that reports

    leaked = [text for text in planted for payload in payloads if text in json.dumps(payload)]

    assert leaked == []


#: The attention view's reads of the store for the template's own topic alone, which the canary's
#: folder adds one ``exists`` to; a topic with a canary adds its files, state, readings and
#: measurements and the main side's records, and one read for each look on record.
READS_OF_A_VAULT_WITH_NO_CANARY = 15
#: The same view over that topic and a second whose canary has a band in use and three looks.
READS_WITH_THREE_LOOKS = 48


def _attention_reads(vault: Path) -> int:
    store = CountingStore(vault)
    gather_wiki_status(store, vault, view="attention")
    return len(store.reads)


def test_a_vault_with_no_canary_costs_the_attention_view_one_read_a_topic_more(
    template_vault: Path,
) -> None:
    assert _attention_reads(template_vault) == READS_OF_A_VAULT_WITH_NO_CANARY


def test_the_attention_views_reads_grow_with_the_looks_on_record(template_vault: Path) -> None:
    world = _armed(template_vault)
    counts = [_attention_reads(template_vault)]
    for number, generation in ((1, 5), (2, 6), (3, 7)):
        world.look(quiet(number, generation, canary_manifest_sha=world.sha))
        counts.append(_attention_reads(template_vault))

    # The first look adds the readings folder's listing and its own read, each after it one.
    assert [after - before for before, after in zip(counts, counts[1:], strict=False)] == [2, 1, 1]
    assert counts[-1] == READS_WITH_THREE_LOOKS
