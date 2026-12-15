"""Acceptance: a topic's score, its band and its trend in the overview.

``score`` is the newest evaluation record's (highest ``generation``), an evaluation record
being one whose ``harness_version`` is no baseline probe's, whose ``n_examples`` is above
zero and whose scalar is finite; ``band`` is the object ``metrics_read`` answers. The
trend is ``unknown`` with the first reason that applies (``no_record``, ``one_record``,
``not_comparable``, ``no_band``), else ``rising``, ``falling`` or ``level`` against a
margin of the band's ``alarm`` multiple times its spread times the square root of two,
a difference exactly on the margin reading ``level``.
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import metrics_band, topic_row, topic_rows
from drivers.entry_points import TOPIC
from drivers.vault_states import (
    EXACT_SPREAD,
    GOLDEN,
    HARNESS,
    PROBE_HARNESSES,
    BandSpec,
    History,
    Record,
    add_topic,
    commit_all,
    margin,
    require_band_state,
    write_history,
)

M = margin()


def build(vault: Path, history: History, topic: str = TOPIC) -> None:
    write_history(vault, topic, history)
    commit_all(vault, f"history of {topic}")


# ---------------------------------------------------------------------------
# The score
# ---------------------------------------------------------------------------


def test_the_score_is_the_newest_evaluation_records_by_generation_with_its_four_fields(
    vault_config: Path, template_vault: Path
) -> None:
    newest = Record(7, 0.61, timestamp="2026-12-07T10:00:00Z")
    build(template_vault, History(records=[Record(3, 0.4), newest, Record(5, 0.9)]))

    assert topic_row("main", TOPIC)["score"] == {
        "scalar": 0.61,
        "generation": 7,
        "timestamp": "2026-12-07T10:00:00Z",
        "harness_version": HARNESS,
    }


@pytest.mark.parametrize(
    "newest",
    [
        *(
            pytest.param(Record(9, 0.0, harness), id=f"a-probe-{harness}")
            for harness in PROBE_HARNESSES
        ),
        pytest.param(Record(9, 0.8, n_examples=0), id="no-examples"),
        pytest.param(Record(9, math.nan), id="not-a-number"),
        pytest.param(Record(9, math.inf), id="an-infinity"),
    ],
)
def test_a_record_that_is_not_an_evaluation_is_skipped_for_the_score(
    newest: Record, vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, History(records=[Record(4, 0.55), newest]))

    assert topic_row("main", TOPIC)["score"]["generation"] == 4


def test_the_score_is_null_for_a_topic_with_no_evaluation_record(
    vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, History(records=[Record(2, 0.0, PROBE_HARNESSES[0])]))

    assert topic_row("main", TOPIC)["score"] is None


@pytest.mark.parametrize("state", ["in_use", "stale", "none"])
def test_the_band_equals_field_for_field_what_metrics_read_answers(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, History(records=[Record(1, 0.5)], band=BandSpec(state=state)))
    require_band_state(metrics_band("main", TOPIC), state)

    assert topic_row("main", TOPIC)["band"] == metrics_band("main", TOPIC)


def test_a_new_evaluation_shows_at_the_next_read_with_no_other_act(
    vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, History(records=[Record(1, 0.5)]))
    before = topic_row("main", TOPIC)["score"]["scalar"]
    build(template_vault, History(records=[Record(1, 0.5), Record(2, 0.75)]))

    assert (before, topic_row("main", TOPIC)["score"]["scalar"]) == (0.5, 0.75)


# ---------------------------------------------------------------------------
# The trend: each reason and each direction, at its edges
# ---------------------------------------------------------------------------

IN_USE = BandSpec(state="in_use")


def pair(earlier: float, newest: float, **history: Any) -> History:
    return History(records=[Record(1, earlier), Record(2, newest)], band=IN_USE, **history)


TRENDS = [
    pytest.param(History(band=IN_USE), "unknown", "no_record", id="no-record"),
    pytest.param(
        History(records=[Record(1, 0.5)], band=IN_USE), "unknown", "one_record", id="one-record"
    ),
    pytest.param(
        History(records=[Record(1, 0.5, "another-harness"), Record(2, 0.9)], band=IN_USE),
        "unknown",
        "not_comparable",
        id="two-harness-versions",
    ),
    pytest.param(
        pair(0.2, 0.9, manifests={1: "e" * 64}), "unknown", "not_comparable", id="two-golden-sets"
    ),
    pytest.param(
        pair(0.2, 0.9, without_manifest=(1,)), "unknown", "not_comparable", id="no-manifest"
    ),
    pytest.param(
        pair(0.2, 0.9, unreadable_manifest=(2,)),
        "unknown",
        "not_comparable",
        id="unreadable-manifest",
    ),
    pytest.param(
        pair(0.2, 0.9, manifests={2: None}),
        "unknown",
        "not_comparable",
        id="manifest-names-no-digest",
    ),
    pytest.param(
        History(records=[Record(1, 0.2), Record(2, 0.9)], band=BandSpec(state="none")),
        "unknown",
        "no_band",
        id="band-none",
    ),
    pytest.param(
        History(records=[Record(1, 0.2), Record(2, 0.9)], band=BandSpec(state="stale")),
        "unknown",
        "no_band",
        id="band-stale",
    ),
    pytest.param(
        History(
            records=[Record(1, 0.2, "older-harness"), Record(2, 0.9, "older-harness")],
            band=IN_USE,
        ),
        "unknown",
        "no_band",
        id="band-measured-under-another-harness",
    ),
    pytest.param(pair(M, 2 * M), "level", None, id="a-rise-exactly-on-the-margin-is-level"),
    pytest.param(pair(2 * M, M), "level", None, id="a-fall-exactly-on-the-margin-is-level"),
    pytest.param(
        pair(M, math.nextafter(2 * M, 1.0)), "rising", None, id="just-above-the-margin-rises"
    ),
    pytest.param(
        pair(math.nextafter(2 * M, 1.0), M), "falling", None, id="just-below-the-negative-falls"
    ),
    pytest.param(pair(0.5, 0.5), "level", None, id="no-change-is-level"),
]


@pytest.mark.parametrize(("history", "direction", "reason"), TRENDS)
def test_each_trend_arises_on_the_history_built_for_it(
    history: History, direction: str, reason: str | None, vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, history)

    trend = topic_row("main", TOPIC)["trend"]
    assert (trend.get("direction"), trend.get("reason")) == (direction, reason), trend


def test_a_trend_that_is_not_unknown_carries_no_reason(
    vault_config: Path, template_vault: Path
) -> None:
    build(template_vault, pair(0.2, 0.9))

    assert topic_row("main", TOPIC)["trend"] == {"direction": "rising"}


def test_the_margin_follows_the_bands_own_alarm_multiple(
    vault_config: Path, template_vault: Path
) -> None:
    wide = History(
        records=[Record(1, M), Record(2, 2 * M)],
        band=BandSpec(state="in_use", alarm=1.0),
    )
    build(template_vault, wide)

    assert topic_row("main", TOPIC)["trend"] == {"direction": "rising"}


def test_the_earlier_record_is_the_one_before_the_newest_by_generation_not_by_line(
    vault_config: Path, template_vault: Path
) -> None:
    lines = [Record(2, 0.2), Record(3, 0.9), Record(1, 0.95)]
    build(template_vault, History(records=lines, band=IN_USE))

    assert topic_row("main", TOPIC)["trend"] == {"direction": "rising"}


# ---------------------------------------------------------------------------
# Every generated history gives exactly the first outcome that applies
# ---------------------------------------------------------------------------


def expected_trend(history: History) -> dict[str, str]:
    """The specification's rule, applied by hand to a history built here."""
    records = sorted(
        (r for r in history.records if r.harness_version not in PROBE_HARNESSES),
        key=lambda r: r.generation,
    )
    if not records:
        return {"direction": "unknown", "reason": "no_record"}
    if len(records) == 1:
        return {"direction": "unknown", "reason": "one_record"}
    earlier, newest = records[-2], records[-1]
    digests = [_digest(history, r.generation) for r in (earlier, newest)]
    if (
        earlier.harness_version != newest.harness_version
        or None in digests
        or digests[0] != digests[1]
    ):
        return {"direction": "unknown", "reason": "not_comparable"}
    band = history.band
    if band.state != "in_use" or band.harness_version != newest.harness_version:
        return {"direction": "unknown", "reason": "no_band"}
    difference = newest.scalar - earlier.scalar
    line = margin(band.spread, band.alarm if band.alarm is not None else 3)
    return {
        "direction": "rising" if difference > line else "falling" if difference < -line else "level"
    }


def _digest(history: History, generation: int) -> str | None:
    if generation in history.without_manifest or generation in history.unreadable_manifest:
        return None
    return history.manifests.get(generation, GOLDEN)


def generated_histories(count: int, seed: int) -> list[History]:
    chooser = random.Random(seed)
    scalars = [M, 2 * M, 3 * M, 0.5, 0.5 + M / 2]
    histories = []
    for _ in range(count):
        size = chooser.choice([0, 1, 2, 3])
        records = [
            Record(g, chooser.choice(scalars), chooser.choice([HARNESS, HARNESS, "other-harness"]))
            for g in chooser.sample(range(1, 9), size)
        ]
        generations = [r.generation for r in records]
        histories.append(
            History(
                records=records,
                band=BandSpec(
                    state=chooser.choice(["in_use", "in_use", "stale", "none"]),
                    harness_version=chooser.choice([HARNESS, HARNESS, "other-harness"]),
                    spread=chooser.choice([EXACT_SPREAD, EXACT_SPREAD * 2]),
                ),
                manifests={
                    g: chooser.choice([GOLDEN, GOLDEN, "f" * 64, None]) for g in generations
                },
                without_manifest=tuple(g for g in generations if chooser.random() < 0.1),
            )
        )
    return histories


GENERATED = generated_histories(40, seed=20261214)


@pytest.fixture
def many_generated_topics(vault_config: Path, template_vault: Path) -> dict[str, History]:
    """Forty topics in one vault, each with a generated history and band."""
    topics = {f"generated-{index:02d}": history for index, history in enumerate(GENERATED)}
    for name, history in topics.items():
        add_topic(template_vault, name)
        write_history(template_vault, name, history)
    commit_all(template_vault, "forty generated histories")
    return topics


def test_every_generated_history_gives_exactly_the_first_trend_outcome_that_applies(
    many_generated_topics: dict[str, History],
) -> None:
    rows = topic_rows("main")
    answered = {name: rows[name]["trend"] for name in many_generated_topics}

    assert answered == {name: expected_trend(h) for name, h in many_generated_topics.items()}
