"""What the canary's adoption prints: the closed values of ``alarm_tables`` and their lines.

The lines are the interface design's, asserted word for word: the band, the baseline (only
when the adoption set it), the multiples, the conservative loss with its basis, then where the
alarm stands now in the words module's sentence; taken out of use, what that ends. Every value
holds numbers, closed words and the one ``Sentence`` newtype, so nothing of a question has a
field to sit in, and a refusal that is not the adoption's own becomes the closed failure.
"""

import dataclasses
import math
import typing
from datetime import UTC, datetime

import pytest
from test_canary_output import SECRET, _imported_modules, _problems

from knotica.core.band import CanaryBand, CanaryBaseline, CanaryState, Multiples
from knotica.core.canary_words import unarmed_message
from knotica.core.errors import WARNING_CODES, ErrorCode, KnoticaError
from knotica.core.operations.adopt_canary_band import AdoptionRefused
from knotica.evals.canary import alarm_tables
from knotica.evals.canary.alarm_tables import (
    AdoptedBand,
    AdoptedBaseline,
    AdoptedLoss,
    AdoptedMultiples,
    AdoptionDone,
    AdoptionOff,
    AdoptionRefusal,
    AlarmNow,
    Sentence,
    adoption_refusal,
    adoption_result,
)
from knotica.evals.canary.output import IDENTIFIERS, Printed, render
from knotica.evals.canary.refusals import TopicName
from knotica.evals.canary.seal import CommitSha

TOPIC = TopicName("memory-core")
CANARY_COMMIT = "3bef923a" + "0" * 32
MAIN_COMMIT = "9dc7c25e" + "0" * 32
NO_READING = Sentence(unarmed_message("no-reading"))
FIRST_LINE = "knotica loop: canary band for topic=memory-core put into use"
#: What the adoption's own refusals say first, and the closing fix of the main adoption.
CLOSING_FIX = "To fix: name the canary measurements. Nothing was written."


def an_alarm(reason: str = "no-reading", message: Sentence = NO_READING) -> AlarmNow:
    return AlarmNow.of({"state": "unarmed", "reason": reason, "message": message})


def a_loss() -> AdoptedLoss:
    return AdoptedLoss(upper=0.0318, upper_questions=1.3, baseline_runs=10)


def a_done(**changes: object) -> AdoptionDone:
    fields: dict[str, object] = {
        "topic": TOPIC,
        "band": AdoptedBand(spread=0.0061, spread_upper=0.0079, repeats=10, questions=42),
        "baseline": AdoptedBaseline(scalar=0.892, repeats=10, commit=CommitSha(MAIN_COMMIT)),
        "multiples": AdoptedMultiples(better=2.0, worse=2.0, alarm=3.0),
        "loss": a_loss(),
        "alarm": an_alarm(),
    }
    return AdoptionDone(**{**fields, **changes})  # type: ignore[arg-type]


def printed(value: object) -> list[str]:
    result = render(value, False)  # type: ignore[arg-type]
    assert result.stdout == ""
    return result.stderr.split("\n")


# --- put into use: the lines -------------------------------------------------------------


def test_a_band_put_into_use_prints_the_interface_designs_lines_word_for_word() -> None:
    assert printed(a_done()) == [
        FIRST_LINE,
        "  band       ± 0.0061  over 10 kept repeats of 42 questions (upper bound 0.0079)",
        "  baseline   0.8920, mean of 10 repeats, at git:9dc7c25e",
        "  multiples  better 2 · worse 2 · alarm 3",
        "  loss       0.0318, about 1.3 questions: the fall the alarm catches 4 times in 5 "
        "(alarm multiple 3, band upper bound 0.0079, one look against a baseline of 10 runs)",
        "  alarm      unarmed (no-reading): no scored look has been taken under the canary "
        "band now in use. A person takes a canary look.",
    ]


def test_a_band_put_into_use_that_kept_its_baseline_prints_no_baseline_line() -> None:
    lines = printed(a_done(baseline=None))

    assert [line.split()[0] for line in lines[1:]] == ["band", "multiples", "loss", "alarm"]


def test_a_band_with_no_loss_figure_prints_no_loss_line() -> None:
    lines = printed(a_done(loss=None))

    assert [line.split()[0] for line in lines[1:]] == ["band", "baseline", "multiples", "alarm"]


def test_multiples_print_without_a_trailing_zero_and_keep_a_fraction() -> None:
    done = a_done(multiples=AdoptedMultiples(better=1.5, worse=0.0, alarm=3.25))

    assert printed(done)[3] == "  multiples  better 1.5 · worse 0 · alarm 3.25"


def test_the_alarm_line_names_the_reason_and_the_two_commits_when_the_baselines_differ() -> None:
    message = Sentence(
        unarmed_message(
            "main-baseline-commit", canary_commit=CANARY_COMMIT, main_commit=MAIN_COMMIT
        )
    )

    line = printed(a_done(alarm=an_alarm("main-baseline-commit", message)))[-1]

    assert line == (
        "  alarm      unarmed (main-baseline-commit): the canary's baseline (git:3bef923a) and "
        "the main baseline (git:9dc7c25e) were taken at different commits. A person measures "
        "the canary at git:9dc7c25e and puts its band into use again."
    )


@pytest.mark.parametrize(
    ("report", "line"),
    [
        (
            {"state": "quiet", "message": "Quiet: the look held."},
            "  alarm      quiet: the look held.",
        ),
        (
            {
                "state": "fired",
                "message": "The canary fell 5.0 standard errors.",
                "rests_on": ["20261201T100000Z-00000001"],
                "generation": 7,
                "fix": "A person decides.",
            },
            "  alarm      fired, resting on reading 20261201T100000Z-00000001 at main "
            "generation 7: a look at the same or a lower generation does not clear it",
        ),
        ({"state": "none"}, "  alarm      none: the topic has no frozen canary"),
    ],
    ids=["quiet", "fired", "none"],
)
def test_every_state_of_the_alarm_has_its_line(report: dict[str, object], line: str) -> None:
    assert printed(a_done(alarm=AlarmNow.of(report)))[-1] == line


def test_the_json_flag_changes_nothing_for_an_adoption() -> None:
    assert render(a_done(), True) == render(a_done(), False)


# --- taken out of use ----------------------------------------------------------------


def test_a_band_taken_out_of_use_says_so_and_what_that_ends() -> None:
    alarm = an_alarm("no-band", Sentence(unarmed_message("no-band")))

    assert printed(AdoptionOff(topic=TOPIC, alarm=alarm)) == [
        "knotica loop: canary band for topic=memory-core taken out of use; its baseline is kept",
        "  ends       the alarm for this band: it reads unarmed, a firing that stood ends with "
        "it, and the looks taken under the band no longer decide the alarm (they stay counted "
        "among this set's looks)",
        "  alarm      unarmed (no-band): no canary band is in use. A person measures the "
        "canary's noise and puts its band into use.",
    ]


# --- a refusal -------------------------------------------------------------------------


def test_a_refusal_prints_its_sentence_and_its_fix_on_one_line() -> None:
    refusal = AdoptionRefusal(
        message=Sentence("adopt_band failed because the topic is not valid."),
        fix=Sentence(CLOSING_FIX),
        denied=False,
    )

    assert render(refusal, False) == Printed(
        "", f"knotica loop: adopt_band failed because the topic is not valid. {CLOSING_FIX}"
    )


def test_a_refusal_of_the_adoption_is_kept_and_any_other_failure_is_the_closed_one() -> None:
    own = AdoptionRefused(ErrorCode.INVALID_ARGUMENT, "no measurement was named.", CLOSING_FIX)
    foreign = KnoticaError(ErrorCode.INVALID_ARGUMENT, SECRET)

    assert adoption_refusal(own) == AdoptionRefusal(
        message=Sentence(own.message), fix=Sentence(CLOSING_FIX), denied=False
    )
    assert adoption_refusal(foreign) is None


def test_the_writers_refusal_of_a_principal_that_is_not_a_person_is_kept_as_denied() -> None:
    writer = KnoticaError(
        ErrorCode.ACCESS_DENIED,
        "band-adopt is an instrument commit, which a principal of kind agent may not make.",
        "ask the person who owns this vault to make the change.",
    )

    refusal = adoption_refusal(writer)

    assert isinstance(refusal, AdoptionRefusal) and refusal.denied
    assert refusal.message == writer.message


def test_a_topic_the_vault_lacks_is_kept_as_the_adoptions_own_refusal() -> None:
    missing = AdoptionRefused(ErrorCode.TOPIC_NOT_FOUND, "the vault has no topic named x.")

    assert isinstance(adoption_refusal(missing), AdoptionRefusal)


@pytest.mark.parametrize("code", [c for c in ErrorCode if c not in WARNING_CODES])
def test_a_marker_in_a_foreign_error_of_any_code_is_not_kept(code: ErrorCode) -> None:
    assert adoption_refusal(KnoticaError(code, SECRET, SECRET)) is None


# --- the alarm, parsed once ---------------------------------------------------------------


def test_the_alarm_parses_from_the_reports_object_once_and_holds_closed_words() -> None:
    alarm = an_alarm("main-baseline-commit", Sentence("x"))

    assert (alarm.state, alarm.reason, alarm.message) == (
        "unarmed",
        "main-baseline-commit",
        "x",
    )


@pytest.mark.parametrize(
    "report",
    [
        {"state": "armed", "message": "m"},
        {"state": "unarmed", "reason": "no-such-reason", "message": "m"},
        {"state": "unarmed", "message": "m"},
        {"state": "quiet", "reason": "no-reading", "message": "m"},
        {"state": "quiet"},
        {"state": "none", "message": "m"},
        {"state": "unarmed", "reason": "no-band", "message": 3},
    ],
    ids=[
        "state-outside-the-closed-set",
        "reason-outside-the-closed-set",
        "unarmed-without-a-reason",
        "a-reason-on-a-quiet-alarm",
        "a-quiet-alarm-without-its-sentence",
        "a-sentence-on-no-alarm",
        "a-sentence-that-is-not-text",
    ],
)
def test_an_alarm_that_is_not_one_of_the_reports_shapes_is_refused_when_built(
    report: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        AlarmNow.of(report)


# --- from the stored state ----------------------------------------------------------------


def a_state(*, with_baseline: bool = True) -> CanaryState:
    sha = "c" * 64
    band = CanaryBand(
        spread=0.0061,
        spread_upper=0.0079,
        repeats=10,
        questions=42,
        measurement_ids=("20261210T100000Z-aaaa0001",),
        harness_version="h",
        judge_samples=3,
        canary_manifest_sha=sha,
        adopted_at=datetime(2026, 12, 13, tzinfo=UTC),
        multiples=Multiples(better=2.0, worse=2.0, alarm=3.0),
    )
    baseline = CanaryBaseline(
        scalar=0.892,
        baseline_runs=10,
        harness_version="h",
        judge_samples=3,
        canary_manifest_sha=sha,
        baseline_corpus_ref=f"git:{MAIN_COMMIT}",
        measurement_ids=("20261210T100000Z-aaaa0001",),
    )
    return CanaryState(topic="memory-core", band=band, baseline=baseline if with_baseline else None)


def test_a_stored_state_with_the_baseline_just_set_gives_every_line_the_design_names() -> None:
    done = adoption_result(a_state(), "mean", an_alarm())

    rule = (3.0 + 0.8416) * math.sqrt(1 + 1 / 10)
    assert isinstance(done, AdoptionDone)
    assert done.topic == "memory-core"
    assert done.band == AdoptedBand(spread=0.0061, spread_upper=0.0079, repeats=10, questions=42)
    assert done.baseline == AdoptedBaseline(scalar=0.892, repeats=10, commit=MAIN_COMMIT)
    assert done.multiples == AdoptedMultiples(better=2.0, worse=2.0, alarm=3.0)
    assert done.loss is not None and done.loss.baseline_runs == 10
    assert done.loss.upper == pytest.approx(rule * 0.0079, rel=1e-4)
    assert done.loss.upper_questions == pytest.approx(rule * 0.0079 * 42, rel=1e-4)


def test_a_baseline_that_was_kept_is_not_among_the_values_but_still_bases_the_loss() -> None:
    done = adoption_result(a_state(), "keep", an_alarm())

    assert isinstance(done, AdoptionDone)
    assert done.baseline is None
    assert done.loss is not None and done.loss.baseline_runs == 10


def test_a_state_with_no_band_is_the_off_form() -> None:
    state = a_state(with_baseline=False).model_copy(update={"band": None})

    assert adoption_result(state, "keep", an_alarm("no-band")) == AdoptionOff(
        topic=TOPIC, alarm=an_alarm("no-band")
    )


def test_a_band_with_no_baseline_prints_no_loss() -> None:
    done = adoption_result(a_state(with_baseline=False), "keep", an_alarm())

    assert isinstance(done, AdoptionDone) and done.loss is None


# --- what the values may hold ---------------------------------------------------------------


def _own_values() -> tuple[type, ...]:
    return tuple(
        member
        for member in vars(alarm_tables).values()
        if dataclasses.is_dataclass(member)
        and isinstance(member, type)
        and member.__module__ == alarm_tables.__name__
    )


def _open_fields() -> list[str]:
    """``Class.field`` for each field holding anything free: one value holding another is closed."""
    own = _own_values()
    names = {cls.__name__ for cls in own}
    return [
        f"{cls.__name__}.{field.name}"
        for cls in own
        for field in dataclasses.fields(cls)
        if set(_problems(typing.get_type_hints(cls)[field.name])) - names
    ]


def test_every_value_of_the_adoption_is_found_and_holds_no_bare_string() -> None:
    found = {cls.__name__ for cls in _own_values()}

    assert {"AdoptionDone", "AdoptionOff", "AdoptionRefusal", "AlarmNow"} <= found
    assert _open_fields() == []


def test_the_census_finds_a_bare_string_put_on_a_value_of_the_adoption() -> None:
    probe = dataclasses.make_dataclass(
        "AdoptionOff", [("note", str)], bases=(AdoptionOff,), frozen=True, kw_only=True
    )
    assert set(_problems(typing.get_type_hints(probe)["note"])) == {"str"}


def test_the_sentence_is_declared_a_closed_kind_of_string() -> None:
    assert Sentence in IDENTIFIERS


def test_a_marker_in_a_stored_state_cannot_reach_the_lines_because_no_value_holds_free_text() -> (
    None
):
    lines = printed(a_done(alarm=an_alarm("no-band", Sentence(unarmed_message("no-band")))))

    assert SECRET not in "\n".join(lines)


def test_the_layouts_import_neither_the_tables_nor_the_values_of_a_look() -> None:
    """Those two have a pinned list of importers, and the adoption is neither's."""
    imported = _imported_modules(alarm_tables.__file__)

    assert {name for name in imported if name.startswith("knotica")} == {
        "knotica.core.band",
        "knotica.core.canary_alarm",
        "knotica.core.canary_words",
        "knotica.core.errors",
        "knotica.core.operations.adopt_band",
        "knotica.core.operations.adopt_canary_band",
        "knotica.evals.canary.refusals",
        "knotica.evals.canary.seal",
    }


def test_the_module_stays_under_four_hundred_lines() -> None:
    assert alarm_tables.__file__ is not None
    with open(alarm_tables.__file__, encoding="utf-8") as source:
        assert len(source.readlines()) <= 400
