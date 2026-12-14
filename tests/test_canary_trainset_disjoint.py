"""The trainset's two writers keep a canary question out, from the canary's digests alone.

``curate_example`` (the tool, and ``notes.promote`` through it) refuses a question whose
normalised digest is among the canary's ``question_digests``; the trainset bootstrap, whoever
calls it, skips such a question and counts it. Neither reads a question of the canary: a
test here makes ``canary.jsonl`` unreadable and still sees the refusal. With no canary, or a
canary that holds none of the questions, both writers do what they did before. Every
question, answer and page in a test is invented.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from support.bound import bootstrap_trainset, curate_example
from support.vault import git_commit_count, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import parse_qa_jsonl
from knotica.core.records.qa import question_digest
from knotica.core.scrub import scrub
from knotica.evals.canary.seal import (
    CanaryQuestion,
    Frozen,
    canary_body,
    canary_folder,
    canary_id,
    canary_in_force,
    other_sets_held,
    parse_canary_line,
)
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
SNAPSHOT = "test-worker-snapshot"
TRAINSET = qa_dataset_path(TOPIC)

CANARY_QUESTION = "Which design choice did the authors of the study defend on cost grounds?"
OTHER_CANARY_QUESTION = "What did the second experiment measure about the pipeline's latency?"
# The same question as the canary's, up to case, punctuation and spacing.
ECHO = "which  DESIGN choice did the authors of the study defend on cost grounds"
NEW_QUESTION = "Where does the retrieval step of the sketch store its zqfresh index?"
NEAR_DUPLICATE = f"{CANARY_QUESTION[:-1]} and why?"
# A question the vault writer's secret scrub rewrites: the canary holds it as stored.
SECRET_QUESTION = "What does password: Vm4Kd9Xt2Qh7Lw5Bn8Rz mean for the zqfresh index?"
STORED_SECRET_QUESTION = scrub(SECRET_QUESTION)[0]


def a_canary_question(text: str, number: int) -> CanaryQuestion:
    answer = f"The answer to question {number} is stated in the record."
    return parse_canary_line(
        json.dumps(
            {
                "id": canary_id(text, answer),
                "question": text,
                "reference_answer": answer,
                "citation_key": f"smith2024-s{number:02d}",
                "support": f"the record states answer {number}",
            }
        ),
        number,
    )


def freeze_canary(vault: Path, *questions: str) -> None:
    """Commit a canary holding ``questions``, written by hand in the documented layout."""
    held = tuple(a_canary_question(text, number) for number, text in enumerate(questions, 1))
    body = canary_body(held)
    folder = vault / canary_folder(TOPIC)
    folder.mkdir(parents=True)
    (folder / "canary.jsonl").write_text(body, encoding="utf-8")
    manifest = {
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "version": "2026-12-14",
        "source": "canary-generation",
        "split": "canary",
        "size": len(held),
        "question_digests": sorted(question_digest(q.question) for q in held),
        "generated": {"counts": {"accepted": len(held)}},
    }
    (folder / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    run_git(vault, "add", "-A", canary_folder(TOPIC))
    run_git(vault, "commit", "-q", "-m", "freeze a canary by hand")


@pytest.fixture(params=["no-canary", "a-canary-holding-none-of-these-questions"])
def vault(request: pytest.FixtureRequest, template_vault: Path) -> Path:
    """The vault of the unchanged behaviour: no canary, or one that holds none of the questions."""
    if request.param != "no-canary":
        freeze_canary(template_vault, OTHER_CANARY_QUESTION)
    return template_vault


@pytest.fixture
def canary_vault(template_vault: Path) -> Path:
    freeze_canary(template_vault, CANARY_QUESTION, OTHER_CANARY_QUESTION)
    return template_vault


@pytest.fixture
def scrubbed_canary_vault(template_vault: Path) -> Path:
    """A canary that holds, as the vault stores it, a question the scrub rewrites."""
    assert STORED_SECRET_QUESTION != SECRET_QUESTION
    freeze_canary(template_vault, STORED_SECRET_QUESTION, OTHER_CANARY_QUESTION)
    return template_vault


def canary_is_still_frozen(vault: Path) -> bool:
    store = LocalFSStore(vault)
    return isinstance(canary_in_force(store, TOPIC, other_sets_held(store, TOPIC)), Frozen)


def curate(vault: Path, query: str, **fields: Any) -> dict[str, Any]:
    fields.setdefault("answer", "An answer stated in the pages of the topic.")
    fields.setdefault("verdict", "good")
    fields.setdefault("pages_used", ())
    return curate_example(LocalFSStore(vault), vault, TOPIC, query=query, **fields)


def trainset_text(vault: Path) -> str:
    return (vault / TRAINSET).read_text(encoding="utf-8")


def pairs(*questions: str) -> FakeLLMClient:
    payload = [{"question": q, "answer": f"Answer {i}."} for i, q in enumerate(questions, 1)]
    completion = Completion(
        text=json.dumps(payload), usage=TokenUsage(input_tokens=10, output_tokens=50)
    )
    return FakeLLMClient(completion)


def bootstrap(vault: Path, client: FakeLLMClient, **kwargs: Any) -> dict[str, object]:
    kwargs.setdefault("target_n", 2)
    kwargs.setdefault("per_page", 5)
    return bootstrap_trainset(LocalFSStore(vault), vault, TOPIC, client, SNAPSHOT, **kwargs)


def refusal_of(result: dict[str, Any]) -> dict[str, Any]:
    assert "error" in result, result
    return result["error"]


def makes_canary_unreadable(vault: Path, how: str) -> None:
    body = vault / canary_folder(TOPIC) / "canary.jsonl"
    if how == "missing":
        body.unlink()
    else:
        body.write_bytes(b"\xff\xfe not text \xff")


# --- What each writer does with no canary, or one that holds none of its questions ----


def test_curate_example_appends_an_example_the_canary_does_not_hold(vault: Path) -> None:
    before = git_commit_count(vault)

    result = curate(vault, NEW_QUESTION)

    assert result == {"path": TRAINSET, "example_count": 1, "appended": True}
    assert [r.query for r in parse_qa_jsonl(trainset_text(vault))] == [NEW_QUESTION]
    assert git_commit_count(vault) == before + 1


def test_curate_example_answers_an_identical_example_with_appended_false_and_no_commit(
    vault: Path,
) -> None:
    curate(vault, NEW_QUESTION)
    before, text = git_commit_count(vault), trainset_text(vault)

    result = curate(vault, NEW_QUESTION)

    assert result == {"path": TRAINSET, "example_count": 1, "appended": False}
    assert (git_commit_count(vault), trainset_text(vault)) == (before, text)


def test_curate_example_runs_its_extra_writes_when_it_appends(vault: Path) -> None:
    seen: list[str] = []

    def extra(record_id: str) -> dict[str, str]:
        seen.append(record_id)
        return {f"{TOPIC}/.knotica/datasets/marker.txt": record_id}

    result = curate(vault, NEW_QUESTION, extra_writes=extra)

    assert result["appended"] is True
    assert len(seen) == 1
    assert (vault / TOPIC / ".knotica" / "datasets" / "marker.txt").read_text() == seen[0]


def test_the_bootstrap_appends_and_reports_what_it_reported(vault: Path) -> None:
    before = git_commit_count(vault)

    result = bootstrap(vault, pairs(NEW_QUESTION, "What does the zqsecond layer add?"))

    assert result["appended"] == 2
    assert (result["topic"], result["path"], result["source"], result["snapshot"]) == (
        TOPIC,
        TRAINSET,
        "seed_train",
        SNAPSHOT,
    )
    assert isinstance(result["pages_read"], int) and result["pages_read"] >= 1
    assert [r.query for r in parse_qa_jsonl(trainset_text(vault))] == [
        NEW_QUESTION,
        "What does the zqsecond layer add?",
    ]
    assert git_commit_count(vault) == before + 1


def test_the_bootstrap_of_a_topic_with_no_canary_returns_what_it_returned_before_the_canary(
    template_vault: Path,
) -> None:
    result = bootstrap(template_vault, pairs(NEW_QUESTION))

    assert result == {
        "topic": TOPIC,
        "appended": 1,
        "pages_read": result["pages_read"],
        "path": TRAINSET,
        "source": "seed_train",
        "snapshot": SNAPSHOT,
    }


def test_the_bootstrap_of_a_topic_with_a_canary_counts_what_it_skipped_even_when_none(
    template_vault: Path,
) -> None:
    freeze_canary(template_vault, OTHER_CANARY_QUESTION)

    result = bootstrap(template_vault, pairs(NEW_QUESTION))

    assert result["skipped_canary"] == 0


def test_the_bootstrap_with_every_candidate_held_already_still_raises_as_it_did(
    vault: Path,
) -> None:
    bootstrap(vault, pairs(NEW_QUESTION))

    with pytest.raises(KnoticaError, match="no new records") as raised:
        bootstrap(vault, pairs(NEW_QUESTION))

    assert raised.value.code is ErrorCode.NOT_CONFIGURED
    assert "canary" not in str(raised.value)


# --- A question equal to a canary question never joins the training set ---------------


def test_curate_example_refuses_a_question_equal_to_a_canary_question(canary_vault: Path) -> None:
    before, text = git_commit_count(canary_vault), trainset_text(canary_vault)

    result = curate(canary_vault, ECHO)

    error = refusal_of(result)
    assert error["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert "cannot join the training set" in error["message"]
    assert "canary" in error["message"]
    assert (git_commit_count(canary_vault), trainset_text(canary_vault)) == (before, text)


def test_a_refusal_quotes_no_question_of_either_side(canary_vault: Path) -> None:
    rendered = json.dumps(curate(canary_vault, ECHO), ensure_ascii=False).casefold()

    for text in (ECHO, CANARY_QUESTION, OTHER_CANARY_QUESTION):
        assert text.casefold() not in rendered
    for word in ("zqnever", "defend", "cost grounds", "authors"):
        assert word not in rendered


@pytest.mark.parametrize("how", ["missing", "not-text"])
def test_curate_example_still_refuses_when_the_canary_questions_cannot_be_read(
    canary_vault: Path, how: str
) -> None:
    makes_canary_unreadable(canary_vault, how)

    result = curate(canary_vault, ECHO)

    assert refusal_of(result)["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert trainset_text(canary_vault).strip() == ""


def test_curate_example_does_not_run_its_extra_writes_when_it_refuses(canary_vault: Path) -> None:
    seen: list[str] = []

    result = curate(canary_vault, ECHO, extra_writes=lambda record_id: seen.append(record_id) or {})

    assert "error" in result
    assert seen == []


def test_curate_example_checks_after_the_duplicate_test(template_vault: Path) -> None:
    curate(template_vault, CANARY_QUESTION)
    freeze_canary(template_vault, CANARY_QUESTION)
    before = git_commit_count(template_vault)

    result = curate(template_vault, CANARY_QUESTION)

    assert result == {"path": TRAINSET, "example_count": 1, "appended": False}
    assert git_commit_count(template_vault) == before


def test_curate_example_never_refuses_a_near_duplicate(canary_vault: Path) -> None:
    result = curate(canary_vault, NEAR_DUPLICATE)

    assert result["appended"] is True
    assert [r.query for r in parse_qa_jsonl(trainset_text(canary_vault))] == [NEAR_DUPLICATE]


def test_the_bootstrap_skips_a_question_equal_to_a_canary_question_and_counts_it(
    canary_vault: Path,
) -> None:
    result = bootstrap(canary_vault, pairs(ECHO, NEW_QUESTION), target_n=1)

    assert result["appended"] == 1
    assert result["skipped_canary"] == 1
    assert [r.query for r in parse_qa_jsonl(trainset_text(canary_vault))] == [NEW_QUESTION]
    assert ECHO.casefold() not in json.dumps(result).casefold()


def test_the_bootstrap_skips_whoever_calls_it_with_the_pages_the_loop_grows_from(
    canary_vault: Path,
) -> None:
    store = LocalFSStore(canary_vault)
    from knotica.evals.golden import entity_pages

    page = entity_pages(store, TOPIC)[0].path

    result = bootstrap(canary_vault, pairs(ECHO, NEW_QUESTION), pages=[page], target_n=1)

    assert (result["appended"], result["skipped_canary"]) == (1, 1)


@pytest.mark.parametrize("how", ["missing", "not-text"])
def test_the_bootstrap_still_skips_when_the_canary_questions_cannot_be_read(
    canary_vault: Path, how: str
) -> None:
    makes_canary_unreadable(canary_vault, how)

    result = bootstrap(canary_vault, pairs(ECHO, NEW_QUESTION), target_n=1)

    assert (result["appended"], result["skipped_canary"]) == (1, 1)
    assert [r.query for r in parse_qa_jsonl(trainset_text(canary_vault))] == [NEW_QUESTION]


def test_a_bootstrap_whose_every_candidate_is_a_canary_question_fails_naming_the_count_only(
    canary_vault: Path,
) -> None:
    before = git_commit_count(canary_vault)

    with pytest.raises(KnoticaError, match="no new records") as raised:
        bootstrap(canary_vault, pairs(ECHO, CANARY_QUESTION.upper()))

    assert "2" in str(raised.value)
    assert "canary" in str(raised.value)
    for text in (ECHO, CANARY_QUESTION):
        assert text.casefold() not in str(raised.value).casefold()
    assert git_commit_count(canary_vault) == before


def test_the_bootstrap_never_skips_a_near_duplicate(canary_vault: Path) -> None:
    result = bootstrap(canary_vault, pairs(NEAR_DUPLICATE), target_n=1)

    assert (result["appended"], result["skipped_canary"]) == (1, 0)


# --- A canary question the scrub rewrote is compared as the writer will store it -------


def test_curate_example_refuses_the_raw_form_of_a_canary_question_the_scrub_rewrites(
    scrubbed_canary_vault: Path,
) -> None:
    before, text = git_commit_count(scrubbed_canary_vault), trainset_text(scrubbed_canary_vault)

    result = curate(scrubbed_canary_vault, SECRET_QUESTION)

    assert refusal_of(result)["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert (git_commit_count(scrubbed_canary_vault), trainset_text(scrubbed_canary_vault)) == (
        before,
        text,
    )
    assert canary_is_still_frozen(scrubbed_canary_vault)


def test_a_refusal_of_a_scrubbed_question_quotes_neither_the_secret_nor_the_question(
    scrubbed_canary_vault: Path,
) -> None:
    rendered = json.dumps(curate(scrubbed_canary_vault, SECRET_QUESTION), ensure_ascii=False)

    for shown in ("Vm4Kd9Xt2Qh7Lw5Bn8Rz", "zqfresh", "REDACTED", "password"):
        assert shown not in rendered


def test_curate_example_appends_a_question_the_scrub_rewrites_when_the_canary_does_not_hold_it(
    template_vault: Path,
) -> None:
    freeze_canary(template_vault, OTHER_CANARY_QUESTION)

    result = curate(template_vault, SECRET_QUESTION)

    assert result["appended"] is True
    assert [r.query for r in parse_qa_jsonl(trainset_text(template_vault))] == [
        STORED_SECRET_QUESTION
    ]


def test_the_bootstrap_skips_the_raw_form_of_a_canary_question_the_scrub_rewrites(
    scrubbed_canary_vault: Path,
) -> None:
    result = bootstrap(scrubbed_canary_vault, pairs(SECRET_QUESTION, NEW_QUESTION), target_n=1)

    assert (result["appended"], result["skipped_canary"]) == (1, 1)
    assert [r.query for r in parse_qa_jsonl(trainset_text(scrubbed_canary_vault))] == [NEW_QUESTION]
    assert canary_is_still_frozen(scrubbed_canary_vault)
