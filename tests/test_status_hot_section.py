"""The hot section ``render_nudge`` appends after its base lines.

The section is built by ``core/hot_print``; what this file pins is how the nudge uses it: after
every base line, within what those lines leave of the whole output's budget, behind its own guard
so that no failure of it costs the lines the nudge always printed, and read from the vault the
nudge was handed.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from knotica.cli.common import Console
from knotica.cli.status import render_nudge
from knotica.core.config import ResolvedVault
from knotica.core.hot_print import PRINT_BUDGET_BYTES
from knotica.core.status import gather_wiki_status
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"


def _write_layer(vault: Path, topic: str, text: str) -> None:
    path = vault / topic / ".knotica" / "HOT.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _render(vault: Path, payload: dict[str, Any] | None = None) -> str:
    out = io.StringIO()
    console = Console(quiet=False, verbose=False, use_color=False, out=out, err=io.StringIO())
    if payload is None:
        payload = gather_wiki_status(LocalFSStore(vault), vault, view="attention")
    render_nudge(console, payload, ResolvedVault("kb", vault))
    return out.getvalue()


def _with_many_topics(vault: Path, count: int) -> dict[str, Any]:
    payload = gather_wiki_status(LocalFSStore(vault), vault, view="attention")
    payload["topics"] = [{"topic": f"topic-{n:03d}", "signals": []} for n in range(count)]
    return payload


def test_the_hot_section_prints_after_every_base_line(template_vault: Path) -> None:
    base = _render(template_vault)
    _write_layer(template_vault, TOPIC, "Keep the canary out of reach.\n")

    printed = _render(template_vault)

    assert printed.startswith(base)
    section = printed[len(base) :].splitlines()
    assert "> Keep the canary out of reach." in section
    assert any(TOPIC in line for line in section)


def test_a_vault_with_no_layer_prints_the_base_lines_and_nothing_more(
    template_vault: Path,
) -> None:
    base = _render(template_vault)
    _write_layer(template_vault, TOPIC, "")

    assert _render(template_vault) == base


def test_the_section_takes_only_what_the_base_lines_leave_of_the_budget(
    template_vault: Path,
) -> None:
    # The base lines name the vault's path, whose length differs by machine and test name: 100
    # topics keep them well above 1,000 bytes on any machine and well inside the budget.
    payload = _with_many_topics(template_vault, 100)
    base = _render(template_vault, payload)
    assert 1_000 < len(base.encode()) < PRINT_BUDGET_BYTES
    _write_layer(template_vault, "topic-000", "x" * 80 + "\n" + ("y" * 80 + "\n") * 60)

    printed = _render(template_vault, payload)

    assert printed.startswith(base)
    assert len(printed.encode()) <= PRINT_BUDGET_BYTES
    assert len(printed) > len(base)


def test_base_lines_that_leave_no_room_print_whole_and_the_section_is_left_out(
    template_vault: Path,
) -> None:
    payload = _with_many_topics(template_vault, 400)
    base = _render(template_vault, payload)
    assert len(base.encode()) > PRINT_BUDGET_BYTES
    _write_layer(template_vault, "topic-000", "A layer.\n")

    assert _render(template_vault, payload) == base


def test_a_failure_to_gather_the_layers_leaves_the_base_lines_as_they_were(
    template_vault: Path,
) -> None:
    base = _render(template_vault)
    _write_layer(template_vault, TOPIC, "A layer.\n")

    with patch("knotica.cli.status.gather_layers", side_effect=RuntimeError("blew up")):
        assert _render(template_vault) == base


def test_a_failure_to_render_the_section_leaves_the_base_lines_as_they_were(
    template_vault: Path,
) -> None:
    base = _render(template_vault)
    _write_layer(template_vault, TOPIC, "A layer.\n")

    with patch("knotica.cli.status.render_hot_section", side_effect=ValueError("blew up")):
        assert _render(template_vault) == base


def test_a_failure_of_the_section_is_said_on_the_message_stream_when_verbose(
    template_vault: Path,
) -> None:
    _write_layer(template_vault, TOPIC, "A layer.\n")
    err = io.StringIO()
    console = Console(quiet=False, verbose=True, use_color=False, out=io.StringIO(), err=err)
    payload = gather_wiki_status(LocalFSStore(template_vault), template_vault, view="attention")

    with patch("knotica.cli.status.gather_layers", side_effect=RuntimeError("blew up")):
        render_nudge(console, payload, ResolvedVault("kb", template_vault))

    assert "blew up" in err.getvalue()


@pytest.mark.parametrize("payload_topics", [[], [{"topic": "ghost", "signals": []}]])
def test_a_payload_naming_no_topic_with_a_layer_prints_the_base_lines_only(
    template_vault: Path, payload_topics: list[dict[str, Any]]
) -> None:
    payload = gather_wiki_status(LocalFSStore(template_vault), template_vault, view="attention")
    payload["topics"] = payload_topics
    _write_layer(template_vault, TOPIC, "A layer that no listed topic owns.\n")

    printed = _render(template_vault, payload)

    assert "A layer that no listed topic owns." not in printed
