"""The verdicts' read: the list and its pages, one verdict in full, the audit list, and which of
a candidate's verdicts stands."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    Fate,
    MergedFate,
    SourceSubject,
    Subject,
    SwitchState,
    VerdictRecord,
    WorkSubject,
    floors_shown,
    new_record,
    read_answer,
    read_request,
    verdict_record_path,
)
from knotica.core.floors.switch import floors_switch_path
from knotica.core.floors.verdict import (
    RULES_VERSION,
    Finding,
    FloorResult,
    Outcome,
    Sizes,
    Verdict,
)
from knotica.core.principal import Principal
from knotica.core.trial_merge import wiki_digest
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
WORK = WorkSubject(kind="work", work_item="g-002")
WHEN = datetime(2026, 12, 29, 10, 4, 11, tzinfo=UTC)
AN_EARLIER_WIKI = "e" * 64
A_REFUSAL = ComparedRefusal(
    state="refused",
    refusal_reason="floors_failed",
    kept_at="work/refused/g-002",
    scalar=0.61,
    baseline_scalar=0.58,
)
A_MERGE = MergedFate(state="merged", scalar=0.61, baseline_scalar=0.58)


def a_verdict(outcome: Outcome, commit: str, *, rules: int = RULES_VERSION) -> Verdict:
    findings = ()
    if outcome in (Outcome.FAILED, Outcome.DOUBTFUL):
        findings = (Finding(outcome, f"{TOPIC}/a.md", "Nobody measured this.", "No source."),)
    nothing = FloorResult(0)
    return Verdict(
        topic=TOPIC,
        commit=commit * 40,
        base="b" * 40,
        traceability=FloorResult(0 if outcome is Outcome.NOT_APPLICABLE else 1, findings),
        quotations=nothing,
        structure=nothing,
        source_preservation=nothing,
        sizes=Sizes((), None, None),
        rules_version=rules,
    )


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


def now(vault: Path) -> str:
    vcs = VaultVcs(vault)
    return wiki_digest(vcs, vcs.ref_sha(vcs.default_ref()))


def judged(
    vault: Path,
    later: int = 0,
    *,
    commit: str = "1",
    outcome: Outcome = Outcome.PASSED,
    switch: SwitchState = "off",
    wiki: str | None = None,
    fate: Fate | None = None,
    rules: int = RULES_VERSION,
    subject: Subject = WORK,
) -> VerdictRecord:
    """A record made ``later`` seconds after the first, of the wiki as it stands unless told."""
    record = new_record(
        a_verdict(outcome, commit, rules=rules),
        subject,
        branch="loop/c/agentic-systems/work-1",
        wiki_digest=wiki or now(vault),
        switch=switch,
        build="0.8.0",
        judged_at=WHEN + timedelta(seconds=later),
        judged_by=Principal("human", "owner", "cli"),
    )
    return record if fate is None else record.model_copy(update={"fate": fate})


def plant(vault: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        (vault / relative).parent.mkdir(parents=True, exist_ok=True)
        (vault / relative).write_text(content, encoding="utf-8")
    run_git(vault, "add", "-f", "--", *files)
    run_git(vault, "commit", "-qm", "test: planted")


def keep(vault: Path, *records: VerdictRecord) -> None:
    plant(
        vault,
        {verdict_record_path(TOPIC, one.id): one.model_dump_json() for one in records},
    )


def turn(vault: Path, state: str) -> None:
    plant(vault, {floors_switch_path(TOPIC): json.dumps({"schema_version": 1, "state": state})})


def read(vault: Path, **asked: Any) -> dict[str, Any]:
    return read_answer(LocalFSStore(vault), vault, topic=TOPIC, request=read_request(**asked))


def replaced_by(vault: Path) -> dict[str, str | None]:
    return {row["id"]: row["superseded_by"] for row in read(vault)["items"]}


def refused(code: ErrorCode, vault: Path, **asked: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refusal:
        read(vault, **asked)
    assert refusal.value.code is code
    return refusal.value


# --- the list --------------------------------------------------------------------------------------


def test_the_list_is_newest_first_and_each_row_says_what_was_judged(vault: Path) -> None:
    source = SourceSubject(kind="source", suggestion_id="s-007")
    first = judged(vault, outcome=Outcome.FAILED, fate=A_REFUSAL)
    second = judged(vault, 1, commit="2", subject=source)
    keep(vault, first, second)

    answer = read(vault)

    assert (answer["topic"], answer["total_count"], answer["skipped"]) == (TOPIC, 2, 0)
    assert (answer["has_more"], answer["next_cursor"]) == (False, None)
    assert answer["floors"] == {
        "switch": "off",
        "verdicts": {
            "state": "counted",
            "total": 2,
            "failed": 1,
            "doubtful": 0,
            "passed": 1,
            "not_applicable": 0,
        },
    }
    assert answer["items"] == [
        {
            "id": second.id,
            "kind": "source",
            "suggestion_id": "s-007",
            "commit": "2" * 40,
            "judged_at": "2026-12-29T10:04:12Z",
            "outcome": "passed",
            "failed_floors": [],
            "switch": "off",
            "result": {"state": "waiting"},
            "superseded_by": None,
        },
        {
            "id": first.id,
            "kind": "work",
            "work_item": "g-002",
            "commit": "1" * 40,
            "judged_at": "2026-12-29T10:04:11Z",
            "outcome": "failed",
            "failed_floors": ["traceability"],
            "switch": "off",
            "result": {
                "state": "refused",
                "refusal_reason": "floors_failed",
                "kept_at": "work/refused/g-002",
                "scalar": 0.61,
                "baseline_scalar": 0.58,
            },
            "superseded_by": None,
        },
    ]


def test_a_topic_never_judged_lists_nothing_and_counts_zeros(vault: Path) -> None:
    answer = read(vault)

    assert (answer["items"], answer["total_count"]) == ([], 0)
    assert answer["floors"]["verdicts"]["total"] == 0


def test_one_outcome_is_kept_and_the_counts_stay_those_of_the_topic(vault: Path) -> None:
    faulty = judged(vault, outcome=Outcome.FAILED)
    keep(vault, faulty, judged(vault, 1, commit="2"))

    answer = read(vault, outcome="failed")

    assert [row["id"] for row in answer["items"]] == [faulty.id]
    assert (answer["total_count"], answer["floors"]["verdicts"]["total"]) == (1, 2)


def test_the_pages_follow_a_cursor_that_stays_good_when_newer_ones_are_recorded(
    vault: Path,
) -> None:
    records = [judged(vault, n, commit=str(n)) for n in range(1, 4)]
    keep(vault, *records)

    first = read(vault, limit=2)
    keep(vault, judged(vault, 9, commit="9"))
    second = read(vault, limit=2, cursor=first["next_cursor"])

    assert (first["has_more"], second["has_more"]) == (True, False)
    assert [row["id"] for row in first["items"] + second["items"]] == [
        one.id for one in reversed(records)
    ]


def test_a_cursor_of_another_filter_or_of_no_list_is_refused(vault: Path) -> None:
    keep(vault, judged(vault), judged(vault, 1, commit="2"))
    cursor = read(vault, limit=1)["next_cursor"]

    refused(ErrorCode.INVALID_CURSOR, vault, cursor=cursor, outcome="passed")
    refused(ErrorCode.INVALID_CURSOR, vault, cursor="no cursor at all")


@pytest.mark.parametrize(
    "asked",
    [
        {"verdict_id": "a", "seed": "7"},
        {"verdict_id": "a", "outcome": "failed"},
        {"seed": "7", "cursor": "c"},
        {"outcome": "look"},
        {"limit": 0},
        {"limit": 51},
    ],
    ids=["id-seed", "id-outcome", "seed-cursor", "outcome", "limit-0", "limit-51"],
)
def test_two_forms_at_once_or_a_value_outside_its_range_is_refused(asked: dict) -> None:
    with pytest.raises(KnoticaError) as refusal:
        read_request(**asked)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT


def test_a_damaged_record_is_skipped_and_the_counts_read_unknown(vault: Path) -> None:
    sound = judged(vault)
    keep(vault, sound)
    plant(vault, {verdict_record_path(TOPIC, "damaged"): "{}"})

    answer = read(vault)

    assert [row["id"] for row in answer["items"]] == [sound.id]
    assert answer["skipped"] == 1
    assert answer["floors"]["verdicts"] == {"state": "unreadable", "reason": "malformed"}


def test_counts_that_git_cannot_give_read_as_unknown() -> None:
    assert floors_shown("on", None) == {
        "switch": "on",
        "verdicts": {"state": "unreadable", "reason": "read_failed"},
    }


def test_a_topic_the_default_branch_does_not_hold_is_refused(vault: Path) -> None:
    with pytest.raises(KnoticaError) as refusal:
        read_answer(LocalFSStore(vault), vault, topic="no-such-topic", request=read_request())

    assert refusal.value.code is ErrorCode.TOPIC_NOT_FOUND


# --- one verdict in full ----------------------------------------------------------------------------


def test_one_verdict_is_given_in_full_with_what_its_row_says(vault: Path) -> None:
    record = judged(vault, outcome=Outcome.FAILED)
    keep(vault, record)

    answer = read(vault, verdict_id=record.id)

    shown = answer["verdict"]
    assert (answer["topic"], shown["id"]) == (TOPIC, record.id)
    assert (shown["base"], shown["rules_version"]) == ("b" * 40, RULES_VERSION)
    assert shown["floors"]["traceability"]["findings"][0]["about"] == "Nobody measured this."
    assert (shown["kind"], shown["work_item"], shown["switch"]) == ("work", "g-002", "off")
    assert (shown["branch"], shown["build"]) == ("loop/c/agentic-systems/work-1", "0.8.0")
    assert shown["judged_by"] == {"kind": "human", "id": "owner", "surface": "cli"}
    assert (shown["result"], shown["superseded_by"]) == ({"state": "waiting"}, None)
    assert "failed_floors" not in shown and "default_tip" not in shown


def test_an_id_that_names_no_record_says_to_read_the_list(vault: Path) -> None:
    refusal = refused(ErrorCode.INVALID_ARGUMENT, vault, verdict_id=f"{TOPIC}.000000000000")

    assert "list" in refusal.fix and "replay" in refusal.fix


def test_a_named_record_that_cannot_be_read_is_refused_by_name(vault: Path) -> None:
    plant(vault, {verdict_record_path(TOPIC, "damaged"): "{}"})

    refused(ErrorCode.RECORD_UNREADABLE, vault, verdict_id="damaged")


# --- which verdict of a candidate stands -----------------------------------------------------------


def test_a_later_verdict_replaces_the_earlier_one(vault: Path) -> None:
    waited = judged(vault, outcome=Outcome.FAILED)
    refusal = judged(vault, 1, outcome=Outcome.FAILED, switch="on", fate=A_REFUSAL)
    keep(vault, waited, refusal)
    turn(vault, "on")

    assert replaced_by(vault) == {refusal.id: None, waited.id: refusal.id}


def test_after_the_switch_went_back_the_verdict_of_the_current_inputs_stands(
    vault: Path,
) -> None:
    first = judged(vault)
    under_on = judged(vault, 1, switch="on")
    keep(vault, first, under_on)

    assert replaced_by(vault) == {under_on.id: first.id, first.id: None}


def test_an_ending_given_to_a_later_verdict_outlasts_the_switch_going_back(vault: Path) -> None:
    waited = judged(vault)
    refusal = judged(vault, 1, outcome=Outcome.FAILED, switch="on", fate=A_REFUSAL)
    keep(vault, waited, refusal)

    assert replaced_by(vault) == {refusal.id: None, waited.id: refusal.id}


def test_the_verdict_a_candidate_was_merged_under_stands_after_the_wiki_moved(
    vault: Path,
) -> None:
    merged = judged(vault, wiki=AN_EARLIER_WIKI, fate=A_MERGE)
    under_on = judged(vault, 1, switch="on", wiki=AN_EARLIER_WIKI)
    keep(vault, merged, under_on)

    assert replaced_by(vault) == {under_on.id: merged.id, merged.id: None}


def test_with_no_verdict_of_the_current_inputs_the_newest_stands(vault: Path) -> None:
    older = judged(vault, wiki=AN_EARLIER_WIKI)
    newer = judged(vault, 1, wiki="f" * 64)
    keep(vault, older, newer)

    assert replaced_by(vault) == {newer.id: None, older.id: newer.id}


# --- the audit list ---------------------------------------------------------------------------------


def audit(vault: Path) -> dict[str, Any]:
    return read(vault, seed="7")["audit"]


def test_the_audit_takes_each_candidate_once_and_a_failed_verdict_over_a_later_sound_one(
    vault: Path,
) -> None:
    failed = judged(vault, outcome=Outcome.FAILED, wiki=AN_EARLIER_WIKI)
    sound_later = judged(vault, 1)
    standing = judged(vault, 2, commit="2")
    newer_but_not_standing = judged(vault, 3, commit="2", switch="on", outcome=Outcome.DOUBTFUL)
    keep(vault, failed, sound_later, standing, newer_but_not_standing)

    assert audit(vault) == {"seed": "7", "failed": [failed.id], "passed": [standing.id]}


def test_the_audit_reads_the_records_of_the_current_rules_alone(vault: Path) -> None:
    keep(vault, judged(vault, outcome=Outcome.FAILED, rules=RULES_VERSION - 1))
    current = judged(vault, 1, commit="2", outcome=Outcome.FAILED)
    keep(vault, current)

    answer = read(vault, seed="7")

    assert answer["audit"] == {"seed": "7", "failed": [current.id], "passed": []}
    assert (answer["topic"], answer["floors"]["verdicts"]["failed"]) == (TOPIC, 2)


def test_of_two_failed_verdicts_of_a_candidate_the_newer_is_drawn(vault: Path) -> None:
    older = judged(vault, outcome=Outcome.FAILED, wiki=AN_EARLIER_WIKI)
    newer = judged(vault, 1, outcome=Outcome.FAILED)
    keep(vault, older, newer)

    assert audit(vault)["failed"] == [newer.id]
