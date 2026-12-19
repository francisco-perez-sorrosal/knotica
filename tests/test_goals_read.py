"""The guarded reader of a topic's goals and charter, its pass rate and its revealed siblings."""

from __future__ import annotations

import json
from pathlib import Path, PurePath
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.project import Counted, NoneApproved
from knotica.core.goals.read import (
    GoalsFiles,
    goals_summary,
    read_goals,
    read_goals_files,
    revealed_siblings,
)
from knotica.core.goals.record import (
    Absent,
    Answered,
    Charter,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    NeverClosed,
    NotAnswered,
    Retired,
    Unreadable,
    charter_path,
    goals_path,
    mint_goal_id,
    parse_citation_key,
    parse_goal_text,
    render_charter,
    render_goals,
)
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

TOPIC = "memory-core"
OWNER = Principal("human", "owner", "mcp")
CLOSED_AT = "2026-12-16T21:03:55Z"
MARKER = "Zephyrine marker sentence about quokka lattices"


# --- fixtures ---------------------------------------------------------------------------------


def evidence(verdict: str = "pass") -> Evidence:
    failed = verdict == "fail"
    return Evidence(
        at="2026-12-16T21:03:55Z",
        asked_at_commit="9f2b11e",
        requested_by=Principal("human", "owner", "cli"),
        model="claude-test-model",
        runner="compiled",
        answer="It keeps the step's state.",
        answer_truncated=False,
        cited=("wang2024awm",),
        pages_used=("memory-core/awm.md",),
        unresolved=(),
        matched=() if failed else ("wang2024awm",),
        verdict="fail" if failed else "pass",
        reasons=("must_cite_not_cited",) if failed else (),
    )


def open_check() -> CheckState:
    return CheckState(0, 0, None, NeverClosed())


def failing_check() -> CheckState:
    return CheckState(1, 0, evidence("fail"), NeverClosed())


def closed_check(outcome: Answered | NotAnswered | None = None, passing: bool = True) -> CheckState:
    sibling = Answered(evidence()) if outcome is None else outcome
    return CheckState(2, 1, evidence("pass" if passing else "fail"), Closed(CLOSED_AT, sibling))


def goal(
    number: int,
    check: CheckState | None = None,
    sibling: str | None = None,
    life: Current | Retired = Current(),  # noqa: B008
) -> Goal:
    return Goal(
        id=mint_goal_id(number),
        question=parse_goal_text(f"What does the workflow memory store, case {number}?"),
        must_cite=(parse_citation_key("wang2024awm"),),
        sibling=parse_goal_text(sibling or f"Which fields does the paper keep, case {number}?"),
        life=life,
        check=check or open_check(),
    )


def record(*goals: Goal, schema_version: int = 1) -> GoalsRecord:
    return GoalsRecord(schema_version=schema_version, next_id=100, goals=tuple(goals))


def charter(**changes: Any) -> Charter:
    fields: dict[str, Any] = {
        "schema_version": 1,
        "summary": "Agent memory, for questions on how agents remember.",
        "covers": ("workflow memory", "retrieval"),
        "leaves_out": ("training",),
        "owner_words": "I want this topic to answer how agents keep memory.",
        "approved_at": "2026-12-16T20:11:04Z",
        "approved_by": OWNER,
    }
    fields.update(changes)
    return Charter(**fields)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    (tmp_path / TOPIC / ".knotica").mkdir(parents=True)
    return tmp_path


def store_at(vault: Path) -> LocalFSStore:
    return LocalFSStore(vault)


def put(vault: Path, relative: str, text: str | bytes) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")


def put_goals(vault: Path, goals_record: GoalsRecord) -> None:
    put(vault, goals_path(TOPIC), render_goals(goals_record))


def put_charter(vault: Path, stored: Charter | None = None) -> None:
    put(vault, charter_path(TOPIC), render_charter(stored or charter()))


class FailingStore(LocalFSStore):
    """A store whose read of one path fails the way a disk or a permission can."""

    def __init__(self, root: Path, failing_path: str) -> None:
        super().__init__(root)
        self._failing_path = failing_path

    def read_text(self, path: str | PurePath) -> str:
        if str(path) == self._failing_path:
            raise PermissionError("denied")
        return super().read_text(path)


def read_error(**arguments: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        read_goals(**arguments)
    return raised.value


# --- the guarded reader: what a read may find --------------------------------------------------


def test_a_topic_with_neither_file_reads_both_as_absent(vault: Path) -> None:
    files = read_goals_files(store_at(vault), TOPIC)

    assert files == GoalsFiles(goals=Absent(), charter=Absent())


def test_a_topic_with_no_machine_folder_reads_both_as_absent(tmp_path: Path) -> None:
    (tmp_path / TOPIC).mkdir()

    files = read_goals_files(store_at(tmp_path), TOPIC)

    assert files == GoalsFiles(goals=Absent(), charter=Absent())


def test_stored_records_are_read_through_the_one_parser(vault: Path) -> None:
    stored = record(goal(1), goal(2))
    put_goals(vault, stored)
    put_charter(vault)

    files = read_goals_files(store_at(vault), TOPIC)

    assert files.goals == stored and files.charter == charter()


@pytest.mark.parametrize("text", ["{not json", "[]", '{"schema_version": 1}'])
def test_a_damaged_file_reads_as_malformed_and_never_raises(vault: Path, text: str) -> None:
    put(vault, goals_path(TOPIC), text)
    put(vault, charter_path(TOPIC), text)

    files = read_goals_files(store_at(vault), TOPIC)

    assert isinstance(files.goals, Unreadable) and files.goals.reason == "malformed"
    assert isinstance(files.charter, Unreadable) and files.charter.reason == "malformed"


def test_a_file_that_is_not_text_reads_as_malformed(vault: Path) -> None:
    put(vault, goals_path(TOPIC), b"\xff\xfe\x00 not utf-8")

    files = read_goals_files(store_at(vault), TOPIC)

    assert isinstance(files.goals, Unreadable) and files.goals.reason == "malformed"


def test_a_file_the_store_cannot_read_reads_as_read_failed(vault: Path) -> None:
    put_goals(vault, record(goal(1)))
    put_charter(vault)
    store = FailingStore(vault, goals_path(TOPIC))

    files = read_goals_files(store, TOPIC)

    assert isinstance(files.goals, Unreadable) and files.goals.reason == "read_failed"
    assert files.charter == charter(), "the other file is read on its own"


def test_a_folder_where_a_file_belongs_reads_as_read_failed(vault: Path) -> None:
    (vault / goals_path(TOPIC)).mkdir()

    files = read_goals_files(store_at(vault), TOPIC)

    assert isinstance(files.goals, Unreadable) and files.goals.reason == "read_failed"


def test_a_record_of_a_higher_version_is_read_for_its_known_fields(vault: Path) -> None:
    put_goals(vault, record(goal(1), schema_version=7))
    put_charter(vault, charter(schema_version=3))

    files = read_goals_files(store_at(vault), TOPIC)

    assert isinstance(files.goals, GoalsRecord) and not files.goals.writable
    assert isinstance(files.charter, Charter) and not files.charter.writable
    assert goals_summary(files) == Counted(0, 1)


# --- the pass rate -----------------------------------------------------------------------------


def files_of(goals: Any = Absent(), stored_charter: Any = Absent()) -> GoalsFiles:
    return GoalsFiles(goals=goals, charter=stored_charter)


def test_no_record_and_no_charter_is_absent() -> None:
    assert goals_summary(files_of()) == Absent()


def test_a_charter_with_no_goals_record_is_none_approved() -> None:
    assert goals_summary(files_of(stored_charter=charter())) == NoneApproved()


def test_a_record_whose_every_goal_is_retired_is_none_approved() -> None:
    retired = goal(1, life=Retired("2026-12-16T22:00:00Z"))

    assert goals_summary(files_of(record(retired), charter())) == NoneApproved()


def test_the_pass_rate_counts_current_goals_only_and_those_whose_last_check_passes() -> None:
    goals = record(
        goal(1, closed_check()),
        goal(2, failing_check()),
        goal(3),
        goal(4, closed_check(), life=Retired("2026-12-16T22:00:00Z")),
    )

    assert goals_summary(files_of(goals, charter())) == Counted(1, 3)


def test_a_closed_goal_whose_last_check_failed_does_not_count_as_passing() -> None:
    goals = record(goal(1, closed_check(passing=False)))

    assert goals_summary(files_of(goals, charter())) == Counted(0, 1)


@pytest.mark.parametrize("reason", ["malformed", "read_failed"])
def test_an_unreadable_goals_record_is_the_pass_rate_unreadable_with_its_reason(
    reason: Any,
) -> None:
    summary = goals_summary(files_of(Unreadable(reason, "detail"), charter()))

    assert summary == Unreadable(reason, "detail")


def test_an_unreadable_charter_with_no_goals_record_is_unreadable_never_absent() -> None:
    summary = goals_summary(files_of(Absent(), Unreadable("read_failed")))

    assert summary == Unreadable("read_failed")


def test_counted_goals_stay_counted_when_only_the_charter_is_unreadable() -> None:
    summary = goals_summary(files_of(record(goal(1)), Unreadable("malformed")))

    assert summary == Counted(0, 1)


# --- goals.read: the answer --------------------------------------------------------------------


def read(vault: Path, **arguments: Any) -> dict[str, Any]:
    arguments.setdefault("which", "all")
    arguments.setdefault("limit", 20)
    arguments.setdefault("cursor", "")
    return read_goals(store_at(vault), TOPIC, **arguments)


def test_a_topic_the_vault_does_not_hold_is_refused(vault: Path) -> None:
    with pytest.raises(TopicNotFoundError):
        read_goals(store_at(vault), "nowhere", which="all", limit=20, cursor="")


def test_a_topic_with_no_record_answers_absent_with_the_next_step(vault: Path) -> None:
    answer = read(vault)

    assert answer["topic"] == TOPIC
    assert answer["goals"] == {"state": "absent"}
    assert answer["charter"] == {"state": "absent"}
    assert answer["items"] == []
    assert (answer["total_count"], answer["has_more"], answer["next_cursor"]) == (0, False, None)
    assert "goals_action=charter mode=dry-run" in answer["next"]


def test_a_set_charter_carries_no_next_step(vault: Path) -> None:
    put_goals(vault, record(goal(1)))
    put_charter(vault)

    assert "next" not in read(vault)


def test_approved_goals_answer_the_rate_the_charter_and_the_items_in_priority_order(
    vault: Path,
) -> None:
    put_goals(vault, record(goal(2, closed_check()), goal(1, failing_check()), goal(3)))
    put_charter(vault)

    answer = read(vault)

    assert answer["goals"] == {"state": "counted", "passing": 1, "total": 3}
    assert answer["charter"]["state"] == "set"
    assert answer["charter"]["approved_by"] == {"kind": "human", "id": "owner", "surface": "mcp"}
    assert [(item["id"], item["rank"]) for item in answer["items"]] == [
        ("g-002", 1),
        ("g-001", 2),
        ("g-003", 3),
    ]
    assert answer["total_count"] == 3 and answer["has_more"] is False


def test_retired_goals_are_not_items_and_do_not_count(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2, life=Retired("2026-12-16T22:00:00Z"))))
    put_charter(vault)

    answer = read(vault)

    assert [item["id"] for item in answer["items"]] == ["g-001"]
    assert answer["total_count"] == 1


@pytest.mark.parametrize(
    ("which", "expected"),
    [("all", ["g-001", "g-002", "g-003"]), ("passing", ["g-002"]), ("failing", ["g-001", "g-003"])],
)
def test_which_filters_the_items_and_keeps_each_goals_rank(
    vault: Path, which: str, expected: list[str]
) -> None:
    put_goals(vault, record(goal(1, failing_check()), goal(2, closed_check()), goal(3)))
    put_charter(vault)

    answer = read(vault, which=which)

    assert [item["id"] for item in answer["items"]] == expected
    assert answer["total_count"] == len(expected)
    assert answer["goals"] == {"state": "counted", "passing": 1, "total": 3}
    ranks = {"g-001": 1, "g-002": 2, "g-003": 3}
    assert all(item["rank"] == ranks[item["id"]] for item in answer["items"])


def test_an_unknown_which_is_refused_naming_the_valid_set(vault: Path) -> None:
    error = read_error(store=store_at(vault), topic=TOPIC, which="some", limit=20, cursor="")

    assert error.code == ErrorCode.INVALID_ARGUMENT
    assert "all" in error.fix and "failing" in error.fix and "passing" in error.fix


@pytest.mark.parametrize(("limit", "refused"), [(0, True), (1, False), (50, False), (51, True)])
def test_the_limit_holds_at_its_edges(vault: Path, limit: int, refused: bool) -> None:
    put_goals(vault, record(goal(1)))
    put_charter(vault)

    if refused:
        error = read_error(store=store_at(vault), topic=TOPIC, which="all", limit=limit, cursor="")
        assert error.code == ErrorCode.INVALID_ARGUMENT
    else:
        assert len(read(vault, limit=limit)["items"]) == 1


def test_a_limit_of_one_pages_through_every_goal_exactly_once(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2), goal(3)))
    put_charter(vault)

    first = read(vault, limit=1)
    second = read(vault, limit=1, cursor=first["next_cursor"])
    third = read(vault, limit=1, cursor=second["next_cursor"])

    pages = [first, second, third]
    assert [page["items"][0]["id"] for page in pages] == ["g-001", "g-002", "g-003"]
    assert [page["has_more"] for page in pages] == [True, True, False]
    assert third["next_cursor"] is None
    assert {page["total_count"] for page in pages} == {3}


def test_a_page_that_ends_exactly_on_the_last_goal_has_no_more(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2)))
    put_charter(vault)

    first = read(vault, limit=2)

    assert first["has_more"] is False and first["next_cursor"] is None


def test_a_cursor_goes_stale_once_the_goal_list_changes(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2), goal(3)))
    put_charter(vault)
    cursor = read(vault, limit=1)["next_cursor"]
    put_goals(vault, record(goal(1), goal(3)))

    error = read_error(store=store_at(vault), topic=TOPIC, which="all", limit=1, cursor=cursor)

    assert error.code == ErrorCode.INVALID_CURSOR
    assert error.fix == "Read again without a cursor."


def test_a_cursor_goes_stale_when_a_check_moves_a_goal_out_of_the_filter(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2), goal(3)))
    put_charter(vault)
    cursor = read(vault, which="failing", limit=1)["next_cursor"]
    put_goals(vault, record(goal(1, closed_check()), goal(2), goal(3)))

    error = read_error(store=store_at(vault), topic=TOPIC, which="failing", limit=1, cursor=cursor)

    assert error.code == ErrorCode.INVALID_CURSOR


def test_a_cursor_belongs_to_the_filter_it_was_minted_for(vault: Path) -> None:
    put_goals(vault, record(goal(1), goal(2), goal(3)))
    put_charter(vault)
    cursor = read(vault, which="all", limit=1)["next_cursor"]

    error = read_error(store=store_at(vault), topic=TOPIC, which="failing", limit=1, cursor=cursor)

    assert error.code == ErrorCode.INVALID_CURSOR


@pytest.mark.parametrize("cursor", ["x", "not base64!", "e30="])
def test_a_forged_cursor_is_refused(vault: Path, cursor: str) -> None:
    put_goals(vault, record(goal(1)))
    put_charter(vault)

    error = read_error(store=store_at(vault), topic=TOPIC, which="all", limit=1, cursor=cursor)

    assert error.code == ErrorCode.INVALID_CURSOR


@pytest.mark.parametrize("reason", ["malformed", "read_failed"])
def test_an_unreadable_goals_file_answers_unreadable_with_no_items(
    vault: Path, reason: str
) -> None:
    put_charter(vault)
    if reason == "malformed":
        put(vault, goals_path(TOPIC), "{broken")
        store: LocalFSStore = store_at(vault)
    else:
        put_goals(vault, record(goal(1)))
        store = FailingStore(vault, goals_path(TOPIC))

    answer = read_goals(store, TOPIC, which="all", limit=20, cursor="")

    assert answer["goals"] == {"state": "unreadable", "reason": reason}
    assert answer["charter"]["state"] == "set"
    assert answer["items"] == [] and answer["total_count"] == 0


def test_an_unreadable_charter_is_stated_beside_goals_that_still_read(vault: Path) -> None:
    put_goals(vault, record(goal(1)))
    put(vault, charter_path(TOPIC), "{broken")

    answer = read(vault)

    assert answer["charter"] == {"state": "unreadable", "reason": "malformed"}
    assert answer["goals"] == {"state": "counted", "passing": 0, "total": 1}
    assert "next" not in answer


# --- the sibling stays sealed until its goal first closes -------------------------------------


def test_an_open_goals_answer_holds_neither_its_sibling_nor_its_length_nor_a_digest(
    vault: Path,
) -> None:
    put_goals(
        vault, record(goal(1, sibling=MARKER), goal(2, failing_check(), sibling=MARKER + "2"))
    )
    put_charter(vault)

    page = read(vault, limit=1)
    wire = json.dumps([page, read(vault, cursor=page["next_cursor"], limit=1)])

    assert "Zephyrine" not in wire and "quokka" not in wire
    assert "sibling" not in wire and str(len(MARKER)) not in wire


def test_a_closed_goals_answer_carries_its_sibling_and_the_sibling_check(vault: Path) -> None:
    put_goals(vault, record(goal(1, closed_check(), sibling=MARKER)))
    put_charter(vault)

    (item,) = read(vault)["items"]

    assert item["sibling"] == MARKER
    assert item["closed_at"] == CLOSED_AT
    assert item["sibling_check"]["answer"] == "It keeps the step's state."


# --- revealed siblings --------------------------------------------------------------------------


def test_only_a_closed_goal_whose_sibling_answered_is_a_revealed_sibling(vault: Path) -> None:
    put_goals(
        vault,
        record(
            goal(1, closed_check(), sibling=MARKER),
            goal(2, closed_check(NotAnswered())),
            goal(3, failing_check(), sibling=MARKER + "3"),
            goal(4),
        ),
    )
    put_charter(vault)

    revealed = revealed_siblings(store_at(vault), TOPIC)

    assert [candidate["goal_sibling_of"] for candidate in revealed] == ["g-001"]
    assert revealed[0]["question"] == MARKER
    assert revealed[0]["reference_answer"] == "It keeps the step's state."
    assert revealed[0]["citations"] == ["wang2024awm"]
    assert revealed[0]["pages_used"] == ["memory-core/awm.md"]
    assert revealed[0]["answer_truncated"] is False


def test_a_sibling_stays_revealed_after_its_goal_is_retired(vault: Path) -> None:
    retired = goal(1, closed_check(), life=Retired("2026-12-17T08:00:00Z"))
    put_goals(vault, record(retired))
    put_charter(vault)

    assert [c["goal_sibling_of"] for c in revealed_siblings(store_at(vault), TOPIC)] == ["g-001"]


def test_nothing_is_revealed_when_there_is_no_record_or_it_cannot_be_read(vault: Path) -> None:
    assert revealed_siblings(store_at(vault), TOPIC) == []

    put(vault, goals_path(TOPIC), "{broken")

    assert revealed_siblings(store_at(vault), TOPIC) == []
    assert revealed_siblings(FailingStore(vault, goals_path(TOPIC)), TOPIC) == []
