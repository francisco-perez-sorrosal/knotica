"""The work in flight on a read topic's row of the overview.

A read topic carries ``work_in_flight``: how many open claims, published work awaiting the gate
and refused work awaiting rework it has. The vault's branches are read once for all its topics,
beside its history. When they cannot be read the three numbers are not known and the field is
``null``; no topic becomes a hole for it and everything else is read as before.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from support.bound import create_topic
from support.dispatch import build_dispatch_server, call_tool, payload_of
from support.vault import run_git

from knotica.core import branch_namespaces as names
from knotica.core import overview_read
from knotica.core.autonomy import Off
from knotica.core.last_activity import ActivityRead, ActivityUnavailable, Times, read_last_activity
from knotica.core.overview import (
    FlightUnavailable,
    Managed,
    Overview,
    TopicRead,
    VaultRead,
    WorkInFlight,
    render_overview,
)
from knotica.core.overview_read import VaultReads, read_overview, read_topic
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.session.flight import FlightCounts, read_flight
from knotica.core.vcs import GitError, VaultVcs
from knotica.mcp_server.tools_dispatch_vault import register_dispatch_vault_tools
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
SECOND = "second"
#: The keys of a read topic's row before the field was added, in the order they are rendered.
#: A topic the floors never judged, as its row has it.
NOTHING_JUDGED = {
    "switch": "off",
    "verdicts": {
        "state": "counted",
        "total": 0,
        "failed": 0,
        "doubtful": 0,
        "passed": 0,
        "not_applicable": 0,
    },
}
ROW_KEYS_BEFORE = [
    "name",
    "status",
    "score",
    "band",
    "trend",
    "last_activity",
    "signals",
    "autonomy",
    "floors",
    "goals",
]
THREE_COUNTS = ["open_claims", "awaiting_gate", "awaiting_rework"]


def _branch_with_a_commit(vault: Path, name_of_tip: Callable[[str], str]) -> str:
    """A branch off the default tip holding one commit, named for the tip it holds."""
    default = run_git(vault, "rev-parse", "--abbrev-ref", "HEAD").strip()
    scratch = "scratch-work"
    run_git(vault, "switch", "-q", "-c", scratch, default)
    page = vault / TOPIC / f"{scratch}.md"
    page.write_text("work\n", encoding="utf-8")
    run_git(vault, "add", str(page.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", "work")
    tip = run_git(vault, "rev-parse", scratch).strip()
    run_git(vault, "switch", "-q", default)
    final = name_of_tip(tip)
    run_git(vault, "branch", "-m", scratch, final)
    return final


def _claim(vault: Path, item: str) -> None:
    run_git(vault, "branch", names.claim_branch(TOPIC, item))


def _published(vault: Path, item: str) -> None:
    _branch_with_a_commit(vault, lambda tip: names.published_branch(TOPIC, item, tip))


def _refused(vault: Path, item: str) -> None:
    _branch_with_a_commit(vault, lambda tip: names.refused_branch(TOPIC, item, tip))


def _in_flight(vault: Path) -> None:
    """Two open claims, one published work item and one refused work item on ``TOPIC``."""
    _claim(vault, "open-a")
    _claim(vault, "open-b")
    _published(vault, "waiting-item")
    _refused(vault, "refused-item")


def _config(tmp_path: Path, vault: Path) -> Path:
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1\ndefault_vault = "alpha"\n\n[vaults.alpha]\npath = "{vault}"\n',
        encoding="utf-8",
    )
    return config


def _overview(config: Path) -> Overview:
    overview = read_overview(config)
    assert isinstance(overview, Overview), f"expected an overview, got {overview!r}"
    return overview


def _entries(config: Path) -> dict[str, Any]:
    (vault,) = _overview(config).vaults
    assert isinstance(vault, VaultRead)
    return {topic.name: topic for topic in vault.topics}


def _row(config: Path, topic: str) -> dict[str, Any]:
    (vault,) = render_overview(_overview(config))["vaults"]  # type: ignore[misc]
    (row,) = [entry for entry in vault["topics"] if entry["name"] == topic]  # type: ignore[index]
    return row  # type: ignore[no-any-return]


def _read_topic(config: Path, topic: str) -> TopicRead:
    entry = _entries(config)[topic]
    assert isinstance(entry, TopicRead), f"expected a read topic, got {entry!r}"
    return entry


class _GitCannotBeOpened:
    def __init__(self, root: Any) -> None:
        raise GitError("the vault's git cannot be opened")


def test_a_topic_with_no_work_in_flight_reads_three_zeros(
    tmp_path: Path, template_vault: Path
) -> None:
    entry = _read_topic(_config(tmp_path, template_vault), TOPIC)

    assert entry.work_in_flight == WorkInFlight(0, 0, 0)


def test_a_topic_counts_its_open_claims_published_work_and_refused_work_apart_from_another(
    tmp_path: Path, template_vault: Path
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, SECOND)
    _in_flight(template_vault)
    config = _config(tmp_path, template_vault)

    assert _read_topic(config, TOPIC).work_in_flight == WorkInFlight(2, 1, 1)
    assert _read_topic(config, SECOND).work_in_flight == WorkInFlight(0, 0, 0)


def test_the_counts_equal_the_totals_of_the_flight_read_on_the_same_state(
    tmp_path: Path, template_vault: Path
) -> None:
    _in_flight(template_vault)
    flight = read_flight(VaultVcs(template_vault), TOPIC)

    entry = _read_topic(_config(tmp_path, template_vault), TOPIC)

    assert entry.work_in_flight == WorkInFlight(
        flight.open_claims.total, flight.awaiting_gate.total, flight.awaiting_rework.total
    )


def test_the_row_is_the_old_keys_and_one_more_after_goals(
    tmp_path: Path, template_vault: Path
) -> None:
    row = _row(_config(tmp_path, template_vault), TOPIC)

    assert list(row) == [*ROW_KEYS_BEFORE, "work_in_flight"]


def test_the_rendered_field_is_three_integers_named_as_the_flight_names_them(
    tmp_path: Path, template_vault: Path
) -> None:
    _in_flight(template_vault)

    row = _row(_config(tmp_path, template_vault), TOPIC)

    assert row["work_in_flight"] == {"open_claims": 2, "awaiting_gate": 1, "awaiting_rework": 1}
    assert list(row["work_in_flight"]) == THREE_COUNTS


def test_a_vault_reads_its_work_in_flight_once_for_all_its_topics(
    tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, SECOND)
    asked: list[list[str]] = []
    original = overview_read.counts_by_topic

    def counting(vcs: VaultVcs, topics: Iterable[str]) -> Mapping[str, FlightCounts]:
        asked.append(sorted(topics))
        return original(vcs, topics)

    monkeypatch.setattr(overview_read, "counts_by_topic", counting)

    _overview(_config(tmp_path, template_vault))

    assert asked == [sorted([TOPIC, SECOND])]


def test_a_vault_opens_one_git_reader_for_all_its_topics(
    tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, SECOND)
    config = _config(tmp_path, template_vault)
    opened: list[Path] = []
    original = VaultVcs.__init__

    def counting(self: VaultVcs, root: Any) -> None:
        opened.append(Path(root))
        original(self, root)

    monkeypatch.setattr(VaultVcs, "__init__", counting)

    _overview(config)

    assert len(opened) == 1


def test_a_vault_whose_git_cannot_be_opened_has_no_work_in_flight_known_and_every_topic_is_read(
    tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, SECOND)
    _in_flight(template_vault)
    monkeypatch.setattr(overview_read, "VaultVcs", _GitCannotBeOpened)
    config = _config(tmp_path, template_vault)

    entries = [_read_topic(config, TOPIC), _read_topic(config, SECOND)]

    assert [entry.work_in_flight for entry in entries] == [FlightUnavailable()] * 2
    assert [_row(config, name)["work_in_flight"] for name in (TOPIC, SECOND)] == [None, None]


def test_a_failure_of_the_flight_read_alone_leaves_the_history_read_and_every_topic_read(
    tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, SECOND)

    def unreadable(vcs: VaultVcs, topics: Iterable[str]) -> Mapping[str, FlightCounts]:
        raise GitError("the branches cannot be read")

    monkeypatch.setattr(overview_read, "counts_by_topic", unreadable)
    config = _config(tmp_path, template_vault)

    entries = [_read_topic(config, TOPIC), _read_topic(config, SECOND)]

    assert [entry.work_in_flight for entry in entries] == [FlightUnavailable()] * 2
    assert all(isinstance(entry.last_activity, Times) for entry in entries)


def test_a_failure_of_the_flight_read_is_logged_with_the_vault_and_never_reaches_the_answer(
    tmp_path: Path,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def unreadable(vcs: VaultVcs, topics: Iterable[str]) -> Mapping[str, FlightCounts]:
        raise GitError(f"the branches of {template_vault} cannot be read")

    monkeypatch.setattr(overview_read, "counts_by_topic", unreadable)
    config = _config(tmp_path, template_vault)

    with caplog.at_level(logging.WARNING, logger=overview_read.__name__):
        rendered = json.dumps(render_overview(_overview(config)))

    assert str(template_vault) not in rendered
    assert any("'alpha'" in record.getMessage() for record in caplog.records)


def test_a_vault_reads_built_without_the_field_knows_no_work_in_flight(
    template_vault: Path,
) -> None:
    reads = VaultReads(
        activity=ActivityUnavailable(),
        history=HistoryUnavailable("GitError"),
        switches={TOPIC: Off("unreadable")},
    )

    entry = read_topic(LocalFSStore(template_vault), template_vault, "alpha", TOPIC, reads)

    assert isinstance(entry, TopicRead)
    assert entry.work_in_flight == FlightUnavailable()


def test_a_topic_read_takes_its_counts_from_the_vault_reads_and_opens_no_git_reader(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = VaultReads(
        activity=ActivityUnavailable(),
        history=HistoryUnavailable("GitError"),
        switches={TOPIC: Off("unreadable")},
        work_in_flight={TOPIC: WorkInFlight(4, 5, 6)},
    )
    monkeypatch.setattr(VaultVcs, "__init__", _GitCannotBeOpened.__init__)

    entry = read_topic(LocalFSStore(template_vault), template_vault, "alpha", TOPIC, reads)

    assert isinstance(entry, TopicRead)
    assert entry.work_in_flight == WorkInFlight(4, 5, 6)


def test_a_vault_is_its_topics_read_by_the_topic_reader_with_its_own_reads_including_the_flight(
    tmp_path: Path, template_vault: Path
) -> None:
    _in_flight(template_vault)
    config = _config(tmp_path, template_vault)
    vcs = VaultVcs(template_vault)
    activity = read_last_activity(vcs, [TOPIC])
    assert isinstance(activity, ActivityRead)
    reads = VaultReads(
        activity,
        read_vault_history(vcs, [TOPIC]),
        {TOPIC: Off("absent")},
        {TOPIC: WorkInFlight(2, 1, 1)},
        floors={TOPIC: NOTHING_JUDGED},
    )

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.managed is Managed.STANDALONE
    assert vault.last_activity == activity.vault
    assert vault.topics == (
        read_topic(LocalFSStore(template_vault), template_vault, "alpha", TOPIC, reads),
    )


def test_the_mcp_overview_passes_the_field_through(
    vault_config: Path, template_vault: Path
) -> None:
    del vault_config
    _in_flight(template_vault)
    server = build_dispatch_server(register_dispatch_vault_tools)

    payload = payload_of(call_tool(server, "vault", {"action": "overview"}))

    (vault,) = payload["vaults"]
    row = next(topic for topic in vault["topics"] if topic["name"] == TOPIC)
    assert row["work_in_flight"] == {"open_claims": 2, "awaiting_gate": 1, "awaiting_rework": 1}
