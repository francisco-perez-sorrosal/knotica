"""Behavior of ``knotica.core.operations.record_canary``: the one writer of a look.

A canary reading and a canary measurement are each committed by one transaction, and the
number of every look is taken inside the vault's lock. The tests pin the refusals (a
principal that is not a person, a record that exists, a topic the vault does not hold), the
numbering (consecutive under a race, a measurement of five runs adds five looks, counted per
canary set) and what the commit and the log carry: the record's id and nothing a question
could be read from.
"""

import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from test_canary_measurement_record import MEASUREMENT_ID, measurement, question, summary
from test_canary_records import FIRST, MANIFEST_SHA, READING_ID, SECOND, reading

from knotica.core.canary_looks import read_measurements, read_readings
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations import record_canary as record_canary_module
from knotica.core.operations.record_canary import commit_measurement, commit_reading
from knotica.core.principal import Principal
from knotica.core.records.canary import CanaryReading, LookOutcome
from knotica.core.records.canary_measurement import CanaryMeasurement, CanaryRun
from knotica.core.transaction import VaultTransaction
from knotica.core.vcs import VaultVcs
from knotica.store.local import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
NOT_PEOPLE = (
    Principal("agent", "assistant", "mcp"),
    Principal("gate", "ci", "cli"),
    Principal("policy", "schedule", "loop"),
)
OTHER_MANIFEST_SHA = "e" * 64
NEXT_READING_ID = "20261213T101600Z-2b3c4d5e"
RUNS_OF_A_MEASUREMENT = 5


def reading_with_id(reading_id: str = READING_ID, *, manifest_sha: str = MANIFEST_SHA):
    """A builder: the reading that takes the look number the writer offers."""
    return lambda look: reading(reading_id=reading_id, look=look, canary_manifest_sha=manifest_sha)


def measurement_of_five(first_look: int) -> CanaryMeasurement:
    runs = tuple(
        CanaryRun(look=first_look + at, outcome=LookOutcome.SCORED, cost_usd=0.1, scalar=0.8)
        for at in range(RUNS_OF_A_MEASUREMENT)
    )
    return measurement(
        repeats_asked=RUNS_OF_A_MEASUREMENT,
        repeats=RUNS_OF_A_MEASUREMENT,
        runs=runs,
        per_question=(
            question(FIRST, (0.9,) * RUNS_OF_A_MEASUREMENT),
            question(SECOND, (0.7,) * RUNS_OF_A_MEASUREMENT),
        ),
        summary=summary(),
        cost_usd=0.5,
    )


def take_reading(
    vault: Path,
    build: Callable[[int], CanaryReading] | None = None,
    *,
    reading_id: str = READING_ID,
    manifest_sha: str = MANIFEST_SHA,
    topic: str = TOPIC,
    principal: Principal = OWNER,
) -> CanaryReading:
    return commit_reading(
        LocalFSStore(vault),
        vault,
        topic=topic,
        canary_manifest_sha=manifest_sha,
        reading_id=reading_id,
        build=build or reading_with_id(reading_id, manifest_sha=manifest_sha),
        principal=principal,
    )


def take_measurement(
    vault: Path,
    build: Callable[[int], CanaryMeasurement] = measurement_of_five,
    *,
    measurement_id: str = MEASUREMENT_ID,
    manifest_sha: str = MANIFEST_SHA,
    principal: Principal = OWNER,
) -> CanaryMeasurement:
    return commit_measurement(
        LocalFSStore(vault),
        vault,
        topic=TOPIC,
        canary_manifest_sha=manifest_sha,
        measurement_id=measurement_id,
        build=build,
        principal=principal,
    )


def head_files(vault: Path) -> set[str]:
    listing = run_git(vault, "show", "--name-only", "--format=", "HEAD")
    return {line.strip() for line in listing.splitlines() if line.strip()}


def last_log_entry(vault: Path) -> str:
    text = (vault / "log.md").read_text(encoding="utf-8")
    return text[text.rindex("## [") :]


# --- a reading: one commit, one file, the number the lock gave --------------------------


def test_a_reading_lands_at_its_own_path_in_one_commit_with_the_first_look(template_vault):
    commits_before = git_commit_count(template_vault)

    committed = take_reading(template_vault)

    assert committed.look == 1
    assert git_commit_count(template_vault) == commits_before + 1
    stored = (template_vault / committed.record_path).read_text(encoding="utf-8")
    assert CanaryReading.from_json(stored) == committed
    assert git_status_porcelain(template_vault) == ""


def test_the_commit_changes_the_record_and_the_activity_log_and_nothing_else(template_vault):
    committed = take_reading(template_vault)

    assert head_files(template_vault) == {committed.record_path, "log.md"}


def test_the_commit_carries_the_four_trailers_of_the_canary_record_operation(template_vault):
    take_reading(template_vault)

    recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))

    assert recorded is not None
    assert recorded.principal == OWNER
    assert recorded.operation.trailer == "canary-record"
    assert recorded.operation.cls == "record"


def test_a_later_reading_takes_the_next_look_and_leaves_the_first_alone(template_vault):
    first = take_reading(template_vault)
    first_blob = run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}")

    second = take_reading(template_vault, reading_id=NEXT_READING_ID)

    assert (first.look, second.look) == (1, 2)
    assert run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}") == first_blob
    assert head_files(template_vault) == {second.record_path, "log.md"}


def test_looks_are_counted_per_canary_set_so_another_sets_readings_do_not_count(template_vault):
    take_reading(template_vault, manifest_sha=OTHER_MANIFEST_SHA)

    committed = take_reading(template_vault, reading_id=NEXT_READING_ID)

    assert committed.look == 1


# --- a measurement: one commit, each run the next look ------------------------------------


def test_a_measurement_of_five_runs_adds_five_looks_and_the_next_reading_is_look_six(
    template_vault,
):
    committed = take_measurement(template_vault)

    assert [run.look for run in committed.runs] == [1, 2, 3, 4, 5]
    assert head_files(template_vault) == {committed.record_path, "log.md"}
    assert take_reading(template_vault).look == RUNS_OF_A_MEASUREMENT + 1


def test_a_measurement_starts_after_the_looks_already_taken(template_vault):
    take_reading(template_vault)
    take_reading(template_vault, reading_id=NEXT_READING_ID)

    committed = take_measurement(template_vault)

    assert [run.look for run in committed.runs] == [3, 4, 5, 6, 7]


def test_the_commit_of_a_measurement_carries_the_canary_noise_record_operation(template_vault):
    take_measurement(template_vault)

    recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))

    assert recorded is not None
    assert recorded.operation.trailer == "canary-noise-record"
    assert recorded.operation.cls == "record"


# --- two writers of one vault -------------------------------------------------------------


def test_writers_racing_on_one_vault_get_consecutive_numbers_and_neither_overwrites(
    template_vault,
):
    writers = 4
    ids = [f"20261213T10{minute:02d}00Z-1a2b3c4d" for minute in range(writers)]
    outcomes: list[CanaryReading | BaseException] = []
    start = threading.Barrier(writers)

    def write(reading_id: str) -> None:
        start.wait()
        try:
            outcomes.append(take_reading(template_vault, reading_id=reading_id))
        except BaseException as failure:  # noqa: BLE001 -- reported by the assertion below
            outcomes.append(failure)

    threads = [threading.Thread(target=write, args=(reading_id,)) for reading_id in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    committed = [outcome for outcome in outcomes if isinstance(outcome, CanaryReading)]
    assert len(committed) == writers, outcomes
    assert sorted(record.look for record in committed) == list(range(1, writers + 1))
    stored = read_readings(LocalFSStore(template_vault), TOPIC)
    assert {record.reading_id: record.look for record in stored} == {
        record.reading_id: record.look for record in committed
    }


# --- what is refused, and leaves nothing --------------------------------------------------


@pytest.mark.parametrize("principal", NOT_PEOPLE, ids=lambda who: who.kind)
@pytest.mark.parametrize("act", ["reading", "measurement"])
def test_a_principal_that_is_not_a_person_is_refused_and_nothing_is_written(
    template_vault, act, principal
):
    head_before = git_head_sha(template_vault)
    commits_before = git_commit_count(template_vault)
    built: list[int] = []

    def build_reading(look: int) -> CanaryReading:
        built.append(look)
        return reading_with_id()(look)

    def build_measurement(look: int) -> CanaryMeasurement:
        built.append(look)
        return measurement_of_five(look)

    with pytest.raises(KnoticaError) as refused:
        if act == "reading":
            take_reading(template_vault, build_reading, principal=principal)
        else:
            take_measurement(template_vault, build_measurement, principal=principal)

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert built == []
    assert git_head_sha(template_vault) == head_before
    assert git_commit_count(template_vault) == commits_before
    assert git_status_porcelain(template_vault) == ""
    assert read_readings(LocalFSStore(template_vault), TOPIC) == ()
    assert read_measurements(LocalFSStore(template_vault), TOPIC) == ()


@pytest.mark.parametrize("act", ["reading", "measurement"])
def test_a_record_that_names_another_person_than_the_one_committing_is_refused(template_vault, act):
    someone_else = Principal("human", "someone-else", "cli")
    head_before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        if act == "reading":
            take_reading(template_vault, principal=someone_else)
        else:
            take_measurement(template_vault, principal=someone_else)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert git_head_sha(template_vault) == head_before
    assert git_status_porcelain(template_vault) == ""
    assert read_readings(LocalFSStore(template_vault), TOPIC) == ()
    assert read_measurements(LocalFSStore(template_vault), TOPIC) == ()


def test_a_second_commit_at_an_existing_path_is_refused_and_the_first_blob_is_unchanged(
    template_vault,
):
    first = take_reading(template_vault)
    blob_before = run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}")
    head_before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        take_reading(template_vault)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert first.record_path in str(refused.value)
    assert run_git(template_vault, "rev-parse", f"HEAD:{first.record_path}") == blob_before
    assert git_head_sha(template_vault) == head_before


def test_a_measurement_whose_path_exists_is_refused_and_counts_no_look(template_vault):
    take_measurement(template_vault)

    with pytest.raises(KnoticaError) as refused:
        take_measurement(template_vault)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert take_reading(template_vault).look == RUNS_OF_A_MEASUREMENT + 1


def test_a_commit_that_fails_leaves_no_file_and_the_look_is_not_counted(
    template_vault, monkeypatch
):
    def refuse_the_commit(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("the commit failed")

    with monkeypatch.context() as broken:
        broken.setattr(VaultVcs, "commit_paths", refuse_the_commit)
        with pytest.raises(RuntimeError):
            take_reading(template_vault)

    assert read_readings(LocalFSStore(template_vault), TOPIC) == ()
    assert git_status_porcelain(template_vault) == ""
    assert take_reading(template_vault).look == 1


@pytest.mark.parametrize(
    "wrong",
    [
        pytest.param(lambda look: reading(reading_id=NEXT_READING_ID, look=look), id="id"),
        pytest.param(lambda look: reading(reading_id=READING_ID, look=look + 1), id="look"),
        pytest.param(lambda look: reading(reading_id=READING_ID, look=look, topic="x"), id="topic"),
        pytest.param(
            lambda look: reading(
                reading_id=READING_ID, look=look, canary_manifest_sha=OTHER_MANIFEST_SHA
            ),
            id="canary-set",
        ),
    ],
)
def test_a_record_that_is_not_the_one_asked_for_is_refused_and_nothing_is_written(
    template_vault, wrong
):
    head_before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        take_reading(template_vault, wrong)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert git_head_sha(template_vault) == head_before
    assert read_readings(LocalFSStore(template_vault), TOPIC) == ()


def test_a_measurement_that_does_not_start_at_the_look_offered_is_refused(template_vault):
    with pytest.raises(KnoticaError) as refused:
        take_measurement(template_vault, lambda look: measurement_of_five(look + 1))

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert read_measurements(LocalFSStore(template_vault), TOPIC) == ()


def test_a_topic_the_vault_does_not_hold_is_refused_as_not_found_and_nothing_is_written(
    template_vault,
):
    head_before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        take_reading(template_vault, topic="no-such-topic", build=lambda look: reading(look=look))

    assert refused.value.code is ErrorCode.TOPIC_NOT_FOUND
    assert git_head_sha(template_vault) == head_before
    assert not (template_vault / "no-such-topic").exists()


@pytest.mark.parametrize("topic", ["../escape", "", ".hidden"])
def test_a_topic_that_is_not_a_bare_folder_name_is_refused_before_anything_is_written(
    template_vault, topic
):
    head_before = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        take_reading(template_vault, topic=topic, build=lambda look: reading(look=look))

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert git_head_sha(template_vault) == head_before


# --- what the commit and the log carry ---------------------------------------------------


def test_the_commit_subject_and_the_log_entry_carry_the_id_and_no_question(template_vault):
    take_reading(template_vault)

    subject = run_git(template_vault, "log", "-1", "--format=%s").strip()
    entry = last_log_entry(template_vault)

    assert subject == f"knotica(canary_record): {TOPIC} — Record canary reading {READING_ID}"
    assert READING_ID in entry
    for carried in (subject, entry):
        assert FIRST not in carried
        assert SECOND not in carried


def test_the_commit_subject_of_a_measurement_carries_the_id_and_no_question(template_vault):
    take_measurement(template_vault)

    subject = run_git(template_vault, "log", "-1", "--format=%s").strip()
    entry = last_log_entry(template_vault)

    assert subject == (
        f"knotica(canary_noise_record): {TOPIC} — Record canary measurement {MEASUREMENT_ID}"
    )
    assert MEASUREMENT_ID in entry
    for carried in (subject, entry):
        assert FIRST not in carried
        assert SECOND not in carried


def test_exactly_one_transaction_is_opened_per_record(template_vault, monkeypatch):
    opened: list[str] = []

    class CountingTransaction(VaultTransaction):
        def __init__(self, *args, **kwargs):
            opened.append(args[2].trailer)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(record_canary_module, "VaultTransaction", CountingTransaction)

    take_reading(template_vault)
    take_measurement(template_vault)

    assert opened == ["canary-record", "canary-noise-record"]
