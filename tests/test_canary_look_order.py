"""The newest look is the one with the greatest look number, wherever it is decided.

The writer of a look assigns its number inside the vault's lock; the reading's id is drawn
before the lock, from the clock and a random suffix, so two looks recorded in the same second
sort by the suffix. Every world here is built so that the ids sort AGAINST the numbers: the
later look carries the smaller id, and an order taken from the id or the time reads it as the
older. Each case is worked out by hand from the inputs.
"""

from pathlib import Path

from test_canary_alarm_on_read import (
    _decided,
    _read,
    _reading,
    _scored,
    fired,
    quiet,
)
from test_canary_alarm_on_read import (
    unarmed as unarmed_reading,
)
from test_status_canary import World, build

from knotica.core.canary_alarm import AlarmFired, AlarmQuiet, AlarmUnarmed
from knotica.core.canary_looks import in_look_order
from knotica.core.comparison import Verdict
from knotica.core.records.canary import (
    DecidedState,
    LookOutcome,
    LookReason,
    MainWord,
    UnscoredReading,
)
from knotica.core.status_canary import metrics_canary
from knotica.store.local import LocalFSStore
from test_canary_records import reading
from test_status_canary import TOPIC, _alarm

HIGH = 7


def same_second(number: int) -> str:
    """An id recorded in one fixed second whose suffix falls as the look number rises."""
    return f"20261213T100000Z-{0xFFFFFFFF - number:08x}"


def look_ids(*numbers: int) -> tuple[str, ...]:
    return tuple(same_second(number) for number in numbers)


# --- the alarm on read --------------------------------------------------------------------


def test_the_newest_of_two_fired_looks_is_the_one_with_the_greater_number() -> None:
    first = fired(1, HIGH, reading_id=same_second(1), standard_errors=-4.5)
    second = fired(2, HIGH, reading_id=same_second(2), standard_errors=-6.0)

    alarm = _read(second, first)

    assert alarm == AlarmFired(
        rests_on=look_ids(1, 2), generation=HIGH, word=MainWord.HELD, standard_errors=-6.0
    )


def test_a_newest_look_that_is_unarmed_decides_though_its_id_sorts_before_an_older_quiet_one() -> (
    None
):
    older = quiet(1, HIGH, reading_id=same_second(1))
    newer = _scored(
        2,
        unarmed_reading(2, LookReason.UNPAIRED).result.alarm,  # type: ignore[union-attr]
        None,
        reading_id=same_second(2),
    )

    assert _read(older, newer) == AlarmUnarmed(LookReason.UNPAIRED)


def test_a_quiet_alarm_rests_on_its_looks_in_the_order_of_their_numbers() -> None:
    low = quiet(1, HIGH, reading_id=same_second(1))
    high = quiet(2, HIGH, reading_id=same_second(2))

    assert _read(high, low) == AlarmQuiet(rests_on=look_ids(1, 2), generation=HIGH)


# --- the report ---------------------------------------------------------------------------


def scored_at(number: int, scalar: float, world: World):  # type: ignore[no-untyped-def]
    result = quiet(number, HIGH).result
    assert hasattr(result, "per_question")
    return _reading(
        number,
        type(result)(
            scalar=scalar,
            per_question=tuple(
                type(question)(
                    id=question.id, qa_accuracy=scalar, citation_validity=scalar, quality=scalar
                )
                for question in result.per_question
            ),
            paired_generation=HIGH,
            alarm=result.alarm,
            loss=result.loss,
        ),
        reading_id=same_second(number),
        canary_manifest_sha=world.sha,
    )


def test_the_report_reads_the_scalar_of_the_look_with_the_greater_number(tmp_path: Path) -> None:
    world = build(tmp_path)
    world.look(scored_at(1, 0.6, world))
    world.look(scored_at(2, 0.7, world))

    assert world.report()["scalar"] == 0.7


def test_a_quiet_message_follows_the_newest_look_the_alarm_rests_on(tmp_path: Path) -> None:
    world = build(tmp_path)
    fell = _decided(DecidedState.QUIET, HIGH, verdict=Verdict.WORSE, word=MainWord.FELL)
    held = _decided(DecidedState.QUIET, HIGH)
    world.look(_scored(1, fell, HIGH, reading_id=same_second(1), canary_manifest_sha=world.sha))
    world.look(_scored(2, held, HIGH, reading_id=same_second(2), canary_manifest_sha=world.sha))

    message = str(_alarm(world.report())["message"])

    assert "so did the main set's answers" not in message


def test_the_attention_views_list_of_looks_is_in_the_order_of_their_numbers(
    tmp_path: Path,
) -> None:
    world = build(tmp_path)
    for number in (1, 2, 3):
        world.look(
            quiet(number, HIGH, reading_id=same_second(number), canary_manifest_sha=world.sha)
        )
    world.look(
        _reading(
            4,
            UnscoredReading(outcome=LookOutcome.CEILING),
            reading_id=same_second(4),
            canary_manifest_sha=world.sha,
        )
    )

    listed = metrics_canary(LocalFSStore(tmp_path), TOPIC, world.loop)["readings"]

    assert [entry["reading_id"] for entry in listed] == list(look_ids(1, 2, 3, 4))


# --- the helper the alarm and the report read through ---------------------------------------


def test_in_look_order_sorts_by_number_whatever_the_ids_say() -> None:
    later = reading(reading_id=same_second(2), look=2)
    earlier = reading(reading_id=same_second(1), look=1)

    assert in_look_order([later, earlier]) == (earlier, later)
