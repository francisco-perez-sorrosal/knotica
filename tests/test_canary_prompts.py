"""The canary's packaged instructions, request builders and reply parsers (``evals.canary.prompts``).

A request holds what its call may be shown and nothing else: the generator the criteria and
one record, the criteria review the criteria, the candidate and its record, the overlap
review the candidate's question and answer and the other sets' questions. Each builder takes
only those values, so no other value can be handed to it, and the text it builds is its fixed
frame plus those values. A reply is parsed once, into a closed type: anything outside the
formats the specification fixes is :class:`Unparseable`, which holds nothing of the reply.
"""

import ast
import inspect
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.evals.canary import prompts
from knotica.evals.canary.prompts import (
    CRITERIA,
    CRITERIA_REVIEW_INSTRUCTIONS,
    GENERATOR_INSTRUCTIONS,
    GENERATOR_MAX_TOKENS,
    CRITERIA_REVIEW_MAX_TOKENS,
    OVERLAP_REVIEW_INSTRUCTIONS,
    OVERLAP_REVIEW_MAX_TOKENS,
    REVIEWER_REASONS,
    Accepted,
    Candidate,
    Dropped,
    Unparseable,
    criteria_review_request,
    generator_request,
    overlap_review_request,
    parse_candidate,
    parse_verdict,
)
from knotica.evals.canary.seal import DropReason

CANDIDATE = Candidate(
    question="Which zqquestion applies at the zqjunction?",
    reference_answer="The zqanswer value applies.",
    support="the zqanswer value applies there",
)
RECORD = "A zqrecord states that the zqanswer value applies there, and says no more."
OTHER_RECORD = "A different zqother paragraph about something else entirely."

SIX_REASONS = [
    "not-grounded",
    "not-standalone",
    "answer-in-question",
    "living-count",
    "trivial",
    "overlap",
]


def _remainder(text: str, *values: str) -> str:
    """The text with every value a request was handed taken out: the frame alone."""
    for value in values:
        text = text.replace(value, "")
    return text


# --- What each request holds ---------------------------------------------------------


def test_the_generator_is_asked_with_its_instructions_as_system_and_one_user_message() -> None:
    request = generator_request(RECORD)

    assert request.system == GENERATOR_INSTRUCTIONS
    assert request.message.role == "user"


def test_the_generator_is_shown_the_criteria_and_the_record() -> None:
    content = generator_request(RECORD).message.content

    assert CRITERIA in content
    assert RECORD in content


def test_the_generator_builder_takes_the_record_text_and_nothing_else() -> None:
    assert list(inspect.signature(generator_request).parameters) == ["record_text"]


def test_the_generator_message_is_its_fixed_frame_and_the_record_alone() -> None:
    first = generator_request(RECORD).message.content
    second = generator_request(OTHER_RECORD).message.content

    assert _remainder(first, RECORD) == _remainder(second, OTHER_RECORD)


def test_the_generator_is_not_shown_another_record_a_question_or_a_candidate() -> None:
    content = generator_request(RECORD).message.content

    assert OTHER_RECORD not in content
    assert CANDIDATE.question not in content


def test_the_criteria_review_is_shown_the_criteria_the_three_fields_and_the_record() -> None:
    request = criteria_review_request(CANDIDATE, RECORD)

    assert request.system == CRITERIA_REVIEW_INSTRUCTIONS
    assert request.message.role == "user"
    for shown in (
        CRITERIA,
        CANDIDATE.question,
        CANDIDATE.reference_answer,
        CANDIDATE.support,
        RECORD,
    ):
        assert shown in request.message.content


def test_the_criteria_review_builder_takes_the_candidate_and_its_record_alone() -> None:
    parameters = list(inspect.signature(criteria_review_request).parameters)

    assert parameters == ["candidate", "record_text"]


def test_the_criteria_review_message_is_its_frame_and_those_values_alone() -> None:
    other = Candidate("A zqother question?", "A zqother answer.", "a zqother quote")
    first = criteria_review_request(CANDIDATE, RECORD).message.content
    second = criteria_review_request(other, OTHER_RECORD).message.content

    frame = _remainder(
        first, RECORD, CANDIDATE.question, CANDIDATE.reference_answer, CANDIDATE.support
    )
    other_frame = _remainder(
        second, OTHER_RECORD, other.question, other.reference_answer, other.support
    )
    assert frame == other_frame


def test_the_overlap_review_is_shown_the_question_the_answer_and_the_other_sets_questions() -> None:
    held = ("Which zqheld one applies?", "What does the zqheld two do?")
    request = overlap_review_request(CANDIDATE.question, CANDIDATE.reference_answer, held)

    assert request.system == OVERLAP_REVIEW_INSTRUCTIONS
    assert request.message.role == "user"
    for shown in (CANDIDATE.question, CANDIDATE.reference_answer, *held):
        assert shown in request.message.content
    assert request.message.content.index(held[0]) < request.message.content.index(held[1])


def test_the_overlap_review_builder_takes_no_record_and_no_quote() -> None:
    parameters = list(inspect.signature(overlap_review_request).parameters)

    assert parameters == ["question", "reference_answer", "held_questions"]


def test_the_overlap_review_is_shown_no_record_no_quote_and_not_the_criteria() -> None:
    content = overlap_review_request(
        CANDIDATE.question, CANDIDATE.reference_answer, ("Which zqheld applies?",)
    ).message.content

    assert RECORD not in content
    assert CANDIDATE.support not in content
    assert CRITERIA not in content


def test_the_overlap_review_message_is_its_frame_and_those_values_alone() -> None:
    first = overlap_review_request("A zqone?", "A zqone answer.", ("A zqheld?",)).message.content
    second = overlap_review_request(
        "A zqtwo?", "A zqtwo answer.", ("Another zqheld?",)
    ).message.content

    assert _remainder(first, "A zqone?", "A zqone answer.", "A zqheld?") == _remainder(
        second, "A zqtwo?", "A zqtwo answer.", "Another zqheld?"
    )


def test_an_overlap_review_with_no_other_questions_still_builds() -> None:
    request = overlap_review_request(CANDIDATE.question, CANDIDATE.reference_answer, ())

    assert CANDIDATE.question in request.message.content


@pytest.mark.parametrize(
    "build",
    [
        lambda: generator_request(RECORD),
        lambda: criteria_review_request(CANDIDATE, RECORD),
        lambda: overlap_review_request(CANDIDATE.question, CANDIDATE.reference_answer, ("A?",)),
    ],
    ids=["generator", "criteria", "overlap"],
)
def test_no_request_names_a_set_the_generator_must_not_know_of(build: Callable[[], object]) -> None:
    request = build()
    text = (request.system + request.message.content).casefold()  # type: ignore[attr-defined]

    for forbidden in ("golden", "trainset", "canary", "holdout"):
        assert forbidden not in text


# --- The criteria and the instructions -------------------------------------------------


def test_the_criteria_state_each_property_of_a_good_question() -> None:
    text = CRITERIA.casefold()

    assert "alone" in text and "never been told" in text
    for phrase in ('"the document"', '"the source"', '"the page"'):
        assert phrase in text
    assert "stated in the record" in text
    assert "count" in text and "edited over time" in text
    assert "its own answer" in text


def test_the_reviewer_reasons_are_the_six_the_specification_closes() -> None:
    assert [reason.value for reason in REVIEWER_REASONS] == SIX_REASONS


def test_the_criteria_reviewer_is_told_every_reason_but_the_overlap_one() -> None:
    for reason in SIX_REASONS[:-1]:
        assert reason in CRITERIA_REVIEW_INSTRUCTIONS
    assert "overlap" not in CRITERIA_REVIEW_INSTRUCTIONS


def test_the_overlap_reviewer_is_told_the_overlap_reason_and_no_other() -> None:
    assert "overlap" in OVERLAP_REVIEW_INSTRUCTIONS
    for reason in SIX_REASONS[:-1]:
        assert reason not in OVERLAP_REVIEW_INSTRUCTIONS


def test_the_instructions_say_the_reply_is_one_json_object_of_the_fixed_keys() -> None:
    for key in ("question", "reference_answer", "support"):
        assert key in GENERATOR_INSTRUCTIONS
    for reviewer in (CRITERIA_REVIEW_INSTRUCTIONS, OVERLAP_REVIEW_INSTRUCTIONS):
        assert "verdict" in reviewer and "reason" in reviewer


def test_the_ceilings_are_1024_to_write_2048_to_check_the_criteria_and_256_to_check_overlap() -> (
    None
):
    """The criteria review's ceiling leaves room for the model's thinking, which shares it.

    Measured on the judge model: a criteria review of a doubtful candidate thinks for up to
    about a thousand tokens before its verdict, and at 256 three candidates in ten were cut
    short and dropped as outside the format. The overlap review answers in a dozen tokens.
    """
    assert GENERATOR_MAX_TOKENS == 1024
    assert CRITERIA_REVIEW_MAX_TOKENS == 2048
    assert OVERLAP_REVIEW_MAX_TOKENS == 256
    assert generator_request(RECORD).max_tokens == 1024
    assert criteria_review_request(CANDIDATE, RECORD).max_tokens == 2048
    assert overlap_review_request("A?", "B.", ()).max_tokens == 256


def test_the_generator_replies_under_a_schema_of_exactly_its_three_strings() -> None:
    schema = generator_request(RECORD).json_schema

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["question", "reference_answer", "support"]
    assert set(schema["properties"]) == {"question", "reference_answer", "support"}  # type: ignore[call-overload]


@pytest.mark.parametrize(
    "request_",
    [
        criteria_review_request(CANDIDATE, RECORD),
        overlap_review_request("A?", "B.", ()),
    ],
    ids=["criteria", "overlap"],
)
def test_a_reviewer_replies_under_a_schema_of_a_verdict_and_a_reason(request_) -> None:  # type: ignore[no-untyped-def]
    schema = request_.json_schema
    properties = schema["properties"]

    assert schema["additionalProperties"] is False
    assert schema["required"] == ["verdict"]
    assert properties["verdict"]["enum"] == ["accept", "drop"]
    assert properties["reason"]["enum"] == SIX_REASONS


def test_each_request_gets_a_schema_of_its_own_to_change() -> None:
    first = generator_request(RECORD).json_schema
    first["required"] = []

    assert generator_request(RECORD).json_schema["required"] == [
        "question",
        "reference_answer",
        "support",
    ]


# --- Parsing a candidate ----------------------------------------------------------------


def _candidate_reply(**changes: object) -> str:
    fields: dict[str, object] = {
        "question": "Which zqquestion applies?",
        "reference_answer": "The zqanswer value applies.",
        "support": "the zqanswer value applies",
    }
    fields.update(changes)
    return json.dumps(fields)


def test_a_reply_of_exactly_the_three_strings_is_a_candidate() -> None:
    parsed = parse_candidate(_candidate_reply())

    assert parsed == Candidate(
        "Which zqquestion applies?", "The zqanswer value applies.", "the zqanswer value applies"
    )


def test_a_candidates_text_is_kept_as_the_model_wrote_it() -> None:
    parsed = parse_candidate(_candidate_reply(question="  Quelle valeur — «zq» ?\n"))

    assert isinstance(parsed, Candidate)
    assert parsed.question == "  Quelle valeur — «zq» ?\n"


def test_surrounding_whitespace_around_the_object_is_not_a_malformation() -> None:
    assert isinstance(parse_candidate("\n  " + _candidate_reply() + "\n"), Candidate)


def _without(key: str) -> str:
    fields = json.loads(_candidate_reply())
    del fields[key]
    return json.dumps(fields)


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "   ",
        "not json at all",
        "```json\n" + _candidate_reply() + "\n```",
        "Here is the question: " + _candidate_reply(),
        "[]",
        "null",
        '"a string"',
        "42",
        json.dumps([json.loads(_candidate_reply())]),
        _without("question"),
        _without("reference_answer"),
        _without("support"),
        _candidate_reply(extra="x"),
        _candidate_reply(question=1),
        _candidate_reply(reference_answer=None),
        _candidate_reply(support=["a quote"]),
        _candidate_reply(question=""),
        _candidate_reply(reference_answer=""),
        _candidate_reply(support=""),
        _candidate_reply(question="   \n"),
        "{" * 100_000,
        "[" * 100_000,
        '{"question": ' + "1" * 5_000 + "}",
    ],
    ids=[
        "empty",
        "blank",
        "not-json",
        "fenced",
        "preamble",
        "array",
        "null",
        "string",
        "number",
        "array-of-the-object",
        "missing-question",
        "missing-answer",
        "missing-support",
        "extra-key",
        "number-question",
        "null-answer",
        "list-support",
        "empty-question",
        "empty-answer",
        "empty-support",
        "blank-question",
        "unclosed-object-nesting",
        "unclosed-array-nesting",
        "number-too-long",
    ],
)
def test_a_candidate_reply_outside_the_format_is_unparseable(reply: str) -> None:
    assert parse_candidate(reply) == Unparseable()


#: Valid JSON that is still outside the closed format: a key said twice (which parser reads
#: as its last value), a field with no word once normalised (zero-width characters, marks of
#: punctuation) and a field holding a lone surrogate, which no UTF-8 text can carry on.
_REPEATED_KEY_CANDIDATES = [
    '{"question": "", "question": "Which zqquestion applies?", '
    '"reference_answer": "The zqanswer value applies.", "support": "the zqanswer value applies"}',
    '{"question": "Which zqquestion applies?", "reference_answer": "The zqanswer value applies.", '
    '"support": "the zqanswer value applies", "support": "the zqanswer value applies"}',
]
_NO_WORD_TEXTS = ["\u200b", "?", "\u200b ? \u200b", "...", "\u0301", " \u00b4 "]


@pytest.mark.parametrize("reply", _REPEATED_KEY_CANDIDATES, ids=["empty-first", "same-value"])
def test_a_candidate_reply_that_repeats_a_key_is_unparseable(reply: str) -> None:
    assert parse_candidate(reply) == Unparseable()


@pytest.mark.parametrize("name", ["question", "reference_answer", "support"])
@pytest.mark.parametrize("text", _NO_WORD_TEXTS)
def test_a_candidate_reply_with_a_field_that_has_no_word_is_unparseable(
    name: str, text: str
) -> None:
    assert parse_candidate(_candidate_reply(**{name: text})) == Unparseable()


@pytest.mark.parametrize("name", ["question", "reference_answer", "support"])
def test_a_candidate_reply_with_a_lone_surrogate_in_a_field_is_unparseable(name: str) -> None:
    assert parse_candidate(_candidate_reply(**{name: "Which zq\ud800 applies?"})) == Unparseable()


@pytest.mark.parametrize("name", ["question", "reference_answer", "support"])
@pytest.mark.parametrize("text", ["\u200b", "?!", "\u0301"])
def test_a_candidate_cannot_be_built_with_a_field_that_has_no_word(name: str, text: str) -> None:
    fields = {"question": "q one", "reference_answer": "a one", "support": "s one", name: text}

    with pytest.raises(ValueError, match=name):
        Candidate(**fields)


def test_a_candidate_cannot_be_built_with_a_lone_surrogate_and_the_error_quotes_none_of_it() -> (
    None
):
    with pytest.raises(ValueError) as raised:
        Candidate("Which zq\ud800 applies?", "an answer", "a quote")

    assert "zq" not in str(raised.value)


@pytest.mark.parametrize("text", ["Is 2 > 1?", "\u6e2f\u53e3", "k\u0301a", "\u0915\u0947", "x"])
def test_a_field_with_one_word_of_any_script_is_still_a_candidate(text: str) -> None:
    parsed = parse_candidate(_candidate_reply(question=text))

    assert parsed == Candidate(text, "The zqanswer value applies.", "the zqanswer value applies")


def test_an_unparseable_value_holds_nothing_of_the_reply() -> None:
    secret = "zqsecretquestionwording"
    result = parse_candidate(_candidate_reply(question=secret, extra=secret))

    assert isinstance(result, Unparseable)
    assert secret not in repr(result)
    assert vars(result) == {}


def test_a_candidate_cannot_be_built_with_an_empty_field() -> None:
    with pytest.raises(ValueError):
        Candidate("", "an answer", "a quote")


# --- Parsing a verdict -------------------------------------------------------------------


def test_the_accept_reply_is_an_accepted_verdict() -> None:
    assert parse_verdict('{"verdict": "accept"}') == Accepted()


@pytest.mark.parametrize("reason", SIX_REASONS)
def test_a_drop_reply_with_one_of_the_six_reasons_is_dropped_for_it(reason: str) -> None:
    parsed = parse_verdict(json.dumps({"verdict": "drop", "reason": reason}))

    assert parsed == Dropped(DropReason(reason))


@pytest.mark.parametrize(
    "reply",
    [
        '{"verdict": "drop", "verdict": "accept"}',
        '{"verdict": "accept", "verdict": "drop"}',
        '{"verdict": "accept", "verdict": "accept"}',
        '{"verdict": "drop", "reason": "trivial", "reason": "overlap"}',
        '{"verdict": "drop", "reason": "trivial", "verdict": "accept"}',
    ],
)
def test_a_reviewer_reply_that_repeats_a_key_is_unparseable(reply: str) -> None:
    assert parse_verdict(reply) == Unparseable()


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "not json",
        "[]",
        "null",
        '"accept"',
        '{"verdict": "maybe"}',
        '{"verdict": "Accept"}',
        '{"verdict": "accept "}',
        '{"verdict": ""}',
        '{"verdict": 1}',
        '{"verdict": null}',
        '{"verdict": ["accept"]}',
        "{}",
        '{"reason": "trivial"}',
        '{"verdict": "accept", "reason": "trivial"}',
        '{"verdict": "accept", "reason": null}',
        '{"verdict": "accept", "extra": 1}',
        '{"verdict": "drop"}',
        '{"verdict": "drop", "reason": "boring"}',
        '{"verdict": "drop", "reason": "Trivial"}',
        '{"verdict": "drop", "reason": ""}',
        '{"verdict": "drop", "reason": 3}',
        '{"verdict": "drop", "reason": null}',
        '{"verdict": "drop", "reason": ["trivial"]}',
        '{"verdict": "drop", "reason": "trivial", "extra": 1}',
        '{"verdict": "drop", "reason": "unparseable"}',
        '{"verdict": "drop", "reason": "equal-text"}',
        '{"verdict": "drop", "reason": "person"}',
        '```json\n{"verdict": "accept"}\n```',
        'accept {"verdict": "accept"}',
        "{" * 100_000,
        '{"verdict": ' + "1" * 5_000 + "}",
    ],
)
def test_a_reviewer_reply_outside_the_closed_set_is_unparseable(reply: str) -> None:
    assert parse_verdict(reply) == Unparseable()


def test_a_dropped_verdict_cannot_carry_a_reason_the_act_gives_itself() -> None:
    for own in (DropReason.UNPARSEABLE, DropReason.EQUAL_TEXT, DropReason.PERSON):
        with pytest.raises(ValueError):
            Dropped(own)


# --- The module's reach ----------------------------------------------------------------


def test_the_module_imports_no_model_library_and_no_vault_code() -> None:
    tree = ast.parse(Path(prompts.__file__).read_text())
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [None])
        if (node.module if isinstance(node, ast.ImportFrom) else alias.name)
    }

    allowed_roots = {"dataclasses", "enum", "typing", "collections", "__future__"}
    allowed_knotica = {
        "knotica.evals.llm",
        "knotica.core.records.qa",
        "knotica.evals.canary.seal",
        "knotica.evals.golden.manifest",
    }
    for module in imported:
        assert module.split(".")[0] in allowed_roots or module in allowed_knotica, module
