"""The golden freeze keeps a canary question out, from the canary's digests alone.

``evals.golden.freeze.freeze`` refuses, before anything is written, an accepted candidate whose
normalised digest is among the digests of the topic's frozen canary, naming the set and a count and
quoting no question. With no canary, or one that holds none of the candidates, the freeze commits as
it did before, and its own check against the trainset stays exact text. Every question, answer and
page in a test is invented.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bound import freeze
from support.vault import git_commit_count, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import QARecord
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
from knotica.evals.golden import (
    GoldenSetContaminationError,
    GoldenSetFloorWarning,
    golden_dataset_path,
    golden_manifest_path,
    load,
)
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
GOLDEN = golden_dataset_path(TOPIC)
MANIFEST = golden_manifest_path(TOPIC)

CANARY_QUESTION = "Which design choice did the authors of the study defend on cost grounds?"
OTHER_CANARY_QUESTION = "What did the second experiment measure about the pipeline's latency?"
# The same question as the canary's, up to case, punctuation and spacing.
ECHO = "which  DESIGN choice did the authors of the study defend on cost grounds"
NEW_QUESTION = "Where does the retrieval step of the sketch store its zqfresh index?"
OTHER_NEW_QUESTION = "What does the zqsecond layer of the sketch add to the index?"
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


def candidate(question: str) -> dict[str, object]:
    return {
        "question": question,
        "reference_answer": "The study defended it on cost grounds.",
        "citations": ["smith2024"],
        "pages_used": ["agent-workflow-memory"],
    }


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


def freeze_in(vault: Path, *questions: str) -> Any:
    return freeze(LocalFSStore(vault), vault, TOPIC, [candidate(q) for q in questions])


def refusal_of(vault: Path, *questions: str) -> KnoticaError:
    """The refusal of freezing ``questions``, with nothing written and nothing committed."""
    before = git_commit_count(vault)
    with pytest.raises(KnoticaError) as refused:
        freeze_in(vault, *questions)
    assert not (vault / GOLDEN).exists()
    assert not (vault / MANIFEST).exists()
    assert git_commit_count(vault) == before
    return refused.value


def make_canary_unreadable(vault: Path, how: str) -> None:
    body = vault / canary_folder(TOPIC) / "canary.jsonl"
    if how == "missing":
        body.unlink()
    else:
        body.write_bytes(b"\xff\xfe not text \xff")


# --- What the freeze does with no canary, or one that holds none of its questions ----------


def test_the_freeze_commits_the_set_and_its_manifest_in_one_commit(vault: Path) -> None:
    before = git_commit_count(vault)

    with pytest.warns(GoldenSetFloorWarning):
        result = freeze_in(vault, NEW_QUESTION, OTHER_NEW_QUESTION)

    assert git_commit_count(vault) == before + 1
    assert result.changed is True and result.below_floor is True
    assert (result.dataset_path, result.manifest_path) == (GOLDEN, MANIFEST)
    assert [r.query for r in load(LocalFSStore(vault), TOPIC)] == [NEW_QUESTION, OTHER_NEW_QUESTION]
    manifest = json.loads((vault / MANIFEST).read_text(encoding="utf-8"))
    body = (vault / GOLDEN).read_text(encoding="utf-8")
    assert manifest["sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert (manifest["split"], manifest["source"], manifest["size"]) == ("held_out", "synthetic", 2)
    assert "golden-freeze" in run_git(vault, "log", "-1", "--format=%B")


def test_the_freeze_warns_below_the_floor_and_still_freezes(vault: Path) -> None:
    with pytest.warns(GoldenSetFloorWarning, match=TOPIC):
        result = freeze_in(vault, NEW_QUESTION)

    assert result.below_floor is True
    assert len(load(LocalFSStore(vault), TOPIC)) == 1


def test_a_set_that_overlaps_the_trainset_is_refused_as_before(vault: Path) -> None:
    trainset = vault / qa_dataset_path(TOPIC)
    trainset.write_text(
        QARecord(
            id="qa-0001",
            topic=TOPIC,
            created="2026-12-01T00:00:00+00:00",
            query=NEW_QUESTION,
            pages_used=(),
            answer="An answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="unknown",
        ).to_json_line()
        + "\n",
        encoding="utf-8",
    )
    before = git_commit_count(vault)

    with pytest.raises(GoldenSetContaminationError):
        freeze_in(vault, NEW_QUESTION)

    assert not (vault / GOLDEN).exists()
    assert git_commit_count(vault) == before


def test_the_trainset_check_stays_exact_text(vault: Path) -> None:
    trainset = vault / qa_dataset_path(TOPIC)
    trainset.write_text(
        QARecord(
            id="qa-0001",
            topic=TOPIC,
            created="2026-12-01T00:00:00+00:00",
            query=NEW_QUESTION.lower(),
            pages_used=(),
            answer="An answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="unknown",
        ).to_json_line()
        + "\n",
        encoding="utf-8",
    )

    with pytest.warns(GoldenSetFloorWarning):
        freeze_in(vault, NEW_QUESTION)

    assert [r.query for r in load(LocalFSStore(vault), TOPIC)] == [NEW_QUESTION]


# --- What it refuses once a canary is frozen --------------------------------------------------


@pytest.mark.parametrize("question", [CANARY_QUESTION, ECHO], ids=["the-same-text", "an-echo"])
def test_the_freeze_refuses_a_question_equal_to_a_canary_question(
    canary_vault: Path, question: str
) -> None:
    refused = refusal_of(canary_vault, NEW_QUESTION, question)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert "canary" in str(refused)
    assert "1" in str(refused)


def test_the_refusal_counts_the_distinct_questions_and_quotes_none(canary_vault: Path) -> None:
    refused = refusal_of(canary_vault, CANARY_QUESTION, ECHO, OTHER_CANARY_QUESTION, NEW_QUESTION)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert "2 " in str(refused)
    shown = (str(refused) + (refused.fix or "")).casefold()
    for question in (CANARY_QUESTION, OTHER_CANARY_QUESTION, ECHO, NEW_QUESTION):
        assert question.casefold() not in shown
    for word in ("zqfresh", "latency", "cost grounds"):
        assert word not in shown


@pytest.mark.parametrize("how", ["missing", "not-text"])
def test_the_freeze_still_refuses_when_the_canary_questions_cannot_be_read(
    canary_vault: Path, how: str
) -> None:
    make_canary_unreadable(canary_vault, how)

    refused = refusal_of(canary_vault, CANARY_QUESTION)

    assert refused.code is ErrorCode.INVALID_ARGUMENT


def test_the_freeze_never_refuses_a_near_duplicate(canary_vault: Path) -> None:
    with pytest.warns(GoldenSetFloorWarning):
        freeze_in(canary_vault, NEAR_DUPLICATE, NEW_QUESTION)

    assert {r.query for r in load(LocalFSStore(canary_vault), TOPIC)} == {
        NEAR_DUPLICATE,
        NEW_QUESTION,
    }


def test_the_freeze_leaves_the_canary_files_as_they_were(canary_vault: Path) -> None:
    folder = canary_vault / canary_folder(TOPIC)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}

    with pytest.warns(GoldenSetFloorWarning):
        freeze_in(canary_vault, NEW_QUESTION)

    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


# --- A canary question the scrub rewrote is compared as the writer will store it ------------


def test_the_freeze_refuses_the_raw_form_of_a_canary_question_the_scrub_rewrites(
    template_vault: Path,
) -> None:
    assert STORED_SECRET_QUESTION != SECRET_QUESTION
    freeze_canary(template_vault, STORED_SECRET_QUESTION, OTHER_CANARY_QUESTION)

    refused = refusal_of(template_vault, NEW_QUESTION, SECRET_QUESTION)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    shown = str(refused) + (refused.fix or "")
    for text in ("Vm4Kd9Xt2Qh7Lw5Bn8Rz", "zqfresh", "REDACTED", "password"):
        assert text not in shown
    store = LocalFSStore(template_vault)
    assert isinstance(canary_in_force(store, TOPIC, other_sets_held(store, TOPIC)), Frozen)


def test_the_freeze_commits_a_question_the_scrub_rewrites_when_the_canary_does_not_hold_it(
    template_vault: Path,
) -> None:
    freeze_canary(template_vault, OTHER_CANARY_QUESTION)

    with pytest.warns(GoldenSetFloorWarning):
        freeze_in(template_vault, SECRET_QUESTION)

    assert [r.query for r in load(LocalFSStore(template_vault), TOPIC)] == [STORED_SECRET_QUESTION]


# --- A refusal's surfaces -----------------------------------------------------------------------


def _through_the_freeze_operation(vault: Path) -> Callable[[], Any]:
    from support.bound import freeze_reviewed_dataset, save_golden_review

    store = LocalFSStore(vault)
    save_golden_review(store, vault, TOPIC, [candidate(CANARY_QUESTION), candidate(NEW_QUESTION)])
    return lambda: freeze_reviewed_dataset(store, vault, TOPIC)


def test_the_reviewed_set_freeze_refuses_with_the_same_error(canary_vault: Path) -> None:
    run = _through_the_freeze_operation(canary_vault)
    before = git_commit_count(canary_vault)

    with pytest.raises(KnoticaError) as refused:
        run()

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert git_commit_count(canary_vault) == before
