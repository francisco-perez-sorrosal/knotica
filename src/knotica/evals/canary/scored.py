"""Answering and grading the canary's questions once, in this process only.

:func:`score_canary` puts a frozen set of questions to the wiki as it stood at a commit,
answers each with the main evaluation's answerer and retrieval, grades the answers with its
judge, and returns the numbers and nothing else: a question's id and three scores, an
answer's digest, the tokens and the cost. No question, answer or quote is in what it
returns, and none of them is anywhere else when it is done.

What keeps canary text in the process:

* retrieval runs in this process (``in_process_search``): the search engine ripgrep would be
  a child process whose command line carries the question's terms, and the only child a look
  starts is the clone's git, which is told a path and a commit;
* the response cache is the in-memory one, so no entry is ever written, and the clone is
  removed on every exit by :func:`~knotica.evals.harness.score.score_set`;
* a failure is mapped to a closed outcome and its text, which may hold a question, is dropped
  here and never kept, logged or re-raised.

The caller wraps the act in :func:`~knotica.evals.canary.quiet.sealed_channels`, so this module
prints and logs nothing itself. It takes the model client as an argument (the act's adapter
builds it, as the main evaluation's does), and the caller keeps a handle on the accounting
client: the totals are read here after any exit, a raised one included, and the interruption's
are the totals at the moment it fired, since requests still in flight when it fires are
neither awaited nor counted.
"""

import hashlib
import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from knotica.core.records.canary import LookModels, LookOutcome, ModelTokens, QuestionScore
from knotica.evals.cache import ResponseCache
from knotica.evals.canary.seal import CanaryQuestion
from knotica.evals.config import HarnessConfig, harness_version
from knotica.evals.harness.accounting import PACKAGED_PRICES, UsageAccountingClient
from knotica.evals.harness.errors import SpendCeilingExceededError
from knotica.evals.harness.score import score_set
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import LLMClient, LLMIncompleteResponseError, Message
from knotica.evals.runner import BaselineRunner, MessagesApiRunner

__all__ = ["LookResult", "RunnerFactory", "Scored", "Unscored", "accounted", "score_canary"]

_DIGEST = re.compile(r"[0-9a-f]{64}")

#: Builds the runner a look answers with, over the caller's accounting client and the look's
#: in-memory cache. The default is the main evaluation's runner with retrieval in this process.
RunnerFactory = Callable[[UsageAccountingClient, ResponseCache, HarnessConfig], BaselineRunner]


class _BillingEveryReply(UsageAccountingClient):
    """The accounting client, counting a reply the API billed though the client would not hand it over.

    A reply cut at its maximum or refused is paid for, and the client reports it as an error that
    carries the usage; the plain accounting client totals only the replies it is handed, so a look
    that survived such a reply (the judge retries) or failed on it would record less than it was
    billed, and a measurement would compare less than it spent with the amount confirmed.
    """

    def complete(  # noqa: PLR0913 -- the client protocol's own signature
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Any:
        try:
            return super().complete(
                snapshot=snapshot,
                system=system,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_schema=json_schema,
            )
        except LLMIncompleteResponseError as unfinished:
            self._count_billed(snapshot, unfinished)
            raise

    def _count_billed(self, snapshot: str, unfinished: LLMIncompleteResponseError) -> None:
        usage = unfinished.usage
        if usage is None:
            return
        with self._usage_lock:
            totals = self._by_snapshot.setdefault(snapshot, [0, 0])
            totals[0] += usage.input_tokens or 0
            totals[1] += usage.output_tokens or 0


def accounted(client: LLMClient) -> UsageAccountingClient:
    """``client`` behind the accounting proxy every look, of either act, reads its tokens and cost from."""
    return _BillingEveryReply(client)


@dataclass(frozen=True, kw_only=True)
class _Look:
    """What every end of a look carries: the instrument, the models and what was billed."""

    harness_version: str
    models: LookModels
    judge_samples: int
    tokens: tuple[ModelTokens, ...]
    cost_usd: float


@dataclass(frozen=True, kw_only=True)
class Scored(_Look):
    """A look that scored: one row and one answer digest for each question, in the set's order.

    The scalar is the mean ``quality`` of the rows and is computed from them, so no other
    value can be built; it carries no lint and no token cost.
    """

    per_question: tuple[QuestionScore, ...]
    answer_sha256: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.per_question:
            raise ValueError("a scored look needs at least one question")
        if len(self.answer_sha256) != len(self.per_question) or not all(
            _DIGEST.fullmatch(digest) for digest in self.answer_sha256
        ):
            raise ValueError("a scored look needs one digest for each of its questions")

    @property
    def scalar(self) -> float:
        return statistics.fmean(row.quality for row in self.per_question)


@dataclass(frozen=True, kw_only=True)
class Unscored(_Look):
    """A look that did not score (ceiling, failed or interrupted): the usage and nothing else."""

    outcome: LookOutcome

    def __post_init__(self) -> None:
        if self.outcome is LookOutcome.SCORED:
            raise ValueError("an unscored look cannot have the outcome scored")


LookResult = Scored | Unscored


def score_canary(
    questions: Sequence[CanaryQuestion],
    *,
    topic: str,
    source_root: str | PurePath,
    commit: str,
    client: UsageAccountingClient,
    config: HarnessConfig,
    runner_factory: RunnerFactory | None = None,
) -> LookResult:
    """Score ``questions`` against ``topic`` as it stood at ``commit`` of the vault at ``source_root``.

    ``client`` is the accounting proxy over the act's model client; the usage of the look is
    read from it after any exit. Every ordinary failure is an outcome, never a raise.
    """
    cache = ResponseCache()
    build_runner = runner_factory if runner_factory is not None else _in_process_runner
    try:
        scored = score_set(
            topic,
            source_root=source_root,
            ref=commit,
            examples=_examples(questions),
            runner=build_runner(client, cache, config),
            client=client,
            cache=cache,
            config=config,
        )
    except SpendCeilingExceededError:
        return _unscored(LookOutcome.CEILING, client, config)
    except KeyboardInterrupt:
        return _unscored(LookOutcome.INTERRUPTED, client, config)
    except Exception:  # noqa: BLE001 -- an instrument failure or anything else; its text may hold a question
        return _unscored(LookOutcome.FAILED, client, config)
    return Scored(
        **_billed(client, config),
        per_question=tuple(
            QuestionScore(
                id=row.id,
                qa_accuracy=row.qa_accuracy,
                citation_validity=row.citation_validity,
                quality=row.quality,
            )
            for row in scored.breakdown
        ),
        answer_sha256=tuple(
            hashlib.sha256(row.answer.encode("utf-8")).hexdigest() for row in scored.breakdown
        ),
    )


def _in_process_runner(
    client: UsageAccountingClient, cache: ResponseCache, config: HarnessConfig
) -> BaselineRunner:
    return MessagesApiRunner(client, config.worker_snapshot, cache=cache, in_process_search=True)


def _examples(questions: Sequence[CanaryQuestion]) -> list[object]:
    """One example per question, citing the stored record the question was written from."""
    import dspy  # lazy: keeps ``import knotica.evals`` free of the eval group

    return [
        dspy.Example(
            id=question.id,
            question=question.question,
            reference_answer=question.reference_answer,
            citations=(question.citation_key,),
        ).with_inputs("question")
        for question in questions
    ]


def _unscored(
    outcome: LookOutcome, client: UsageAccountingClient, config: HarnessConfig
) -> Unscored:
    return Unscored(**_billed(client, config), outcome=outcome)


def _billed(client: UsageAccountingClient, config: HarnessConfig) -> dict[str, Any]:
    """The fields every end carries, read from the caller's client as it stands now."""
    return {
        "harness_version": harness_version(JUDGE_PROMPT_HASH, config),
        "models": LookModels(judge=config.judge_snapshot, worker=config.worker_snapshot),
        "judge_samples": config.n_judge_samples,
        "tokens": tuple(
            ModelTokens(
                model=model,
                input_tokens=used["input_tokens"],
                output_tokens=used["output_tokens"],
            )
            for model, used in sorted(client.usage_summary().items())
        ),
        "cost_usd": client.cost_usd(PACKAGED_PRICES),
    }
