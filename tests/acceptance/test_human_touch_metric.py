"""Acceptance: human touches per merged change, computed over a vault's own history.

Histories are built two ways: by driving real operations through knotica's entry
points, and by forging commits by hand with whatever trailer block a scenario
needs. A hand-made commit with valid trailers is read exactly like one knotica
made, because the principal is self-declared.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from drivers.entry_points import (
    HOME,
    STATUS_JSON,
    STATUS_NUDGE,
    STATUS_TABLE,
    TOPIC,
    WIKI_STATUS_ATTENTION,
    WIKI_STATUS_SUMMARY,
    Declaration,
    McpClient,
    freeze_baseline_from_cli,
    init_vault_from_cli,
    read_surface,
)
from drivers.metric_readout import (
    UNAVAILABLE,
    MetricReading,
    read_metric,
    says_no_change_is_attributed_yet,
)
from drivers.vault_history import (
    forge_commit,
    forge_merged_branch,
    make_history_unreadable,
    messages_by_sha,
    principal,
)

OWNER_WRITES_A_PAGE = principal("human", "owner", "mcp", "write-page")
WORKER_STORES_A_SOURCE = principal("agent", "ingest-worker", "mcp", "store-source")
GATE_KEEPS_A_CANDIDATE = principal("gate", "loop-gate", "loop", "gate-merge")

JSON_SURFACES = [STATUS_JSON, WIKI_STATUS_SUMMARY, WIKI_STATUS_ATTENTION]
TEXT_SURFACES = [STATUS_TABLE, HOME, STATUS_NUDGE]
STATUS_SURFACES = [STATUS_JSON, STATUS_TABLE, WIKI_STATUS_SUMMARY]
INBOX_SURFACES = [HOME, STATUS_NUDGE, WIKI_STATUS_ATTENTION]


def expected_reading(
    touches: int, attributed: int, unattributed: int, per_change: float | None
) -> MetricReading:
    """The reading a surface should give; the ratio tolerates two-decimal display rounding."""
    ratio = None if per_change is None else cast(float, pytest.approx(per_change, abs=0.01))
    return MetricReading(touches, attributed, unattributed, ratio)


def summary_reading() -> MetricReading:
    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))
    assert isinstance(reading, MetricReading), f"expected a metric, got {reading!r}"
    return reading


def _forge_two_owner_pages_and_one_worker_source(vault: Path) -> None:
    """Template commit (unattributed), then three attributed changes, two of them touches."""
    forge_commit(vault, f"knotica(write_page): {TOPIC} — first owner page", OWNER_WRITES_A_PAGE)
    forge_commit(vault, f"knotica(write_page): {TOPIC} — second owner page", OWNER_WRITES_A_PAGE)
    forge_commit(vault, f"knotica(store_source): {TOPIC} — worker source", WORKER_STORES_A_SOURCE)


TWO_TOUCHES_OVER_THREE_CHANGES = expected_reading(
    touches=2, attributed=3, unattributed=1, per_change=2 / 3
)


# ---------------------------------------------------------------------------
# What a merged change is, and what counts as a touch
# ---------------------------------------------------------------------------


def test_a_branch_merged_into_the_default_branch_counts_as_one_change_holding_its_commits(
    vault_config: Path, template_vault: Path
) -> None:
    forge_merged_branch(
        template_vault,
        "loop/c/agentic-systems/candidate",
        [
            (f"knotica(write_page): {TOPIC} — owner page one", OWNER_WRITES_A_PAGE),
            (f"knotica(write_page): {TOPIC} — owner page two", OWNER_WRITES_A_PAGE),
            (f"knotica(store_source): {TOPIC} — worker source", WORKER_STORES_A_SOURCE),
        ],
        "Merge candidate loop/c/agentic-systems/candidate",
        GATE_KEEPS_A_CANDIDATE,
    )

    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))

    assert reading == expected_reading(touches=2, attributed=1, unattributed=1, per_change=2.0)


def test_a_vault_with_no_attributed_change_reports_touches_per_change_as_empty_not_zero(
    vault_config: Path, template_vault: Path
) -> None:
    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))

    assert reading == expected_reading(touches=0, attributed=0, unattributed=1, per_change=None)


def test_initializing_a_vault_is_an_attributed_change_but_not_a_human_touch(
    isolated_home: Path, hermetic_bin: Path, tmp_path: Path
) -> None:
    completed = init_vault_from_cli(tmp_path / "new-vault", hermetic_bin)
    assert completed.returncode == 0, completed.stderr

    reading = read_metric(STATUS_JSON, read_surface(STATUS_JSON))

    assert reading == expected_reading(touches=0, attributed=1, unattributed=0, per_change=0.0)


def test_re_baselining_a_topic_from_the_command_line_counts_as_one_human_touch(
    vault_config: Path, template_vault: Path
) -> None:
    completed = freeze_baseline_from_cli(template_vault, "0.50")
    assert completed.returncode == 0, completed.stderr

    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))

    assert reading == expected_reading(touches=1, attributed=1, unattributed=1, per_change=1.0)


def test_a_touch_is_decided_by_the_recorded_operation_never_by_the_subject_line(
    vault_config: Path, template_vault: Path
) -> None:
    forge_commit(
        template_vault,
        f"knotica(loop): {TOPIC} — freeze baseline 0.5000",
        principal("human", "owner", "cli", "rebaseline"),
    )
    forge_commit(
        template_vault,
        f"knotica(write_page): {TOPIC} — a page title over loop bookkeeping",
        principal("human", "owner", "mcp", "loop-state"),
    )

    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))

    assert reading == expected_reading(touches=1, attributed=2, unattributed=1, per_change=0.5)


# ---------------------------------------------------------------------------
# Older and foreign commits read as unknown
# ---------------------------------------------------------------------------


def test_commits_without_valid_principal_trailers_count_as_unattributed_and_are_never_rewritten(
    vault_config: Path, template_vault: Path
) -> None:
    forge_commit(template_vault, f"knotica(write_page): {TOPIC} — made before trailers", [])
    forge_commit(
        template_vault,
        f"knotica(write_page): {TOPIC} — three trailers, as before the operation was recorded",
        principal("human", "owner", "mcp", "write-page")[:3],
    )
    forge_commit(
        template_vault,
        f"knotica(write_page): {TOPIC} — a kind outside the allowed set",
        principal("robot", "owner", "mcp", "write-page"),
    )
    forge_commit(
        template_vault,
        f"knotica(write_page): {TOPIC} — a surface outside the allowed set",
        principal("human", "owner", "web", "write-page"),
    )
    forge_commit(
        template_vault,
        f"knotica(write_page): {TOPIC} — an operation outside the closed set",
        principal("human", "owner", "mcp", "write_page"),
    )
    history_before = messages_by_sha(template_vault)

    McpClient().write_page(TOPIC, "planning-loops", "add planning loops")

    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))
    history_after = messages_by_sha(template_vault)
    assert {sha: history_after.get(sha) for sha in history_before} == history_before, (
        "no existing commit may be rewritten or annotated"
    )
    assert reading == expected_reading(touches=1, attributed=1, unattributed=6, per_change=1.0)


# ---------------------------------------------------------------------------
# Status and the inbox report the metric
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", STATUS_SURFACES)
def test_status_reports_the_four_numbers_for_the_whole_vault(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    _forge_two_owner_pages_and_one_worker_source(template_vault)

    output = read_surface(surface)

    assert output.exit_code == 0, output.body
    assert read_metric(surface, output) == TWO_TOUCHES_OVER_THREE_CHANGES


@pytest.mark.parametrize("surface", INBOX_SURFACES)
def test_the_inbox_shows_the_four_numbers_for_the_whole_vault(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    _forge_two_owner_pages_and_one_worker_source(template_vault)

    output = read_surface(surface)

    assert output.exit_code == 0, output.body
    assert read_metric(surface, output) == TWO_TOUCHES_OVER_THREE_CHANGES


@pytest.mark.parametrize("surface", INBOX_SURFACES)
def test_the_inbox_says_plainly_when_no_change_is_attributed_yet(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    output = read_surface(surface)

    assert output.exit_code == 0, output.body
    assert says_no_change_is_attributed_yet(surface, output)


# ---------------------------------------------------------------------------
# An unreadable history never breaks status or the inbox
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", JSON_SURFACES)
def test_an_unreadable_history_reports_the_metric_unavailable_and_keeps_the_rest_of_the_payload(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    forge_commit(template_vault, f"knotica(write_page): {TOPIC} — owner page", OWNER_WRITES_A_PAGE)
    make_history_unreadable(template_vault)

    output = read_surface(surface)

    assert output.exit_code == 0, output.body
    assert [row["topic"] for row in output.body["topics"]] == [TOPIC]
    assert read_metric(surface, output) == UNAVAILABLE


@pytest.mark.parametrize("surface", TEXT_SURFACES)
def test_an_unreadable_history_reports_the_metric_unavailable_and_still_exits_zero_with_the_rest(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    forge_commit(template_vault, f"knotica(write_page): {TOPIC} — owner page", OWNER_WRITES_A_PAGE)
    make_history_unreadable(template_vault)

    output = read_surface(surface)

    assert output.exit_code == 0, output.body
    assert TOPIC in output.body
    assert read_metric(surface, output) == UNAVAILABLE


# ---------------------------------------------------------------------------
# The falsifier: a person's ingest and a worker's ingest, on a temporary vault
# ---------------------------------------------------------------------------


def test_an_owner_steered_ingest_raises_the_touches_and_a_worker_ingest_does_not(
    vault_config: Path, template_vault: Path
) -> None:
    mcp = McpClient()
    start = summary_reading()

    mcp.create_topic("robotics")
    mcp.store_source("robotics", "doe2024robots")
    mcp.write_page("robotics", "robot-planning", "add robot planning")
    after_owner = summary_reading()

    worker = Declaration("agent", "ingest-worker")
    mcp.store_source("robotics", "smith2025swarms", worker)
    mcp.write_page("robotics", "swarm-planning", "add swarm planning", worker)
    after_worker = summary_reading()

    assert (after_owner.human_touches - start.human_touches) == 3
    assert (after_owner.attributed_changes - start.attributed_changes) == 3
    assert (after_worker.human_touches - after_owner.human_touches) == 0
    assert (after_worker.attributed_changes - after_owner.attributed_changes) == 2
