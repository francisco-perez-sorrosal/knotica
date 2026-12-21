"""What ``knotica overview`` prints of a vault's state and of the catalog.

The table is a pure function of the answer and a clock, so each line is tested over a hand-built
answer: the words a person reads (the reason, the act that changes it) and the columns they are
read in, never the exact spacing between cells. One test runs the command over a real
configuration, for the contract that ``--json`` prints the answer as the tool gives it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import main
from knotica.cli.overview import MANAGED_WIDTH, TABLE_WIDTH, table_lines
from knotica.core.catalog.state import STANDALONE_REASONS
from knotica.core.overview import render_overview
from knotica.core.overview_read import read_overview

from .worlds import catalogued_machine

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
BUILT_AT = (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
BUILD_COMMIT = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
INDENT = "  "
NO_TOPICS = "(no topics)"
BUILD = "knotica vault catalog --apply"


def vault(name: str, managed: str = "standalone", **fields: Any) -> dict[str, Any]:
    return {
        "name": name,
        "default": False,
        "managed": managed,
        "status": "read",
        "last_activity": {"status": "read"},
        "attention": {"blocked": 0, "waiting": 0, "running": 0},
        "topics": [],
        **fields,
    }


def catalog(state: str = "current", **fields: Any) -> dict[str, Any]:
    return {
        "name": "knotica-catalog",
        "default": False,
        "managed": "catalog",
        "status": "catalog",
        "catalog_state": state,
        "built_at": BUILT_AT,
        "built_commit": BUILD_COMMIT,
        "vaults_listed": 3,
        **fields,
    }


def table(*entries: Mapping[str, Any]) -> list[str]:
    return table_lines({"vaults": list(entries)}, NOW)


def under(lines: Sequence[str], name: str) -> list[str]:
    """What the table says under ``name``'s line, the stand-in for a vault with no topics aside."""
    start = next(i for i, line in enumerate(lines) if line.startswith(name))
    rest = lines[start + 1 :]
    stop = next((i for i, line in enumerate(rest) if line == "" or line[0] != " "), len(rest))
    return [line for line in rest[:stop] if line.strip() != NO_TOPICS]


# --- a vault on its own ------------------------------------------------------------------------

REASON_LINES = {
    "no_charter": "on its own: no charter. A person approves one: /knotica:charter --vault alpha",
    "charter_unreadable": (
        "on its own: charter unreadable. A person approves it again: /knotica:charter --vault alpha"
    ),
    "no_catalog": (
        "on its own: no catalog. Creating one is a person's act: knotica vault catalog create"
    ),
    "catalog_unreadable": (
        "on its own: catalog unreadable. knotica overview shows why on the catalog's line"
    ),
    "not_listed": f"on its own: not listed. A build lists it: {BUILD}",
}


def test_every_reason_a_vault_can_be_on_its_own_has_a_line_here() -> None:
    assert set(REASON_LINES) == {str(reason) for reason in STANDALONE_REASONS}


@pytest.mark.parametrize("reason", sorted(REASON_LINES))
def test_a_vault_on_its_own_says_why_and_the_act_in_one_line_under_it(reason: str) -> None:
    lines = table(vault("alpha", managed_reason=reason))

    assert lines[2].split()[:2] == ["alpha", "standalone"]
    wrapped = under(lines, "alpha")
    assert " ".join(part.strip() for part in wrapped) == REASON_LINES[reason]
    assert all(line.startswith(INDENT) for line in wrapped)


def test_a_vault_on_its_own_puts_its_reason_before_its_topics() -> None:
    topic = {
        "name": "field-notes",
        "status": "read",
        "score": None,
        "band": {"state": "none"},
        "trend": {"direction": "unknown", "reason": "no_record"},
        "last_activity": {"status": "read"},
        "signals": [],
        "goals": {"state": "absent"},
    }

    lines = table(vault("alpha", managed_reason="no_charter", topics=[topic]))

    assert lines[3].startswith(f"{INDENT}on its own: no charter")
    assert lines[4].split()[0] == "field-notes"


def test_a_reason_this_build_does_not_know_is_shown_spaced_and_gives_no_act() -> None:
    lines = table(vault("alpha", managed_reason="newly_invented_reason"))

    assert under(lines, "alpha") == [f"{INDENT}on its own: newly invented reason"]


def test_a_vault_on_its_own_with_no_reason_says_nothing_of_one() -> None:
    lines = table(vault("alpha"))

    assert lines[2].split()[:2] == ["alpha", "standalone"]
    assert under(lines, "alpha") == []


def test_a_hole_reads_on_its_own_with_no_reason_line() -> None:
    hole = {
        "name": "gone",
        "default": True,
        "managed": "standalone",
        "status": "unavailable",
        "reason": "missing",
    }

    lines = table(hole)

    assert lines[2].split() == ["gone", "default", "standalone", "unavailable", "(missing)"]
    assert under(lines, "gone") == []


# --- connected and stale -----------------------------------------------------------------------


def test_a_connected_vault_prints_its_word_and_no_extra_line() -> None:
    lines = table(vault("alpha", managed="connected"))

    assert lines[2].split()[:2] == ["alpha", "connected"]
    assert under(lines, "alpha") == []


def test_a_stale_vault_says_a_build_refreshes_it_and_names_the_build() -> None:
    lines = table(vault("beta", managed="stale"))

    assert lines[2].split()[:2] == ["beta", "stale"]
    assert under(lines, "beta") == [f"{INDENT}stale: a build refreshes it: {BUILD}"]


@pytest.mark.parametrize("word", ["connected", "stale", "standalone", "catalog"])
def test_the_managed_column_prints_the_wire_value_inside_its_twelve_columns(word: str) -> None:
    assert len(word) <= MANAGED_WIDTH
    entry = catalog() if word == "catalog" else vault("alpha", managed=word)

    assert word in table(entry)[2].split()


# --- the catalog -------------------------------------------------------------------------------


def test_a_current_catalog_shows_its_state_then_its_build_and_no_act() -> None:
    lines = table(catalog("current"))

    assert lines[2].split() == ["knotica-catalog", "catalog", "current"]
    assert under(lines, "knotica-catalog") == [f"{INDENT}built 2d ago a1b2c3d4, lists 3 vaults."]


def test_a_stale_catalog_adds_the_act_that_refreshes_it() -> None:
    lines = table(catalog("stale"))

    assert lines[2].split() == ["knotica-catalog", "catalog", "stale"]
    assert under(lines, "knotica-catalog") == [
        f"{INDENT}built 2d ago a1b2c3d4, lists 3 vaults.",
        f"{INDENT}A build refreshes it: {BUILD}",
    ]


def test_a_catalog_changed_by_hand_shows_its_state_spaced_and_the_act_that_restores_it() -> None:
    lines = table(catalog("changed_by_hand"))

    assert lines[2].split() == ["knotica-catalog", "catalog", "changed", "by", "hand"]
    assert under(lines, "knotica-catalog") == [
        f"{INDENT}built 2d ago a1b2c3d4, lists 3 vaults.",
        f"{INDENT}A build restores it: {BUILD}",
    ]


def test_a_catalog_of_one_vault_says_vault_and_an_old_build_is_dated() -> None:
    old = (NOW - timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%SZ")

    lines = table(catalog(built_at=old, vaults_listed=1))

    assert under(lines, "knotica-catalog") == [f"{INDENT}built 2026-10-31 a1b2c3d4, lists 1 vault."]


def test_a_catalog_whose_history_holds_no_build_says_so() -> None:
    lines = table(catalog("changed_by_hand", built_at=None, built_commit=None, vaults_listed=0))

    assert under(lines, "knotica-catalog")[0] == f"{INDENT}no build yet, lists 0 vaults."


def test_a_catalog_state_this_build_does_not_know_is_shown_spaced_and_gives_no_act() -> None:
    lines = table(catalog("half_built"))

    assert lines[2].split() == ["knotica-catalog", "catalog", "half", "built"]
    assert len(under(lines, "knotica-catalog")) == 1


def test_a_catalog_that_cannot_be_read_is_a_hole_with_its_reason() -> None:
    hole = {
        "name": "knotica-catalog",
        "default": False,
        "managed": "catalog",
        "status": "unavailable",
        "reason": "missing",
    }

    lines = table(hole)

    assert lines[2].split() == ["knotica-catalog", "catalog", "unavailable", "(missing)"]
    assert under(lines, "knotica-catalog") == []


def test_the_catalog_has_no_topics_and_no_counts_in_the_table() -> None:
    lines = table(catalog())

    assert not any(NO_TOPICS in line for line in lines)
    assert not any(token.isdigit() and token == "0" for token in lines[2].split())


# --- width and colour --------------------------------------------------------------------------


def every_state_of_a_vault_named(name: str) -> list[dict[str, Any]]:
    return [
        *(vault(name, managed_reason=reason) for reason in REASON_LINES),
        vault(name, managed="stale"),
        vault(name, managed="connected"),
        catalog("current", name=name),
        catalog("stale", name=name),
        catalog("changed_by_hand", name=name),
    ]


@pytest.mark.parametrize("name", ["alpha", "a-vault-with-a-very-long-name", "v" * 60])
def test_no_line_passes_eighty_columns_whatever_the_vault_is_called(name: str) -> None:
    lines = table(*every_state_of_a_vault_named(name))

    assert max(len(line) for line in lines) <= TABLE_WIDTH


def test_a_long_vault_name_is_wrapped_between_words_at_the_same_indent_in_its_act() -> None:
    name = "a-vault-with-a-very-long-name"

    wrapped = under(table(vault(name, managed_reason="no_charter")), name[:16])

    assert len(wrapped) == 2
    assert all(line.startswith(INDENT) and not line.startswith(INDENT * 2) for line in wrapped)
    assert wrapped[1].strip().endswith(name)


def test_colour_carries_no_state_so_no_escape_code_is_printed() -> None:
    lines = table(*every_state_of_a_vault_named("alpha"))

    assert not any("\x1b" in line for line in lines)


# --- the command prints the tool's answer as it is ---------------------------------------------


def test_json_prints_the_answer_with_the_catalog_and_each_state_as_the_tool_gives_it(
    vault_seed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world = catalogued_machine(vault_seed, tmp_path, {"alpha": {}, "beta": {}})
    monkeypatch.setenv("KNOTICA_CONFIG", str(world.config))

    code = main(["overview", "--json"])

    out = capsys.readouterr().out
    expected = render_overview(read_overview(world.config))  # type: ignore[arg-type]
    assert code == 0
    assert json.loads(out) == expected
    states = {entry["name"]: entry["managed"] for entry in expected["vaults"]}  # type: ignore[index]
    assert states["knotica-catalog"] == "catalog" and "standalone" in states.values()
    assert "built_commit" in out


def test_the_table_over_a_real_catalogued_machine_names_the_catalog_and_each_vault(
    vault_seed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world = catalogued_machine(vault_seed, tmp_path, {"alpha": {}, "beta": {}})
    monkeypatch.setenv("KNOTICA_CONFIG", str(world.config))

    code = main(["overview"])

    out = capsys.readouterr().out
    assert code == 0
    assert "knotica-catalog" in out and "lists 2 vaults." in out
    assert "on its own: no charter" in out
    assert max(len(line) for line in out.splitlines()) <= TABLE_WIDTH
