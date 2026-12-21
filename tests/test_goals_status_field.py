"""The goal pass rate on a topic's row of the two status surfaces.

``wiki_status`` in its ``summary`` view and the overview answer each topic's ``goals`` exactly
as ``goals.read`` answers it, from one guarded read of the topic's two record files. A damaged
or unreadable record is that field's state and never a hole for the topic, and no field of the
answer totals, averages or ranks pass rates. The vaults are real; the records are written
as plain files, as the writers leave them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from test_goals_read import charter, closed_check, goal, record

from knotica.core.goals.project import Counted, NoneApproved
from knotica.core.goals.read import read_goals
from knotica.core.goals.record import (
    Absent,
    Retired,
    Unreadable,
    charter_path,
    goals_path,
    render_charter,
    render_goals,
)
from knotica.core.overview import Overview, TopicRead, VaultRead, render_overview
from knotica.core.overview_read import VaultReads, read_topic
from knotica.core.status import gather_wiki_status
from knotica.core.unattended_read import HistoryUnavailable
from knotica.core.last_activity import ActivityUnavailable
from knotica.core.autonomy import Off
from knotica.core.catalog.state import Connected
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
VAULT = "main"
ABSENT = {"state": "absent"}
NO_HISTORY = HistoryUnavailable("not read by this test")


def _put(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _approve(vault: Path, *, passing: int, total: int) -> None:
    goals = [
        goal(number, closed_check() if number <= passing else None)
        for number in range(1, total + 1)
    ]
    _put(vault, goals_path(TOPIC), render_goals(record(*goals)))
    _put(vault, charter_path(TOPIC), render_charter(charter()))


def _charter_only(vault: Path) -> None:
    _put(vault, charter_path(TOPIC), render_charter(charter()))


def _all_retired(vault: Path) -> None:
    goals = [goal(1, life=Retired("2026-12-16T22:00:00Z"))]
    _put(vault, goals_path(TOPIC), render_goals(record(*goals)))
    _put(vault, charter_path(TOPIC), render_charter(charter()))


def _malformed(vault: Path) -> None:
    _put(vault, goals_path(TOPIC), "{ broken")


def _a_folder_in_place_of_the_file(vault: Path) -> None:
    (vault / goals_path(TOPIC)).mkdir(parents=True)


def _counted(passing: int, total: int) -> dict[str, object]:
    return {"state": "counted", "passing": passing, "total": total}


#: Every state a topic's goals can read as, how a vault is put into it, and the field it answers.
STATES: list[tuple[str, Callable[[Path], None], dict[str, object]]] = [
    ("absent", lambda vault: None, ABSENT),
    ("charter-only", _charter_only, {"state": "none_approved"}),
    ("all-retired", _all_retired, {"state": "none_approved"}),
    ("counted-none-passing", lambda v: _approve(v, passing=0, total=3), _counted(0, 3)),
    ("counted-some-passing", lambda v: _approve(v, passing=2, total=3), _counted(2, 3)),
    ("malformed", _malformed, {"state": "unreadable", "reason": "malformed"}),
    (
        "read-failed",
        _a_folder_in_place_of_the_file,
        {"state": "unreadable", "reason": "read_failed"},
    ),
]
STATE_IDS = [state[0] for state in STATES]


def _overview_row(vault: Path) -> dict[str, Any]:
    reads = VaultReads(
        activity=ActivityUnavailable(), history=NO_HISTORY, switches={TOPIC: Off("absent")}
    )
    entry = read_topic(LocalFSStore(vault), vault, VAULT, TOPIC, reads)
    assert isinstance(entry, TopicRead), f"expected a read topic, got {entry!r}"
    answer = render_overview(Overview((_vault_of(entry),)))
    return answer["vaults"][0]["topics"][0]  # type: ignore[index,no-any-return]


def _vault_of(topic: TopicRead) -> VaultRead:
    return VaultRead(VAULT, True, Connected(), ActivityUnavailable(), (topic,))


def _status_row(vault: Path) -> dict[str, Any]:
    answer = gather_wiki_status(LocalFSStore(vault), vault, topic=TOPIC)
    (row,) = answer["topics"]
    return row  # type: ignore[no-any-return]


@pytest.mark.parametrize(("name", "setup", "expected"), STATES, ids=STATE_IDS)
def test_each_surface_answers_the_goals_in_each_state_as_goals_read_does(
    template_vault: Path,
    name: str,
    setup: Callable[[Path], None],
    expected: Mapping[str, object],
) -> None:
    setup(template_vault)

    read = read_goals(LocalFSStore(template_vault), TOPIC, which="all", limit=20, cursor="")

    assert read["goals"] == expected
    assert _overview_row(template_vault)["goals"] == expected
    assert _status_row(template_vault)["goals"] == expected


def test_the_overview_holds_the_goals_of_a_topic_as_a_value_of_the_closed_union(
    template_vault: Path,
) -> None:
    _approve(template_vault, passing=1, total=2)
    reads = VaultReads(
        activity=ActivityUnavailable(), history=NO_HISTORY, switches={TOPIC: Off("absent")}
    )

    entry = read_topic(LocalFSStore(template_vault), template_vault, VAULT, TOPIC, reads)

    assert isinstance(entry, TopicRead)
    assert entry.goals == Counted(1, 2)


@pytest.mark.parametrize(
    ("setup", "value"),
    [
        (lambda vault: None, Absent()),
        (_charter_only, NoneApproved()),
        (_malformed, Unreadable("malformed", "x")),
    ],
    ids=["absent", "none-approved", "unreadable"],
)
def test_the_topic_read_carries_the_goals_summary_type(
    template_vault: Path, setup: Callable[[Path], None], value: object
) -> None:
    setup(template_vault)
    reads = VaultReads(
        activity=ActivityUnavailable(), history=NO_HISTORY, switches={TOPIC: Off("absent")}
    )

    entry = read_topic(LocalFSStore(template_vault), template_vault, VAULT, TOPIC, reads)

    assert isinstance(entry, TopicRead)
    assert type(entry.goals) is type(value)


@pytest.mark.parametrize(
    "damage", [_malformed, _a_folder_in_place_of_the_file], ids=["malformed", "read-failed"]
)
def test_an_unreadable_goals_record_leaves_every_other_field_of_the_topic_as_it_was(
    template_vault: Path, damage: Callable[[Path], None]
) -> None:
    def others(row: Mapping[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in row.items() if key != "goals"}

    overview_before = others(_overview_row(template_vault))
    status_before = others(_status_row(template_vault))

    damage(template_vault)

    overview_after = _overview_row(template_vault)
    assert overview_after["status"] == "read"
    assert others(overview_after) == overview_before
    assert others(_status_row(template_vault)) == status_before


def test_an_unreadable_charter_with_no_goals_record_is_the_goals_state_and_no_hole(
    template_vault: Path,
) -> None:
    _put(template_vault, charter_path(TOPIC), "{ broken")

    row = _overview_row(template_vault)

    assert row["status"] == "read"
    assert row["goals"] == {"state": "unreadable", "reason": "malformed"}


def test_no_field_of_the_overview_totals_averages_or_ranks_pass_rates(
    template_vault: Path,
) -> None:
    _approve(template_vault, passing=1, total=2)
    reads = VaultReads(
        activity=ActivityUnavailable(), history=NO_HISTORY, switches={TOPIC: Off("absent")}
    )
    entry = read_topic(LocalFSStore(template_vault), template_vault, VAULT, TOPIC, reads)
    assert isinstance(entry, TopicRead)

    answer = render_overview(Overview((_vault_of(entry), _vault_of(entry))))

    assert _places_naming_goals(answer) == {"vaults.topics.goals"}


def test_the_status_summary_answers_goals_on_topic_rows_only(template_vault: Path) -> None:
    _approve(template_vault, passing=1, total=2)

    answer = gather_wiki_status(LocalFSStore(template_vault), template_vault)

    assert _places_naming_goals(answer) == {"topics.goals"}


def _places_naming_goals(answer: object, place: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(answer, dict):
        for key, value in answer.items():
            here = f"{place}.{key}".lstrip(".")
            if "goal" in key or "pass_rate" in key:
                found.add(here)
            elif key == "passing":
                found.add(place)
            found |= _places_naming_goals(value, here)
    elif isinstance(answer, list):
        for item in answer:
            found |= _places_naming_goals(item, place)
    return found
