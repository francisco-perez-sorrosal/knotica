"""The retrieval diagnostic never contradicts the loop's fault classifier on the same data.

Each case is a manifest holding a ``held_out_delta``, a frozen golden set and the
pages that existed at the evaluated commit, generated from a seed (the standard
library's ``random``) or built by hand at an edge. The case is committed to a
real repository: the classifier reads the checkout of that commit through its two
public functions, and the diagnostic's own reader reads the same manifest, asking
git for the golden set and for each cited page at the commit. Neither side is
handed the other's answer about what exists. Every question the classifier
classifies must get the cause its class maps to, and never a costless outcome.

The claim stops where the two readers ask different things. The classifier asks
its clone's filesystem, which on macOS folds letter case and Unicode form and
follows symbolic links; the diagnostic asks the commit's tree, exactly. So a cited
name that matches a file only up to letter case or Unicode form, or that is or lies
beyond a link, is not asserted equal here: only names that are the exact name of a
regular file, or match no entry at all, are generated.

Scores are generated as the evaluation writes them: grades from a grid in [0, 1],
``quality`` the scorer's weighted sum of the two grades, and each per-question
change the current score minus an earlier one. A disagreement is a finding about
one of the two readers, never a reason to bend this file.
"""

from __future__ import annotations

import json
import math
import random
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from knotica.core import retrieval_diagnostics
from knotica.core.gap_classifier import (
    ADDED_ID_FAILING_FLOOR,
    classify_regression,
    regressed_ids_from_manifest,
)
from knotica.core.page import page_path
from knotica.core.records import QARecord, body_sha256
from knotica.core.retrieval_diagnostics import Detail, Diagnosed, Skipped
from knotica.core.retrieval_diagnostics_read import read_diagnostics
from knotica.core.vcs import VaultVcs
from knotica.evals.config import W_CITE, W_QA
from knotica.evals.golden.contract import golden_dataset_path, golden_manifest_path
from knotica.evals.golden.manifest import GOLDEN_SPLIT
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "agreement"
GENERATION = 5
MANIFEST_PATH = f"{TOPIC}/.knotica/eval-runs/gen-{GENERATION}/manifest.json"
#: ``page-q.md`` names the same file as ``page-q`` but is another name in a trace,
#: so existence and retrieval can part on one page.
UNIVERSE = ("page-p", "page-q", "page-q.md", "page-r", "methods/page-s", "página-ñ")
SOURCES = ("sources/agreement/one", "sources/agreement/two")
#: 1.0 is drawn more often so that full marks, and costless misses, arise.
GRID = (0.0, 0.25, 0.5, 0.75, 0.999, 1.0, 1.0, 1.0)
ID_STEMS = ("q", "質問", "вопрос", "é🙂")
SEEDS = range(64)
QUESTIONS_PER_CASE = 12
MIN_CLASSIFIED = 300
FAULT_CLASSES = frozenset(
    {"genuine_gap", "retrieval_fault", "dilution", "generation_fault", "unclassified"}
)
COSTLESS = frozenset({"full_marks", "missed_without_loss"})


# ---------------------------------------------------------------------------
# What a case describes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Earlier:
    """The prior generation's grades and how the trace changed since."""

    qa_accuracy: float
    citation_validity: float
    pages_added: tuple[str, ...] = ()
    pages_removed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Question:
    """A golden question and what the evaluation recorded; no ``earlier`` means newly frozen."""

    id: str
    cites: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()
    qa_accuracy: float = 1.0
    citation_validity: float = 1.0
    has_golden_record: bool = True
    earlier: Earlier | None = None


@dataclass(frozen=True)
class Case:
    """``golden_records`` is the golden set in record order when it is not one record per question."""

    questions: tuple[Question, ...]
    present: frozenset[str]
    golden_records: tuple[Question, ...] | None = None


@dataclass(frozen=True)
class Judged:
    """What each reader said about one case."""

    classes: Mapping[str, str]
    outcomes: Mapping[str, str]

    @property
    def disagreements(self) -> dict[str, tuple[str, str]]:
        """Each classified question whose outcome is not its class's cause, or is costless.

        The mapping is read at call time, so a swap of it reaches this check.
        """
        cause_of = retrieval_diagnostics.CAUSE_FOR_FAULT_CLASS
        return {
            qa_id: (fault_class, self.outcomes[qa_id])
            for qa_id, fault_class in self.classes.items()
            if self.outcomes[qa_id] != cause_of[fault_class] or self.outcomes[qa_id] in COSTLESS
        }


# ---------------------------------------------------------------------------
# Generated cases
# ---------------------------------------------------------------------------


def generate(seed: int) -> Case:
    rng = random.Random(seed)
    present = frozenset(page for page in UNIVERSE if rng.random() < 0.6)
    questions = tuple(
        _generated_question(rng, f"{rng.choice(ID_STEMS)}-{seed}-{index}")
        for index in range(QUESTIONS_PER_CASE)
    )
    return Case(questions, present)


def _generated_question(rng: random.Random, qa_id: str) -> Question:
    """Repeats are allowed in the citations and the trace; either may be empty."""
    earlier = (
        None
        if rng.random() < 0.15
        else Earlier(
            rng.choice(GRID),
            rng.choice(GRID),
            pages_added=tuple(rng.sample(UNIVERSE + SOURCES, rng.randint(0, 2))),
            pages_removed=tuple(rng.sample(UNIVERSE, rng.randint(0, 2))),
        )
    )
    return Question(
        qa_id,
        cites=tuple(rng.choices(UNIVERSE, k=rng.randint(0, 3))),
        trace=tuple(rng.choices(UNIVERSE + SOURCES, k=rng.randint(0, 5))),
        qa_accuracy=rng.choice(GRID),
        citation_validity=rng.choice(GRID),
        has_golden_record=rng.random() > 0.1,
        earlier=earlier,
    )


# ---------------------------------------------------------------------------
# Writing a case and reading it twice
# ---------------------------------------------------------------------------


def judge(root: Path, case: Case) -> Judged:
    store, manifest = written(root, case)
    return Judged(classes=classified(store, root, manifest), outcomes=_outcomes(root, store))


def written(root: Path, case: Case) -> tuple[LocalFSStore, dict[str, Any]]:
    """The case committed to a repository at ``root``, and its manifest as read back from JSON.

    The manifest names the commit that holds the pages and the golden set, and is
    written beside them afterwards, as an evaluation leaves it.
    """
    root.mkdir(parents=True)
    store = _write_clone(root, case)
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", "-A")
    run_git(
        root,
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "-m",
        "c",
    )
    manifest = json.loads(json.dumps(_manifest(case, git_head_sha(root)), ensure_ascii=False))
    _write(root / MANIFEST_PATH, json.dumps(manifest))
    return store, manifest


def classified(store: LocalFSStore, root: Path, manifest: Mapping[str, Any]) -> dict[str, str]:
    """The classifier's fault class per regressed question, read from the checkout at ``root``."""
    regressed = regressed_ids_from_manifest(manifest)
    verdicts = classify_regression(store, TOPIC, root, GENERATION, manifest, regressed).verdicts
    return {verdict.qa_id: verdict.fault_class for verdict in verdicts}


def _read(root: Path, store: LocalFSStore) -> Diagnosed | Skipped:
    """The diagnostic's own reader on the same repository: git answers what existed."""
    answer = read_diagnostics(store, VaultVcs(root), TOPIC, generation=GENERATION)
    assert isinstance(answer, Detail)
    return answer.entry


def _outcomes(root: Path, store: LocalFSStore) -> dict[str, str]:
    diagnosis = _read(root, store)
    assert isinstance(diagnosis, Diagnosed), (
        "a generated case must be one the diagnostic diagnoses",
        diagnosis,
    )
    return {row.entry.id: row.outcome for row in diagnosis.rows}


def _write_clone(root: Path, case: Case) -> LocalFSStore:
    """The pages that existed and the frozen golden set with the record its freeze writes."""
    for page in case.present:
        _write(root / page_path(TOPIC, page), f"# {page}\n")
    golden = _golden_text(case)
    _write(root / golden_dataset_path(TOPIC), golden)
    freeze_record = {
        "sha256": body_sha256(golden),
        "version": "2026-12-10",
        "source": "synthetic",
        "split": GOLDEN_SPLIT,
        "size": len(case.questions),
    }
    _write(root / golden_manifest_path(TOPIC), json.dumps(freeze_record))
    return LocalFSStore(root)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _golden_text(case: Case) -> str:
    records = [
        QARecord(
            id=question.id,
            topic=TOPIC,
            created="2026-12-10",
            query=_question_text(question),
            pages_used=question.cites,
            answer="A reference answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        )
        for question in _golden_questions(case)
    ]
    return "".join(record.to_json_line() + "\n" for record in records)


def _golden_questions(case: Case) -> tuple[Question, ...]:
    if case.golden_records is not None:
        return case.golden_records
    return tuple(question for question in case.questions if question.has_golden_record)


def _manifest(case: Case, commit: str) -> dict[str, Any]:
    """The manifest the evaluation writes, its delta against the prior generation included."""
    return {
        "manifest_schema_version": 2,
        "generation": GENERATION,
        "corpus_ref": f"git:{commit}",
        "dataset_sha256": body_sha256(_golden_text(case)),
        "held_out_delta": {
            "prior_generation": GENERATION - 1,
            "scalar_delta": -0.1,
            "ids_added": sorted(q.id for q in case.questions if q.earlier is None),
            "ids_removed": [],
            "per_id": {
                q.id: _per_id(q, q.earlier) for q in case.questions if q.earlier is not None
            },
        },
        "per_example": [
            {
                "id": q.id,
                "pages": list(q.trace),
                "question": _question_text(q),
                "qa_accuracy": q.qa_accuracy,
                "citation_validity": q.citation_validity,
                "quality": _quality(q.qa_accuracy, q.citation_validity),
            }
            for q in case.questions
        ],
    }


def _per_id(question: Question, earlier: Earlier) -> dict[str, Any]:
    current = _quality(question.qa_accuracy, question.citation_validity)
    return {
        "quality_delta": current - _quality(earlier.qa_accuracy, earlier.citation_validity),
        "qa_accuracy_delta": question.qa_accuracy - earlier.qa_accuracy,
        "citation_validity_delta": question.citation_validity - earlier.citation_validity,
        "pages_added": sorted(earlier.pages_added),
        "pages_removed": sorted(earlier.pages_removed),
    }


def _quality(qa_accuracy: float, citation_validity: float) -> float:
    """The scorer's composition of the two grades, clamped to the unit interval."""
    return min(1.0, max(0.0, W_QA * qa_accuracy + W_CITE * citation_validity))


def _question_text(question: Question) -> str:
    return f"What does the wiki say about {question.id}?"


# ---------------------------------------------------------------------------
# Generated agreement, how much it covers, and the guard seen biting
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def judged_seeds(tmp_path_factory: pytest.TempPathFactory) -> dict[int, Judged]:
    root = tmp_path_factory.mktemp("agreement")
    return {seed: judge(root / f"seed-{seed}", generate(seed)) for seed in SEEDS}


def classes_seen(judged: Mapping[int, Judged]) -> Counter[str]:
    return Counter(cls for case in judged.values() for cls in case.classes.values())


def disagreeing_classes(judged: Mapping[int, Judged]) -> set[str]:
    return {cls for case in judged.values() for cls, _ in case.disagreements.values()}


@pytest.mark.parametrize("seed", SEEDS)
def test_every_classified_generated_question_gets_the_cause_its_fault_class_maps_to(
    seed: int, judged_seeds: dict[int, Judged]
) -> None:
    assert judged_seeds[seed].disagreements == {}


def test_the_generated_cases_reach_every_fault_class_and_classify_enough_questions(
    judged_seeds: dict[int, Judged],
) -> None:
    seen = classes_seen(judged_seeds)
    print(
        f"generated cases: {len(judged_seeds)}; classified questions: {seen.total()}; "
        f"classes seen: {dict(sorted(seen.items()))}"
    )

    assert (set(seen), seen.total() >= MIN_CLASSIFIED) == (FAULT_CLASSES, True), seen


def test_swapping_two_causes_in_the_mapping_makes_the_agreement_fail(
    judged_seeds: dict[int, Judged], monkeypatch: pytest.MonkeyPatch
) -> None:
    swapped = dict(retrieval_diagnostics.CAUSE_FOR_FAULT_CLASS)
    swapped["genuine_gap"], swapped["generation_fault"] = (
        swapped["generation_fault"],
        swapped["genuine_gap"],
    )
    monkeypatch.setattr(retrieval_diagnostics, "CAUSE_FOR_FAULT_CLASS", MappingProxyType(swapped))

    assert disagreeing_classes(judged_seeds) == {"genuine_gap", "generation_fault"}


# ---------------------------------------------------------------------------
# Cases built on purpose at the edges
# ---------------------------------------------------------------------------

A, B, GONE = "page-p", "page-q", "page-r"
EDGE_PRESENT = frozenset({A, B})
FELL = Earlier(1.0, 1.0)
JUST_BELOW_FLOOR = math.nextafter(ADDED_ID_FAILING_FLOOR, 0.0)

EDGE_CASES = [
    pytest.param(
        (
            Question("twice-read", cites=(A, A), trace=(A,), qa_accuracy=0.5, earlier=FELL),
            Question(
                "twice-gone", cites=(GONE, GONE), trace=(GONE,), qa_accuracy=0.5, earlier=FELL
            ),
            Question("twice-missed", cites=(B, B), trace=(GONE,), qa_accuracy=0.5, earlier=FELL),
        ),
        {
            "twice-read": "generation_fault",
            "twice-gone": "genuine_gap",
            "twice-missed": "retrieval_fault",
        },
        id="a cited page repeated in pages_used",
    ),
    pytest.param(
        (
            Question(
                "trace-repeats",
                cites=(B,),
                trace=(B, SOURCES[0], B),
                qa_accuracy=0.25,
                earlier=FELL,
            ),
            Question(
                "trace-repeats-other",
                cites=(A,),
                trace=(GONE, GONE),
                qa_accuracy=0.25,
                earlier=FELL,
            ),
        ),
        {"trace-repeats": "generation_fault", "trace-repeats-other": "retrieval_fault"},
        id="a trace that repeats a page",
    ),
    pytest.param(
        (
            Question(
                "cites-fell-read", cites=(A,), trace=(A,), citation_validity=0.5, earlier=FELL
            ),
            Question(
                "cites-fell-missed", cites=(A,), trace=(B,), citation_validity=0.5, earlier=FELL
            ),
            Question(
                "cites-barely-fell", cites=(B,), trace=(B,), citation_validity=0.999, earlier=FELL
            ),
        ),
        {
            "cites-fell-read": "generation_fault",
            "cites-fell-missed": "retrieval_fault",
            "cites-barely-fell": "generation_fault",
        },
        id="a regression on citations alone",
    ),
    pytest.param(
        (
            Question(
                "unchanged",
                cites=(A,),
                trace=(B,),
                qa_accuracy=0.5,
                citation_validity=0.5,
                earlier=Earlier(0.5, 0.5),
            ),
            Question(
                "unchanged-displaced",
                cites=(A,),
                trace=(B,),
                qa_accuracy=0.5,
                earlier=Earlier(0.5, 1.0, pages_added=(B,), pages_removed=(A,)),
            ),
            Question("sentinel", cites=(GONE,), qa_accuracy=0.0, earlier=FELL),
        ),
        {"sentinel": "genuine_gap"},
        id="a change of exactly zero",
    ),
    pytest.param(
        (
            Question("at-floor", cites=(B,), qa_accuracy=ADDED_ID_FAILING_FLOOR),
            Question("both-at-floor", cites=(B,), qa_accuracy=0.5, citation_validity=0.5),
            Question("accuracy-below-floor", cites=(B,), qa_accuracy=JUST_BELOW_FLOOR),
            Question(
                "quality-below-floor",
                cites=(A,),
                trace=(A,),
                qa_accuracy=0.5,
                citation_validity=0.499,
            ),
        ),
        {"accuracy-below-floor": "retrieval_fault", "quality-below-floor": "generation_fault"},
        id="a newly frozen id at the floor and just below it",
    ),
    pytest.param(
        (
            Question("質問-一", cites=(GONE,), qa_accuracy=0.25, earlier=FELL),
            Question(
                "вопрос-два",
                cites=(A,),
                trace=(B,),
                qa_accuracy=0.25,
                earlier=Earlier(1.0, 1.0, pages_added=(B,), pages_removed=(A,)),
            ),
            Question(
                "é🙂-три", cites=("página-ñ",), trace=("página-ñ",), qa_accuracy=0.25, earlier=FELL
            ),
        ),
        {"質問-一": "genuine_gap", "вопрос-два": "dilution", "é🙂-три": "genuine_gap"},
        id="ids with non-ASCII text",
    ),
    pytest.param(
        (
            Question("uncited", trace=(A,), qa_accuracy=0.25, earlier=FELL),
            Question("uncited-new", qa_accuracy=0.0),
        ),
        {"uncited": "unclassified", "uncited-new": "unclassified"},
        id="a question with no cited page",
    ),
    pytest.param(
        (
            Question(
                "no-record",
                cites=(A,),
                trace=(A,),
                qa_accuracy=0.25,
                has_golden_record=False,
                earlier=FELL,
            ),
            Question("no-record-new", cites=(GONE,), qa_accuracy=0.0, has_golden_record=False),
        ),
        {"no-record": "unclassified", "no-record-new": "unclassified"},
        id="a golden record missing for a classified id",
    ),
]


@pytest.mark.parametrize(("questions", "expected_classes"), EDGE_CASES)
def test_a_question_built_at_an_edge_gets_the_cause_its_fault_class_maps_to(
    questions: tuple[Question, ...], expected_classes: dict[str, str], tmp_path: Path
) -> None:
    judged = judge(tmp_path / "clone", Case(questions, EDGE_PRESENT))
    assert judged.classes == expected_classes, "the case must reach the edge it is built for"

    assert judged.disagreements == {}


@pytest.mark.parametrize(
    "cites_in_record_order",
    [((A,), (B,)), ((B,), (A,))],
    ids=["an id recorded twice", "an id recorded twice in the other order"],
)
def test_a_golden_set_recording_an_id_twice_is_classified_but_names_no_cause(
    cites_in_record_order: tuple[tuple[str, ...], tuple[str, ...]], tmp_path: Path
) -> None:
    first, second = (
        Question("twice", cites=cites, trace=(A,), qa_accuracy=0.25, earlier=FELL)
        for cites in cites_in_record_order
    )
    root = tmp_path / "clone"
    store, manifest = written(root, Case((first,), EDGE_PRESENT, (first, second)))

    classes = classified(store, root, manifest)
    diagnosis = _read(root, store)

    assert (list(classes), diagnosis) == (
        ["twice"],
        Skipped(generation=GENERATION, reason="golden_set_unavailable"),
    ), (
        "the classifier classifies the question; the diagnostic does not read the set, "
        "so its generation is skipped as golden_set_unavailable and no cause is named"
    )
