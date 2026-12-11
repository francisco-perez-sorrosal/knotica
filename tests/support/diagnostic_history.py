"""A recorded evaluation history in a scratch vault, for the diagnostic reader's tests.

The builders commit what an evaluation leaves in a vault (the topic's pages and its frozen
golden set at one commit, then a generation's ``manifest.json`` naming that commit) and read
it back through the real reader, so every git read in a test runs against git itself.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from knotica.core.page import page_path
from knotica.core.records import QARecord
from knotica.core.retrieval_diagnostics import Detail, Diagnosed, Skipped, Window
from knotica.core.retrieval_diagnostics_read import read_diagnostics
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "topic"
GOLDEN = f"{TOPIC}/.knotica/datasets/golden.jsonl"
EVAL_RUNS = f"{TOPIC}/.knotica/eval-runs"


def new_vault(tmp_path: Path) -> Path:
    """A git repository holding the topic's folder and one scaffold commit."""
    repo = tmp_path / "vault"
    (repo / TOPIC).mkdir(parents=True)
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    write_file(repo, f"{TOPIC}/index.md", "# topic\n")
    commit_all(repo, "scaffold")
    return repo


@dataclass(frozen=True)
class Corpus:
    """The commit a generation evaluated and the digest of the golden set it holds."""

    sha: str
    golden_sha256: str


def golden_text(cites: Mapping[str, Sequence[str]]) -> str:
    """One golden record per question id, citing the pages given."""
    lines = [
        QARecord(
            id=question_id,
            topic=TOPIC,
            created="2026-12-09",
            query=f"What does the wiki say about {question_id}?",
            pages_used=tuple(pages),
            answer="A reference answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        ).to_json_line()
        for question_id, pages in cites.items()
    ]
    return "".join(line + "\n" for line in lines)


def commit_corpus(
    repo: Path,
    cites: Mapping[str, Sequence[str]],
    *,
    pages: Sequence[str] = (),
    golden: bytes | None = None,
) -> Corpus:
    """Write ``pages`` and the golden set (``cites``, or the raw ``golden`` bytes), then commit."""
    for page in pages:
        write_file(repo, page_path(TOPIC, page), f"# {page}\n")
    data = golden if golden is not None else golden_text(cites).encode("utf-8")
    target = repo / GOLDEN
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    commit_all(repo, "evaluated corpus")
    return Corpus(git_head_sha(repo), hashlib.sha256(data).hexdigest())


def entry(
    question_id: str, trace: Sequence[str] = (), qa: float = 1.0, cite: float = 1.0
) -> dict[str, Any]:
    return {
        "id": question_id,
        "question": f"What does the wiki say about {question_id}?",
        "pages": list(trace),
        "qa_accuracy": qa,
        "citation_validity": cite,
    }


def manifest(corpus: Corpus, entries: Sequence[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "manifest_schema_version": 2,
        "corpus_ref": f"git:{corpus.sha}",
        "dataset_sha256": corpus.golden_sha256,
        "per_example": list(entries),
    }
    body.update(overrides)
    return body


def record(repo: Path, folder: str | int, content: Mapping[str, Any] | str | None) -> None:
    """Commit a generation folder holding ``content`` (``None``: a folder with no manifest)."""
    name = folder if isinstance(folder, str) else f"gen-{folder}"
    if content is None:
        write_file(repo, f"{EVAL_RUNS}/{name}/notes.txt", "not a manifest\n")
    else:
        text = content if isinstance(content, str) else json.dumps(content)
        write_file(repo, f"{EVAL_RUNS}/{name}/manifest.json", text)
    commit_all(repo, f"record {name}")


def record_simple(repo: Path, *generations: int) -> Corpus:
    """One corpus where ``q1`` cites ``alpha`` and finds it, and a generation per number."""
    corpus = commit_corpus(repo, {"q1": ["alpha"]}, pages=["alpha"])
    for generation in generations:
        record(repo, generation, manifest(corpus, [entry("q1", ["alpha"])]))
    return corpus


def read(repo: Path, **arguments: Any) -> Window | Detail:
    return read_diagnostics(LocalFSStore(repo), VaultVcs(repo), TOPIC, **arguments)


def window(repo: Path, **arguments: Any) -> Window:
    answer = read(repo, **arguments)
    assert isinstance(answer, Window), answer
    return answer


def detail(repo: Path, generation: int) -> Diagnosed | Skipped:
    answer = read(repo, generation=generation)
    assert isinstance(answer, Detail), answer
    return answer.entry


def diagnosed(repo: Path, generation: int) -> Diagnosed:
    found = detail(repo, generation)
    assert isinstance(found, Diagnosed), found
    return found


def skip_reason(repo: Path, generation: int) -> str:
    found = detail(repo, generation)
    assert isinstance(found, Skipped), found
    return found.reason


def write_file(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit_all(repo: Path, message: str) -> None:
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", message)
