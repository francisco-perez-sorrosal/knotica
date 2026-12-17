"""Acceptance: checking a goal, from its preview to the verdict it records.

``goals.check`` without ``confirm`` is a free preview with a single-use nonce; with it, the
goal's question is answered through the path ``query`` answers through, the verdict is
decided from the answer's citations alone, and it is recorded in one commit by kind ``gate``,
id ``goal-check``, operation ``goal-verdict``, whoever asked. A first close also answers the
goal's sibling in the same commit. A check that cannot decide records nothing.
"""

from __future__ import annotations

import dataclasses
import random
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import Footprint, footprint
from drivers.entry_points import McpClient, _data
from drivers.goals_world import (
    A_GATE,
    A_PERSON,
    A_POLICY,
    AN_AGENT,
    GOALS_RECORD,
    STORED_SOURCE,
    CompetesWhileAsked,
    FailingModel,
    FailsAt,
    a_charter,
    a_goal,
    goal_entries,
    answer,
    approve,
    asked_questions,
    check,
    citing,
    commits_after,
    completion,
    confirm,
    first_approval,
    head,
    items_by_id,
    kept,
    model_replaced,
    preview,
    read_goals,
    refusal,
    stored_bytes,
    store_sources,
    trailers,
)
from knotica.evals.llm import FakeLLMClient

OTHER_SOURCE = "other2023paper"


def _footprint_beside_nonces(vault: Path) -> Footprint:
    """The vault's footprint apart from ``.knotica/locks/``, the gitignored folder where a two-phase
    action keeps its single-use confirm token: the criteria hold a preview and a refused confirm to
    no commit and no tracked file changed, not to the token's coming and going."""
    taken = footprint(vault)
    kept = {
        path: digest
        for path, digest in taken.files.items()
        if not path.startswith(".knotica/locks/")
    }
    return dataclasses.replace(taken, files=kept)


def _one_goal(must_cite: tuple[str, ...] = (STORED_SOURCE,)) -> tuple[str, dict[str, Any]]:
    drafted = a_goal(1, must_cite=must_cite)
    approve([drafted], charter=a_charter())
    (goal_id,) = items_by_id(read_goals())
    return goal_id, drafted


# --- the preview -----------------------------------------------------------------------


def test_a_preview_prices_the_check_and_writes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, drafted = _one_goal()
    before = _footprint_beside_nonces(template_vault)

    with model_replaced(FailingModel()) as model:
        shown = answer(preview(goal_id))

    assert shown["goal_id"] == goal_id and shown["question"] == drafted["question"]
    assert {"model", "runner", "estimated_usd", "estimate_basis", "ttl"} <= set(shown)
    assert shown["runner"] in ("compiled", "baseline")
    assert shown["queries"] == 2, "a goal never closed also has its sibling answered"
    assert shown["confirm_result"] == "absent" and shown["confirm_nonce"]
    assert drafted["sibling"] not in str(shown)
    assert model.requests == 0
    assert _footprint_beside_nonces(template_vault) == before


def test_a_closed_goal_previews_one_query(vault_config: Path, template_vault: Path) -> None:
    goal_id, _ = _one_goal()
    with model_replaced(FakeLLMClient([citing(STORED_SOURCE)])):
        check(goal_id)

    assert answer(preview(goal_id))["queries"] == 1


def test_previews_of_two_goals_of_one_topic_can_each_be_confirmed(
    vault_config: Path, template_vault: Path
) -> None:
    first, second = first_approval(2)
    one, two = answer(preview(first)), answer(preview(second))

    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        checked = [
            answer(confirm(first, one["confirm_nonce"])),
            answer(confirm(second, two["confirm_nonce"])),
        ]

    assert [c.get("verdict") for c in checked] == ["fail", "fail"], checked


def test_an_unknown_goal_is_refused_goal_not_found_and_a_retired_one_invalid_argument(
    vault_config: Path, template_vault: Path
) -> None:
    by_id = first_approval(2)
    first, second = by_id
    approve([kept(second, by_id[second])], retire=[first])

    assert refusal(preview("g-999")).get("code") == "GOAL_NOT_FOUND"
    assert refusal(preview(first)).get("code") == "INVALID_ARGUMENT"


# --- the confirm -----------------------------------------------------------------------


def test_a_confirm_sends_the_model_exactly_the_request_query_sends(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, drafted = _one_goal()
    asked_by_query = FakeLLMClient([citing("nothing2000here")])
    with model_replaced(asked_by_query):
        McpClient().call("query", {"topic": "agentic-systems", "question": drafted["question"]})
    asked_by_check = FakeLLMClient([citing("nothing2000here")])

    with model_replaced(asked_by_check):
        check(goal_id)

    assert asked_by_check.calls == asked_by_query.calls


@pytest.mark.parametrize("nonce", ["forged-nonce", "USED", "OTHER_GOAL"])
def test_a_confirm_that_is_not_honoured_answers_a_fresh_stale_preview_and_asks_nothing(
    vault_config: Path, template_vault: Path, nonce: str
) -> None:
    first, second = first_approval(2)
    mine = answer(preview(first))["confirm_nonce"]
    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        answer(confirm(first, mine))
    given = {
        "forged-nonce": "forged-nonce",
        "USED": mine,
        "OTHER_GOAL": answer(preview(second))["confirm_nonce"],
    }[nonce]

    with model_replaced(FailingModel()) as model:
        replied = answer(confirm(first, given))

    assert replied["confirm_result"] == "stale" and replied["confirm_nonce"] != given
    assert model.requests == 0


def _retire_first(first: str, second: str, by_id: dict[str, Any]) -> None:
    approve([kept(second, by_id[second])], retire=[first])


def _check_first(first: str, second: str, by_id: dict[str, Any]) -> None:
    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        check(first)


@pytest.mark.parametrize("change", [_retire_first, _check_first], ids=["retired", "checked"])
def test_a_goal_changed_since_its_preview_answers_goal_changed_and_asks_nothing(
    vault_config: Path, template_vault: Path, change: Any
) -> None:
    by_id = first_approval(2)
    first, second = by_id
    stale = answer(preview(first))["confirm_nonce"]
    change(first, second, by_id)

    with model_replaced(FailingModel()) as model:
        replied = answer(confirm(first, stale))

    assert replied["confirm_result"] == "goal_changed"
    assert model.requests == 0


def test_a_confirm_makes_no_more_requests_than_its_preview_quoted(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, _ = _one_goal()
    quoted = answer(preview(goal_id))
    fake = FakeLLMClient([citing(STORED_SOURCE)])

    with model_replaced(fake):
        answer(confirm(goal_id, quoted["confirm_nonce"]))

    assert 1 <= fake.call_count <= quoted["queries"]


# --- the verdict rule ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cited", "verdict", "reasons", "unresolved"),
    [
        pytest.param([], "fail", ["no_citations"], [], id="no-citation"),
        pytest.param(
            ["invented2099key", STORED_SOURCE],
            "fail",
            ["unresolved_citation"],
            ["invented2099key"],
            id="unresolved-beside-valid",
        ),
        pytest.param(
            ["WANG2024AWM"],
            "fail",
            ["unresolved_citation", "must_cite_not_cited"],
            ["WANG2024AWM"],
            id="letter-case",
        ),
        pytest.param([OTHER_SOURCE], "fail", ["must_cite_not_cited"], [], id="none-in-must-cite"),
        pytest.param([STORED_SOURCE, STORED_SOURCE], "pass", [], [], id="cited-twice"),
    ],
)
def test_the_verdict_and_its_reasons_at_their_edges(
    vault_config: Path,
    template_vault: Path,
    cited: list[str],
    verdict: str,
    reasons: list[str],
    unresolved: list[str],
) -> None:
    store_sources(OTHER_SOURCE)
    goal_id, _ = _one_goal()

    with model_replaced(FakeLLMClient([citing(*cited)])):
        checked = check(goal_id)

    assert (checked["verdict"], checked["reasons"], checked["unresolved"]) == (
        verdict,
        reasons,
        unresolved,
    )


def _expected(cited: list[str], must_cite: list[str], stored: set[str]) -> list[str]:
    """The rule restated from its words: the conditions that fail, in their order."""
    if not cited:
        return ["no_citations"]
    reasons = []
    if any(key not in stored for key in cited):
        reasons.append("unresolved_citation")
    if not any(key in must_cite and key in stored for key in cited):
        reasons.append("must_cite_not_cited")
    return reasons


@pytest.mark.parametrize("seed", range(6))
def test_the_verdict_follows_from_the_citations_must_cite_and_stored_names_alone(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    rng = random.Random(seed)
    pool = [STORED_SOURCE, OTHER_SOURCE, "third2021notes", "ghost2099none", "WANG2024AWM"]
    store_sources(OTHER_SOURCE, "third2021notes")
    stored = {STORED_SOURCE, OTHER_SOURCE, "third2021notes"}
    must_cite = rng.sample(sorted(stored), rng.randint(1, 3))
    cited = rng.sample(pool, rng.randint(0, 4))
    goal_id, _ = _one_goal(tuple(must_cite))

    with model_replaced(FakeLLMClient([citing(*cited), citing(*cited)])):
        checked = check(goal_id)

    assert checked["reasons"] == _expected(cited, must_cite, stored), (cited, must_cite)
    assert (checked["verdict"] == "pass") is (checked["reasons"] == [])


# --- recording the verdict --------------------------------------------------------------


@pytest.mark.parametrize("requester", [A_PERSON, AN_AGENT, A_GATE, A_POLICY], ids=lambda d: d.kind)
def test_a_confirmed_check_commits_once_as_the_goal_check_gate_whoever_asked(
    vault_config: Path, template_vault: Path, requester: Any
) -> None:
    goal_id, _ = _one_goal()
    charter_before = stored_bytes(template_vault, "agentic-systems/.knotica/charter.json")
    before = head(template_vault)

    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        checked = check(goal_id, requester)

    made = commits_after(template_vault, before)
    assert made == [checked["commit"]]
    stamp = trailers(template_vault, made[0])
    assert (
        stamp["Knotica-Principal-Kind"],
        stamp["Knotica-Principal-Id"],
        stamp["Knotica-Operation"],
    ) == ("gate", "goal-check", "goal-verdict")
    assert checked["requested_by"]["kind"] == requester.kind
    assert stored_bytes(template_vault, "agentic-systems/.knotica/charter.json") == charter_before


def test_a_check_leaves_every_other_goal_and_unknown_field_byte_for_byte(
    vault_config: Path, template_vault: Path
) -> None:
    import json

    first, second = first_approval(2)
    record = json.loads((template_vault / GOALS_RECORD).read_text(encoding="utf-8"))
    other_before = next(g for g in goal_entries(record) if g["id"] == second)

    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        check(first)

    record = json.loads((template_vault / GOALS_RECORD).read_text(encoding="utf-8"))
    assert next(g for g in goal_entries(record) if g["id"] == second) == other_before


@pytest.mark.parametrize("seed", range(5))
def test_a_sequence_of_verdicts_moves_the_goal_as_the_rule_says(
    vault_config: Path, template_vault: Path, seed: int
) -> None:
    rng = random.Random(seed)
    goal_id, _ = _one_goal()
    verdicts = [rng.choice(["pass", "fail"]) for _ in range(5)]
    passes, closed_at, run, passed = False, None, 0, 0
    for verdict in verdicts:
        key = STORED_SOURCE if verdict == "pass" else "nothing2000here"
        with model_replaced(FakeLLMClient([citing(key), citing(key)])):
            checked = check(goal_id)
        item = items_by_id(read_goals())[goal_id]
        expected_effect = {
            (False, "pass"): "closed",
            (True, "fail"): "reopened",
            (False, "fail"): "stayed_open",
            (True, "pass"): "stayed_closed",
        }
        assert checked["effect"] == expected_effect[(passes, verdict)]
        run, passed = run + 1, passed + (verdict == "pass")
        passes = verdict == "pass"
        closed_at = closed_at or item["closed_at"]
        assert (item["passes"], item["checks_run"], item["checks_passed"]) == (passes, run, passed)
        assert item["closed_at"] == closed_at, "closed_at never changes once set"


OVERTAKEN = "The answer of the check another caller overtook."


def _retire_it(first: str, second: str, by_id: dict[str, Any]) -> None:
    approve([kept(second, by_id[second])], retire=[first])


def _check_it(first: str, second: str, by_id: dict[str, Any]) -> None:
    check(first)  # answered by the same stand-in, which lets only the first request compete


@pytest.mark.parametrize(
    ("competitor", "competing_requests"),
    [pytest.param(_retire_it, 0, id="retired"), pytest.param(_check_it, 1, id="checked")],
)
def test_a_check_overtaken_while_its_model_answered_records_nothing_and_answers_not_recorded(
    vault_config: Path, template_vault: Path, competitor: Any, competing_requests: int
) -> None:
    """Another caller retires the goal, or checks it, between the check's request and answer."""
    by_id = first_approval(2)
    first, second = by_id
    nonce = answer(preview(first))["confirm_nonce"]

    def compete() -> tuple[str, bytes | None]:
        competitor(first, second, by_id)
        return head(template_vault), stored_bytes(template_vault, GOALS_RECORD)

    answers = [citing("nothing2000here")] * competing_requests
    answers.append(completion(OVERTAKEN, ["nothing2000here"]))
    model = CompetesWhileAsked(FakeLLMClient(answers), compete)

    with model_replaced(model):
        replied = answer(confirm(first, nonce))

    assert model.failure is None, model.failure
    assert (replied["effect"], replied["verdict"]) == ("not_recorded", "fail")
    assert OVERTAKEN in str(replied["answer"])
    assert (head(template_vault), stored_bytes(template_vault, GOALS_RECORD)) == model.competed, (
        "the overtaken check made no commit and left the record as the other caller left it"
    )


# --- the sibling at a first close -------------------------------------------------------


def test_a_first_close_asks_the_goal_then_its_sibling_and_records_both_in_one_commit(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, drafted = _one_goal()
    before = head(template_vault)
    fake = FakeLLMClient([citing(STORED_SOURCE), citing("nothing2000here")])

    with model_replaced(fake):
        checked = check(goal_id)

    asked = asked_questions(fake)
    assert len(asked) == 2 and drafted["question"] in asked[0] and drafted["sibling"] in asked[1]
    assert checked["effect"] == "closed" and checked["sibling_proposed"] is True
    assert len(commits_after(template_vault, before)) == 1
    item = items_by_id(read_goals())[goal_id]
    assert item["passes"] is True, "a failing sibling leaves the goal closed"
    assert item["sibling"] == drafted["sibling"] and item["sibling_check"]["verdict"] == "fail"


def test_a_sibling_whose_request_fails_is_not_answered_and_the_close_is_recorded(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, _ = _one_goal()

    with model_replaced(FailsAt(FakeLLMClient([citing(STORED_SOURCE)]), at=2)):
        checked = check(goal_id)

    item = items_by_id(read_goals())[goal_id]
    assert checked["effect"] == "closed" and item["passes"] is True
    assert item["sibling_check"] == "not_answered"


def test_a_reopened_goal_closes_again_with_one_request_and_keeps_its_first_close(
    vault_config: Path, template_vault: Path
) -> None:
    goal_id, _ = _one_goal()
    with model_replaced(FakeLLMClient([citing(STORED_SOURCE)])):
        check(goal_id)
    with model_replaced(FakeLLMClient([citing("nothing2000here")])):
        check(goal_id)
    first = items_by_id(read_goals())[goal_id]
    fake = FakeLLMClient([citing(STORED_SOURCE)])

    with model_replaced(fake):
        check(goal_id)

    again = items_by_id(read_goals())[goal_id]
    assert fake.call_count == 1
    assert (again["closed_at"], again["sibling_check"]) == (
        first["closed_at"],
        first["sibling_check"],
    )


# --- a check that fails -----------------------------------------------------------------


@pytest.mark.parametrize(
    "failure", [RuntimeError("down"), TimeoutError("slow")], ids=["raises", "times-out"]
)
def test_a_check_whose_model_request_fails_records_nothing_and_answers_no_verdict(
    vault_config: Path, template_vault: Path, failure: BaseException
) -> None:
    goal_id, _ = _one_goal()
    nonce = answer(preview(goal_id))["confirm_nonce"]
    before = _footprint_beside_nonces(template_vault)

    with model_replaced(FailsAt(FakeLLMClient([citing(STORED_SOURCE)]), at=1, error=failure)):
        result = confirm(goal_id, nonce)

    assert refusal(result).get("code") == "LLM_API_ERROR"
    assert "verdict" not in str(result.payload)
    assert _footprint_beside_nonces(template_vault) == before


def test_a_check_with_no_credential_answers_what_query_answers_and_records_nothing(
    vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from drivers.scripted_models import _network_refused

    goal_id, drafted = _one_goal()
    nonce = answer(preview(goal_id))["confirm_nonce"]
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    before = _footprint_beside_nonces(template_vault)

    with _network_refused():
        by_query = McpClient().call(
            "query", {"topic": "agentic-systems", "question": drafted["question"]}
        )
        result = confirm(goal_id, nonce)

    assert refusal(result).get("code") == refusal(by_query).get("code") is not None
    assert _footprint_beside_nonces(template_vault) == before


def test_a_check_whose_record_cannot_be_read_answers_its_error_and_records_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.goals_world import commit_file_by_hand

    goal_id, _ = _one_goal()
    nonce = answer(preview(goal_id))["confirm_nonce"]
    commit_file_by_hand(template_vault, GOALS_RECORD, b"{ not json")
    before = _footprint_beside_nonces(template_vault)

    with model_replaced(FakeLLMClient([citing(STORED_SOURCE)])) as fake:
        result = confirm(goal_id, nonce)

    assert result.is_error and "verdict" not in _data(result.payload)
    assert fake.call_count == 0
    assert _footprint_beside_nonces(template_vault) == before
