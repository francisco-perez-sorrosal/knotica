"""The price table prices every model the harness pins, and the strict lookup refuses the rest.

An ordinary run keeps the lenient reading (an unpriced override contributes nothing and the
token ceiling stays the guard). A repeat run cannot afford that: it prices its own spend
before it starts, so an unpriced model must stop it, naming the model. The fitness below
fails, naming each model, the day a pinned default has no entry.
"""

import pytest

from knotica.evals.config import JUDGE_SNAPSHOT, WORKER_SNAPSHOT
from knotica.evals.harness.accounting import (
    _MODEL_PRICING_USD_PER_MTOK,
    _UsageAccountingClient,
    price_of,
    unpriced_pinned_models,
)
from knotica.evals.llm import Completion, FakeLLMClient, Message, TokenUsage

UNPRICED_SNAPSHOT = "claude-model-nobody-priced"


def test_every_pinned_default_model_has_a_price() -> None:
    unpriced = unpriced_pinned_models()

    assert unpriced == (), f"pinned models with no entry in the price table: {', '.join(unpriced)}"


def test_the_judge_is_priced_at_two_and_ten_dollars_per_million_tokens() -> None:
    assert price_of(JUDGE_SNAPSHOT) == (2.0, 10.0)


def test_the_answerer_is_priced_at_one_and_five_dollars_per_million_tokens() -> None:
    assert price_of(WORKER_SNAPSHOT) == (1.0, 5.0)


def test_the_strict_lookup_names_a_model_the_table_does_not_price() -> None:
    with pytest.raises(ValueError, match=UNPRICED_SNAPSHOT):
        price_of(UNPRICED_SNAPSHOT)


def test_the_fitness_names_each_pinned_model_missing_from_the_table() -> None:
    only_the_judge = {JUDGE_SNAPSHOT: (2.0, 10.0)}

    assert unpriced_pinned_models(only_the_judge) == (WORKER_SNAPSHOT,)
    assert unpriced_pinned_models({}) == (JUDGE_SNAPSHOT, WORKER_SNAPSHOT)


def test_an_ordinary_run_still_prices_an_unpriced_model_at_zero() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    client = _UsageAccountingClient(FakeLLMClient(Completion(text="ok", usage=usage)))
    client.complete(
        snapshot=UNPRICED_SNAPSHOT,
        system="",
        messages=[Message(role="user", content="hi")],
        max_tokens=1,
    )

    assert client.cost_usd(_MODEL_PRICING_USD_PER_MTOK) == 0.0
