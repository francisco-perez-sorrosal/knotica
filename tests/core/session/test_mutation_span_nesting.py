"""``end`` appends its progress entry inside its own mutation span: the span must nest.

``append_progress`` takes a ``vault_mutation_span`` of its own. ``end`` will hold one around the
whole closing sequence (the append, then the publish or the removal of a claim), so the append runs
nested. These tests drive the real function inside a real outer span and pin what ``end`` relies
on: the append lands as its one commit without waiting on a lock its own thread holds, the lock
stays held until the outer span exits, and the outer span alone heals the vault while the floor
rises once, in that one commit.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, run_git

from knotica.core.operation_classes import read_trailer_block
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import Principal
from knotica.core.progress_journal import journal_path
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import VaultVcs
from knotica.core.writer_floor import FLOOR_PATH
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
NO_WAIT = 0.0

# A second process asks for the vault lock and says in one word whether it got it.
_PROBE = textwrap.dedent(
    """
    import sys
    from knotica.core.lock import LockBusyError, vault_lock
    try:
        with vault_lock(sys.argv[1], timeout=0.3):
            print("acquired")
    except LockBusyError:
        print("busy")
    """
)


def _append(vault: Path) -> dict[str, Any]:
    return append_progress(
        LocalFSStore(vault),
        vault,
        TOPIC,
        "Closed g-003",
        "Both keys cited.\n",
        "g-003",
        mode="apply",
        clock=lambda: NOON,
        principal=OWNER,
    )


def _another_process_gets_the_lock(vault: Path) -> bool:
    probe = subprocess.run(  # noqa: S603 -- this interpreter running a fixed script
        [sys.executable, "-c", _PROBE, str(vault)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return probe.stdout.strip() == "acquired"


def test_an_append_inside_a_span_returns_as_one_progress_commit(template_vault: Path) -> None:
    before = git_commit_count(template_vault)

    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        answer = _append(template_vault)

    assert git_commit_count(template_vault) == before + 1
    assert (answer["committed"], answer["commit"]) == (True, git_head_sha(template_vault))
    recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))
    assert recorded is not None
    assert recorded.operation.trailer == "progress-append"
    assert (template_vault / journal_path(TOPIC)).is_file()


def test_the_lock_stays_held_after_the_nested_append_until_the_outer_span_exits(
    template_vault: Path,
) -> None:
    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        _append(template_vault)
        free_while_held = _another_process_gets_the_lock(template_vault)
    free_after = _another_process_gets_the_lock(template_vault)

    assert (free_while_held, free_after) == (False, True)


def test_the_outer_span_alone_heals_and_the_floor_rises_once_in_the_one_commit(
    template_vault: Path, no_floor: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    healed: list[Path] = []
    real_heal = VaultVcs.heal_git_mutation_state

    def _heal(self: VaultVcs) -> None:
        healed.append(self.root)
        real_heal(self)

    monkeypatch.setattr(VaultVcs, "heal_git_mutation_state", _heal)
    before = git_commit_count(template_vault)

    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        _append(template_vault)

    assert len(healed) == 1
    assert git_commit_count(template_vault) == before + 1
    changed = run_git(template_vault, "show", "--name-only", "--format=", "HEAD").split()
    assert {FLOOR_PATH, journal_path(TOPIC)} <= set(changed)
    assert "writer_floor" in json.loads((template_vault / FLOOR_PATH).read_text(encoding="utf-8"))
