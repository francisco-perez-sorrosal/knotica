"""The record of a verdict: what one may hold, what its id stands for, and how it is read."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    ComparedReason,
    DecidedFrom,
    MergedFate,
    SourceSubject,
    Subject,
    UncomparedReason,
    UncomparedRefusal,
    UnreadableRecord,
    VerdictRecord,
    WaitingFate,
    WorkSubject,
    new_record,
    read_verdicts,
    verdict_by_id,
    verdict_for_commit,
    verdict_record_path,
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
from knotica.core.vcs import VaultVcs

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
        pytest.param(
            {"state": "merged", "scalar": 0.6, "baseline_scalar": 0.5, "refusal_reason": "worse"},
            id="merged-and-refused",
        ),
        pytest.param({"state": "waiting", "kept_at": "work/refused/x"}, id="waiting-and-kept"),
        pytest.param({"state": "waiting", "scalar": 0.6}, id="waiting-with-a-reading"),
    ),
)
def test_no_other_ending_can_be_stored(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        fate_of(body)


def test_a_later_builds_field_of_an_ending_is_no_fault() -> None:
    assert fate_of({"state": "waiting", "since": 3}) == WaitingFate(state="waiting")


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


# --- read at the default branch's tip ----------------------------------------------------------------

PASSED = replace(VERDICT, traceability=FloorResult(3))


def _path(record: VerdictRecord) -> str:
    return verdict_record_path(record.verdict.topic, record.id)


def _plant(vault: Path, files: dict[str, bytes]) -> None:
    for relative, content in files.items():
        (vault / relative).parent.mkdir(parents=True, exist_ok=True)
        (vault / relative).write_bytes(content)
    run_git(vault, "add", "-f", "--", *files)
    run_git(vault, "commit", "-qm", "test: verdicts")


def _keep(vault: Path, *records: VerdictRecord) -> None:
    _plant(vault, {_path(record): record.model_dump_json().encode() for record in records})


def _judged(verdict: Verdict = VERDICT, *, later: int = 0, wiki: str = WIKI) -> VerdictRecord:
    """A record made ``later`` microseconds after the first, against another state of the wiki."""
    return new_record(
        verdict,
        WorkSubject(kind="work", work_item="g-002"),
        branch="loop/c/agentic-systems/work-1",
        wiki_digest=wiki,
        switch="off",
        build="0.8.0",
        judged_at=WHEN + timedelta(microseconds=later),
        judged_by=PERSON,
    )


def test_a_topic_nobody_judged_reads_as_none_and_not_as_unknown(template_vault: Path) -> None:
    found = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC]

    assert (found.records, found.unreadable) == ((), ())
    assert found.by_outcome == dict.fromkeys(Outcome, 0)


def test_the_verdicts_of_each_topic_are_listed_newest_first_and_counted(
    template_vault: Path,
) -> None:
    first, second = _judged(), _judged(PASSED, later=1, wiki="d" * 64)
    at_once = _judged(PASSED, later=1, wiki="e" * 64)
    elsewhere = _judged(replace(VERDICT, topic="new-topic"))
    _keep(template_vault, first, second, at_once, elsewhere)

    found = read_verdicts(VaultVcs(template_vault), [TOPIC, "new-topic"])

    tied = sorted((second, at_once), key=lambda record: record.id, reverse=True)
    assert found[TOPIC].records == (*tied, first)
    assert found["new-topic"].records == (elsewhere,)
    assert found[TOPIC].by_outcome == {
        Outcome.FAILED: 1,
        Outcome.DOUBTFUL: 2,
        Outcome.PASSED: 0,
        Outcome.NOT_APPLICABLE: 0,
    }


def test_the_whole_vault_costs_one_listing_and_one_batch(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _keep(template_vault, *(_judged(later=n, wiki=f"{n:064x}") for n in range(5)))
    vcs = VaultVcs(template_vault)
    asked: list[str] = []
    run = vcs._run_bytes

    def counted(arguments: list[str], input_bytes: bytes = b"") -> bytes:
        asked.append(arguments[0])
        return run(arguments, input_bytes)

    monkeypatch.setattr(vcs, "_run_bytes", counted)

    assert len(read_verdicts(vcs, [TOPIC, "new-topic"])[TOPIC].records) == 5
    assert asked == ["ls-tree", "cat-file"]


def test_only_what_the_default_branch_holds_is_read(template_vault: Path) -> None:
    kept, forged = _judged(), _judged(later=1, wiki="d" * 64)
    _keep(template_vault, kept)
    run_git(template_vault, "checkout", "-qb", "loop/c/other")
    _keep(template_vault, forged)
    (template_vault / _path(kept)).write_text("half saved")
    vcs = VaultVcs(template_vault)

    assert read_verdicts(vcs, [TOPIC])[TOPIC].records == (kept,)
    assert verdict_by_id(vcs, TOPIC, forged.id) is None
    assert verdict_for_commit(vcs, TOPIC, COMMIT) == kept


def test_a_commits_verdict_is_its_newest_and_never_that_of_a_like_named_commit(
    template_vault: Path,
) -> None:
    older, newer = _judged(), _judged(PASSED, later=1, wiki="d" * 64)
    twin = _judged(replace(VERDICT, commit=COMMIT[:12] + "f" * 28), later=2)
    _keep(template_vault, older, newer, twin)
    vcs = VaultVcs(template_vault)

    assert verdict_for_commit(vcs, TOPIC, COMMIT) == newer
    assert verdict_for_commit(vcs, TOPIC, "9" * 40) is None
    assert verdict_by_id(vcs, TOPIC, older.id) == older


# --- a record that cannot be read --------------------------------------------------------------------

DAMAGE = (
    pytest.param(b"\xff\xfe { no record", id="no-text"),
    pytest.param(b"{}", id="another-form"),
    pytest.param(b"", id="empty"),
    pytest.param(_judged(wiki="d" * 64).model_dump_json().encode(), id="another-verdicts-record"),
)


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_record_that_cannot_be_read_stops_its_commit_and_names_the_file_and_the_way_out(
    template_vault: Path, damage: bytes
) -> None:
    lost, sound = _judged(), _judged(replace(VERDICT, commit="9" * 40), later=1)
    newer_of_the_same = _judged(later=2, wiki="e" * 64)
    _keep(template_vault, sound, newer_of_the_same)
    _plant(template_vault, {_path(lost): damage})
    vcs = VaultVcs(template_vault)

    for read in (
        lambda: verdict_for_commit(vcs, TOPIC, COMMIT),
        lambda: verdict_by_id(vcs, TOPIC, lost.id),
    ):
        with pytest.raises(KnoticaError) as refused:
            read()
        assert refused.value.code is ErrorCode.RECORD_UNREADABLE
        assert _path(lost) in str(refused.value)
        assert _path(lost) in refused.value.fix and "history" in refused.value.fix
        assert str(template_vault) not in f"{refused.value} {refused.value.fix}"
    assert verdict_for_commit(vcs, TOPIC, "9" * 40) == sound


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_list_keeps_the_sound_records_and_gives_no_count_beside_a_damaged_one(
    template_vault: Path, damage: bytes
) -> None:
    lost, sound = _judged(), _judged(later=1, wiki="e" * 64)
    _keep(template_vault, sound)
    _plant(template_vault, {_path(lost): damage})

    found = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC]

    assert found.records == (sound,)
    assert [one.path for one in found.unreadable] == [_path(lost)]
    assert found.by_outcome is None


def test_a_link_in_a_records_place_is_not_followed(template_vault: Path) -> None:
    sound, lost = _judged(), _judged(later=1, wiki="d" * 64)
    _keep(template_vault, sound)
    (template_vault / _path(lost)).symlink_to(f"{sound.id}.json")
    run_git(template_vault, "add", "-f", "--", _path(lost))
    run_git(template_vault, "commit", "-qm", "test: a link")

    (found,) = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC].unreadable

    assert isinstance(found, UnreadableRecord)
    assert found.path == _path(lost)


def test_a_file_that_is_no_record_beside_the_records_is_left_alone(template_vault: Path) -> None:
    folder = verdict_record_path(TOPIC, "x").rpartition("/")[0]
    _plant(template_vault, {f"{folder}/README.md": b"notes", f"{folder}/old/x.json": b"{}"})

    found = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC]

    assert (found.records, found.unreadable) == ((), ())


def test_a_record_of_a_later_build_asks_for_an_upgrade_and_not_for_the_history(
    template_vault: Path,
) -> None:
    record = _judged()
    later = json.dumps(stored(record) | {"schema_version": 2}).encode()
    _plant(template_vault, {_path(record): later})

    with pytest.raises(KnoticaError) as refused:
        verdict_by_id(VaultVcs(template_vault), TOPIC, record.id)

    assert refused.value.code is ErrorCode.RECORD_UNREADABLE
    assert _path(record) in str(refused.value)
    assert "pgrade knotica" in refused.value.fix and "history" not in refused.value.fix


def test_a_bad_ending_is_named_as_the_ending_and_as_no_one_form_of_it(
    template_vault: Path,
) -> None:
    record = _judged()
    ended = {"state": "refused", "refusal_reason": "bored", "kept_at": "x"}
    _plant(template_vault, {_path(record): json.dumps(stored(record) | {"fate": ended}).encode()})

    (found,) = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC].unreadable

    assert "fate" in found.reason and "WaitingFate" not in found.reason


# --- something else where the records belong ----------------------------------------------------------

LOST = _judged()
_FOLDER = _path(LOST).rpartition("/")[0]


def _a_folder_for_a_record(vault: Path) -> str:
    _plant(vault, {f"{_path(LOST)}/x": b"x", f"{_path(LOST)}/y.json": b"{}"})
    return _path(LOST)


def _a_file_for_the_folder(vault: Path) -> str:
    _plant(vault, {_FOLDER: b"x"})
    return _FOLDER


def _a_link_for_the_folder(vault: Path) -> str:
    (vault / _FOLDER).parent.mkdir(parents=True, exist_ok=True)
    (vault / _FOLDER).symlink_to("elsewhere", target_is_directory=True)
    run_git(vault, "add", "-f", "--", _FOLDER)
    run_git(vault, "commit", "-qm", "test: a link")
    return _FOLDER


@pytest.mark.parametrize(
    "put", (_a_folder_for_a_record, _a_file_for_the_folder, _a_link_for_the_folder)
)
def test_what_stands_where_the_records_belong_is_never_passed_by(
    template_vault: Path, put: Callable[[Path], str]
) -> None:
    place = put(template_vault)
    vcs = VaultVcs(template_vault)

    found = read_verdicts(vcs, [TOPIC, "new-topic"])

    assert [one.path for one in found[TOPIC].unreadable] == [place]
    assert found[TOPIC].by_outcome is None
    assert found["new-topic"].by_outcome == dict.fromkeys(Outcome, 0)
    for read in (
        lambda: verdict_by_id(vcs, TOPIC, LOST.id),
        lambda: verdict_for_commit(vcs, TOPIC, COMMIT),
    ):
        with pytest.raises(KnoticaError, match=place) as refused:
            read()
        assert refused.value.code is ErrorCode.RECORD_UNREADABLE
