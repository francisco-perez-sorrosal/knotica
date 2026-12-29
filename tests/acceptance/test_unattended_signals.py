"""Acceptance: the two kinds that name unattended writes, decided once and shown everywhere.

``instrument_changed`` (``blocked``, lane ``improve``) counts which of three parts hold: the
loop state at the head differs from the topic's reference loop state in its band, its policy,
or its run count and measurements while its baseline's value and identity stay; the golden
set, or the ``canary`` folder (read from paths and trailers, never opened), was last changed
after the oldest attributed commit by something other than a person's instrument act.
``unattended_commits`` (``waiting``, lane ``tend``) counts a topic's flagged unpushed commits.
Deciding either writes nothing. The kinds are eleven, these two last; the census grows by six
units and the operations by two.
"""

from __future__ import annotations

import json
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from drivers.census import census_entries
from drivers.control_center import Configured, footprint, overview, topic_row, write_config
from drivers.entry_points import TOPIC, run_cli
from drivers.unattended import files_opened_under, rows_of, switched
from drivers.vault_history import principal
from drivers.vault_states import add_topic, commit_dated, history_made_unreadable, new_vault
from support.vault import run_git

SECOND = "second-topic"
LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"
GOLDEN = f"{TOPIC}/.knotica/datasets/golden.jsonl"
CANARY_FILE = f"{TOPIC}/.knotica/canary/questions.jsonl"
PERSON_PAGE = principal("human", "owner", "cli", "write-page")


def person(operation: str) -> list[tuple[str, str]]:
    return principal("human", "owner", "cli", operation)


def at(n: int) -> str:
    return f"2026-12-{n:02d}T10:00:00+00:00"


def attributed_start(vault: Path) -> None:
    """The oldest attributed commit: a person's page on the topic."""
    commit_dated(vault, at(1), PERSON_PAGE, touching=f"{TOPIC}/a-persons-page.md")


def banded_by_a_person(vault: Path, *, runs: int = 10) -> None:
    """A person's baseline, then a person's band with ``runs`` runs, through the production writer."""
    from knotica.core.loop_state import read_loop_state, write_loop_state
    from knotica.core.operation_classes import TransactionOperation
    from knotica.store import LocalFSStore
    from support.baseline_moved import set_by_hand
    from support.bands import band
    from support.principal import TEST_PRINCIPAL

    set_by_hand(vault, 0.9641)
    store = LocalFSStore(vault)
    stored = read_loop_state(store, TOPIC)
    assert stored is not None, "the fixture's baseline was not written"
    ids = tuple(f"20261208T1000{n:02d}Z-aaaaaaaa" for n in range(runs))
    update = {"band": band(), "baseline_runs": runs, "baseline_measurements": ids}
    write_loop_state(
        store,
        vault,
        stored.model_copy(update=update),
        operation=TransactionOperation.BAND_ADOPT,
        principal=TEST_PRINCIPAL,
    )
    kind = run_git(vault, "log", "-1", "--format=%(trailers:key=Knotica-Principal-Kind,valueonly)")
    assert kind.strip() == "human", f"the fixture's band was adopted by {kind!r}, not a person"


def rewrite_loop_state(
    vault: Path, change: Callable[[dict[str, Any]], None], trailers: list[tuple[str, str]] = ()
) -> None:
    """The loop state rewritten as an older build would, committed with ``trailers`` (none:
    unattributed)."""
    state = json.loads((vault / LOOP_STATE).read_text(encoding="utf-8"))
    change(state)
    (vault / LOOP_STATE).write_text(json.dumps(state), encoding="utf-8")
    run_git(vault, "add", "-A")
    message = ["-m", "loop: rewrite the loop state"]
    if trailers:
        message += ["-m", "\n".join(f"{k}: {v}" for k, v in trailers)]
    run_git(vault, "commit", "-q", *message)


def instrument_row(vault_name: str = "main") -> dict[str, Any] | None:
    return rows_of("instrument_changed", vault_name).get(TOPIC)


def instrument_count() -> int | None:
    return (instrument_row() or {}).get("count")


def policy_flipped(state: dict[str, Any]) -> None:
    """A ``baseline_policy`` change no person made: the companion that must raise a row."""
    state["baseline_policy"] = "latest" if state.get("baseline_policy") == "best" else "best"


# ---------------------------------------------------------------------------
# instrument_changed, part by part
# ---------------------------------------------------------------------------

CHANGES = [
    pytest.param(lambda s: s.pop("band"), (), id="band-removed-unattributed"),
    pytest.param(lambda s: s["band"].update(spread=0.5), (), id="band-changed-unattributed"),
    pytest.param(
        lambda s: s["band"].update(spread=0.5),
        principal("agent", "agent-acceptance", "mcp", "loop-state"),
        id="band-changed-declaring-agent",
    ),
    pytest.param(lambda s: s.update(baseline_policy="best"), (), id="policy-changed"),
    pytest.param(
        lambda s: [s.pop("baseline_runs"), s.pop("baseline_measurements")],
        (),
        id="runs-and-measurements-dropped-value-kept",
    ),
]


@pytest.mark.parametrize(("change", "trailers"), CHANGES)
def test_a_change_to_the_instrument_not_made_by_a_person_raises_one_blocked_row_in_improve(
    change: Callable[[dict[str, Any]], None],
    trailers: list[tuple[str, str]],
    vault_config: Path,
    template_vault: Path,
) -> None:
    attributed_start(template_vault)
    banded_by_a_person(template_vault)

    rewrite_loop_state(template_vault, change, list(trailers))

    assert instrument_row() == {
        "kind": "instrument_changed",
        "urgency": "blocked",
        "lane": "improve",
        "count": 1,
    }


NO_ROW = [
    pytest.param(
        lambda s: s.update(baseline_scalar=0.99, baseline_runs=1, baseline_measurements=[]),
        id="best-raise-moves-the-value-with-the-run-count",
    ),
    pytest.param(
        lambda s: s.update(
            baseline_scalar=0.5,
            baseline_harness_version="refrozen",
            baseline_runs=1,
            baseline_measurements=[],
        ),
        id="instrument-re-freeze",
    ),  # fmt: skip
    pytest.param(lambda s: s.update(last_scalar=0.1, stage="failed"), id="bookkeeping-only"),
]


@pytest.mark.parametrize("change", NO_ROW)
def test_the_loops_own_baseline_bookkeeping_raises_no_row(
    change: Callable[[dict[str, Any]], None], vault_config: Path, template_vault: Path
) -> None:
    from support.baseline_moved import set_by_hand

    attributed_start(template_vault)
    set_by_hand(template_vault, 0.9641)
    rewrite_loop_state(template_vault, change)
    after_the_bookkeeping = instrument_row()

    rewrite_loop_state(template_vault, policy_flipped)

    assert (after_the_bookkeeping, instrument_count()) == (None, 1)


def test_a_change_followed_by_a_persons_band_adopt_raises_no_row(
    vault_config: Path, template_vault: Path
) -> None:
    attributed_start(template_vault)
    banded_by_a_person(template_vault)
    rewrite_loop_state(template_vault, lambda s: s.pop("band"))
    before_the_adopt = instrument_count()

    banded_by_a_person(template_vault)

    assert (before_the_adopt, instrument_row()) == (1, None)


def test_a_change_older_than_the_oldest_attributed_commit_raises_no_row(
    vault_config: Path, template_vault: Path
) -> None:
    banded_by_a_person(template_vault)
    rewrite_loop_state(template_vault, lambda s: s.pop("band"))
    # Strip every trailer so far: the band and its loss both predate any attributed commit.
    run_git(
        template_vault, "rebase", "-q", "--root", "--exec", "git commit -q --amend -m unattributed"
    )
    attributed_start(template_vault)
    with_the_old_change = instrument_row()

    rewrite_loop_state(template_vault, policy_flipped)

    assert (with_the_old_change, instrument_count()) == (None, 1)


def test_a_topic_with_no_reference_loop_state_raises_no_row_for_its_loop_state(
    vault_config: Path, template_vault: Path
) -> None:
    attributed_start(template_vault)

    commit_dated(template_vault, at(2), (), touching=LOOP_STATE, subject="a first observation")
    after_the_observation = instrument_row()

    commit_dated(template_vault, at(3), (), touching=GOLDEN)

    assert (after_the_observation, instrument_count()) == (None, 1)


@pytest.mark.parametrize(
    "path",
    [pytest.param(GOLDEN, id="golden-set-unattributed"),
     pytest.param(CANARY_FILE, id="canary-unattributed")],
)  # fmt: skip
def test_the_golden_set_or_the_canary_changed_by_anything_but_a_persons_act_is_a_part(
    path: str, vault_config: Path, template_vault: Path
) -> None:
    attributed_start(template_vault)
    commit_dated(template_vault, at(3), (), touching=path)

    with files_opened_under("canary") as opened:
        count = instrument_count()

    assert count == 1
    assert opened == [], f"deciding the kind opened files of a canary folder: {opened}"


@pytest.mark.parametrize(
    ("path", "operation"),
    [pytest.param(GOLDEN, "golden-freeze", id="golden-set"),
     pytest.param(CANARY_FILE, "canary-freeze", id="canary")],
)  # fmt: skip
def test_a_persons_freeze_is_no_part_until_something_else_changes_the_set_after_it(
    path: str, operation: str, vault_config: Path, template_vault: Path
) -> None:
    attributed_start(template_vault)
    commit_dated(template_vault, at(3), person(operation), touching=path)
    after_the_freeze = instrument_row()

    commit_dated(template_vault, at(4), (), touching=path)

    assert (after_the_freeze, instrument_count()) == (None, 1)


def test_the_count_is_the_number_of_parts_that_hold(
    vault_config: Path, template_vault: Path
) -> None:
    attributed_start(template_vault)
    banded_by_a_person(template_vault)
    rewrite_loop_state(template_vault, lambda s: s.pop("band"))
    commit_dated(template_vault, at(4), (), touching=GOLDEN)
    commit_dated(template_vault, at(5), (), touching=CANARY_FILE)

    assert (instrument_row() or {}).get("count") == 3


# ---------------------------------------------------------------------------
# unattended_commits
# ---------------------------------------------------------------------------

LOOP_ON_A_SCHEDULE = principal("policy", "scheduler", "loop", "loop-state")


def pushed(vault: Path, tmp_path: Path) -> Path:
    """Give the vault a local bare upstream and push its default branch there."""
    upstream = tmp_path / "upstream.git"
    run_git(tmp_path, "init", "-q", "--bare", str(upstream))
    run_git(vault, "remote", "add", "origin", str(upstream))
    run_git(vault, "push", "-q", "-u", "origin", "HEAD")
    return upstream


@pytest.fixture
def upstreamed(vault_config: Path, template_vault: Path, tmp_path: Path) -> Path:
    """Two topics and an attributed history, all pushed."""
    add_topic(template_vault, SECOND)
    attributed_start(template_vault)
    pushed(template_vault, tmp_path)
    return template_vault


def touch(vault: Path, n: int, topic: str, trailers: list[tuple[str, str]] = ()) -> str:
    return commit_dated(vault, at(10 + n), list(trailers), touching=f"{topic}/change-{n}.md")


def counts() -> dict[str, int]:
    return {topic: row["count"] for topic, row in rows_of("unattended_commits").items()}


def test_unattributed_unpushed_commits_after_an_attributed_history_are_counted_per_topic(
    upstreamed: Path,
) -> None:
    touch(upstreamed, 1, TOPIC)
    touch(upstreamed, 2, TOPIC)
    touch(upstreamed, 3, SECOND)

    assert counts() == {TOPIC: 2, SECOND: 1}
    assert rows_of("unattended_commits")[TOPIC] == {
        "kind": "unattended_commits", "urgency": "waiting", "lane": "tend", "count": 2,
    }  # fmt: skip


def test_loop_commits_made_while_the_topic_read_on_are_not_counted_even_after_it_is_switched_off(
    upstreamed: Path,
) -> None:
    switched(TOPIC, "on", "main")
    run_git(upstreamed, "push", "-q")
    touch(upstreamed, 1, TOPIC, LOOP_ON_A_SCHEDULE)

    switched(TOPIC, "off", "main")

    assert counts() == {}


def test_loop_commits_made_while_the_topic_read_off_are_counted(upstreamed: Path) -> None:
    touch(upstreamed, 1, TOPIC, LOOP_ON_A_SCHEDULE)

    assert counts() == {TOPIC: 1}


@pytest.mark.parametrize(
    "trailers",
    [person("write-page"), principal("agent", "a", "mcp", "write-page"),
     principal("gate", "g", "cli", "loop-promote")],
    ids=["human", "agent", "gate-a-person-started-on-cli"],
)  # fmt: skip
def test_attended_commits_are_never_counted(
    trailers: list[tuple[str, str]], upstreamed: Path
) -> None:
    touch(upstreamed, 1, TOPIC, trailers)
    touch(upstreamed, 2, SECOND)

    assert counts() == {SECOND: 1}


def test_a_counted_commit_stops_counting_once_it_is_pushed(upstreamed: Path) -> None:
    touch(upstreamed, 1, TOPIC)
    before_the_push = counts()

    run_git(upstreamed, "push", "-q")

    assert (before_the_push, counts()) == ({TOPIC: 1}, {})


def test_a_persons_unattended_revert_answers_every_flagged_commit_of_the_vault(
    upstreamed: Path,
) -> None:
    touch(upstreamed, 1, TOPIC)
    touch(upstreamed, 2, SECOND)
    before_the_revert = counts()

    touch(upstreamed, 3, TOPIC, person("unattended-revert"))

    assert (before_the_revert, counts()) == ({TOPIC: 1, SECOND: 1}, {})


def test_a_vault_with_no_upstream_raises_no_row(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    attributed_start(template_vault)
    touch(template_vault, 1, TOPIC)
    with_no_upstream = counts()

    pushed(template_vault, tmp_path)
    touch(template_vault, 2, TOPIC)

    assert (with_no_upstream, counts()) == ({}, {TOPIC: 1})


def test_a_vault_whose_history_cannot_be_read_raises_neither_kind(upstreamed: Path) -> None:
    touch(upstreamed, 1, TOPIC)
    commit_dated(upstreamed, at(12), (), touching=GOLDEN)
    while_readable = (counts(), instrument_count())

    history_made_unreadable(upstreamed)

    assert (while_readable, (counts(), instrument_row())) == (({TOPIC: 2}, 1), ({}, None))


# ---------------------------------------------------------------------------
# One rule on every surface, and deciding writes nothing
# ---------------------------------------------------------------------------


def test_the_kinds_are_eleven_with_the_two_new_ones_last() -> None:
    from knotica.core.attention_signals import SignalKind

    assert [kind.value for kind in SignalKind] == [
        "refused_rework", "pending_suggestions", "gaps_awaiting_discovery",
        "gaps_answered_in_vault", "arena_aborted", "baseline_unreachable", "canary_alarm",
        "compile_ready", "runner_active", "instrument_changed", "unattended_commits",
    ]  # fmt: skip


def test_the_overview_and_the_attention_view_agree_on_both_kinds(upstreamed: Path) -> None:
    banded_by_a_person(upstreamed)
    rewrite_loop_state(upstreamed, lambda s: s.pop("band"))
    touch(upstreamed, 1, SECOND)

    from_overview = {
        topic: [s for s in topic_row("main", topic)["signals"] if s["kind"] in NEW_KINDS]
        for topic in (TOPIC, SECOND)
    }

    assert from_overview[TOPIC] and from_overview[SECOND], from_overview
    assert from_overview == {
        topic: [rows_of(kind)[topic] for kind in NEW_KINDS if topic in rows_of(kind)]
        for topic in (TOPIC, SECOND)
    }


NEW_KINDS = ("instrument_changed", "unattended_commits")


def test_the_nudge_names_both_kinds_with_the_command_that_previews_the_repair_for_the_vault(
    upstreamed: Path,
) -> None:
    banded_by_a_person(upstreamed)
    rewrite_loop_state(upstreamed, lambda s: s.pop("band"))

    printed = run_cli("status", "--nudge").stdout

    assert "knotica tend doctor unattended" in printed and "main" in printed, printed
    assert "instrument" in printed and "unattended" in printed, printed


def test_deciding_both_kinds_writes_nothing_and_opens_no_canary_file(upstreamed: Path) -> None:
    banded_by_a_person(upstreamed)
    rewrite_loop_state(upstreamed, lambda s: s.pop("band"))
    commit_dated(upstreamed, at(6), (), touching=CANARY_FILE)
    before = footprint(upstreamed)

    with files_opened_under("canary") as opened:
        overview()
        decided = (counts().get(TOPIC), instrument_count())

    assert decided == (2, 2), f"both kinds must be decided here, or nothing was read: {decided}"
    assert footprint(upstreamed) == before
    assert opened == []


def test_an_overview_of_three_vaults_of_2000_commits_with_500_unpushed_answers_in_under_3_seconds(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    vaults = [Configured(f"big-{n}", long_history(new_vault(vault_seed, tmp_path, f"big-{n}"), tmp_path / f"up-{n}.git")) for n in range(3)]  # fmt: skip
    write_config(vault_config, vaults, "big-0")

    started = time.monotonic()
    answer = overview()
    elapsed = time.monotonic() - started

    assert [entry["status"] for entry in answer["vaults"]] == ["read"] * 3
    assert elapsed < 3.0, f"the overview took {elapsed:.2f}s"


def long_history(vault: Path, upstream: Path, commits: int = 2000, unpushed: int = 500) -> Path:
    """``commits`` unattributed commits over two topics after one attributed one; all but the
    last ``unpushed`` pushed to a local bare upstream. Built with ``git fast-import``."""
    add_topic(vault, SECOND)
    attributed_start(vault)
    branch = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    parent = run_git(vault, "rev-parse", "HEAD").strip()
    stream = []
    for n in range(commits):
        topic = TOPIC if n % 2 else SECOND
        body = f"change {n}\n"
        stream.append(
            f"commit refs/heads/{branch}\nmark :{n + 1}\n"
            f"committer t <t@knotica.invalid> {1765000000 + n} +0000\ndata 7\nchange\n"
            + (f"from {parent}\n" if n == 0 else "")
            + f"M 644 inline {topic}/generated.md\ndata {len(body)}\n{body}\n"
        )
    subprocess.run(["git", "-C", str(vault), "fast-import", "--quiet"], input="".join(stream),
                   text=True, check=True)  # fmt: skip
    run_git(vault, "reset", "-q", "--hard", branch)
    run_git(vault.parent, "init", "-q", "--bare", str(upstream))
    run_git(vault, "remote", "add", "origin", str(upstream))
    run_git(vault, "push", "-q", "origin", f"{branch}~{unpushed}:refs/heads/{branch}")
    run_git(vault, "branch", "-q", f"--set-upstream-to=origin/{branch}")
    return vault


# ---------------------------------------------------------------------------
# The census, the operations and the command set
# ---------------------------------------------------------------------------

NEW_UNITS = {
    "loop.autonomy": "instrument",
    "cli: improve loop --autonomy": "instrument",
    "vault_health.unattended (plan)": "read",
    "cli: tend doctor unattended": "read",
    "vault_health.unattended (apply)": "instrument",
    "cli: tend doctor unattended --apply": "instrument",
}
#: The census at the step's base, as the specification records it.
BASE_TOTALS = {"admin": 8, "instrument": 16, "operate": 16, "read": 52, "write": 32}
#: What later steps added, kept apart so this step's own growth stays readable: step 2.1's twelve
#: units (goals, the hot layer, progress) and its four operations; then the two operations of a
#: vault's charter and the catalog's build; then the floors' replay and its group, both read; then
#: the floors' content gate, whose first operation is the merge into a reopened source's copy.
LATER_UNITS = {
    "read": 6 + 2 + 5 + 3,
    "write": 3 + 4 + 2,
    "operate": 2,
    "instrument": 1 + 4 + 2,
}  # + session protocol
LATER_OPERATIONS = 9
AFTER_THIS_STEP = {**BASE_TOTALS, "instrument": 20, "read": 54}
NOW = {cls: count + LATER_UNITS.get(cls, 0) for cls, count in AFTER_THIS_STEP.items()}
BASE_COMMAND_NAMES = ("init", "desktop", "mcp", "status", "overview", "prompt", "home", "learn",
                      "answer", "improve", "fill", "tend", "service")  # fmt: skip


def test_the_census_lists_the_six_new_units_with_their_classes() -> None:
    listed = dict(census_entries())

    assert {unit: listed.get(unit) for unit in NEW_UNITS} == NEW_UNITS


def test_the_census_totals_move_from_the_bases_by_exactly_the_six_units() -> None:
    totals = Counter(cls for _, cls in census_entries())

    assert sum(totals.values()) == 130 + sum(LATER_UNITS.values())
    assert dict(totals) == NOW


def test_the_operations_grow_by_autonomy_and_unattended_revert_each_a_persons_decision() -> None:
    from knotica.core.operation_classes import OPERATION_BY_TRAILER

    assert len(OPERATION_BY_TRAILER) == 42 + LATER_OPERATIONS
    assert {name: OPERATION_BY_TRAILER[name].cls for name in ("autonomy", "unattended-revert")} == {
        "autonomy": "decision", "unattended-revert": "decision",
    }  # fmt: skip


def test_the_command_set_keeps_the_names_of_the_base() -> None:
    from knotica.cli import COMMAND_NAMES

    assert tuple(COMMAND_NAMES) == (*BASE_COMMAND_NAMES, "vault")
