"""Behavior of ``knotica.core.canary_looks``: the one reader of the looks a canary has taken.

A look is a canary evaluation, or one repeat of a canary measurement, that made a request;
it is counted per canary set, so a new freeze restarts the count. The reader skips a record
it cannot read, with a warning that names the path and quotes nothing of the file.
"""

import logging
from pathlib import Path

import pytest

from knotica.core.canary_looks import (
    ScoredLook,
    looks_taken,
    newest_scored_look,
    next_look,
    read_measurements,
    read_measurements_at,
    read_readings,
    read_readings_at,
)
from knotica.core.records.canary import (
    CanaryReading,
    LookModels,
    LookOutcome,
    ModelTokens,
    UnscoredReading,
)
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.core.vcs import VaultVcs
from knotica.store.local import LocalFSStore
from support.vault import run_git
from test_canary_measurement_record import (
    interrupted_at_the_first,
    measurement,
    stopped_after_one,
)
from test_canary_records import MANIFEST_SHA, reading

TOPIC = "agentic-systems"
OTHER_SET = "1" * 64
EARLY = "20261201T090000Z-00000001"
MIDDLE = "20261205T090000Z-00000002"
LATE = "20261210T090000Z-00000003"
LATEST = "20261214T090000Z-00000004"
READINGS = f"{TOPIC}/.knotica/canary/readings"
MEASUREMENTS = f"{TOPIC}/.knotica/canary/measurements"


def stored(root: Path, folder: str, name: str, text: str) -> None:
    target = root / folder / f"{name}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def keep_reading(root: Path, record: CanaryReading) -> None:
    stored(root, READINGS, record.reading_id, record.to_json())


def keep_measurement(root: Path, record: CanaryMeasurement) -> None:
    stored(root, MEASUREMENTS, record.measurement_id, record.to_json())


@pytest.fixture
def store(tmp_path: Path) -> LocalFSStore:
    (tmp_path / TOPIC).mkdir()
    return LocalFSStore(tmp_path)


# ---------------------------------------------------------------------------
# Reading the folders
# ---------------------------------------------------------------------------


def test_a_topic_with_no_looks_reads_as_none(store: LocalFSStore) -> None:
    assert read_readings(store, TOPIC) == ()
    assert read_measurements(store, TOPIC) == ()


def test_readings_come_back_oldest_first(tmp_path: Path, store: LocalFSStore) -> None:
    for reading_id in (LATE, EARLY, MIDDLE):
        keep_reading(tmp_path, reading(reading_id=reading_id))

    assert [r.reading_id for r in read_readings(store, TOPIC)] == [EARLY, MIDDLE, LATE]


def test_measurements_come_back_oldest_first(tmp_path: Path, store: LocalFSStore) -> None:
    for measurement_id in (LATE, EARLY):
        keep_measurement(tmp_path, measurement(measurement_id=measurement_id))

    assert [m.measurement_id for m in read_measurements(store, TOPIC)] == [EARLY, LATE]


def test_an_unreadable_reading_is_skipped_with_a_warning_that_names_the_path_only(
    tmp_path: Path, store: LocalFSStore, caplog: pytest.LogCaptureFixture
) -> None:
    keep_reading(tmp_path, reading(reading_id=EARLY))
    stored(tmp_path, READINGS, MIDDLE, '{"reading_id": "what is the third paragraph about?"}')

    with caplog.at_level(logging.WARNING):
        found = read_readings(store, TOPIC)

    assert [r.reading_id for r in found] == [EARLY]
    assert f"{READINGS}/{MIDDLE}.json" in caplog.text
    assert "third paragraph" not in caplog.text


def test_a_record_that_is_not_the_one_its_file_names_is_skipped(
    tmp_path: Path, store: LocalFSStore
) -> None:
    keep_reading(tmp_path, reading(reading_id=EARLY))
    stored(tmp_path, READINGS, MIDDLE, reading(reading_id=LATE).to_json())
    stored(tmp_path, READINGS, "other", reading(reading_id=MIDDLE, topic="elsewhere").to_json())

    assert [r.reading_id for r in read_readings(store, TOPIC)] == [EARLY]


def test_a_file_that_is_not_json_by_name_is_ignored(tmp_path: Path, store: LocalFSStore) -> None:
    keep_reading(tmp_path, reading(reading_id=EARLY))
    (tmp_path / READINGS / "notes.txt").write_text("not a record", encoding="utf-8")

    assert len(read_readings(store, TOPIC)) == 1


def test_a_measurement_of_another_topic_is_skipped(tmp_path: Path, store: LocalFSStore) -> None:
    keep_measurement(tmp_path, measurement(measurement_id=EARLY))
    stored(
        tmp_path,
        MEASUREMENTS,
        MIDDLE,
        measurement(measurement_id=MIDDLE, topic="elsewhere").to_json(),
    )

    assert [m.measurement_id for m in read_measurements(store, TOPIC)] == [EARLY]


# ---------------------------------------------------------------------------
# Reading what a commit holds, not the working tree
# ---------------------------------------------------------------------------


def commit_record(vault: Path, folder: str, name: str, text: str) -> None:
    stored(vault, folder, name, text)
    run_git(vault, "add", f"{folder}/{name}.json")
    run_git(vault, "commit", "-q", "-m", f"keep {name}")


def test_a_record_the_commit_holds_is_read_after_its_file_is_deleted_from_the_working_tree(
    template_vault: Path,
) -> None:
    commit_record(template_vault, READINGS, EARLY, reading(reading_id=EARLY).to_json())
    commit_record(template_vault, MEASUREMENTS, LATE, measurement(measurement_id=LATE).to_json())
    (template_vault / READINGS / f"{EARLY}.json").unlink()
    (template_vault / MEASUREMENTS / f"{LATE}.json").unlink()
    vcs = VaultVcs(template_vault)

    assert read_readings(LocalFSStore(template_vault), TOPIC) == ()
    assert [r.reading_id for r in read_readings_at(vcs, "HEAD", TOPIC)] == [EARLY]
    assert [m.measurement_id for m in read_measurements_at(vcs, "HEAD", TOPIC)] == [LATE]


def test_a_record_only_the_working_tree_holds_is_not_read_from_the_commit(
    template_vault: Path,
) -> None:
    commit_record(template_vault, READINGS, EARLY, reading(reading_id=EARLY).to_json())
    keep_reading(template_vault, reading(reading_id=LATE))

    found = read_readings_at(VaultVcs(template_vault), "HEAD", TOPIC)

    assert [r.reading_id for r in found] == [EARLY]


def test_a_commit_that_holds_no_canary_folder_holds_no_looks(template_vault: Path) -> None:
    vcs = VaultVcs(template_vault)

    assert read_readings_at(vcs, "HEAD", TOPIC) == ()
    assert read_measurements_at(vcs, "HEAD", TOPIC) == ()


def test_the_readings_a_commit_holds_come_back_oldest_first_and_only_the_commits_own(
    template_vault: Path,
) -> None:
    for reading_id in (LATE, EARLY):
        commit_record(
            template_vault, READINGS, reading_id, reading(reading_id=reading_id).to_json()
        )
    earlier = run_git(template_vault, "rev-parse", "HEAD~1").strip()

    assert [r.reading_id for r in read_readings_at(VaultVcs(template_vault), "HEAD", TOPIC)] == [
        EARLY,
        LATE,
    ]
    assert [r.reading_id for r in read_readings_at(VaultVcs(template_vault), earlier, TOPIC)] == [
        LATE
    ]


def test_an_unreadable_record_a_commit_holds_is_skipped_with_a_warning_naming_the_path_only(
    template_vault: Path, caplog: pytest.LogCaptureFixture
) -> None:
    commit_record(template_vault, READINGS, EARLY, reading(reading_id=EARLY).to_json())
    commit_record(template_vault, READINGS, MIDDLE, '{"reading_id": "the third paragraph?"}')

    with caplog.at_level(logging.WARNING):
        found = read_readings_at(VaultVcs(template_vault), "HEAD", TOPIC)

    assert [r.reading_id for r in found] == [EARLY]
    assert f"{READINGS}/{MIDDLE}.json" in caplog.text
    assert "third paragraph" not in caplog.text


# ---------------------------------------------------------------------------
# Counting the looks of one canary set
# ---------------------------------------------------------------------------


def failed_reading(reading_id: str, look: int, sha: str = MANIFEST_SHA) -> CanaryReading:
    return reading(
        UnscoredReading(outcome=LookOutcome.FAILED),
        reading_id=reading_id,
        look=look,
        canary_manifest_sha=sha,
    )


def test_a_set_with_no_looks_has_taken_none_and_numbers_its_first_look_1() -> None:
    assert looks_taken((), (), MANIFEST_SHA) == 0
    assert next_look((), (), MANIFEST_SHA) == 1


def test_every_reading_counts_whatever_its_outcome() -> None:
    readings = (reading(reading_id=EARLY, look=1), failed_reading(MIDDLE, 2))

    assert looks_taken(readings, (), MANIFEST_SHA) == 2


def test_every_repeat_that_made_a_request_counts_as_a_look() -> None:
    kept_three = measurement()
    failed_second = stopped_after_one()

    assert looks_taken((), (kept_three,), MANIFEST_SHA) == 3
    assert looks_taken((), (failed_second,), MANIFEST_SHA) == 2


def test_a_measurement_and_a_reading_of_one_set_number_the_next_look_after_both() -> None:
    readings = (reading(look=1),)

    assert looks_taken(readings, (measurement(),), MANIFEST_SHA) == 4
    assert next_look(readings, (measurement(),), MANIFEST_SHA) == 5


def test_a_new_freeze_restarts_the_count() -> None:
    readings = (reading(look=1), failed_reading(MIDDLE, 2))

    assert looks_taken(readings, (measurement(),), OTHER_SET) == 0
    assert next_look(readings, (measurement(),), OTHER_SET) == 1


def test_only_the_looks_of_the_set_asked_about_are_counted() -> None:
    readings = (reading(look=1), failed_reading(MIDDLE, 1, sha=OTHER_SET))

    assert looks_taken(readings, (), OTHER_SET) == 1
    assert looks_taken(readings, (), MANIFEST_SHA) == 1


# ---------------------------------------------------------------------------
# The newest scored look, for the estimate
# ---------------------------------------------------------------------------

MODELS = LookModels(judge="claude-judge-1", worker="claude-worker-1")


def test_with_no_scored_look_there_is_none_to_estimate_from() -> None:
    readings = (failed_reading(EARLY, 1),)

    assert newest_scored_look(readings, (), MANIFEST_SHA, MODELS) is None


def test_the_newest_scored_reading_is_the_one_estimated_from() -> None:
    older = reading(reading_id=EARLY, look=1)
    newer = reading(
        reading_id=LATE, look=2, tokens=(ModelTokens(model="m", input_tokens=7, output_tokens=3),)
    )

    found = newest_scored_look((older, newer), (), MANIFEST_SHA, MODELS)

    assert found == ScoredLook(
        look_id=LATE,
        models=MODELS,
        tokens=(ModelTokens(model="m", input_tokens=7, output_tokens=3),),
    )


def test_an_unscored_reading_is_never_estimated_from_even_when_it_is_the_newest() -> None:
    scored = reading(reading_id=EARLY, look=1)
    failed = failed_reading(LATE, 2)

    found = newest_scored_look((scored, failed), (), MANIFEST_SHA, MODELS)

    assert found is not None
    assert found.look_id == EARLY


def test_a_look_on_other_models_or_another_set_is_not_estimated_from() -> None:
    other_models = reading(
        reading_id=LATE, look=2, models=LookModels(judge="claude-judge-2", worker="claude-worker-1")
    )
    other_set = reading(reading_id=LATEST, look=1, canary_manifest_sha=OTHER_SET)
    right = reading(reading_id=EARLY, look=1)

    found = newest_scored_look((right, other_models, other_set), (), MANIFEST_SHA, MODELS)

    assert found is not None
    assert found.look_id == EARLY


def test_a_kept_repeat_estimates_by_its_share_of_the_measurements_tokens_rounded_up() -> None:
    kept_three = measurement(measurement_id=LATE)

    found = newest_scored_look((reading(reading_id=EARLY),), (kept_three,), MANIFEST_SHA, MODELS)

    assert found == ScoredLook(
        look_id=LATE,
        models=MODELS,
        tokens=(
            ModelTokens(model="claude-judge-1", input_tokens=300, output_tokens=34),
            ModelTokens(model="claude-worker-1", input_tokens=1334, output_tokens=267),
        ),
    )


def test_a_reading_newer_than_a_measurement_wins() -> None:
    found = newest_scored_look(
        (reading(reading_id=LATEST),), (measurement(measurement_id=LATE),), MANIFEST_SHA, MODELS
    )

    assert found is not None
    assert found.look_id == LATEST


def test_a_measurement_that_kept_no_repeat_is_never_estimated_from() -> None:
    assert newest_scored_look((), (interrupted_at_the_first(),), MANIFEST_SHA, MODELS) is None
