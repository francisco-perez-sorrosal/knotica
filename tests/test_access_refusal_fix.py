"""What a refusal tells the caller to do: one sentence per class and kind, and the canary's and the two switches' own.

The sentences of every unit but the canary's four and the two switches' are pinned word for
word over the whole census, so that giving those a sentence of their own cannot move another
unit's.
"""

from __future__ import annotations

from typing import get_args

import pytest

from knotica.core.access import Refusal
from knotica.core.capabilities import (
    AUTONOMY_UNITS,
    CANARY_UNITS,
    CLASSIFICATION,
    FLOORS_SWITCH_UNITS,
    CapabilityClass,
    CommandUnit,
    Unit,
    census_name,
)
from knotica.core.principal import PrincipalKind

KINDS: tuple[PrincipalKind, ...] = get_args(PrincipalKind)

# Spelled out here, not read from the code, so the pins do not move with the set under test.
CANARY_NAMES = (
    "cli: improve eval --canary --bootstrap",
    "cli: improve eval --canary",
    "cli: improve eval --canary --repeats",
    "cli: improve freeze --canary",
)
CANARY_SENTENCE = (
    "Every act on the canary (generating, freezing, evaluating or measuring it) is a person's"
    " to do; ask the person to make this call."
)
AUTONOMY_NAMES = ("loop.autonomy", "cli: improve loop --autonomy")
AUTONOMY_SENTENCE = (
    "Switching a topic's autonomy is a person's to make: it lets the loop act on the topic"
    " unattended, and its passes may bill; ask the person to make this call."
)
FLOORS_NAMES = ("floors.switch", "cli: improve floors switch")
FLOORS_SENTENCE = (
    "The floors' switch is a person's to turn: on, it lets a failed floor refuse a candidate;"
    " ask the person to make this call."
)
INSTRUMENT_SENTENCE = (
    "The instrument is what knowledge is measured against, and setting it is a person's to do;"
    " ask the person to make this call."
)
UNCLASSIFIED_SENTENCE = (
    "A unit with no capability class is refused to every principal;"
    " give it a class in knotica.core.capabilities."
)

OWN_SENTENCE_NAMES = CANARY_NAMES + AUTONOMY_NAMES + FLOORS_NAMES
OTHER_UNITS = [unit for unit in CLASSIFICATION if census_name(unit) not in OWN_SENTENCE_NAMES]
CANARY = [unit for unit in CLASSIFICATION if census_name(unit) in CANARY_NAMES]
AUTONOMY = [unit for unit in CLASSIFICATION if census_name(unit) in AUTONOMY_NAMES]
FLOORS = [unit for unit in CLASSIFICATION if census_name(unit) in FLOORS_NAMES]
PAIRS = [(unit, kind) for unit in OTHER_UNITS for kind in KINDS]


def pair_id(pair: tuple[Unit, PrincipalKind]) -> str:
    return f"{census_name(pair[0])}-{pair[1]}"


def generic_sentence(cls: CapabilityClass) -> str:
    return (
        f"The call needs a principal that has been granted the {cls} class;"
        " ask a principal that holds it to make the call."
    )


def expected_fix(cls: CapabilityClass, kind: PrincipalKind) -> str:
    return INSTRUMENT_SENTENCE if cls == "instrument" and kind != "human" else generic_sentence(cls)


@pytest.mark.parametrize("pair", PAIRS, ids=pair_id)
def test_every_other_units_sentence_is_the_one_it_has_always_had(
    pair: tuple[Unit, PrincipalKind],
) -> None:
    unit, kind = pair
    cls = CLASSIFICATION[unit]

    assert Refusal(unit, cls, kind).fix == expected_fix(cls, kind)


@pytest.mark.parametrize("pair", PAIRS, ids=pair_id)
def test_every_other_units_refusal_is_one_line_in_the_command_lines_grammar(
    pair: tuple[Unit, PrincipalKind],
) -> None:
    unit, kind = pair
    cls = CLASSIFICATION[unit]

    assert Refusal(unit, cls, kind).command_line() == (
        f"knotica: {census_name(unit)} is of class {cls}, which a principal of kind {kind}"
        f" is not granted. {expected_fix(cls, kind)}"
    )


@pytest.mark.parametrize("kind", KINDS)
def test_a_unit_with_no_class_has_its_own_sentence(kind: PrincipalKind) -> None:
    assert Refusal(CommandUnit("a-command-nobody-classified"), None, kind).fix == (
        UNCLASSIFIED_SENTENCE
    )


def test_the_census_holds_the_four_canary_units() -> None:
    assert len(CANARY) == len(CANARY_NAMES)


def test_the_canary_units_are_declared_as_their_four_census_names() -> None:
    assert CANARY_UNITS == frozenset(CANARY_NAMES)


@pytest.mark.parametrize("unit", CANARY, ids=census_name)
@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "human"])
def test_a_canary_unit_refused_to_a_principal_that_is_not_a_person_gets_the_canary_sentence(
    unit: Unit, kind: PrincipalKind
) -> None:
    refusal = Refusal(unit, CLASSIFICATION[unit], kind)

    assert refusal.fix == CANARY_SENTENCE
    assert refusal.command_line() == (
        f"knotica: {census_name(unit)} is of class instrument, which a principal of kind {kind}"
        f" is not granted. {CANARY_SENTENCE}"
    )


@pytest.mark.parametrize("unit", CANARY, ids=census_name)
def test_a_canary_unit_asked_of_a_person_takes_the_generic_branch(unit: Unit) -> None:
    assert Refusal(unit, "instrument", "human").fix == generic_sentence("instrument")


def test_the_canary_sentence_never_says_how_to_claim_to_be_a_person() -> None:
    lowered = CANARY_SENTENCE.lower()

    assert not any(word in lowered for word in ("principal", "config", "declare", "flag", "env"))


def test_the_adopt_band_mode_is_not_a_canary_unit() -> None:
    assert census_name(CommandUnit("improve loop", "--adopt-band")) not in CANARY_UNITS


def test_the_autonomy_units_are_declared_as_their_census_names() -> None:
    assert AUTONOMY_UNITS == frozenset(AUTONOMY_NAMES)
    assert len(AUTONOMY) == len(AUTONOMY_NAMES)


@pytest.mark.parametrize("unit", AUTONOMY, ids=census_name)
@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "human"])
def test_an_autonomy_unit_refused_to_a_principal_that_is_not_a_person_says_the_switch_is_a_persons(
    unit: Unit, kind: PrincipalKind
) -> None:
    refusal = Refusal(unit, CLASSIFICATION[unit], kind)

    assert refusal.fix == AUTONOMY_SENTENCE
    assert refusal.command_line() == (
        f"knotica: {census_name(unit)} is of class instrument, which a principal of kind {kind}"
        f" is not granted. {AUTONOMY_SENTENCE}"
    )


@pytest.mark.parametrize("unit", AUTONOMY, ids=census_name)
def test_an_autonomy_unit_asked_of_a_person_takes_the_generic_branch(unit: Unit) -> None:
    assert Refusal(unit, "instrument", "human").fix == generic_sentence("instrument")


def test_the_autonomy_sentence_never_says_how_to_claim_to_be_a_person() -> None:
    lowered = AUTONOMY_SENTENCE.lower()

    assert not any(word in lowered for word in ("principal", "config", "declare", "flag", "env"))


def test_the_floors_switch_units_are_declared_as_their_census_names() -> None:
    assert FLOORS_SWITCH_UNITS == frozenset(FLOORS_NAMES)
    assert len(FLOORS) == len(FLOORS_NAMES)


@pytest.mark.parametrize("unit", FLOORS, ids=census_name)
@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "human"])
def test_the_floors_switch_refused_to_a_principal_that_is_not_a_person_says_what_it_does(
    unit: Unit, kind: PrincipalKind
) -> None:
    refusal = Refusal(unit, CLASSIFICATION[unit], kind)

    assert refusal.fix == FLOORS_SENTENCE
    assert refusal.command_line() == (
        f"knotica: {census_name(unit)} is of class instrument, which a principal of kind {kind}"
        f" is not granted. {FLOORS_SENTENCE}"
    )


@pytest.mark.parametrize("unit", FLOORS, ids=census_name)
def test_the_floors_switch_asked_of_a_person_takes_the_generic_branch(unit: Unit) -> None:
    assert Refusal(unit, "instrument", "human").fix == generic_sentence("instrument")


def test_the_floors_sentence_never_says_how_to_claim_to_be_a_person() -> None:
    lowered = FLOORS_SENTENCE.lower()

    assert not any(word in lowered for word in ("principal", "config", "declare", "flag", "env"))
