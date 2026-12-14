"""The walk's other ways to end (``knotica.evals.canary.walk``): a failure, an interrupt, every reply counted.

The owner pays for a generation, so a request that fails at the fortieth candidate, or a person
pressing interrupt, must leave the thirty-nine paid for in the two local files, with the summary
saying why it stopped, and must start no further call. The same walk counts every generator reply
it paid for in the summary, the ones that leave no row to keep included, and judges equal text on
the text as the writer will store it. The scripted client and the vault are the walk's own
test file's; every record, question and answer is invented.
"""

from collections.abc import Callable
from datetime import date

import pytest

from knotica.core.scrub import scrub as writers_scrub
from knotica.evals.canary.generate import Plan, Tokens, candidate_tokens, usd_of
from knotica.evals.canary.output import GenerationDone, Refused, render, sheet_location
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.seal import DropReason, StoppedBy, sheet_path, staging_path
from knotica.evals.canary.signing import StoredAt, stored_members, summarise
from knotica.evals.canary.staging import Accepted, Dropped, Unrowed
from knotica.evals.canary.summary import PrincipalId, PrincipalRef
from knotica.evals.canary.walk import run_generation
from knotica.evals.config import JUDGE_SNAPSHOT
import test_canary_generate_walk as walk_tests
from test_canary_generate_walk import (
    KEYS,
    RUNNER,
    TODAY,
    TOPIC,
    Call,
    ScriptedClient,
    World,
    drop_reply,
    fields_for,
    generated,
    make_plan,
    marker,
    put_golden,
    staged,
    walk_it,
)

#: The walk's own test file's fixtures, which these tests run against: a vault and no ambient git settings.
world = walk_tests.world
_blind_git = walk_tests._blind_git

#: How many accepted candidates the size asks for; the walk draws a quarter more, so a fifth is asked.
SIZE = 4
FIFTH = SIZE + 1
FAILURE_WORD = "zzthefailurewordzz"

#: How the two ways to stop are raised, from the call that is being made: the message holds the
#: whole text of the call, which a failure of a real client may do.
FAILURES: dict[StoppedBy, Callable[[Call], BaseException]] = {
    StoppedBy.FAILED: lambda call: RuntimeError(f"{FAILURE_WORD} {call.content}"),
    StoppedBy.INTERRUPTED: lambda call: KeyboardInterrupt(f"{FAILURE_WORD} {call.content}"),
}


def failing_client(
    failure: Callable[[Call], BaseException], *, kind: str = "generator", candidate: int = FIFTH
) -> ScriptedClient:
    """A client that raises on the ``kind`` call of its ``candidate``-th candidate."""
    client = ScriptedClient()
    client.fail = lambda call: (
        failure(call) if call.kind == kind and len(client.of_kind(kind)) == candidate else None
    )
    return client


def paid_for(client: ScriptedClient) -> float:
    """What the calls that returned cost: every call but the last, which is the one that raised."""
    returned = client.calls[:-1]
    return usd_of(
        JUDGE_SNAPSHOT,
        Tokens(
            sum(call.usage.input_tokens + call.usage.cache_read_tokens for call in returned),
            sum(call.usage.output_tokens for call in returned),
        ),
    )


def staging_text(world: World) -> str:
    return (world.root / staging_path(TOPIC)).read_text(encoding="utf-8")


# --- A request that fails, or a person who interrupts, after some candidates were written ---------


@pytest.mark.parametrize("kind", ["generator"])
@pytest.mark.parametrize("stopped", list(FAILURES))
def test_a_stop_after_four_candidates_keeps_the_four_with_the_reason_and_what_was_spent(
    world: World, kind: str, stopped: StoppedBy
) -> None:
    client = failing_client(FAILURES[stopped], kind=kind)

    run = generated(world, client, size=SIZE)

    staging = staged(world)
    assert len(staging.candidates) == SIZE
    assert staging.stopped_by is run.summary.stopped_by is stopped
    assert (run.summary.candidates, run.summary.accepted) == (SIZE, SIZE)
    assert staging.spent_usd == run.summary.spent_usd == paid_for(client)
    assert (world.root / sheet_path(TOPIC)).is_file()
    assert client.calls[-1].kind == kind


@pytest.mark.parametrize("stopped", list(FAILURES))
def test_no_call_is_started_after_the_one_that_failed(world: World, stopped: StoppedBy) -> None:
    client = failing_client(FAILURES[stopped])

    generated(world, client, size=SIZE)

    assert client.calls[-1].kind == "generator"
    assert len(client.of_kind("generator")) == FIFTH
    assert len(client.calls) == 3 * SIZE + 1


@pytest.mark.parametrize("stopped", list(FAILURES))
def test_the_text_in_the_exceptions_message_is_nowhere_the_person_could_see_it(
    world: World, stopped: StoppedBy
) -> None:
    client = failing_client(FAILURES[stopped])

    run = generated(world, client, size=SIZE)

    fifth = client.of_kind("generator")[-1].record
    assert fifth is not None
    done = GenerationDone(
        topic=run.topic,
        summary=run.summary,
        sheet=sheet_location(world.root, run.topic),
        confirmed_usd=run.confirmed_usd,
    )
    printed = [render(done, as_json) for as_json in (False, True)]
    header = staging_text(world).split("\n")[0]
    seen = repr(run) + header + "".join(p.stdout + p.stderr for p in printed)
    assert FAILURE_WORD not in seen + staging_text(world)
    assert marker(fifth) not in seen + staging_text(world)


def test_a_failure_at_the_first_candidate_is_the_closed_refusal_and_writes_nothing(
    world: World,
) -> None:
    client = failing_client(FAILURES[StoppedBy.FAILED], candidate=1)

    result = walk_it(world, client, size=SIZE)

    shown = repr(result) + "".join(
        p.stdout + p.stderr for p in (render(result, False), render(result, True))
    )
    assert isinstance(result, Refused) and result.reason is RefusalReason.FAILED_NOTHING_BILLED
    assert FAILURE_WORD not in shown and marker(KEYS[0]) not in shown
    assert len(client.calls) == 1
    assert not (world.root / staging_path(TOPIC)).exists()
    assert not (world.root / sheet_path(TOPIC)).exists()


def test_an_interrupt_before_any_candidate_is_written_is_left_to_the_command_and_writes_nothing(
    world: World,
) -> None:
    client = failing_client(FAILURES[StoppedBy.INTERRUPTED], candidate=1)

    with pytest.raises(KeyboardInterrupt):
        walk_it(world, client, size=SIZE)

    assert len(client.calls) == 1
    assert not (world.root / staging_path(TOPIC)).exists()
    assert not (world.root / sheet_path(TOPIC)).exists()


def test_the_ends_that_are_not_failures_are_what_they_were(world: World) -> None:
    reached = generated(world, ScriptedClient(), size=1)
    exhausted = generated(world, ScriptedClient(), size=len(KEYS))

    assert reached.summary.stopped_by is StoppedBy.TARGET
    assert exhausted.summary.stopped_by is StoppedBy.RECORDS_EXHAUSTED


# --- Every reply paid for is counted ------------------------------------------------------------------


def test_replies_that_leave_no_row_are_counted_in_candidates_dropped_and_by_reason(
    world: World,
) -> None:
    order = make_plan(world, size=2).selection.order
    unparseable_a, kept_a, unparseable_b, repeats_kept_a, kept_b, kept_c = order[:6]
    leaked = "zzoutsidetheformatzz"
    drafts: dict[str, dict[str, str] | str] = {
        unparseable_a: f'{{"question": "{leaked}"}}',
        unparseable_b: f"not json at all {leaked}",
        repeats_kept_a: fields_for(kept_a),
    }

    run = generated(world, ScriptedClient(drafts=drafts), size=2)

    summary = run.summary
    assert (summary.candidates, summary.accepted, summary.dropped) == (6, 3, 3)
    assert summary.by_reason[DropReason.UNPARSEABLE] == 2
    assert summary.by_reason[DropReason.EQUAL_TEXT] == 1
    assert sum(summary.by_reason.values()) == summary.dropped
    staging = staged(world)
    assert [c.citation_key for c in staging.candidates] == [kept_a, kept_b, kept_c]
    assert staging.unrowed == Unrowed(unparseable=2, equal_text=1)
    sheet = (world.root / sheet_path(TOPIC)).read_text(encoding="utf-8")
    assert leaked not in staging_text(world) + sheet
    assert staging_text(world).count(fields_for(kept_a)["question"]) == 1


def test_the_summary_computed_again_from_the_file_counts_them_the_same(world: World) -> None:
    order = make_plan(world, size=1).selection.order
    drafts: dict[str, dict[str, str] | str] = {order[0]: "{}", order[2]: fields_for(order[1])}
    run = generated(world, ScriptedClient(drafts=drafts), size=1)
    stored_by = StoredAt(
        principal=PrincipalRef(kind="human", id=PrincipalId("test-owner")), date=date(2026, 1, 1)
    )

    again = summarise(staged(world), (), {key: stored_by for key in KEYS}, writers_scrub)

    assert (again.candidates, again.dropped) == (run.summary.candidates, run.summary.dropped)
    assert again.by_reason == run.summary.by_reason
    assert again.digest == run.summary.digest


# --- Equal text is judged on the text as it will be stored ------------------------------------------------

SECRET_A = "AK" + "IA" + "B" * 16
SECRET_B = "AK" + "IA" + "C" * 16


def test_the_two_secrets_of_these_tests_are_one_text_once_scrubbed() -> None:
    assert writers_scrub(SECRET_A)[0] == writers_scrub(SECRET_B)[0] != SECRET_A


def test_two_candidates_that_differ_only_inside_what_the_scrub_replaces_are_one_equal_text_drop(
    world: World,
) -> None:
    first, second = make_plan(world, size=2).selection.order[:2]
    drafts: dict[str, dict[str, str] | str] = {
        first: fields_for(first, question=f"Which figure sits under {SECRET_A} in the ledger"),
        second: fields_for(second, question=f"Which figure sits under {SECRET_B} in the ledger"),
    }
    client = ScriptedClient(drafts=drafts)

    run = generated(world, client, size=2)

    staging = staged(world)
    verdicts = {c.citation_key: c.verdict for c in staging.candidates}
    assert isinstance(verdicts[first], Accepted)
    assert verdicts[second] == Dropped(DropReason.EQUAL_TEXT)
    assert second not in [call.record for call in client.of_kind("criteria")]
    assert run.summary.by_reason[DropReason.EQUAL_TEXT] == 1
    members = stored_members(staging, (), writers_scrub)
    assert len({member.id for member in members}) == len(members) == 2


def test_a_question_that_equals_another_sets_only_once_scrubbed_is_dropped_before_review(
    world: World,
) -> None:
    put_golden(world, f"Which figure sits under {writers_scrub(SECRET_A)[0]} in the ledger")
    first = make_plan(world).selection.order[0]
    drafts: dict[str, dict[str, str] | str] = {
        first: fields_for(first, question=f"Which figure sits under {SECRET_B} in the ledger")
    }
    client = ScriptedClient(drafts=drafts)

    generated(world, client)

    assert staged(world).candidates[0].verdict == Dropped(DropReason.EQUAL_TEXT)
    assert first not in [call.record for call in client.of_kind("criteria")]


# --- A set that cannot be stored as signed ---------------------------------------------------------------


def test_a_set_the_scrub_would_change_again_is_the_refusal_of_its_own_and_nothing_is_written(
    world: World,
) -> None:
    def never_settles(text: str) -> tuple[str, list[object]]:
        return text + "!", []

    result = run_generation(
        make_plan(world, size=2),
        ScriptedClient(),
        vcs=world.vcs,
        store=world.store,
        principal=RUNNER,
        generated_on=TODAY,
        scrub=never_settles,
    )

    assert isinstance(result, Refused) and result.reason is RefusalReason.UNSTORABLE_SET
    assert result.reason.value == "unstorable-set"
    assert not (world.root / staging_path(TOPIC)).exists()
    assert not (world.root / sheet_path(TOPIC)).exists()


# --------------------------------------------------------------------------------------
# The amount: no candidate starts whose calls at their ceilings would pass it
# --------------------------------------------------------------------------------------


def tiny_drafts(plan: Plan) -> dict[str, dict[str, str]]:
    """One byte per field, so that a review's prompt is no longer than the one the estimate prices."""
    return {
        key: {"question": letter, "reference_answer": "x", "support": "x"}
        for key, letter in zip(plan.selection.order, "abcdefgh", strict=True)
    }


def ceiling_usd(plan: Plan, keys: tuple[str, ...]) -> float:
    """What the candidates written from ``keys`` cost with every one of their calls at its ceiling."""
    total = Tokens(0, 0)
    for key in keys:
        total += candidate_tokens(plan.texts[key], plan.held_questions)
    return usd_of(JUDGE_SNAPSHOT, total)


def test_no_candidate_is_started_whose_calls_at_their_ceilings_would_pass_the_amount(
    world: World,
) -> None:
    estimate = make_plan(world, confirmed_usd=None).estimate
    assert estimate.candidates_priced == 4
    plan = make_plan(world, confirmed_usd=estimate.usd)
    order = plan.selection.order
    assert ceiling_usd(plan, order[:4]) <= estimate.usd < ceiling_usd(plan, order[:5]), (
        "the amount must cover four candidates of this order at their ceilings and not a fifth"
    )
    client = ScriptedClient(drafts=tiny_drafts(plan), overlap_default=drop_reply("overlap"))

    run = generated(world, client, size=1, confirmed_usd=estimate.usd)

    assert run.summary.stopped_by is StoppedBy.CONFIRMED_AMOUNT
    assert [call.record for call in client.of_kind("generator")] == list(order[:4])
    assert len(client.calls) == 12
    assert run.summary.spent_usd == ceiling_usd(plan, order[:4])
    assert run.confirmed_usd == estimate.usd
