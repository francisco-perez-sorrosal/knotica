"""Acceptance: drafting and approving a topic's charter and goal list.

``goals.charter`` answers a dry-run (its default) with ``problems``, ``rules``, ``draft``,
``changes``, ``goals_after`` and ``would_commit``, writing nothing, waiting on no lock and
asking no model; an apply with the same arguments writes exactly the draft, as one commit
on the default branch naming the caller and the operation ``goals-approve``, or refuses
``INVALID_ARGUMENT`` while any problem stands. A goal keeps its ``id`` and its meaning across
revisions; every limit of a charter and a goal is checked at its edges.
"""

from __future__ import annotations

import random
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from drivers.access_calls import vault_lock_held
from drivers.control_center import footprint
from drivers.goals_world import (
    CHARTER_RECORD,
    GOAL_ID,
    GOALS_RECORD,
    STORED_SOURCE,
    FailingModel,
    a_charter,
    a_goal,
    answer,
    approve,
    call,
    changed_paths,
    charter_call,
    commits_after,
    default_branch,
    first_approval,
    goal_number,
    head,
    items_by_id,
    kept,
    model_replaced,
    problem_kinds,
    read_goals,
    refusal,
    stored_bytes,
    store_sources,
    trailers,
)

DRY_RUN_FIELDS = {"problems", "rules", "draft", "changes", "goals_after", "would_commit"}
DRAFTED_FIELDS = ("summary", "covers", "leaves_out", "owner_words", "goal_list", "retire")


# --- the dry-run -----------------------------------------------------------------------


def test_an_empty_dry_run_teaches_the_rules_and_asks_for_a_charter(
    vault_config: Path, template_vault: Path
) -> None:
    dry = answer(charter_call("dry-run"))

    assert DRY_RUN_FIELDS <= set(dry), sorted(dry)
    assert all(
        isinstance(dry["rules"].get(name), str) and dry["rules"][name].strip()
        for name in DRAFTED_FIELDS
    ), dry["rules"]
    assert "charter_required" in problem_kinds(dry)


def test_a_dry_run_is_the_default_mode_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    dry = answer(charter_call("dry-run", goal_list=[a_goal(1)], charter=a_charter()))
    defaulted = answer(call("goals", "charter", goal_list=[a_goal(1)], charter=a_charter()))

    assert dry["problems"] == [] and dry["would_commit"] is True, dry
    assert defaulted["draft"] == dry["draft"], "an omitted mode must be a dry-run"
    assert footprint(template_vault) == before


def test_a_dry_run_waits_on_no_lock_and_asks_no_model(
    vault_config: Path, template_vault: Path
) -> None:
    with model_replaced(FailingModel()) as model, vault_lock_held(template_vault):
        dry = answer(charter_call("dry-run", goal_list=[a_goal(1)], charter=a_charter()))

    assert dry["problems"] == [], dry
    assert model.requests == 0


@pytest.mark.parametrize("seed", range(6))
def test_an_apply_writes_exactly_the_draft_its_dry_run_showed(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    store_sources("alpha2021memo", "beta2022trace")
    charter, goals = _generated_draft(random.Random(seed))
    dry = answer(charter_call("dry-run", goal_list=goals, charter=charter))

    applied = answer(charter_call("apply", goal_list=goals, charter=charter))
    read = read_goals()

    drafted = [
        (goal_number(g["id"]), g["question"], g["must_cite"]) for g in dry["draft"]["goal_list"]
    ]
    assert [(i["id"], i["question"], i["must_cite"]) for i in read["items"]] == drafted
    assert {k: read["charter"][k] for k in charter} == {
        k: dry["draft"]["charter"][k] for k in charter
    }
    assert _ids_normalized(applied["draft"]) == _ids_normalized(dry["draft"])


def _generated_draft(rng: random.Random) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    keys = [STORED_SOURCE, "alpha2021memo", "beta2022trace"]
    charter = a_charter(
        summary="Summary " + "x" * rng.randint(1, 900),
        covers=[f"area {n}" for n in range(rng.randint(1, 12))],
        leaves_out=[f"elsewhere {n}" for n in range(rng.randint(0, 12))],
    )
    goals = [
        a_goal(n, must_cite=rng.sample(keys, rng.randint(1, len(keys))))
        for n in rng.sample(range(1, 400), rng.randint(1, 8))
    ]
    return charter, goals


def _ids_normalized(draft: dict[str, Any]) -> dict[str, Any]:
    goals = [{**g, "id": goal_number(g["id"])} for g in draft["goal_list"]]
    return {**draft, "goal_list": goals}


# --- the apply -------------------------------------------------------------------------


def test_an_apply_commits_the_charter_and_the_goals_together_naming_the_caller(
    vault_config: Path, template_vault: Path
) -> None:
    before = head(template_vault)

    applied = approve([a_goal(1), a_goal(2)], charter=a_charter())

    made = commits_after(template_vault, before)
    assert len(made) == 1 and applied["commit"] == made[0], (made, applied)
    assert {GOALS_RECORD, CHARTER_RECORD} <= changed_paths(template_vault, made[0])
    stamp = trailers(template_vault, made[0])
    assert stamp["Knotica-Operation"] == "goals-approve"
    assert stamp["Knotica-Principal-Kind"] == "human"
    assert default_branch(template_vault) in ("main", "master")


def test_an_unchanged_draft_answers_not_committed_and_makes_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    by_id = first_approval(2)
    before = head(template_vault)

    again = answer(charter_call("apply", goal_list=[kept(i, d) for i, d in by_id.items()]))

    assert again["committed"] is False
    assert head(template_vault) == before


def test_an_apply_with_problems_is_refused_naming_the_first_and_their_count(
    vault_config: Path, template_vault: Path
) -> None:
    bad = [a_goal(1, must_cite=["nowhere2099"]), a_goal(2, question="short")]
    dry = answer(charter_call("dry-run", goal_list=bad, charter=a_charter()))
    before = footprint(template_vault)

    error = refusal(charter_call("apply", goal_list=bad, charter=a_charter()))

    assert error.get("code") == "INVALID_ARGUMENT", error
    assert str(len(dry["problems"])) in error["message"], error
    assert dry["problems"][0]["message"] in error["message"], error
    assert footprint(template_vault) == before


def test_a_first_apply_without_a_charter_is_refused_as_charter_required(
    vault_config: Path, template_vault: Path
) -> None:
    dry = answer(charter_call("dry-run", goal_list=[a_goal(1)]))

    assert "charter_required" in problem_kinds(dry)
    assert refusal(charter_call("apply", goal_list=[a_goal(1)])).get("code") == "INVALID_ARGUMENT"
    assert stored_bytes(template_vault, GOALS_RECORD) is None


def test_an_omitted_charter_keeps_the_stored_one_byte_for_byte(
    vault_config: Path, template_vault: Path
) -> None:
    by_id = first_approval(1)
    charter_before = stored_bytes(template_vault, CHARTER_RECORD)

    approve([*(kept(i, d) for i, d in by_id.items()), a_goal(9)])

    assert stored_bytes(template_vault, CHARTER_RECORD) == charter_before


# --- a goal's identity across revisions ------------------------------------------------


def _revision(
    rng: random.Random, current: dict[str, dict[str, Any]], next_number: int
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    ids = list(current)
    rng.shuffle(ids)
    keep_count = rng.randint(0 if len(ids) > 1 else 1, len(ids))
    keep, retire = ids[:keep_count], ids[keep_count:]
    added = [a_goal(next_number + n) for n in range(rng.randint(0 if keep else 1, 2))]
    goal_list = [kept(i, current[i]) for i in keep] + added
    rng.shuffle(goal_list)
    return goal_list, retire, added


@pytest.mark.parametrize("seed", range(5))
def test_revisions_keep_each_goal_and_never_mint_an_id_twice_or_revive_a_retired_one(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    rng = random.Random(seed)
    current = first_approval(3)
    history = _History(ever=set(current), retired=set())
    for round_number in range(4):
        before = items_by_id(read_goals())
        goal_list, retire = _revision(rng, current, 100 + 10 * round_number)

        approve(goal_list, retire=retire)

        after = read_goals()["items"]
        _assert_revision_held(before, after, goal_list, history)
        history.ever |= {item["id"] for item in after}
        history.retired |= set(retire)
        current = {item["id"]: _draft_of(item, goal_list) for item in after}


@dataclass
class _History:
    ever: set[str]
    retired: set[str]


def _revision(
    rng: random.Random, current: dict[str, dict[str, Any]], next_number: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """A full ordered goal list keeping some current goals and adding some, and the rest retired."""
    ids = list(current)
    rng.shuffle(ids)
    keep_count = rng.randint(0 if len(ids) > 1 else 1, len(ids))
    keep, retire = ids[:keep_count], ids[keep_count:]
    added = [a_goal(next_number + n) for n in range(rng.randint(0 if keep else 1, 2))]
    goal_list = [kept(goal_id, current[goal_id]) for goal_id in keep] + added
    rng.shuffle(goal_list)
    return goal_list, retire


def _assert_revision_held(
    before: dict[str, dict[str, Any]],
    after: list[dict[str, Any]],
    goal_list: list[dict[str, Any]],
    history: _History,
) -> None:
    assert [item["question"] for item in after] == [g["question"] for g in goal_list], (
        "the current goals must be ordered as the list orders them"
    )
    kept_ids = [g["id"] for g in goal_list if "id" in g]
    by_id = items_by_id({"items": after})
    moved = [i for i in kept_ids if _check_fields(by_id[i]) != _check_fields(before[i])]
    assert moved == [], f"an approval changed the fields of kept goals {moved}"
    minted = [item["id"] for item in after if item["id"] not in kept_ids]
    assert all(GOAL_ID.match(goal_id) for goal_id in minted), minted
    assert not set(minted) & history.ever, "an id was given a second time"
    assert not {item["id"] for item in after} & history.retired, "a retired goal is current"


def _draft_of(item: dict[str, Any], goal_list: list[dict[str, Any]]) -> dict[str, Any]:
    drafted = next(g for g in goal_list if g["question"] == item["question"])
    return {key: value for key, value in drafted.items() if key != "id"}


_CHECK_FIELDS = (
    "question",
    "must_cite",
    "passes",
    "closed_at",
    "checks_run",
    "checks_passed",
    "last_check",
    "sibling",
    "sibling_check",
)


def _check_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item.get(key) for key in _CHECK_FIELDS}


def test_a_retired_goal_is_never_current_again(vault_config: Path, template_vault: Path) -> None:
    by_id = first_approval(2)
    first, second = list(by_id)
    approve([kept(second, by_id[second])], retire=[first])

    dry = answer(
        charter_call("dry-run", goal_list=[kept(first, by_id[first]), kept(second, by_id[second])])
    )

    assert first not in items_by_id(read_goals())
    assert "retired_id_reused" in problem_kinds(dry)


@pytest.mark.parametrize(
    ("kind", "build"),
    [
        pytest.param(
            "goal_text_changed",
            lambda ids, d: [
                {**kept(ids[0], d[ids[0]]), "question": "A different question about workflows?"},
                kept(ids[1], d[ids[1]]),
            ],
            id="text-changed",
        ),
        pytest.param(
            "goal_text_changed",
            lambda ids, d: [
                {**kept(ids[0], d[ids[0]]), "sibling": "A different sibling about the workflow?"},
                kept(ids[1], d[ids[1]]),
            ],
            id="sibling-changed",
        ),
        pytest.param(
            "goal_unaccounted", lambda ids, d: [kept(ids[0], d[ids[0]])], id="unaccounted"
        ),
        pytest.param(
            "goal_id_unknown",
            lambda ids, d: [
                kept(ids[0], d[ids[0]]),
                kept(ids[1], d[ids[1]]),
                {**a_goal(7), "id": "g-999"},
            ],
            id="id-unknown",
        ),
    ],
)
def test_a_revision_that_breaks_a_goals_identity_raises_its_problem(
    vault_config: Path, template_vault: Path, kind: str, build: Any
) -> None:
    by_id = first_approval(2)

    dry = answer(charter_call("dry-run", goal_list=build(list(by_id), by_id)))

    assert kind in problem_kinds(dry), dry["problems"]


# --- what a charter and a goal must hold ----------------------------------------------

ASTRAL = "\U0001f600"  # one code point outside the Basic Multilingual Plane


@pytest.mark.parametrize(
    ("charter", "goals", "allowed"),
    [
        pytest.param(a_charter(summary="s" * 1024), [a_goal(1)], True, id="summary-1024"),
        pytest.param(a_charter(summary="s" * 1025), [a_goal(1)], False, id="summary-1025"),
        pytest.param(a_charter(summary=ASTRAL * 1024), [a_goal(1)], True, id="summary-astral"),
        pytest.param(
            a_charter(covers=[f"c{n}" for n in range(12)]), [a_goal(1)], True, id="covers-12"
        ),
        pytest.param(
            a_charter(covers=[f"c{n}" for n in range(13)]), [a_goal(1)], False, id="covers-13"
        ),
        pytest.param(a_charter(owner_words="w" * 2000), [a_goal(1)], True, id="words-2000"),
        pytest.param(a_charter(owner_words="w" * 2001), [a_goal(1)], False, id="words-2001"),
        pytest.param(a_charter(), [a_goal(n) for n in range(30)], True, id="goals-30"),
        pytest.param(a_charter(), [a_goal(n) for n in range(31)], False, id="goals-31"),
        pytest.param(a_charter(), [a_goal(1, question="q" * 9)], False, id="question-9"),
        pytest.param(a_charter(), [a_goal(1, question="q" * 10)], True, id="question-10"),
        pytest.param(a_charter(), [a_goal(1, question="q" * 300)], True, id="question-300"),
        pytest.param(a_charter(), [a_goal(1, question="q" * 301)], False, id="question-301"),
        pytest.param(
            a_charter(), [a_goal(1, question=ASTRAL * 300)], True, id="question-astral-300"
        ),
    ],
)
def test_each_limit_is_checked_at_its_edges(
    vault_config: Path, template_vault: Path, charter: Any, goals: Any, allowed: bool
) -> None:
    dry = answer(charter_call("dry-run", goal_list=goals, charter=charter))

    assert (dry["problems"] == []) is allowed, dry["problems"]


@pytest.mark.parametrize("count", [8, 9])
def test_must_cite_holds_at_most_eight_keys(
    vault_config: Path, template_vault: Path, count: int
) -> None:
    keys = [f"key{n}2020src" for n in range(count)]
    store_sources(*keys)

    dry = answer(
        charter_call("dry-run", goal_list=[a_goal(1, must_cite=keys)], charter=a_charter())
    )

    assert (dry["problems"] == []) is (count <= 8), dry["problems"]


@pytest.mark.parametrize(
    "sibling",
    [
        pytest.param("WHAT does the stored   source say about workflow item 1?", id="own"),
        pytest.param("what does the stored source say about workflow item 2?", id="other"),
    ],
)
def test_a_sibling_equal_to_a_question_once_case_and_spaces_are_folded_is_a_duplicate(
    vault_config: Path, template_vault: Path, sibling: str
) -> None:
    goals = [a_goal(1, sibling=sibling), a_goal(2)]

    dry = answer(charter_call("dry-run", goal_list=goals, charter=a_charter()))

    assert "duplicate_question" in problem_kinds(dry)


@pytest.mark.parametrize(
    ("stored", "cited"),
    [
        pytest.param("smith2025case", "SMITH2025CASE", id="letter-case"),
        pytest.param(
            unicodedata.normalize("NFC", "café2024notes"),
            unicodedata.normalize("NFD", "café2024notes"),
            id="unicode-form",
        ),
    ],
)
def test_a_key_that_differs_from_a_stored_name_only_in_case_or_form_is_unknown(
    vault_config: Path, template_vault: Path, stored: str, cited: str
) -> None:
    """Runs on a case-folding file system (macOS) and on one that is not (Linux CI)."""
    store_sources(stored)

    dry = answer(
        charter_call("dry-run", goal_list=[a_goal(1, must_cite=[cited])], charter=a_charter())
    )

    assert "must_cite_unknown" in problem_kinds(dry)
