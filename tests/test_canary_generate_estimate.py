"""What a canary generation would cost: the estimate ``knotica.evals.canary.generate`` plans with.

The estimate is a ceiling, priced here by hand: a candidate is three calls, each as long as its
prompt in bytes and as its maximum output, and the candidates priced are the costliest eligible
ones, so the figure is the same whatever seed is drawn. The vault is the plan's own test file's.
"""

import pytest

import test_canary_generate_plan as plan_tests
from knotica.evals.canary.prompts import (
    CRITERIA_REVIEW_MAX_TOKENS,
    GENERATOR_MAX_TOKENS,
    OVERLAP_REVIEW_MAX_TOKENS,
    Candidate,
    Request,
    criteria_review_request,
    generator_request,
    overlap_review_request,
)
from knotica.evals.config import JUDGE_SNAPSHOT, WORKER_SNAPSHOT
from knotica.evals.harness.accounting import price_of
from test_canary_generate_plan import (
    ELIGIBLE_AT_FIRST,
    OTHER_SEED,
    SEED,
    STORED_AT_FIRST,
    World,
    planned,
    prose,
    put_golden,
)

#: The plan's own test file's fixture, which these tests run against.
world = plan_tests.world

#: What a stand-in candidate's three fields take in a review prompt: one byte each, before
#: the bound on what a real candidate adds.
STAND_IN = "x"


def prompt_bytes(request: Request) -> int:
    return len(request.system.encode()) + len(request.message.content.encode())


def hand_estimate(
    texts: list[str], held: tuple[str, ...], rates: tuple[float, float]
) -> tuple[int, int, float]:
    """Tokens in, tokens out and dollars for the candidates written from ``texts``, by hand.

    Each candidate is three calls. The generator's input is its prompt's bytes and its output
    the generator's maximum; each review's input is its prompt's bytes (a stand-in candidate)
    plus the generator's maximum, as the candidate it will be shown came out of one reply of
    that size, and its output the review's maximum.
    """
    tokens_in = tokens_out = 0
    for text in texts:
        candidate = Candidate(STAND_IN, STAND_IN, STAND_IN)
        tokens_in += prompt_bytes(generator_request(text))
        tokens_in += prompt_bytes(criteria_review_request(candidate, text)) + GENERATOR_MAX_TOKENS
        tokens_in += prompt_bytes(overlap_review_request(STAND_IN, STAND_IN, held))
        tokens_in += GENERATOR_MAX_TOKENS
        tokens_out += GENERATOR_MAX_TOKENS + CRITERIA_REVIEW_MAX_TOKENS + OVERLAP_REVIEW_MAX_TOKENS
    rate_in, rate_out = rates
    return tokens_in, tokens_out, (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000


def costliest(texts: list[str], held: tuple[str, ...], count: int) -> list[str]:
    """The ``count`` texts whose candidates cost most, by the hand estimate of each alone."""
    rates = price_of(JUDGE_SNAPSHOT)
    return sorted(texts, key=lambda text: hand_estimate([text], held, rates)[2], reverse=True)[
        :count
    ]


def test_the_estimate_prices_the_costliest_candidates_twice_the_target_three_calls_each_at_their_ceilings(
    world: World,
) -> None:
    held = ("Which ferry crossed the strait first?", "How wide is the strait at its mouth?")
    put_golden(world, *held)
    result = planned(world, ref=world.first, size=1)
    eligible = [prose(key, STORED_AT_FIRST[key]) for key in ELIGIBLE_AT_FIRST]
    priced_texts = costliest(eligible, held, 4)

    tokens_in, tokens_out, usd = hand_estimate(priced_texts, held, price_of(JUDGE_SNAPSHOT))

    assert result.target == 2
    assert tokens_out == 4 * (1024 + 2048 + 256)
    assert result.estimate.candidates_priced == 4
    assert result.estimate.basis == "ceiling"
    assert result.estimate.usd == pytest.approx(usd, rel=1e-12)
    assert tokens_in > 0


def test_the_estimate_is_the_same_whatever_seed_is_drawn_so_a_previewed_amount_covers_any_run(
    world: World,
) -> None:
    previewed = planned(world, ref=world.first, seed=SEED)
    another = planned(world, ref=world.first, seed=OTHER_SEED)
    assert set(previewed.selection.order[:4]) != set(another.selection.order[:4]), (
        "the two seeds must put different records first, or the test proves nothing"
    )

    assert another.estimate.usd == previewed.estimate.usd
    confirmed = planned(
        world, ref=world.first, seed=OTHER_SEED, confirmed_usd=previewed.estimate.usd
    )
    assert confirmed.confirmed_usd == previewed.estimate.usd


def test_the_questions_the_other_sets_hold_are_part_of_what_the_overlap_review_reads(
    world: World,
) -> None:
    without = planned(world, ref=world.first, size=1).estimate.usd
    put_golden(world, "Which ferry crossed the strait first?" * 40)

    with_golden = planned(world, ref=world.first, size=1)

    assert with_golden.estimate.usd > without
    assert with_golden.held_questions == ("Which ferry crossed the strait first?" * 40,)


def test_with_fewer_eligible_records_than_candidates_to_price_it_prices_the_records_there_are(
    world: World,
) -> None:
    result = planned(world, ref=world.first, size=42)

    assert result.target == 53
    assert result.estimate.candidates_priced == len(ELIGIBLE_AT_FIRST) == 5


def test_a_model_is_priced_at_its_own_rates(world: World) -> None:
    cheaper = planned(world, judge=WORKER_SNAPSHOT).estimate.usd
    dearer = planned(world, judge=JUDGE_SNAPSHOT).estimate.usd

    assert 0 < cheaper < dearer
