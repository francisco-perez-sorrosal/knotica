"""Whether a canary is in force (``knotica.evals.canary.seal.canary_in_force``).

The check a report runs: it reads the manifest, hashes the bytes of ``canary.jsonl``
and parses no question, and answers a state -- none, frozen, or unloadable with the
first reason that holds -- naming no text. Canaries here are written by hand in the
documented layout, every question invented.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from support.bound import bootstrap_trainset, curate_example, freeze

from knotica.core.records import QARecord
from knotica.core.records.qa import question_digest
from knotica.evals.canary import seal
from knotica.evals.canary.seal import (
    CanaryManifest,
    CanaryQuestion,
    Digest,
    Frozen,
    NoCanary,
    OtherSet,
    OtherSets,
    Unloadable,
    UnloadableReason,
    canary_body,
    canary_id,
    canary_in_force,
    digests_held,
    other_sets_held,
    parse_canary_line,
)
from knotica.evals.golden import GoldenSetFloorWarning
from knotica.evals.golden.contract import GoldenSetIntegrityError
from knotica.evals.golden.manifest import GoldenManifest, _parse_manifest, _render_manifest
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.store import LocalFSStore

TOPIC = "memory-core"
NO_OTHERS = OtherSets(golden=frozenset(), trainset=frozenset())
GENERATED = {"principal": "someone", "counts": {"accepted": 3}}


def a_question(number: int, key: str | None = None) -> CanaryQuestion:
    question = f"Which design choice number {number} did the authors defend?"
    answer = f"They defended choice {number} on cost grounds."
    return parse_canary_line(
        json.dumps(
            {
                "id": canary_id(question, answer),
                "question": question,
                "reference_answer": answer,
                "citation_key": key or f"smith2024-s{number:02d}",
                "support": f"choice {number} was cheapest",
            }
        ),
        1,
    )


def manifest_text(body: str, questions: tuple[CanaryQuestion, ...], **overrides: object) -> str:
    """A canary manifest for ``body``; an override of ``None`` removes its field."""
    fields: dict[str, object] = {
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "version": "2026-12-14",
        "source": "canary-generation",
        "split": "canary",
        "size": len(questions),
        "question_digests": sorted(question_digest(q.question) for q in questions),
        "generated": GENERATED,
    }
    fields.update(overrides)
    kept = {name: value for name, value in fields.items() if value is not None}
    return json.dumps(kept, indent=2) + "\n"


def write_canary(
    root: Path,
    questions: tuple[CanaryQuestion, ...] = (),
    *,
    body: str | None = None,
    manifest: str | None = None,
    topic: str = TOPIC,
    **overrides: object,
) -> str:
    """Write ``canary.jsonl`` and ``MANIFEST.json`` in the canary folder; return the body."""
    folder = root / topic / ".knotica" / "canary"
    folder.mkdir(parents=True, exist_ok=True)
    text = canary_body(questions) if body is None else body
    (folder / "canary.jsonl").write_text(text, encoding="utf-8")
    (folder / "MANIFEST.json").write_text(
        manifest if manifest is not None else manifest_text(text, questions, **overrides),
        encoding="utf-8",
    )
    return text


def canary_file(root: Path, name: str) -> Path:
    return root / TOPIC / ".knotica" / "canary" / name


def presence(root: Path, others: OtherSets = NO_OTHERS) -> seal.CanaryPresence:
    return canary_in_force(LocalFSStore(root), TOPIC, others)


def qa_line(query: str) -> str:
    return (
        QARecord(
            id="qa-1",
            topic=TOPIC,
            created="2026-07-16",
            query=query,
            pages_used=("a-page",),
            answer="An answer.",
            citations=("key",),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        ).to_json_line()
        + "\n"
    )


QUESTIONS = tuple(a_question(number) for number in range(1, 4))


def test_a_topic_with_no_canary_folder_has_no_canary(tmp_path: Path) -> None:
    assert presence(tmp_path) == NoCanary()


def test_a_folder_holding_neither_file_has_no_canary_whatever_else_sits_in_it(
    tmp_path: Path,
) -> None:
    folder = tmp_path / TOPIC / ".knotica" / "canary"
    (folder / "readings").mkdir(parents=True)
    for name in ("canary.staging.jsonl", "canary.review.md", "state.json"):
        (folder / name).write_text("left over\n", encoding="utf-8")

    assert presence(tmp_path) == NoCanary()


def test_a_manifest_and_a_matching_file_are_frozen(tmp_path: Path) -> None:
    body = write_canary(tmp_path, QUESTIONS)

    found = presence(tmp_path)

    assert isinstance(found, Frozen)
    assert found.body_sha256 == hashlib.sha256(body.encode()).hexdigest()
    assert found.manifest.size == 3
    assert found.manifest.question_digests == tuple(
        sorted(question_digest(q.question) for q in QUESTIONS)
    )
    assert dict(found.manifest.generated) == GENERATED


def test_the_manifest_keeps_duplicate_digests_and_the_order_it_was_written_in(
    tmp_path: Path,
) -> None:
    first, second = (question_digest(q.question) for q in QUESTIONS[:2])
    digests = [second, first, first]
    write_canary(tmp_path, QUESTIONS, question_digests=digests)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.manifest is not None
    assert found.manifest.question_digests == (second, first, first)


def test_a_folder_holding_only_the_manifest_is_unloadable_as_a_broken_seal(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").unlink()

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.SEAL
    assert isinstance(found.manifest, CanaryManifest)


def test_a_folder_holding_only_the_set_is_unloadable_as_a_broken_manifest(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "MANIFEST.json").unlink()

    found = presence(tmp_path)

    assert found == Unloadable(
        reason=UnloadableReason.MANIFEST, manifest=None, other_set=None, count=None
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"split": "held_out"},
        {"split": "other"},
        {"sha256": None},
        {"version": 3},
        {"size": "three"},
        {"question_digests": None},
        {"question_digests": "abc"},
        {"question_digests": [1, 2, 3]},
        {"generated": None},
        {"generated": ["a"]},
    ],
    ids=[
        "golden-split",
        "unknown-split",
        "no-sha256",
        "version-not-text",
        "size-not-integer",
        "no-digests",
        "digests-not-a-list",
        "digests-not-text",
        "no-generated",
        "generated-not-an-object",
    ],
)
def test_a_manifest_that_is_not_a_canary_manifest_is_unloadable_as_manifest(
    tmp_path: Path, overrides: dict[str, object]
) -> None:
    write_canary(tmp_path, QUESTIONS, **overrides)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST
    assert found.manifest is None


@pytest.mark.parametrize("text", ["not json", "[]", ""], ids=["not-json", "not-object", "empty"])
def test_a_manifest_that_is_not_an_object_is_unloadable_as_manifest(
    tmp_path: Path, text: str
) -> None:
    write_canary(tmp_path, QUESTIONS, manifest=text)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST


@pytest.mark.parametrize(
    "text",
    ['{"size": ' + "9" * 5000 + "}", "[" * 200_000],
    ids=["number-too-long", "nested-too-deep"],
)
def test_a_manifest_the_json_parser_cannot_finish_is_unloadable_as_manifest(
    tmp_path: Path, text: str
) -> None:
    write_canary(tmp_path, QUESTIONS, manifest=text)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST


def test_a_manifest_that_repeats_a_key_is_unloadable_as_manifest(tmp_path: Path) -> None:
    body = canary_body(QUESTIONS)
    text = manifest_text(body, QUESTIONS)
    repeated = text.rstrip()[:-1] + ',\n  "size": 1\n}\n'
    write_canary(tmp_path, QUESTIONS, body=body, manifest=repeated)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST


def test_the_same_manifest_without_the_repeat_is_frozen(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)

    assert isinstance(presence(tmp_path), Frozen)


def test_a_manifest_that_cannot_be_decoded_is_unloadable_as_manifest(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "MANIFEST.json").write_bytes(b"\xff\xfe\x00 not utf-8")

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST


def test_a_set_whose_hash_is_not_the_manifests_is_unloadable_as_seal(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    edited = canary_file(tmp_path, "canary.jsonl")
    edited.write_text(edited.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.SEAL
    assert found.manifest is not None


def test_a_set_that_cannot_be_decoded_is_unloadable_as_seal(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").write_bytes(b"\xff\xfe\x00")

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.SEAL


def test_a_set_that_is_a_folder_is_unloadable_as_seal(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").unlink()
    canary_file(tmp_path, "canary.jsonl").mkdir()

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.SEAL


def test_two_equal_digests_are_unloadable_as_equal_text_naming_the_canary_itself(
    tmp_path: Path,
) -> None:
    digest = question_digest(QUESTIONS[0].question)
    write_canary(tmp_path, QUESTIONS, question_digests=sorted([digest, digest, "f" * 64]))

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.EQUAL_TEXT
    assert (found.other_set, found.count) == (OtherSet.ITSELF, 1)
    assert found.manifest is not None


@pytest.mark.parametrize(
    ("which", "expected"),
    [("golden", OtherSet.GOLDEN), ("trainset", OtherSet.TRAINSET)],
)
def test_a_digest_equal_to_another_sets_is_unloadable_as_equal_text_with_the_count(
    tmp_path: Path, which: str, expected: OtherSet
) -> None:
    write_canary(tmp_path, QUESTIONS)
    held = frozenset(question_digest(q.question) for q in QUESTIONS[:2])
    others = (
        OtherSets(golden=held, trainset=frozenset())
        if which == "golden"
        else OtherSets(golden=frozenset(), trainset=held)
    )

    found = presence(tmp_path, others)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.EQUAL_TEXT
    assert (found.other_set, found.count) == (expected, 2)


def test_a_repeat_inside_the_canary_is_named_before_a_clash_with_another_set(
    tmp_path: Path,
) -> None:
    digest = question_digest(QUESTIONS[0].question)
    write_canary(tmp_path, QUESTIONS, question_digests=sorted([digest, digest, "f" * 64]))

    found = presence(tmp_path, OtherSets(golden=frozenset({digest}), trainset=frozenset()))

    assert isinstance(found, Unloadable)
    assert found.other_set is OtherSet.ITSELF


def test_the_reasons_apply_in_order_manifest_then_seal_then_equal_text(tmp_path: Path) -> None:
    digest = question_digest(QUESTIONS[0].question)
    clash = sorted([digest, digest, "f" * 64])

    write_canary(tmp_path, QUESTIONS, split="held_out", question_digests=clash)
    canary_file(tmp_path, "canary.jsonl").write_text("changed\n", encoding="utf-8")
    assert _reason(presence(tmp_path)) is UnloadableReason.MANIFEST

    write_canary(tmp_path, QUESTIONS, question_digests=clash)
    canary_file(tmp_path, "canary.jsonl").write_text("changed\n", encoding="utf-8")
    assert _reason(presence(tmp_path)) is UnloadableReason.SEAL

    write_canary(tmp_path, QUESTIONS, question_digests=clash)
    assert _reason(presence(tmp_path)) is UnloadableReason.EQUAL_TEXT


def _reason(found: seal.CanaryPresence) -> UnloadableReason:
    assert isinstance(found, Unloadable)
    return found.reason


def test_digests_edited_by_hand_with_the_seal_kept_still_read_frozen(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS, question_digests=["a" * 64, "b" * 64, "c" * 64])

    assert isinstance(presence(tmp_path), Frozen)


def test_checking_a_canary_in_force_opens_no_line_of_the_set_as_a_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    garbage = "this is not a question line\n{also not\n"
    write_canary(tmp_path, QUESTIONS, body=garbage)

    def refuse(line: str, number: int) -> object:
        raise AssertionError("a line of canary.jsonl was parsed as a question")

    monkeypatch.setattr(seal, "parse_canary_line", refuse)

    assert isinstance(presence(tmp_path), Frozen)


def test_a_canary_manifest_is_refused_by_goldens_loader_as_the_wrong_split(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    text = canary_file(tmp_path, "MANIFEST.json").read_text(encoding="utf-8")

    with pytest.raises(GoldenSetIntegrityError, match="declares split 'canary', not 'held_out'"):
        _parse_manifest(text, topic=TOPIC)


def test_a_golden_manifest_is_never_read_by_the_canary_as_a_canary(tmp_path: Path) -> None:
    body = canary_body(QUESTIONS)
    golden = _render_manifest(
        GoldenManifest(
            sha256=hashlib.sha256(body.encode()).hexdigest(),
            version="2026-12-14",
            source="x",
            split="held_out",
            size=len(QUESTIONS),
        )
    )
    write_canary(tmp_path, QUESTIONS, body=body, manifest=golden)

    found = presence(tmp_path)

    assert isinstance(found, Unloadable)
    assert found.reason is UnloadableReason.MANIFEST
    assert found.manifest is None


def test_an_unloadable_state_carries_a_reason_a_set_and_a_count_and_never_text(
    tmp_path: Path,
) -> None:
    held = frozenset(question_digest(q.question) for q in QUESTIONS)
    write_canary(tmp_path, QUESTIONS)

    found = presence(tmp_path, OtherSets(golden=held, trainset=frozenset()))

    assert isinstance(found, Unloadable)
    shown = repr(found)
    for question in QUESTIONS:
        assert question.question not in shown
        assert question.reference_answer not in shown
        assert question.support not in shown


@pytest.mark.parametrize(
    ("reason", "has_manifest", "other_set", "count"),
    [
        (UnloadableReason.MANIFEST, True, None, None),
        (UnloadableReason.SEAL, False, None, None),
        (UnloadableReason.EQUAL_TEXT, True, None, None),
        (UnloadableReason.SEAL, True, OtherSet.GOLDEN, 1),
        (UnloadableReason.SEAL, True, None, 1),
        (UnloadableReason.EQUAL_TEXT, True, OtherSet.GOLDEN, 0),
    ],
    ids=[
        "manifest-with-a-manifest",
        "seal-without-one",
        "equal-text-without-a-set",
        "seal-with-a-set",
        "seal-with-a-count",
        "equal-text-without-a-count",
    ],
)
def test_an_unloadable_state_cannot_be_built_with_correlated_fields_out_of_step(
    tmp_path: Path,
    reason: UnloadableReason,
    has_manifest: bool,
    other_set: OtherSet | None,
    count: int | None,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    found = presence(tmp_path)
    assert isinstance(found, Frozen)

    with pytest.raises(ValueError, match="unloadable"):
        Unloadable(
            reason=reason,
            manifest=found.manifest if has_manifest else None,
            other_set=other_set,
            count=count,
        )


def test_the_digests_held_are_the_manifests_when_it_is_a_readable_canary_manifest(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)

    assert digests_held(LocalFSStore(tmp_path), TOPIC) == frozenset(
        question_digest(q.question) for q in QUESTIONS
    )


def test_the_digests_held_survive_a_broken_seal_because_only_the_manifest_is_read(
    tmp_path: Path,
) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "canary.jsonl").write_text("changed\n", encoding="utf-8")

    assert digests_held(LocalFSStore(tmp_path), TOPIC) == frozenset(
        question_digest(q.question) for q in QUESTIONS
    )


@pytest.mark.parametrize(
    "damage",
    [{"split": "held_out"}, {"manifest": "{"}],
    ids=["other-split", "not-json"],
)
def test_no_digests_are_held_without_a_readable_canary_manifest(
    tmp_path: Path, damage: dict[str, object]
) -> None:
    write_canary(tmp_path, QUESTIONS, **damage)

    assert digests_held(LocalFSStore(tmp_path), TOPIC) == frozenset()


def test_no_digests_are_held_by_a_set_without_its_manifest(tmp_path: Path) -> None:
    write_canary(tmp_path, QUESTIONS)
    canary_file(tmp_path, "MANIFEST.json").unlink()

    assert digests_held(LocalFSStore(tmp_path), TOPIC) == frozenset()


def test_no_digests_are_held_by_a_topic_with_no_canary(tmp_path: Path) -> None:
    assert digests_held(LocalFSStore(tmp_path), TOPIC) == frozenset()


def test_the_other_sets_held_are_the_normalised_digests_of_goldens_and_the_trainsets_questions(
    tmp_path: Path,
) -> None:
    datasets = tmp_path / TOPIC / ".knotica" / "datasets"
    datasets.mkdir(parents=True)
    (datasets / "golden.jsonl").write_text(qa_line("What did they drop?"), encoding="utf-8")
    (datasets / "qa.jsonl").write_text(
        qa_line("Why was it   dropped") + qa_line("Which year?"), encoding="utf-8"
    )

    held = other_sets_held(LocalFSStore(tmp_path), TOPIC)

    assert held.golden == frozenset({question_digest("what did they drop")})
    assert held.trainset == frozenset(
        {question_digest("Why was it dropped?"), question_digest("which year")}
    )


def test_a_topic_with_neither_golden_nor_trainset_holds_no_other_digests(tmp_path: Path) -> None:
    assert other_sets_held(LocalFSStore(tmp_path), TOPIC) == NO_OTHERS


def test_the_digest_type_is_the_one_the_records_package_defines() -> None:
    assert Digest is seal.Digest


# --- A link that leads out of the vault is a canary that cannot be loaded --------------------

#: The shapes of a hand-made link: the whole folder, and each of its two files.
LINKS = ("the folder", "the manifest", "the set")
LINK_TARGET_TEXT = "text of a file outside the vault"


def link_out_of_the_vault(root: Path, where: str, topic: str = TOPIC) -> None:
    """Make ``where`` of the topic's canary folder a link to a place outside ``root``."""
    outside = root.parent / f"outside-{root.name}"
    outside.mkdir()
    (outside / "canary.jsonl").write_text(LINK_TARGET_TEXT, encoding="utf-8")
    (outside / "MANIFEST.json").write_text(LINK_TARGET_TEXT, encoding="utf-8")
    folder = root / topic / ".knotica" / "canary"
    if where == "the folder":
        folder.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(outside, folder)
        return
    folder.mkdir(parents=True)
    name = "MANIFEST.json" if where == "the manifest" else "canary.jsonl"
    os.symlink(outside / name, folder / name)
    other = "canary.jsonl" if where == "the manifest" else "MANIFEST.json"
    (folder / other).write_text("text of a file inside the vault", encoding="utf-8")


@pytest.mark.parametrize("where", LINKS)
def test_a_link_out_of_the_vault_reads_as_a_canary_that_cannot_be_loaded(
    tmp_path: Path, where: str
) -> None:
    root = tmp_path / "vault"
    root.mkdir()
    link_out_of_the_vault(root, where)

    found = canary_in_force(LocalFSStore(root), TOPIC, NO_OTHERS)

    assert isinstance(found, Unloadable) and found.reason is UnloadableReason.MANIFEST


@pytest.mark.parametrize("where", LINKS)
def test_a_link_out_of_the_vault_holds_no_digests_and_its_target_is_never_read(
    tmp_path: Path, where: str
) -> None:
    root = tmp_path / "vault"
    root.mkdir()
    link_out_of_the_vault(root, where)
    store = LocalFSStore(root)

    assert digests_held(store, TOPIC) == frozenset()
    files = seal.read_canary_files(store, TOPIC)
    assert files is not None
    assert LINK_TARGET_TEXT not in (files.manifest, files.body)


@pytest.fixture
def linked_vault(template_vault: Path, request: pytest.FixtureRequest) -> Path:
    """A real vault whose topic's canary folder, or one of its files, is a link out of it."""
    link_out_of_the_vault(template_vault, request.param, topic="agentic-systems")
    return template_vault


WRITER_TOPIC = "agentic-systems"


@pytest.mark.parametrize("linked_vault", LINKS, indirect=True)
def test_curate_example_keeps_working_on_a_topic_whose_canary_is_a_link_out(
    linked_vault: Path,
) -> None:
    result = curate_example(
        LocalFSStore(linked_vault),
        linked_vault,
        WRITER_TOPIC,
        query="Which zqfresh index does the sketch keep?",
        answer="The sketch keeps its index in one file.",
        verdict="good",
        pages_used=(),
    )

    assert result["appended"] is True


@pytest.mark.parametrize("linked_vault", LINKS, indirect=True)
def test_the_trainset_bootstrap_keeps_working_on_a_topic_whose_canary_is_a_link_out(
    linked_vault: Path,
) -> None:
    pairs = [{"question": f"Which zqfresh index number {n}?", "answer": "One."} for n in (1, 2)]
    client = FakeLLMClient(
        Completion(text=json.dumps(pairs), usage=TokenUsage(input_tokens=10, output_tokens=50))
    )

    result = bootstrap_trainset(
        LocalFSStore(linked_vault),
        linked_vault,
        WRITER_TOPIC,
        client,
        "test-worker-snapshot",
        target_n=2,
        per_page=5,
    )

    assert result["appended"] == 2


@pytest.mark.parametrize("linked_vault", LINKS, indirect=True)
def test_the_golden_freeze_keeps_working_on_a_topic_whose_canary_is_a_link_out(
    linked_vault: Path,
) -> None:
    candidate: dict[str, Any] = {
        "question": "Where does the retrieval step of the sketch store its zqfresh index?",
        "reference_answer": "In one file.",
        "citations": ["smith2024"],
        "pages_used": ["agent-workflow-memory"],
    }

    with pytest.warns(GoldenSetFloorWarning):
        result = freeze(LocalFSStore(linked_vault), linked_vault, WRITER_TOPIC, [candidate])

    assert result.changed is True
