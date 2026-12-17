"""The canary's freeze (``knotica.evals.canary.freeze``): one commit, sealed by the digest signed.

The freeze is the one irreversible act of the canary's write side, so these tests run it over a
real temporary vault and compare what the vault holds before and after: its head, its tree and
its status. The order they hold is: a rerun commits nothing and only removes local files; a
refusal writes nothing; a freeze is one commit of exactly the two frozen files and the log, and
the local files go only after it. Every question, answer and quote here is invented.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.principal import Principal
from knotica.core.records import QARecord, body_sha256
from knotica.core.records.qa import question_digest
from knotica.core.scrub import scrub
from knotica.evals.canary import freeze as freeze_module
from knotica.evals.canary.freeze import (
    DigestDiffers,
    EqualTo,
    FewerAccepted,
    FreezeRefusal,
    FreezeRefusalReason,
    NoStagingFile,
    NotDisjoint,
    StagingUnparseable,
    UnknownDropIds,
    Unstorable,
    freeze,
    preview,
)
from knotica.evals.canary.load import load
from knotica.evals.canary.output import FreezeFinished, FreezePreview, Frozen, LocalFile
from knotica.evals.canary.seal import (
    CandidateId,
    CitationKey,
    CommitSha,
    Digest,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
    canary_id,
    canary_in_force,
    canary_manifest_path,
    canary_set_path,
    canary_state_path,
    other_sets_held,
    sheet_path,
    staging_path,
)
from knotica.evals.canary.seal import Frozen as FrozenCanaryState
from knotica.evals.canary.signing import Provenance, StoredAt, generated, summarise
from knotica.evals.canary.staging import (
    Accepted,
    Candidate,
    Dropped,
    StagingFile,
    render_staging,
    write_files,
)
from knotica.evals.canary.summary import ModelName, ModelPair, PrincipalId, PrincipalRef
from knotica.evals.golden.contract import golden_dataset_path
from knotica.store import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

TOPIC = "memory-core"
PERSON = Principal("human", "a-freezer", "cli")
TODAY = date(2026, 3, 4)
SHEET = "a review sheet, invented\n"
ZERO = Digest("0" * 64)
SECRET = "AKIAABCDEFGHIJKLMNOP"  # shaped like an access key id; invented, grants nothing
CORPUS = CommitSha("0123456789abcdef0123456789abcdef01234567")
KNOTICA_DIR = f"{TOPIC}/.knotica"


# --- Builders ---------------------------------------------------------------------------------


def a_candidate(
    number: int,
    *,
    question: str | None = None,
    answer: str | None = None,
    verdict: Accepted | Dropped | None = None,
) -> Candidate:
    question = (
        question or f"Which ferry timetable did the harbour office publish for season {number}?"
    )
    answer = answer or f"The harbour office published timetable {number} for the ferry."
    return Candidate(
        candidate_id=canary_id(question, answer),
        question=question,
        reference_answer=answer,
        support=f"timetable {number} was published",
        citation_key=CitationKey(f"harbour2024-s{number:02d}"),
        verdict=Accepted() if verdict is None else verdict,
        flags=frozenset({Flag.COPIED_WORDING}) if number == 1 else frozenset(),
    )


def a_staging(*candidates: Candidate, size: int = 2) -> StagingFile:
    return StagingFile(
        principal=PrincipalRef(kind="human", id=PrincipalId("a-generator")),
        corpus_ref=CORPUS,
        seed=Seed("00112233445566778899aabbccddeeff"),
        seed_drawn=True,
        size=size,
        models=ModelPair(generator=ModelName("model-a"), reviewer=ModelName("model-a")),
        stopped_by=StoppedBy.TARGET,
        spent_usd=0.25,
        excluded_documents=(),
        excluded_in_force=None,
        scrubbed=0,
        candidates=candidates,
    )


def provenance_of(staging: StagingFile) -> Provenance:
    someone = PrincipalRef(kind="human", id=PrincipalId("someone"))
    return {
        c.citation_key: StoredAt(principal=someone, date=date(2026, 1, 2))
        for c in staging.candidates
    }


@dataclass
class Case:
    """A vault with a staging file and the arguments every call of the freeze takes."""

    vault: Path
    store: LocalFSStore
    staging: StagingFile
    drops: tuple[CandidateId, ...] = ()

    def digest(self) -> Digest:
        shown = preview(self.store, TOPIC, self.drops, provenance_of(self.staging))
        assert isinstance(shown, FreezePreview)
        return shown.summary.digest

    def freeze(
        self, confirmed: Digest | None = None, *, principal: Principal = PERSON
    ) -> Frozen | FreezeFinished | FreezeRefusal:
        return freeze(
            self.store,
            self.vault,
            TOPIC,
            confirmed=self.digest() if confirmed is None else confirmed,
            drops=self.drops,
            provenance=provenance_of(self.staging),
            principal=principal,
            today=TODAY,
        )


def stage(vault: Path, *candidates: Candidate, size: int = 2) -> Case:
    store = LocalFSStore(vault)
    staging = a_staging(*candidates, size=size)
    write_files(store, TOPIC, render_staging(staging), SHEET)
    return Case(vault=vault, store=store, staging=staging)


def two_candidates(vault: Path, first: int = 1) -> Case:
    return stage(vault, a_candidate(first), a_candidate(first + 1), a_candidate(first + 2))


def qa_line(question: str) -> str:
    record = QARecord(
        id="qa-invented",
        topic=TOPIC,
        created="2026-01-01T00:00:00+00:00",
        query=question,
        pages_used=(),
        answer="an invented answer",
        citations=(),
        verdict="good",
        corrected_answer=None,
        source="curate_example",
        model="unknown",
    )
    return record.to_json_line() + "\n"


def put(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit_all(vault: Path, message: str) -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", message)


def at_head(vault: Path, relative: str) -> str:
    return run_git(vault, "show", f"HEAD:{relative}")


def tree_id(vault: Path, relative: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(vault), "rev-parse", f"HEAD:{relative}"],
        capture_output=True,
        text=True,
        env=os.environ,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def vault_state(vault: Path) -> dict[str, object]:
    """Everything a refusal must leave as it was: head, tree, status and the two local files."""
    local = {name: (vault / name) for name in (staging_path(TOPIC), sheet_path(TOPIC))}
    return {
        "head": git_head_sha(vault),
        "tree": run_git(vault, "rev-parse", "HEAD^{tree}").strip(),
        "status": git_status_porcelain(vault),
        "local": {
            name: path.read_bytes() if path.exists() else None for name, path in local.items()
        },
    }


def changed_paths(vault: Path, before: str) -> list[str]:
    return sorted(run_git(vault, "diff", "--name-only", before, "HEAD").split())


@pytest.fixture(autouse=True)
def _blind_git(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


# --- The preview ------------------------------------------------------------------------------


def test_the_preview_is_the_summary_a_person_signs_and_writes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    before = vault_state(vault)

    shown = preview(case.store, TOPIC, (), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview)
    assert shown.topic == TOPIC
    assert shown.summary == summarise(case.staging, (), provenance_of(case.staging), scrub)
    assert shown.drops == ()
    assert vault_state(vault) == before


def test_the_preview_repeats_the_drops_it_was_given_once_each_in_the_order_given(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    second, third = case.staging.candidates[1].candidate_id, case.staging.candidates[2].candidate_id

    shown = preview(case.store, TOPIC, (third, second, third), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview)
    assert shown.drops == (third, second)
    assert shown.summary.by_reason[DropReason.PERSON] == 2


def test_the_preview_of_nothing_staged_a_wrong_drop_and_an_unstorable_set_are_refusals(
    vault: Path,
) -> None:
    nothing = preview(LocalFSStore(vault), TOPIC, (), {})
    case = stage(
        vault,
        a_candidate(1, question="Which ferry timetable applies?", answer="The first one."),
        a_candidate(2, question="Which ferry timetable applies?", answer="The second one."),
    )
    unknown = CandidateId("canary-0000000000000000")

    refused = preview(case.store, TOPIC, (unknown,), provenance_of(case.staging))
    unstorable = preview(case.store, TOPIC, (), provenance_of(case.staging))

    assert nothing == NoStagingFile()
    assert refused == UnknownDropIds(ids=(unknown,))
    assert unstorable == Unstorable(rescrubbed=False, repeated_questions=1, repeated_ids=0)


# --- The freeze: one commit ------------------------------------------------------------------


def test_the_freeze_is_one_commit_of_the_two_files_and_the_log_with_the_operation(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    digest = case.digest()
    before, count = git_head_sha(vault), git_commit_count(vault)

    done = case.freeze()

    assert isinstance(done, Frozen)
    assert git_commit_count(vault) == count + 1
    assert changed_paths(vault, before) == sorted(
        [canary_set_path(TOPIC), canary_manifest_path(TOPIC), "log.md", ".knotica/format.json"]
    )
    assert done.commit == git_head_sha(vault)
    assert done.n_frozen == 2
    assert done.replaced_sha256 is None
    assert done.removed == (LocalFile.STAGING, LocalFile.SHEET)
    trailers = run_git(vault, "log", "-1", "--format=%B").splitlines()
    assert "Knotica-Operation: canary-freeze" in trailers
    assert (done.manifest.sha256, done.manifest.size) == (digest, 2)


def test_the_commit_subject_and_the_log_entry_name_the_topic_the_size_and_the_digest_only(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    digest = case.digest()

    case.freeze()

    subject = run_git(vault, "log", "-1", "--format=%s").strip()
    entry = at_head(vault, "log.md")[:600]
    assert TOPIC in subject and digest in subject and "2 questions" in subject
    assert TOPIC in entry and digest in entry and "2 questions" in entry
    texts = [
        text
        for c in case.staging.candidates
        for text in (c.question, c.reference_answer, c.support)
    ]
    message = run_git(vault, "log", "-1", "--format=%B")
    assert not any(text in message or text in at_head(vault, "log.md") for text in texts)


def test_the_manifest_is_sealed_by_the_digest_signed_and_the_set_loads_as_frozen(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    digest = case.digest()
    summary = summarise(case.staging, (), provenance_of(case.staging), scrub)

    case.freeze()

    body = at_head(vault, canary_set_path(TOPIC))
    manifest = json.loads(at_head(vault, canary_manifest_path(TOPIC)))
    others = other_sets_held(case.store, TOPIC)
    loaded = load(case.store, TOPIC, others)
    in_force = canary_in_force(case.store, TOPIC, others)
    assert manifest["sha256"] == digest == body_sha256(body)
    assert (manifest["split"], manifest["source"], manifest["version"], manifest["size"]) == (
        "canary",
        "canary-generation",
        "2026-03-04",
        2,
    )
    assert manifest["question_digests"] == sorted(
        question_digest(json.loads(line)["question"]) for line in body.splitlines()
    )
    assert manifest["generated"] == json.loads(json.dumps(generated(summary)))
    assert manifest["generated"]["flags"] == {
        flag.value: int(flag is Flag.COPIED_WORDING) for flag in Flag
    }
    assert [q.id for q in loaded.questions] == [
        json.loads(line)["id"] for line in body.splitlines()
    ]
    assert isinstance(in_force, FrozenCanaryState)
    assert in_force.manifest.sha256 == digest


def test_every_id_and_digest_comes_from_the_text_the_writer_stored_after_its_scrub(
    vault: Path,
) -> None:
    case = stage(
        vault,
        a_candidate(1, answer=f"The key is {SECRET} for the ferry."),
        a_candidate(2),
        a_candidate(3),
    )
    digest = case.digest()
    staged_id = case.staging.candidates[0].candidate_id

    case.freeze()

    lines = [json.loads(line) for line in at_head(vault, canary_set_path(TOPIC)).splitlines()]
    manifest = json.loads(at_head(vault, canary_manifest_path(TOPIC)))
    assert SECRET not in at_head(vault, canary_set_path(TOPIC))
    assert lines[0]["id"] != staged_id
    assert [line["id"] for line in lines] == [
        canary_id(line["question"], line["reference_answer"]) for line in lines
    ]
    assert manifest["sha256"] == digest == body_sha256(at_head(vault, canary_set_path(TOPIC)))
    assert len(load(case.store, TOPIC, other_sets_held(case.store, TOPIC)).questions) == 2


def test_a_person_s_drop_of_a_member_changes_what_is_frozen_and_the_next_candidate_takes_its_place(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    first = case.staging.candidates[0]
    case.drops = (first.candidate_id,)

    done = case.freeze()

    frozen = [
        json.loads(line)["id"] for line in at_head(vault, canary_set_path(TOPIC)).splitlines()
    ]
    assert isinstance(done, Frozen)
    assert first.candidate_id not in frozen
    assert frozen == [c.candidate_id for c in case.staging.candidates[1:]]
    assert (
        json.loads(at_head(vault, canary_manifest_path(TOPIC)))["generated"]["by_reason"]["person"]
        == 1
    )


def test_no_baseline_probe_fires_and_no_other_file_of_the_vault_changes(vault: Path) -> None:
    case = two_candidates(vault)
    put(vault, f"{KNOTICA_DIR}/metrics.jsonl", '{"scalar": 0.5}\n')
    commit_all(vault, "a metrics line")
    metrics = tree_id(vault, f"{KNOTICA_DIR}/metrics.jsonl")

    case.freeze()

    assert tree_id(vault, f"{KNOTICA_DIR}/metrics.jsonl") == metrics
    assert git_commit_count(vault) == 3 and "baseline" not in run_git(
        vault, "log", "-1", "--format=%s"
    )
    assert not (vault / f"{KNOTICA_DIR}/loop-state.json").exists()


# --- The local files go after the commit, and a rerun finishes the removal --------------------


def test_the_local_files_are_removed_only_after_the_commit(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = two_candidates(vault)
    seen: dict[str, object] = {}
    remove = freeze_module.remove_files

    def removing(store: LocalFSStore, topic: str) -> tuple[LocalFile, ...]:
        seen["committed"] = tree_id(vault, canary_set_path(TOPIC)) is not None
        seen["present"] = (vault / staging_path(TOPIC)).exists()
        return remove(store, topic)

    monkeypatch.setattr(freeze_module, "remove_files", removing)

    case.freeze()

    assert seen == {"committed": True, "present": True}
    assert not (vault / staging_path(TOPIC)).exists() and not (vault / sheet_path(TOPIC)).exists()


CHILD = """
import os, sys
from datetime import date
from pathlib import Path
from knotica.core.principal import Principal
from knotica.evals.canary import freeze
from knotica.evals.canary.seal import Digest
from knotica.evals.canary.signing import StoredAt
from knotica.evals.canary.staging import read_staging
from knotica.evals.canary.summary import PrincipalId, PrincipalRef
from knotica.store import LocalFSStore

root, topic, digest = sys.argv[1:4]
store = LocalFSStore(Path(root))
staging = read_staging(store, topic)
someone = PrincipalRef(kind="human", id=PrincipalId("someone"))
provenance = {c.citation_key: StoredAt(principal=someone, date=date(2026, 1, 2)) for c in staging.candidates}


def stop(*_args, **_kwargs):
    os._exit(75)


freeze.remove_files = stop
freeze.freeze(
    store, root, topic, confirmed=Digest(digest), drops=(), provenance=provenance,
    principal=Principal("human", "a-freezer", "cli"), today=date(2026, 3, 4),
)
"""


def test_a_process_killed_between_the_commit_and_the_removal_is_finished_by_a_rerun(
    vault: Path,
) -> None:
    case = two_candidates(vault)
    digest = case.digest()
    before = git_commit_count(vault)

    killed = subprocess.run(
        [sys.executable, "-c", CHILD, str(vault), TOPIC, digest],
        capture_output=True,
        text=True,
        env=os.environ,
    )

    assert killed.returncode == 75, killed.stderr[-300:]
    assert git_commit_count(vault) == before + 1
    assert (vault / staging_path(TOPIC)).exists() and (vault / sheet_path(TOPIC)).exists()
    committed = git_head_sha(vault)

    again = case.freeze(digest)

    assert isinstance(again, FreezeFinished)
    assert (again.manifest.sha256, again.manifest.size) == (digest, 2)
    assert again.removed == (LocalFile.STAGING, LocalFile.SHEET)
    assert git_head_sha(vault) == committed
    assert not (vault / staging_path(TOPIC)).exists() and not (vault / sheet_path(TOPIC)).exists()


def test_a_rerun_after_the_files_are_gone_commits_nothing_and_removes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    digest = case.digest()
    case.freeze()
    head = git_head_sha(vault)

    again = case.freeze(digest)

    assert isinstance(again, FreezeFinished)
    assert again.removed == ()
    assert git_head_sha(vault) == head


def test_a_rerun_with_a_new_staged_set_is_refused_and_removes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    signed = case.digest()
    case.freeze()
    newer = two_candidates(vault, first=11)
    before = vault_state(vault)

    refused = newer.freeze(signed)

    assert refused == DigestDiffers(confirmed=signed, staged=newer.digest())
    assert vault_state(vault) == before


# --- Refusals write nothing --------------------------------------------------------------------


def test_a_digest_that_differs_is_refused_naming_both_and_writes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    staged, wrong = case.digest(), ZERO
    before = vault_state(vault)

    refused = case.freeze(wrong)

    assert refused == DigestDiffers(confirmed=wrong, staged=staged)
    assert refused.reason is FreezeRefusalReason.DIGEST_DIFFERS
    assert vault_state(vault) == before


def test_no_staging_file_is_refused_and_writes_nothing(vault: Path) -> None:
    case = Case(vault=vault, store=LocalFSStore(vault), staging=a_staging())
    before = vault_state(vault)

    refused = case.freeze(ZERO)

    assert refused == NoStagingFile()
    assert vault_state(vault) == before


def test_a_staging_file_that_does_not_parse_is_refused_by_its_line_and_writes_nothing(
    vault: Path,
) -> None:
    put(vault, staging_path(TOPIC), "not json, an invented line\n")
    case = Case(vault=vault, store=LocalFSStore(vault), staging=a_staging())
    before = vault_state(vault)

    refused = case.freeze(ZERO)

    assert refused == StagingUnparseable(line=1)
    assert vault_state(vault) == before


def test_a_drop_that_names_no_candidate_is_refused_and_writes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    signed = case.digest()
    case.drops = (CandidateId("canary-0000000000000000"),)
    before = vault_state(vault)

    refused = case.freeze(signed)

    assert refused == UnknownDropIds(ids=(CandidateId("canary-0000000000000000"),))
    assert vault_state(vault) == before


def test_fewer_accepted_candidates_than_the_size_is_refused_and_writes_nothing(vault: Path) -> None:
    case = stage(vault, a_candidate(1), a_candidate(2, verdict=Dropped(DropReason.TRIVIAL)))
    before = vault_state(vault)

    refused = case.freeze()

    assert refused == FewerAccepted(accepted=1, size=2)
    assert vault_state(vault) == before


def test_a_drop_that_leaves_fewer_than_the_size_is_refused_and_writes_nothing(vault: Path) -> None:
    case = two_candidates(vault)
    case.drops = (case.staging.candidates[0].candidate_id, case.staging.candidates[1].candidate_id)
    before = vault_state(vault)

    refused = case.freeze()

    assert refused == FewerAccepted(accepted=1, size=2)
    assert vault_state(vault) == before


def test_a_set_that_cannot_be_stored_as_signed_is_refused_and_writes_nothing(vault: Path) -> None:
    repeated = "Which ferry timetable applies in the harbour?"
    case = stage(
        vault,
        a_candidate(1, question=repeated, answer="The first timetable."),
        a_candidate(2, question=repeated, answer="The second timetable."),
    )
    before = vault_state(vault)

    refused = case.freeze(ZERO)

    assert refused == Unstorable(rescrubbed=False, repeated_questions=1, repeated_ids=0)
    assert refused.reason is FreezeRefusalReason.UNSTORABLE_SET
    assert vault_state(vault) == before


def test_two_questions_equal_up_to_case_are_refused_as_repeating_one_another(vault: Path) -> None:
    case = stage(
        vault,
        a_candidate(1, question="Which ferry timetable applies in the harbour?"),
        a_candidate(2, question="WHICH ferry timetable applies in the HARBOUR?"),
    )
    before = vault_state(vault)

    refused = case.freeze()

    assert refused == NotDisjoint(equal_to=EqualTo.ITSELF, count=1)
    assert vault_state(vault) == before


@pytest.mark.parametrize(
    ("equal_to", "where", "write"),
    [
        (EqualTo.GOLDEN, golden_dataset_path(TOPIC), qa_line),
        (EqualTo.TRAINSET, qa_dataset_path(TOPIC), qa_line),
    ],
)
def test_a_staged_question_equal_to_golden_or_the_trainset_is_refused_by_set_and_count(
    vault: Path, equal_to: EqualTo, where: str, write: Callable[[str], str]
) -> None:
    case = two_candidates(vault)
    put(vault, where, write("which FERRY timetable did the harbour office publish for season 1"))
    before = vault_state(vault)

    refused = case.freeze()

    assert refused == NotDisjoint(equal_to=equal_to, count=1)
    assert refused.reason is FreezeRefusalReason.DISJOINTNESS
    assert vault_state(vault) == before


def test_a_replacement_holding_a_question_of_the_canary_in_force_is_refused(vault: Path) -> None:
    two_candidates(vault).freeze()
    replacement = stage(
        vault,
        a_candidate(
            1, question="WHICH ferry timetable did the harbour office publish for season 1"
        ),
        a_candidate(12),
        a_candidate(13),
    )
    before = vault_state(vault)

    refused = replacement.freeze()

    assert refused == NotDisjoint(equal_to=EqualTo.CANARY_IN_FORCE, count=1)
    assert vault_state(vault) == before


def test_no_refusal_carries_a_question_an_answer_or_a_quote(vault: Path) -> None:
    case = two_candidates(vault)
    put(vault, golden_dataset_path(TOPIC), qa_line(case.staging.candidates[0].question))
    texts = [
        text
        for c in case.staging.candidates
        for text in (c.question, c.reference_answer, c.support)
    ]

    refusals = [case.freeze(), case.freeze(Digest("1" * 64))]

    assert all(isinstance(refused, FreezeRefusal) for refused in refusals)
    assert not any(text in repr(refused) for refused in refusals for text in texts)


# --- A principal that is not a person ----------------------------------------------------------


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_the_writer_refuses_a_principal_that_is_not_a_person_and_nothing_is_written(
    vault: Path, kind: Any
) -> None:
    case = two_candidates(vault)
    digest = case.digest()
    before = vault_state(vault)

    with pytest.raises(KnoticaError) as refused:
        case.freeze(digest, principal=Principal(kind, "a-declared-in-this-test", "cli"))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert vault_state(vault) == before


# --- Replacing a canary -----------------------------------------------------------------------


UNTOUCHED = (
    f"{KNOTICA_DIR}/canary/readings",
    f"{KNOTICA_DIR}/canary/measurements",
    canary_state_path(TOPIC),
    f"{KNOTICA_DIR}/loop-state.json",
    f"{KNOTICA_DIR}/metrics.jsonl",
    f"{KNOTICA_DIR}/noise",
    f"{KNOTICA_DIR}/datasets",
    qa_dataset_path(TOPIC),
)


def test_replacing_a_canary_changes_its_two_files_and_the_log_and_no_other_file(
    vault: Path,
) -> None:
    first = two_candidates(vault)
    old = first.digest()
    first.freeze()
    for relative, text in {
        f"{KNOTICA_DIR}/canary/readings/r1.json": "{}\n",
        f"{KNOTICA_DIR}/canary/measurements/m1.json": "{}\n",
        canary_state_path(TOPIC): "{}\n",
        f"{KNOTICA_DIR}/loop-state.json": "{}\n",
        f"{KNOTICA_DIR}/metrics.jsonl": '{"scalar": 0.5}\n',
        f"{KNOTICA_DIR}/noise/n1.json": "{}\n",
        golden_dataset_path(TOPIC): qa_line("An invented golden question about quays?"),
        qa_dataset_path(TOPIC): qa_line("An invented trainset question about piers?"),
    }.items():
        put(vault, relative, text)
    commit_all(vault, "readings, state and the other sets")
    kept = {relative: tree_id(vault, relative) for relative in UNTOUCHED}
    before = git_head_sha(vault)
    second = two_candidates(vault, first=11)

    signed = second.digest()

    done = second.freeze()

    assert isinstance(done, Frozen)
    assert done.replaced_sha256 == old
    assert done.manifest.sha256 == signed != old
    assert changed_paths(vault, before) == sorted(
        [canary_set_path(TOPIC), canary_manifest_path(TOPIC), "log.md"]
    )
    assert {relative: tree_id(vault, relative) for relative in UNTOUCHED} == kept
    assert None not in kept.values()
    loaded = load(second.store, TOPIC, other_sets_held(second.store, TOPIC))
    assert [q.citation_key for q in loaded.questions] == ["harbour2024-s11", "harbour2024-s12"]
