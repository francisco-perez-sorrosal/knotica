"""The assembler: one call gives a topic's recommendation and its eight bearings, each a stated state."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from core.session.test_bearings_parts import SIBLING_MARKER, evidence, gap, goal
from core.session.test_bearings_parts import put_gaps as write_gaps
from core.session.test_bearings_parts import put_goals as write_goals
from core.session.test_flight import World
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gap_classifier import gaps_path
from knotica.core.hot_layer import hot_path
from knotica.core.goals.record import Closed, Goal, NotAnswered
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.progress_journal import PAGE_MIN, journal_path
from knotica.core.records import GapRecord
from knotica.core.session import bearings, health
from knotica.core.session.layer_answers import hot_read_answer, progress_read_answer
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"
EIGHT = ["work_in_flight", "health", "goals", "gaps", "hot", "progress", "commits", "budget"]
STATES = {
    "work_in_flight": {"present", "unreadable"},
    "health": {"checked", "unreadable"},
    "goals": {"absent", "none_approved", "unreadable", "counted"},
    "gaps": {"absent", "present", "unreadable"},
    "hot": {"absent", "present", "unreadable"},
    "progress": {"absent", "present", "unreadable"},
    "commits": {"present", "unreadable"},
    "budget": {"not_tracked"},
}
AGENT = Principal("agent", "claude", "mcp")
PERSON = Principal("human", "owner", "cli")
FAILED = evidence("fail", "2026-12-11T10:00:00Z")
PASSED = evidence("pass", "2026-12-10T10:00:00Z")


def assembled(vault: Path, principal: Principal = AGENT) -> dict[str, Any]:
    return bearings.assemble(LocalFSStore(vault), VaultVcs(vault), TOPIC, principal)


def bearing(vault: Path, name: str, principal: Principal = AGENT) -> dict[str, Any]:
    return assembled(vault, principal)["bearings"][name]


def recommended(vault: Path, kind: PrincipalKind = "agent") -> dict[str, Any]:
    return assembled(vault, Principal(kind, "someone", "mcp"))["recommendation"]


def commit_all(vault: Path, subject: str = "Set the topic's records") -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", subject)


def a_gap(gap_id: str, *, detected_at: str = "2026-12-01T00:00:00Z") -> GapRecord:
    return gap(gap_id, origin="reported", detected_at=detected_at)


def put_goals(vault: Path, *goals: Goal) -> None:
    write_goals(vault, *goals)
    commit_all(vault)


def put_gaps(vault: Path, *records: GapRecord) -> None:
    write_gaps(vault, *records)
    commit_all(vault)


def put_hot_layer(vault: Path, text: str) -> None:
    target = vault / hot_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    commit_all(vault)


def tracked_state(vault: Path) -> tuple[str, str, str]:
    """What "writes nothing" means: the refs, the checked-out ref and what git says is changed."""
    return (
        run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
        run_git(vault, "symbolic-ref", "-q", "HEAD"),
        run_git(vault, "status", "--porcelain=v1", "--ignored"),
    )


def all_keys(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from all_keys(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from all_keys(inner)


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(template_vault, monkeypatch)


# --- the shape of the answer ----------------------------------------------------------------


def test_the_answer_holds_the_recommendation_then_exactly_the_eight_bearings_in_order(
    vault: Path,
) -> None:
    answer = assembled(vault)

    assert list(answer) == ["topic", "recommendation", "bearings"]
    assert answer["topic"] == TOPIC
    assert list(answer["bearings"]) == EIGHT


def test_a_topic_with_no_records_states_every_bearings_empty_state(vault: Path) -> None:
    answer = assembled(vault)
    held = answer["bearings"]

    assert answer["recommendation"]["kind"] == "nothing"
    assert (held["goals"]["state"], held["hot"]["state"], held["progress"]["state"]) == (
        "absent",
        "absent",
        "absent",
    )
    assert held["gaps"] == {
        "state": "absent",
        "measured": 0,
        "reported": 0,
        "retracted": 0,
        "open_total": 0,
        "answered_in_vault": 0,
        "items": [],
        "has_more": False,
    }
    assert held["work_in_flight"] == {
        "state": "present",
        "open_claims": {"total_count": 0, "has_more": False, "items": []},
        "awaiting_gate": {"total_count": 0, "has_more": False, "items": []},
        "awaiting_rework": {"total_count": 0, "has_more": False, "items": []},
    }
    assert (held["health"]["state"], held["health"]["failing"]) == ("checked", 0)
    assert [check["check"] for check in held["health"]["checks"]] == [
        check.value for check in health.CheckId
    ]


def test_the_budget_states_one_runs_ceilings_as_facts_and_no_amount_left(vault: Path) -> None:
    budget = bearing(vault, "budget")

    assert budget["state"] == "not_tracked"
    assert [(entry["scope"], set(entry)) for entry in budget["ceilings"]] == [
        ("evaluation_run", {"scope", "max_tokens", "max_usd"})
    ]
    forbidden = ("remaining", "left", "spent", "balance")
    assert not [key for key in all_keys(budget) if any(word in key for word in forbidden)]


def test_the_hot_layer_and_the_journal_are_the_two_reads_answers_without_a_routing_hint(
    vault: Path,
) -> None:
    store = LocalFSStore(vault)
    put_hot_layer(vault, "Keep the bearings short.\n")

    held = assembled(vault)["bearings"]

    assert held["hot"] == hot_read_answer(store, TOPIC)
    assert held["progress"] == progress_read_answer(store, TOPIC, 5, "")
    assert "next_stage" not in set(all_keys(assembled(vault)))


def test_the_answer_is_plain_json_and_a_second_call_on_an_unchanged_vault_equals_it(
    vault: Path, world: World
) -> None:
    world.claim("g-001", commits=1)
    world.published("g-002")
    put_goals(vault, goal(1, last_check=FAILED))
    put_gaps(vault, a_gap("gap-a"))

    first = assembled(vault)

    assert json.loads(json.dumps(first)) == first
    assert assembled(vault) == first


def test_asking_changes_no_ref_no_file_and_no_checkout(vault: Path, world: World) -> None:
    world.claim("g-001", commits=2)
    world.refused("g-003")
    put_goals(vault, goal(1))
    (vault / TOPIC / "new-page.md").write_text("An uncommitted page.\n", encoding="utf-8")
    before = tracked_state(vault)

    assembled(vault)

    assert tracked_state(vault) == before


def test_a_topic_the_vault_does_not_hold_is_refused_not_answered(vault: Path) -> None:
    with pytest.raises(KnoticaError) as refused:
        bearings.assemble(LocalFSStore(vault), VaultVcs(vault), "no-such-topic", AGENT)

    assert refused.value.code is ErrorCode.TOPIC_NOT_FOUND


# --- a state in every bearing, whatever is damaged ------------------------------------------


def damage_journal(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (vault / journal_path(TOPIC)).write_bytes(b"\xff\xfe not utf-8")
    commit_all(vault)


def damage_goals(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = vault / TOPIC / ".knotica" / "goals.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{not json", encoding="utf-8")
    commit_all(vault)


def damage_gaps(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = vault / gaps_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"\xff\xfe not utf-8")
    commit_all(vault)


def damage_the_log(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: VaultVcs, paths: object, limit: int) -> list[object]:
        raise GitError("the log cannot be read")

    monkeypatch.setattr(VaultVcs, "topic_log", refuse)


def damage_the_branches(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> object:
        raise GitError("the branches cannot be read")

    # The lists read one topic's heads and the counts read every head at once: both fail.
    monkeypatch.setattr(VaultVcs, "list_branch_tips", refuse)
    monkeypatch.setattr(VaultVcs, "timed_branch_tips", refuse)


def damage_the_checkout(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> object:
        raise GitError("the checkout cannot be read")

    monkeypatch.setattr(health, "checkout_facts", refuse)


DAMAGE: dict[str, tuple[Callable[[Path, pytest.MonkeyPatch], None], tuple[str, ...]]] = {
    "journal": (damage_journal, ("progress",)),
    "goals": (damage_goals, ("goals",)),
    "gaps": (damage_gaps, ("gaps", "health")),
    "log": (damage_the_log, ("commits",)),
    "branches": (damage_the_branches, ("work_in_flight", "health")),
    "checkout": (damage_the_checkout, ("health",)),
}


@pytest.mark.parametrize("damage", sorted(DAMAGE))
def test_a_source_that_cannot_be_read_makes_its_own_bearing_unreadable_and_no_other(
    damage: str, vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put_hot_layer(vault, "A layer.\n")
    put_gaps(vault, a_gap("gap-a"))
    readable = assembled(vault)["bearings"]
    damaged, lost = DAMAGE[damage]

    damaged(vault, monkeypatch)
    answer = assembled(vault)["bearings"]

    assert list(answer) == EIGHT
    assert {name for name in EIGHT if answer[name]["state"] == "unreadable"} == set(lost)
    assert all(answer[name]["reason"] for name in lost)
    for name in set(EIGHT) - set(lost) - {"commits", "health"}:
        assert answer[name] == readable[name], name
    assert all(answer[name]["state"] in STATES[name] for name in EIGHT)


def test_an_unreadable_journal_still_fails_its_own_health_check(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    damage_journal(vault, monkeypatch)

    held = assembled(vault)["bearings"]

    failing = [check["check"] for check in held["health"]["checks"] if check["state"] == "failing"]
    assert failing == ["journal_unreadable"]
    assert held["progress"] == {"topic": TOPIC, "state": "unreadable", "reason": "not_utf8"}


def test_health_that_cannot_be_read_has_a_reason_and_no_checks(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    damage_the_checkout(vault, monkeypatch)

    answer = assembled(vault)

    wire = answer["bearings"]["health"]
    assert set(wire) == {"state", "reason"}
    assert wire["reason"].startswith("off_default_branch: ")
    assert answer["recommendation"]["kind"] == "nothing"


# --- the health on the wire -----------------------------------------------------------------


def test_a_failing_check_carries_what_clears_it_and_its_count_and_paths_where_it_has_them(
    vault: Path,
) -> None:
    for number in range(12):
        (vault / TOPIC / f"new-{number:02d}.md").write_text("Uncommitted.\n", encoding="utf-8")

    wire = bearing(vault, "health")

    assert wire["failing"] == 1
    failing = next(check for check in wire["checks"] if check["state"] == "failing")
    assert failing["check"] == "uncommitted_changes"
    assert failing["cleared_by"] == "anyone"
    assert failing["count"] == 12
    assert failing["paths"] == [f"{TOPIC}/new-{number:02d}.md" for number in range(10)]
    assert failing["message"] and failing["fix"]
    ok = next(check for check in wire["checks"] if check["state"] == "ok")
    assert set(ok) == {"check", "state"}


# --- the work in flight on the wire ---------------------------------------------------------


def test_each_kind_of_work_lists_its_items_with_the_fields_of_its_affordance(
    world: World,
) -> None:
    claimed_at = world.claim("g-001", commits=2)
    world.claim("g-002")
    published, published_at = world.published("g-003")
    refused, refused_at = world.refused("g-004")
    failed, _ = world.failed("g-005")

    wire = bearing(world.vault, "work_in_flight")

    assert [(item["work_item"], item["commits"]) for item in wire["open_claims"]["items"]] == [
        ("g-002", 0),
        ("g-001", 2),
    ]
    held = wire["open_claims"]["items"][1]
    assert held["candidate"] == "work/claim/agentic-systems/g-001"
    assert held["holder"] == {"kind": "agent", "id": "claude"}
    assert held["last_commit_at"] == claimed_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    empty = wire["open_claims"]["items"][0]
    assert (empty["holder"], empty["last_commit_at"]) == (None, None)
    assert wire["awaiting_gate"]["items"] == [
        {
            "work_item": "g-003",
            "branch": published,
            "last_commit_at": published_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "floors_verdict": None,
        }
    ]
    assert {(item["work_item"], item["reason"]) for item in wire["awaiting_rework"]["items"]} == {
        ("g-004", "refused"),
        ("g-005", "evaluation_failed"),
    }
    assert {item["branch"] for item in wire["awaiting_rework"]["items"]} == {refused, failed}
    assert refused_at is not None


def test_a_kind_lists_twenty_items_and_counts_them_all(world: World) -> None:
    for number in range(23):
        world.claim(f"item-{number:02d}")

    wire = bearing(world.vault, "work_in_flight")["open_claims"]

    assert (len(wire["items"]), wire["total_count"], wire["has_more"]) == (20, 23, True)


# --- the goals and gaps on the wire ---------------------------------------------------------


def test_a_goal_is_listed_by_allow_list_and_a_closed_goals_sibling_is_nowhere_in_the_answer(
    vault: Path,
) -> None:
    closed = goal(1, last_check=FAILED, closed=True)
    assert isinstance(closed.check.closure, Closed) and isinstance(
        closed.check.closure.sibling_check, NotAnswered
    )
    put_goals(vault, closed, goal(2, last_check=FAILED), goal(3, passing=True, last_check=PASSED))

    answer = assembled(vault)

    wire = answer["bearings"]["goals"]
    assert (wire["state"], wire["passing"], wire["total"], wire["failing"]) == ("counted", 1, 3, 2)
    assert [set(item) for item in wire["items"]] == [
        {"id", "rank", "question", "checks_run", "last_check"}
    ] * 2
    assert wire["items"][0]["last_check"] == {"verdict": "fail", "at": "2026-12-11T10:00:00Z"}
    assert wire["items"][1]["last_check"]["verdict"] == "fail"
    assert SIBLING_MARKER not in json.dumps(answer)
    assert "sibling" not in set(all_keys(answer))


def test_a_goal_that_has_no_check_yet_lists_a_null_last_check(vault: Path) -> None:
    put_goals(vault, goal(1))

    assert bearing(vault, "goals")["items"][0]["last_check"] is None


def test_open_gaps_are_listed_with_the_counts_of_the_record(vault: Path) -> None:
    put_gaps(vault, a_gap("gap-a"), a_gap("gap-b", detected_at="2026-12-05T00:00:00Z"))

    wire = bearing(vault, "gaps")

    assert (wire["state"], wire["reported"], wire["open_total"], wire["has_more"]) == (
        "present",
        2,
        2,
        False,
    )
    assert [item["gap_id"] for item in wire["items"]] == ["gap-b", "gap-a"]
    assert set(wire["items"][0]) == {"gap_id", "origin", "question", "detected_at"}


def test_the_commits_are_listed_newest_first_with_a_principal_or_null(vault: Path) -> None:
    page = vault / TOPIC / "newest.md"
    page.write_text("A page.\n", encoding="utf-8")
    run_git(vault, "add", str(page))
    run_git(vault, "commit", "-q", "-m", "A page of the topic")

    wire = bearing(vault, "commits")

    assert wire["state"] == "present"
    newest = wire["items"][0]
    assert set(newest) == {"commit", "at", "subject", "principal"}
    assert (newest["subject"], newest["principal"]) == ("A page of the topic", None)
    assert len(newest["commit"]) == 40
    assert newest["at"].endswith("Z")
    assert "total_count" not in wire


# --- the one recommendation -----------------------------------------------------------------


def test_an_open_claim_is_recommended_ahead_of_a_failing_check_goal_and_gap(
    vault: Path, world: World
) -> None:
    world.claim("older", commits=1)
    world.claim("newer", commits=1)
    put_goals(vault, goal(1))
    put_gaps(vault, a_gap("gap-a"))
    (vault / TOPIC / "dirty.md").write_text("Uncommitted.\n", encoding="utf-8")

    wire = recommended(vault)

    assert wire["kind"] == "open_claim"
    assert (wire["work_item"], wire["candidate"]) == ("older", "work/claim/agentic-systems/older")
    assert wire["judged_for"] == "agent"
    assert wire["why"]


def test_a_failing_check_the_caller_may_clear_is_recommended_ahead_of_a_goal(
    vault: Path,
) -> None:
    put_goals(vault, goal(1))
    (vault / TOPIC / "dirty.md").write_text("Uncommitted.\n", encoding="utf-8")

    wire = recommended(vault)

    assert (wire["kind"], wire["check"], wire["judged_for"]) == (
        "check",
        "uncommitted_changes",
        "agent",
    )


def raise_the_writer_floor(vault: Path) -> None:
    above = 10_000
    (vault / ".knotica").mkdir(exist_ok=True)
    (vault / ".knotica" / "format.json").write_text(
        json.dumps({"writer_floor": above}), encoding="utf-8"
    )
    run_git(vault, "add", ".knotica/format.json")
    run_git(vault, "commit", "-q", "-m", "raise the floor")


def test_a_check_only_a_person_clears_is_recommended_to_a_person_and_never_to_an_agent(
    vault: Path,
) -> None:
    raise_the_writer_floor(vault)
    put_goals(vault, goal(1))

    for_person = recommended(vault, "human")
    for_agent = recommended(vault, "agent")

    assert (for_person["kind"], for_person["check"]) == ("check", "below_writer_floor")
    assert for_agent["kind"] == "goal"
    assert "below_writer_floor" not in json.dumps(for_agent)


def test_the_first_failing_goal_not_in_flight_is_recommended_with_its_question_and_citations(
    vault: Path, world: World
) -> None:
    put_goals(vault, goal(1), goal(2), goal(3))
    world.published("g-001")

    wire = recommended(vault)

    assert wire["kind"] == "goal"
    assert wire["work_item"] == "g-002"
    assert wire["question"] == "What does the workflow memory store, case 2?"
    assert wire["must_cite"] == ["wang2024awm"]


def test_a_free_goal_beyond_the_ten_listed_is_still_recommended_when_the_first_ten_are_held(
    vault: Path, world: World
) -> None:
    put_goals(vault, *(goal(number) for number in range(1, 13)))
    for number in range(1, 11):
        world.published(f"g-{number:03d}")

    answer = assembled(vault)

    listed = [item["id"] for item in answer["bearings"]["goals"]["items"]]
    assert answer["recommendation"]["work_item"] == "g-011"
    assert listed == [f"g-{number:03d}" for number in range(1, 11)]


def test_the_first_open_gap_not_in_flight_is_recommended_when_no_goal_is_free(
    vault: Path, world: World
) -> None:
    put_gaps(
        vault,
        a_gap("gap-old", detected_at="2026-12-01T00:00:00Z"),
        a_gap("gap-new", detected_at="2026-12-09T00:00:00Z"),
    )
    world.published("gap-new")

    wire = recommended(vault)

    assert (wire["kind"], wire["work_item"], wire["origin"]) == ("gap", "gap-old", "reported")
    assert wire["question"] == "What does gap-old lack?"


def test_a_recommendation_is_judged_for_the_caller_it_was_asked_by(vault: Path) -> None:
    put_goals(vault, goal(1))

    kinds = {kind: recommended(vault, kind)["judged_for"] for kind in ("human", "agent", "gate")}

    assert kinds == {"human": "human", "agent": "agent", "gate": "gate"}


def test_the_answer_reads_no_page_body_and_gives_no_page_text_of_its_own(vault: Path) -> None:
    page = vault / TOPIC / "secret-page.md"
    page.write_text("A body that no bearing quotes.\n", encoding="utf-8")
    run_git(vault, "add", str(page))
    run_git(vault, "commit", "-q", "-m", "Add a page")

    assert "A body that no bearing quotes" not in json.dumps(assembled(vault))
    assert PAGE_MIN == 1
