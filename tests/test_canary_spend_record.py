"""What a generation records of its spend, and of what the spend bought (``knotica.evals.canary.walk``).

The owner pays for a generation and signs its summary, so the summary says all of it: every
response the API reported counts toward ``spent_usd`` (the ones the client would not hand over
included), every generator reply paid for is a candidate or is counted, a candidate whose review
did not finish is kept as one dropped for want of a review, no call is started whose ceiling
would take the recorded spend past the amount confirmed, and a response with no usage costs
nothing and breaks nothing. Every expected amount is worked out here from the usage the scripted
responses report and the price table, never from the walk. The scripted client and the vault are
the walk's own test file's; every record, question and answer is invented.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any

import pytest

import test_canary_generate_walk as walk_tests
from test_canary_generate_walk import (
    TOPIC,
    Call,
    ScriptedClient,
    World,
    generated,
    make_plan,
    staged,
    walk_it,
)
from test_canary_generate_walk_stops import FAILURES, FIFTH, SIZE, failing_client, paid_for

from knotica.core.errors import ErrorCode
from knotica.evals.canary import prompts, refusals
from knotica.evals.canary.generate import Tokens, usd_of
from knotica.evals.canary.output import GenerationDone, Refused, render, sheet_location
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import DropReason, StoppedBy, sheet_path, staging_path
from knotica.evals.canary.signing import outcome_of
from knotica.evals.canary.staging import Accepted, Dropped, parse_staging, render_staging
from knotica.evals.config import JUDGE_SNAPSHOT
from knotica.evals.llm import (
    AnthropicClient,
    Completion,
    LLMIncompleteResponseError,
    Message,
    TokenUsage,
)

world = walk_tests.world
_blind_git = walk_tests._blind_git

SECOND = 2


def reported_usd(calls: list[Call]) -> float:
    """What the calls cost on the price table, from the usage each reported."""
    return usd_of(
        JUDGE_SNAPSHOT,
        Tokens(
            sum(call.usage.input_tokens + call.usage.cache_read_tokens for call in calls),
            sum(call.usage.output_tokens for call in calls),
        ),
    )


def cut_at_the_maximum(call: Call) -> BaseException:
    """What the client raises for a reply the API billed and cut at its maximum."""
    return LLMIncompleteResponseError(
        ErrorCode.LLM_API_ERROR, "cut off (stop_reason: max_tokens)", usage=call.usage
    )


def declined(call: Call) -> BaseException:
    """What the client raises for a reply the model refused to give."""
    return LLMIncompleteResponseError(
        ErrorCode.LLM_API_ERROR, "declined (stop_reason: refusal)", usage=call.usage
    )


def summary_counts(run: Any) -> tuple[int, int, int]:
    summary = run.summary
    return summary.candidates, summary.accepted, summary.dropped


# --- A reply the API billed and the client will not hand over ----------------------------------


@pytest.mark.parametrize("reply", [cut_at_the_maximum, declined])
def test_a_generator_reply_cut_or_refused_is_paid_for_counted_and_the_run_goes_on(
    world: World, reply: Callable[[Call], BaseException]
) -> None:
    client = failing_client(reply, kind="generator", candidate=SECOND)

    run = generated(world, client, size=SIZE)

    assert run.summary.spent_usd == reported_usd(client.calls)
    assert run.summary.candidates == len(client.of_kind("generator"))
    assert run.summary.by_reason[DropReason.UNPARSEABLE] == 1
    assert run.summary.stopped_by is StoppedBy.TARGET
    assert run.summary.accepted == FIFTH
    assert staged(world).unrowed.unparseable == 1


@pytest.mark.parametrize("reply", [cut_at_the_maximum, declined])
def test_a_review_reply_cut_or_refused_drops_its_candidate_as_unparseable_and_the_run_goes_on(
    world: World, reply: Callable[[Call], BaseException]
) -> None:
    client = failing_client(reply, kind="criteria", candidate=SECOND)

    run = generated(world, client, size=SIZE)

    candidates = staged(world).candidates
    assert candidates[1].verdict == Dropped(DropReason.UNPARSEABLE)
    assert [call.kind for call in client.calls[3:5]] == ["generator", "criteria"]
    assert run.summary.spent_usd == reported_usd(client.calls)
    assert run.summary.by_reason[DropReason.UNPARSEABLE] == 1
    assert run.summary.stopped_by is StoppedBy.TARGET


def test_a_first_reply_cut_at_the_maximum_keeps_the_files_and_states_what_it_cost(
    world: World,
) -> None:
    client = failing_client(cut_at_the_maximum, kind="generator", candidate=1)

    run = generated(world, client, size=SIZE)

    assert run.summary.spent_usd == reported_usd(client.calls) > 0
    assert (world.root / staging_path(TOPIC)).is_file()
    assert (world.root / sheet_path(TOPIC)).is_file()


def test_a_run_in_which_every_generator_reply_is_cut_keeps_both_files_and_every_reply_counted(
    world: World,
) -> None:
    client = ScriptedClient()
    client.fail = lambda call: cut_at_the_maximum(call) if call.kind == "generator" else None

    run = generated(world, client, size=SIZE)

    generator_calls = client.of_kind("generator")
    assert len(generator_calls) == len(walk_tests.KEYS)
    assert run.summary.candidates == run.summary.dropped == len(generator_calls)
    assert run.summary.accepted == 0
    assert run.summary.spent_usd == reported_usd(client.calls)
    assert run.summary.stopped_by is StoppedBy.RECORDS_EXHAUSTED
    assert staged(world).candidates == ()
    assert (world.root / sheet_path(TOPIC)).is_file()


def test_the_error_of_a_cut_reply_is_the_clients_own_and_carries_the_usage_it_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy-value-not-real")
    client = AnthropicClient()
    stops = iter(["max_tokens", "refusal", "model_context_window_exceeded"])

    def create(**_: object) -> SimpleNamespace:
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="part")],
            usage=SimpleNamespace(input_tokens=900, output_tokens=1024),
            stop_reason=next(stops),
        )

    monkeypatch.setattr(client, "_client", SimpleNamespace(messages=SimpleNamespace(create=create)))

    for _ in range(3):
        with pytest.raises(LLMIncompleteResponseError) as raised:
            client.complete(
                snapshot=JUDGE_SNAPSHOT,
                system="s",
                messages=[Message(role="user", content="u")],
                max_tokens=1024,
            )
        assert raised.value.usage == TokenUsage(input_tokens=900, output_tokens=1024)


def test_a_cut_reply_with_no_usage_block_still_raises_the_clients_own_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy-value-not-real")
    client = AnthropicClient()
    cut = SimpleNamespace(content=[], stop_reason="max_tokens")
    messages = SimpleNamespace(create=lambda **_: cut)
    monkeypatch.setattr(client, "_client", SimpleNamespace(messages=messages))

    with pytest.raises(LLMIncompleteResponseError) as raised:
        client.complete(
            snapshot=JUDGE_SNAPSHOT,
            system="s",
            messages=[Message(role="user", content="u")],
            max_tokens=1024,
        )

    assert raised.value.usage is None


def test_a_finished_response_is_returned_exactly_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-dummy-value-not-real")
    client = AnthropicClient()
    done = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="whole")],
        usage=SimpleNamespace(input_tokens=7, output_tokens=3),
        stop_reason="end_turn",
    )
    messages = SimpleNamespace(create=lambda **_: done)
    monkeypatch.setattr(client, "_client", SimpleNamespace(messages=messages))

    completion = client.complete(
        snapshot=JUDGE_SNAPSHOT,
        system="s",
        messages=[Message(role="user", content="u")],
        max_tokens=9,
    )

    assert completion == Completion(
        text="whole", usage=TokenUsage(input_tokens=7, output_tokens=3), stop_reason="end_turn"
    )


# --- A candidate whose review did not finish is kept, and says so ------------------------------


@pytest.mark.parametrize("kind", ["criteria", "overlap"])
@pytest.mark.parametrize("stopped", list(FAILURES))
def test_a_candidate_whose_review_did_not_finish_is_a_row_dropped_unreviewed_and_counted(
    world: World, kind: str, stopped: StoppedBy
) -> None:
    client = failing_client(FAILURES[stopped], kind=kind, candidate=SECOND)

    run = generated(world, client, size=SIZE)

    staging = staged(world)
    assert [c.verdict for c in staging.candidates] == [Accepted(), Dropped(DropReason.UNREVIEWED)]
    assert summary_counts(run) == (2, 1, 1)
    assert run.summary.by_reason[DropReason.UNREVIEWED] == 1
    assert sum(run.summary.by_reason.values()) == run.summary.dropped
    assert run.summary.stopped_by is stopped is staging.stopped_by
    assert run.summary.spent_usd == paid_for(client)
    assert client.calls[-1].kind == kind


@pytest.mark.parametrize("stopped", list(FAILURES))
def test_a_failure_in_the_first_candidates_review_keeps_the_candidate_the_run_paid_for(
    world: World, stopped: StoppedBy
) -> None:
    client = failing_client(FAILURES[stopped], kind="criteria", candidate=1)

    run = generated(world, client, size=SIZE)

    assert [c.verdict for c in staged(world).candidates] == [Dropped(DropReason.UNREVIEWED)]
    assert summary_counts(run) == (1, 0, 1)
    assert run.summary.spent_usd == paid_for(client) > 0
    assert (world.root / sheet_path(TOPIC)).is_file()


@pytest.mark.parametrize("kind", ["criteria", "overlap"])
def test_the_message_of_a_failed_review_is_nowhere_a_person_could_see_it(
    world: World, kind: str
) -> None:
    said = "the model said no to"

    def explode(call: Call) -> BaseException | None:
        return RuntimeError(f"{said}: {call.content}") if call.kind == kind else None

    run = generated(world, ScriptedClient(fail=explode), size=SIZE)

    done = GenerationDone(
        topic=run.topic,
        summary=run.summary,
        sheet=sheet_location(world.root, run.topic),
        confirmed_usd=run.confirmed_usd,
    )
    printed = "".join(p.stdout + p.stderr for p in (render(done, False), render(done, True)))
    assert said not in repr(run) + printed + (world.root / staging_path(TOPIC)).read_text("utf-8")
    assert said not in (world.root / sheet_path(TOPIC)).read_text("utf-8")


def test_an_unreviewed_candidate_is_never_in_the_would_be_set(world: World) -> None:
    client = failing_client(FAILURES[StoppedBy.FAILED], kind="criteria", candidate=SECOND)
    generated(world, client, size=SIZE)

    outcome = outcome_of(staged(world), ())

    assert [c.candidate_id for c in outcome.members] == [staged(world).candidates[0].candidate_id]
    assert outcome.spares == ()


def test_the_sheet_says_in_words_what_unreviewed_means(world: World) -> None:
    client = failing_client(FAILURES[StoppedBy.FAILED], kind="criteria", candidate=SECOND)
    generated(world, client, size=SIZE)

    sheet = (world.root / sheet_path(TOPIC)).read_text(encoding="utf-8")

    assert "dropped: unreviewed" in sheet
    assert "the run stopped before this candidate's review finished" in sheet


def test_the_staging_file_reads_back_a_row_dropped_unreviewed(world: World) -> None:
    client = failing_client(FAILURES[StoppedBy.FAILED], kind="overlap", candidate=SECOND)
    generated(world, client, size=SIZE)
    staging = staged(world)

    assert parse_staging(render_staging(staging)) == staging


def test_unreviewed_is_a_tenth_reason_that_a_reviewer_cannot_give() -> None:
    reply = json.dumps({"verdict": "drop", "reason": "unreviewed"})

    assert prompts.parse_verdict(reply) == prompts.Unparseable()
    assert len(prompts.REVIEWER_REASONS) == 6
    assert DropReason.UNREVIEWED not in prompts.REVIEWER_REASONS
    assert len(DropReason) == 10
    with pytest.raises(ValueError, match="cannot drop"):
        prompts.Dropped(DropReason.UNREVIEWED)


# --- No call is started whose ceiling would pass the amount ------------------------------------


@dataclass
class InflatedClient(ScriptedClient):
    """A client whose responses report ``factor`` times the tokens the scripted ones do."""

    factor: int = 1

    def complete(self, **kwargs: Any) -> Completion:
        completion = super().complete(**kwargs)
        usage = TokenUsage(
            input_tokens=completion.usage.input_tokens * self.factor,
            output_tokens=completion.usage.output_tokens * self.factor,
        )
        self.calls[-1] = replace(self.calls[-1], usage=usage)
        return Completion(text=completion.text, usage=usage)


def own_ceiling_usd(call: Call) -> float:
    """What the call could cost at most: its prompt in bytes in, its maximum out."""
    prompt = len(call.system.encode()) + len(call.content.encode())
    return usd_of(JUDGE_SNAPSHOT, Tokens(prompt, call.max_tokens))


def amount_confirmed(world: World) -> float:
    return make_plan(world, size=SIZE).estimate.usd


def test_no_call_starts_once_the_recorded_spend_and_its_ceiling_pass_the_amount(
    world: World,
) -> None:
    confirmed = amount_confirmed(world)
    client = InflatedClient(factor=3)

    run = walk_it(world, client, make_plan(world, size=SIZE, confirmed_usd=confirmed))

    assert run.summary.stopped_by is StoppedBy.CONFIRMED_AMOUNT
    recorded = 0.0
    for call in client.calls:
        assert recorded + own_ceiling_usd(call) <= confirmed
        recorded += reported_usd([call])
    assert run.summary.spent_usd == reported_usd(client.calls)


def test_a_call_whose_ceiling_would_pass_the_amount_is_not_started_and_its_candidate_is_unreviewed(
    world: World,
) -> None:
    confirmed = amount_confirmed(world)
    client = InflatedClient(factor=10_000)

    run = walk_it(world, client, make_plan(world, size=SIZE, confirmed_usd=confirmed))

    assert [call.kind for call in client.calls] == ["generator"]
    assert reported_usd(client.calls) > confirmed
    assert run.summary.stopped_by is StoppedBy.CONFIRMED_AMOUNT
    assert [c.verdict for c in staged(world).candidates] == [Dropped(DropReason.UNREVIEWED)]
    assert summary_counts(run) == (1, 0, 1)
    assert run.summary.spent_usd == reported_usd(client.calls)


def test_a_run_inside_its_ceilings_still_stops_where_it_stopped(world: World) -> None:
    confirmed = amount_confirmed(world)

    run = walk_it(world, ScriptedClient(), make_plan(world, size=SIZE, confirmed_usd=confirmed))

    assert run.summary.stopped_by is StoppedBy.TARGET
    assert run.summary.by_reason[DropReason.UNREVIEWED] == 0


# --- A response with no usage costs nothing and breaks nothing ---------------------------------

NO_USAGE: dict[str, Callable[[], Any]] = {
    "null counts": lambda: TokenUsage(input_tokens=None, output_tokens=None),  # type: ignore[arg-type]
    "no usage at all": lambda: None,
}


@dataclass
class UsagelessClient(ScriptedClient):
    """A client whose ``at``-th response reports no usage; the call is recorded as costing nothing."""

    at: int = 4
    usage: Callable[[], Any] = lambda: None

    def complete(self, **kwargs: Any) -> Completion:
        completion = super().complete(**kwargs)
        if len(self.calls) != self.at:
            return completion
        self.calls[-1] = replace(self.calls[-1], usage=TokenUsage(0, 0))
        return Completion(text=completion.text, usage=self.usage())


@pytest.mark.parametrize("kind", NO_USAGE)
def test_a_response_with_no_usage_counts_as_zero_tokens_and_the_run_keeps_what_it_wrote(
    world: World, kind: str
) -> None:
    client = UsagelessClient(at=4, usage=NO_USAGE[kind])

    run = generated(world, client, size=SIZE)

    assert run.summary.spent_usd == reported_usd(client.calls)
    assert run.summary.stopped_by is StoppedBy.TARGET
    assert run.summary.accepted == FIFTH


def test_a_cut_reply_that_reported_no_usage_counts_as_zero_and_is_still_unparseable(
    world: World,
) -> None:
    def without_usage(call: Call) -> BaseException:
        return LLMIncompleteResponseError(ErrorCode.LLM_API_ERROR, "cut")

    client = failing_client(without_usage, kind="generator", candidate=SECOND)

    run = generated(world, client, size=SIZE)

    assert run.summary.spent_usd == reported_usd(
        [call for call in client.calls if call is not client.of_kind("generator")[1]]
    )
    assert run.summary.by_reason[DropReason.UNPARSEABLE] == 1


# --- A first request that fails, with nothing reported as billed -------------------------------


def test_a_first_request_that_fails_refuses_in_words_that_say_nothing_was_written_or_billed(
    world: World,
) -> None:
    client = failing_client(FAILURES[StoppedBy.FAILED], candidate=1)

    result = walk_it(world, client, size=SIZE)

    assert isinstance(result, Refused)
    assert result.reason is RefusalReason.FAILED_NOTHING_BILLED
    printed = refusals.refusal(result)
    assert "nothing was written" in printed and "billed" in printed
    assert not (world.root / staging_path(TOPIC)).exists()
    assert not (world.root / sheet_path(TOPIC)).exists()
    assert len(client.calls) == 1


def test_the_refusal_of_a_failed_act_in_general_never_says_that_nothing_was_billed() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.FAILED))

    assert printed.startswith("knotica: the canary act failed; no detail is shown")
    assert "some may have been billed" in printed
    assert "nothing was written" not in printed and "before any request" not in printed
