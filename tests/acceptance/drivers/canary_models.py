"""Stand in for the generator and the reviewer of a canary's generation, at the model client.

Generation reaches a model through the same ``LLMClient`` seam as an evaluation, so
``drivers.scripted_models.models_replaced`` puts this stand-in in its place and refuses
every network connection. The stand-in routes each request by its content alone, using
only what the specification says each call is shown:

- a **generator** request holds exactly one stored source record (found by the record's
  marker word) and no candidate;
- a **criteria** review holds one candidate and its one source record;
- an **overlap** review holds one candidate and no source record (it is shown the
  topic's golden and trainset questions instead).

It keeps a ledger of every request (its kind, the record or candidate it concerns, and
its whole text), so a scenario can hold what each call was shown, and the order the
generator was asked in. Each request reports, by default, tokens at its own ceiling:
its input at the byte length of its text and its output at the ``max_tokens`` it asked
for, so the spend it reports is the most such a call can cost.

The two replies are JSON texts: the generator returns one object with exactly the keys
``question``, ``reference_answer`` and ``support``; the reviewer returns
``{"verdict": "accept"}`` or ``{"verdict": "drop", "reason": R}``. A ``garbled`` verdict is
encoded as a reply outside that set.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from drivers.canary_sets import Record
from drivers.scripted_models import PRICE_PER_MILLION

GENERATOR = "generator"
CRITERIA = "criteria"
OVERLAP = "overlap"

ACCEPT = "accept"
DROP = "drop"
#: A reviewer answer outside the closed set of verdicts.
GARBLED = "garbled"


@dataclass(frozen=True)
class Candidate:
    question: str
    reference_answer: str
    support: str


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reason: str | None = None


ACCEPTED = Verdict(ACCEPT)


@dataclass(frozen=True)
class Call:
    kind: str
    subject: str
    text: str
    snapshot: str
    input_tokens: int = 0
    output_tokens: int = 0


def default_candidate(record: Record) -> Candidate:
    """A candidate that meets every check: its quote is in its record, its words are its own."""
    name = record.key.replace("-", "")
    return Candidate(
        question=f"Which zqcand{name} zqterm{name} applies?",
        reference_answer=f"The zqref{name} value applies.",
        support=record.quote,
    )


@dataclass
class CanaryAuthor:
    """A zero-network ``LLMClient`` for generation: scripted candidates and verdicts, a ledger.

    ``records`` are the stored records generation may be shown. ``candidates`` and the two
    verdict maps are keyed by record key; a record not named gets ``default_candidate`` and
    is accepted by both reviews. ``usage_at_ceiling`` off reports a few tokens per request.
    """

    records: Sequence[Record]
    candidates: Mapping[str, Candidate] = field(default_factory=dict)
    criteria_verdicts: Mapping[str, Verdict] = field(default_factory=dict)
    overlap_verdicts: Mapping[str, Verdict] = field(default_factory=dict)
    usage_at_ceiling: bool = True
    calls: list[Call] = field(default_factory=list)
    _written: dict[str, str] = field(default_factory=dict)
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
        if self.usage_at_ceiling:
            usage = TokenUsage(len(text.encode("utf-8")), max_tokens)
        else:
            usage = TokenUsage(10, 10)
        with self._lock:
            reply = self._answer(text, snapshot, usage.input_tokens, usage.output_tokens)
        return Completion(text=reply, usage=usage)

    # -- reading the ledger ------------------------------------------------------

    def generator_order(self) -> list[str]:
        """The record key of each generator request, in the order they were made."""
        return [call.subject for call in self.calls if call.kind == GENERATOR]

    def of_kind(self, kind: str) -> list[Call]:
        return [call for call in self.calls if call.kind == kind]

    def requests(self) -> int:
        return len(self.calls)

    def priced_usd(self) -> float:
        """What every request so far costs at the price table, as the stand-in reported it."""
        total = 0.0
        for call in self.calls:
            per_input, per_output = PRICE_PER_MILLION[call.snapshot]
            total += (call.input_tokens * per_input + call.output_tokens * per_output) / 1e6
        return total

    def written_questions(self) -> list[str]:
        return [self.candidate_for(key).question for key in self.generator_order()]

    def candidate_for(self, key: str) -> Candidate:
        record = next(record for record in self.records if record.key == key)
        return self.candidates.get(key, default_candidate(record))

    # -- routing -------------------------------------------------------------------

    def _answer(self, text: str, snapshot: str, tokens_in: int, tokens_out: int) -> str:
        reviewed = [key for key, question in self._written.items() if question in text]
        shown = [record.key for record in self.records if record.tag in text]
        if reviewed:
            key = reviewed[0]
            if key in shown:
                self.calls.append(Call(CRITERIA, key, text, snapshot, tokens_in, tokens_out))
                return encode_verdict(self.criteria_verdicts.get(key, ACCEPTED))
            self.calls.append(Call(OVERLAP, key, text, snapshot, tokens_in, tokens_out))
            return encode_verdict(self.overlap_verdicts.get(key, ACCEPTED))
        if len(shown) != 1:
            raise AssertionError(f"a generator request showed {len(shown)} stored records")
        key = shown[0]
        candidate = self.candidate_for(key)
        self._written[key] = candidate.question
        self.calls.append(Call(GENERATOR, key, text, snapshot, tokens_in, tokens_out))
        return encode_candidate(candidate)


def _conversation_text(system: str, messages: list[Any]) -> str:
    parts = [system]
    for message in messages:
        content = getattr(message, "content", None)
        parts.append(str(content if content is not None else message))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# The two replies, in the wording generation reads
# ---------------------------------------------------------------------------


def encode_candidate(candidate: Candidate) -> str:
    """The generator's reply carrying one candidate: one JSON object with its three fields."""
    return json.dumps(
        {
            "question": candidate.question,
            "reference_answer": candidate.reference_answer,
            "support": candidate.support,
        }
    )


def encode_verdict(verdict: Verdict) -> str:
    """The reviewer's reply: ``accept``, or ``drop`` with a reason; ``garbled`` is neither."""
    if verdict.verdict == GARBLED:
        return json.dumps({"verdict": "maybe"})
    reply: dict[str, str] = {"verdict": verdict.verdict}
    if verdict.reason is not None:
        reply["reason"] = verdict.reason
    return json.dumps(reply)


def require_bound_replies() -> None:
    """Fail fast if either reply encoder cannot encode: both are bound, so this returns."""
    encode_candidate(Candidate("", "", ""))
    encode_verdict(ACCEPTED)
