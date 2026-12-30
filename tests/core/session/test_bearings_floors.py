"""What ``begin`` shows of the floors: on published work, on refused work, and in its text form."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from core.floors.test_recorded_read import TOPIC, WHEN, a_verdict, keep, now, plant, turn
from core.session.test_flight import World
from knotica.cli import work_session
from knotica.core.floors.recorded import (
    ComparedRefusal,
    Fate,
    SwitchState,
    VerdictRecord,
    WorkSubject,
    new_record,
    verdict_record_path,
)
from knotica.core.floors.verdict import Finding, FloorResult, Outcome
from knotica.core.principal import Principal
from knotica.core.session import bearings, flight
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

OWNER = Principal("human", "owner", "cli")


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(template_vault, monkeypatch)


def answer_of(world: World) -> dict[str, Any]:
    return bearings.assemble(LocalFSStore(world.vault), VaultVcs(world.vault), TOPIC, OWNER)


def listed(world: World, kind: str) -> list[dict[str, Any]]:
    return answer_of(world)["bearings"]["work_in_flight"][kind]["items"]


def judged(
    world: World,
    branch: str,
    *,
    outcome: Outcome = Outcome.PASSED,
    switch: SwitchState = "off",
    fate: Fate | None = None,
    later: int = 0,
    findings: int = 0,
) -> VerdictRecord:
    """A record of the commit at ``branch``'s tip, of the wiki as it stands."""
    verdict = dataclasses.replace(a_verdict(outcome, "1"), commit=world.vcs.ref_sha(branch))
    if findings:
        faults = tuple(
            Finding(Outcome.FAILED, f"{TOPIC}/a.md", f"Row {n} was never measured.", "No source.")
            for n in range(findings)
        )
        verdict = dataclasses.replace(verdict, traceability=FloorResult(findings, faults))
    record = new_record(
        verdict,
        WorkSubject(kind="work", work_item="g-002"),
        branch=branch,
        wiki_digest=now(world.vault),
        switch=switch,
        build="0.8.0",
        judged_at=WHEN + timedelta(seconds=later),
        judged_by=OWNER,
    )
    return record if fate is None else record.model_copy(update={"fate": fate})


def refused_at(branch: str, reason: str = "floors_failed") -> ComparedRefusal:
    return ComparedRefusal(
        state="refused", refusal_reason=reason, kept_at=branch, scalar=0.6, baseline_scalar=0.5
    )


def test_refused_work_shows_why_it_was_refused_and_its_first_five_findings(world: World) -> None:
    branch, _at = world.refused("g-002")
    record = judged(
        world, branch, outcome=Outcome.FAILED, findings=7, fate=refused_at(branch), switch="on"
    )
    keep(world.vault, record)

    (item,) = listed(world, "awaiting_rework")

    (failure,) = item["floors_verdict"]["failures"]
    assert (item["reason"], item["refusal_reason"]) == ("refused", "floors_failed")
    assert (item["floors_verdict"]["id"], item["floors_verdict"]["outcome"]) == (
        record.id,
        "failed",
    )
    assert (failure["floor"], failure["total_count"], len(failure["findings"])) == (
        "traceability",
        7,
        5,
    )


def test_refused_work_shows_the_verdict_that_holds_its_ending_and_not_a_later_one(
    world: World,
) -> None:
    branch, _at = world.refused("g-002")
    ended = judged(world, branch, fate=refused_at(branch, "worse"))
    keep(world.vault, ended, judged(world, branch, switch="on", later=60))

    (item,) = listed(world, "awaiting_rework")

    assert (item["floors_verdict"]["id"], item["refusal_reason"]) == (ended.id, "worse")


def test_work_refused_with_no_verdict_on_record_shows_neither(world: World) -> None:
    world.refused("g-002")

    (item,) = listed(world, "awaiting_rework")

    assert (item["refusal_reason"], item["floors_verdict"]) == (None, None)


def test_published_work_shows_the_id_and_outcome_of_its_verdict_alone(world: World) -> None:
    branch, _at = world.published("g-002")
    assert listed(world, "awaiting_gate")[0]["floors_verdict"] is None

    record = judged(world, branch, outcome=Outcome.FAILED)
    keep(world.vault, record)

    (item,) = listed(world, "awaiting_gate")
    assert item["floors_verdict"] == {"id": record.id, "outcome": "failed"}


def test_published_work_shows_the_verdict_of_the_current_switch_not_the_newest(
    world: World,
) -> None:
    branch, _at = world.published("g-002")
    off = judged(world, branch)
    keep(world.vault, off, judged(world, branch, switch="on", later=60))
    turn(world.vault, "off")

    (item,) = listed(world, "awaiting_gate")

    assert item["floors_verdict"]["id"] == off.id


def test_a_record_that_cannot_be_read_costs_its_item_the_verdict_and_nothing_else(
    world: World,
) -> None:
    branch, _at = world.published("g-002")
    record = judged(world, branch)
    plant(world.vault, {verdict_record_path(TOPIC, record.id): "{}"})

    (item,) = listed(world, "awaiting_gate")

    assert (item["work_item"], item["floors_verdict"]) == ("g-002", None)


def test_verdicts_git_cannot_read_leave_the_work_listed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch, _at = world.published("g-002")
    keep(world.vault, judged(world, branch))

    def _fail(*_args: object) -> object:
        raise GitError("no answer")

    monkeypatch.setattr(flight, "read_switches", _fail)

    (item,) = listed(world, "awaiting_gate")

    assert (item["work_item"], item["floors_verdict"]) == ("g-002", None)


def test_the_text_says_under_each_item_what_the_floors_found(world: World) -> None:
    waiting, _at = world.published("g-003")
    refused, _at = world.refused("g-002")
    at_gate = judged(world, waiting, outcome=Outcome.NOT_APPLICABLE)
    ended = judged(
        world, refused, outcome=Outcome.FAILED, findings=7, switch="on", fate=refused_at(refused)
    )
    keep(world.vault, at_gate, ended)

    lines = work_session.render_bearings(answer_of(world), OWNER, "").splitlines()

    assert f"           floors not applicable  {at_gate.id}" in lines
    start = lines.index("           reason: floors failed")
    assert lines[start + 1 : start + 6] == [
        f"           verdict {ended.id}",
        "           traceability: 7 findings, first 5 shown",
        f"             {TOPIC}/a.md",
        "               Row 0 was never measured.",
        "               No source.",
    ]
    assert not any("Row 5" in line for line in lines)
    assert max(len(line) for line in lines) <= 80
