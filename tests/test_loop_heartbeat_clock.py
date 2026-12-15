"""A runner heartbeat is read for liveness whatever clock its time was written in.

The heartbeat is a file a runner (or a hand, or an older build) leaves under the
vault's runtime directory. Its ``beat_at`` is compared with the reader's UTC clock,
so a time that carries no UTC offset cannot be compared. The reader answers it as it
answers a malformed heartbeat -- no live runner -- on every surface that reads it,
rather than raising and failing the status view of the whole vault.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from knotica.core.loop_heartbeat import (
    HEARTBEAT_STALE_FACTOR,
    read_runner_liveness,
    write_heartbeat,
)
from knotica.core.status import gather_wiki_status
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
INTERVAL_SECONDS = 2.0
NAIVE_BEAT = "2026-12-14T10:00:00"
NOW = datetime(2026, 12, 14, 10, 0, 5, tzinfo=UTC)
PLUS_TWO_HOURS = timezone(timedelta(hours=2))


def _write_raw_heartbeat(vault: Path, beat_at: str) -> None:
    """A heartbeat file as a runner writes it, with the time given verbatim."""
    path = vault / ".knotica" / "locks" / f"loop-runner-{TOPIC}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": 4242,
        "topic": TOPIC,
        "interval_seconds": INTERVAL_SECONDS,
        "beat_at": beat_at,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_a_beat_with_no_utc_offset_reads_as_no_live_runner(template_vault: Path) -> None:
    _write_raw_heartbeat(template_vault, NAIVE_BEAT)

    reading = read_runner_liveness(template_vault, TOPIC, now=NOW)

    assert reading == {"alive": False, "pid": None, "beat_at": None, "interval_seconds": None}


def test_a_beat_with_no_utc_offset_reads_dead_against_the_real_clock(template_vault: Path) -> None:
    _write_raw_heartbeat(template_vault, datetime.now().replace(tzinfo=None).isoformat())

    assert read_runner_liveness(template_vault, TOPIC)["alive"] is False


def test_a_beat_with_a_utc_offset_inside_the_window_still_reads_alive(
    template_vault: Path,
) -> None:
    beat = NOW - timedelta(seconds=INTERVAL_SECONDS)
    _write_raw_heartbeat(template_vault, beat.isoformat())

    reading = read_runner_liveness(template_vault, TOPIC, now=NOW)

    assert reading["alive"] is True
    assert reading["pid"] == 4242
    assert reading["beat_at"] == beat.isoformat()


def test_a_beat_in_another_offset_is_compared_on_the_same_instant(template_vault: Path) -> None:
    beat = (NOW - timedelta(seconds=INTERVAL_SECONDS)).astimezone(PLUS_TWO_HOURS)
    _write_raw_heartbeat(template_vault, beat.isoformat())

    assert read_runner_liveness(template_vault, TOPIC, now=NOW)["alive"] is True


def test_a_beat_older_than_the_stale_window_still_reads_dead(template_vault: Path) -> None:
    stale = NOW - timedelta(seconds=INTERVAL_SECONDS * HEARTBEAT_STALE_FACTOR + 1)
    _write_raw_heartbeat(template_vault, stale.isoformat())

    reading = read_runner_liveness(template_vault, TOPIC, now=NOW)

    assert reading["alive"] is False
    assert reading["pid"] == 4242


def test_a_heartbeat_the_runner_wrote_reads_alive(template_vault: Path) -> None:
    write_heartbeat(template_vault, TOPIC, interval_seconds=INTERVAL_SECONDS)

    assert read_runner_liveness(template_vault, TOPIC)["alive"] is True


def test_the_attention_view_answers_with_the_runner_dead_for_a_beat_with_no_offset(
    template_vault: Path,
) -> None:
    _write_raw_heartbeat(template_vault, NAIVE_BEAT)

    body = gather_wiki_status(LocalFSStore(template_vault), template_vault, view="attention")

    rows = {row["topic"]: row for row in body["topics"]}
    assert rows[TOPIC]["runner"]["alive"] is False


def test_the_summary_view_answers_with_the_runner_dead_for_a_beat_with_no_offset(
    template_vault: Path,
) -> None:
    _write_raw_heartbeat(template_vault, NAIVE_BEAT)

    body = gather_wiki_status(
        LocalFSStore(template_vault), template_vault, topic=TOPIC, view="summary"
    )

    assert body["loop"]["runner"]["alive"] is False
