"""The canary's names, closed sets and question line (``knotica.evals.canary.seal``).

A canary question is one line of ``canary.jsonl`` whose id is the hash of its own
text, so a line edited by hand after the freeze no longer says what it did. A question
cannot be built with an id that disagrees or a field left empty, by the parser or by
hand, and a refusal quotes none of the line.
"""

import hashlib
import json
import subprocess
import sys

import pytest

from knotica.core.records import qa
from knotica.core.vault_layout import CANARY_DIR
from knotica.evals.canary import seal
from knotica.evals.canary.seal import (
    CanaryLineError,
    CanaryQuestion,
    CitationKey,
    DropReason,
    Flag,
    StoppedBy,
    UnloadableReason,
    canary_body,
    canary_id,
    parse_canary_line,
    render_canary_line,
)

QUESTION = "Which retrieval step did the authors drop?"
ANSWER = "They dropped the reranking step."
KEY = CitationKey("smith2024-s03")
SUPPORT = "we removed the reranking step entirely"


def a_question(
    question: str = QUESTION, answer: str = ANSWER, key: str = KEY, support: str = SUPPORT
) -> CanaryQuestion:
    return parse_canary_line(
        json.dumps(
            {
                "id": canary_id(question, answer),
                "question": question,
                "reference_answer": answer,
                "citation_key": key,
                "support": support,
            }
        ),
        1,
    )


def test_the_id_is_canary_and_the_first_16_hex_digits_of_sha256_of_question_nul_answer() -> None:
    digest = hashlib.sha256(f"{QUESTION}\0{ANSWER}".encode()).hexdigest()

    assert canary_id(QUESTION, ANSWER) == f"canary-{digest[:16]}"


def test_the_id_changes_with_the_answer_as_well_as_the_question() -> None:
    assert canary_id(QUESTION, ANSWER) != canary_id(QUESTION, "another answer")


def test_a_line_whose_id_matches_its_text_is_a_question() -> None:
    question = a_question()

    assert (question.question, question.reference_answer) == (QUESTION, ANSWER)
    assert (question.citation_key, question.support) == (KEY, SUPPORT)
    assert question.id == canary_id(QUESTION, ANSWER)


def test_a_line_whose_id_disagrees_is_refused_with_its_number_and_none_of_its_text() -> None:
    line = json.dumps(
        {
            "id": "canary-0000000000000000",
            "question": QUESTION,
            "reference_answer": ANSWER,
            "citation_key": KEY,
            "support": SUPPORT,
        }
    )

    with pytest.raises(CanaryLineError) as refused:
        parse_canary_line(line, 7)

    assert refused.value.line_number == 7
    assert refused.value.reason is UnloadableReason.SEAL
    assert "7" in str(refused.value)
    for text in (QUESTION, ANSWER, SUPPORT, str(KEY), "canary-0000000000000000"):
        assert text not in str(refused.value)


@pytest.mark.parametrize(
    "line",
    [
        "not json at all",
        "[]",
        json.dumps({"id": "canary-0123456789abcdef"}),
        json.dumps(
            {
                "id": canary_id(QUESTION, ANSWER),
                "question": QUESTION,
                "reference_answer": 12,
                "citation_key": KEY,
                "support": SUPPORT,
            }
        ),
        json.dumps(
            {
                "id": canary_id("", ANSWER),
                "question": "",
                "reference_answer": ANSWER,
                "citation_key": KEY,
                "support": SUPPORT,
            }
        ),
    ],
    ids=["not-json", "not-an-object", "missing-fields", "non-string", "empty-text"],
)
def test_a_line_that_is_not_a_question_is_refused_as_a_broken_seal(line: str) -> None:
    with pytest.raises(CanaryLineError) as refused:
        parse_canary_line(line, 3)

    assert refused.value.reason is UnloadableReason.SEAL
    assert refused.value.line_number == 3


def test_a_line_that_repeats_a_key_is_refused_as_a_broken_seal_with_its_number() -> None:
    line = render_canary_line(a_question())
    repeated = line[:-1] + ', "support": "' + SUPPORT + '"}'

    with pytest.raises(CanaryLineError) as refused:
        parse_canary_line(repeated, 6)

    assert refused.value.reason is UnloadableReason.SEAL
    assert refused.value.line_number == 6
    assert parse_canary_line(line, 6) == a_question()


HOSTILE_LINES = [
    '{"id": ' + "9" * 5000 + "}",
    "[" * 200_000,
]


@pytest.mark.parametrize("line", HOSTILE_LINES, ids=["number-too-long", "nested-too-deep"])
def test_a_line_the_json_parser_cannot_finish_is_refused_as_a_broken_seal_with_its_number(
    line: str,
) -> None:
    with pytest.raises(CanaryLineError) as refused:
        parse_canary_line(line, 4)

    assert refused.value.reason is UnloadableReason.SEAL
    assert refused.value.line_number == 4


def _by_hand(**overrides: str) -> CanaryQuestion:
    fields = {
        "id": canary_id(QUESTION, ANSWER),
        "question": QUESTION,
        "reference_answer": ANSWER,
        "citation_key": KEY,
        "support": SUPPORT,
    } | overrides
    return CanaryQuestion(
        id=seal.CandidateId(fields["id"]),
        question=fields["question"],
        reference_answer=fields["reference_answer"],
        citation_key=CitationKey(fields["citation_key"]),
        support=fields["support"],
    )


def test_a_question_built_by_hand_with_its_own_id_is_the_question_the_parser_gives() -> None:
    assert _by_hand() == a_question()


def test_a_question_cannot_be_built_with_an_id_that_is_not_its_texts_own() -> None:
    with pytest.raises(ValueError, match="id"):
        _by_hand(id="canary-0000000000000000")


def test_a_question_cannot_be_built_with_an_id_made_from_other_text() -> None:
    with pytest.raises(ValueError, match="id"):
        _by_hand(id=canary_id(QUESTION, "another answer"))


@pytest.mark.parametrize("name", ["question", "reference_answer", "citation_key", "support"])
def test_a_question_cannot_be_built_with_an_empty_field(name: str) -> None:
    with pytest.raises(ValueError, match=name):
        _by_hand(**{name: ""})


def test_a_question_with_an_empty_id_cannot_be_built() -> None:
    with pytest.raises(ValueError, match="id"):
        _by_hand(id="")


def test_a_refusal_to_build_a_question_quotes_none_of_its_text() -> None:
    with pytest.raises(ValueError) as refused:
        _by_hand(id="canary-0000000000000000")

    for text in (QUESTION, ANSWER, SUPPORT, str(KEY)):
        assert text not in str(refused.value)


def test_an_unknown_field_on_a_line_is_dropped() -> None:
    line = render_canary_line(a_question())
    extended = json.loads(line) | {"later": "field"}

    assert parse_canary_line(json.dumps(extended), 1) == a_question()


def test_rendering_then_parsing_gives_back_the_question() -> None:
    question = a_question("Quelle étape a été retirée ?", "L’étape de « reranking ».")

    assert parse_canary_line(render_canary_line(question), 1) == question


def test_a_rendered_line_has_the_documented_fields_in_order_and_no_newline() -> None:
    line = render_canary_line(a_question())

    assert "\n" not in line
    assert list(json.loads(line)) == [
        "id",
        "question",
        "reference_answer",
        "citation_key",
        "support",
    ]


def test_text_is_stored_as_written_not_escaped_to_ascii() -> None:
    assert "é" in render_canary_line(a_question("Où est l’étape ?", "Là."))


def test_the_body_is_every_line_with_a_trailing_newline_in_the_order_given() -> None:
    first, second = a_question(), a_question("Another question here?", "Another answer.")

    assert canary_body((first, second)) == (
        render_canary_line(first) + "\n" + render_canary_line(second) + "\n"
    )


def test_the_body_of_no_questions_is_empty() -> None:
    assert canary_body(()) == ""


def test_the_names_of_the_canary_folder_and_its_files_hang_from_the_topic() -> None:
    folder = f"memory-core/.knotica/{CANARY_DIR}"

    assert seal.canary_folder("memory-core") == folder
    assert seal.canary_set_path("memory-core") == f"{folder}/canary.jsonl"
    assert seal.canary_manifest_path("memory-core") == f"{folder}/MANIFEST.json"
    assert seal.canary_state_path("memory-core") == f"{folder}/state.json"
    assert seal.staging_path("memory-core") == f"{folder}/canary.staging.jsonl"
    assert seal.sheet_path("memory-core") == f"{folder}/canary.review.md"


def test_the_closed_sets_hold_exactly_their_members_in_order() -> None:
    assert [reason.value for reason in UnloadableReason] == ["manifest", "seal", "equal-text"]
    assert [flag.value for flag in Flag] == [
        "quote-not-found",
        "refers-to-document",
        "answer-in-question",
        "copied-wording",
        "near-duplicate",
    ]
    assert [reason.value for reason in DropReason] == [
        "not-grounded",
        "not-standalone",
        "answer-in-question",
        "living-count",
        "trivial",
        "overlap",
        "unparseable",
        "equal-text",
        "person",
        "unreviewed",
    ]
    assert [stopped.value for stopped in StoppedBy] == [
        "target",
        "confirmed-amount",
        "records-exhausted",
        "failed",
        "interrupted",
    ]
    assert [verdict.value for verdict in seal.Verdict] == ["accept", "drop"]


def test_a_value_outside_a_closed_set_does_not_parse() -> None:
    with pytest.raises(ValueError):
        DropReason("boring")


def test_the_digest_type_is_the_one_the_records_package_defines() -> None:
    assert seal.Digest is qa.Digest


def test_importing_the_package_loads_no_module_of_the_evals_extra() -> None:
    probe = (
        "import sys, knotica.evals.canary; "
        "print(sorted(m for m in ('dspy', 'anthropic', 'litellm') if m in sys.modules))"
    )

    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]"


def test_importing_the_package_does_not_load_the_loader() -> None:
    probe = "import sys, knotica.evals.canary; print('knotica.evals.canary.load' in sys.modules)"

    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False"
