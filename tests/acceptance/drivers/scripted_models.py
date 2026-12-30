"""Stand in for the two models an evaluation calls, at the one network boundary.

An evaluation reaches a model only through an ``LLMClient`` whose ``complete`` takes
the model snapshot as an argument. ``ScriptedModels`` is such a client: it answers the
answerer (worker) and grades as the judge, from a script the scenario sets, and keeps
a ledger of every request per model, with the tokens it reported. No request leaves
the process: while ``models_replaced`` is active, every binding of the real client in
knotica's loaded modules builds this stand-in instead, a credential placeholder
satisfies the "is eval configured" check, and opening a socket fails loudly.

The script is per question: the n-th request to answer a question gets the n-th entry
of that question's answers (cycling), and a judge request for that question grades
with the entry of the same index. So a run that answers every question afresh walks
each question's script one step per evaluation, and a run that reused a stored answer
would not.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import patch

JUDGE_MODEL = "claude-sonnet-5"
ANSWERER_MODEL = "claude-haiku-4-5-20251001"

#: List prices, US dollars per million input and output tokens, as the specification
#: fixes them for the pinned models.
PRICE_PER_MILLION = {
    JUDGE_MODEL: (2.0, 10.0),
    ANSWERER_MODEL: (1.0, 5.0),
}

#: A citation key the template vault's stored sources resolve, so every answer that
#: cites it has full citation validity.
RESOLVING_CITATION = "wang2024awm"

#: A model no price table holds.
UNPRICED_MODEL = "claude-unpriced-test-model-0"

_CREDENTIAL_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"


@dataclass(frozen=True)
class Step:
    """What one evaluation of one question gets: the answer text and the judge's grade."""

    answer: str
    grade: float


@dataclass(frozen=True)
class Usage:
    """The tokens one request reports."""

    input_tokens: int
    output_tokens: int


@dataclass
class ModelLedger:
    """Every request one model received, and the tokens reported for them."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def priced_usd(self, model: str) -> float:
        per_input, per_output = PRICE_PER_MILLION[model]
        return (self.input_tokens * per_input + self.output_tokens * per_output) / 1_000_000


@dataclass
class ScriptedModels:
    """A zero-network ``LLMClient``: scripted answers and grades, and a ledger per model.

    ``questions`` maps each golden question's text to its script. Set ``script`` again
    between phases of a scenario to change what the next evaluations see.
    ``fail_on_answer`` makes the n-th answerer request (counted from the start, 1-based)
    raise, as a failed request would.
    """

    script: dict[str, Sequence[Step]]
    answerer_usage: Usage = Usage(120, 60)
    judge_usage: Usage = Usage(200, 20)
    fail_on_answer: int | None = None
    ledgers: dict[str, ModelLedger] = field(default_factory=dict)
    _answered: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- the LLMClient protocol ------------------------------------------------

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Any],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Any:
        from knotica.evals.llm import Completion, TokenUsage

        text = _conversation_text(system, messages)
        question = self._question_in(text)
        with self._lock:
            is_judge = _is_judge_request(system)
            usage = self.judge_usage if is_judge else self.answerer_usage
            ledger = self.ledgers.setdefault(snapshot, ModelLedger())
            ledger.requests += 1
            ledger.input_tokens += usage.input_tokens
            ledger.output_tokens += usage.output_tokens
            if is_judge:
                step = self._current_step(question)
                body = {"reasoning": "scripted grade", "score": step.grade}
            else:
                self._answered[question] = self._answered.get(question, 0) + 1
                if (
                    self.fail_on_answer is not None
                    and self.answer_requests() == self.fail_on_answer
                ):
                    raise ScriptedRequestFailure("the scripted model request failed")
                step = self._current_step(question)
                body = {"answer": step.answer, "citations": [RESOLVING_CITATION]}
        return Completion(
            text=json.dumps(body), usage=TokenUsage(usage.input_tokens, usage.output_tokens)
        )

    # -- reading the ledger ----------------------------------------------------

    def answer_requests(self) -> int:
        return sum(self._answered.values())

    def requests_to(self, model: str) -> int:
        return self.ledgers.get(model, ModelLedger()).requests

    def total_requests(self) -> int:
        return sum(ledger.requests for ledger in self.ledgers.values())

    def priced_usd(self) -> float:
        """What every request so far costs at the specification's list prices."""
        return sum(ledger.priced_usd(model) for model, ledger in self.ledgers.items())

    def reset_ledger(self) -> None:
        with self._lock:
            self.ledgers.clear()

    # -- helpers -----------------------------------------------------------------

    def _question_in(self, text: str) -> str:
        matches = [question for question in self.script if question in text]
        if len(matches) != 1:
            raise AssertionError(f"a model request named {len(matches)} scripted questions")
        return matches[0]

    def _current_step(self, question: str) -> Step:
        steps = self.script[question]
        index = max(self._answered.get(question, 1) - 1, 0)
        return steps[index % len(steps)]


class ScriptedRequestFailure(RuntimeError):
    """A model request the script makes fail."""


def _conversation_text(system: str, messages: list[Any]) -> str:
    parts = [system]
    for message in messages:
        content = getattr(message, "content", None)
        parts.append(str(content if content is not None else message))
    return "\n".join(parts)


def _is_judge_request(system: str) -> bool:
    # The judge's system prompt carries this phrase and the answerer's never does; the
    # harness's own offline tests route on it the same way.
    return "impartial grader" in system


# ---------------------------------------------------------------------------
# Scripts
# ---------------------------------------------------------------------------


def steady(
    questions: Sequence[str], grade: float, answer: str = "A steady answer."
) -> dict[str, Sequence[Step]]:
    """Every question answered the same way and given the same grade, every time."""
    return {question: (Step(answer, grade),) for question in questions}


def wobbling(questions: Sequence[str]) -> dict[str, Sequence[Step]]:
    """Grades that move from one evaluation to the next, question by question, out of step.

    The first question's answer changes with its grade; the second keeps one answer and
    only its grade moves; the rest move with phases that roughly cancel in the mean.
    """
    script: dict[str, Sequence[Step]] = {}
    for index, question in enumerate(questions):
        grades = _rotated((0.9, 0.6, 0.8, 0.5, 0.7), index)
        if index == 1:
            script[question] = tuple(Step("One fixed answer.", grade) for grade in grades)
        else:
            script[question] = tuple(
                Step(f"Answer drawn with grade {grade}.", grade) for grade in grades
            )
    return script


def shocked(questions: Sequence[str]) -> dict[str, Sequence[Step]]:
    """Every question's grade moves together: a shock shared by the whole evaluation."""
    grades = (0.9, 0.5, 0.9, 0.5, 0.9)
    return {
        question: tuple(Step(f"Answer at grade {grade}.", grade) for grade in grades)
        for question in questions
    }


def _rotated(values: Sequence[float], by: int) -> tuple[float, ...]:
    shift = by % len(values)
    return tuple(values[shift:]) + tuple(values[:shift])


# ---------------------------------------------------------------------------
# Replacing the real client
# ---------------------------------------------------------------------------


@contextmanager
def models_replaced(models: ScriptedModels) -> Iterator[ScriptedModels]:
    """Every evaluation started while active talks to ``models``; nothing reaches a network."""
    _import_the_evaluation_modules()
    from knotica.evals import llm

    real_client = llm.AnthropicClient
    targets = [
        name
        for name, module in list(sys.modules.items())
        if name.startswith("knotica") and getattr(module, "AnthropicClient", None) is real_client
    ]
    with _patched_clients(targets, models), _credential_placeholder(), _network_refused():
        yield models


def _import_the_evaluation_modules() -> None:
    import importlib

    for name in (
        "dspy",
        "knotica.evals.llm",
        "knotica.evals.harness",
        "knotica.cli.eval",
        "knotica.cli.loop",
        "knotica.core.loop",
        "knotica.mcp_server.tools_vault",
        # Every module that binds the client by name: one first imported while the stand-in is
        # in place would keep it for the rest of the process.
        "knotica.core.query_engine",
        "knotica.mcp_server.server",
    ):
        try:
            importlib.import_module(name)
        except ModuleNotFoundError:
            continue


@contextmanager
def _patched_clients(targets: list[str], models: ScriptedModels) -> Iterator[None]:
    patchers = [patch(f"{name}.AnthropicClient", lambda *_a, **_k: models) for name in targets]
    for patcher in patchers:
        patcher.start()
    try:
        yield
    finally:
        for patcher in reversed(patchers):
            patcher.stop()


@contextmanager
def _credential_placeholder() -> Iterator[None]:
    # The stand-in never reads it; it only satisfies the check that an evaluation is
    # configured before any client is built.
    with patch.dict(os.environ, {_CREDENTIAL_VARIABLE: "offline-placeholder"}):
        yield


@contextmanager
def _network_refused() -> Iterator[None]:
    """Refuse every connection to a network address; local pipes (an event loop's) still work."""
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def _guard(sock: socket.socket) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError("an acceptance scenario must never open a network connection")

    def _connect(sock: socket.socket, address: Any) -> None:
        _guard(sock)
        real_connect(sock, address)

    def _connect_ex(sock: socket.socket, address: Any) -> int:
        _guard(sock)
        return real_connect_ex(sock, address)

    with (
        patch.object(socket.socket, "connect", _connect),
        patch.object(socket.socket, "connect_ex", _connect_ex),
    ):
        yield
