"""Behavior of ``knotica.core.band``: the stored band, its multiples, whether it is in use,
the one assembly of a member's comparison, and the one rendering every surface shows.
"""

import ast
import logging
import math
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import knotica.core.band as band_module
from knotica.core.band import (
    Band,
    CanaryBand,
    CanaryInUse,
    CanaryNoBand,
    CanaryStale,
    InUse,
    Multiples,
    NoBand,
    Stale,
    StaleReason,
    band_status,
    comparison_for,
    parse_stored_band,
    render_band,
)
from knotica.core.comparison import Comparison, Member

HARNESS = "harness-1"
GOLDEN = "golden-sha-1"
ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
SPREAD = 0.0041
# Three different multiples, so a test can tell which one a member took.
DISTINCT = Multiples(better=1.5, worse=2.5, alarm=3.5)


def _band_fields(**overrides: Any) -> dict[str, Any]:
    return {
        "spread": SPREAD,
        "repeats": 5,
        "questions": 20,
        "measurement_ids": ("20261208T100000Z-aaaaaaaa",),
        "harness_version": HARNESS,
        "golden_manifest_sha": GOLDEN,
        "adopted_at": ADOPTED_AT,
        "multiples": Multiples(),
        **overrides,
    }


def _band(**overrides: Any) -> Band:
    return Band(**_band_fields(**overrides))


# --- the multiples ----------------------------------------------------------------


def test_the_multiples_default_to_two_two_and_three() -> None:
    assert Multiples() == Multiples(better=2.0, worse=2.0, alarm=3.0)


@pytest.mark.parametrize("name", ["better", "worse", "alarm"])
@pytest.mark.parametrize(
    "value", [-0.1, 10.1, math.nan, math.inf], ids=["below", "above", "nan", "infinity"]
)
def test_a_multiple_outside_zero_to_ten_is_refused_naming_it(name: str, value: float) -> None:
    with pytest.raises(ValidationError, match=name):
        Multiples(**{name: value})


@pytest.mark.parametrize("value", [0.0, 10.0])
def test_each_end_of_a_multiples_range_is_accepted(value: float) -> None:
    assert Multiples(better=value, worse=value, alarm=value).alarm == value


def test_the_multiples_cannot_be_changed() -> None:
    with pytest.raises(ValidationError):
        Multiples().better = 1.0


def test_the_stored_band_refuses_a_multiple_out_of_range_again() -> None:
    stored = _band(multiples=DISTINCT).model_dump(mode="json")
    stored["multiples"]["alarm"] = 11

    with pytest.raises(ValidationError, match="alarm"):
        Band.model_validate(stored)


def test_the_stored_band_refuses_multiples_that_bypassed_their_constructor() -> None:
    unchecked = Multiples.model_construct(better=-1.0, worse=2.0, alarm=3.0)

    with pytest.raises(ValidationError, match="better"):
        _band(multiples=unchecked)


# --- the stored band --------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spread", 0.0),
        ("spread", -0.001),
        ("spread", math.nan),
        ("spread", math.inf),
        ("repeats", 4),
        ("questions", 0),
        ("measurement_ids", ()),
        ("measurement_ids", ("a-measurement", "a-measurement")),
        ("golden_manifest_sha", ""),
        ("adopted_at", datetime(2026, 12, 8, 10, 30)),
    ],
    ids=[
        "zero-spread",
        "negative-spread",
        "nan-spread",
        "infinite-spread",
        "four-repeats",
        "no-questions",
        "no-measurements",
        "a-measurement-twice",
        "no-golden-set",
        "a-time-with-no-zone",
    ],
)
def test_a_band_breaking_an_invariant_is_refused_naming_the_field(field: str, value: Any) -> None:
    with pytest.raises(ValidationError, match=field):
        _band(**{field: value})


def test_the_smallest_band_allowed_has_five_repeats_and_one_question() -> None:
    smallest = _band(repeats=5, questions=1)

    assert (smallest.repeats, smallest.questions) == (5, 1)


def test_the_measurement_ids_are_kept_sorted() -> None:
    unsorted = _band(measurement_ids=("b-measurement", "a-measurement"))

    assert unsorted.measurement_ids == ("a-measurement", "b-measurement")


def test_the_adoption_time_is_held_in_utc() -> None:
    two_hours_east = timezone(timedelta(hours=2))
    adopted = _band(adopted_at=datetime(2026, 12, 8, 12, 30, tzinfo=two_hours_east))

    assert (adopted.adopted_at, adopted.adopted_at.utcoffset()) == (ADOPTED_AT, timedelta(0))


def test_a_band_cannot_be_changed() -> None:
    with pytest.raises(ValidationError):
        _band().spread = 0.5


def test_a_band_survives_its_own_json() -> None:
    stored = _band(multiples=DISTINCT)

    assert Band.model_validate_json(stored.model_dump_json()) == stored


# --- reading a stored band --------------------------------------------------------


def test_no_stored_band_reads_as_no_band() -> None:
    assert parse_stored_band(None) is None


def test_a_well_formed_stored_band_reads_as_that_band() -> None:
    stored = _band().model_dump(mode="json")

    assert parse_stored_band(stored) == _band()


def test_a_malformed_stored_band_reads_as_no_band_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    malformed = {**_band().model_dump(mode="json"), "spread": 0.0}

    with caplog.at_level(logging.WARNING, logger=band_module.__name__):
        parsed = parse_stored_band(malformed)

    assert parsed is None
    assert "band" in caplog.text and "spread" in caplog.text, caplog.text


# --- whether the band is in use ---------------------------------------------------


def test_no_band_is_no_band() -> None:
    assert band_status(None, HARNESS, GOLDEN) == NoBand()


def test_a_band_on_the_baselines_instrument_and_the_golden_set_in_force_is_in_use() -> None:
    assert band_status(_band(), HARNESS, GOLDEN) == InUse(_band())


def test_a_replaced_golden_set_makes_the_band_stale_naming_the_golden_set() -> None:
    assert band_status(_band(), HARNESS, "golden-sha-2") == Stale(_band(), "golden set")


def test_another_instrument_under_the_baseline_makes_the_band_stale_naming_it() -> None:
    assert band_status(_band(), "harness-2", GOLDEN) == Stale(_band(), "instrument")


def test_the_golden_set_is_named_when_both_differ() -> None:
    assert band_status(_band(), "harness-2", "golden-sha-2") == Stale(_band(), "golden set")


@pytest.mark.parametrize(
    ("baseline_harness_version", "golden_in_force", "reason"),
    [(HARNESS, None, "golden set"), (None, GOLDEN, "instrument")],
    ids=["unknown-golden-set", "no-baseline-instrument"],
)
def test_an_unknown_side_counts_as_different(
    baseline_harness_version: str | None, golden_in_force: str | None, reason: StaleReason
) -> None:
    assert band_status(_band(), baseline_harness_version, golden_in_force) == Stale(_band(), reason)


# --- the one assembly of a member's comparison ------------------------------------

# Each member's multiples restated from its row: the alarm for the comparisons made on
# every pass, the worse multiple for the one-time gates and the unreachable baseline,
# the better multiple for what needs better. A threshold the row leaves unnamed is 0.
EXPECTED_MULTIPLES = {
    Member.LOOP_VERDICT: (3.5, 0.0),
    Member.HIGH_WATER_RAISE: (0.0, 3.5),
    Member.STATUS_GATE: (3.5, 1.5),
    Member.UNREACHABLE_BASELINE_FINDING: (2.5, 0.0),
    Member.UNREACHABLE_BASELINE_REFUSAL: (2.5, 0.0),
    Member.SOURCE_CANDIDATE_GATE: (2.5, 0.0),
    Member.PROMPT_CANDIDATE_GATE: (2.5, 0.0),
    Member.COMPILE_ACCEPTANCE: (0.0, 1.5),
    Member.ARENA_CLEARANCE: (0.0, 1.5),
    Member.SCOREBOARD_BEATS_BASELINE: (0.0, 1.5),
    Member.SCOREBOARD_COMPILE_AGAINST_BASELINE: (0.0, 1.5),
    Member.SCOREBOARD_COMPILE_AGAINST_BEFORE: (0.0, 1.5),
}
COMPILE_MEMBERS = {
    Member.COMPILE_ACCEPTANCE,
    Member.SCOREBOARD_COMPILE_AGAINST_BASELINE,
    Member.SCOREBOARD_COMPILE_AGAINST_BEFORE,
}


# The twelve members that read the main scalar, restated by value for one sample band
# (spread SPREAD, multiples DISTINCT: better 1.5, worse 2.5, alarm 3.5), a reading of 0.9
# against a reference of 0.95 averaging ten runs. Written before the set grew and kept
# as it was: a member added later never moves one of these.
def _sample(*, sigma: float | None, worse: float, better: float) -> Comparison:
    return Comparison(
        reading=0.9,
        reference=0.95,
        reading_runs=1,
        reference_runs=10,
        sigma=sigma,
        worse_multiple=worse,
        better_multiple=better,
    )


SAMPLE_BAND_COMPARISONS = {
    Member.LOOP_VERDICT: _sample(sigma=0.0041, worse=3.5, better=0.0),
    Member.HIGH_WATER_RAISE: _sample(sigma=0.0041, worse=0.0, better=3.5),
    Member.STATUS_GATE: _sample(sigma=0.0041, worse=3.5, better=1.5),
    Member.UNREACHABLE_BASELINE_FINDING: _sample(sigma=0.0041, worse=2.5, better=0.0),
    Member.UNREACHABLE_BASELINE_REFUSAL: _sample(sigma=0.0041, worse=2.5, better=0.0),
    Member.SOURCE_CANDIDATE_GATE: _sample(sigma=0.0041, worse=2.5, better=0.0),
    Member.PROMPT_CANDIDATE_GATE: _sample(sigma=0.0041, worse=2.5, better=0.0),
    Member.COMPILE_ACCEPTANCE: _sample(sigma=None, worse=0.0, better=1.5),
    Member.ARENA_CLEARANCE: _sample(sigma=0.0041, worse=0.0, better=1.5),
    Member.SCOREBOARD_BEATS_BASELINE: _sample(sigma=0.0041, worse=0.0, better=1.5),
    Member.SCOREBOARD_COMPILE_AGAINST_BASELINE: _sample(sigma=None, worse=0.0, better=1.5),
    Member.SCOREBOARD_COMPILE_AGAINST_BEFORE: _sample(sigma=None, worse=0.0, better=1.5),
}


def _assembled(member: Member, status: Any, *, compile_row: bool = False) -> Any:
    return comparison_for(
        member,
        reading=0.9,
        reference=0.95,
        reference_runs=10,
        status=status,
        compile_row=compile_row,
    )


@pytest.mark.parametrize("member", list(EXPECTED_MULTIPLES))
def test_each_member_takes_the_multiples_its_row_names(member: Member) -> None:
    assembled = _assembled(member, InUse(_band(multiples=DISTINCT)))

    assert (assembled.worse_multiple, assembled.better_multiple) == EXPECTED_MULTIPLES[member]


@pytest.mark.parametrize("member", list(SAMPLE_BAND_COMPARISONS))
def test_each_existing_members_comparison_is_what_it_was_for_the_sample_band(
    member: Member,
) -> None:
    assembled = _assembled(member, InUse(_band(multiples=DISTINCT)))

    assert assembled == SAMPLE_BAND_COMPARISONS[member]


# With no band in use the multiples are the defaults (better 2, worse 2, alarm 3).
UNBANDED_MULTIPLES = {
    Member.LOOP_VERDICT: (3.0, 0.0),
    Member.HIGH_WATER_RAISE: (0.0, 3.0),
    Member.STATUS_GATE: (3.0, 2.0),
    Member.UNREACHABLE_BASELINE_FINDING: (2.0, 0.0),
    Member.UNREACHABLE_BASELINE_REFUSAL: (2.0, 0.0),
    Member.SOURCE_CANDIDATE_GATE: (2.0, 0.0),
    Member.PROMPT_CANDIDATE_GATE: (2.0, 0.0),
    Member.COMPILE_ACCEPTANCE: (0.0, 2.0),
    Member.ARENA_CLEARANCE: (0.0, 2.0),
    Member.SCOREBOARD_BEATS_BASELINE: (0.0, 2.0),
    Member.SCOREBOARD_COMPILE_AGAINST_BASELINE: (0.0, 2.0),
    Member.SCOREBOARD_COMPILE_AGAINST_BEFORE: (0.0, 2.0),
}


@pytest.mark.parametrize("status", [NoBand(), Stale(_band(), "instrument")], ids=["none", "stale"])
@pytest.mark.parametrize("member", list(UNBANDED_MULTIPLES))
def test_each_existing_members_comparison_without_a_band_in_use_is_what_it_was(
    member: Member, status: Any
) -> None:
    worse, better = UNBANDED_MULTIPLES[member]

    assert _assembled(member, status) == _sample(sigma=None, worse=worse, better=better)


def test_the_scoreboards_compile_row_takes_no_band_and_keeps_the_rest() -> None:
    compile_row = _assembled(
        Member.SCOREBOARD_BEATS_BASELINE, InUse(_band(multiples=DISTINCT)), compile_row=True
    )

    assert compile_row == _sample(sigma=None, worse=0.0, better=1.5)


@pytest.mark.parametrize("member", sorted(set(EXPECTED_MULTIPLES) - COMPILE_MEMBERS))
def test_a_band_in_use_applies_to_every_member_but_a_compiles(member: Member) -> None:
    assert _assembled(member, InUse(_band())).sigma == SPREAD


@pytest.mark.parametrize("member", sorted(COMPILE_MEMBERS))
def test_a_compiles_scores_never_take_a_band(member: Member) -> None:
    assert _assembled(member, InUse(_band())).sigma is None


@pytest.mark.parametrize(("compile_row", "sigma"), [(True, None), (False, SPREAD)])
def test_the_scoreboards_beats_baseline_takes_no_band_on_a_compiles_row(
    compile_row: bool, sigma: float | None
) -> None:
    beats = _assembled(Member.SCOREBOARD_BEATS_BASELINE, InUse(_band()), compile_row=compile_row)

    assert beats.sigma == sigma


@pytest.mark.parametrize(
    "member", sorted(set(EXPECTED_MULTIPLES) - {Member.SCOREBOARD_BEATS_BASELINE})
)
def test_a_member_whose_row_has_no_compile_case_refuses_the_compile_row_flag(
    member: Member,
) -> None:
    with pytest.raises(ValueError, match=member.value):
        _assembled(member, InUse(_band()), compile_row=True)


@pytest.mark.parametrize(
    "status", [Stale(_band(), "instrument"), NoBand()], ids=["stale", "no-band"]
)
@pytest.mark.parametrize("member", list(EXPECTED_MULTIPLES))
def test_a_band_not_in_use_applies_to_no_member(member: Member, status: Any) -> None:
    assert _assembled(member, status).sigma is None


def test_the_reading_is_one_run_and_the_reference_carries_its_own() -> None:
    assembled = _assembled(Member.LOOP_VERDICT, InUse(_band()))

    assert (assembled.reading, assembled.reference) == (0.9, 0.95)
    assert (assembled.reading_runs, assembled.reference_runs) == (1, 10)


# --- the alarm's two members: the canary's and the main side's on answer quality ---

CANARY_HARNESS = "canary-harness-1"
CANARY_SET = "canary-set-sha-1"
CANARY_SPREAD = 0.02
CANARY_ALARM_MULTIPLES = Multiples(better=1.0, worse=2.0, alarm=3.0)


def _canary_band(**overrides: Any) -> CanaryBand:
    fields: dict[str, Any] = {
        "spread": CANARY_SPREAD,
        "spread_upper": 0.03,
        "repeats": 5,
        "questions": 20,
        "measurement_ids": ("20261208T100000Z-bbbbbbbb",),
        "harness_version": CANARY_HARNESS,
        "judge_samples": 3,
        "canary_manifest_sha": CANARY_SET,
        "adopted_at": ADOPTED_AT,
        "multiples": CANARY_ALARM_MULTIPLES,
        **overrides,
    }
    return CanaryBand(**fields)


def _alarm(member: Member, status: Any) -> Comparison:
    return comparison_for(member, reading=0.7, reference=0.8, reference_runs=4, status=status)


def test_the_canarys_side_takes_the_canary_band_at_its_own_spread_and_the_alarm_multiple() -> None:
    assembled = _alarm(Member.CANARY_ALARM_CANARY, CanaryInUse(_canary_band()))

    assert assembled == Comparison(
        reading=0.7,
        reference=0.8,
        reading_runs=1,
        reference_runs=4,
        sigma=0.02,
        worse_multiple=3.0,
        better_multiple=0.0,
    )


def test_the_mains_side_takes_the_main_spread_in_answer_quality_units() -> None:
    assembled = _alarm(Member.CANARY_ALARM_MAIN, InUse(_band(spread=0.0085, multiples=DISTINCT)))

    assert (assembled.reading_runs, assembled.reference_runs) == (1, 4)
    assert assembled.sigma == pytest.approx(0.0085 / 0.85)
    assert assembled.sigma == pytest.approx(0.01)
    assert (assembled.worse_multiple, assembled.better_multiple) == (3.5, 1.5)


@pytest.mark.parametrize(
    "status",
    [CanaryStale(_canary_band(), "canary-set"), CanaryStale(_canary_band(), "baseline")],
    ids=["set", "baseline"],
)
def test_a_canary_band_not_in_use_applies_to_the_canarys_side_no_more_than_a_main_one(
    status: Any,
) -> None:
    assembled = _alarm(Member.CANARY_ALARM_CANARY, status)

    assert (assembled.sigma, assembled.worse_multiple) == (None, 3.0)


def test_no_canary_band_leaves_the_canarys_side_with_the_default_multiples_and_no_spread() -> None:
    assembled = _alarm(Member.CANARY_ALARM_CANARY, CanaryNoBand())

    assert (assembled.sigma, assembled.worse_multiple, assembled.better_multiple) == (
        None,
        3.0,
        0.0,
    )


@pytest.mark.parametrize("status", [Stale(_band(), "golden set"), NoBand()], ids=["stale", "none"])
def test_a_main_band_not_in_use_applies_to_the_mains_side_no_more_than_to_any_member(
    status: Any,
) -> None:
    assembled = _alarm(Member.CANARY_ALARM_MAIN, status)

    assert (assembled.sigma, assembled.worse_multiple, assembled.better_multiple) == (
        None,
        3.0,
        2.0,
    )


@pytest.mark.parametrize(
    "status",
    [InUse(_band()), Stale(_band(), "instrument"), NoBand()],
    ids=["in-use", "stale", "none"],
)
def test_the_canarys_side_refuses_a_main_status_naming_the_member(status: Any) -> None:
    with pytest.raises(ValueError, match=Member.CANARY_ALARM_CANARY.value):
        _alarm(Member.CANARY_ALARM_CANARY, status)


@pytest.mark.parametrize(
    "member", [*EXPECTED_MULTIPLES, Member.CANARY_ALARM_MAIN], ids=lambda m: m.value
)
@pytest.mark.parametrize(
    "status",
    [CanaryInUse(_canary_band()), CanaryStale(_canary_band(), "baseline"), CanaryNoBand()],
    ids=["in-use", "stale", "none"],
)
def test_every_member_that_reads_the_main_band_refuses_a_canary_status_naming_it(
    member: Member, status: Any
) -> None:
    with pytest.raises(ValueError, match=member.value):
        _alarm(member, status)


# --- the one rendering ------------------------------------------------------------


def test_no_band_renders_as_its_state_alone() -> None:
    assert render_band(NoBand()) == {"state": "none"}


def test_a_band_in_use_renders_every_field() -> None:
    assert render_band(InUse(_band(multiples=DISTINCT))) == {
        "state": "in_use",
        "spread": SPREAD,
        "repeats": 5,
        "questions": 20,
        "measurements": ["20261208T100000Z-aaaaaaaa"],
        "harness_version": HARNESS,
        "golden_manifest_sha": GOLDEN,
        "adopted_at": "2026-12-08T10:30:00Z",
        "multiples": {"better": 1.5, "worse": 2.5, "alarm": 3.5},
    }


def test_a_stale_band_renders_its_fields_and_the_reason() -> None:
    rendered = render_band(Stale(_band(), "golden set"))

    assert (rendered["state"], rendered["reason"], rendered["spread"]) == (
        "stale",
        "golden set",
        SPREAD,
    )


# --- the module's reach -----------------------------------------------------------


def test_the_module_imports_the_standard_library_pydantic_the_decision_and_the_weight_only() -> (
    None
):
    tree = ast.parse(Path(band_module.__file__).read_text())
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    outside = {
        name
        for name in imported
        if name.split(".")[0] not in sys.stdlib_module_names | {"__future__", "pydantic"}
    }

    assert outside == {"knotica.core.comparison", "knotica.core.noise_stats"}
