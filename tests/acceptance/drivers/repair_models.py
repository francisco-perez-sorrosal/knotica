"""Stand in for the models of a repair: the worker and the judge of its readings, and the writer.

``Readers`` answers as the worker and grades as the judge. How well it answers depends on the
prompt it is given: a scenario says, for each prompt by a mark that stands in its text, what
grades its questions get in its first reading, in its second and so on. ``Writer`` gives the
prompts a scenario wrote beforehand, one for each request. No request leaves the process.

Both share one ``Meter``. It prices every request from the packaged price table, keeps what each
role was sent, and adds up, as each request starts, what was billed, what the requests under way
could cost at worst and what this one could: the sum a cap must hold. At worst a request costs
one token of input for each byte it was sent, and all the output it allowed. A stand-in that
reports inflated usage reports exactly that.
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from drivers.scripted_models import RESOLVING_CITATION, _conversation_text, _is_judge_request

WORKER, JUDGE, WRITER = "worker", "judge", "writer"

#: A key that no stored source of the vault has, so an answer that cites it is half valid.
UNRESOLVED_CITATION = "nobody1999nothing"

#: Stands in everything the judge says about an answer.
JUDGES_REASON = "zqjudgesreason"

#: How many requests wait for each other, so that those a reading may send together are under way
#: together, and how long at most. The time only ends the wait: no scenario reads it.
_TOGETHER, _OVERLAP_SECONDS = 4, 0.05


@dataclass(frozen=True)
class Grade:
    """What one answer gets: the judge's grade, and whether all it cites is a stored source."""

    accuracy: float
    cites_well: bool = True


GOOD = Grade(0.9)

#: The grades of one reading, by the question's number; a question not named is ``GOOD``.
Reading = Mapping[int, Grade]
ALL_GOOD: Reading = {}


@dataclass(frozen=True)
class Sent:
    """One request, as the stand-in received it."""

    role: str
    model: str
    text: str
    mark: str | None  # of the prompt the worker was given; None for the other roles
    question: int | None
    billed_before: float


@dataclass
class Meter:
    """What was asked, in order, and what it cost.

    ``inflated`` says which requests report their worst case instead of a few tokens, and
    ``at_the_first`` is done while the first request is under way.
    """

    requests: list[Sent] = field(default_factory=list)
    billed_usd: float = 0.0
    most_it_could_reach: float = 0.0
    overlapping: bool = False
    inflated: Callable[[Meter, str, str | None], bool] = lambda *_: False
    at_the_first: Callable[[], object] = lambda: None
    _under_way: dict[int, float] = field(default_factory=dict)
    _changed: threading.Condition = field(default_factory=threading.Condition)

    def sent_to(self, role: str) -> list[Sent]:
        return [sent for sent in self.requests if sent.role == role]

    def readings_of(self, mark: str) -> int:
        """How many times each question was answered with the prompt of ``mark``."""
        asked = Counter(s.question for s in self.sent_to(WORKER) if s.mark == mark)
        times = set(asked.values())
        assert len(times) <= 1, f"the questions were not asked equally often: {asked}"
        return times.pop() if times else 0

    def request(
        self, role: str, model: str, text: str, max_tokens: int, **about: Any
    ) -> tuple[int, int]:
        """Record one request and bill it; the input and output tokens it reports."""
        per_input, per_output = _price(model)
        input_bytes = len(text.encode("utf-8"))
        at_worst = (input_bytes * per_input + max_tokens * per_output) / 1_000_000
        mark = about.get("mark")
        with self._changed:
            sent = Sent(role, model, text, mark, about.get("question"), self.billed_usd)
            self.requests.append(sent)
            key = len(self.requests)
            self._under_way[key] = at_worst
            reached = self.billed_usd + sum(self._under_way.values())
            self.most_it_could_reach = max(self.most_it_could_reach, reached)
            self._changed.notify_all()
            if self.overlapping:
                self._changed.wait_for(lambda: len(self._under_way) >= _TOGETHER, _OVERLAP_SECONDS)
            inflated = self.inflated(self, role, mark)
        if key == 1:
            self.at_the_first()
        tokens = (input_bytes, max_tokens) if inflated else (100, 20)
        with self._changed:
            del self._under_way[key]
            self.billed_usd += (tokens[0] * per_input + tokens[1] * per_output) / 1_000_000
        return tokens


def _price(model: str) -> tuple[float, float]:
    from knotica.evals.harness.accounting import PACKAGED_PRICES

    assert model in PACKAGED_PRICES, f"a model with no known price was asked: {model}"
    per_input, per_output = PACKAGED_PRICES[model]
    return float(per_input), float(per_output)


def always(_meter: Meter, _role: str, _mark: str | None) -> bool:
    return True


def once_written(meter: Meter, _role: str, _mark: str | None) -> bool:
    """True from the first request to the writer on."""
    return any(sent.role == WRITER for sent in meter.requests)


# ---------------------------------------------------------------------------
# The worker and the judge
# ---------------------------------------------------------------------------


@dataclass
class Readers:
    """An ``LLMClient`` that answers as the worker and grades as the judge.

    ``readings`` holds, by a prompt's mark, the grades of its readings in order; the last one
    repeats. ``exactly`` holds, by a mark, the whole system text a worker gets for that very
    prompt: any other text with the mark is a variant of it, and is graded and counted under
    ``variant_of`` the mark. Being given a prompt with no known mark fails.

    ``judge_says`` holds, by a question's number, the judge's whole replies about it in order, in
    place of a well-formed one with the answer's grade.
    """

    questions: Sequence[str]
    readings: Mapping[str, Sequence[Reading]]
    meter: Meter = field(default_factory=Meter)
    exactly: Mapping[str, str] = field(default_factory=dict)
    judge_says: Mapping[int, Sequence[str]] = field(default_factory=dict)
    given: dict[str, str] = field(default_factory=dict)  # by a mark, the first system text
    _answers: list[tuple[int, Grade]] = field(default_factory=list)
    _asked: Counter[tuple[str, int]] = field(default_factory=Counter)
    _lock: threading.Lock = field(default_factory=threading.Lock)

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
        if _is_judge_request(system):
            question, grade = self._answers[_number_after("answer-number-", text)]
            replies = self.judge_says.get(question, ())
            turn = sum(sent.question == question for sent in self.meter.sent_to(JUDGE))
            tokens = self.meter.request(JUDGE, snapshot, text, max_tokens, question=question)
            if replies:
                assert turn < len(replies), f"the judge was asked {turn + 1} times"
                return Completion(text=replies[turn], usage=TokenUsage(*tokens))
            body: dict[str, Any] = {"reasoning": JUDGES_REASON, "score": grade.accuracy}
        else:
            question = self._question_in(text)
            mark = self._mark_in(system)
            self.given.setdefault(mark, system)
            tokens = self.meter.request(
                WORKER, snapshot, text, max_tokens, mark=mark, question=question
            )
            body = self._answer(mark, question)
        return Completion(text=json.dumps(body), usage=TokenUsage(*tokens))

    def _answer(self, mark: str, question: int) -> dict[str, Any]:
        with self._lock:
            turn = self._asked[mark, question]
            self._asked[mark, question] += 1
            script = self.readings[mark]
            grade = script[min(turn, len(script) - 1)].get(question, GOOD)
            self._answers.append((question, grade))
            number = len(self._answers) - 1
        cited = [RESOLVING_CITATION] + ([] if grade.cites_well else [UNRESOLVED_CITATION])
        return {"answer": f"{shown_answer(question)} answer-number-{number} ", "citations": cited}

    def _question_in(self, text: str) -> int:
        found = [n for n, question in enumerate(self.questions) if question in text]
        assert len(found) == 1, f"a worker request named {len(found)} of the questions"
        return found[0]

    def _mark_in(self, system: str) -> str:
        found = [mark for mark in self.readings if mark in system]
        assert len(found) == 1, f"a worker was given {len(found)} known prompts: {found}"
        mark = found[0]
        whole = self.exactly.get(mark, system)
        return mark if whole.split() == system.split() else variant_of(mark)


def variant_of(mark: str) -> str:
    return f"a variant of {mark}"


def shown_answer(question: int) -> str:
    """The words every answer to the question holds; more than eight in a row."""
    return (
        f"The worker told case {question} that routines kept from old runs "
        f"shorten each later run a lot."
    )


def _number_after(words: str, text: str) -> int:
    return int(text.rsplit(words, 1)[1].split(" ", 1)[0].split("\\", 1)[0])


# ---------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Wrote:
    """A well-formed reply: a whole new prompt, and what the writer says of it."""

    prompt: str
    account: str = "I made the steps plainer."


#: A reply with no prompt in it, one that hit its output limit, and one that declined. The real
#: client raises for the last two, with the tokens they were billed, and so does the stand-in.
UNREADABLE, CUT_OFF, REFUSED = "unreadable", "cut off", "refused"
UNUSABLE = (UNREADABLE, CUT_OFF, REFUSED)


@dataclass
class Writer:
    """An ``LLMClient`` that gives ``replies`` in order; being asked once more fails."""

    replies: Sequence[Wrote | str]
    meter: Meter
    spell: Callable[[Wrote], str]  # a well-formed reply's text, as the interface words it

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
        from knotica.core.errors import ErrorCode
        from knotica.evals.llm import Completion, LLMIncompleteResponseError, TokenUsage

        text = _conversation_text(system, messages)
        reply = self.reply_to(text)
        usage = TokenUsage(*self.meter.request(WRITER, snapshot, text, max_tokens))
        if reply in (CUT_OFF, REFUSED):
            raise LLMIncompleteResponseError(ErrorCode.LLM_API_ERROR, str(reply), usage=usage)
        said = self.spell(reply) if isinstance(reply, Wrote) else "Let us talk of something else."
        return Completion(text=said, usage=usage)

    def reply_to(self, _text: str) -> Wrote | str:
        turn = len(self.meter.sent_to(WRITER))
        assert turn < len(self.replies), f"the writer was asked {turn + 1} times"
        return self.replies[turn]
