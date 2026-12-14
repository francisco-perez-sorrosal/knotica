"""What a model is told when a canary is generated, what each call may be shown, and how it answers.

Three calls are made about a candidate: the generator writes it from one stored record, a
reviewer checks it against the criteria, and a second reviewer asks whether it repeats a
question another set already holds. Every word a model reads lives here and nowhere else, as
packaged text a vault's own prompts cannot reach, so the improver can never rewrite what a
canary is written or judged by.

A request holds what its call may be shown and nothing more. Each builder takes only those
values, so a page, another candidate, an earlier verdict or the other sets' questions (where
the call may not see them) cannot be handed to it, and the message is a fixed frame around them.

A reply is parsed once, here, into a closed type. Anything outside the two fixed formats is
:class:`Unparseable`, which carries nothing of the reply: a model's text never travels past
this module as text. Its direct imports are the standard library, the message type of the model
client, the canary's closed sets, the one normalisation of a question's words and the one parser
of a JSON object. Through the seal and that parser it reaches the vault's store, so importing it
loads vault code (and the golden package) though nothing here reads or writes a vault; it loads
no model library.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from knotica.core.records.qa import normalised_words
from knotica.evals.canary.seal import DropReason, Verdict
from knotica.evals.golden.manifest import NotJson, NotObject, parse_json_object
from knotica.evals.llm import Message

__all__ = [
    "CRITERIA",
    "CRITERIA_REVIEW_INSTRUCTIONS",
    "CRITERIA_REVIEW_MAX_TOKENS",
    "GENERATOR_INSTRUCTIONS",
    "GENERATOR_MAX_TOKENS",
    "OVERLAP_REVIEW_INSTRUCTIONS",
    "OVERLAP_REVIEW_MAX_TOKENS",
    "REVIEWER_REASONS",
    "Accepted",
    "Candidate",
    "Dropped",
    "Request",
    "Reviewed",
    "Unparseable",
    "criteria_review_request",
    "generator_request",
    "overlap_review_request",
    "parse_candidate",
    "parse_verdict",
]

#: The most each call's reply may run to; the ceiling is also what the spend rule counts a call
#: at. A candidate is a few lines and a verdict a few words, but the judge model thinks before it
#: answers when the field that would say otherwise is absent, and its thinking shares the ceiling.
#: Measured on it: the generator stays under 750 tokens, the overlap review answers in a dozen,
#: and the criteria review of a doubtful candidate thinks for up to about a thousand. At 256 the
#: criteria review was cut short on three candidates in ten, each dropped as outside the format.
GENERATOR_MAX_TOKENS: Final = 1024
CRITERIA_REVIEW_MAX_TOKENS: Final = 2048
OVERLAP_REVIEW_MAX_TOKENS: Final = 256

#: The reasons the act gives a drop itself, which a reviewer may not give.
_ACT_REASONS: Final = frozenset(
    {DropReason.UNPARSEABLE, DropReason.EQUAL_TEXT, DropReason.PERSON, DropReason.UNREVIEWED}
)
#: What a reviewer may say, in the order the set declares them.
REVIEWER_REASONS: Final = tuple(reason for reason in DropReason if reason not in _ACT_REASONS)

_CANDIDATE_KEYS: Final = ("question", "reference_answer", "support")


# --- The text a model reads ---------------------------------------------------------

CRITERIA: Final = """\
A good question meets every one of these criteria.

1. It can be answered from the record alone by someone who has never been told which record it
   came from. It names its subject in full and depends on nothing that comes before or after it.
2. It does not name or lean on "the document", "the source" or "the page", nor on "the record",
   "this text", "the passage", "the section" or any phrase like them.
3. Its answer is stated in the record, in words a reader can point to. It is not worked out from
   several facts, guessed, or taken from general knowledge.
4. Its answer is not a count, and not the state of a document that is edited over time (how many
   entries it holds, which of them are still open, what it says now). Such an answer changes when
   the document is edited, and the test would then fail for the wrong reason.
5. It does not contain its own answer: no part of the answer appears in the question, and the
   wording of the question does not give it away."""

_REPLY_ONLY_JSON: Final = (
    "Reply with one JSON object and nothing else: no introduction, no comment, no markdown."
)

GENERATOR_INSTRUCTIONS: Final = f"""\
You write one question for a closed-book test of a personal knowledge base. You are given the \
criteria a good question meets and one record, a short passage stored in the knowledge base. \
The test will put your question, later, to a system that has not been told which record it \
came from, and will compare what the system answers with the reference answer you write.

Write one question that meets every criterion and asks about one fact the record states. Write \
the reference answer as the record states it, in as few words as it allows. Write one short \
quote, copied word for word from the record, that states the answer.

For example, from an invented record saying "The Orrin ferry carries at most 40 passengers and \
sails every hour from the north quay.", a good question is "How often does the Orrin ferry sail \
from the north quay?" and a poor one is "According to the document, how often does the ferry \
sail?", which leans on the document and does not say which ferry.

{_REPLY_ONLY_JSON} The object has exactly these three keys, each a non-empty string: \
"question", "reference_answer" and "support" (the quote)."""

_REASON_MEANINGS: Final = {
    DropReason.NOT_GROUNDED: "the answer is not stated in the record (it is inferred, guessed or contradicted)",
    DropReason.NOT_STANDALONE: "someone not told which record it came from could not answer it, or it names the document",
    DropReason.ANSWER_IN_QUESTION: "the question contains its own answer",
    DropReason.LIVING_COUNT: "the answer is a count, or the state of a document edited over time",
    DropReason.TRIVIAL: "anyone could answer it without the record, or it asks for a word its own wording nearly gives",
    DropReason.OVERLAP: "it asks for the same fact as one of the listed questions",
}

_VERDICT_FORMAT: Final = (
    f'{_REPLY_ONLY_JSON} Answer {{"verdict": "{Verdict.ACCEPT}"}}, or '
    f'{{"verdict": "{Verdict.DROP}", "reason": R}} with R spelt exactly as listed.'
)


def _reason_lines(reasons: Sequence[DropReason]) -> str:
    return "\n".join(f"- {reason}: {_REASON_MEANINGS[reason]}" for reason in reasons)


CRITERIA_REVIEW_INSTRUCTIONS: Final = f"""\
You check one candidate question for a closed-book test of a personal knowledge base. You are \
given the criteria a good question meets, the candidate (its question, its reference answer and \
the quote it was written from) and the record it was written from. You cannot change the \
candidate: you accept it as it stands or drop it.

Accept the candidate when it meets every criterion. Otherwise drop it for the first of these \
reasons that applies:
{_reason_lines(REVIEWER_REASONS[:-1])}

{_VERDICT_FORMAT}"""

OVERLAP_REVIEW_INSTRUCTIONS: Final = f"""\
You check one candidate question for a closed-book test of a personal knowledge base. You are \
given the candidate's question and reference answer, and a list of questions that other tests of \
the same knowledge base already hold. You are shown no record. You cannot change the candidate.

Decide whether the candidate asks for the same fact as any question in the list, in the same \
words or in others. Accept it when it asks for a different fact from each of them. Drop it, for \
the reason below, when it asks for the same fact as any one of them:
{_reason_lines(REVIEWER_REASONS[-1:])}

{_VERDICT_FORMAT}"""


# --- Closed values --------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """One candidate as the generator wrote it: a question, its answer and the quote behind it."""

    question: str
    reference_answer: str
    support: str

    def __post_init__(self) -> None:
        for name in _CANDIDATE_KEYS:
            if not _is_usable_text(getattr(self, name)):
                raise ValueError(f"a candidate's {name} has no word or cannot be stored as UTF-8")


def _is_usable_text(text: str) -> bool:
    """Whether a field of a candidate holds a word once normalised and can be encoded as UTF-8.

    A question of zero-width characters or of punctuation alone would digest as nothing, and a
    lone surrogate cannot be written to the canary's file: neither is a candidate.
    """
    if not normalised_words(text):
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


@dataclass(frozen=True)
class Request:
    """One call to a model: the system text, its one user message, its ceiling and its reply schema."""

    system: str
    message: Message
    max_tokens: int
    json_schema: dict[str, object]


@dataclass(frozen=True)
class Accepted:
    """A reviewer's answer: the candidate stands."""


@dataclass(frozen=True)
class Dropped:
    """A reviewer's answer: the candidate goes, for one of the six reasons a reviewer may give."""

    reason: DropReason

    def __post_init__(self) -> None:
        if self.reason not in REVIEWER_REASONS:
            raise ValueError(f"a reviewer cannot drop a candidate as {self.reason.value}")


@dataclass(frozen=True)
class Unparseable:
    """A reply outside the fixed format. It holds nothing of the reply, by construction."""


Reviewed = Accepted | Dropped


# --- Requests ---------------------------------------------------------------------------


def generator_request(record_text: str) -> Request:
    """The generator's call: the criteria and one record's text, and nothing else."""
    content = f"{CRITERIA}\n\nRecord:\n{record_text}"
    return Request(
        GENERATOR_INSTRUCTIONS,
        Message("user", content),
        GENERATOR_MAX_TOKENS,
        _schema(_candidate_properties()),
    )


def criteria_review_request(candidate: Candidate, record_text: str) -> Request:
    """The criteria review: the criteria, the candidate's three fields and its record."""
    content = (
        f"{CRITERIA}\n\n"
        f"Candidate question:\n{candidate.question}\n\n"
        f"Candidate reference answer:\n{candidate.reference_answer}\n\n"
        f"Candidate quote:\n{candidate.support}\n\n"
        f"Record:\n{record_text}"
    )
    return _review(CRITERIA_REVIEW_INSTRUCTIONS, content, CRITERIA_REVIEW_MAX_TOKENS)


def overlap_review_request(
    question: str, reference_answer: str, held_questions: Sequence[str]
) -> Request:
    """The overlap review: the candidate's question and answer and the other sets' questions.

    It takes no quote and no record, so neither can be shown to it.
    """
    held = "\n".join(f"- {held_question}" for held_question in held_questions) or "(none)"
    content = (
        f"Candidate question:\n{question}\n\n"
        f"Candidate reference answer:\n{reference_answer}\n\n"
        f"Questions already held:\n{held}"
    )
    return _review(OVERLAP_REVIEW_INSTRUCTIONS, content, OVERLAP_REVIEW_MAX_TOKENS)


def _review(system: str, content: str, max_tokens: int) -> Request:
    return Request(
        system,
        Message("user", content),
        max_tokens,
        _schema(_verdict_properties(), required=["verdict"]),
    )


def _schema(properties: dict[str, object], required: list[str] | None = None) -> dict[str, object]:
    """A fresh schema per request, so no caller can change another's."""
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }


def _candidate_properties() -> dict[str, object]:
    return {key: {"type": "string"} for key in _CANDIDATE_KEYS}


def _verdict_properties() -> dict[str, object]:
    return {
        "verdict": {"type": "string", "enum": [verdict.value for verdict in Verdict]},
        "reason": {"type": "string", "enum": [reason.value for reason in REVIEWER_REASONS]},
    }


# --- Replies ----------------------------------------------------------------------------


def parse_candidate(text: str) -> Candidate | Unparseable:
    """The candidate a generator's reply holds: exactly the three keys, once each, every one a string
    with a word in it that can be stored."""
    fields = parse_json_object(text, refuse_repeated_keys=True)
    if isinstance(fields, (NotJson, NotObject)) or set(fields) != set(_CANDIDATE_KEYS):
        return Unparseable()
    values = [fields[key] for key in _CANDIDATE_KEYS]
    if not all(isinstance(value, str) and _is_usable_text(value) for value in values):
        return Unparseable()
    return Candidate(*(str(value) for value in values))


def parse_verdict(text: str) -> Reviewed | Unparseable:
    """A reviewer's answer: ``accept`` alone, or ``drop`` with one of the six reasons, nothing more,
    and no key said twice."""
    fields = parse_json_object(text, refuse_repeated_keys=True)
    if isinstance(fields, (NotJson, NotObject)):
        return Unparseable()
    verdict = _member(Verdict, fields.get("verdict"))
    if verdict is Verdict.ACCEPT and set(fields) == {"verdict"}:
        return Accepted()
    if verdict is Verdict.DROP and set(fields) == {"verdict", "reason"}:
        reason = _member(DropReason, fields["reason"])
        if reason is not None and reason in REVIEWER_REASONS:
            return Dropped(reason)
    return Unparseable()


def _member[E: (Verdict, DropReason)](members: type[E], value: object) -> E | None:
    """The member a reply's value spells exactly, or none: a value of another kind is none."""
    if not isinstance(value, str):
        return None
    try:
        return members(value)
    except ValueError:
        return None
