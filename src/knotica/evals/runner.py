"""The baseline query runner -- the headless thing the eval actually scores.

The eval harness needs to run the vault's own *query* operation without an MCP
client and without a human brain in the loop, so it can grade the answers a
golden question set produces. :class:`MessagesApiRunner` is that headless
executor: given a topic and a question, it drives the clone's own editable
``query.md`` prompt through a deterministic **retrieve -> read -> synthesize**
loop and returns a :class:`Prediction` (answer + citations + exact token usage).

Two design rules hold this seam:

* **The vault's own query artifact is what gets scored.** The system prompt is
  built from :func:`knotica.core.prompts.resolve_prompt` (the topic's ``query.md``
  body, verbatim) and :func:`knotica.core.schema.resolve_schema` (the effective
  schema) -- so evaluating the baseline evaluates exactly the editable artifact
  DSPy/SIA later evolve, never a hardcoded copy.

* **Retrieval is deterministic code; the model only synthesizes.** Unlike the
  interactive query operation (where the client's LLM chooses what to search and
  read), the runner performs the search (:class:`~knotica.search.RipgrepBackend`)
  and page reads (:func:`~knotica.core.page.read_page`) in-process as plain code,
  then hands the retrieved pages to the model for a *single* synthesis call at
  ``temperature=0``. There is no agentic tool-calling loop -- that keeps the run
  reproducible and the token accounting exact.

:attr:`Prediction.usage` is taken verbatim from the model response (via the
:class:`~knotica.evals.llm.LLMClient` seam); token counts are never hand-converted
across models, because that ``usage`` is the ground truth for the scalar's cost
term.

**The synthesis call is cached, usage and all.** When a :class:`~knotica.evals.cache.ResponseCache`
is injected, each synthesis completion is memoized on ``(worker_snapshot,
synthesis_prompt_hash, user_message)`` -- the same shared per-run cache the judge
uses. The stored value carries the completion *text and its exact
:class:`~knotica.evals.llm.TokenUsage`*, so a warm-cache hit rebuilds the
completion verbatim: the replayed usage keeps the scalar's per-item token measure
``T`` identical between a cold and a warm run, while the hit -- because the cache
sits *above* the injected client -- never reaches the (billed) model call, so it
costs zero against the run's spend accounting. The ``synthesis_prompt_hash`` folds
the full system prompt (the vault's ``query.md`` body and effective schema,
verbatim) and the output schema, so an evolved ``query.md`` or a schema change is a
cold cache -- never a stale reuse.

:class:`BaselineRunner` is the swap point: Phase 2 uses :class:`MessagesApiRunner`;
a later compiled program can replace it behind the same protocol, driven by the
same devset and metric.

**Structured synthesis contract.** The model is instructed to answer as a single
JSON object ``{"answer": <text>, "citations": [<source-key>, ...]}`` where each
citation is the bare key of a stored source (the file ``sources/<topic>/<key>.md``
that :func:`knotica.evals.citations.integrity` resolves against). A response that
does not parse into that shape raises :class:`MalformedResponseError` -- a typed,
visible failure rather than a silently empty answer, so a broken run scores zero
for that example instead of masking the problem.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast, runtime_checkable

from knotica.core.page import Page, read_page, topic_relative_page_name
from knotica.core.prompts import resolve_prompt
from knotica.core.schema import resolve_schema
from knotica.evals.cache import JsonValue, ResponseCache
from knotica.evals.llm import Completion, LLMClient, Message, TokenUsage
from knotica.search import RipgrepBackend
from knotica.search.retrieval import retrieve_search_results
from knotica.store import VaultStore

__all__ = [
    "RUNNER_CACHE_NAMESPACE",
    "SYNTHESIS_MAX_TOKENS",
    "BaselineRunner",
    "MalformedResponseError",
    "MessagesApiRunner",
    "Prediction",
    "RetrievalLexicalRunner",
]

#: The operation prompt the runner drives -- the vault's own editable ``query.md``.
_QUERY_OPERATION = "query"

#: Top-K search pointers whose pages the runner reads before synthesizing. Bounded
#: so the synthesis call stays within a predictable token budget; the deterministic
#: score-descending/path-ascending ranking makes "top K" reproducible.
DEFAULT_MAX_PAGES = 5

#: Output-token ceiling for the single synthesis call. The Messages API requires
#: ``max_tokens`` on every request, so some number must be named here -- there is no
#: "unbounded" to ask for; the only choice is *which* ceiling.
#:
#: Sized for the shape of the output: a cited wiki answer plus its citation array,
#: which is prose-length, not document-length. 4096 tokens (~3k words) clears any
#: reasonable answer while still bounding a runaway generation. It is a **ceiling,
#: not a reservation** -- billing is on tokens actually produced, so raising it
#: costs nothing on the answers that never approach it, which is why the previous
#: 1024 bought no savings for the truncations it caused. Exceeding it is now a
#: typed, non-retryable failure at the LLM boundary (``_incomplete_response_error``
#: in ``knotica.evals.llm``), never a silently truncated answer.
SYNTHESIS_MAX_TOKENS = 4096

#: Keys of the JSON object the model returns (see the module docstring).
_ANSWER_KEY = "answer"
_CITATIONS_KEY = "citations"

#: The response-cache namespace the runner tags its synthesis lookups with, so a
#: shared cache reports the runner's hit-rate separately from the judge's (see
#: :meth:`knotica.evals.cache.ResponseCache.stats_for`).
RUNNER_CACHE_NAMESPACE = "runner"

#: Keys of the cached synthesis value: the completion text and its replayed usage.
_CACHE_TEXT_KEY = "text"
_CACHE_USAGE_KEY = "usage"

#: The strict JSON schema the synthesis call enforces via the Messages API
#: structured-outputs surface (:meth:`~knotica.evals.llm.LLMClient.complete`'s
#: ``json_schema``): an object with a required string ``answer`` and a required
#: array-of-strings ``citations``, and no other properties. It mirrors exactly the
#: shape :func:`_parse_structured_answer` requires, so the model's response is
#: schema-valid JSON at the source -- making the malformed-response class
#: near-impossible. The two ways structured outputs could still be short-circuited
#: -- a ``max_tokens`` truncation or a refusal -- are caught upstream at the LLM
#: boundary, which reads the response's ``stop_reason`` and raises a typed,
#: non-retryable error instead of returning the prefix. The tolerant parse +
#: :class:`MalformedResponseError` below therefore stay as defense-in-depth for a
#: client seam that reports no stop reason, not as the truncation diagnosis.
_SYNTHESIS_JSON_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        _ANSWER_KEY: {"type": "string"},
        _CITATIONS_KEY: {"type": "array", "items": {"type": "string"}},
    },
    "required": [_ANSWER_KEY, _CITATIONS_KEY],
    "additionalProperties": False,
}

_CODE_FENCE = "```"

#: The synthesis directive appended after the vault's ``query.md`` body and schema.
#: It pins the machine-readable output shape the runner parses; the ``query.md``
#: body above it still governs *how* to answer (citation discipline, hedging on
#: low-confidence/stale pages, refusing to answer from outside the wiki).
_SYNTHESIS_DIRECTIVE = (
    "## Headless eval synthesis format\n"
    "\n"
    "You are being run headlessly, with no tools: the vault pages relevant to the "
    "question have already been retrieved and are included in the user message. "
    "Answer using only those pages -- do not invent sources or draw on outside "
    "knowledge.\n"
    "\n"
    "Respond with a single JSON object and nothing else, of exactly this shape:\n"
    '{"answer": "<your answer as markdown text>", '
    '"citations": ["<source-citation-key>", ...]}\n'
    "\n"
    "Each citation is the bare key of a stored source you relied on -- the key such "
    "that the file `sources/<topic>/<key>.md` holds that source. Use an empty list "
    "when the pages you used cite no stored source. Do not wrap the JSON in code "
    "fences or add prose around it."
)


class MalformedResponseError(ValueError):
    """The model's synthesis response did not parse into the structured answer shape.

    Raised (never swallowed) when the completion is not a JSON object carrying a
    string ``answer`` and an array-of-strings ``citations``. Subclasses
    :class:`ValueError` to match the codebase's parse-error convention.
    """


@dataclass(frozen=True, slots=True)
class Prediction:
    """One baseline answer: the synthesized text, its citations, and exact usage.

    ``citations`` are bare stored-source keys (see the module docstring); the
    field is a ``list`` to match the DSPy prediction shape the program adapter
    wraps. ``usage`` is verbatim from the model response -- the cost term's
    ground truth, never hand-converted across models. ``pages`` is the ordered
    retrieval trace -- the topic-relative page names actually retrieved (rank =
    tuple index), normalized via
    :func:`~knotica.core.page.topic_relative_page_name` so it compares directly
    against a golden record's ``pages_used``. It never enters the
    :class:`~knotica.evals.cache.ResponseCache` key -- only the synthesis call is
    cached, and retrieval always runs fresh.
    """

    answer: str
    citations: list[str]
    usage: TokenUsage
    pages: tuple[str, ...] = ()


@runtime_checkable
class BaselineRunner(Protocol):
    """Structural seam over the headless baseline query op -- the swap point.

    Phase 2's implementation is :class:`MessagesApiRunner`; a later compiled
    program can take its place behind this exact protocol, scored by the same
    devset and metric.
    """

    def run(self, store: VaultStore, topic: str, question: str) -> Prediction:
        """Answer ``question`` for ``topic`` against ``store``, returning a prediction."""
        ...


class MessagesApiRunner:
    """The default :class:`BaselineRunner`: deterministic retrieve/read + one synthesis call.

    Args:
        llm_client: The injected LLM seam. Production passes an
            :class:`~knotica.evals.llm.AnthropicClient`; tests inject a
            ``FakeLLMClient`` for a zero-network run.
        worker_snapshot: The exact dated model snapshot to synthesize with. Always
            an argument (never hardcoded) so the pinned default lives in
            ``evals.config``.
        cache: The shared per-run :class:`~knotica.evals.cache.ResponseCache`. When
            supplied, each synthesis completion is memoized (text + verbatim usage),
            so a warm re-run of the same frozen corpus reuses it -- reproducing the
            scalar's per-item token measure ``T`` without a second (billed) model
            call. ``None`` uses a fresh single-call cache (no cross-call reuse), so
            an unshared runner calls the model on every ``run`` exactly as before.
        in_process_search: Retrieve with the search backend's own walk instead of
            ripgrep, so no child process is started and no term of a question is on
            a command line. ``False`` (the default) retrieves as the runner always has.
    """

    def __init__(
        self,
        llm_client: LLMClient,
        worker_snapshot: str,
        *,
        cache: ResponseCache | None = None,
        instructions_override: str | None = None,
        in_process_search: bool = False,
    ) -> None:
        self._llm = llm_client
        self._worker_snapshot = worker_snapshot
        self._cache = cache
        self._instructions_override = instructions_override
        self._in_process_search = in_process_search

    def run(self, store: VaultStore, topic: str, question: str) -> Prediction:
        """Drive the clone's ``query.md`` headlessly and return a :class:`Prediction`.

        Resolves the vault's own query prompt and schema, retrieves the top pages
        deterministically, synthesizes a cited answer in one ``temperature=0``
        call, and returns the answer + parsed citations + the call's exact usage.
        When ``instructions_override`` is set (compiled path), that body replaces
        the vault ``query.md`` text while retrieval stays identical.
        """
        prompt_body = (
            self._instructions_override
            if self._instructions_override is not None
            else resolve_prompt(store, _QUERY_OPERATION, topic).body
        )
        schema = resolve_schema(store, topic)
        pages = self._retrieve(store, topic, question)
        completion = self._synthesize(prompt_body, schema.merged, topic, question, pages)
        answer, citations = _parse_structured_answer(completion.text)
        return Prediction(
            answer=answer,
            citations=citations,
            usage=completion.usage,
            pages=_page_trace(topic, pages),
        )

    def _retrieve(self, store: VaultStore, topic: str, question: str) -> list[Page]:
        """Search the clone for key terms, then read the balanced top-K pages."""
        backend = RipgrepBackend(_store_root(store), in_process=self._in_process_search)
        results = retrieve_search_results(backend, topic, question, limit=DEFAULT_MAX_PAGES)
        return [read_page(store, topic, result.path) for result in results]

    def _synthesize(
        self,
        query_prompt: str,
        schema: str,
        topic: str,
        question: str,
        pages: list[Page],
    ) -> Completion:
        """Return the synthesis completion, from the cache or a single fresh call.

        Memoizes the completion on ``(worker_snapshot, synthesis_prompt_hash,
        user_message)`` in the injected cache: a warm hit rebuilds the completion
        (text + verbatim usage) without a model call, while a miss makes the single
        ``temperature=0`` call. :data:`_SYNTHESIS_JSON_SCHEMA` constrains that call
        to schema-valid JSON at the source; the tolerant parse downstream remains
        as defense-in-depth for the residual truncation/refusal cases.
        """
        system = _assemble_system(query_prompt, schema)
        user = _assemble_user(topic, question, pages)
        active_cache = self._cache if self._cache is not None else ResponseCache()
        value = active_cache.get_or_compute(
            snapshot=self._worker_snapshot,
            prompt_hash=_synthesis_prompt_hash(system),
            inputs=user,
            compute=self._synthesis_compute(system, user),
            namespace=RUNNER_CACHE_NAMESPACE,
        )
        return _completion_from_cache_value(value)

    def _synthesis_compute(self, system: str, user: str) -> Callable[[], JsonValue]:
        """Build the cache-miss callback: make the single synthesis call and serialize it.

        Returned as a thunk so :meth:`~knotica.evals.cache.ResponseCache.get_or_compute`
        invokes it only on a miss -- the whole point of caching, so a warm run makes
        no model call and bills nothing. The stored value carries the completion's
        text and exact usage so a later hit replays both verbatim.
        """

        def compute() -> JsonValue:
            completion = self._llm.complete(
                snapshot=self._worker_snapshot,
                system=system,
                messages=[Message(role="user", content=user)],
                temperature=0.0,
                max_tokens=SYNTHESIS_MAX_TOKENS,
                json_schema=_SYNTHESIS_JSON_SCHEMA,
            )
            return _completion_to_cache_value(completion)

        return compute


class RetrievalLexicalRunner:
    """Offline :class:`BaselineRunner` — retrieval text as the answer, no LLM.

    Uses the same deterministic search/read path as :class:`MessagesApiRunner`
    but skips synthesis. Useful for offline compile/eval scaffolding; cold-start
    UX uses :mod:`knotica.core.baseline_probe` (fixed zero anchor) instead.
    """

    def run(self, store: VaultStore, topic: str, question: str) -> Prediction:
        backend = RipgrepBackend(_store_root(store))
        results = retrieve_search_results(backend, topic, question, limit=DEFAULT_MAX_PAGES)
        pages = [read_page(store, topic, result.path) for result in results]
        answer = _assemble_user(topic, question, pages)
        # No synthesis call, so no tokens are spent. ``TokenUsage`` requires both
        # counters explicitly (they have no defaults -- only the cache counters do),
        # so state the zeros rather than relying on absent defaults.
        return Prediction(
            answer=answer,
            citations=[],
            usage=TokenUsage(input_tokens=0, output_tokens=0),
            pages=_page_trace(topic, pages),
        )


def _store_root(store: VaultStore) -> Path:
    """The filesystem root behind a rooted vault store, for in-process search.

    The runner searches with :class:`~knotica.search.RipgrepBackend`, which scans a
    directory rather than the abstract store, so it needs the store's on-disk root
    (a ``LocalFSStore`` exposes ``.root``). A store without one cannot be searched
    in-process -- a typed error names the requirement rather than failing obscurely.
    """
    root = getattr(store, "root", None)
    if root is None:
        raise TypeError(
            "MessagesApiRunner needs a filesystem-rooted vault store (one exposing a "
            "`.root` path, like LocalFSStore) to run in-process search over the clone."
        )
    return Path(root)


def _page_trace(topic: str, pages: list[Page]) -> tuple[str, ...]:
    """The retrieval trace: topic-relative page names, in retrieval-rank order.

    Single-sourced through :func:`~knotica.core.page.topic_relative_page_name` so
    the trace stays in the same normalized form the golden set's ``pages_used``
    uses -- never a locally re-derived strip.
    """
    return tuple(topic_relative_page_name(topic, page.path) for page in pages)


def _assemble_system(query_prompt: str, schema: str) -> str:
    """Compose the system prompt: the vault's ``query.md`` body, schema, then format.

    The ``query.md`` body leads verbatim -- it is the artifact under evaluation --
    followed by the effective schema (entity types + field meanings) and the
    machine-readable output directive the runner parses.
    """
    return "\n\n".join(
        [
            query_prompt,
            "## Effective schema\n\n" + schema,
            _SYNTHESIS_DIRECTIVE,
        ]
    )


def _assemble_user(topic: str, question: str, pages: list[Page]) -> str:
    """Compose the user message: the question plus every retrieved page's full text."""
    header = f"Topic: {topic}\n\nQuestion: {question}"
    if not pages:
        return header + "\n\n## Retrieved pages\n\n(No matching pages were found.)"
    rendered = "\n\n".join(_format_page(page) for page in pages)
    return header + "\n\n## Retrieved pages\n\n" + rendered


def _format_page(page: Page) -> str:
    """Render one retrieved page as a labeled block: its path, then its raw content.

    The raw content includes the frontmatter block, so the model sees each page's
    declared ``sources``/``confidence``/``status`` -- the signals the query prompt
    asks it to weigh and flag.
    """
    return f"### {page.path}\n\n{page.raw.strip()}"


def _synthesis_prompt_hash(system: str) -> str:
    """Hash the runner's synthesis instrument: the full system prompt + output schema.

    ``system`` already carries the vault's ``query.md`` body and effective schema
    verbatim (see :func:`_assemble_system`), so an evolved ``query.md`` or a schema
    change rotates this hash -- a cold cache, as a correctness change demands.
    Folding in the structured-output schema serialization rotates it on an
    output-contract change too. Uses the codebase's ``sha256`` prompt-hash scheme
    (cf. ``judge.JUDGE_PROMPT_HASH``), not a second hashing convention.
    """
    schema_json = json.dumps(_SYNTHESIS_JSON_SCHEMA, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{system}\n{schema_json}".encode()).hexdigest()


def _completion_to_cache_value(completion: Completion) -> JsonValue:
    """Serialize a synthesis completion for the cache: its text plus full token usage.

    Stores every :class:`~knotica.evals.llm.TokenUsage` field so a warm hit rebuilds
    the completion *verbatim* -- the replayed usage is what keeps the scalar's
    per-item token measure ``T`` identical between a cold and a warm run.
    """
    usage = completion.usage
    return {
        _CACHE_TEXT_KEY: completion.text,
        _CACHE_USAGE_KEY: {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_creation_tokens": usage.cache_creation_tokens,
        },
    }


def _completion_from_cache_value(value: JsonValue) -> Completion:
    """Rebuild a synthesis completion from its cached ``{text, usage}`` shape.

    The inverse of :func:`_completion_to_cache_value`: reconstructs the exact
    :class:`~knotica.evals.llm.Completion` (text + verbatim :class:`~knotica.evals.llm.TokenUsage`)
    a cold run produced, so a warm hit feeds the scoring path an identical
    prediction and usage.

    ``stop_reason`` is neither stored nor replayed, and needs no round-trip: only a
    *finished* completion ever reaches the cache (the LLM boundary raises on an
    unfinished one before ``compute`` returns), so a cached entry is by construction
    a complete response and the field carries no information the replay can lose.
    """
    data = cast("dict[str, object]", value)
    usage = cast("dict[str, int]", data[_CACHE_USAGE_KEY])
    return Completion(
        text=cast(str, data[_CACHE_TEXT_KEY]),
        usage=TokenUsage(
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
            cache_read_tokens=usage["cache_read_tokens"],
            cache_creation_tokens=usage["cache_creation_tokens"],
        ),
    )


def _parse_structured_answer(text: str) -> tuple[str, list[str]]:
    """Parse the model's JSON response into ``(answer, citations)``, or raise.

    Tolerates a surrounding markdown code fence; then requires a JSON object with
    a string ``answer`` and a list-of-strings ``citations``. Any deviation raises
    :class:`MalformedResponseError` (typed and visible, never a silent empty answer).
    """
    payload = _load_json_object(_strip_code_fence(text))
    answer = payload.get(_ANSWER_KEY)
    if not isinstance(answer, str):
        raise MalformedResponseError(
            f"The baseline runner's response must contain a string {_ANSWER_KEY!r} field, "
            f"got {answer!r}."
        )
    citations = payload.get(_CITATIONS_KEY)
    if not isinstance(citations, list) or any(not isinstance(item, str) for item in citations):
        raise MalformedResponseError(
            f"The baseline runner's response {_CITATIONS_KEY!r} must be an array of "
            f"citation-key strings, got {citations!r}."
        )
    return answer, citations


def _strip_code_fence(text: str) -> str:
    """Return ``text`` with a single surrounding markdown code fence removed, if present."""
    stripped = text.strip()
    if not stripped.startswith(_CODE_FENCE):
        return stripped
    lines = stripped.splitlines()
    body = lines[1:]  # drop the opening ``` (or ```json) line
    if body and body[-1].strip() == _CODE_FENCE:
        body = body[:-1]
    return "\n".join(body).strip()


def _load_json_object(text: str) -> dict[str, object]:
    """Parse ``text`` as a JSON object, raising :class:`MalformedResponseError` otherwise."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise MalformedResponseError(
            f"The baseline runner's response was not valid JSON: {error}."
        ) from error
    if not isinstance(payload, dict):
        raise MalformedResponseError(
            "The baseline runner's response must be a JSON object with "
            f"{_ANSWER_KEY!r} and {_CITATIONS_KEY!r} fields, got {type(payload).__name__}."
        )
    return payload
