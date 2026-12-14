"""Answering and grading the canary's questions once, inside this process.

A look puts a frozen set of questions to the wiki as it stood at a commit, answers them with
the main evaluation's answerer and retrieval, grades the answers with its judge, and hands
back numbers and nothing else: no answer, no quote, no question. These tests hold that over
invented questions and a scripted model, with nothing billed and no network.

What is held:

* the scalar is the mean of the questions' quality and cannot be built any other way; a
  question's row holds its id and three scores; an answer is kept only as a digest;
* every outcome (scored, ceiling, failed, interrupted) carries the tokens and the cost the
  caller's accounting client holds when the look ends, a raised end included, priced through
  the one existing path;
* a failure becomes a closed outcome and its text goes nowhere, whatever it holds;
* a look leaves nothing behind: the clone is gone on every exit, the cache is the in-memory
  one, the vault is as it was;
* no child process is started but the clone's git, and no argument of any start holds a word
  of a question, because retrieval runs in this process.
"""

import ast
import hashlib
import statistics
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from knotica.core.records.canary import LookModels, LookOutcome, ModelTokens, QuestionScore
from knotica.evals.cache import ResponseCache
from knotica.evals.canary.scored import LookResult, Scored, Unscored, score_canary
from knotica.evals.canary.seal import CanaryQuestion, CitationKey, canary_id
from knotica.evals.config import DEFAULT_CONFIG, HarnessConfig, harness_version
from knotica.evals.harness.accounting import PACKAGED_PRICES, UsageAccountingClient
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import Completion
from knotica.evals.runner import BaselineRunner, MessagesApiRunner, Prediction
from knotica.store import VaultStore
from support.vault import git_head_sha, git_status_porcelain
from test_evals_harness import (
    _JUDGE_MARKER,
    RESOLVING_CITATION,
    TOPIC,
    _judge_completion,
    _unparseable_judge_completion,
    _worker_completion,
)
from test_search_in_process import SpawnLog, needs_ripgrep, watched_spawns  # noqa: F401

pytest.importorskip("dspy")

#: Invented words no page of the template holds; each stands in a question, so a command line
#: that carries one of them carries the question's terms.
_MARKERS = ("quasarfluxium", "orbitellate", "zephyrmantle")
#: What the scripted judge grades each question, by the marker its question holds.
_JUDGED = dict(zip(_MARKERS, (0.2, 0.6, 1.0), strict=True))
#: The one answer the scripted worker gives, whatever it is asked.
_ANSWER = "Agentic memory distils reusable routines from past episodes."
_SERIAL = DEFAULT_CONFIG.with_overrides(num_threads=1)


class _ScriptedClient:
    """A model that answers a worker call with one answer and grades a judge call by question.

    It counts its calls, so the tokens a look reports can be compared to the requests made.
    """

    def __init__(self, *, judge_default: Completion | None = None) -> None:
        self._judge_default = judge_default
        self.worker_calls = 0
        self.judge_calls = 0
        self.tokens_asked_for = 0

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Any],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        completion = self._answer(system, messages)
        self.tokens_asked_for += completion.usage.total_tokens
        return completion

    def _answer(self, system: str, messages: list[Any]) -> Completion:
        if _JUDGE_MARKER not in system:
            self.worker_calls += 1
            return _worker_completion(answer=_ANSWER)
        self.judge_calls += 1
        if self._judge_default is not None:
            return self._judge_default
        asked = " ".join(message.content for message in messages)
        score = next(score for marker, score in _JUDGED.items() if marker in asked)
        return _judge_completion(score=score)


def _question(marker: str) -> CanaryQuestion:
    asked = f"Which routine does the {marker} pattern reuse across episodes?"
    reference = f"The {marker} pattern reuses a distilled routine."
    return CanaryQuestion(
        id=canary_id(asked, reference),
        question=asked,
        reference_answer=reference,
        citation_key=CitationKey(RESOLVING_CITATION),
        support=f"A stored line about the {marker} pattern.",
    )


QUESTIONS = tuple(_question(marker) for marker in _MARKERS)


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder every temporary directory is made in, so anything left behind shows."""
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def _look(
    source: Path,
    client: _ScriptedClient,
    *,
    config: HarnessConfig = DEFAULT_CONFIG,
    runner_factory: Callable[..., BaselineRunner] | None = None,
    questions: tuple[CanaryQuestion, ...] = QUESTIONS,
) -> tuple[LookResult, UsageAccountingClient]:
    accounting = UsageAccountingClient(client)  # type: ignore[arg-type]
    result = score_canary(
        questions,
        topic=TOPIC,
        source_root=source,
        commit=git_head_sha(source),
        client=accounting,
        config=config,
        **({} if runner_factory is None else {"runner_factory": runner_factory}),
    )
    return result, accounting


def _scored(result: LookResult) -> Scored:
    assert isinstance(result, Scored), "the look was expected to score"
    return result


def _unscored(result: LookResult) -> Unscored:
    assert isinstance(result, Unscored), "the look was expected not to score"
    return result


class _InterruptedRunner:
    """A runner that answers once, then is interrupted, as a person's Ctrl-C reaches it."""

    def __init__(self, inner: BaselineRunner) -> None:
        self._inner = inner
        self._answers = 0

    def run(self, store: VaultStore, topic: str, question: str) -> Prediction:
        if self._answers >= 1:
            raise KeyboardInterrupt
        self._answers += 1
        return self._inner.run(store, topic, question)


def _interrupted(client: UsageAccountingClient, cache: ResponseCache, config: HarnessConfig):
    return _InterruptedRunner(MessagesApiRunner(client, config.worker_snapshot, cache=cache))


def _crashing(client: UsageAccountingClient, cache: ResponseCache, config: HarnessConfig):
    raise RuntimeError(
        f"the service said: {QUESTIONS[0].question} / {QUESTIONS[0].reference_answer}"
    )


# --------------------------------------------------------------------------------------
# A scored look
# --------------------------------------------------------------------------------------


def test_the_scalar_of_a_scored_look_is_the_mean_quality_of_its_questions(
    template_vault: Path, scratch: Path
) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    assert look.scalar == pytest.approx(statistics.fmean(row.quality for row in look.per_question))
    assert {row.qa_accuracy for row in look.per_question} == set(_JUDGED.values())


def test_a_question_row_holds_its_id_and_three_scores_and_nothing_else(
    template_vault: Path, scratch: Path
) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    assert [row.id for row in look.per_question] == [question.id for question in QUESTIONS]
    assert all(isinstance(row, QuestionScore) for row in look.per_question)
    assert [row.qa_accuracy for row in look.per_question] == list(_JUDGED.values())
    assert {row.citation_validity for row in look.per_question} == {1.0}


def test_an_answer_is_kept_only_as_a_digest(template_vault: Path, scratch: Path) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    assert look.answer_sha256 == (hashlib.sha256(_ANSWER.encode("utf-8")).hexdigest(),) * 3


def test_a_scored_look_cannot_be_given_a_scalar_of_its_own(
    template_vault: Path, scratch: Path
) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    with pytest.raises(AttributeError):
        look.scalar = 1.0  # type: ignore[misc]


@pytest.mark.parametrize("rows", [0, 2])
def test_a_scored_look_needs_one_digest_for_each_of_its_questions(
    template_vault: Path, scratch: Path, rows: int
) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    with pytest.raises(ValueError, match="digest"):
        Scored(
            harness_version=look.harness_version,
            models=look.models,
            judge_samples=look.judge_samples,
            tokens=look.tokens,
            cost_usd=look.cost_usd,
            per_question=look.per_question,
            answer_sha256=look.answer_sha256[:rows],
        )


def test_a_scored_look_with_no_question_cannot_be_built(
    template_vault: Path, scratch: Path
) -> None:
    look = _scored(_look(template_vault, _ScriptedClient())[0])

    with pytest.raises(ValueError, match="question"):
        Scored(
            harness_version=look.harness_version,
            models=look.models,
            judge_samples=look.judge_samples,
            tokens=look.tokens,
            cost_usd=look.cost_usd,
            per_question=(),
            answer_sha256=(),
        )


def test_every_look_names_the_instrument_and_the_two_models_it_ran_on(
    template_vault: Path, scratch: Path
) -> None:
    look, _ = _look(template_vault, _ScriptedClient())

    assert look.harness_version == harness_version(JUDGE_PROMPT_HASH, DEFAULT_CONFIG)
    assert look.models == LookModels(
        judge=DEFAULT_CONFIG.judge_snapshot, worker=DEFAULT_CONFIG.worker_snapshot
    )
    assert look.judge_samples == DEFAULT_CONFIG.n_judge_samples


def test_a_look_reports_the_tokens_by_model_and_the_cost_its_client_holds(
    template_vault: Path, scratch: Path
) -> None:
    client = _ScriptedClient()
    look, accounting = _look(template_vault, client)

    assert look.tokens == tuple(
        ModelTokens(
            model=model, input_tokens=used["input_tokens"], output_tokens=used["output_tokens"]
        )
        for model, used in sorted(accounting.usage_summary().items())
    )
    assert sum(entry.input_tokens + entry.output_tokens for entry in look.tokens) == (
        client.tokens_asked_for
    )
    assert look.cost_usd == accounting.cost_usd(PACKAGED_PRICES) > 0


# --------------------------------------------------------------------------------------
# Every other end: a closed outcome, with the usage as it stood
# --------------------------------------------------------------------------------------


def test_a_crossed_ceiling_is_a_ceiling_with_the_usage_counted(
    template_vault: Path, scratch: Path
) -> None:
    client = _ScriptedClient()

    look = _unscored(
        _look(template_vault, client, config=DEFAULT_CONFIG.with_overrides(max_total_tokens=1))[0]
    )

    assert look.outcome is LookOutcome.CEILING
    assert sum(entry.input_tokens + entry.output_tokens for entry in look.tokens) == (
        client.tokens_asked_for
    )
    assert look.cost_usd > 0


def test_an_ungradable_answer_is_a_failure_with_the_usage_counted(
    template_vault: Path, scratch: Path
) -> None:
    client = _ScriptedClient(judge_default=_unparseable_judge_completion())

    look = _unscored(_look(template_vault, client)[0])

    assert look.outcome is LookOutcome.FAILED
    assert sum(entry.input_tokens + entry.output_tokens for entry in look.tokens) == (
        client.tokens_asked_for
    )


def test_an_interrupt_is_interrupted_with_the_requests_made_so_far_counted(
    template_vault: Path, scratch: Path
) -> None:
    client = _ScriptedClient()

    look = _unscored(_look(template_vault, client, config=_SERIAL, runner_factory=_interrupted)[0])

    assert look.outcome is LookOutcome.INTERRUPTED
    assert client.worker_calls == 1
    assert sum(entry.input_tokens + entry.output_tokens for entry in look.tokens) == (
        client.tokens_asked_for
    )


def test_a_failure_is_a_closed_outcome_and_its_text_is_kept_nowhere(
    template_vault: Path, scratch: Path
) -> None:
    look = _unscored(_look(template_vault, _ScriptedClient(), runner_factory=_crashing)[0])

    assert look.outcome is LookOutcome.FAILED
    assert (look.tokens, look.cost_usd) == ((), 0.0)
    kept = repr(look)
    assert QUESTIONS[0].question not in kept
    assert QUESTIONS[0].reference_answer not in kept
    assert "the service said" not in kept


def test_an_unscored_look_cannot_claim_to_have_scored(template_vault: Path, scratch: Path) -> None:
    look = _unscored(_look(template_vault, _ScriptedClient(), runner_factory=_crashing)[0])

    with pytest.raises(ValueError, match="scored"):
        Unscored(
            harness_version=look.harness_version,
            models=look.models,
            judge_samples=look.judge_samples,
            tokens=look.tokens,
            cost_usd=look.cost_usd,
            outcome=LookOutcome.SCORED,
        )


# --------------------------------------------------------------------------------------
# What a look leaves behind
# --------------------------------------------------------------------------------------


def _every_end() -> list[Any]:
    return [
        pytest.param({}, id="scored"),
        pytest.param({"config": DEFAULT_CONFIG.with_overrides(max_total_tokens=1)}, id="ceiling"),
        pytest.param({"judge": _unparseable_judge_completion()}, id="failed"),
        pytest.param({"runner_factory": _crashing}, id="crashed"),
        pytest.param({"config": _SERIAL, "runner_factory": _interrupted}, id="interrupted"),
    ]


@pytest.mark.parametrize("how", _every_end())
def test_a_look_leaves_nothing_in_the_temporary_folder_on_any_end(
    template_vault: Path, scratch: Path, how: dict[str, Any]
) -> None:
    client = _ScriptedClient(judge_default=how.pop("judge", None))

    _look(template_vault, client, **how)

    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("how", _every_end())
def test_a_look_leaves_the_vault_it_read_as_it_was(
    template_vault: Path, scratch: Path, how: dict[str, Any]
) -> None:
    before = (git_head_sha(template_vault), git_status_porcelain(template_vault))
    client = _ScriptedClient(judge_default=how.pop("judge", None))

    _look(template_vault, client, **how)

    assert (git_head_sha(template_vault), git_status_porcelain(template_vault)) == before


def test_a_look_does_not_touch_the_response_cache_on_disk(
    template_vault: Path, scratch: Path
) -> None:
    _look(template_vault, _ScriptedClient())

    assert not (Path(tempfile.gettempdir()) / "knotica-eval-cache").exists()


def test_the_module_never_builds_the_model_client_itself() -> None:
    source = Path(__import__("knotica.evals.canary.scored", fromlist=["x"]).__file__).read_text(
        "utf-8"
    )
    names = {node.id for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Name)} | {
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    assert "AnthropicClient" not in names


# --------------------------------------------------------------------------------------
# No child process carries a question
# --------------------------------------------------------------------------------------


def test_a_look_starts_no_child_process_but_the_clones_git(
    template_vault: Path,
    scratch: Path,
    watched_spawns: SpawnLog,  # noqa: F811
) -> None:
    _look(template_vault, _ScriptedClient())

    assert watched_spawns.starts, "the spy saw nothing, not even the clone"
    assert watched_spawns.programs() == {"git"}


def test_no_argument_of_any_start_holds_a_word_of_a_question(
    template_vault: Path,
    scratch: Path,
    watched_spawns: SpawnLog,  # noqa: F811
) -> None:
    _look(template_vault, _ScriptedClient())

    assert not any(watched_spawns.holds(marker) for marker in _MARKERS), (
        "a start's arguments held a word of a question"
    )


@needs_ripgrep
def test_the_spy_does_see_a_question_when_retrieval_is_left_to_ripgrep(
    template_vault: Path,
    scratch: Path,
    watched_spawns: SpawnLog,  # noqa: F811
) -> None:
    def default_retrieval(
        client: UsageAccountingClient, cache: ResponseCache, config: HarnessConfig
    ):
        return MessagesApiRunner(client, config.worker_snapshot, cache=cache)

    _look(template_vault, _ScriptedClient(), runner_factory=default_retrieval)

    assert "rg" in watched_spawns.programs()
    assert any(watched_spawns.holds(marker) for marker in _MARKERS)
