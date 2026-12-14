"""What a canary look and a canary measurement print: previews, runs and refusals, word for word.

Every value is invented. The wordings are the interface design's mockups; a look prints
aggregates, never a per-question row, and a look that was not scored prints no score of any
kind. The closed-value census over these values is ``test_canary_output.py``'s; here it is
shown to name a bare string put on a copy of each.
"""

import ast
import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_canary_measurement_record import measurement, stopped_after_one
from test_canary_output import bare_fields
from test_canary_records import READING_ID, decided, loss, main_side, reading, scored_result

from knotica.core.band import CanaryBand, CanaryInUse, CanaryNoBand, CanaryStale, Multiples
from knotica.core.comparison import Verdict
from knotica.core.records.canary import (
    DecidedState,
    LookOutcome,
    LookReason,
    MainWord,
    Unarmed,
    UnscoredReading,
)
from knotica.core.records.canary_measurement import CanaryMeasurement, StopReason
from knotica.evals.canary import look_output
from knotica.evals.canary.alarm_tables import VaultRef
from knotica.evals.canary.look_output import (
    CanaryBandView,
    JudgeWorker,
    LookPreview,
    LookRecorded,
    MeasurementPreview,
    MeasurementRecorded,
)
from knotica.evals.canary.output import (
    LocalPath,
    Refused,
    RefusalReason,
    TopicName,
    VaultName,
    render,
)
from knotica.evals.canary.refusals import CommitFailure, refusal
from knotica.evals.canary.seal import CommitSha, Digest
from knotica.evals.canary.summary import ModelName

SRC = Path(__file__).resolve().parent.parent / "src" / "knotica" / "evals" / "canary"
TOPIC = TopicName("memory-core")
COMMIT = CommitSha("3bef923a" + "0" * 32)
BASELINE_COMMIT = CommitSha("9dc7c25e" + "0" * 32)
CANARY_SHA = Digest("9f2c4b7e" + "0" * 56)
MODELS = JudgeWorker(judge=ModelName("claude-sonnet-5"), worker=ModelName("claude-haiku-4-5"))
RECORD_PATH = "agentic-systems/.knotica/canary/readings/20261213T101500Z-1a2b3c4d.json"
STALE = CanaryStale(
    CanaryBand(
        spread=0.0061,
        spread_upper=0.0079,
        repeats=10,
        questions=42,
        measurement_ids=("cm-1", "cm-2"),
        harness_version="h-1",
        judge_samples=3,
        canary_manifest_sha="f" * 64,
        adopted_at=datetime(2026, 12, 12, 9, 0, tzinfo=UTC),
        multiples=Multiples(),
    ),
    "canary-set",
)
IN_USE = CanaryInUse(STALE.band)
BAND = CanaryBandView.of(IN_USE)


def _out(value: object, as_json: bool = False) -> str:
    return render(value, as_json).stdout  # type: ignore[arg-type]


def _err(value: object) -> str:
    return render(value, False).stderr  # type: ignore[arg-type]


def _json(value: object) -> dict[str, object]:
    return json.loads(_out(value, True))


# --- A look's preview -------------------------------------------------------------------------


def look_preview(**changes: object) -> LookPreview:
    base: dict[str, object] = {
        "topic": TOPIC,
        "commit": COMMIT,
        "why": "main-reading",
        "canary_sha": CANARY_SHA,
        "questions": 42,
        "paired": 2,
        "band": BAND,
        "looks": 3,
        "models": MODELS,
        "max_usd": 10.0,
        "max_total_tokens": 5_000_000,
        "estimated_usd": 1.04,
        "estimate_basis": "last-canary",
    }
    return LookPreview(**{**base, **changes})  # type: ignore[arg-type]


def test_a_look_previews_its_pairing_its_band_its_ceilings_and_the_amount_to_confirm() -> None:
    assert _out(look_preview()) == (
        "knotica eval --canary    topic: memory-core    (preview)\n"
        "\n"
        "  canary             42 questions · sha256 9f2c4b7e…\n"
        "  commit             git:3bef923a  (the newest main reading's)\n"
        "  paired with        main generation 2\n"
        "  canary band        ± 0.0061 in use\n"
        "  looks so far       3 at this canary set; this would be look 4\n"
        "  judge              claude-sonnet-5\n"
        "  worker             claude-haiku-4-5\n"
        "  ceiling per run    $10.00 and 5000000 tokens\n"
        "  estimated cost     $1.040000    (basis: last-canary)\n"
        "\n"
        "  Preview only: no model was called and nothing was written.\n"
        "  To run it, repeat the command with --confirm-usd 1.300000 (or more).\n"
        "  The amount leaves a quarter above the estimate, because the run stops at what you confirm.\n"
        "  Every look is counted and recorded, whatever its outcome."
    )


def test_a_look_that_is_paired_with_nothing_says_it_cannot_fire_or_clear_the_alarm() -> None:
    text = _out(look_preview(paired=None))

    assert (
        "  paired with        none: no main reading at this commit on the current instrument "
        "(the look cannot fire or clear the alarm)\n"
    ) in text


@pytest.mark.parametrize(
    ("why", "words"),
    [
        ("main-reading", "(the newest main reading's)"),
        ("ref", "(--ref)"),
        ("head", "(the vault's head: no main reading yet)"),
    ],
)
def test_a_looks_preview_says_why_it_looks_at_that_commit(why: str, words: str) -> None:
    assert f"  commit             git:3bef923a  {words}\n" in _out(look_preview(why=why))


@pytest.mark.parametrize(
    ("band", "words"),
    [
        (None, "(no canary band in use: "),
        (CanaryBandView.of(STALE), "(no canary band in use: the adopted band is stale; "),
    ],
)
def test_a_looks_preview_says_when_no_band_applies_and_that_the_look_cannot_fire(
    band: CanaryBandView | None, words: str
) -> None:
    text = " ".join(_out(look_preview(band=band)).split())

    assert f"canary band {words}this look cannot fire or clear the alarm, though" in text
    assert "it still records a scalar; to arm the alarm, measure first with --repeats" in text


def test_the_amount_a_preview_asks_for_is_rounded_up_so_that_typing_it_back_is_never_refused() -> (
    None
):
    text = _out(look_preview(estimated_usd=1.0400001))

    assert "$1.040001    (basis" in text and "--confirm-usd 1.300001 (or more)" in text


def test_an_estimate_that_is_a_ceiling_is_the_amount_to_confirm_with_no_room_added() -> None:
    text = _out(look_preview(estimated_usd=10.0, estimate_basis="ceiling"))

    assert "--confirm-usd 10.000000 (or more)" in text
    assert "a quarter above the estimate" not in text


@pytest.mark.parametrize("basis", ["last-canary", "last-evaluation-scaled"])
def test_an_estimate_that_is_what_a_past_run_cost_is_confirmed_with_a_quarter_of_room(
    basis: str,
) -> None:
    """The run stops at the amount, so one equal to what it expects to spend can end it short."""
    preview = measurement_preview(estimated_usd=4.0, estimate_basis=basis)

    assert preview.confirm_usd == 5.0
    assert "  estimated cost     $4.000000" in _out(preview)
    assert "--confirm-usd 5.000000 (or more).\n  The amount leaves a quarter above" in _out(preview)
    assert _json(preview)["confirm_usd"] == 5.0


def test_a_looks_preview_json_is_the_contract_object_in_its_order() -> None:
    document = _json(look_preview())

    assert list(document) == [
        "schema_version", "preview", "topic", "corpus_ref", "paired", "questions", "looks",
        "band", "judge_snapshot", "worker_snapshot", "max_usd", "max_total_tokens",
        "estimated_usd", "estimate_basis", "confirm_usd",
    ]  # fmt: skip
    assert document["corpus_ref"] == f"git:{COMMIT}"
    assert document["band"]["state"] == "in_use"  # type: ignore[index]
    assert document["band"]["adopted_at"] == "2026-12-12T09:00:00Z"  # type: ignore[index]
    assert document["band"]["measurements"] == ["cm-1", "cm-2"]  # type: ignore[index]


def test_a_band_that_is_stale_or_absent_is_said_so_in_the_json() -> None:
    assert _json(look_preview(band=None))["band"] == {"state": "none"}
    stale = _json(look_preview(band=CanaryBandView.of(STALE)))["band"]
    assert (stale["state"], stale["reason"]) == ("stale", "canary-set")  # type: ignore[index]


def test_no_band_view_exists_for_a_status_that_holds_none() -> None:
    assert CanaryBandView.of(CanaryNoBand()) is None


# --- A measurement's preview --------------------------------------------------------------------


def measurement_preview(**changes: object) -> MeasurementPreview:
    base: dict[str, object] = {
        "topic": TOPIC,
        "commit": BASELINE_COMMIT,
        "why": "main-baseline",
        "questions": 42,
        "looks": 3,
        "repeats_asked": 5,
        "models": MODELS,
        "max_usd": 10.0,
        "max_total_tokens": 5_000_000,
        "estimated_usd": 5.2,
        "estimate_basis": "ceiling",
    }
    return MeasurementPreview(**{**base, **changes})  # type: ignore[arg-type]


def test_a_measurement_previews_the_repeat_runs_rows_and_the_looks_it_would_add() -> None:
    assert _out(measurement_preview()) == (
        "knotica eval --canary --repeats    topic: memory-core    (preview)\n"
        "\n"
        "  corpus             git:9dc7c25e  (the main baseline's commit)\n"
        "  questions          42\n"
        "  repeats asked      5\n"
        "  looks so far       3 at this canary set; this run adds up to 5\n"
        "  judge              claude-sonnet-5\n"
        "  worker             claude-haiku-4-5\n"
        "  ceiling per repeat $10.00 and 5000000 tokens\n"
        "  estimated cost     $5.200000    (basis: ceiling)\n"
        "\n"
        "  Preview only: no model was called and nothing was written.\n"
        "  To run it, repeat the command with --confirm-usd 5.200000 (or more)."
    )


@pytest.mark.parametrize(
    ("why", "words"),
    [
        ("main-baseline", "(the main baseline's commit)"),
        ("ref", "(--ref)"),
        ("main-reading", "(the newest main reading's: the main baseline records no commit)"),
        ("head", "(the vault's head)"),
    ],
)
def test_a_measurements_preview_says_why_it_measures_at_that_commit(why: str, words: str) -> None:
    assert f"  corpus             git:9dc7c25e  {words}\n" in _out(measurement_preview(why=why))


def test_a_measurements_preview_json_is_the_repeat_modes_with_the_looks_added() -> None:
    document = _json(measurement_preview())

    assert list(document) == [
        "schema_version", "preview", "topic", "corpus_ref", "questions", "repeats_asked",
        "judge_snapshot", "worker_snapshot", "max_usd", "max_total_tokens", "estimated_usd",
        "estimate_basis", "confirm_usd", "looks",
    ]  # fmt: skip
    assert (document["preview"], document["looks"]) == (True, 3)


# --- A scored look -----------------------------------------------------------------------------


def fired_look(**changes: object) -> LookRecorded:
    alarm = decided(
        state=DecidedState.FIRED,
        verdict=Verdict.WORSE,
        standard_errors=-3.44,
        main=main_side(generation=2, word=MainWord.HELD),
    )
    result = scored_result(alarm=alarm, paired_generation=2, loss=loss(
        detectable_loss=0.0246,
        detectable_loss_questions=0.0492,
        detectable_loss_upper=0.0291,
        detectable_loss_upper_questions=0.0582,
    ))  # fmt: skip
    return LookRecorded.from_record(reading(result, look=4), BAND)


def test_a_scored_look_prints_its_scalar_its_decision_its_loss_and_where_its_record_is() -> None:
    assert _out(fired_look()) == (
        "knotica eval --canary    topic: agentic-systems\n"
        "\n"
        "  canary scalar      0.8000 ± 0.0061\n"
        "  this look          fired -- the canary fell 3.4 standard errors below its baseline;\n"
        "                     the main set's answers held (main generation 2)\n"
        "  detectable loss    0.0291, about 0.1 questions (at the band's upper bound)\n"
        "  look               4 at this canary set    outcome scored\n"
        "  commit             git:aaaaaaaa    paired with main generation 2\n"
        "  cost               $0.4200\n"
        f"  reading            {RECORD_PATH}"
    )


def test_a_scored_look_prints_neither_the_alarm_as_it_reads_now_nor_the_central_loss() -> None:
    text = _out(fired_look())

    assert "alarm now" not in text and "0.0246" not in text and "0.0492" not in text
    assert "per-question" not in text and "canary-0" not in text


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        (
            {"state": DecidedState.QUIET, "verdict": Verdict.WITHIN_NOISE},
            "quiet -- the canary is within its noise of its baseline; the main set's answers rose",
        ),
        (
            {"state": DecidedState.QUIET, "verdict": Verdict.WORSE},
            "quiet -- the canary fell, and so did the main set's answers (not the alarm's case)",
        ),
    ],
)
def test_a_quiet_look_says_whether_the_canary_fell_with_the_main_sets_answers(
    changes: dict[str, object], words: str
) -> None:
    alarm = decided(**changes, main=main_side(word=MainWord.ROSE, verdict=Verdict.BETTER))
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm), look=4), BAND)

    assert f"  this look          {words}\n" in _out(look) + "\n"


def test_a_fired_look_reads_the_word_the_main_sets_answers_took() -> None:
    alarm = decided(
        state=DecidedState.FIRED,
        verdict=Verdict.WORSE,
        standard_errors=-2.04,
        main=main_side(generation=7, word=MainWord.ROSE, verdict=Verdict.BETTER),
    )
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm)), BAND)

    assert (
        "fired -- the canary fell 2.0 standard errors below its baseline;\n"
        "                     the main set's answers rose (main generation 7)"
    ) in _out(look)


@pytest.mark.parametrize("reason", list(LookReason))
def test_an_unarmed_look_says_why_in_the_words_the_reports_use(reason: LookReason) -> None:
    alarm = Unarmed(reason=reason, adopted_at=None)
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm, loss=None)), None)

    line = next(row for row in _out(look).splitlines() if row.startswith("  this look"))

    assert line.startswith(f"  this look          unarmed ({reason.value}) -- ")
    assert line.endswith(".")
    assert "git:" not in line


def test_the_look_that_is_unarmed_for_no_band_says_the_measured_noise_is_a_persons_act() -> None:
    alarm = Unarmed(reason=LookReason.NO_BAND, adopted_at=None)
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm, loss=None)), None)

    assert (
        "  this look          unarmed (no-band) -- no canary band is in use. A person measures "
        "the canary's noise and puts its band into use.\n"
    ) in _out(look) + "\n"


@pytest.mark.parametrize(
    ("band", "line"),
    [
        (BAND, "0.8000 ± 0.0061"),
        (None, "0.8000 (no canary band in use)"),
        (CanaryBandView.of(STALE), "0.8000 (no canary band in use: the adopted band is stale)"),
    ],
)
def test_the_canary_scalars_line_names_the_band_it_was_decided_under(
    band: CanaryBandView | None, line: str
) -> None:
    alarm = Unarmed(reason=LookReason.NO_BAND, adopted_at=None)
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm, loss=None)), band)

    assert f"  canary scalar      {line}\n" in _out(look)


def test_the_loss_is_printed_only_when_the_record_holds_one() -> None:
    alarm = Unarmed(reason=LookReason.UNPAIRED, adopted_at=None)
    look = LookRecorded.from_record(reading(scored_result(alarm=alarm, loss=None)), BAND)

    assert "detectable loss" not in _out(look)
    assert _json(look)["detectable_loss_upper"] is None


def test_an_unpaired_look_says_it_was_paired_with_none() -> None:
    result = scored_result(
        paired_generation=None,
        alarm=Unarmed(reason=LookReason.UNPAIRED, adopted_at=None),
        loss=None,
    )

    assert "paired with none\n" in _out(LookRecorded.from_record(reading(result), BAND)) + "\n"


def test_a_scored_looks_json_is_the_contract_object_without_the_next_parts_keys() -> None:
    document = _json(fired_look())

    assert list(document) == [
        "schema_version", "preview", "topic", "reading_id", "record_path", "corpus_ref",
        "paired_generation", "look", "outcome", "scalar", "detectable_loss_upper",
        "detectable_loss_upper_questions", "cost_usd", "alarm",
    ]  # fmt: skip
    assert (document["outcome"], document["look"], document["scalar"]) == ("scored", 4, 0.8)
    assert document["detectable_loss_upper"] == 0.0291
    assert document["alarm"]["state"] == "fired"  # type: ignore[index]
    assert document["alarm"]["main"]["word"] == "held"  # type: ignore[index]
    assert "detectable_loss" not in document and "canary" not in document


def test_the_central_loss_is_in_no_output_in_any_form() -> None:
    assert "detectable_loss_questions" not in _out(fired_look(), True)
    assert "0.0246" not in _out(fired_look(), True)


# --- A look that was not scored ------------------------------------------------------------------

UNSCORED_WORDS = {
    LookOutcome.CEILING: "a per-run limit was reached; no score is recorded",
    LookOutcome.FAILED: "a request failed or a question could not be graded; no score is recorded",
    LookOutcome.INTERRUPTED: "the run was interrupted; no score is recorded",
}


@pytest.mark.parametrize("outcome", list(UNSCORED_WORDS))
def test_a_look_that_was_not_scored_prints_its_outcome_and_no_score_of_any_kind(
    outcome: LookOutcome,
) -> None:
    look = LookRecorded.from_record(
        reading(UnscoredReading(outcome=outcome), look=4, cost_usd=10.221), BAND
    )

    assert _out(look) == (
        "knotica eval --canary    topic: agentic-systems\n"
        "\n"
        f"  outcome            {outcome.value}: {UNSCORED_WORDS[outcome]}\n"
        "  look               4 at this canary set (counted)\n"
        "  cost               $10.2210\n"
        f"  reading            {RECORD_PATH}"
    )
    assert _err(look) == f"Stopped: {outcome.value}"


@pytest.mark.parametrize("outcome", list(UNSCORED_WORDS))
def test_an_unscored_looks_json_holds_nulls_where_a_score_would_be(outcome: LookOutcome) -> None:
    look = LookRecorded.from_record(reading(UnscoredReading(outcome=outcome), look=4), BAND)

    document = _json(look)

    assert document["outcome"] == outcome.value
    for key in ("scalar", "paired_generation", "detectable_loss_upper", "alarm"):
        assert document[key] is None, key


def test_a_scored_look_has_nothing_on_standard_error() -> None:
    assert _err(fired_look()) == ""


# --- No route to the screen but a committed record ------------------------------------------------


@pytest.mark.parametrize(
    "built",
    [fired_look(), MeasurementRecorded.from_record(measurement())],
    ids=["look", "measurement"],
)
def test_a_look_has_no_constructor_only_the_committed_record_builds_one(built: object) -> None:
    every_field = {f.name: getattr(built, f.name) for f in dataclasses.fields(built)}  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        type(built)(**every_field)


def test_what_a_look_holds_is_what_its_record_holds() -> None:
    record = reading(look=9)

    look = LookRecorded.from_record(record, None)

    assert (look.topic, look.reading_id, look.look, look.cost_usd) == (
        record.topic,
        READING_ID,
        9,
        record.cost_usd,
    )
    assert look.record_path == LocalPath(record.record_path)


def test_the_census_names_a_bare_string_put_on_a_copy_of_each_value_of_a_look() -> None:
    probes = [
        dataclasses.make_dataclass(
            value.__name__, [("note", str)], bases=(value,), frozen=True, kw_only=True, init=False
        )
        for value in (LookPreview, LookRecorded, MeasurementPreview, MeasurementRecorded)
    ]

    assert [bare.split(".")[1] for bare in bare_fields(tuple(probes))] == ["note"] * 4


# --- A measurement ------------------------------------------------------------------------------------


def test_a_measurement_that_kept_every_repeat_prints_its_runs_and_what_to_do_next() -> None:
    record = measurement(repeats_asked=3)

    text = _out(MeasurementRecorded.from_record(record))

    assert text == (
        "knotica eval --canary --repeats    topic: agentic-systems\n"
        "\n"
        "  corpus             git:aaaaaaaa\n"
        "  repeats            3 kept of 3 asked    looks 4 to 6 at this canary set\n"
        "  runs               look 4 scored · look 5 scored · look 6 scored\n"
        "  spent              $0.3000\n"
        "  measurement id     20261213T120000Z-5e6f7a8b\n"
        "  record path        agentic-systems/.knotica/canary/measurements/20261213T120000Z-5e6f7a8b.json\n"
        "\n"
        "  Next: measure again on another day, at this commit (git:aaaaaaaa): knotica improve "
        "eval --canary --repeats 3 --ref aaaaaaaa --topic agentic-systems"
    )


def test_a_measurement_prints_no_spread_no_mean_and_no_scalar() -> None:
    done = MeasurementRecorded.from_record(measurement())

    table = _out(done).split("Next:")[0]
    keys = " ".join(_json(done))

    for word in ("spread", "mean", "scalar", "flip"):
        assert word not in table and word not in keys, word


def test_a_measurement_stopped_after_one_repeat_is_still_recorded_and_says_so() -> None:
    done = MeasurementRecorded.from_record(stopped_after_one())

    assert "  recorded           one kept repeat: too few for a spread, still counted\n" in _out(
        done
    )
    assert "Next:" not in _out(done)
    assert _err(done) == "Stopped: failed"


def test_a_measurement_that_kept_no_repeat_says_so() -> None:
    record = _measurement_that_kept_none()

    text = _out(MeasurementRecorded.from_record(record))

    assert "  recorded           no kept repeat: nothing to pool, still counted\n" in text
    assert "  runs               look 1 interrupted\n" in text
    assert "  repeats            0 kept of 5 asked    look 1 at this canary set\n" in text


def _measurement_that_kept_none() -> CanaryMeasurement:
    from knotica.core.records.canary_measurement import CanaryRun

    return measurement(
        repeats_asked=5,
        repeats=0,
        stopped_reason=StopReason.INTERRUPTED,
        runs=(CanaryRun(look=1, outcome=LookOutcome.INTERRUPTED, cost_usd=0.3, scalar=None),),
        per_question=tuple(
            dataclasses.replace(row, scores=(), rates=None) for row in measurement().per_question
        ),
        summary=None,
    )


def test_a_measurements_json_is_the_repeat_modes_run_object_with_its_runs_and_looks() -> None:
    document = _json(MeasurementRecorded.from_record(stopped_after_one()))

    assert list(document) == [
        "schema_version", "preview", "topic", "corpus_ref", "repeats_asked", "repeats",
        "stopped_reason", "cost_usd", "measurement_id", "record_path", "runs", "looks",
    ]  # fmt: skip
    assert document["runs"] == [
        {"look": 1, "outcome": "scored"},
        {"look": 2, "outcome": "failed"},
    ]
    assert (document["looks"], document["stopped_reason"]) == (2, "failed")


# --- The refusals ---------------------------------------------------------------------------------------


def test_a_topic_with_no_canary_is_refused_with_what_a_person_does_first() -> None:
    printed = refusal(Refused(reason=RefusalReason.NO_CANARY, topic=TOPIC))

    assert printed == (
        "knotica: topic memory-core has no frozen canary.\n"
        "To fix: a person generates candidates (knotica improve eval --canary --bootstrap "
        "--topic memory-core, previewed first), then freezes them "
        "(knotica improve freeze --canary --topic memory-core)."
    )


def test_records_missing_at_a_commit_are_counted_and_never_named() -> None:
    refused = Refused(reason=RefusalReason.RECORDS_MISSING, ids=(COMMIT,), counts=(2, 42))

    assert refusal(refused) == (
        "knotica: the canary cannot be measured at git:3bef923a: 2 of its 42 source records "
        "are not in the vault at that commit. No request was made.\n"
        "To fix: measure at a commit that holds them (--ref <commit>); the alarm stays unarmed "
        "until the canary's baseline and the main baseline lie at one commit."
    )
    assert render(refused, False) == ("", refusal(refused))


@pytest.mark.parametrize(
    ("failure", "words"),
    [
        (CommitFailure.LOCK_BUSY, "the vault is locked by another process"),
        (CommitFailure.ACCESS_DENIED, "only a person may record a look"),
        (CommitFailure.GIT_ERROR, "git refused the commit"),
        (CommitFailure.REFUSED, "the vault refused the record"),
    ],
)
def test_a_look_whose_record_could_not_be_committed_says_it_is_not_counted_and_shows_no_score(
    failure: CommitFailure, words: str
) -> None:
    printed = render(Refused(reason=RefusalReason.COMMIT_FAILED, commit_failure=failure), True)

    assert printed.stdout == ""
    assert printed.stderr.startswith(
        f"knotica: the canary reading could not be committed: {words}. "
        "The look is not counted and nothing of its score is shown.\nTo fix: "
    )


def test_a_refusal_holds_what_its_sentence_names_and_nothing_a_reason_does_not() -> None:
    with pytest.raises(ValueError, match="names the topic"):
        Refused(reason=RefusalReason.NO_CANARY)
    with pytest.raises(ValueError, match="names"):
        Refused(reason=RefusalReason.RECORDS_MISSING, ids=(COMMIT,), counts=(2,))
    with pytest.raises(ValueError, match="why the vault would not commit"):
        Refused(reason=RefusalReason.COMMIT_FAILED)
    with pytest.raises(ValueError, match="why the vault would not commit"):
        Refused(reason=RefusalReason.FAILED, commit_failure=CommitFailure.GIT_ERROR)


def test_a_commit_failure_cannot_be_built_from_text() -> None:
    with pytest.raises(ValueError):
        CommitFailure("the vault said: what does the third paragraph say?")


# --- The modules ------------------------------------------------------------------------------------------


def _importers(module: str) -> list[str]:
    found = []
    for path in sorted((SRC.parent.parent).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [node.module or "", *[f"{node.module}.{a.name}" for a in node.names]]
                if isinstance(node, ast.ImportFrom)
                else [a.name for node in [node] for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            if any(name.endswith(f"canary.{module}") for name in names):
                found.append(path.name)
    return sorted(set(found))


def test_the_values_of_a_look_are_imported_by_its_acts_its_command_and_its_renderer_alone() -> None:
    # The acts and the command build the values; the renderer and the layouts print them.
    assert _importers("look_output") == [
        "eval_canary.py",
        "eval_canary_looks.py",
        "look.py",
        "look_tables.py",
        "measure.py",
        "output.py",
    ]
    assert _importers("look_tables") == ["output.py"]


@pytest.mark.parametrize("name", ["look_output.py", "look_tables.py"])
def test_no_module_of_a_look_passes_five_hundred_lines(name: str) -> None:
    assert (SRC / name).read_text(encoding="utf-8").count("\n") <= 500


def test_the_modules_of_a_look_name_no_pipeline_document() -> None:
    for name in ("look_output.py", "look_tables.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert "To fix" not in text, name
        assert look_output.JSON_SCHEMA_VERSION == 1


# --- What a person is told to do next, and which vault an act is on ------------------------------


def test_a_second_measurement_at_the_commit_names_the_two_ids_to_put_into_use() -> None:
    record = measurement(repeats_asked=3)
    earlier = look_output.RecordId("20261212T120000Z-1a2b3c4d")

    text = _out(MeasurementRecorded.from_record(record).after(earlier))

    assert (
        f"  Next: put these two measurements, taken at git:aaaaaaaa, into use: knotica improve "
        f"loop --topic agentic-systems --adopt-band {earlier} {record.measurement_id} --canary "
        "--baseline-from mean"
    ) in text
    assert "<id>" not in text and "measure again" not in text


@pytest.mark.parametrize("preview", [look_preview, measurement_preview])
def test_a_preview_names_the_vault_it_acts_on(preview: object) -> None:
    named = VaultRef(name=VaultName("main"), path=LocalPath("/v/main"), chosen_by="default")

    text = _out(preview(vault=named))  # type: ignore[operator]

    assert (
        "  vault              main  /v/main  (the configuration's default; --vault names another)"
        in text
    )
    shown = _json(preview(vault=named))["vault"]  # type: ignore[operator]
    assert shown == {"name": "main", "path": "/v/main", "chosen_by": "default"}
    assert "vault" not in _json(preview())  # type: ignore[operator]


def test_a_look_recorded_ceiling_names_the_limit_it_met_and_how_to_raise_it() -> None:
    look = LookRecorded.from_record(
        reading(UnscoredReading(outcome=LookOutcome.CEILING), look=4, cost_usd=0.0067), BAND
    )
    met = look_output.CeilingMet.of(0.0067, max_usd=0.001, confirmed_usd=0.01, max_total_tokens=5)

    text = _out(look.passed(met))

    assert (
        "  outcome            ceiling: the look cost $0.0067, reaching --max-usd $0.0010 (requests in flight finished); no score is recorded"
        in text
    )
    assert "  Next: look again with a higher --max-usd; this look stays counted." in text


def test_a_look_past_its_token_limit_says_the_limit_was_found_when_the_look_ended() -> None:
    look = LookRecorded.from_record(
        reading(UnscoredReading(outcome=LookOutcome.CEILING), look=4, cost_usd=0.0067), BAND
    )
    met = look_output.CeilingMet.of(0.0067, max_usd=0.02, confirmed_usd=0.01, max_total_tokens=500)

    assert (
        "ceiling: the look cost $0.0067, past --max-total-tokens 500 (found when it ended); "
        "no score is recorded"
    ) in _out(look.passed(met))


@pytest.mark.parametrize(
    ("spent", "kind"),
    [(0.02, "--max-usd"), (0.012, "--confirm-usd"), (0.004, "--max-total-tokens")],
)
def test_the_limit_a_look_met_is_the_first_its_spend_reached(spent: float, kind: str) -> None:
    met = look_output.CeilingMet.of(spent, max_usd=0.02, confirmed_usd=0.01, max_total_tokens=500)

    assert met.kind == kind


def test_an_unarmed_look_prints_no_figure_of_what_it_could_have_caught() -> None:
    alarm = Unarmed(reason=LookReason.MAIN_BASELINE_COMMIT, adopted_at=None)
    result = scored_result(alarm=alarm, loss=loss())
    look = LookRecorded.from_record(reading(result), BAND)

    assert "detectable loss" not in _out(look)
    assert _json(look)["detectable_loss_upper"] is not None


def test_the_line_for_requests_still_in_flight_is_built_by_the_looks_renderer() -> None:
    from knotica.evals.canary.output import unawaited_note

    assert unawaited_note(2) == (
        "2 request(s) were still in flight when the wait for them ended; "
        "their cost, if any, is not in the record."
    )
