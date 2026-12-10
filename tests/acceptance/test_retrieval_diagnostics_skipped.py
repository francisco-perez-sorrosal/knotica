"""Acceptance: a generation the diagnostic cannot read is listed as skipped, with one reason.

A generation folder is ``gen-`` followed by a whole number under the topic's
``eval-runs``. One that cannot be diagnosed is listed with its ``generation``,
``status`` ``skipped`` and exactly one ``reason``, the first that applies of
``manifest_unreadable``, ``no_trace``, ``commit_unavailable`` and
``golden_set_unavailable``, and nothing else; a missing trace is never read as an empty
one, and the topic's other generations are diagnosed all the same. Each scenario
records a sound generation 1, then writes one defect into generation 2.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from drivers.diagnostics import (
    Corpus,
    Question,
    a_commit_the_repository_lacks,
    commit_corpus,
    commit_generation,
    diagnostics,
    golden_set_text,
    manifest,
    record_generation,
)

QUESTIONS = [
    Question("first", cites=("page-a",), trace=("page-a", "page-b")),
    Question("second", cites=("page-b",), trace=("page-c",), qa_accuracy=0.5),
]


@dataclass(frozen=True)
class Recorded:
    vault: Path
    corpus: Corpus

    def sound(self, **overrides: Any) -> dict[str, Any]:
        """Generation 2's manifest as the evaluation writes it, with ``overrides``."""
        return manifest(2, QUESTIONS, self.corpus, **overrides)

    def with_entry(self, index: int, **changes: Any) -> dict[str, Any]:
        """The sound manifest with one ``per_example`` entry changed; a ``None`` drops a key."""
        body = self.sound()
        entry = {**body["per_example"][index], **changes}
        body["per_example"][index] = {k: v for k, v in entry.items() if v is not None}
        return body


Defect = Callable[[Recorded], None]


@pytest.fixture
def recorded(vault_config: Path, template_vault: Path) -> Recorded:
    return Recorded(template_vault, record_generation(template_vault, 1, QUESTIONS))


def _write(recorded: Recorded, content: dict[str, Any] | str | None, **kwargs: Any) -> None:
    commit_generation(recorded.vault, 2, content, **kwargs)


def _raw(body: dict[str, Any], **replacements: str) -> str:
    """The manifest as JSON text, with a field's value written verbatim (NaN, Infinity)."""
    text = json.dumps(body)
    for key, literal in replacements.items():
        text = text.replace(f'"{key}": "__RAW__"', f'"{key}": {literal}')
    return text


def _second_corpus_without_golden_set(recorded: Recorded) -> None:
    bare = commit_corpus(recorded.vault, QUESTIONS, without_golden_set=True)
    _write(recorded, recorded.sound(corpus_ref=bare.corpus_ref))


def _golden_set_with_a_line_that_is_not_a_record(recorded: Recorded) -> None:
    broken = commit_corpus(
        recorded.vault,
        QUESTIONS,
        golden_text=golden_set_text(QUESTIONS) + "this line is not a golden record\n",
    )
    _write(recorded, manifest(2, QUESTIONS, broken))


def _golden_set_recording_an_id_twice(
    recorded: Recorded,
    first_pages: tuple[str, ...],
    second_pages: tuple[str, ...],
    *,
    manifest_repeats_it: bool = False,
) -> None:
    """Generation 2, scored on a golden set whose id ``first`` has two records citing different pages."""
    records = [
        Question("first", cites=first_pages, trace=("page-a", "page-b")),
        Question("first", cites=second_pages, trace=("page-a", "page-b")),
        QUESTIONS[1],
    ]
    twice = commit_corpus(recorded.vault, QUESTIONS, golden_text=golden_set_text(records))
    body = manifest(2, QUESTIONS, twice)
    if manifest_repeats_it:
        body["per_example"][1] = {**body["per_example"][1], "id": "first"}
    _write(recorded, body)


UNKNOWN_COMMIT = f"git:{a_commit_the_repository_lacks()}"
OTHER_DIGEST = "0" * 64

DEFECTS: list[Any] = [
    # manifest_unreadable
    pytest.param(
        lambda r: _write(r, None, other_file="notes.txt"), "manifest_unreadable", id="no-manifest"
    ),
    pytest.param(lambda r: _write(r, "{not json"), "manifest_unreadable", id="not-json"),
    pytest.param(lambda r: _write(r, json.dumps([r.sound()])), "manifest_unreadable", id="a-list"),
    pytest.param(
        lambda r: _write(r, r.sound(manifest_schema_version="2")),
        "manifest_unreadable",
        id="schema-version-as-text",
    ),
    pytest.param(
        lambda r: _write(r, r.sound(manifest_schema_version=2.5)),
        "manifest_unreadable",
        id="schema-version-not-whole",
    ),
    pytest.param(
        lambda r: _write(r, r.sound(per_example={"first": {}})),
        "manifest_unreadable",
        id="per-example-an-object",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, id=None)), "manifest_unreadable", id="entry-without-id"
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, id=7)), "manifest_unreadable", id="id-not-text"
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(1, id="first")), "manifest_unreadable", id="repeated-id"
    ),
    pytest.param(
        lambda r: _write(r, _raw(r.with_entry(0, qa_accuracy="__RAW__"), qa_accuracy="NaN")),
        "manifest_unreadable",
        id="accuracy-nan",
    ),
    pytest.param(
        lambda r: _write(r, _raw(r.with_entry(0, qa_accuracy="__RAW__"), qa_accuracy="Infinity")),
        "manifest_unreadable",
        id="accuracy-infinity",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, qa_accuracy=True)),
        "manifest_unreadable",
        id="accuracy-true",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, qa_accuracy=1.5)),
        "manifest_unreadable",
        id="accuracy-1.5",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(1, citation_validity=-0.25)),
        "manifest_unreadable",
        id="citations-below-0",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, pages=["page-a", 3])),
        "manifest_unreadable",
        id="pages-holding-a-number",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(0, pages="page-a")),
        "manifest_unreadable",
        id="pages-a-text",
    ),
    # no_trace
    pytest.param(
        lambda r: _write(r, r.sound(manifest_schema_version=1)), "no_trace", id="schema-1"
    ),
    pytest.param(
        lambda r: _write(r, {k: v for k, v in r.sound().items() if k != "manifest_schema_version"}),
        "no_trace",
        id="schema-version-absent",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(1, pages=None)), "no_trace", id="entry-without-pages"
    ),
    # commit_unavailable
    pytest.param(
        lambda r: _write(r, r.sound(corpus_ref=UNKNOWN_COMMIT)),
        "commit_unavailable",
        id="commit-the-repository-lacks",
    ),
    # golden_set_unavailable
    pytest.param(
        _second_corpus_without_golden_set, "golden_set_unavailable", id="no-golden-set-at-commit"
    ),
    pytest.param(
        lambda r: _write(r, r.sound(dataset_sha256=OTHER_DIGEST)),
        "golden_set_unavailable",
        id="digest-differs",
    ),
    pytest.param(
        _golden_set_with_a_line_that_is_not_a_record,
        "golden_set_unavailable",
        id="a-line-not-a-golden-record",
    ),
    pytest.param(
        lambda r: _golden_set_recording_an_id_twice(r, ("page-a",), ("page-b",)),
        "golden_set_unavailable",
        id="an-id-recorded-twice",
    ),
    pytest.param(
        lambda r: _golden_set_recording_an_id_twice(r, ("page-b",), ("page-a",)),
        "golden_set_unavailable",
        id="an-id-recorded-twice-in-the-other-order",
    ),
    # where two reasons apply, the first listed wins
    pytest.param(
        lambda r: _write(r, r.sound(manifest_schema_version=1, corpus_ref=UNKNOWN_COMMIT)),
        "no_trace",
        id="schema-1-and-unknown-commit",
    ),
    pytest.param(
        lambda r: _write(r, r.with_entry(1, pages=None, id="first")),
        "manifest_unreadable",
        id="repeated-id-and-no-pages",
    ),
    pytest.param(
        lambda r: _write(r, r.sound(corpus_ref=UNKNOWN_COMMIT, dataset_sha256=OTHER_DIGEST)),
        "commit_unavailable",
        id="unknown-commit-and-digest-differs",
    ),
    pytest.param(
        lambda r: _golden_set_recording_an_id_twice(
            r, ("page-a",), ("page-b",), manifest_repeats_it=True
        ),
        "manifest_unreadable",
        id="an-id-twice-in-the-manifest-and-in-the-golden-set",
    ),
    pytest.param(
        lambda r: _write(r, {**r.with_entry(1, pages=None), "dataset_sha256": OTHER_DIGEST}),
        "no_trace",
        id="no-pages-and-digest-differs",
    ),
]


@pytest.mark.parametrize(("defect", "reason"), DEFECTS)
def test_a_generation_that_cannot_be_diagnosed_is_listed_skipped_with_its_one_reason_alone(
    defect: Defect, reason: str, recorded: Recorded
) -> None:
    defect(recorded)

    entries = {entry["generation"]: entry for entry in diagnostics()["generations"]}

    assert entries.get(2) == {"generation": 2, "status": "skipped", "reason": reason}, entries


def test_the_topics_other_generations_are_diagnosed_beside_a_skipped_one(
    recorded: Recorded,
) -> None:
    _write(recorded, "{not json")
    commit_generation(recorded.vault, 3, manifest(3, QUESTIONS, recorded.corpus))

    listed = [(entry["generation"], entry["status"]) for entry in diagnostics()["generations"]]

    assert listed == [(1, "diagnosed"), (2, "skipped"), (3, "diagnosed")]


@pytest.mark.parametrize("folder", ["gen-x", "gen-", "gen-2b", "generation-3", "gen-1.5", "run-4"])
def test_a_folder_not_named_gen_and_a_whole_number_is_not_a_generation(
    folder: str, recorded: Recorded
) -> None:
    commit_generation(recorded.vault, folder, recorded.sound())

    assert [entry["generation"] for entry in diagnostics()["generations"]] == [1]
