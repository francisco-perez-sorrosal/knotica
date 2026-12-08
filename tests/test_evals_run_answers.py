"""What a ``run_eval`` result carries beyond its record, and how its clone is let go.

A run scores each golden example's answer and then keeps only the scores. A caller
that wants the answers themselves -- to compare two runs of one question -- needs
them on the result, and needs a way to release the clone the run made without
reaching into the harness's own temporary-directory layout. Both are in memory only:
the manifest, the metrics line and the harness version are the instrument, and
none of them may move.

Zero network: one ``FakeLLMClient`` serves the worker and the judge from a single
canned payload carrying both shapes.
"""

import hashlib
import json
import tempfile
from pathlib import Path

import pytest

from knotica.core.records import QARecord
from knotica.core.vcs import GitError
from knotica.evals.cache import ResponseCache
from knotica.evals.harness.errors import SpendCeilingExceededError
from knotica.evals.harness.run import EvalRunResult, discard_run_clone
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from support.bound import run_eval
from support.vault import git_head_sha, git_status_porcelain, run_git

# ``dspy`` lives in the eval-only dependency group; skip the module, not the collection.
pytest.importorskip("dspy")

TOPIC = "agentic-systems"
RESOLVING_CITATION = "wang2024awm"
SCRIPTED_ANSWER = "Agentic memory distils reusable routines from past episodes."
GOLDEN_QUERIES = (
    "What distinguishes an agentic workflow memory?",
    "How are induced workflows reused across tasks?",
    "What grounds a cited answer in the wiki?",
)
PINNED_MANIFEST = Path(__file__).parent / "fixtures" / "eval_run" / "manifest.json.pinned"
CORPUS_PLACEHOLDER = "git:<corpus-sha>"


def _golden_records() -> list[QARecord]:
    return [
        QARecord(
            id=f"golden-{index:04d}",
            topic=TOPIC,
            created="2026-07-16",
            query=query,
            pages_used=("agent-workflow-memory",),
            answer="Reusable task strategies persisted and reused across episodes.",
            citations=(RESOLVING_CITATION,),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        )
        for index, query in enumerate(GOLDEN_QUERIES)
    ]


def _seed_golden_set(vault: Path) -> None:
    datasets = vault / TOPIC / ".knotica" / "datasets"
    datasets.mkdir(parents=True, exist_ok=True)
    body = "".join(record.to_json_line() + "\n" for record in _golden_records())
    (datasets / "golden.jsonl").write_text(body, encoding="utf-8")
    manifest = {
        "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "version": "2026-07-16",
        "source": "synthetic",
        "split": "held_out",
        "size": len(GOLDEN_QUERIES),
    }
    (datasets / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "eval: seed frozen golden set")


def _scripted_client() -> FakeLLMClient:
    payload = {
        "answer": SCRIPTED_ANSWER,
        "citations": [RESOLVING_CITATION],
        "reasoning": "the candidate matches the reference",
        "score": 0.8,
    }
    return FakeLLMClient(
        Completion(text=json.dumps(payload), usage=TokenUsage(input_tokens=120, output_tokens=60))
    )


def _run(source: Path, *, work_root: Path | None = None) -> EvalRunResult:
    return run_eval(
        TOPIC,
        source_root=source,
        llm_client=_scripted_client(),
        cache=ResponseCache(),
        work_root=work_root,
    )


@pytest.fixture
def source_vault(template_vault: Path) -> Path:
    _seed_golden_set(template_vault)
    return template_vault


@pytest.fixture
def scratch_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Aim the harness's default clone destination at a directory this test owns."""
    scratch = tmp_path / "os-temp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return scratch


def test_a_run_returns_each_examples_answer_beside_its_scores(
    source_vault: Path, tmp_path: Path
) -> None:
    result = _run(source_vault, work_root=tmp_path / "clone")

    assert [item.id for item in result.answers] == [record.id for record in _golden_records()]
    assert {item.answer for item in result.answers} == {SCRIPTED_ANSWER}
    assert all(0.0 < item.qa_accuracy <= 1.0 for item in result.answers)
    assert all(item.citation_validity == pytest.approx(1.0) for item in result.answers)
    assert all(0.0 < item.quality <= 1.0 for item in result.answers)


def test_the_manifest_bytes_are_those_the_harness_wrote_before_answers_were_carried(
    source_vault: Path, tmp_path: Path
) -> None:
    clone = tmp_path / "clone"

    result = _run(source_vault, work_root=clone)

    written = (clone / str(result.record.artifact_ref)).read_text(encoding="utf-8")
    normalized = written.replace(result.record.corpus_ref, CORPUS_PLACEHOLDER)
    assert normalized == PINNED_MANIFEST.read_text(encoding="utf-8")
    assert "answer" not in json.loads(written)["per_example"][0]


def test_an_ordinary_run_leaves_its_clone_in_place(
    source_vault: Path, scratch_tempdir: Path
) -> None:
    result = _run(source_vault)

    assert result.clone_root.is_dir()
    assert result.clone_root.parent.parent == scratch_tempdir


def test_discarding_a_run_that_chose_its_own_directory_removes_that_directory(
    source_vault: Path, scratch_tempdir: Path
) -> None:
    head_before = git_head_sha(source_vault)
    result = _run(source_vault)
    chosen_directory = result.clone_root.parent

    discard_run_clone(result)

    assert not chosen_directory.exists()
    assert scratch_tempdir.is_dir()
    assert git_head_sha(source_vault) == head_before
    assert git_status_porcelain(source_vault) == ""


def test_discarding_a_run_into_a_given_directory_removes_the_clone_and_nothing_beside_it(
    source_vault: Path, tmp_path: Path
) -> None:
    neighbour = tmp_path / "neighbour.txt"
    neighbour.write_text("keep", encoding="utf-8")
    result = _run(source_vault, work_root=tmp_path / "clone")

    discard_run_clone(result)

    assert not result.clone_root.exists()
    assert neighbour.read_text(encoding="utf-8") == "keep"
    assert (source_vault / TOPIC).is_dir()


def test_discarding_twice_is_not_an_error(source_vault: Path, tmp_path: Path) -> None:
    result = _run(source_vault, work_root=tmp_path / "clone")

    discard_run_clone(result)
    discard_run_clone(result)

    assert not result.clone_root.exists()


def _run_breaching_the_token_ceiling(source: Path, *, work_root: Path | None = None) -> None:
    """A run that raises after it has cloned and begun to score."""
    run_eval(
        TOPIC,
        source_root=source,
        llm_client=_scripted_client(),
        cache=ResponseCache(),
        work_root=work_root,
        max_total_tokens=1,
    )


def test_a_run_that_raises_after_cloning_leaves_no_directory_of_its_own_behind(
    source_vault: Path, scratch_tempdir: Path
) -> None:
    with pytest.raises(SpendCeilingExceededError):
        _run_breaching_the_token_ceiling(source_vault)

    assert list(scratch_tempdir.iterdir()) == []


def test_a_run_that_raises_after_cloning_into_a_given_directory_removes_the_clone_only(
    source_vault: Path, tmp_path: Path
) -> None:
    neighbour = tmp_path / "neighbour.txt"
    neighbour.write_text("keep", encoding="utf-8")
    clone = tmp_path / "clone"

    with pytest.raises(SpendCeilingExceededError):
        _run_breaching_the_token_ceiling(source_vault, work_root=clone)

    assert not clone.exists()
    assert neighbour.read_text(encoding="utf-8") == "keep"


def test_a_given_directory_the_clone_cannot_use_is_left_as_the_caller_had_it(
    source_vault: Path, tmp_path: Path
) -> None:
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "mine.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(GitError):
        _run_breaching_the_token_ceiling(source_vault, work_root=occupied)

    assert (occupied / "mine.txt").read_text(encoding="utf-8") == "keep"
