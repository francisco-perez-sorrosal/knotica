"""Build a topic's stored sources and frozen canary by hand, and read the canary's files back.

Everything here is written in the vault's documented layout and committed with plain
git, which is legitimate input: the canary, its manifest, its readings and its state are
files in the vault's history, and a commit made by hand is read like one knotica made.

The rules a frozen canary's files follow are the specification's own, applied here so a
scenario can build a canary that the freeze would have written, or damage one on purpose:

- a question's normalised text: Unicode NFKC, case-folded, every character that is
  neither a letter, nor a digit, nor a mark that follows one (or follows another such
  mark) replaced by a space, runs of spaces collapsed, trimmed;
- a question's id: ``canary-`` and the first 16 hexadecimal digits of the SHA-256 of the
  question, a NUL character and the reference answer;
- the manifest: ``sha256`` of ``canary.jsonl``, ``version``, ``source``, ``split``
  ``canary``, ``size``, ``question_digests`` (the SHA-256 of each normalised question,
  sorted) and ``generated`` (the summary the person signed).

Stored source records live at ``sources/<topic>/<citation_key>.md``. A record's document is
its key up to its first section segment (a hyphen, ``s``, two digits and a hyphen), or the
whole key when it has none.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from drivers.entry_points import TOPIC
from support.vault import run_git

TOPIC_FOLDER = f"{TOPIC}/.knotica"
CANARY_FOLDER = f"{TOPIC_FOLDER}/canary"
CANARY_FILE = f"{CANARY_FOLDER}/canary.jsonl"
CANARY_MANIFEST = f"{CANARY_FOLDER}/MANIFEST.json"
CANARY_STATE = f"{CANARY_FOLDER}/state.json"
READINGS_FOLDER = f"{CANARY_FOLDER}/readings"
MEASUREMENTS_FOLDER = f"{CANARY_FOLDER}/measurements"
STAGING_FILE = f"{CANARY_FOLDER}/canary.staging.jsonl"
REVIEW_SHEET = f"{CANARY_FOLDER}/canary.review.md"
SOURCES_FOLDER = f"sources/{TOPIC}"
TRAINSET_FILE = f"{TOPIC_FOLDER}/datasets/qa.jsonl"
NOISE_FOLDER = f"{TOPIC_FOLDER}/noise"

SECTION_SEGMENT = re.compile(r"-s\d\d-")


# ---------------------------------------------------------------------------
# The specification's text rules
# ---------------------------------------------------------------------------


def normalised(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    spaced: list[str] = []
    in_word = False
    for ch in folded:
        # A mark is part of a word only after a letter, a digit or another such mark.
        in_word = ch.isalnum() or (in_word and unicodedata.category(ch).startswith("M"))
        spaced.append(ch if in_word else " ")
    return " ".join("".join(spaced).split())


def question_digest(text: str) -> str:
    return hashlib.sha256(normalised(text).encode("utf-8")).hexdigest()


def canary_id(question: str, reference_answer: str) -> str:
    joined = f"{question}\x00{reference_answer}".encode()
    return "canary-" + hashlib.sha256(joined).hexdigest()[:16]


def document_of(citation_key: str) -> str:
    match = SECTION_SEGMENT.search(citation_key)
    return citation_key if match is None else citation_key[: match.start()]


# ---------------------------------------------------------------------------
# Stored source records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """One stored source record: its key, how many prose words it holds, and a marker.

    The marker is a word no other text of the vault holds, so a scenario can tell from
    any text (a model request, a printed line, a commit) whether the record is in it.
    """

    key: str
    words: int = 80
    marker: str = ""
    links_only_lines: int = 0
    quote_text: str = ""

    @property
    def quote(self) -> str:
        """A run of words the record's text holds verbatim."""
        return self.quote_text or f"{self.tag} fact1 fact2"

    @property
    def tag(self) -> str:
        return self.marker or f"marker{hashlib.sha256(self.key.encode()).hexdigest()[:10]}"

    @property
    def document(self) -> str:
        return document_of(self.key)


def record_text(record: Record) -> str:
    """The record's file: frontmatter, a heading, and ``words`` words of prose holding its tag."""
    prose_words = [record.tag] + [f"fact{index}" for index in range(1, record.words)]
    prose = " ".join(prose_words[: record.words])
    links = "".join(f"[[link-{index}]]\n" for index in range(record.links_only_lines))
    return (
        "---\n"
        "schema_version: 1\n"
        "type: source\n"
        f"topic: {TOPIC}\n"
        f"citation_key: {record.key}\n"
        'retrieved: "2026-12-01T00:00:00Z"\n'
        f'origin_url: "https://example.org/{record.key}"\n'
        "source_type: html\n"
        f"title: Record {record.key}\n"
        "---\n\n"
        f"# Record {record.key}\n\n"
        f"{links}"
        f"{prose}\n"
    )


def commit_records(
    vault: Path,
    records: Sequence[Record],
    message: str = "store source records",
    trailers: Sequence[tuple[str, str]] = (),
) -> str:
    """Write each record under ``sources/<topic>/`` and commit them in one commit."""
    folder = vault / SOURCES_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for record in records:
        (folder / f"{record.key}.md").write_text(record_text(record), encoding="utf-8")
    args = ["commit", "-q", "-m", message]
    if trailers:
        args += ["-m", "\n".join(f"{key}: {value}" for key, value in trailers)]
    run_git(vault, "add", "-A", SOURCES_FOLDER)
    run_git(vault, *args)
    return head(vault)


# ---------------------------------------------------------------------------
# A canary, built by hand
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CanaryQuestion:
    """One frozen canary question; every text holds a term no other text of the vault does."""

    question: str
    reference_answer: str
    citation_key: str
    support: str

    @property
    def id(self) -> str:
        return canary_id(self.question, self.reference_answer)

    def terms(self) -> list[str]:
        """The distinctive words of each of its texts, which must never leave its files."""
        return [
            _distinctive(self.question),
            _distinctive(self.reference_answer),
            _distinctive(self.support),
        ]


def _distinctive(text: str) -> str:
    return next(word for word in re.findall(r"[A-Za-z0-9]+", text) if word.startswith("zq"))


def canary_questions(count: int, label: str = "a") -> list[CanaryQuestion]:
    """Distinct questions, each written from a record of its own key and holding its own terms."""
    return [
        CanaryQuestion(
            question=f"Which zqquery{label}{index} protocol does the record describe for case {index}?",
            reference_answer=f"The zqanswer{label}{index} protocol, used for case {index}.",
            citation_key=f"canary{label}{index}-s01-body",
            support=f"we adopt the zqsupport{label}{index} protocol in case {index}",
        )
        for index in range(count)
    ]


def canary_records(questions: Sequence[CanaryQuestion]) -> list[Record]:
    """The stored source records the questions were written from."""
    return [
        Record(question.citation_key, marker=_distinctive(question.support))
        for question in questions
    ]


def canary_body(questions: Sequence[CanaryQuestion]) -> str:
    return "".join(
        json.dumps(
            {
                "id": question.id,
                "question": question.question,
                "reference_answer": question.reference_answer,
                "citation_key": question.citation_key,
                "support": question.support,
            },
            ensure_ascii=False,
        )
        + "\n"
        for question in questions
    )


@dataclass(frozen=True)
class CommittedCanary:
    questions: tuple[CanaryQuestion, ...]
    sha256: str
    commit: str
    manifest: Mapping[str, Any] = field(default_factory=dict)


def canary_manifest(
    body: str, questions: Sequence[CanaryQuestion], **overrides: Any
) -> dict[str, Any]:
    """The manifest the freeze writes for ``body``, with any field replaced by ``overrides``."""
    manifest: dict[str, Any] = {
        "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "version": "2026-12-13",
        "source": "canary-generation",
        "split": "canary",
        "size": len(questions),
        "question_digests": sorted(question_digest(q.question) for q in questions),
        "generated": _signed_summary(len(questions)),
    }
    manifest.update(overrides)
    return manifest


def _signed_summary(size: int) -> dict[str, Any]:
    return {
        "principal": {"kind": "human", "id": "owner"},
        "corpus_ref": "git:0000000000000000000000000000000000000000",
        "seed": "0" * 32,
        "seed_drawn": True,
        "size": size,
        "candidates": size,
        "accepted": size,
        "dropped": 0,
        "by_reason": {},
        "coverage": {},
        "excluded_documents": [],
        "excluded_in_force": None,
        "flags": {},
        "scrubbed": 0,
        "digest": "",
        "stopped_by": "target",
        "spent_usd": 0.0,
        "models": {},
    }


def commit_canary(
    vault: Path,
    questions: Sequence[CanaryQuestion],
    *,
    body: str | None = None,
    message: str = "freeze a canary by hand",
    with_records: bool = True,
    **manifest_overrides: Any,
) -> CommittedCanary:
    """Commit a canary (and, by default, the records its questions were written from)."""
    if with_records:
        commit_records(vault, canary_records(questions), "store the canary's records")
    text = canary_body(questions) if body is None else body
    manifest = canary_manifest(canary_body(questions), questions, **manifest_overrides)
    write_canary_files(vault, text, manifest)
    run_git(vault, "add", "-A", CANARY_FOLDER)
    run_git(vault, "commit", "-q", "-m", message)
    return CommittedCanary(tuple(questions), str(manifest.get("sha256")), head(vault), manifest)


def write_canary_files(vault: Path, body: str | None, manifest: Any) -> None:
    """Write the two frozen files in the working tree; ``None`` leaves a file out."""
    folder = vault / CANARY_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if body is not None:
        (folder / "canary.jsonl").write_text(body, encoding="utf-8")
    if manifest is not None:
        text = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (folder / "MANIFEST.json").write_text(text, encoding="utf-8")


def commit_paths_removed(vault: Path, *paths: str, message: str = "remove by hand") -> str:
    run_git(vault, "rm", "-q", "-r", "--", *paths)
    run_git(vault, "commit", "-q", "-m", message)
    return head(vault)


def append_trainset_row(vault: Path, question: str, message: str = "add a trainset row") -> str:
    """Append one row to the topic's trainset by hand, as a merge or an editor could."""
    from knotica.core.records import QARecord

    row = QARecord(
        id=f"hand-{hashlib.sha256(question.encode()).hexdigest()[:8]}",
        topic=TOPIC,
        created="2026-12-13",
        query=question,
        pages_used=("agent-workflow-memory",),
        answer="An answer written by hand.",
        citations=("wang2024awm",),
        verdict="good",
        corrected_answer=None,
        source="curate_example",
        model="test-worker-snapshot-00000000",
    ).to_json_line()
    path = vault / TRAINSET_FILE
    with path.open("a", encoding="utf-8") as handle:
        handle.write(row + "\n")
    run_git(vault, "add", TRAINSET_FILE)
    run_git(vault, "commit", "-q", "-m", message)
    return head(vault)


# ---------------------------------------------------------------------------
# Reading the vault from the outside
# ---------------------------------------------------------------------------


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def at_head(vault: Path, path: str) -> str | None:
    listed = run_git(vault, "ls-tree", "--name-only", "HEAD", "--", path).strip()
    return run_git(vault, "show", f"HEAD:{path}") if listed else None


def json_at_head(vault: Path, path: str) -> dict[str, Any]:
    text = at_head(vault, path)
    assert text is not None, f"{path} is not on the default branch"
    return dict(json.loads(text))


def tracked_under(vault: Path, folder: str) -> list[str]:
    return run_git(vault, "ls-tree", "-r", "--name-only", "HEAD", "--", folder).split()


def tree_ids(vault: Path, folder: str) -> str:
    return run_git(vault, "ls-tree", "-r", "HEAD", "--", folder)


def is_ignored(vault: Path, path: str) -> bool:
    import subprocess

    completed = subprocess.run(
        ["git", "-C", str(vault), "check-ignore", "-q", "--", path],
        capture_output=True,
        check=False,
    )
    return completed.returncode == 0


def everything_text(*parts: Any) -> str:
    """Every part as text, structured parts as their JSON, so a search sees all of it."""
    return "\n".join(
        part if isinstance(part, str) else json.dumps(part, ensure_ascii=False) for part in parts
    )


def terms_found(text: str, questions: Sequence[CanaryQuestion]) -> list[str]:
    """Each distinctive term of the canary's texts that ``text`` holds."""
    return [term for question in questions for term in question.terms() if term in text]
