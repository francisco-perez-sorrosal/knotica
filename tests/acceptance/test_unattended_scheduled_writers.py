"""Acceptance: the long-running writers work only on topics a person switched on.

The loop daemon works, at each cycle, on each topic reading ``on`` in each configured vault,
whatever the configured default names, and on no other; it skips a vault it cannot read. The
watcher ends at once, non-zero, with one line naming the topic and the act that switches it
on, when its topic reads ``off``; the one-pass acts stay ungated. An unattended commit for a
topic reading ``off`` is refused where it is made, so a pass in flight when a person switches
its topic off commits nothing after the switch. Both writers end with status 75 when the same
changed fingerprint of their code is seen at the top of two cycles in a row, never in a tick.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

import pytest

from drivers.control_center import Configured, footprint, write_config
from drivers.entry_points import TOPIC, McpClient, _confirmed_run_once
from drivers.evaluations import golden_questions, seed_golden_set
from drivers.unattended import (
    PERSON,
    RESTART_STATUS,
    WaitingEvaluation,
    daemon_cycles,
    fingerprints_read_as,
    one_pass,
    rendered_units,
    runner_reads_alive,
    store_autonomy,
    switch_over_mcp,
    unattended_commit_below_the_entry_points,
    unattended_merge_below_the_entry_points,
    watch,
)
from drivers.vault_states import NOT_READABLE, new_vault, permissions, require_permissions_bind
from support.vault import run_git

ON = {"schema_version": 1, "state": "on"}
OFF = {"schema_version": 1, "state": "off"}


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


@pytest.fixture
def two_vaults(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> tuple[Path, Path]:
    """``main``, the configured default, whose topic reads ``off``; ``other``, not the
    default, whose topic reads ``on``. Both topics hold a golden set."""
    other = new_vault(vault_seed, tmp_path, "other")
    for vault in (template_vault, other):
        seed_golden_set(vault, golden_questions())
    store_autonomy(other, TOPIC, ON)
    vaults = [Configured("main", template_vault), Configured("other", other)]
    write_config(vault_config, vaults, "main")
    return template_vault, other


# ---------------------------------------------------------------------------
# The daemon
# ---------------------------------------------------------------------------


def test_the_daemon_ticks_the_topic_switched_on_in_a_vault_that_is_not_the_default_and_no_other(
    two_vaults: tuple[Path, Path],
) -> None:
    _, other = two_vaults

    ran = daemon_cycles(1, fake_tick=True)

    assert ran.ticks == [(other.resolve(), TOPIC)]


def test_moving_the_configured_default_between_two_cycles_changes_neither_set(
    two_vaults: tuple[Path, Path], vault_config: Path
) -> None:
    main, other = two_vaults
    moved = [Configured("main", main), Configured("other", other)]

    ran = daemon_cycles(
        2, fake_tick=True, between=lambda _n: write_config(vault_config, moved, "other")
    )

    assert ran.ticks == [(other.resolve(), TOPIC)] * 2


def test_the_real_tick_leaves_a_topic_switched_off_untouched_and_works_on_the_one_switched_on(
    two_vaults: tuple[Path, Path],
) -> None:
    main, other = two_vaults
    untouched, other_head = footprint(main), head(other)

    ran = daemon_cycles(1, fake_tick=False)

    assert footprint(main) == untouched
    assert ran.model_requests == 0
    assert not runner_reads_alive(main, TOPIC)
    assert head(other) != other_head, "the topic switched on was not worked on"


def test_a_vault_whose_root_cannot_be_read_is_skipped_and_the_other_worked_on(
    two_vaults: tuple[Path, Path], vault_config: Path, tmp_path: Path, vault_seed: Path
) -> None:
    require_permissions_bind()
    main, other = two_vaults
    broken = new_vault(vault_seed, tmp_path, "broken")
    store_autonomy(broken, TOPIC, ON)
    vaults = [Configured("broken", broken), Configured("main", main), Configured("other", other)]
    write_config(vault_config, vaults, "broken")

    with permissions(broken, NOT_READABLE):
        ran = daemon_cycles(1, fake_tick=True)

    assert ran.ticks == [(other.resolve(), TOPIC)]


# ---------------------------------------------------------------------------
# The watcher
# ---------------------------------------------------------------------------


def test_the_watcher_on_a_topic_switched_off_ends_at_once_with_one_line_and_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    before = footprint(template_vault)

    watched = watch(template_vault, TOPIC, ticks=3)

    assert watched.run.exit_code != 0, watched.run.stdout
    assert watched.ticks_slept == 0
    lines = watched.run.stderr.strip().splitlines()
    assert len(lines) == 1 and TOPIC in lines[0] and "--autonomy" in lines[0], lines
    assert footprint(template_vault) == before


def test_a_topic_switched_off_between_two_ticks_ends_the_watcher_at_the_next_tick(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    store_autonomy(template_vault, TOPIC, ON)

    watched = watch(
        template_vault,
        TOPIC,
        ticks=3,
        between=lambda n: n == 1 and store_autonomy(template_vault, TOPIC, OFF),
    )

    assert watched.run.exit_code != 0, watched.run.stdout
    assert watched.ticks_slept == 1


def test_the_watcher_on_a_topic_switched_on_ticks(vault_config: Path, template_vault: Path) -> None:
    seed_golden_set(template_vault, golden_questions())
    store_autonomy(template_vault, TOPIC, ON)

    watched = watch(template_vault, TOPIC, ticks=2)

    assert watched.ticks_slept == 2, watched.run.stderr


def test_one_pass_from_the_command_line_runs_on_a_topic_switched_off(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())

    passed = one_pass(template_vault, TOPIC)

    assert passed.exit_code == 0, passed.stderr


def test_a_confirmed_run_once_over_mcp_runs_on_a_topic_switched_off(
    vault_config: Path, template_vault: Path
) -> None:
    from unittest.mock import patch

    from drivers.entry_points import PASSING_SCALAR, _fake_evaluate

    seed_golden_set(template_vault, golden_questions())
    before = head(template_vault)

    with patch("knotica.mcp_server.tools_vault.harness_evaluate", _fake_evaluate(PASSING_SCALAR)):
        _confirmed_run_once()

    assert head(template_vault) != before


# ---------------------------------------------------------------------------
# The refusal where the commit is made
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "make",
    [unattended_commit_below_the_entry_points, unattended_merge_below_the_entry_points],
    ids=["commit", "merge"],
)
def test_an_unattended_write_for_a_topic_switched_off_is_refused_and_leaves_the_vault_as_it_was(
    make: object, vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    refused = make(template_vault, TOPIC, f"{TOPIC}/an-unattended-page.md")  # type: ignore[operator]

    assert refused == "ACCESS_DENIED"
    assert footprint(template_vault) == before


def test_an_unattended_commit_for_a_topic_switched_on_is_made(
    vault_config: Path, template_vault: Path
) -> None:
    store_autonomy(template_vault, TOPIC, ON)
    before = head(template_vault)

    made = unattended_commit_below_the_entry_points(
        template_vault, TOPIC, f"{TOPIC}/an-unattended-page.md"
    )

    assert made is None
    assert head(template_vault) != before


def test_a_pass_in_flight_when_a_person_switches_its_topic_off_commits_nothing_after_the_switch(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    store_autonomy(template_vault, TOPIC, ON)
    evaluation = WaitingEvaluation()
    daemon = threading.Thread(
        target=daemon_cycles, args=(1,), kwargs={"fake_tick": False, "evaluate": evaluation}
    )
    daemon.start()
    try:
        assert evaluation.entered.wait(timeout=60), "the pass never reached its evaluation"
        switched_off = switch_over_mcp(TOPIC, "off", "", PERSON)
        assert not switched_off.is_error, switched_off.payload
        the_switch = head(template_vault)
    finally:
        evaluation.release.set()
        daemon.join(timeout=120)

    assert run_git(template_vault, "rev-list", f"{the_switch}..HEAD").split() == []


def test_an_attended_commit_on_a_topic_switched_off_is_made(
    vault_config: Path, template_vault: Path
) -> None:
    before = head(template_vault)

    written = McpClient().write_page(TOPIC, "a-persons-page", "a person writes", PERSON)

    assert not written.is_error, written.payload
    assert head(template_vault) != before


# ---------------------------------------------------------------------------
# A writer that outlives its code
# ---------------------------------------------------------------------------

STAYS = [
    pytest.param(["a", "a", "a", "a", "a"], id="equal-fingerprints"),
    pytest.param(["a", "a", "b", "a", "a"], id="one-differing-cycle"),
    pytest.param(["a", "a", "b", "c", "a"], id="two-different-fingerprints-in-a-row"),
    pytest.param(
        ["a", OSError("unreadable"), OSError("unreadable"), "a", "a"], id="files-unreadable"
    ),
]


@pytest.mark.parametrize("fingerprints", STAYS)
def test_the_daemon_keeps_running_unless_one_changed_fingerprint_is_seen_twice_in_a_row(
    fingerprints: list[str | BaseException], two_vaults: tuple[Path, Path]
) -> None:
    with fingerprints_read_as(fingerprints):
        ran = daemon_cycles(4, fake_tick=True)

    assert ran.exit_status is None
    assert len(ran.ticks) == 4


def test_the_same_changed_fingerprint_at_the_top_of_two_cycles_ends_the_daemon_with_75_between_ticks(
    two_vaults: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    with fingerprints_read_as(["start-print", "start-print", "new-print", "new-print"]):
        ran = daemon_cycles(5, fake_tick=True)

    assert ran.exit_status == RESTART_STATUS
    assert len(ran.ticks) == 2, "the process ended inside a tick or a cycle late"
    (line,) = capsys.readouterr().err.strip().splitlines()
    assert "start-print" in line and "new-print" in line, line


def test_the_watcher_ends_with_75_on_its_own_line_saying_a_person_starts_it_again(
    vault_config: Path, template_vault: Path
) -> None:
    seed_golden_set(template_vault, golden_questions())
    store_autonomy(template_vault, TOPIC, ON)

    with fingerprints_read_as(["start-print", "start-print", "new-print", "new-print"]):
        watched = watch(template_vault, TOPIC, ticks=5)

    assert watched.run.exit_code == RESTART_STATUS
    assert re.search(r"\bstart\b", watched.run.stderr), watched.run.stderr


def test_the_unit_restarts_a_daemon_that_ends_with_75_under_launchd() -> None:
    plist = rendered_units()["launchd"]

    keep_alive = re.search(r"<key>KeepAlive</key>\s*(<true/>|<dict>.*?</dict>)", plist, re.S)
    assert keep_alive is not None, plist
    assert keep_alive.group(1) == "<true/>" or re.search(
        r"<key>SuccessfulExit</key>\s*<false/>", keep_alive.group(1)
    ), keep_alive.group(1)


def test_the_unit_restarts_a_daemon_that_ends_with_75_under_systemd() -> None:
    unit = rendered_units()["systemd"]

    assert re.search(r"^Restart=(always|on-failure)\s*$", unit, re.M), unit
    prevented = re.search(r"^RestartPreventExitStatus=(.*)$", unit, re.M)
    assert prevented is None or "75" not in prevented.group(1).split(), unit
