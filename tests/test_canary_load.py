"""The canary's loader (``knotica.evals.canary.load``): only the canary's own acts parse questions.

Every refusal carries the first reason of the unloadable order, the set and the count
where there is one, and never a question, an answer or a quote. Canaries are written
by hand in the documented layout with invented text.
"""

import json
from pathlib import Path

import pytest
from test_canary_in_force import (
    NO_OTHERS,
    QUESTIONS,
    TOPIC,
    a_question,
    canary_file,
    qa_line,
    write_canary,
)

from knotica.core.records.qa import question_digest
from knotica.evals.canary.load import (
    CanaryAbsentError,
    CanaryUnloadableError,
    FrozenCanary,
    citation_keys,
    load,
)
from knotica.evals.canary.seal import (
    CanaryQuestion,
    CitationKey,
    OtherSet,
    OtherSets,
    UnloadableReason,
    canary_body,
    render_canary_line,
)
from knotica.store import LocalFSStore


def loaded(root: Path, others: OtherSets = NO_OTHERS) -> FrozenCanary:
    return load(LocalFSStore(root), TOPIC, others)


def refusal(root: Path, others: OtherSets = NO_OTHERS) -> CanaryUnloadableError:
    with pytest.raises(CanaryUnloadableError) as refused:
        loaded(root, others)
    return refused.value


def assert_no_text(error: Exception, questions: tuple[CanaryQuestion, ...] = QUESTIONS) -> None:
    shown = f"{error!s} {error!r}"
    for question in questions:
        for text in (question.question, question.reference_answer, question.support):
            assert text not in shown


def test_a_frozen_canary_loads_with_its_questions_in_file_order(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)

    canary = loaded(tmp_path)

    assert canary.questions == QUESTIONS
    assert canary.manifest.size == len(QUESTIONS)


def test_a_topic_with_no_canary_is_absent_not_empty(tmp_path: Path) -> None:
    with pytest.raises(CanaryAbsentError):
        loaded(tmp_path)


def test_a_canary_whose_manifest_cannot_be_read_is_refused_as_manifest(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS, split="held_out")

    assert refusal(tmp_path).reason is UnloadableReason.MANIFEST


def test_a_canary_whose_file_no_longer_matches_is_refused_as_seal(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").write_text("changed\n", encoding="utf-8")

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_a_line_whose_id_is_not_its_text_is_refused_as_seal_with_its_number_and_no_text(
    tmp_path: Path,
) -> None:
    tampered = json.loads(render_canary_line(QUESTIONS[1])) | {"id": "canary-0000000000000000"}
    lines = [
        render_canary_line(QUESTIONS[0]),
        json.dumps(tampered),
        render_canary_line(QUESTIONS[2]),
    ]
    write_canary(tmp_path, QUESTIONS, body="\n".join(lines) + "\n")

    error = refusal(tmp_path)

    assert error.reason is UnloadableReason.SEAL
    assert "line 2" in str(error)
    assert_no_text(error)


@pytest.mark.parametrize(
    "hostile",
    ['{"id": ' + "9" * 5000 + "}", "[" * 200_000],
    ids=["number-too-long", "nested-too-deep"],
)
def test_a_line_the_json_parser_cannot_finish_is_refused_as_seal_with_its_number(
    tmp_path: Path, hostile: str
) -> None:
    body = render_canary_line(QUESTIONS[0]) + "\n" + hostile + "\n"
    write_canary(tmp_path, QUESTIONS[:2], body=body)

    error = refusal(tmp_path)

    assert error.reason is UnloadableReason.SEAL
    assert "line 2" in str(error)
    assert_no_text(error)


class ReadsAnotherFileTheSecondTime(LocalFSStore):
    """A store that answers a second read of the set with a different file."""

    def __init__(self, root: Path, *, second: str) -> None:
        super().__init__(root)
        self._second = second
        self.set_reads = 0

    def read_text(self, path: str) -> str:
        if not path.endswith("canary.jsonl"):
            return super().read_text(path)
        self.set_reads += 1
        return super().read_text(path) if self.set_reads == 1 else self._second


def test_the_set_is_read_once_and_the_questions_are_those_of_the_text_that_was_hashed(
    tmp_path: Path,
) -> None:
    body = write_canary(tmp_path, QUESTIONS)
    edited = json.loads(render_canary_line(QUESTIONS[0])) | {"support": "an edit nobody sealed"}
    second = json.dumps(edited) + "\n" + "".join(body.splitlines(keepends=True)[1:])
    store = ReadsAnotherFileTheSecondTime(tmp_path, second=second)

    canary = load(store, TOPIC, NO_OTHERS)

    assert (store.set_reads, canary.questions) == (1, QUESTIONS)


def test_a_blank_line_in_the_set_is_refused_as_seal(tmp_path: Path) -> None:
    body = canary_body(QUESTIONS[:2]) + "\n" + canary_body(QUESTIONS[2:])
    write_canary(tmp_path, QUESTIONS, body=body)

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_a_set_with_a_different_count_than_its_manifest_declares_is_refused_as_seal(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS, size=len(QUESTIONS) + 1)

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_two_questions_asked_of_one_record_are_refused_as_seal(tmp_path: Path) -> None:
    shared = (a_question(1, key="smith2024-s01"), a_question(2, key="smith2024-s01"))
    write_canary(tmp_path, shared)

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_digests_edited_by_hand_with_the_file_hash_kept_are_refused_as_seal(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS, question_digests=["a" * 64, "b" * 64, "c" * 64])

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_digests_that_are_right_but_not_sorted_are_refused_as_seal(tmp_path: Path) -> None:
    digests = sorted((question_digest(q.question) for q in QUESTIONS), reverse=True)
    write_canary(tmp_path, QUESTIONS, question_digests=digests)

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_a_digest_equal_to_goldens_is_refused_as_equal_text_with_the_set_and_the_count(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    held = frozenset({question_digest(QUESTIONS[0].question)})

    error = refusal(tmp_path, OtherSets(golden=held, trainset=frozenset()))

    assert error.reason is UnloadableReason.EQUAL_TEXT
    assert (error.unloadable.other_set, error.unloadable.count) == (OtherSet.GOLDEN, 1)
    assert_no_text(error)


def test_two_questions_that_are_the_same_text_are_refused_as_equal_text_naming_the_canary(
    tmp_path: Path,
) -> None:
    twin = (a_question(1), a_question(1, key="smith2024-s09"))
    write_canary(tmp_path, twin)

    error = refusal(tmp_path)

    assert error.reason is UnloadableReason.EQUAL_TEXT
    assert error.unloadable.other_set is OtherSet.ITSELF


def test_a_seal_that_fails_at_the_loader_outranks_an_equal_text_the_manifest_shows(
    tmp_path: Path,
) -> None:
    digest = question_digest(QUESTIONS[0].question)
    write_canary(tmp_path, QUESTIONS, question_digests=sorted([digest, digest, "f" * 64]))

    assert refusal(tmp_path).reason is UnloadableReason.SEAL


def test_the_citation_keys_are_those_of_the_questions(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)

    assert citation_keys(LocalFSStore(tmp_path), TOPIC) == frozenset(
        CitationKey(q.citation_key) for q in QUESTIONS
    )


def test_a_topic_with_no_canary_leaves_no_citation_key_out(tmp_path: Path) -> None:
    assert citation_keys(LocalFSStore(tmp_path), TOPIC) == frozenset()


def test_the_citation_keys_of_an_unloadable_canary_are_refused_with_the_reason(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").write_text("changed\n", encoding="utf-8")

    with pytest.raises(CanaryUnloadableError) as refused:
        citation_keys(LocalFSStore(tmp_path), TOPIC)

    assert refused.value.reason is UnloadableReason.SEAL


def test_the_citation_keys_are_taken_against_the_other_sets_the_topic_holds(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    datasets = tmp_path / TOPIC / ".knotica" / "datasets"
    datasets.mkdir(parents=True)
    (datasets / "qa.jsonl").write_text(qa_line(QUESTIONS[0].question), encoding="utf-8")

    with pytest.raises(CanaryUnloadableError) as refused:
        citation_keys(LocalFSStore(tmp_path), TOPIC)

    assert refused.value.reason is UnloadableReason.EQUAL_TEXT
