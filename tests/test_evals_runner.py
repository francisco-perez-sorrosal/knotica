"""Behavioral spec for the eval baseline runner (``MessagesApiRunner``).

The runner is the headless replacement for the MCP query brain: given a store, a
topic, and a question, it resolves the vault's own ``query.md`` prompt, retrieves
relevant pages in-process, drives one LLM call, and returns a ``Prediction``
whose token ``usage`` is faithful to what the model reported. These tests pin
that behaviour from the acceptance criteria, not the implementation:

- **The vault's editable artifact is what gets driven.** The resolved
  ``query.md`` body reaches the model verbatim -- the thing being scored is the
  wiki's own (evolvable) query prompt, never a hardcoded copy.
- **Retrieval is real and feeds the model.** Search + ``read_page`` run in
  process against the vault fixture, and the retrieved page content (the source
  keys the answer must cite) reaches the model call.
- **Cost accounting is faithful.** ``Prediction.usage`` carries the model's
  exact reported token counts -- never rounded, never hand-converted.
- **Determinism knobs are honoured on every call.** ``temperature`` is ``0`` and
  the model ``snapshot`` is the caller-supplied one -- no model id is baked into
  the runner.
- **Malformed output fails loudly and typed.** A response the runner cannot parse
  raises the house typed error rather than crashing with a raw parser exception.

Zero network throughout: the LLM is a ``FakeLLMClient`` (canned completions,
zero wire), retrieval is filesystem + subprocess (OS pipes, not sockets), and an
autouse guard turns any socket creation into a loud failure.

Written concurrently with the runner implementation (disjoint files), so at the
first run the ``knotica.evals.runner`` import fails until the implementer lands
the module -- the intended RED handshake. The runner *protocol* (``run(store,
topic, question) -> Prediction``), the ``Prediction`` field shape, and the
``MessagesApiRunner(llm_client, worker_snapshot)`` constructor are fixed by
``SYSTEMS_PLAN`` interfaces. The one genuinely implementer-owned surface -- the
*shape* of the structured model output the runner parses into answer+citations
-- is pinned below to the most natural reading (JSON with ``answer`` +
``citations``) in a single builder; a mismatch surfaces as a loud failure at the
integration checkpoint, reconciled there. See ``# PINNED INTERFACE`` below.
"""

import json
import socket

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import topic_relative_page_name
from knotica.core.prompts import resolve_prompt
from knotica.evals.cache import ResponseCache
from knotica.evals.llm import Completion, FakeCall, FakeLLMClient, TokenUsage
from knotica.evals.runner import (
    _SYNTHESIS_JSON_SCHEMA,
    _synthesis_prompt_hash,
    DEFAULT_MAX_PAGES,
    MalformedResponseError,
    MessagesApiRunner,
    Prediction,
)
from knotica.search import RipgrepBackend
from knotica.search.retrieval import retrieve_search_results
from knotica.store import LocalFSStore

#: The template vault's demo topic, with entity pages and a stored source
#: (``sources/agentic-systems/wang2024awm.md``) whose key the answers cite.
TOPIC = "agentic-systems"

#: A distinctive, caller-supplied model id. Asserting the recorded call used
#: exactly this sentinel proves the snapshot flows from the caller and no model
#: string is hardcoded in the runner.
WORKER_SNAPSHOT = "worker-snapshot-sentinel-4-6-20260715"

#: A citation key that resolves to ``sources/agentic-systems/wang2024awm.md`` and
#: appears in the demo pages' claim lines -- present in the vault, absent from
#: ``query.md`` and from the questions below, so finding it in the model call is
#: proof that retrieved page *content* (not just the prompt) reached the model.
RETRIEVED_SOURCE_KEY = "wang2024awm"

#: A question rich in terms distinctive to ``agentic-systems/agent-memory.md``
#: (abstracted, routine, memory, agent, reuse, tasks), so in-process search
#: reliably retrieves that page regardless of how the runner builds its terms.
RETRIEVAL_QUESTION = "How does abstracted routine memory improve an agent's reuse across tasks?"


@pytest.fixture(autouse=True)
def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any socket creation in this module fail loudly.

    The runner must reach the network only through its injected LLM client, and
    the fake never does. Retrieval uses the filesystem and (optionally) a
    ripgrep subprocess -- OS pipes, not ``socket.socket`` -- so blocking sockets
    turns any accidental real network attempt into a hard failure without
    touching legitimate retrieval.
    """

    def _blocked(*args: object, **kwargs: object) -> object:
        raise RuntimeError("network access is forbidden in the eval runner test suite")

    monkeypatch.setattr(socket, "socket", _blocked)


# ---------------------------------------------------------------------------
# PINNED INTERFACE (documented negotiable -- see module docstring)
#
# `Completion` carries only `text` + `usage`, so the runner parses the answer and
# its citations out of the completion text. The *transport shape* of that
# structured output was the implementer's call; it was pinned here to the most
# natural reading -- a JSON object whose keys mirror `Prediction`'s own fields
# (`answer`, `citations`) -- and the shipped runner converged on exactly that
# shape, so this builder is now a faithful mirror of the contract. The one point
# that diverged was the malformed-output error *type*: the runner raises its own
# `MalformedResponseError(ValueError)` (aligned with the codebase's parse-error
# convention, cf. `page.FrontmatterParseError`), not the house `KnoticaError`;
# the test below asserts that actual typed contract.
# ---------------------------------------------------------------------------


def _usage(*, input_tokens: int = 17, output_tokens: int = 42) -> TokenUsage:
    return TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens)


def _structured_completion(
    *, answer: str, citations: list[str], usage: TokenUsage | None = None
) -> Completion:
    payload = json.dumps({"answer": answer, "citations": list(citations)})
    return Completion(text=payload, usage=usage if usage is not None else _usage())


def _runner(fake: FakeLLMClient) -> MessagesApiRunner:
    return MessagesApiRunner(llm_client=fake, worker_snapshot=WORKER_SNAPSHOT)


def _store(vault) -> LocalFSStore:  # noqa: ANN001 -- vault is a pytest tmp Path fixture
    return LocalFSStore(vault)


def _assembled_prompt(call: FakeCall) -> str:
    """Everything the model saw on one call: the system prompt plus every turn.

    Placement-agnostic -- whether the runner puts material in ``system`` or in a
    user message, the delivered text is here.
    """
    return call.system + "\n" + "\n".join(message.content for message in call.messages)


# ---------------------------------------------------------------------------
# The runner returns a Prediction carrying the model's answer and citations
# ---------------------------------------------------------------------------


def test_run_returns_a_prediction_with_the_models_answer_and_citations(
    template_vault,
) -> None:
    canned = _structured_completion(
        answer="Agent memory distils abstracted routines from past experience.",
        citations=[RETRIEVED_SOURCE_KEY],
    )
    runner = _runner(FakeLLMClient(canned))

    prediction = runner.run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert isinstance(prediction, Prediction), "run() returns the runner's Prediction type"
    assert prediction.answer == "Agent memory distils abstracted routines from past experience."
    assert prediction.citations == [RETRIEVED_SOURCE_KEY]


# ---------------------------------------------------------------------------
# The vault's own query.md prompt is delivered to the model verbatim
# ---------------------------------------------------------------------------


def test_run_delivers_the_vaults_query_prompt_verbatim_to_the_model(
    template_vault,
) -> None:
    # The thing being scored must be the vault's editable query artifact, not a
    # hardcoded copy -- so the resolved query.md body must reach the model as-is.
    store = _store(template_vault)
    expected_prompt = resolve_prompt(store, "query", TOPIC).body
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    _runner(fake).run(store, TOPIC, RETRIEVAL_QUESTION)

    assert fake.call_count == 1, "the runner drives exactly one model call per question"
    assembled = _assembled_prompt(fake.calls[0])
    assert expected_prompt in assembled, (
        "the resolved query.md body must reach the model verbatim, proving the "
        "scored artifact is the vault's own editable query prompt"
    )


# ---------------------------------------------------------------------------
# Retrieved page content (not just the prompt) reaches the model
# ---------------------------------------------------------------------------


def test_run_feeds_retrieved_page_content_to_the_model(template_vault) -> None:
    # A headless query must retrieve pages in-process and let the model see their
    # content -- the source keys it needs to cite. `wang2024awm` lives only in
    # the retrieved page's body, not in query.md or the question, so its presence
    # in the model call is attributable to real retrieval feeding the model.
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[RETRIEVED_SOURCE_KEY]))

    _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assembled = _assembled_prompt(fake.calls[0])
    assert RETRIEVED_SOURCE_KEY in assembled, (
        "content retrieved from the vault (the citable source key) must reach the "
        f"model call; {RETRIEVED_SOURCE_KEY!r} was not found in the assembled prompt"
    )


# ---------------------------------------------------------------------------
# Retrieval trace on Prediction.pages (R2 namespace-match, rank order)
# ---------------------------------------------------------------------------


def _expected_pages(vault) -> tuple[str, ...]:  # noqa: ANN001 -- vault is a pytest tmp Path fixture
    """Independently recompute the expected retrieval trace for the fixture question.

    Retrieval is deterministic code (search + read), so calling the same
    production retrieval path directly -- with the runner's own limit -- is a
    legitimate independent oracle for ``Prediction.pages``, not a mock of the
    unit under test.
    """
    backend = RipgrepBackend(vault)
    results = retrieve_search_results(backend, TOPIC, RETRIEVAL_QUESTION, limit=DEFAULT_MAX_PAGES)
    return tuple(topic_relative_page_name(TOPIC, result.path) for result in results)


def test_prediction_pages_matches_the_runners_own_retrieval_trace_in_rank_order(
    template_vault,
) -> None:
    # R2 (namespace mismatch) + rank-order: Prediction.pages must equal the
    # runner's own retrieval trace, normalized to the same topic_relative_page_name
    # form QARecord.pages_used uses, with index 0 the top hit.
    expected = _expected_pages(template_vault)
    assert expected, "the fixture question must retrieve at least one page for this test to matter"
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    prediction = _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert prediction.pages == expected, (
        "Prediction.pages must equal the runner's own retrieval trace, in the same "
        "rank order (index 0 = top hit) and normalized to topic_relative_page_name form; "
        f"got {prediction.pages!r}, expected {expected!r}"
    )


def test_a_warm_cache_hit_still_carries_the_retrieval_trace_and_makes_no_second_model_call(
    template_vault,
) -> None:
    # R3 regression: adding `pages` must not perturb the cache key or hit-rate --
    # retrieval runs outside the cache on every `run()`, so a warm hit must still
    # carry the identical, non-empty trace alongside zero additional model calls.
    canned = _structured_completion(
        answer="Agent memory distils abstracted routines from past experience.",
        citations=[RETRIEVED_SOURCE_KEY],
    )
    fake = FakeLLMClient(canned)
    runner = _cached_runner(fake, ResponseCache())
    store = _store(template_vault)

    first = runner.run(store, TOPIC, RETRIEVAL_QUESTION)
    second = runner.run(store, TOPIC, RETRIEVAL_QUESTION)

    assert fake.call_count == 1, (
        "adding the retrieval trace must not perturb the cache key or hit-rate; "
        f"the fake was called {fake.call_count} times"
    )
    assert second.pages, "the retrieval trace must be non-empty on the warm run too"
    assert second.pages == first.pages, (
        "a warm cache hit must still carry the identical retrieval trace as the cold run"
    )


# ---------------------------------------------------------------------------
# Token usage is carried through exactly -- the cost term's ground truth
# ---------------------------------------------------------------------------


def test_prediction_usage_equals_the_models_reported_usage_exactly(
    template_vault,
) -> None:
    canned = _structured_completion(
        answer="a",
        citations=[],
        usage=_usage(input_tokens=17, output_tokens=42),
    )
    fake = FakeLLMClient(canned)

    prediction = _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    # Exactly one call, so usage is faithful to that single reported completion --
    # pinned to exact numbers because the cost term is only trustworthy when usage
    # is carried verbatim, never rounded or hand-converted across models.
    assert fake.call_count == 1
    assert prediction.usage.input_tokens == 17
    assert prediction.usage.output_tokens == 42
    assert prediction.usage.total_tokens == 59


# ---------------------------------------------------------------------------
# Determinism knobs on every model call: temperature 0, caller's snapshot
# ---------------------------------------------------------------------------


def test_every_model_call_uses_temperature_zero(template_vault) -> None:
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert fake.calls, "the runner made at least one model call"
    assert all(call.temperature == 0.0 for call in fake.calls), (
        "every model call must use temperature 0 for determinism; "
        f"recorded temperatures were {[call.temperature for call in fake.calls]}"
    )


def test_every_model_call_uses_the_caller_supplied_snapshot(template_vault) -> None:
    # The snapshot must be the one handed to the constructor -- a hardcoded model
    # id in the runner would not equal this distinctive sentinel.
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert fake.calls, "the runner made at least one model call"
    assert all(call.snapshot == WORKER_SNAPSHOT for call in fake.calls), (
        "every model call must use the caller-supplied snapshot (no hardcoded "
        f"model string); recorded snapshots were {[call.snapshot for call in fake.calls]}"
    )


# ---------------------------------------------------------------------------
# Structured outputs: the synthesis call carries the strict answer/citations schema
# ---------------------------------------------------------------------------


def test_the_synthesis_call_enforces_the_structured_output_schema(template_vault) -> None:
    # The baseline JSON must be schema-valid at the source, not hand-formatted: the
    # runner must pass its strict answer+citations schema on the single synthesis
    # call so the Messages API constrains the model. Asserted via the fake's record.
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert fake.call_count == 1, "the runner drives exactly one synthesis call"
    assert fake.calls[0].json_schema == _SYNTHESIS_JSON_SCHEMA, (
        "the synthesis call must carry the runner's strict structured-output schema"
    )


def test_the_structured_output_schema_requires_answer_and_citations_and_forbids_extras() -> None:
    # Pin the schema contract so a silent weakening (dropping a required field or
    # allowing extra properties) is caught: the schema must exactly mirror the shape
    # `_parse_structured_answer` accepts -- string answer, array-of-strings citations.
    assert _SYNTHESIS_JSON_SCHEMA["type"] == "object"
    assert set(_SYNTHESIS_JSON_SCHEMA["required"]) == {"answer", "citations"}
    assert _SYNTHESIS_JSON_SCHEMA["additionalProperties"] is False
    properties = _SYNTHESIS_JSON_SCHEMA["properties"]
    assert properties["answer"] == {"type": "string"}
    assert properties["citations"] == {"type": "array", "items": {"type": "string"}}


# ---------------------------------------------------------------------------
# Malformed model output raises the house typed error, never a raw crash
# ---------------------------------------------------------------------------


def test_malformed_model_output_raises_a_typed_error_not_a_crash(
    template_vault,
) -> None:
    # A response the runner cannot parse into an answer+citations structure must
    # surface as a typed, named error (never a silent empty answer, never a raw
    # JSONDecodeError bubbling up). `MalformedResponseError` is the runner's
    # public typed contract for exactly this case.
    fake = FakeLLMClient(
        Completion(text="not the structured output the runner expects", usage=_usage())
    )

    with pytest.raises(MalformedResponseError):
        _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)


# ---------------------------------------------------------------------------
# A typed trust-boundary error from the LLM layer propagates uncaught
# ---------------------------------------------------------------------------


class _RaisingLLMClient:
    """An ``LLMClient`` whose ``complete`` raises the house not-configured error.

    Models the trust-boundary failure (e.g. an unusable credential) surfacing
    from the LLM layer while the runner is mid-run, to prove the runner does not
    swallow it into a generic crash.
    """

    def complete(self, **_kwargs: object) -> Completion:
        raise KnoticaError(
            ErrorCode.NOT_CONFIGURED,
            "eval is not configured to reach the model",
            fix="set ANTHROPIC_API_KEY",
        )


class _FailThenSucceedLLMClient:
    """An ``LLMClient`` that raises the truncation error once, then answers normally.

    Models the live sequence a truncated query produces: the first call fails at
    the LLM boundary, and a later call (after the operator raised the budget, or
    simply asked again) would succeed.
    """

    def __init__(self) -> None:
        self.call_count = 0

    def complete(self, **_kwargs: object) -> Completion:
        self.call_count += 1
        if self.call_count == 1:
            raise KnoticaError(
                ErrorCode.LLM_API_ERROR,
                "the call was cut off mid-answer (stop_reason: max_tokens)",
                fix="Ask a narrower question, or raise the caller's output budget.",
                retryable=False,
            )
        return _structured_completion(answer="A complete answer.", citations=[])


def test_a_failed_synthesis_is_never_written_to_the_shared_cache(
    template_vault,
) -> None:
    # The regression: the cache stores whatever `compute` returns, and the answer
    # was parsed only *after* that store. A truncated completion therefore got
    # persisted, and every later run of the same question replayed the broken text
    # from cache -- a permanent failure that no budget change could clear, because
    # max_tokens is not part of the cache key. Raising at the LLM boundary keeps
    # `compute` from returning at all, so the entry is never written and the next
    # run makes a real call.
    client = _FailThenSucceedLLMClient()
    runner = MessagesApiRunner(
        llm_client=client,  # type: ignore[arg-type]  -- structural LLMClient
        worker_snapshot=WORKER_SNAPSHOT,
        cache=ResponseCache(),
    )
    store = _store(template_vault)

    with pytest.raises(KnoticaError):
        runner.run(store, TOPIC, RETRIEVAL_QUESTION)
    prediction = runner.run(store, TOPIC, RETRIEVAL_QUESTION)

    assert client.call_count == 2, (
        "the failed call must leave no cache entry -- an identical re-run has to "
        "reach the model again, not replay a poisoned failure forever"
    )
    assert prediction.answer == "A complete answer."


def test_a_typed_llm_error_propagates_uncaught(template_vault) -> None:
    runner = _runner(_RaisingLLMClient())  # type: ignore[arg-type]  -- structural LLMClient

    with pytest.raises(KnoticaError) as excinfo:
        runner.run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert excinfo.value.code is ErrorCode.NOT_CONFIGURED, (
        "the runner must let the typed trust-boundary error propagate unchanged, "
        "not mask it as a generic mid-run failure"
    )


# ---------------------------------------------------------------------------
# The synthesis call is cached: a warm hit replays the completion, no re-billing
# ---------------------------------------------------------------------------


def _cached_runner(fake: FakeLLMClient, cache: ResponseCache) -> MessagesApiRunner:
    return MessagesApiRunner(llm_client=fake, worker_snapshot=WORKER_SNAPSHOT, cache=cache)


def test_a_second_identical_run_through_a_shared_cache_makes_no_second_model_call(
    template_vault,
) -> None:
    # The runner re-bills its whole synthesis on every re-run unless completions are
    # cached. With a shared cache, a second identical run must serve from the cache:
    # zero additional model calls, and a prediction whose text AND usage replay the
    # first run's verbatim (usage is the scalar's per-item token measure -- it must
    # be identical cold vs warm or the warm scalar drifts).
    canned = _structured_completion(
        answer="Agent memory distils abstracted routines from past experience.",
        citations=[RETRIEVED_SOURCE_KEY],
        usage=_usage(input_tokens=17, output_tokens=42),
    )
    fake = FakeLLMClient(canned)
    runner = _cached_runner(fake, ResponseCache())
    store = _store(template_vault)

    first = runner.run(store, TOPIC, RETRIEVAL_QUESTION)
    second = runner.run(store, TOPIC, RETRIEVAL_QUESTION)

    assert fake.call_count == 1, (
        "the warm synthesis cache serves the second identical run with zero "
        f"additional model calls; the fake was called {fake.call_count} times"
    )
    assert second.answer == first.answer, "the cache hit replays the answer text verbatim"
    assert second.citations == first.citations, "the cache hit replays the citations verbatim"
    assert second.usage == first.usage, (
        "the cache hit replays the original token usage verbatim -- the scalar's "
        "per-item token measure T must be identical cold vs warm"
    )
    assert second.usage.total_tokens == 59, "the replayed usage is the exact reported total (17+42)"


def test_a_changed_question_misses_the_shared_cache_and_makes_a_fresh_call(
    template_vault,
) -> None:
    # Cache correctness: a different question changes the rendered user message (the
    # cache inputs), so the runner must MISS and make a fresh model call -- never
    # serve a stale answer for a new question.
    fake = FakeLLMClient(
        [
            _structured_completion(answer="first", citations=[]),
            _structured_completion(answer="second", citations=[]),
        ]
    )
    runner = _cached_runner(fake, ResponseCache())
    store = _store(template_vault)

    runner.run(store, TOPIC, RETRIEVAL_QUESTION)
    runner.run(store, TOPIC, "What entirely different thing does the wiki say about evaluation?")

    assert fake.call_count == 2, (
        "a changed question changes the cached inputs, so the runner misses and "
        f"makes a fresh model call; the fake was called {fake.call_count} times"
    )


def test_the_synthesis_prompt_hash_rotates_when_the_system_prompt_changes() -> None:
    # The cache key's prompt component must fold the full system prompt, which carries
    # the vault's query.md body and effective schema verbatim -- so an evolved query.md
    # or a schema change rotates the key (a cold cache), never reuses a stale entry.
    base = _synthesis_prompt_hash("the vault query.md body and effective schema")
    evolved = _synthesis_prompt_hash(
        "the vault query.md body -- now edited -- and effective schema"
    )

    assert base != evolved, (
        "a changed system prompt (an evolved query.md or schema) must rotate the "
        "runner's synthesis prompt hash, so an evolved instrument is a cold cache"
    )


# ---------------------------------------------------------------------------
# Where retrieval runs: ripgrep by default, this process on request
# ---------------------------------------------------------------------------


class _RecordingBackend(RipgrepBackend):
    """The real backend, noting how the runner built it."""

    built_in_process: list[bool] = []

    def __init__(self, root, *, in_process: bool = False) -> None:  # noqa: ANN001
        type(self).built_in_process.append(in_process)
        super().__init__(root, in_process=in_process)


@pytest.fixture
def backends_built(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    _RecordingBackend.built_in_process = []
    monkeypatch.setattr("knotica.evals.runner.RipgrepBackend", _RecordingBackend)
    return _RecordingBackend.built_in_process


def test_a_runner_searches_the_way_it_always_has_unless_asked_otherwise(
    template_vault, backends_built: list[bool]
) -> None:
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))

    _runner(fake).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert backends_built == [False]


def test_a_runner_asked_to_search_in_process_builds_an_in_process_backend(
    template_vault, backends_built: list[bool]
) -> None:
    fake = FakeLLMClient(_structured_completion(answer="a", citations=[]))
    runner = MessagesApiRunner(fake, WORKER_SNAPSHOT, in_process_search=True)

    runner.run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert backends_built == [True]


def test_an_in_process_runner_retrieves_the_pages_the_default_runner_does(template_vault) -> None:
    canned = _structured_completion(answer="a", citations=[RETRIEVED_SOURCE_KEY])
    default = _runner(FakeLLMClient(canned)).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)
    in_process = MessagesApiRunner(
        FakeLLMClient(canned), WORKER_SNAPSHOT, in_process_search=True
    ).run(_store(template_vault), TOPIC, RETRIEVAL_QUESTION)

    assert in_process.pages == default.pages
