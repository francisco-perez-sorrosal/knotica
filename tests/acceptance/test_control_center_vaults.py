"""Acceptance: the overview lists every configured vault, the holes among them, and its topics.

``vault`` with ``action`` ``overview`` answers ``vaults``: one entry for each vault
``vault`` with ``action`` ``list`` lists, in that order, with its ``name``, ``default``,
``managed`` (``standalone``) and ``status``. A vault it read carries ``last_activity``,
``attention`` and ``topics``; one it could not read carries one ``reason`` of a closed
set and nothing else. A topic it could not read (an error of the operating system, or a
record its reader fails on, but not a line a reader skips) is a hole of its own. The listing of
vaults, and the status of every other vault, survive a vault that cannot be read.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import (
    Configured,
    answer_text,
    entries,
    entry,
    keys_by_place,
    overview,
    topic_rows,
    vault_call,
    wiki_status,
    write_config,
)
from drivers.entry_points import TOPIC, _data
from drivers.vault_states import (
    BREAKABLE_RECORDS,
    NOT_LISTABLE,
    NOT_READABLE,
    NOT_SEARCHABLE,
    Record,
    a_file_where_the_vault_should_be,
    add_topic,
    commit_all,
    folder_without_git,
    new_vault,
    permissions,
    plain_folder_without_git_or_schema,
    record_its_reader_fails_on,
    vault_whose_schema_is_a_folder,
    vault_without_schema,
    write_records,
)

ENTRY_OF_A_READ_VAULT = {
    "name",
    "default",
    "managed",
    "managed_reason",
    "status",
    "last_activity",
    "attention",
    "topics",
}
ENTRY_OF_A_HOLE = {"name", "default", "managed", "status", "reason"}

#: Every key the answer may hold, by the field it sits under; nothing totals or ranks.
ALLOWED_KEYS = {
    ("", "vaults"),
    *(
        ("vaults", key)
        for key in ENTRY_OF_A_READ_VAULT
        | {"reason", "catalog_state", "built_at", "built_commit", "vaults_listed"}
    ),
    *(
        ("vaults.last_activity", key)
        for key in ("status", "human", "agent", "gate", "policy", "unattributed")
    ),
    *(("vaults.attention", key) for key in ("blocked", "waiting", "running")),
    *(
        ("vaults.topics", key)
        for key in (
            "name",
            "status",
            "reason",
            "score",
            "band",
            "trend",
            "last_activity",
            "signals",
            "autonomy",
            "goals",
            "work_in_flight",
            "floors",
        )
    ),
    *(("vaults.topics.floors", key) for key in ("switch", "verdicts")),
    *(
        ("vaults.topics.floors.verdicts", key)
        for key in (
            "state",
            "reason",
            "total",
            "failed",
            "doubtful",
            "passed",
            "not_applicable",
        )
    ),
    *(
        ("vaults.topics.work_in_flight", key)
        for key in ("open_claims", "awaiting_gate", "awaiting_rework")
    ),
    *(
        ("vaults.topics.score", key)
        for key in ("scalar", "generation", "timestamp", "harness_version")
    ),
    *(("vaults.topics.trend", key) for key in ("direction", "reason")),
    *(("vaults.topics.goals", key) for key in ("state", "passing", "total", "reason")),
    *(
        ("vaults.topics.last_activity", key)
        for key in ("status", "human", "agent", "gate", "policy", "unattributed")
    ),
    *(("vaults.topics.signals", key) for key in ("kind", "urgency", "lane", "count")),
}


@pytest.fixture
def three_vaults(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> dict[str, Path]:
    """``main`` (the template vault), ``beta`` with a second topic, and ``gamma``; ``beta`` default."""
    beta = new_vault(vault_seed, tmp_path, "beta")
    add_topic(beta, "second-topic")
    gamma = new_vault(vault_seed, tmp_path, "gamma")
    vaults = {"main": template_vault, "beta": beta, "gamma": gamma}
    write_config(vault_config, [Configured(n, p) for n, p in vaults.items()], default="beta")
    return vaults


def listed_names() -> list[str]:
    result = vault_call("list")
    assert not result.is_error, result.payload
    return [item["name"] for item in _data(result.payload)["vaults"]]


# ---------------------------------------------------------------------------
# One entry per configured vault
# ---------------------------------------------------------------------------


def test_the_answer_holds_one_entry_for_each_vault_the_listing_lists_in_its_order(
    three_vaults: dict[str, Path],
) -> None:
    assert [item["name"] for item in overview()["vaults"]] == listed_names()


def test_the_answers_only_top_level_field_is_vaults(three_vaults: dict[str, Path]) -> None:
    assert set(overview()) == {"vaults"}


def test_default_is_true_for_exactly_the_vault_the_configured_default_names(
    three_vaults: dict[str, Path],
) -> None:
    assert {name: item["default"] for name, item in entries().items()} == {
        "main": False,
        "beta": True,
        "gamma": False,
    }


def test_default_is_false_for_every_entry_when_the_configured_default_names_no_configured_vault(
    three_vaults: dict[str, Path], vault_config: Path
) -> None:
    vaults = [Configured(name, path) for name, path in three_vaults.items()]
    write_config(vault_config, vaults, default="nowhere")

    assert [item["default"] for item in overview()["vaults"]] == [False, False, False]


def test_every_vault_read_or_not_is_managed_standalone(
    three_vaults: dict[str, Path], vault_config: Path
) -> None:
    vaults = [Configured(name, path) for name, path in three_vaults.items()]
    write_config(vault_config, [*vaults, Configured("pathless", None)], default="beta")

    assert {item["managed"] for item in overview()["vaults"]} == {"standalone"}


def test_a_read_vault_carries_its_activity_attention_and_topics_and_nothing_more(
    three_vaults: dict[str, Path],
) -> None:
    assert set(entry("beta")) == ENTRY_OF_A_READ_VAULT
    assert entry("beta")["status"] == "read"


def test_no_field_of_the_answer_lies_outside_those_the_specification_gives(
    three_vaults: dict[str, Path],
) -> None:
    assert keys_by_place(overview()) - ALLOWED_KEYS == set()


# ---------------------------------------------------------------------------
# A vault that cannot be read is a listed hole
# ---------------------------------------------------------------------------


def _missing(tmp_path: Path, _: Path) -> Path:
    return tmp_path / "no-such-folder"


def _a_file(tmp_path: Path, _: Path) -> Path:
    return a_file_where_the_vault_should_be(tmp_path, "a-file")


def _no_git(_: Path, vault: Path) -> Path:
    return folder_without_git(vault)


def _neither_git_nor_schema(tmp_path: Path, _: Path) -> Path:
    return plain_folder_without_git_or_schema(tmp_path, "plain")


def _no_schema(_: Path, vault: Path) -> Path:
    return vault_without_schema(vault)


def _schema_a_folder(_: Path, vault: Path) -> Path:
    return vault_whose_schema_is_a_folder(vault)


BROKEN = [
    pytest.param(_missing, "missing", id="a-path-that-does-not-exist"),
    pytest.param(_a_file, "missing", id="a-path-that-is-a-file"),
    pytest.param(_no_git, "not_git", id="a-folder-with-no-git"),
    pytest.param(_neither_git_nor_schema, "not_git", id="no-git-and-no-schema-reads-not-git"),
    pytest.param(_no_schema, "not_vault", id="a-repository-with-no-root-schema"),
    pytest.param(_schema_a_folder, "not_vault", id="a-root-schema-that-is-a-folder"),
]


@pytest.fixture
def two_good_vaults_and_room_for_a_bad_one(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> dict[str, Path]:
    return {"main": template_vault, "other": new_vault(vault_seed, tmp_path, "other")}


def _configure_with(config: Path, good: dict[str, Path], bad: Path | None) -> None:
    vaults = [
        Configured("main", good["main"]),
        Configured("bad", bad),
        Configured("other", good["other"]),
    ]
    write_config(config, vaults, default="main")


@pytest.mark.parametrize(("make", "reason"), BROKEN)
def test_a_vault_that_cannot_be_read_is_listed_unavailable_with_its_one_reason_and_nothing_more(
    make: Any,
    reason: str,
    two_good_vaults_and_room_for_a_bad_one: dict[str, Path],
    vault_config: Path,
    vault_seed: Path,
    tmp_path: Path,
) -> None:
    bad = make(tmp_path, new_vault(vault_seed, tmp_path, "to-break"))
    _configure_with(vault_config, two_good_vaults_and_room_for_a_bad_one, bad)

    hole = entry("bad")
    assert (hole["status"], hole["reason"], set(hole)) == ("unavailable", reason, ENTRY_OF_A_HOLE)


def test_a_vault_whose_table_names_no_path_is_unavailable_with_no_path(
    two_good_vaults_and_room_for_a_bad_one: dict[str, Path], vault_config: Path
) -> None:
    _configure_with(vault_config, two_good_vaults_and_room_for_a_bad_one, None)

    assert (entry("bad")["status"], entry("bad")["reason"]) == ("unavailable", "no_path")


@pytest.fixture
def an_unreadable_root(
    request: pytest.FixtureRequest,
    two_good_vaults_and_room_for_a_bad_one: dict[str, Path],
    vault_config: Path,
    vault_seed: Path,
    tmp_path: Path,
) -> Iterator[Path]:
    """A third vault whose root the process may not search, or may not list (the param)."""
    bad = new_vault(vault_seed, tmp_path, "locked")
    _configure_with(vault_config, two_good_vaults_and_room_for_a_bad_one, bad)
    with permissions(bad, request.param):
        yield bad


UNREADABLE_ROOTS = [
    pytest.param(NOT_SEARCHABLE, id="a-root-it-may-not-search"),
    pytest.param(NOT_LISTABLE, id="a-root-it-may-not-list"),
]


@pytest.mark.parametrize("an_unreadable_root", UNREADABLE_ROOTS, indirect=True)
def test_a_root_the_process_cannot_read_is_unavailable_as_unreadable(
    an_unreadable_root: Path,
) -> None:
    assert (entry("bad")["status"], entry("bad")["reason"]) == ("unavailable", "unreadable")


@pytest.mark.parametrize("an_unreadable_root", UNREADABLE_ROOTS, indirect=True)
def test_a_vault_that_cannot_be_read_hides_no_other_vault(an_unreadable_root: Path) -> None:
    assert {name: item["status"] for name, item in entries().items()} == {
        "main": "read",
        "bad": "unavailable",
        "other": "read",
    }


@pytest.mark.parametrize("an_unreadable_root", UNREADABLE_ROOTS, indirect=True)
def test_the_answer_holds_neither_the_unreadable_roots_path_nor_the_systems_error_text(
    an_unreadable_root: Path,
) -> None:
    text = answer_text(overview())

    assert str(an_unreadable_root) not in text and str(an_unreadable_root.resolve()) not in text
    assert "Permission denied" not in text and "Errno" not in text


def test_the_answer_holds_no_path_of_the_machine_for_any_hole(
    two_good_vaults_and_room_for_a_bad_one: dict[str, Path], vault_config: Path, tmp_path: Path
) -> None:
    _configure_with(vault_config, two_good_vaults_and_room_for_a_bad_one, tmp_path / "gone")

    text = answer_text(overview())
    assert str(tmp_path) not in text and str(tmp_path.resolve()) not in text


def test_a_default_naming_a_vault_that_cannot_be_read_still_answers_with_it_marked_default(
    two_good_vaults_and_room_for_a_bad_one: dict[str, Path], vault_config: Path, tmp_path: Path
) -> None:
    good = two_good_vaults_and_room_for_a_bad_one
    vaults = [Configured("bad", tmp_path / "gone"), Configured("main", good["main"])]
    write_config(vault_config, vaults, default="bad")

    assert (entry("bad")["default"], entry("bad")["reason"], entry("main")["status"]) == (
        True,
        "missing",
        "read",
    )


# ---------------------------------------------------------------------------
# A topic that cannot be read is a listed hole
# ---------------------------------------------------------------------------


@pytest.fixture
def three_topics(vault_config: Path, template_vault: Path) -> Path:
    add_topic(template_vault, "alpha-topic")
    add_topic(template_vault, "omega-topic")
    write_records(template_vault, "omega-topic", [Record(1, 0.4)])
    commit_all(template_vault, "a record for omega")
    return template_vault


def test_a_topic_folder_the_process_may_not_list_is_a_hole_and_its_vault_and_siblings_read(
    three_topics: Path,
) -> None:
    with permissions(three_topics / "alpha-topic", NOT_READABLE):
        rows = topic_rows("main")
        vault_status = entry("main")["status"]

    assert rows["alpha-topic"] == {
        "name": "alpha-topic",
        "status": "unavailable",
        "reason": "unreadable",
    }
    assert (vault_status, rows[TOPIC]["status"], rows["omega-topic"]["status"]) == (
        "read",
        "read",
        "read",
    )


def test_a_topic_whose_records_the_process_may_not_read_is_a_hole_with_only_its_name_status_and_reason(
    three_topics: Path,
) -> None:
    with permissions(three_topics / "omega-topic" / ".knotica" / "metrics.jsonl", NOT_READABLE):
        row = topic_rows("main")["omega-topic"]

    assert row == {"name": "omega-topic", "status": "unavailable", "reason": "unreadable"}


@pytest.fixture
def a_record_its_reader_fails_on(
    request: pytest.FixtureRequest,
    three_topics: Path,
    vault_config: Path,
    vault_seed: Path,
    tmp_path: Path,
) -> Path:
    """``omega-topic`` of ``main`` holds the record the param names, in bytes no reader can
    decode; a second vault, ``other``, is configured beside it."""
    other = new_vault(vault_seed, tmp_path, "other")
    write_config(
        vault_config, [Configured("main", three_topics), Configured("other", other)], "main"
    )
    return record_its_reader_fails_on(three_topics, "omega-topic", request.param)


@pytest.mark.parametrize("a_record_its_reader_fails_on", BREAKABLE_RECORDS, indirect=True)
def test_a_topic_holding_a_record_its_reader_fails_on_is_a_hole_with_only_its_name_status_and_reason(
    a_record_its_reader_fails_on: Path,
) -> None:
    row = topic_rows("main")["omega-topic"]

    assert row == {"name": "omega-topic", "status": "unavailable", "reason": "unreadable"}


@pytest.mark.parametrize("a_record_its_reader_fails_on", BREAKABLE_RECORDS, indirect=True)
def test_a_record_its_reader_fails_on_hides_neither_its_siblings_nor_any_other_vault(
    a_record_its_reader_fails_on: Path,
) -> None:
    rows = topic_rows("main")

    assert (
        entry("main")["status"],
        rows["alpha-topic"]["status"],
        rows[TOPIC]["status"],
        entry("other")["status"],
    ) == ("read", "read", "read", "read")


@pytest.mark.parametrize("a_record_its_reader_fails_on", BREAKABLE_RECORDS, indirect=True)
def test_the_answer_holds_neither_the_records_path_nor_the_text_of_the_readers_failure(
    a_record_its_reader_fails_on: Path, tmp_path: Path
) -> None:
    text = answer_text(overview())

    assert str(tmp_path) not in text and str(tmp_path.resolve()) not in text
    assert [word for word in ("codec", "decode", "0xff", "Errno") if word in text] == [], text


def test_a_malformed_line_of_the_evaluation_history_makes_no_hole_and_the_lines_that_parse_score(
    three_topics: Path,
) -> None:
    write_records(three_topics, "omega-topic", [Record(1, 0.4), "{ not a record", Record(2, 0.6)])
    commit_all(three_topics, "a malformed line between two evaluations")

    row = topic_rows("main")["omega-topic"]
    assert (row["status"], row["score"]["generation"], row["score"]["scalar"]) == ("read", 2, 0.6)


# ---------------------------------------------------------------------------
# The topics of a vault
# ---------------------------------------------------------------------------


def test_a_read_vaults_topics_are_knoticas_own_list_of_its_topics_in_that_order(
    three_topics: Path,
) -> None:
    scope = wiki_status("scope", vault="main")
    assert not scope.is_error, scope.payload

    assert [row["name"] for row in entry("main")["topics"]] == list(_data(scope.payload)["topics"])


def test_a_topic_row_that_was_read_carries_every_field_of_a_read_topic(three_topics: Path) -> None:
    row = topic_rows("main")["omega-topic"]

    assert set(row) == {
        "name",
        "status",
        "score",
        "band",
        "trend",
        "last_activity",
        "signals",
        "autonomy",
        "goals",
        "work_in_flight",
        "floors",
    }
    assert row["status"] == "read"


def test_a_vault_with_no_topic_answers_an_empty_list(
    vault_config: Path, template_vault: Path
) -> None:
    import shutil

    shutil.rmtree(template_vault / TOPIC)
    commit_all(template_vault, "remove the only topic")

    assert entry("main")["topics"] == []


def test_two_vaults_holding_a_topic_of_the_same_name_answer_two_rows_each_with_its_own_score(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> None:
    other = new_vault(vault_seed, tmp_path, "other")
    for vault, scalar in ((template_vault, 0.3), (other, 0.7)):
        write_records(vault, TOPIC, [Record(1, scalar)])
        commit_all(vault, "one evaluation")
    write_config(
        vault_config, [Configured("main", template_vault), Configured("other", other)], "main"
    )

    scores = [topic_rows(name)[TOPIC]["score"]["scalar"] for name in ("main", "other")]
    assert scores == [0.3, 0.7]


# ---------------------------------------------------------------------------
# The existing listing survives a vault that cannot be read
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["list", "status"])
@pytest.mark.parametrize("an_unreadable_root", [NOT_SEARCHABLE], indirect=True)
def test_the_listing_answers_and_lists_the_unreadable_vault_not_ready(
    action: str, an_unreadable_root: Path
) -> None:
    result = vault_call(action)

    assert not result.is_error, result.payload
    listed = {item["name"]: item for item in _data(result.payload)["vaults"]}
    assert (listed["bad"]["ready"], listed["main"]["ready"], listed["other"]["ready"]) == (
        False,
        True,
        True,
    )


@pytest.mark.parametrize("action", ["list", "status"])
@pytest.mark.parametrize("an_unreadable_root", [NOT_SEARCHABLE], indirect=True)
def test_the_listings_reason_for_the_unreadable_vault_holds_no_path_and_no_system_error(
    action: str, an_unreadable_root: Path, tmp_path: Path
) -> None:
    result = vault_call(action)

    listed = {item["name"]: item for item in _data(result.payload)["vaults"]}
    reason = listed["bad"]["detail"]
    assert str(an_unreadable_root) not in reason and "Errno" not in reason, reason
    assert "Errno" not in answer_text(result.payload)
    # The listing answers each vault's configured path; the unreadable one's is no exception.
    assert Path(listed["bad"]["path"]).name == an_unreadable_root.name, listed["bad"]


@pytest.mark.parametrize("vault_name", ["main", "other"])
@pytest.mark.parametrize("an_unreadable_root", [NOT_SEARCHABLE], indirect=True)
def test_the_summary_of_every_other_vault_answers_beside_an_unreadable_one(
    vault_name: str, an_unreadable_root: Path
) -> None:
    result = wiki_status("summary", vault=vault_name)

    assert not result.is_error, result.payload


@pytest.mark.parametrize("an_unreadable_root", [NOT_SEARCHABLE], indirect=True)
def test_a_call_naming_the_unreadable_vault_itself_still_fails_as_at_the_base(
    an_unreadable_root: Path,
) -> None:
    assert wiki_status("summary", vault="bad").is_error
