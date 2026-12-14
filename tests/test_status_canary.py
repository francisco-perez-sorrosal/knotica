"""The canary's report (``knotica.core.status_canary``): the one object every surface carries.

Each case builds a vault state by hand -- the canary's two files, ``state.json``, the looks the
records' own types render, the main side's loop state, metrics line and manifest -- and reads it
through the real builder. Every question, answer and id here is invented.
"""

import dataclasses
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePath

import pytest
from test_canary_alarm_on_read import (
    ADOPTED_AT,
    COMMIT,
    GOLDEN,
    HARNESS,
    OTHER_COMMIT,
    QUESTION,
    _canary_band,
    _canary_baseline,
    _decided,
    _main_band,
    _main_state,
    _reading,
    _scored,
    fired,
    quiet,
)
from test_canary_in_force import QUESTIONS, canary_body, qa_line, write_canary
from test_canary_measurement_record import measurement
from test_status_band_report import _measurement as noise_measurement

from knotica.core.band import CanaryState
from knotica.core.canary_alarm import AlarmFired, AlarmNone, AlarmQuiet, AlarmUnarmed
from knotica.core.canary_words import UNARMED_REASONS, UNARMED_SENTENCES
from knotica.core.comparison import Verdict
from knotica.core.loop_state import LoopState
from knotica.core.metrics import metrics_path
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.records.canary import (
    CanaryReading,
    DecidedState,
    LookOutcome,
    LookReason,
    LossFigures,
    MainWord,
    OnReadReason,
    ScoredReading,
    Unarmed,
    UnscoredReading,
)
from knotica.core.status_canary import (
    alarm_now,
    attention_alarm,
    canary_report,
    metrics_canary,
    topic_alarm,
)
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER
from knotica.evals.canary.seal import canary_state_path
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

TOPIC = "memory-core"
FACT_KEYS = {
    "state", "size", "sha256", "scalar", "recorded_at", "band", "baseline", "baseline_runs",
    "looks", "alarm",
}  # fmt: skip
EVAL_MANIFEST = f"{TOPIC}/.knotica/eval-runs/gen-7/manifest.json"
MEASUREMENT_ID = "20261201T100000Z-aaaa0001"
MEASUREMENTS = (MEASUREMENT_ID, "20261202T100000Z-aaaa0002")


@dataclass(frozen=True)
class World:
    """A hand-built vault: where it lives, the canary set's digest and the main side's state."""

    root: Path
    sha: str
    loop: LoopState | None

    def report(self, **options: bool) -> dict[str, object]:
        return canary_report(LocalFSStore(self.root), TOPIC, self.loop, **options)

    def look(self, reading: CanaryReading) -> None:
        put(self.root, reading.record_path, reading.to_json())


def put(root: Path, relative: str, text: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def main_side_in_use(root: Path, **state_changes: object) -> LoopState:
    """The golden set in force, a one-run baseline taken from an evaluation whose answer quality
    derives from its manifest's weights, and the main band in use beside it."""
    put(root, golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    put(root, EVAL_MANIFEST, json.dumps({"weights": {"w_qa": 0.7, "w_cite": 0.3}}))
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-10T10:00:00Z",
        generation=7,
        harness_version=HARNESS,
        scalar=0.9,
        components=MetricsComponents(
            qa_accuracy=0.9, citation_validity=0.9, lint_violations=0, token_cost=1.0
        ),
        n_examples=30,
        corpus_ref=COMMIT,
        artifact_ref=EVAL_MANIFEST,
    )
    put(root, metrics_path(TOPIC), record.to_json_line() + "\n")
    return _main_state(band=_main_band(), **state_changes)


def build(root: Path, *, band: bool = True, main: bool = True) -> World:
    """A frozen canary of three questions, its band and baseline on that set, the main side set."""
    sha = hashlib.sha256(write_canary(root, QUESTIONS).encode()).hexdigest()
    state = CanaryState(
        topic=TOPIC,
        band=_canary_band(canary_manifest_sha=sha, measurement_ids=MEASUREMENTS) if band else None,
        baseline=_canary_baseline().model_copy(update={"canary_manifest_sha": sha})
        if band
        else None,
    )
    put(root, canary_state_path(TOPIC), state.model_dump_json())
    return World(root, sha, main_side_in_use(root) if main else None)


def fired_world(root: Path, **changes: object) -> World:
    world = build(root)
    world.look(fired(1, 7, canary_manifest_sha=world.sha, **{"standard_errors": -3.37, **changes}))
    return world


# --- a topic with no canary, and each state of one ------------------------------------------


def test_a_topic_with_no_canary_folder_reads_none(tmp_path: Path) -> None:
    assert canary_report(LocalFSStore(tmp_path), TOPIC, None) == {"state": "none"}


def test_a_folder_holding_neither_frozen_file_reads_none_whatever_readings_remain(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    world.look(fired(1, 7, canary_manifest_sha=world.sha))
    (tmp_path / TOPIC / ".knotica" / "canary" / "canary.jsonl").unlink()
    (tmp_path / TOPIC / ".knotica" / "canary" / "MANIFEST.json").unlink()

    assert world.report() == {"state": "none"}
    assert metrics_canary(LocalFSStore(tmp_path), TOPIC, world.loop) == {"state": "none"}
    assert topic_alarm(LocalFSStore(tmp_path), TOPIC, world.loop) == AlarmNone()
    assert alarm_now(LocalFSStore(tmp_path), TOPIC, world.loop) == {"state": "none"}


def test_a_canary_with_no_band_says_so_and_is_unarmed_for_it(tmp_path: Path) -> None:
    report = build(tmp_path, band=False).report()

    assert set(report) == FACT_KEYS
    assert report["state"] == "frozen"
    assert report["band"] == {"state": "none"}
    assert (report["scalar"], report["recorded_at"], report["looks"]) == (None, None, 0)
    assert report["alarm"] == {
        "state": "unarmed",
        "reason": "no-band",
        "message": UNARMED_SENTENCES["no-band"],
    }


def test_a_band_measured_on_another_set_reads_stale_and_arms_nothing(tmp_path: Path) -> None:
    world = build(tmp_path)
    put(
        tmp_path,
        canary_state_path(TOPIC),
        CanaryState(
            topic=TOPIC, band=_canary_band(), baseline=_canary_baseline()
        ).model_dump_json(),
    )  # both stand on a set that is not the one frozen here

    report = world.report()

    assert report["band"] == {"state": "stale", "reason": "canary-set", **_band_of(report)}
    assert _alarm(report)["reason"] == "band-stale"


def test_a_canary_with_a_band_and_no_look_reads_unarmed_for_want_of_one(tmp_path: Path) -> None:
    report = build(tmp_path).report()

    assert _alarm(report) == {
        "state": "unarmed",
        "reason": "no-reading",
        "message": UNARMED_SENTENCES["no-reading"],
    }
    assert _band_of(report)["spread"] == 0.02
    assert (report["baseline"], report["baseline_runs"]) == (0.80, 4)


def test_a_malformed_state_file_reads_as_no_band(tmp_path: Path) -> None:
    world = build(tmp_path)
    put(tmp_path, canary_state_path(TOPIC), "{ not json")

    report = world.report()

    assert report["band"] == {"state": "none"}
    assert (report["baseline"], report["baseline_runs"]) == (None, None)


def test_a_quiet_alarm_rests_on_the_readings_at_the_highest_generation(tmp_path: Path) -> None:
    world = build(tmp_path)
    for number, generation in ((1, 5), (2, 7), (3, 7)):
        world.look(quiet(number, generation, canary_manifest_sha=world.sha))

    report = world.report()

    assert _alarm(report) == {
        "state": "quiet",
        "rests_on": [_reading_id(2), _reading_id(3)],
        "generation": 7,
        "message": "Quiet: the canary's look at main generation 7 did not fall beyond its noise.",
    }
    assert (report["scalar"], report["recorded_at"], report["looks"]) == (
        0.7,
        "2026-12-13T10:03:00Z",
        3,
    )


def test_a_quiet_message_takes_its_form_from_what_the_look_recorded(tmp_path: Path) -> None:
    world = build(tmp_path)
    shared_fall = _decided(DecidedState.QUIET, 7, verdict=Verdict.WORSE, word=MainWord.FELL)
    world.look(_scored(1, shared_fall, 7, canary_manifest_sha=world.sha))

    message = _alarm(world.report())["message"]

    assert message == (
        "Quiet: at main generation 7 the canary fell, and so did the main set's answers; "
        "the alarm fires only when they hold or rise."
    )


@pytest.mark.parametrize(("word", "said"), [(MainWord.HELD, "held"), (MainWord.ROSE, "rose")])
def test_a_fired_alarm_reads_its_count_from_the_look_and_never_recomputes_it(
    tmp_path: Path, word: MainWord, said: str
) -> None:
    alarm = _alarm(fired_world(tmp_path, word=word, standard_errors=-3.37).report())

    assert alarm["state"] == "fired" and alarm["word"] == said
    assert alarm["rests_on"] == [_reading_id(1)] and alarm["generation"] == 7
    assert alarm["message"] == (
        "The canary fell 3.4 standard errors below its baseline at main generation 7, "
        f"while the main set's answers {said} against the main baseline's."
    )
    assert "person's decision" in str(alarm["fix"])


def test_a_firing_stands_in_the_report_when_the_main_baseline_is_gone(tmp_path: Path) -> None:
    world = fired_world(tmp_path)

    gone = canary_report(LocalFSStore(tmp_path), TOPIC, None)

    assert _alarm(gone)["state"] == "fired"
    assert _alarm(world.report()) == _alarm(gone)


def test_the_attention_row_carries_the_alarm_only_when_it_is_fired(tmp_path: Path) -> None:
    fired_report = fired_world(tmp_path / "fired").report()
    quiet_world = build(tmp_path / "quiet")
    quiet_world.look(quiet(1, 7, canary_manifest_sha=quiet_world.sha))

    assert attention_alarm(fired_report) == _alarm(fired_report)
    assert "fix" in (attention_alarm(fired_report) or {})
    assert attention_alarm(quiet_world.report()) is None
    assert attention_alarm(build(tmp_path / "unarmed", band=False).report()) is None
    assert attention_alarm({"state": "none"}) is None


@pytest.mark.parametrize(
    ("reason", "change"),
    [
        (LookReason.MAIN_BASELINE_COMMIT, {"baseline_corpus_ref": OTHER_COMMIT}),
        (LookReason.MAIN_BASELINE_MISMATCH, {"baseline_harness_version": "another-harness"}),
    ],
)
def test_a_moved_main_baseline_unarms_a_quiet_canary_with_the_first_reason_that_holds(
    tmp_path: Path, reason: LookReason, change: dict[str, str]
) -> None:
    world = build(tmp_path)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))
    moved = world.loop.model_copy(update=change) if world.loop else None

    alarm = _alarm(canary_report(LocalFSStore(tmp_path), TOPIC, moved))

    assert (alarm["state"], alarm["reason"]) == ("unarmed", reason.value)


def test_a_main_baseline_at_another_commit_names_both_commits_in_the_sentence(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    moved = (
        world.loop.model_copy(update={"baseline_corpus_ref": OTHER_COMMIT}) if world.loop else None
    )

    message = str(_alarm(canary_report(LocalFSStore(tmp_path), TOPIC, moved))["message"])

    assert f"git:{COMMIT[4:12]}" in message and f"git:{OTHER_COMMIT[4:12]}" in message


def test_a_main_baseline_that_records_no_commit_still_reads(tmp_path: Path) -> None:
    world = build(tmp_path)
    legacy = world.loop.model_copy(update={"baseline_corpus_ref": None}) if world.loop else None

    alarm = _alarm(canary_report(LocalFSStore(tmp_path), TOPIC, legacy))

    assert alarm["reason"] == "main-baseline-commit"
    assert str(alarm["message"]).startswith("Unarmed: the main baseline records no commit")


def test_a_look_recorded_at_two_commits_and_read_after_they_became_one_says_so(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    recorded = Unarmed(reason=LookReason.MAIN_BASELINE_COMMIT, adopted_at=ADOPTED_AT)
    world.look(_scored(1, recorded, None, canary_manifest_sha=world.sha))

    alarm = _alarm(world.report())

    assert alarm["reason"] == "main-baseline-commit"
    assert alarm["message"] == (
        "Unarmed: the newest look was recorded while the canary's baseline and the main "
        f"baseline were at different commits; both are at git:{COMMIT[4:12]} now. "
        "A person takes a new canary look."
    )


def test_the_main_baseline_without_a_derivable_answer_quality_unarms(tmp_path: Path) -> None:
    world = build(tmp_path)
    (tmp_path / EVAL_MANIFEST).unlink()  # the weights its evaluation used are not stored

    assert _alarm(world.report())["reason"] == "main-no-baseline-quality"


def test_a_mean_baseline_derives_its_answer_quality_from_its_measurements(tmp_path: Path) -> None:
    world = build(tmp_path)
    mean = world.loop.model_copy(  # type: ignore[union-attr]
        update={"baseline_measurements": (MEASUREMENT_ID,), "baseline_runs": 2}
    )
    path = f"{TOPIC}/{NOISE_RECORDS_FOLDER}/{MEASUREMENT_ID}.json"

    without = canary_report(LocalFSStore(tmp_path), TOPIC, mean)
    put(tmp_path, path, noise_measurement(MEASUREMENT_ID, TOPIC).to_json())
    with_record = canary_report(LocalFSStore(tmp_path), TOPIC, mean)

    assert _alarm(without)["reason"] == "main-no-baseline-quality"
    assert _alarm(with_record)["reason"] == "no-reading"


# --- a canary that is there and cannot be loaded ---------------------------------------------


def test_a_canary_with_a_broken_seal_keeps_its_facts_and_reads_unloadable(tmp_path: Path) -> None:
    world = seal_world(tmp_path)
    report = world.report()

    assert report["state"] == "unloadable" and report["reason"] == "seal"
    assert set(report) == FACT_KEYS | {"reason"}
    assert (report["size"], report["sha256"], report["looks"]) == (3, world.sha, 1)
    assert report["band"]["state"] == "in_use"  # type: ignore[index]
    assert _alarm(report)["reason"] == "canary-unloadable"
    assert "(seal)" in str(_alarm(report)["message"])


def test_a_canary_whose_manifest_cannot_be_read_has_no_set_in_force(tmp_path: Path) -> None:
    world = manifest_world(tmp_path)
    report = world.report()

    assert (report["state"], report["reason"]) == ("unloadable", "manifest")
    assert (report["size"], report["sha256"], report["looks"]) == (None, None, None)
    assert (report["scalar"], report["recorded_at"]) == (None, None)
    assert report["band"] == {"state": "stale", "reason": "canary-set", **_band_of(report)}
    assert _alarm(report)["reason"] == "canary-unloadable"
    assert metrics_canary(LocalFSStore(tmp_path), TOPIC, world.loop)["readings"] == []


def test_a_canary_whose_question_equals_another_set_names_the_set_and_the_count(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    put(tmp_path, qa_dataset_path(TOPIC), qa_line(_first_question_text()))

    report = world.report()

    assert (report["state"], report["reason"]) == ("unloadable", "equal-text")
    assert "1 of its questions equals a trainset question" in str(_alarm(report)["message"])


def test_an_unloadable_canary_hides_a_firing_it_cannot_stand_on(tmp_path: Path) -> None:
    world = fired_world(tmp_path)
    (tmp_path / TOPIC / ".knotica" / "canary" / "canary.jsonl").unlink()

    assert _alarm(world.report())["reason"] == "canary-unloadable"


# --- metrics_read's object and the recorded measurements ------------------------------------


def test_the_metrics_object_lists_every_reading_oldest_first_with_the_conservative_loss(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    world.look(quiet(1, 5, canary_manifest_sha=world.sha))
    world.look(
        _reading(2, UnscoredReading(outcome=LookOutcome.CEILING), canary_manifest_sha=world.sha)
    )
    unpaired = Unarmed(reason=LookReason.UNPAIRED, adopted_at=ADOPTED_AT)
    world.look(_scored(3, unpaired, None, canary_manifest_sha=world.sha))
    world.look(fired(4, 7, canary_manifest_sha=world.sha))

    metrics = metrics_canary(LocalFSStore(tmp_path), TOPIC, world.loop)
    readings = metrics["readings"]

    assert set(metrics) == {"state", "band", "looks", "alarm", "readings"}
    assert [entry["reading_id"] for entry in readings] == [_reading_id(n) for n in (1, 2, 3, 4)]
    assert all("detectable_loss" not in entry for entry in readings)
    scored, failed, unpaired, firing = readings
    assert scored["detectable_loss_upper"] == 0.07 and scored["paired_generation"] == 5
    assert scored["alarm"] == {"state": "quiet", "reason": None}
    assert (failed["outcome"], failed["scalar"], failed["alarm"]) == ("ceiling", None, None)
    assert (failed["detectable_loss_upper"], failed["paired_generation"]) == (None, None)
    assert unpaired["alarm"] == {"state": "unarmed", "reason": "unpaired"}
    assert unpaired["paired_generation"] is None and unpaired["detectable_loss_upper"] is None
    assert firing["alarm"] == {"state": "fired", "reason": None}
    assert firing["principal"] == {"kind": "human", "id": "owner"}


def test_the_looks_count_every_attempt_of_a_measurement_on_the_set(tmp_path: Path) -> None:
    world = build(tmp_path)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))
    kept = measurement(
        measurement_id="20261213T120000Z-5e6f7a8b", topic=TOPIC, canary_manifest_sha=world.sha
    )
    other_set = measurement(
        measurement_id="20261213T130000Z-5e6f7a8b", topic=TOPIC, canary_manifest_sha="1" * 64
    )
    for record in (kept, other_set):
        put(tmp_path, record.record_path, record.to_json())

    assert world.report()["looks"] == 1 + len(kept.runs)


def test_recorded_measurements_come_only_with_the_one_topic_summary_newest_first(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    ids = [f"202612{day:02d}T120000Z-5e6f7a8b" for day in range(1, 13)]
    for measurement_id in ids:
        record = measurement(
            measurement_id=measurement_id, topic=TOPIC, canary_manifest_sha=world.sha
        )
        put(tmp_path, record.record_path, record.to_json())

    listed = world.report(measurements=True)["recorded_measurements"]

    assert "recorded_measurements" not in world.report()
    assert [entry["measurement_id"] for entry in listed] == ids[:1:-1]  # ten, newest first
    first = listed[0]
    assert set(first) == {
        "measurement_id", "recorded_at", "corpus_ref", "harness_version", "canary_manifest_sha",
        "questions", "repeats_asked", "repeats", "stopped_reason", "spread", "mean_scalar",
        "cost_usd", "principal",
    }  # fmt: skip
    assert first["canary_manifest_sha"] == world.sha and "golden_manifest_sha" not in first
    assert first["principal"] == {"kind": "human", "id": "owner"}
    assert (first["spread"], first["mean_scalar"]) == (0.02, 0.8)


# --- nothing of the canary's text leaves ----------------------------------------------------

DIGEST = re.compile(r"[0-9a-f]{64}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
RECORD_ID = re.compile(r"(?:cr-\d+|\d{8}T\d{6}Z-[0-9a-f]{8}|cm-\d+)")
COMMIT_REF = re.compile(r"git:[0-9a-f]{40}")
CLOSED: dict[str, frozenset[str]] = {
    "state": frozenset({"none", "frozen", "unloadable", "unarmed", "quiet", "fired", "in_use", "stale"}),
    "reason": frozenset(
        {"manifest", "seal", "equal-text", "canary-set", "baseline", *UNARMED_REASONS}
    ),
    "word": frozenset({"rose", "held"}),
    "outcome": frozenset({"scored", "ceiling", "failed", "interrupted"}),
    "kind": frozenset({"human", "agent", "gate", "policy"}),
    "stopped_reason": frozenset({"confirmed-amount", "ceiling", "failed", "interrupted"}),
}  # fmt: skip
FORMED: dict[str, re.Pattern[str]] = {
    "sha256": DIGEST,
    "canary_manifest_sha": DIGEST,
    "adopted_at": DATE,
    "recorded_at": DATE,
    "reading_id": RECORD_ID,
    "measurement_id": RECORD_ID,
    "measurements": RECORD_ID,
    "rests_on": RECORD_ID,
    "corpus_ref": COMMIT_REF,
    "harness_version": re.compile(r"\S{1,128}"),
    "id": re.compile(r"[\w.@-]{1,64}"),
}
SENTENCE_STARTS = ("Unarmed: ", "Quiet: ", "The canary fell ", "Whether this means ")


def _strings(value: object, key: str = "") -> Iterator[tuple[str, str]]:
    """Every string in the object, with the key it sits under (a list's items under its key)."""
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, key)


def census(report: object) -> list[str]:
    """What in a report is a bare string that is neither a closed word, a digest, an id of a
    measurement or a look, a commit, a date, nor one of the server's sentences."""
    bare = []
    for key, text in _strings(report):
        if key in CLOSED and text in CLOSED[key]:
            continue
        if key in FORMED and FORMED[key].fullmatch(text):
            continue
        if key in ("message", "fix") and text.startswith(SENTENCE_STARTS):
            continue
        bare.append(f'{key}="{text}"')
    return bare


def a_look(world: World, number: int = 1) -> World:
    world.look(quiet(number, 7, canary_manifest_sha=world.sha))
    return world


def unarmed_world(root: Path) -> World:
    return build(root, band=False)


def quiet_world(root: Path) -> World:
    return a_look(build(root))


def seal_world(root: Path) -> World:
    """A canary whose set no longer matches its manifest, with one look on record."""
    world = a_look(build(root))
    (root / TOPIC / ".knotica" / "canary" / "canary.jsonl").write_text("not the set\n")
    return world


def manifest_world(root: Path) -> World:
    """A canary whose manifest cannot be read, with one look on record."""
    world = a_look(build(root))
    (root / TOPIC / ".knotica" / "canary" / "MANIFEST.json").write_text("{")
    return world


def window_world(root: Path) -> World:
    """Six looks on record, as a chart reads them: scored and paired, a failed one, an unpaired
    one, then a firing."""
    world = build(root)
    unpaired = Unarmed(reason=LookReason.UNPAIRED, adopted_at=ADOPTED_AT)
    failed = UnscoredReading(outcome=LookOutcome.FAILED)
    for reading in (
        quiet(1, 2, canary_manifest_sha=world.sha),
        quiet(2, 3, canary_manifest_sha=world.sha),
        _reading(3, failed, canary_manifest_sha=world.sha),
        _with_loss(_scored(4, unpaired, None, canary_manifest_sha=world.sha)),
        quiet(5, 6, canary_manifest_sha=world.sha),
        fired(6, 7, canary_manifest_sha=world.sha, standard_errors=-3.37),
    ):
        world.look(reading)
    return world


def _with_loss(reading: CanaryReading) -> CanaryReading:
    """The figures a look records when the band is in use, though it was too unpaired to decide."""
    scored = reading.result
    assert isinstance(scored, ScoredReading)
    loss = LossFigures(
        detectable_loss=0.05,
        detectable_loss_questions=0.05,
        detectable_loss_upper=0.07,
        detectable_loss_upper_questions=0.07,
    )
    return dataclasses.replace(reading, result=dataclasses.replace(scored, loss=loss))


def none_world(root: Path) -> World:
    return World(root, "", None)


STATE_WORLDS = {
    "none": none_world,
    "unarmed": unarmed_world,
    "quiet": quiet_world,
    "fired": fired_world,
    "seal": seal_world,
    "manifest": manifest_world,
    "window": window_world,
}


@pytest.fixture(params=list(STATE_WORLDS))
def a_state(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    return STATE_WORLDS[request.param](tmp_path)


def every_object(world: World) -> tuple[object, ...]:
    store = LocalFSStore(world.root)
    return (
        world.report(measurements=True),
        metrics_canary(store, TOPIC, world.loop),
        alarm_now(store, TOPIC, world.loop),
    )


def test_every_object_a_state_gives_carries_only_numbers_and_closed_words(a_state: World) -> None:
    assert [census(shown) for shown in every_object(a_state)] == [[]] * 3


def test_the_census_finds_a_bare_string_it_is_given() -> None:
    leaked = {"state": "frozen", "alarm": {"state": "quiet", "note": "a question's text"}}

    assert census(leaked) == ['note="a question\'s text"']


def test_no_object_carries_any_text_of_the_canary_it_was_built_from(a_state: World) -> None:
    lines = [json.loads(line) for line in canary_body(QUESTIONS).splitlines()]
    texts = {value for line in lines for value in line.values()} | {QUESTION}
    dumped = json.dumps(every_object(a_state))

    assert [text for text in texts if text in dumped] == []


# --- the closed sentences, and the reads a report makes -------------------------------------


def test_every_unarmed_reason_the_alarm_can_give_has_a_sentence_and_no_other_does() -> None:
    reasons = {reason.value for reason in (*LookReason, *OnReadReason)}

    assert set(UNARMED_REASONS) == reasons
    assert set(UNARMED_SENTENCES) == reasons


class CountingStore(LocalFSStore):
    """A store that counts what a report reads of it."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.reads: list[tuple[str, str]] = []

    def exists(self, path: str | PurePath) -> bool:
        self.reads.append(("exists", str(path)))
        return super().exists(path)

    def read_text(self, path: str | PurePath) -> str:
        self.reads.append(("read_text", str(path)))
        return super().read_text(path)

    def list_dir(self, path: str | PurePath = "") -> list[str]:
        self.reads.append(("list_dir", str(path)))
        return super().list_dir(path)


def _reads(world: World, *, measurements: bool = False) -> int:
    store = CountingStore(world.root)
    canary_report(store, TOPIC, world.loop, measurements=measurements)
    return len(store.reads)


def test_a_topic_with_no_canary_costs_one_read(tmp_path: Path) -> None:
    store = CountingStore(tmp_path)

    canary_report(store, TOPIC, None)

    assert store.reads == [("exists", f"{TOPIC}/.knotica/canary")]


#: Reads of a frozen canary with no band in use: its folder (1), the manifest's `exists` and
#: the two files' reads (3), the golden set's and the trainset's `exists` (2), `state.json` (1),
#: the readings' and the measurements' folders' `exists` (2), the main band's golden digest
#: (an `exists` and a read).
READS_WITH_NO_BAND = 11
#: A band in use adds the main side's records: `metrics.jsonl` (an `exists` and a read) and the
#: manifest of the evaluation the baseline was taken from.
READS_WITH_A_BAND = READS_WITH_NO_BAND + 3


def test_the_reads_grow_with_the_canary_and_by_one_per_look(tmp_path: Path) -> None:
    unarmed_world = build(tmp_path / "a", band=False)
    armed = build(tmp_path / "b")
    assert _reads(unarmed_world) == READS_WITH_NO_BAND
    assert _reads(armed) == READS_WITH_A_BAND

    armed.look(quiet(1, 5, canary_manifest_sha=armed.sha))
    one_look = _reads(armed)
    armed.look(quiet(2, 6, canary_manifest_sha=armed.sha))
    armed.look(quiet(3, 7, canary_manifest_sha=armed.sha))
    three_looks = _reads(armed)

    assert one_look == READS_WITH_A_BAND + 2  # the folder's listing and the look
    assert three_looks == one_look + 2  # and one read for each look after it


def test_a_measurement_costs_the_folders_listing_and_one_read(tmp_path: Path) -> None:
    world = build(tmp_path)
    before = _reads(world)
    record = measurement(
        measurement_id="20261213T120000Z-5e6f7a8b", topic=TOPIC, canary_manifest_sha=world.sha
    )
    put(tmp_path, record.record_path, record.to_json())

    assert _reads(world) == before + 2


def test_a_firing_is_read_with_no_more_reads_than_a_quiet_look(tmp_path: Path) -> None:
    assert _reads(fired_world(tmp_path / "f")) == _reads(quiet_world(tmp_path / "q"))


def test_importing_the_report_loads_no_loader_and_no_evals_extra_module() -> None:
    probe = (
        "import sys\n"
        "import knotica.core.status_canary\n"
        "heavy = {'anthropic', 'dspy', 'litellm', 'httpx'}\n"
        "loaded = [n for n in sys.modules if n.split('.')[0] in heavy "
        "or n == 'knotica.evals.canary.load']\n"
        "sys.exit(1 if loaded else 0)\n"
    )

    assert subprocess.run([sys.executable, "-I", "-c", probe], check=False).returncode == 0


def _alarm_read(world: World) -> object:
    return topic_alarm(LocalFSStore(world.root), TOPIC, world.loop)


def test_the_typed_alarm_is_the_alarms_own_type(tmp_path: Path) -> None:
    fired_alarm = _alarm_read(fired_world(tmp_path / "f"))
    quiet_alarm = _alarm_read(quiet_world(tmp_path / "q"))
    unarmed_alarm = _alarm_read(unarmed_world(tmp_path / "u"))

    assert isinstance(fired_alarm, AlarmFired) and isinstance(quiet_alarm, AlarmQuiet)
    assert unarmed_alarm == AlarmUnarmed(LookReason.NO_BAND)


# --- helpers ----------------------------------------------------------------------------------


def _alarm(report: dict[str, object]) -> dict[str, object]:
    alarm = report["alarm"]
    assert isinstance(alarm, dict)
    return alarm


def _band_of(report: dict[str, object]) -> dict[str, object]:
    band = report["band"]
    assert isinstance(band, dict)
    return {key: value for key, value in band.items() if key not in ("state", "reason")}


def _reading_id(number: int) -> str:
    return f"20261213T10{number:02d}00Z-{number:08x}"


def _first_question_text() -> str:
    return json.loads(canary_body(QUESTIONS).splitlines()[0])["question"]
