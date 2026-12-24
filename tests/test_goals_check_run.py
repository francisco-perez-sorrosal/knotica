"""The command line's capped bulk run of goal checks.

``run_checks`` asks each goal in the order it is given, one confirmed check and one commit
apiece, through a client that totals what the requests cost. A check starts only while what is
left of the confirmed amount covers its quote, and a check that started is finished, its sibling
included. These tests drive it against a real vault and scripted model clients: how far a run
goes on an amount, what stops it, and what each stop leaves in the record.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals import check_run
from knotica.core.goals.check import (
    ESTIMATE_INPUT_TOKENS,
    ESTIMATE_OUTPUT_TOKENS,
    Asked,
    CheckResult,
    Failed,
    ask_and_record,
)
from knotica.core.goals.check_run import RunOutcome, run_checks
from knotica.core.goals.record import Answered, Closed, GoalsRecord, goals_path, parse_goals
from knotica.core.models_config import QUERY_SNAPSHOT
from knotica.core.operations.goals_record import NotRecorded, Recorded, approve_goals
from knotica.core.principal import Principal
from knotica.evals.config import WORKER_SNAPSHOT
from knotica.evals.llm import Completion, Message, TokenUsage
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "mcp")
ASKER = Principal("agent", "night-run", "cli")
STORED = ("wang2024awm", "wang2024awm-s02-method", "smith2025case")
FIRST, SECOND, THIRD = "g-001", "g-002", "g-003"
START = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
GOALS = goals_path(TOPIC)
RUN_SOURCE = Path(check_run.__file__)

MUST_CITE = ["wang2024awm"]
RIGHT = ("wang2024awm",)
WRONG = ("smith2025case",)

#: One request of the size the estimate assumes, at the shipped query model's price.
REQUEST_USD = 0.06
REQUEST_USAGE = TokenUsage(input_tokens=ESTIMATE_INPUT_TOKENS, output_tokens=ESTIMATE_OUTPUT_TOKENS)
#: What a goal that has never closed is quoted at: its question and its sibling.
PAIR_USD = 2 * REQUEST_USD
#: A request that alone costs far more than any amount these tests confirm.
COSTLY_USAGE = TokenUsage(input_tokens=ESTIMATE_INPUT_TOKENS, output_tokens=50_000_000)


# --- the world ----------------------------------------------------------------------------


def question(number: int) -> str:
    return f"What does the stored source say about workflow item {number}?"


def sibling(number: int) -> str:
    return f"Which method does workflow item {number} rely on, per its source?"


def a_goal(number: int) -> dict[str, Any]:
    return {"question": question(number), "must_cite": MUST_CITE, "sibling": sibling(number)}


def approve(vault: Path, **raw: Any) -> None:
    approve_goals(
        LocalFSStore(vault),
        vault,
        TOPIC,
        raw,
        mode="apply",
        clock=lambda: START,
        principal=OWNER,
    )


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """The template vault with its sources stored and three goals approved, none checked."""
    for name in STORED:
        relative = f"sources/{TOPIC}/{name}.md"
        if not (template_vault / relative).exists():
            (template_vault / relative).write_text(f"The text of {name}.\n", encoding="utf-8")
            run_git(template_vault, "add", "--", relative)
            run_git(template_vault, "commit", "-q", "-m", f"by hand: {relative}")
    charter = {
        "summary": "What agents keep between sessions, and how they find it again.",
        "covers": ["workflow memory"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }
    approve(template_vault, charter=charter, goal_list=[a_goal(1), a_goal(2), a_goal(3)])
    return template_vault


class Scripted:
    """A model client replaying scripted replies in order, the last one for every call after."""

    def __init__(self, *replies: Callable[[], Completion]) -> None:
        self._replies = replies
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        self.calls.append({"snapshot": snapshot, "user": messages[-1].content})
        return self._replies[min(len(self.calls), len(self._replies)) - 1]()

    @property
    def asked(self) -> list[str]:
        """What each request asked about: ``q1`` is goal 1's question, ``s1`` its sibling."""
        labels = {question(n): f"q{n}" for n in (1, 2, 3)} | {
            sibling(n): f"s{n}" for n in (1, 2, 3)
        }
        return [
            next(label for text, label in labels.items() if text in call["user"])
            for call in self.calls
        ]


def says(
    cited: Sequence[str] = RIGHT, usage: TokenUsage = REQUEST_USAGE
) -> Callable[[], Completion]:
    text = json.dumps({"answer": "An answer.", "citations": list(cited)})
    return lambda: Completion(text=text, usage=usage)


def breaks(error: Exception) -> Callable[[], Completion]:
    def raise_it() -> Completion:
        raise error

    return raise_it


def run(
    vault: Path,
    goal_ids: Sequence[str],
    client: Scripted,
    *,
    confirm_usd: float = 1.0,
) -> RunOutcome:
    return run_checks(
        LocalFSStore(vault),
        vault,
        TOPIC,
        goal_ids,
        confirm_usd=confirm_usd,
        llm_client=client,
        clock=lambda: START,
        principal=ASKER,
    )


def stored(vault: Path, goal_id: str) -> Any:
    record = parse_goals((vault / GOALS).read_text(encoding="utf-8"))
    assert isinstance(record, GoalsRecord)
    return next(goal for goal in record.goals if goal.id == goal_id)


def recorded(result: CheckResult) -> Recorded:
    assert isinstance(result, Asked), result
    assert isinstance(result.result, Recorded), result.result
    return result.result


# --- a run that is not stopped ----------------------------------------------------------------


def test_a_run_with_room_for_every_goal_checks_each_and_makes_one_commit_apiece(
    vault: Path,
) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says())

    outcome = run(vault, [FIRST, SECOND, THIRD], client)

    assert outcome.stopped is None
    assert [recorded(result).effect for result in outcome.checks] == ["closed"] * 3
    assert git_commit_count(vault) == commits + 3
    assert all(stored(vault, goal_id).check.passes for goal_id in (FIRST, SECOND, THIRD))


def test_a_run_checks_the_goals_in_the_order_it_is_given(vault: Path) -> None:
    client = Scripted(says(WRONG))

    outcome = run(vault, [THIRD, FIRST], client)

    assert outcome.stopped is None and len(outcome.checks) == 2
    assert client.asked == ["q3", "q1"]


def test_a_failing_verdict_is_recorded_and_does_not_stop_the_run(vault: Path) -> None:
    client = Scripted(says(WRONG), says(RIGHT), says(RIGHT))

    outcome = run(vault, [FIRST, SECOND], client)

    assert outcome.stopped is None
    assert recorded(outcome.checks[0]).effect == "stayed_open"
    assert recorded(outcome.checks[1]).effect == "closed"
    assert not stored(vault, FIRST).check.passes and stored(vault, SECOND).check.passes


def test_a_first_close_asks_the_sibling_too_and_the_spend_totals_every_request(
    vault: Path,
) -> None:
    client = Scripted(says())

    outcome = run(vault, [FIRST], client)

    assert client.asked == ["q1", "s1"]
    assert outcome.spent_usd == pytest.approx(2 * REQUEST_USD)


def test_the_checks_carry_the_clock_and_the_requester_the_run_was_given(vault: Path) -> None:
    outcome = run(vault, [FIRST], Scripted(says()))

    evidence = recorded(outcome.checks[0]).evidence
    assert (evidence.requested_by, evidence.at) == (ASKER, "2026-12-17T10:00:00Z")


def test_a_run_of_no_goals_asks_nothing_and_stops_for_no_reason(vault: Path) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says())

    outcome = run(vault, [], client)

    assert outcome == RunOutcome(checks=(), spent_usd=0.0, stopped=None)
    assert client.calls == [] and git_commit_count(vault) == commits


def test_the_spend_is_priced_at_the_model_the_run_asks_with(
    vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.toml"
    config.write_text(f'[models]\nquery = "{WORKER_SNAPSHOT}"\n', encoding="utf-8")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    client = Scripted(says(WRONG))

    outcome = run(vault, [FIRST], client)

    assert {call["snapshot"] for call in client.calls} == {WORKER_SNAPSHOT}
    assert WORKER_SNAPSHOT != QUERY_SNAPSHOT
    assert outcome.spent_usd == pytest.approx(REQUEST_USD / 2)


# --- the amount ---------------------------------------------------------------------------------


def test_a_run_stops_before_a_goal_whose_check_the_amount_left_does_not_cover(
    vault: Path,
) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says())

    outcome = run(vault, [FIRST, SECOND, THIRD], client, confirm_usd=PAIR_USD + REQUEST_USD)

    assert outcome.stopped == "amount_reached"
    assert len(outcome.checks) == 1 and recorded(outcome.checks[0]).sibling_proposed
    assert client.asked == ["q1", "s1"]
    assert git_commit_count(vault) == commits + 1
    assert outcome.spent_usd == pytest.approx(PAIR_USD)
    assert stored(vault, SECOND).check.checks_run == 0


@pytest.mark.parametrize("confirm_usd", [0.0, REQUEST_USD], ids=["nothing", "one-query"])
def test_a_goal_never_closed_is_not_started_on_an_amount_that_covers_less_than_its_pair(
    vault: Path, confirm_usd: float
) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says())

    outcome = run(vault, [FIRST, SECOND], client, confirm_usd=confirm_usd)

    assert (outcome.stopped, outcome.checks, outcome.spent_usd) == ("amount_reached", (), 0.0)
    assert client.calls == [] and git_commit_count(vault) == commits


def test_a_first_close_asks_its_sibling_even_when_the_goals_own_request_passed_the_amount(
    vault: Path,
) -> None:
    client = Scripted(says(RIGHT, COSTLY_USAGE), says())

    outcome = run(vault, [FIRST], client, confirm_usd=PAIR_USD)

    assert client.asked == ["q1", "s1"]
    closed = recorded(outcome.checks[0])
    assert (closed.effect, closed.sibling, closed.sibling_proposed) == ("closed", "answered", True)
    closure = stored(vault, FIRST).check.closure
    assert isinstance(closure, Closed) and isinstance(closure.sibling_check, Answered)
    assert outcome.stopped is None, "the one goal given was checked and recorded"


def test_a_check_that_cost_more_than_its_quote_stops_the_run_before_the_next_goal(
    vault: Path,
) -> None:
    client = Scripted(says(WRONG, COSTLY_USAGE))

    outcome = run(vault, [FIRST, SECOND], client, confirm_usd=2 * PAIR_USD)

    assert outcome.stopped == "amount_reached"
    assert client.asked == ["q1"] and len(outcome.checks) == 1
    assert stored(vault, SECOND).check.checks_run == 0
    assert outcome.spent_usd > 2 * PAIR_USD


def test_a_run_whose_last_check_spends_exactly_the_amount_is_not_stopped(vault: Path) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says())

    outcome = run(vault, [FIRST], client, confirm_usd=PAIR_USD)

    assert outcome.stopped is None
    assert recorded(outcome.checks[0]).effect == "closed"
    assert outcome.spent_usd == pytest.approx(PAIR_USD)
    assert git_commit_count(vault) == commits + 1


def test_a_goal_that_has_closed_is_set_aside_at_one_query(vault: Path) -> None:
    run(vault, [FIRST], Scripted(says()))
    client = Scripted(says())

    outcome = run(vault, [FIRST], client, confirm_usd=REQUEST_USD)

    assert outcome.stopped is None and client.asked == ["q1"]
    assert recorded(outcome.checks[0]).effect == "stayed_closed"


def test_a_check_that_is_not_a_first_close_says_its_sibling_was_not_due(vault: Path) -> None:
    outcome = run(vault, [FIRST], Scripted(says(WRONG)))

    assert recorded(outcome.checks[0]).sibling == "not_due"


def test_a_first_close_whose_sibling_request_fails_says_it_was_not_answered(vault: Path) -> None:
    client = Scripted(says(), breaks(RuntimeError("the connection dropped")))

    outcome = run(vault, [FIRST], client)

    closed = recorded(outcome.checks[0])
    assert (closed.effect, closed.sibling, closed.sibling_proposed) == (
        "closed",
        "not_answered",
        False,
    )
    assert outcome.stopped is None, "the goal's close stands, so the run goes on"


# --- the other stops ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error", [RuntimeError("the connection dropped"), TimeoutError("timed out")], ids=str
)
def test_a_goal_whose_own_request_fails_stops_the_run_and_leaves_the_earlier_checks(
    vault: Path, error: Exception
) -> None:
    commits = git_commit_count(vault)
    client = Scripted(says(WRONG), breaks(error))

    outcome = run(vault, [FIRST, SECOND, THIRD], client)

    assert outcome.stopped == "request_failed"
    assert len(outcome.checks) == 2 and isinstance(outcome.checks[0], Asked)
    failure = outcome.checks[1]
    assert isinstance(failure, Failed) and failure.error.code == ErrorCode.LLM_API_ERROR
    assert "Nothing was recorded" in failure.fix
    assert len(client.calls) == 2 and git_commit_count(vault) == commits + 1
    assert stored(vault, SECOND).check.checks_run == 0


def test_a_goal_checked_by_another_call_meanwhile_stops_the_run_with_its_answer(
    vault: Path,
) -> None:
    def retired_meanwhile() -> Completion:
        approve(vault, retire=[SECOND])
        return says()()

    commits = git_commit_count(vault)
    client = Scripted(says(WRONG), retired_meanwhile)

    outcome = run(vault, [FIRST, SECOND, THIRD], client)

    assert outcome.stopped == "not_recorded"
    last = outcome.checks[-1]
    assert isinstance(last, Asked) and isinstance(last.result, NotRecorded)
    assert len(outcome.checks) == 2 and client.asked == ["q1", "q2", "s2"]
    assert git_commit_count(vault) == commits + 2


def test_a_goal_that_cannot_be_checked_any_more_stops_the_run_before_a_request(
    vault: Path,
) -> None:
    approve(vault, retire=[SECOND])
    client = Scripted(says(WRONG))

    outcome = run(vault, [FIRST, SECOND, THIRD], client)

    assert outcome.stopped == "request_failed"
    failure = outcome.checks[-1]
    assert isinstance(failure, Failed) and failure.error.code == ErrorCode.INVALID_ARGUMENT
    assert client.asked == ["q1"]


def test_a_refusal_of_the_writer_after_the_requests_stops_the_run_and_keeps_the_earlier_checks(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def busy_on_the_second(*args: Any, **kwargs: Any) -> CheckResult:
        calls.append(args[3])
        if len(calls) == 2:
            raise KnoticaError(ErrorCode.LOCK_BUSY, "Another operation is in progress.")
        return ask_and_record(*args, **kwargs)

    monkeypatch.setattr(check_run, "ask_and_record", busy_on_the_second)

    outcome = run(vault, [FIRST, SECOND, THIRD], Scripted(says(WRONG)))

    assert outcome.stopped == "request_failed"
    assert [type(result) for result in outcome.checks] == [Asked, Failed]
    failure = outcome.checks[1]
    assert isinstance(failure, Failed) and failure.error.code == ErrorCode.LOCK_BUSY
    assert calls == [FIRST, SECOND]


# --- the run's own discipline -------------------------------------------------------------------


def test_the_run_reads_no_wall_clock_and_builds_no_client() -> None:
    source = RUN_SOURCE.read_text(encoding="utf-8")

    for forbidden in ("now(", "utcnow", "time.time", "AnthropicClient"):
        assert forbidden not in source
