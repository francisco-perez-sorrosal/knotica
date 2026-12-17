"""Behavior of ``knotica.core.operations.record_noise``: one commit, one immutable record.

The operation writes a finished measurement at the path the record names, on the live
vault's default branch, in one transaction. It never rewrites a record, and it touches
no other machine file of the topic.
"""

from pathlib import Path

import pytest

from knotica.core.noise_stats import IndependenceCheck
from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations import record_noise as record_noise_module
from knotica.core.operations.record_noise import record_noise
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement, NoiseQuestion, NoiseRun, NoiseScore
from knotica.core.transaction import VaultTransaction
from knotica.store.local import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
METER = Principal("agent", "noise-meter", "cli")
FIRST_ID = "20261207T232627Z-1a2b3c4d"
SECOND_ID = "20261208T101500Z-5e6f7a8b"


def measurement(
    measurement_id: str = FIRST_ID, *, topic: str = TOPIC, answer: str = "a"
) -> NoiseMeasurement:
    score = NoiseScore(qa_accuracy=1.0, citation_validity=1.0, quality=0.9, answer=answer)
    question = NoiseQuestion(
        id="golden-0001",
        scores=(score, score),
        flip_rate=0.0,
        accuracy_flip_rate=0.0,
        citation_flip_rate=0.0,
        answer_change_rate=0.0,
        regrade_flip_rate=0.0,
        variance_share=None,
    )
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=topic,
        corpus_ref="git:0123456789abcdef0123456789abcdef01234567",
        harness_version="h-1",
        golden_manifest_sha="f" * 64,
        questions=1,
        repeats_asked=2,
        repeats=2,
        stopped_reason=None,
        runs=(NoiseRun(scalar=0.9, cost_usd=1.0), NoiseRun(scalar=0.91, cost_usd=1.5)),
        per_question=(question,),
        mean_scalar=0.905,
        pooled_spread=0.0,
        spread_of_runs=0.007,
        independence_check=IndependenceCheck.PASSED,
        spread=0.0,
        flip_rate=0.0,
        cost_usd=2.5,
    )


def write(vault: Path, record: NoiseMeasurement, principal: Principal = OWNER):
    return record_noise(LocalFSStore(vault), vault, record, principal=principal)


def head_files(vault: Path) -> set[str]:
    listing = run_git(vault, "show", "--name-only", "--format=", "HEAD")
    return {line.strip() for line in listing.splitlines() if line.strip()}


def test_a_record_lands_at_its_own_path_in_one_commit(template_vault):
    record = measurement()
    commits_before = git_commit_count(template_vault)

    result = write(template_vault, record)

    assert result["path"] == record.record_path
    assert result["changed"] is True
    assert result["commit_sha"] == git_head_sha(template_vault)
    assert git_commit_count(template_vault) == commits_before + 1
    stored = (template_vault / record.record_path).read_text(encoding="utf-8")
    assert NoiseMeasurement.from_json(stored) == record
    assert git_status_porcelain(template_vault) == ""


def test_the_commit_changes_the_record_and_the_activity_log_and_nothing_else(template_vault):
    record = measurement()

    write(template_vault, record)

    assert head_files(template_vault) == {record.record_path, "log.md", ".knotica/format.json"}


def test_the_commit_carries_the_four_trailers_with_the_declared_principal(template_vault):
    write(template_vault, measurement(), METER)

    recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))

    assert recorded is not None
    assert recorded.principal == METER
    assert recorded.operation.trailer == "noise-record"
    assert recorded.operation.cls == "record"


def test_the_commit_subject_names_the_operation_the_topic_and_the_measurement(template_vault):
    write(template_vault, measurement())

    subject = run_git(template_vault, "log", "-1", "--format=%s").strip()

    assert subject.startswith(f"knotica(noise_record): {TOPIC}")
    assert FIRST_ID in subject


def test_a_second_write_to_the_same_path_is_refused_and_the_first_blob_is_unchanged(
    template_vault,
):
    first = measurement()
    write(template_vault, first)
    blob_before = run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}")
    head_before = git_head_sha(template_vault)

    refused = write(template_vault, measurement(answer="a different answer"))

    assert refused["error"]["code"] == "INVALID_ARGUMENT"
    assert first.record_path in refused["error"]["message"]
    assert run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}") == blob_before
    assert git_head_sha(template_vault) == head_before
    assert git_status_porcelain(template_vault) == ""


def test_an_identical_second_write_is_also_refused_not_taken_for_a_no_op(template_vault):
    write(template_vault, measurement())

    refused = write(template_vault, measurement())

    assert refused["error"]["code"] == "INVALID_ARGUMENT"


def test_a_later_measurement_gets_its_own_file_and_leaves_the_first_alone(template_vault):
    first, second = measurement(), measurement(SECOND_ID)
    write(template_vault, first)
    first_blob = run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}")

    write(template_vault, second)

    assert first.record_path != second.record_path
    assert run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}") == first_blob
    assert head_files(template_vault) == {second.record_path, "log.md"}


def test_the_metrics_history_the_manifests_and_the_loop_state_are_never_written(template_vault):
    machine_files = [
        path
        for path in (template_vault / TOPIC / ".knotica").rglob("*")
        if path.is_file() and "noise" not in path.parts
    ]
    before = {path: path.read_bytes() for path in machine_files}

    write(template_vault, measurement())

    assert {path: path.read_bytes() for path in machine_files} == before
    assert head_files(template_vault) == {
        measurement().record_path,
        "log.md",
        ".knotica/format.json",
    }


def test_a_topic_that_is_not_a_bare_folder_name_is_refused_before_anything_is_written(
    template_vault,
):
    head_before = git_head_sha(template_vault)

    refused = write(template_vault, measurement(topic="../escape"))

    assert refused["error"]["code"] == "INVALID_ARGUMENT"
    assert git_head_sha(template_vault) == head_before


def test_a_topic_the_vault_does_not_hold_is_refused_as_not_found_before_anything_is_written(
    template_vault,
):
    head_before = git_head_sha(template_vault)
    record = measurement(topic="no-such-topic")

    refused = write(template_vault, record)

    assert refused["error"]["code"] == "TOPIC_NOT_FOUND"
    assert "no-such-topic" in refused["error"]["message"]
    assert git_head_sha(template_vault) == head_before
    assert not (template_vault / record.record_path).exists()
    assert not (template_vault / "no-such-topic").exists()


def test_exactly_one_transaction_is_opened_per_record(template_vault, monkeypatch):
    opened: list[object] = []

    class CountingTransaction(VaultTransaction):
        def __init__(self, *args, **kwargs):
            opened.append(args[2])
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(record_noise_module, "VaultTransaction", CountingTransaction)

    write(template_vault, measurement())

    assert [operation.trailer for operation in opened] == ["noise-record"]


@pytest.mark.parametrize("principal", [OWNER, METER], ids=["a person", "an agent"])
def test_a_record_is_not_an_instrument_commit_so_any_kind_of_principal_may_write_it(
    template_vault, principal
):
    result = write(template_vault, measurement(), principal)

    assert "error" not in result
