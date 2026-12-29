"""The overview's value and its one renderer.

The answer's shape is the specification's, coded here as key sets, never read back from the
module. Everything is pure: no vault, no file, no clock. The evaluation-record filter is also
checked over seeded random records, so the property holds beyond the hand-picked cases.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import math
import random
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from knotica.core import overview
from knotica.core.attention_signals import Signal, SignalKind
from knotica.core.catalog.state import Connected, Connection, Stale, Standalone, StandaloneReason
from knotica.core.config import VaultProblem
from knotica.core.goals.project import Counted, NoneApproved
from knotica.core.goals.record import Absent, Unreadable
from knotica.core.last_activity import ActivityUnavailable, Times
from knotica.core.metrics import (
    BASELINE_PROBE_HARNESS_VERSION,
    LEGACY_BASELINE_PROBE_HARNESS_VERSIONS,
)
from knotica.core.overview import (
    FlightUnavailable,
    Managed,
    Overview,
    Score,
    TopicHole,
    TopicRead,
    VaultHole,
    VaultRead,
    WorkInFlight,
    evaluations_newest_first,
    is_evaluation,
    render_overview,
    score_of,
)
from knotica.core.records.metrics import MetricsComponents, MetricsRecord
from knotica.core.topic_trend import Known, Direction, TrendReason, Unknown

HARNESS = "harness-1"
PROBE_HARNESSES = (BASELINE_PROBE_HARNESS_VERSION, *sorted(LEGACY_BASELINE_PROBE_HARNESS_VERSIONS))
SEED = 20261215
BAND_NONE: dict[str, object] = {"state": "none"}
BAND_IN_USE: dict[str, object] = {
    "state": "in_use",
    "spread": 0.0029,
    "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
}

VAULT_KEYS = {"name", "default", "managed", "status", "last_activity", "attention", "topics"}
HOLE_KEYS = {"name", "default", "managed", "status", "reason"}
TOPIC_KEYS = {
    "name",
    "status",
    "score",
    "band",
    "trend",
    "last_activity",
    "signals",
    "autonomy",
    "goals",
    "work_in_flight",
    "floors",
}
FLOORS_KEYS = {"switch", "verdicts", "state"}
TOPIC_HOLE_KEYS = {"name", "status", "reason"}
ACTIVITY_KEYS = {"status", "human", "agent", "gate", "policy", "unattributed"}
SCORE_KEYS = {"scalar", "generation", "timestamp", "harness_version"}
SIGNAL_KEYS = {"kind", "urgency", "lane", "count"}
ATTENTION_KEYS = {"blocked", "waiting", "running"}
GOALS_KEYS = {"state", "passing", "total", "reason"}
FLIGHT_KEYS = {"open_claims", "awaiting_gate", "awaiting_rework"}


def _record(
    generation: int = 1,
    scalar: float = 0.5,
    harness: str = HARNESS,
    n_examples: int = 20,
) -> MetricsRecord:
    return MetricsRecord(
        topic="notes",
        timestamp=f"2026-12-{generation % 28 + 1:02d}T10:00:00Z",
        generation=generation,
        harness_version=harness,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=0.5, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=n_examples,
        corpus_ref="git:abc1234",
        artifact_ref=None,
    )


def _signal(kind: SignalKind, count: int = 1) -> Signal:
    return Signal(kind, count)


def _times(**newest: datetime) -> Times:
    return Times.of(newest)


def _topic(name: str = "notes", **overrides: Any) -> TopicRead:
    fields: dict[str, Any] = {
        "name": name,
        "score": score_of(_record(3, 0.75)),
        "band": BAND_NONE,
        "trend": Unknown(TrendReason.NO_BAND),
        "last_activity": _times(agent=datetime(2026, 12, 14, 17, 40, 5, tzinfo=UTC)),
        "signals": (),
        "autonomy": "off",
        "goals": Counted(1, 3),
        "work_in_flight": WorkInFlight(0, 0, 0),
        "floors": {"switch": "off", "verdicts": {"state": "counted"}},
    }
    return TopicRead(**{**fields, **overrides})


def _vault(name: str = "main", topics: tuple[Any, ...] = (), **overrides: Any) -> VaultRead:
    fields: dict[str, Any] = {
        "name": name,
        "default": False,
        "connection": Connected(),
        "last_activity": _times(human=datetime(2026, 12, 13, 18, 2, 11, tzinfo=UTC)),
        "topics": topics,
    }
    return VaultRead(**{**fields, **overrides})


def _hole(name: str = "gone", problem: VaultProblem = VaultProblem.MISSING) -> VaultHole:
    return VaultHole(name=name, default=False, managed=Managed.STANDALONE, reason=problem)


def _rendered(*vaults: Any) -> dict[str, Any]:
    return render_overview(Overview(vaults=tuple(vaults)))  # type: ignore[return-value]


def _keys_in(node: object, *, skip: frozenset[str] = frozenset({"band"})) -> Iterator[str]:
    """Every key of a rendered answer, depth first, not descending into the band object."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            if key not in skip:
                yield from _keys_in(value, skip=skip)
    elif isinstance(node, list):
        for item in node:
            yield from _keys_in(item, skip=skip)


# --- the answer holds only the specification's keys -----------------------------------


def test_the_answer_has_one_top_level_field_and_totals_nothing() -> None:
    assert set(_rendered(_vault())) == {"vaults"}


def test_an_overview_of_no_vault_renders_an_empty_list() -> None:
    assert _rendered() == {"vaults": []}


def test_a_read_vault_holds_exactly_its_fields() -> None:
    assert set(_rendered(_vault())["vaults"][0]) == VAULT_KEYS


@pytest.mark.parametrize("problem", list(VaultProblem), ids=lambda problem: problem.value)
def test_a_vault_that_could_not_be_read_holds_exactly_its_fields_and_its_reason(
    problem: VaultProblem,
) -> None:
    entry = _rendered(_hole(problem=problem))["vaults"][0]

    assert (set(entry), entry["status"], entry["reason"]) == (HOLE_KEYS, "unavailable", problem)
    assert type(entry["reason"]) is str


def test_a_read_topic_holds_exactly_its_fields() -> None:
    row = _rendered(_vault(topics=(_topic(),)))["vaults"][0]["topics"][0]

    assert (set(row), row["status"]) == (TOPIC_KEYS, "read")


@pytest.mark.parametrize(
    ("goals", "rendered"),
    [
        (Absent(), {"state": "absent"}),
        (NoneApproved(), {"state": "none_approved"}),
        (Counted(0, 6), {"state": "counted", "passing": 0, "total": 6}),
        (Unreadable("malformed", "x"), {"state": "unreadable", "reason": "malformed"}),
        (Unreadable("read_failed", "x"), {"state": "unreadable", "reason": "read_failed"}),
    ],
)
def test_a_read_topic_renders_its_goals_as_the_pass_rate_shape_and_never_the_detail(
    goals: Any, rendered: dict[str, Any]
) -> None:
    row = _rendered(_vault(topics=(_topic(goals=goals),)))["vaults"][0]["topics"][0]

    assert row["goals"] == rendered


@pytest.mark.parametrize(
    ("work_in_flight", "rendered"),
    [
        (WorkInFlight(0, 0, 0), {"open_claims": 0, "awaiting_gate": 0, "awaiting_rework": 0}),
        (WorkInFlight(2, 1, 3), {"open_claims": 2, "awaiting_gate": 1, "awaiting_rework": 3}),
        (FlightUnavailable(), None),
    ],
)
def test_a_read_topic_renders_its_work_in_flight_as_three_integers_or_null_when_unread(
    work_in_flight: Any, rendered: dict[str, Any] | None
) -> None:
    row = _rendered(_vault(topics=(_topic(work_in_flight=work_in_flight),)))["vaults"][0]["topics"][
        0
    ]

    assert row["work_in_flight"] == rendered


def test_a_read_topics_work_in_flight_comes_after_its_goals() -> None:
    row = _rendered(_vault(topics=(_topic(),)))["vaults"][0]["topics"][0]

    assert list(row)[-2:] == ["goals", "work_in_flight"]


@pytest.mark.parametrize("autonomy", ["on", "off"])
def test_a_read_topic_renders_its_autonomy_as_given(autonomy: str) -> None:
    row = _rendered(_vault(topics=(_topic(autonomy=autonomy),)))["vaults"][0]["topics"][0]

    assert row["autonomy"] == autonomy


def test_a_topic_that_could_not_be_read_holds_only_its_name_status_and_reason() -> None:
    row = _rendered(_vault(topics=(TopicHole("locked"),)))["vaults"][0]["topics"][0]

    assert row == {"name": "locked", "status": "unavailable", "reason": "unreadable"}


def test_a_walk_over_a_full_answer_finds_no_key_outside_the_specification() -> None:
    topic = _topic(
        trend=Known(Direction.RISING),
        signals=(_signal(SignalKind.COMPILE_READY), _signal(SignalKind.PENDING_SUGGESTIONS, 4)),
        band=BAND_IN_USE,
    )
    answer = _rendered(
        _vault("main", topics=(topic, TopicHole("locked"))),
        _hole("gone"),
        _vault("empty", last_activity=ActivityUnavailable()),
    )

    allowed = (
        {"vaults", "reason", "direction", "band"}
        | VAULT_KEYS
        | HOLE_KEYS
        | TOPIC_KEYS
        | TOPIC_HOLE_KEYS
        | ACTIVITY_KEYS
        | SCORE_KEYS
        | SIGNAL_KEYS
        | ATTENTION_KEYS
        | GOALS_KEYS
        | FLIGHT_KEYS
        | FLOORS_KEYS
    )
    assert set(_keys_in(answer)) <= allowed


def test_the_answer_holds_no_path_and_no_error_text(tmp_path: Path) -> None:
    answer = _rendered(_vault("main", topics=(_topic(), TopicHole("locked"))), _hole("gone"))

    text = json.dumps(answer)
    assert str(tmp_path) not in text and str(Path.home()) not in text
    assert "Errno" not in text and "Traceback" not in text


def test_the_rendered_answer_is_plain_values_a_json_encoder_takes() -> None:
    answer = _rendered(_vault(topics=(_topic(trend=Known(Direction.LEVEL)),)), _hole())

    assert json.loads(json.dumps(answer)) == answer


# --- the entries ----------------------------------------------------------------------


def test_a_topic_hole_cannot_carry_a_score() -> None:
    assert {field.name for field in dataclasses.fields(TopicHole)} == {"name", "reason"}
    assert "score" not in {field.name for field in dataclasses.fields(TopicHole)}


def test_a_vault_hole_carries_no_topics_activity_or_attention() -> None:
    names = {field.name for field in dataclasses.fields(VaultHole)}

    assert names == {"name", "default", "managed", "reason"}


def test_the_entries_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        _topic().name = "other"  # type: ignore[misc]


def test_a_vault_stores_no_attention_field() -> None:
    assert "attention" not in {field.name for field in dataclasses.fields(VaultRead)}


def test_a_vaults_attention_counts_the_rows_of_its_topics_by_urgency() -> None:
    topics = (
        _topic(
            "a", signals=(_signal(SignalKind.REFUSED_REWORK, 3), _signal(SignalKind.COMPILE_READY))
        ),
        _topic(
            "b",
            signals=(_signal(SignalKind.PENDING_SUGGESTIONS, 9), _signal(SignalKind.RUNNER_ACTIVE)),
        ),
        TopicHole("locked"),
    )

    attention = _vault(topics=topics).attention

    assert (attention.blocked, attention.waiting, attention.running) == (1, 2, 1)


def test_a_vaults_attention_counts_the_two_unattended_kinds_by_their_urgency() -> None:
    topics = (
        _topic("a", signals=(_signal(SignalKind.INSTRUMENT_CHANGED, 2),)),
        _topic("b", signals=(_signal(SignalKind.UNATTENDED_COMMITS, 5),)),
    )

    attention = _vault(topics=topics).attention

    assert (attention.blocked, attention.waiting, attention.running) == (1, 1, 0)


def test_a_vault_with_no_topic_needs_no_attention() -> None:
    attention = _vault().attention

    assert (attention.blocked, attention.waiting, attention.running) == (0, 0, 0)


def test_the_rendered_attention_is_computed_from_the_topics_signals() -> None:
    topic = _topic(signals=(_signal(SignalKind.ARENA_ABORTED), _signal(SignalKind.COMPILE_READY)))

    rendered = _rendered(_vault(topics=(topic,)))["vaults"][0]["attention"]

    assert rendered == {"blocked": 1, "waiting": 1, "running": 0}


def test_two_vaults_never_share_attention() -> None:
    busy = _vault("busy", topics=(_topic(signals=(_signal(SignalKind.COMPILE_READY),)),))
    quiet = _vault("quiet", topics=(_topic(),))

    answer = _rendered(busy, quiet)["vaults"]

    assert [entry["attention"]["waiting"] for entry in answer] == [1, 0]


# --- managed --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("connection", "word"),
    [
        (Connected(), "connected"),
        (Stale(), "stale"),
        (Standalone(StandaloneReason.NO_CHARTER), "standalone"),
    ],
    ids=["connected", "stale", "standalone"],
)
def test_a_vault_renders_the_word_its_connection_gives(connection: Connection, word: str) -> None:
    answer = _rendered(_vault(connection=connection), _hole())["vaults"]

    assert [entry["managed"] for entry in answer] == [word, "standalone"]


def test_the_managed_words_are_a_vaults_three_and_the_catalogs_own() -> None:
    assert list(Managed) == [
        Managed.STANDALONE,
        Managed.CONNECTED,
        Managed.STALE,
        Managed.CATALOG,
    ]


# --- the score ------------------------------------------------------------------------


def test_a_score_is_built_from_an_evaluation_record_and_holds_its_four_fields() -> None:
    record = _record(7, 0.61)

    assert score_of(record) == Score(
        scalar=0.61, generation=7, timestamp=record.timestamp, harness_version=HARNESS
    )


def test_a_score_renders_its_four_fields() -> None:
    rendered = _rendered(_vault(topics=(_topic(score=score_of(_record(7, 0.61))),)))
    row = rendered["vaults"][0]["topics"][0]

    assert row["score"] == {
        "scalar": 0.61,
        "generation": 7,
        "timestamp": _record(7).timestamp,
        "harness_version": HARNESS,
    }


def test_a_topic_with_no_evaluation_record_renders_a_null_score() -> None:
    row = _rendered(_vault(topics=(_topic(score=None),)))["vaults"][0]["topics"][0]

    assert row["score"] is None


@pytest.mark.parametrize("harness", PROBE_HARNESSES)
def test_a_baseline_probes_record_is_not_an_evaluation(harness: str) -> None:
    assert not is_evaluation(_record(harness=harness, scalar=0.0))


def test_a_record_with_no_examples_is_not_an_evaluation() -> None:
    assert not is_evaluation(_record(n_examples=0))


@pytest.mark.parametrize("scalar", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_a_record_whose_scalar_is_not_finite_is_not_an_evaluation(scalar: float) -> None:
    assert not is_evaluation(_record(scalar=scalar))


def test_a_record_with_a_scalar_of_zero_and_examples_is_an_evaluation() -> None:
    assert is_evaluation(_record(scalar=0.0))


def test_a_score_is_refused_for_a_record_that_is_not_an_evaluation() -> None:
    with pytest.raises(ValueError, match="evaluation"):
        score_of(_record(harness=BASELINE_PROBE_HARNESS_VERSION, scalar=0.0))


def test_the_evaluation_filter_holds_over_seeded_random_records() -> None:
    rng = random.Random(SEED)
    harnesses = [HARNESS, "harness-2", *PROBE_HARNESSES]
    scalars = [0.0, 0.31, 0.97, 1.0, math.nan, math.inf]
    for _ in range(200):
        record = _record(
            generation=rng.randrange(40),
            scalar=rng.choice(scalars),
            harness=rng.choice(harnesses),
            n_examples=rng.choice([0, 1, 20]),
        )
        expected = (
            record.harness_version not in PROBE_HARNESSES
            and record.n_examples > 0
            and math.isfinite(record.scalar)
        )

        assert is_evaluation(record) is expected
        if expected:
            assert score_of(record).scalar == record.scalar


def test_the_newest_record_is_the_one_of_highest_generation_whatever_order_they_come_in() -> None:
    records = [_record(4), _record(9), _record(2), _record(6)]

    assert [r.generation for r in evaluations_newest_first(records)] == [9, 6, 4, 2]


def test_records_that_are_not_evaluations_are_left_out_of_the_newest_first_list() -> None:
    records = [
        _record(3),
        _record(9, harness=BASELINE_PROBE_HARNESS_VERSION, scalar=0.0),
        _record(8, n_examples=0),
        _record(7, scalar=math.nan),
    ]

    assert [r.generation for r in evaluations_newest_first(records)] == [3]


def test_the_newest_first_list_is_empty_for_no_record() -> None:
    assert evaluations_newest_first([]) == []


# --- the trend ------------------------------------------------------------------------


@pytest.mark.parametrize("direction", [Direction.RISING, Direction.FALLING, Direction.LEVEL])
def test_a_known_trend_renders_no_reason(direction: Any) -> None:
    topic = _topic(trend=Known(direction))

    row = _rendered(_vault(topics=(topic,)))["vaults"][0]["topics"][0]

    assert row["trend"] == {"direction": direction.value}


@pytest.mark.parametrize("reason", list(TrendReason), ids=lambda reason: reason.value)
def test_an_unknown_trend_renders_its_one_reason(reason: TrendReason) -> None:
    row = _rendered(_vault(topics=(_topic(trend=Unknown(reason)),)))["vaults"][0]["topics"][0]

    assert row["trend"] == {"direction": "unknown", "reason": reason.value}


# --- band, signals and activity -------------------------------------------------------


def test_the_band_is_the_rendered_mapping_it_was_given() -> None:
    row = _rendered(_vault(topics=(_topic(band=BAND_IN_USE),)))["vaults"][0]["topics"][0]

    assert row["band"] == BAND_IN_USE


def test_a_topics_signals_render_in_the_order_given_with_their_urgency_and_lane() -> None:
    signals = (_signal(SignalKind.PENDING_SUGGESTIONS, 51), _signal(SignalKind.RUNNER_ACTIVE))

    row = _rendered(_vault(topics=(_topic(signals=signals),)))["vaults"][0]["topics"][0]

    assert row["signals"] == [
        {"kind": "pending_suggestions", "urgency": "waiting", "lane": "fill", "count": 51},
        {"kind": "runner_active", "urgency": "running", "lane": "improve", "count": 1},
    ]


def test_activity_that_was_read_renders_each_kinds_time_or_null() -> None:
    moment = datetime(2026, 3, 8, 1, 2, 3, tzinfo=UTC)
    entry = _rendered(_vault(last_activity=_times(gate=moment)))["vaults"][0]

    assert entry["last_activity"] == {
        "status": "read",
        "human": None,
        "agent": None,
        "gate": "2026-03-08T01:02:03Z",
        "policy": None,
        "unattributed": None,
    }


def test_activity_that_could_not_be_read_renders_unavailable_with_no_time() -> None:
    vault = _vault(
        last_activity=ActivityUnavailable(),
        topics=(_topic(last_activity=ActivityUnavailable()),),
    )

    entry = _rendered(vault)["vaults"][0]

    assert entry["last_activity"] == {"status": "unavailable"}
    assert entry["topics"][0]["last_activity"] == {"status": "unavailable"}


# --- order, default and the one renderer ----------------------------------------------


def test_vaults_and_topics_render_in_the_order_they_were_given() -> None:
    first = _vault("zeta", topics=(_topic("b"), TopicHole("a"), _topic("c")))
    answer = _rendered(first, _hole("alpha"), _vault("mid"))["vaults"]

    assert [entry["name"] for entry in answer] == ["zeta", "alpha", "mid"]
    assert [row["name"] for row in answer[0]["topics"]] == ["b", "a", "c"]


def test_the_default_flag_renders_as_given() -> None:
    answer = _rendered(_vault("a", default=True), _hole("b"), _vault("c"))["vaults"]

    assert [entry["default"] for entry in answer] == [True, False, False]


def test_rendering_the_same_value_twice_gives_equal_answers_and_leaves_it_unchanged() -> None:
    value = Overview(vaults=(_vault(topics=(_topic(band=BAND_IN_USE),)), _hole()))

    assert render_overview(value) == render_overview(value)
    assert BAND_IN_USE["multiples"] == {"better": 2.0, "worse": 2.0, "alarm": 3.0}


def test_the_rendered_band_is_a_copy_so_a_caller_cannot_reach_the_value_through_it() -> None:
    row = _rendered(_vault(topics=(_topic(band=BAND_IN_USE),)))["vaults"][0]["topics"][0]

    row["band"]["state"] = "tampered"

    assert BAND_IN_USE["state"] == "in_use"


# --- what the module may reach --------------------------------------------------------

ALLOWED_KNOTICA_IMPORTS = {
    "knotica.core.catalog.state",
    "knotica.core.attention_signals",
    "knotica.core.config",
    "knotica.core.goals.project",
    "knotica.core.last_activity",
    "knotica.core.metrics",
    "knotica.core.records",
    "knotica.core.topic_trend",
}
FILESYSTEM_NAMES = {"open", "Path", "os", "pathlib", "shutil", "tempfile", "subprocess"}
MODULE_LINE_CEILING = 370


def test_the_module_imports_only_the_standard_library_and_the_value_types_it_is_built_of() -> None:
    tree = ast.parse(inspect.getsource(overview))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}

    assert {name for name in imported if name.split(".")[0] == "knotica"} == ALLOWED_KNOTICA_IMPORTS


def test_the_module_touches_no_filesystem() -> None:
    tree = ast.parse(inspect.getsource(overview))
    named = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    from_stdlib = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}

    assert not (named | imported | from_stdlib) & FILESYSTEM_NAMES


def test_the_module_stays_within_its_line_ceiling() -> None:
    assert len(inspect.getsource(overview).splitlines()) <= MODULE_LINE_CEILING
