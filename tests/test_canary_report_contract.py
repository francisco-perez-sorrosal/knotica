"""The contract between the dashboard and the server's canary report.

``dashboard/src/__tests__/fixtures/canary/*.json`` hold the shapes the dashboard was built
against, with invented values. Each state is built here by the real builder from a hand-built
vault and compared with its fixture: the key structure both ways, the JSON type of every value
(a null on one side matches anything on the other, and is named when only one side is null) and
the closed words (``state``, ``reason``, ``word``, ``kind``, ``outcome``) and sentences.

Where the built object and a fixture differ, neither is edited to match: the specification and
the interface design decide which is right, and ``KNOWN_DIFFERENCES`` names each one with the
side that is, so the test asserts the built shape and a later step adapts the dashboard.
"""

import json
from pathlib import Path

import pytest
from test_status_canary import (
    TOPIC,
    World,
    fired_world,
    manifest_world,
    none_world,
    quiet_world,
    seal_world,
    unarmed_world,
    window_world,
)

from knotica.core.status_canary import attention_alarm, metrics_canary
from knotica.store import LocalFSStore

FIXTURES = Path(__file__).resolve().parent.parent / "dashboard/src/__tests__/fixtures/canary"
CLOSED_KEYS = ("state", "reason", "word", "kind", "outcome")
SENTENCE_KEYS = ("message", "fix")

#: A fixture for each state, and the world the real builder reads to build the same one.
CANARY_ROWS = {
    "none": none_world,
    "frozen-unarmed": unarmed_world,
    "frozen-quiet": quiet_world,
    "frozen-fired": fired_world,
    "unloadable-manifest": manifest_world,
    "unloadable-seal": seal_world,
}

#: Every place a built object differs from its fixture, as ``(fixture, path)`` to the side that
#: is right and why. The built side is right in each: the fixture's value is a draft.
KNOWN_DIFFERENCES = {
    ("unloadable-manifest", "alarm.message"): (
        "the server's sentence for an unloadable canary is the words module's, which names the "
        "reason and why: the fixture's wording is a draft and the dashboard prints the message "
        "it is sent"
    ),
    ("unloadable-seal", "alarm.message"): "as for `unloadable-manifest`",
    ("metrics-window", "canary.readings[2].outcome"): (
        "a look that did not score records its outcome as `ceiling`, `failed` or `interrupted`; "
        "`unscored` is no outcome, so the fixture's word is not one the server can send"
    ),
    ("metrics-window", "canary.readings[2].paired_generation"): (
        "a look that did not score records no pairing, so it reads null; the fixture gives it "
        "a generation"
    ),
}


def fixture(name: str) -> object:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def kind(value: object) -> str:
    """The JSON type of a value, the two numbers being one."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    return "number" if isinstance(value, int | float) else type(value).__name__


def differences(fixed: object, built: object, path: str = "") -> list[str]:
    """Every place ``built`` is not shaped like ``fixed``, by path: keys, types, closed words."""
    if isinstance(fixed, dict) and isinstance(built, dict):
        return _of_objects(fixed, built, path)
    if isinstance(fixed, list) and isinstance(built, list):
        return _of_lists(fixed, built, path)
    if (fixed is None) != (built is None):
        return [f"{path}: null on one side only"]
    return [] if kind(fixed) == kind(built) else [f"{path}: {kind(fixed)} against {kind(built)}"]


def _of_objects(fixed: dict, built: dict, path: str) -> list[str]:  # type: ignore[type-arg]
    found = [
        f"{path}: key {key} only in the fixture" for key in sorted(fixed.keys() - built.keys())
    ]
    found += [f"{path}: key {key} only built" for key in sorted(built.keys() - fixed.keys())]
    for key in sorted(fixed.keys() & built.keys()):
        here = f"{path}.{key}" if path else key
        found += differences(fixed[key], built[key], here)
        words = key in CLOSED_KEYS or key in SENTENCE_KEYS
        if words and None not in (fixed[key], built[key]) and fixed[key] != built[key]:
            found.append(here)
    return found


def _of_lists(fixed: list, built: list, path: str) -> list[str]:  # type: ignore[type-arg]
    if len(fixed) != len(built):
        return [f"{path}: {len(fixed)} entries in the fixture, {len(built)} built"]
    return [
        found
        for index, (one, other) in enumerate(zip(fixed, built, strict=True))
        for found in differences(one, other, f"{path}[{index}]")
    ]


def named(found: list[str]) -> set[str]:
    """The paths of the differences, shape and word alike, as ``KNOWN_DIFFERENCES`` spells them."""
    return {line.split(":")[0] for line in found}


# --- the eight fixtures ---------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CANARY_ROWS))
def test_a_built_canary_row_has_the_fixtures_shape_and_words_but_for_the_named_differences(
    name: str, tmp_path: Path
) -> None:
    built = CANARY_ROWS[name](tmp_path).report()

    expected = {path for (fixed, path) in KNOWN_DIFFERENCES if fixed == name}
    assert named(differences(fixture(name), built)) == expected


def test_the_attention_row_carries_the_fired_object_the_fixture_shows(tmp_path: Path) -> None:
    row = fixture("attention-fired")
    assert isinstance(row, dict)

    built = attention_alarm(fired_world(tmp_path).report())

    assert differences(row["canary_alarm"], built) == []


def test_the_metrics_object_has_the_fixtures_shape_but_for_the_named_differences(
    tmp_path: Path,
) -> None:
    window: World = window_world(tmp_path)
    fixed = fixture("metrics-window")
    assert isinstance(fixed, dict)

    built = metrics_canary(LocalFSStore(window.root), TOPIC, window.loop)

    expected = {path for (name, path) in KNOWN_DIFFERENCES if name == "metrics-window"}
    assert {f"canary.{path}" for path in named(differences(fixed["canary"], built))} == expected


def test_the_difference_check_names_a_missing_key_a_new_type_and_a_changed_word() -> None:
    fixed = {"state": "quiet", "gen": 3, "rests_on": ["a"], "note": "x"}
    built = {"state": "fired", "gen": "3", "rests_on": ["a"], "extra": 1}

    assert sorted(differences(fixed, built)) == [
        ": key extra only built",
        ": key note only in the fixture",
        "gen: number against str",
        "state",
    ]


def test_every_difference_that_is_known_names_why_the_built_side_is_right() -> None:
    assert all(len(why) > 20 for why in KNOWN_DIFFERENCES.values())
