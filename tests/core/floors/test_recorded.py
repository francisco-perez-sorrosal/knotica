"""The record of a verdict: what one may hold, and what its id stands for."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from knotica.core.floors.recorded import (
    ComparedRefusal,
    ComparedReason,
    DecidedFrom,
    MergedFate,
    SourceSubject,
    Subject,
    UncomparedReason,
    UncomparedRefusal,
    VerdictRecord,
    WaitingFate,
    WorkSubject,
    new_record,
)
from knotica.core.floors.verdict import (
    Finding,
    Floor,
    FloorResult,
    MatchRule,
    Outcome,
    PageSize,
    Sizes,
    TopicSize,
    Verdict,
    document,
)
from knotica.core.gate_inputs import RefusalReason
from knotica.core.principal import Principal

TOPIC = "agentic-systems"
COMMIT = "3f2a9c1b7d04" + "a" * 28
BASE = "b" * 40
WIKI = "c" * 64
WHEN = datetime(2026, 12, 29, 10, 4, 11, 250_000, tzinfo=UTC)
PERSON = Principal("human", "owner", "cli")

VERDICT = Verdict(
    topic=TOPIC,
    commit=COMMIT,
    base=BASE,
    traceability=FloorResult(
        3,
        (Finding(Outcome.FAILED, f"{TOPIC}/a.md", "Nobody measured this.", "It cites no source."),),
    ),
    quotations=FloorResult(
        1, (Finding(Outcome.PASSED, f"{TOPIC}/a.md", "24 notes", "Found.", MatchRule.ELIDED),)
    ),
    structure=FloorResult(1),
    source_preservation=FloorResult(0),
    sizes=Sizes(
        (PageSize(f"{TOPIC}/a.md", None, 1260), PageSize(f"{TOPIC}/b.md", 9, 6)),
        TopicSize(90_000, 300_000),
        None,
    ),
    not_judged=("another-topic/page.md",),
    shrink_threshold=Fraction(1, 3),
    rules_version=3,
)


def a_record(
    verdict: Verdict = VERDICT, subject: Subject = WorkSubject(kind="work", work_item="g-002")
) -> VerdictRecord:
    return new_record(
        verdict,
        subject,
        branch="loop/c/agentic-systems/work-1",
        wiki_digest=WIKI,
        switch="off",
        build="0.8.0",
        judged_at=WHEN,
        judged_by=PERSON,
    )


def stored(record: VerdictRecord) -> dict[str, Any]:
    return json.loads(record.model_dump_json())


def read_back(body: dict[str, Any]) -> VerdictRecord:
    return VerdictRecord.model_validate_json(json.dumps(body))


# --- what a record holds ---------------------------------------------------------------------------


def test_a_record_holds_the_verdict_in_the_published_shape_and_reads_back_equal() -> None:
    record = a_record()
    published = document(VERDICT)
    del published["id"]

    assert stored(record)["verdict"] == published
    assert read_back(stored(record)) == record


def test_a_new_record_says_who_judged_what_when_and_that_the_candidate_waits() -> None:
    body = stored(a_record())

    assert body["schema_version"] == 1
    assert body["subject"] == {"kind": "work", "work_item": "g-002"}
    assert body["judged_by"] == {"kind": "human", "id": "owner", "surface": "cli"}
    assert (body["branch"], body["build"], body["switch"], body["wiki_digest"]) == (
        "loop/c/agentic-systems/work-1",
        "0.8.0",
        "off",
        WIKI,
    )
    assert datetime.fromisoformat(body["judged_at"]) == WHEN
    assert body["fate"] == {"state": "waiting"}


def test_the_time_is_kept_in_utc_whatever_the_clock_gives() -> None:
    east = timezone(timedelta(hours=2))
    record = new_record(
        VERDICT,
        SourceSubject(kind="source", suggestion_id="s-1"),
        branch="b",
        wiki_digest=WIKI,
        switch="on",
        build="unknown",
        judged_at=WHEN.astimezone(east),
        judged_by=PERSON,
    )

    assert stored(record)["judged_at"].endswith("Z")
    with pytest.raises(ValidationError):
        VerdictRecord.model_validate(dict(record) | {"judged_at": WHEN.replace(tzinfo=None)})


def test_the_floors_that_failed_are_named_in_their_order() -> None:
    lost = FloorResult(2, (Finding(Outcome.FAILED, None, "rivera2024", "It is gone."),))
    record = a_record(replace(VERDICT, source_preservation=lost))

    assert record.failed_floors == (Floor.TRACEABILITY, Floor.SOURCE_PRESERVATION)


# --- its id ----------------------------------------------------------------------------------------


def test_an_id_names_the_topic_and_the_commit_and_ends_in_a_digest() -> None:
    topic, commit, digest = a_record().id.split(".")

    assert (topic, commit, len(digest)) == (TOPIC, COMMIT[:12], 8)
    assert int(digest, 16) >= 0


def test_what_decided_a_verdict_and_nothing_else_moves_its_id() -> None:
    decided = DecidedFrom(COMMIT, WIKI, 3, "off")
    others = (
        replace(decided, commit=COMMIT[:12] + "d" * 28),
        replace(decided, wiki_digest="d" * 64),
        replace(decided, rules_version=4),
        replace(decided, switch="on"),
    )
    ids = {one.record_id(TOPIC) for one in (decided, *others)}

    assert len(ids) == 5
    assert a_record().decided_from == decided
    assert a_record(replace(VERDICT, base="e" * 40)).id == decided.record_id(TOPIC)


def test_the_recipe_of_the_id_never_moves() -> None:
    """Vaults hold files under these names: another recipe would judge every candidate again."""
    assert a_record().id == f"{TOPIC}.3f2a9c1b7d04.f38b2728"


@pytest.mark.parametrize("field", ("wiki_digest", "switch", "id"))
def test_a_record_whose_id_is_not_that_of_what_decided_it_is_no_record(field: str) -> None:
    other = {"wiki_digest": "d" * 64, "switch": "on", "id": f"{TOPIC}.3f2a9c1b7d04.00000000"}

    with pytest.raises(ValidationError, match="is not the id"):
        read_back(stored(a_record()) | {field: other[field]})


# --- what became of the candidate -------------------------------------------------------------------

COMPARED = (
    "worse",
    "merge_guarded",
    "merge_conflicted",
    "floors_failed",
    "suggestion_not_approved",
)
UNCOMPARED = (
    "floors_failed",
    "evaluation_failed",
    "suggestion_not_approved",
    "merge_guarded",
    "merge_conflicted",
)


def fate_of(body: dict[str, Any]) -> object:
    return read_back(stored(a_record()) | {"fate": body}).fate


@pytest.mark.parametrize("reason", COMPARED)
def test_a_refusal_after_a_comparison_holds_both_numbers(reason: str) -> None:
    body = {"state": "refused", "refusal_reason": reason, "kept_at": "work/refused/x"}

    fate = fate_of(body | {"scalar": 0.61, "baseline_scalar": 1})

    assert isinstance(fate, ComparedRefusal)
    assert (fate.refusal_reason, fate.scalar, fate.baseline_scalar) == (reason, 0.61, 1.0)


@pytest.mark.parametrize("reason", UNCOMPARED)
def test_a_refusal_with_no_comparison_holds_neither_number(reason: str) -> None:
    body = {"state": "refused", "refusal_reason": reason, "kept_at": "loop/x/a/source-1"}

    fate = fate_of(body | {"scalar": None, "baseline_scalar": None})

    assert isinstance(fate, UncomparedRefusal)
    assert fate_of(body) == fate


def test_the_other_two_endings() -> None:
    merged = {"state": "merged", "scalar": 0.61, "baseline_scalar": 0.58}

    assert fate_of(merged) == MergedFate(state="merged", scalar=0.61, baseline_scalar=0.58)
    assert fate_of({"state": "waiting"}) == WaitingFate(state="waiting")


REFUSED = {"state": "refused", "kept_at": "loop/x/a/source-1"}


@pytest.mark.parametrize(
    "body",
    (
        pytest.param({}, id="no-state"),
        pytest.param({"state": "lost"}, id="a-state-unknown"),
        pytest.param({"state": "merged"}, id="merged-with-no-numbers"),
        pytest.param({"state": "merged", "scalar": 0.6, "baseline_scalar": None}, id="half-merged"),
        pytest.param(REFUSED | {"refusal_reason": "worse"}, id="worse-than-nothing"),
        pytest.param(
            REFUSED
            | {"refusal_reason": "evaluation_failed", "scalar": 0.6, "baseline_scalar": 0.5},
            id="a-failed-evaluation-with-a-reading",
        ),
        pytest.param(
            REFUSED | {"refusal_reason": "floors_failed", "scalar": 0.6, "baseline_scalar": None},
            id="one-number-of-two",
        ),
        pytest.param(REFUSED | {"refusal_reason": "bored"}, id="a-reason-of-no-list"),
        pytest.param({"state": "refused", "refusal_reason": "floors_failed"}, id="kept-nowhere"),
    ),
)
def test_no_other_ending_can_be_stored(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        fate_of(body)


def test_the_two_refusals_share_out_the_whole_list_of_reasons() -> None:
    assert {*get_args(ComparedReason), *get_args(UncomparedReason)} == set(get_args(RefusalReason))


# --- what is no record -----------------------------------------------------------------------------


def _set(body: dict[str, Any], value: object, *path: str) -> dict[str, Any]:
    changed = json.loads(json.dumps(body))
    *folders, last = path
    place = changed
    for name in folders:
        place = place[name]
    place[last] = value
    return changed


@pytest.mark.parametrize(
    ("path", "value"),
    (
        pytest.param(("schema_version",), 2, id="a-later-version"),
        pytest.param(("schema_version",), True, id="a-version-that-is-no-number"),
        pytest.param(("subject",), {"kind": "work", "suggestion_id": "s-1"}, id="work-of-a-source"),
        pytest.param(("switch",), "maybe", id="a-switch-in-no-state"),
        pytest.param(("verdict", "commit"), COMMIT[:12], id="a-short-commit"),
        pytest.param(("verdict", "floors", "structure"), None, id="a-floor-missing"),
        pytest.param(("verdict", "outcome"), "passed", id="passed-with-a-failed-floor"),
        pytest.param(
            ("verdict", "floors", "traceability", "outcome"), "passed", id="a-floor-that-hides-one"
        ),
        pytest.param(
            ("verdict", "floors", "structure", "outcome"), "failed", id="a-failure-with-no-finding"
        ),
        pytest.param(("judged_by", "id"), "a b", id="a-principal-with-no-legal-id"),
    ),
)
def test_a_record_that_contradicts_itself_or_is_of_another_form_is_none(
    path: tuple[str, ...], value: object
) -> None:
    with pytest.raises(ValidationError):
        read_back(_set(stored(a_record()), value, *path))


def test_a_field_of_a_later_build_is_no_fault() -> None:
    body = _set(stored(a_record()), {"seconds": 2}, "verdict", "took")

    assert read_back(body | {"a_later_field": [1]}) == a_record()
