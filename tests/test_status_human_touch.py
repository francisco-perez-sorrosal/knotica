"""The ``human_touch`` block the status payload carries, and the line the inbox prints from it.

The metric itself is covered in ``test_touch_metric.py``; this file pins what the status
payload does with it: its shape in both views that carry it, an unreadable history
reporting itself without taking the rest of the payload down, and a text surface
rendering an older payload that has no block.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from knotica.cli.common import Console
from knotica.cli.status import render_nudge
from knotica.core.config import ResolvedVault
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal
from knotica.core.status import gather_wiki_status
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"
BLOCK_VIEWS = ["summary", "attention"]
A_PERSON = Principal("human", "owner", "cli")


def _gather(vault: Path, view: str) -> dict[str, Any]:
    return gather_wiki_status(LocalFSStore(vault), vault, view=view)


def _commit_a_decision_by_a_person(vault: Path) -> None:
    block = render_trailer_block(A_PERSON, TransactionOperation.WRITE_PAGE)
    run_git(vault, "commit", "--allow-empty", "-q", "-m", "a page", "-m", block)


def _console() -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    console = Console(quiet=False, verbose=False, use_color=False, out=out, err=io.StringIO())
    return console, out


@pytest.mark.parametrize("view", BLOCK_VIEWS)
def test_a_vault_with_only_its_template_commit_reports_no_attributed_change(
    template_vault: Path, view: str
) -> None:
    block = _gather(template_vault, view)["human_touch"]

    assert block == {
        "state": "measured",
        "touches": 0,
        "attributed_changes": 0,
        "unattributed_changes": 1,
        "touches_per_change": None,
    }


@pytest.mark.parametrize("view", BLOCK_VIEWS)
def test_a_person_s_decision_is_one_touch_over_one_attributed_change(
    template_vault: Path, view: str
) -> None:
    _commit_a_decision_by_a_person(template_vault)

    block = _gather(template_vault, view)["human_touch"]

    assert block["touches"] == 1
    assert block["attributed_changes"] == 1
    assert block["touches_per_change"] == 1.0


@pytest.mark.parametrize("view", BLOCK_VIEWS)
def test_an_unreadable_history_reports_unavailable_and_keeps_the_rest_of_the_payload(
    template_vault: Path, view: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(self: VaultVcs, ref: str) -> Any:
        raise GitError("git log failed: bad object HEAD")

    monkeypatch.setattr(VaultVcs, "commit_rows", unreadable)

    payload = _gather(template_vault, view)

    assert payload["human_touch"] == {
        "state": "unavailable",
        "reason": "git log failed: bad object HEAD",
    }
    assert [row["topic"] for row in payload["topics"]] == [TOPIC]


def test_the_inbox_prints_the_metric_line_from_the_payload_block(template_vault: Path) -> None:
    _commit_a_decision_by_a_person(template_vault)
    console, out = _console()

    render_nudge(console, _gather(template_vault, "attention"), ResolvedVault("kb", template_vault))

    assert (
        "Human touches per merged change: 1.00 (1 touches over 1 attributed changes; "
        "1 unattributed)"
    ) in out.getvalue()


def test_the_inbox_renders_a_payload_with_no_block_without_a_metric_line(
    template_vault: Path,
) -> None:
    payload = _gather(template_vault, "attention")
    del payload["human_touch"]
    console, out = _console()

    render_nudge(console, payload, ResolvedVault("kb", template_vault))

    assert "Human touches" not in out.getvalue()
    assert TOPIC in out.getvalue()
