"""A vault's writer floor: one total decision, one read of ``.knotica/format.json``, one refusal.

A build below the floor, or one that cannot read the record, refuses ``WRITER_FLOOR`` and
writes nothing; a build at the floor changes nothing; a build above it, or a vault with no
record, is told the level to raise the floor to. The record is rewritten whole by
``floor_document``, which keeps every field it does not know and never lowers the floor.
"""

import json
import os
from pathlib import Path

import pytest

from knotica.core import format_level, writer_floor
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.kept_whole import Absent, Parsed, Unreadable, read_for_rewrite
from knotica.core.vault_layout import machine_record_kind
from knotica.core.writer_floor import (
    FLOOR_PATH,
    Admit,
    Floor,
    FloorRecord,
    NoFloor,
    Refuse,
    admit,
    decide,
    floor_document,
    read_floor,
)
from knotica.store import LocalFSStore

NEWER = {"a_newer_field": {"kept": [1, 2]}, "another": "kept"}


def _vault(tmp_path: Path, text: str | None = None) -> Path:
    root = tmp_path / "vault"
    (root / ".knotica").mkdir(parents=True)
    if text is not None:
        (root / FLOOR_PATH).write_text(text, encoding="utf-8")
    return root


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def build_at(monkeypatch: pytest.MonkeyPatch):
    def _set(level: int) -> None:
        monkeypatch.setattr(format_level, "FORMAT_LEVEL", level)

    return _set


# ---------------------------------------------------------------------------
# The decision: five rows, pure and total
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "reading", "expected"),
    [
        pytest.param(3, NoFloor(), Admit(raise_to=3), id="no-record-raises-to-the-builds-level"),
        pytest.param(4, Floor(3), Admit(raise_to=4), id="build-above-the-floor-raises-it"),
        pytest.param(3, Floor(3), Admit(raise_to=None), id="build-at-the-floor-leaves-it"),
        pytest.param(2, Floor(3), Refuse(floor=3), id="build-below-the-floor-is-refused"),
        pytest.param(9, Unreadable("it is not JSON"), Refuse(floor=None), id="unreadable-high"),
        pytest.param(1, Unreadable("it is not JSON"), Refuse(floor=None), id="unreadable-low"),
    ],
)
def test_the_decision_table_holds_row_by_row(level, reading, expected) -> None:
    assert decide(level, reading) == expected


def test_no_level_is_admitted_below_a_floor_and_a_raise_is_never_below_it() -> None:
    levels = range(1, 8)
    admitted = [
        (level, floor, decide(level, Floor(floor)))
        for level in levels
        for floor in levels
        if isinstance(decide(level, Floor(floor)), Admit)
    ]

    assert admitted and all(level >= floor for level, floor, _ in admitted)
    assert all(
        result.raise_to is None or result.raise_to > floor
        for _, floor, result in admitted
        if isinstance(result, Admit)
    )


def test_a_refusal_names_the_floor_only_when_it_could_be_read() -> None:
    assert decide(1, Floor(5)) == Refuse(floor=5)
    assert decide(9, Unreadable("x")) == Refuse(floor=None)


# ---------------------------------------------------------------------------
# Reading the record
# ---------------------------------------------------------------------------


def test_a_vault_with_no_format_record_reads_as_no_floor(tmp_path: Path) -> None:
    assert read_floor(_vault(tmp_path)) == NoFloor()


def test_a_vault_with_no_machine_folder_at_all_reads_as_no_floor(tmp_path: Path) -> None:
    (tmp_path / "bare").mkdir()

    assert read_floor(tmp_path / "bare") == NoFloor()


@pytest.mark.parametrize("text", ['{"writer_floor": 3}', json.dumps({"writer_floor": 3, **NEWER})])
def test_a_stored_floor_reads_with_or_without_fields_this_build_does_not_know(
    tmp_path: Path, text: str
) -> None:
    assert read_floor(_vault(tmp_path, text)) == Floor(3)


@pytest.mark.parametrize("version", [1, 2, "x", None])
def test_a_stored_schema_version_is_an_unknown_field_and_never_changes_the_reading(
    tmp_path: Path, version: object
) -> None:
    text = json.dumps({"schema_version": version, "writer_floor": 4})

    assert read_floor(_vault(tmp_path, text)) == Floor(4)


@pytest.mark.parametrize(
    "text",
    [
        "{ not json",
        "[]",
        '"3"',
        "null",
        "{}",
        '{"writer_floor": 0}',
        '{"writer_floor": -2}',
        '{"writer_floor": "3"}',
        '{"writer_floor": 3.0}',
        '{"writer_floor": true}',
        '{"writer_floor": null}',
        '{"writer_floor": [3]}',
        "",
    ],
    ids=lambda text: text or "empty",
)
def test_a_record_this_build_cannot_read_is_unreadable_never_absent(
    tmp_path: Path, text: str
) -> None:
    reading = read_floor(_vault(tmp_path, text))

    assert isinstance(reading, Unreadable)


def test_an_unreadable_reason_names_the_field_and_never_its_stored_value(tmp_path: Path) -> None:
    reading = read_floor(_vault(tmp_path, '{"writer_floor": "a-secret-looking-value"}'))

    assert isinstance(reading, Unreadable)
    assert "writer_floor" in reading.reason and "secret" not in reading.reason


def test_a_folder_where_the_record_belongs_is_unreadable(tmp_path: Path) -> None:
    root = _vault(tmp_path)
    (root / FLOOR_PATH).mkdir()

    assert isinstance(read_floor(root), Unreadable)


def test_a_link_where_the_record_belongs_is_unreadable_even_to_a_readable_file(
    tmp_path: Path,
) -> None:
    root = _vault(tmp_path)
    (root / "elsewhere.json").write_text('{"writer_floor": 1}', encoding="utf-8")
    os.symlink(root / "elsewhere.json", root / FLOOR_PATH)

    assert isinstance(read_floor(root), Unreadable)


# ---------------------------------------------------------------------------
# Admission
# ---------------------------------------------------------------------------


def test_admission_reads_the_builds_level_when_it_decides(tmp_path: Path, build_at) -> None:
    root = _vault(tmp_path, '{"writer_floor": 3}')

    build_at(3)
    at_the_floor = admit(root)
    build_at(5)
    above_it = admit(root)

    assert (at_the_floor, above_it) == (None, 5)


def test_a_vault_with_no_record_is_admitted_with_the_builds_level_to_record(
    tmp_path: Path, build_at
) -> None:
    build_at(2)

    assert admit(_vault(tmp_path)) == 2


def test_a_build_below_the_floor_is_refused_naming_both_levels_and_the_fix(
    tmp_path: Path, build_at
) -> None:
    build_at(1)

    with pytest.raises(KnoticaError) as refused:
        admit(_vault(tmp_path, '{"writer_floor": 7}'))

    error = refused.value
    assert error.code is ErrorCode.WRITER_FLOOR and not error.retryable
    assert "7" in error.message and "level 1" in error.message
    assert "format level 7 or above" in error.fix and "read the vault" in error.fix


def test_an_unreadable_record_refuses_every_level_without_naming_a_floor(
    tmp_path: Path, build_at
) -> None:
    build_at(9)

    with pytest.raises(KnoticaError) as refused:
        admit(_vault(tmp_path, "{ not json"))

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert "level 9" in refused.value.message and "not JSON" in refused.value.message
    assert FLOOR_PATH in refused.value.message


def test_admission_only_reads(tmp_path: Path, build_at) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 2, **NEWER}))
    before = _tree(root)

    build_at(4)
    admit(root)
    build_at(1)
    with pytest.raises(KnoticaError):
        admit(root)

    assert _tree(root) == before


# ---------------------------------------------------------------------------
# The record's text
# ---------------------------------------------------------------------------


def test_the_first_record_is_the_floor_and_nothing_else() -> None:
    assert json.loads(floor_document(Absent(), 2)) == {"writer_floor": 2}


def test_a_raise_keeps_every_field_the_stored_record_held_at_every_depth(tmp_path: Path) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 1, "schema_version": 1, **NEWER}))
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    written = json.loads(floor_document(stored, 3))

    assert written == {"writer_floor": 3, "schema_version": 1, **NEWER}


def test_a_record_written_at_the_stored_floor_is_the_same_data(tmp_path: Path) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 2, **NEWER}))
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    assert json.loads(floor_document(stored, 2)) == {"writer_floor": 2, **NEWER}


def test_a_floor_never_falls_under_floor_document(tmp_path: Path) -> None:
    root = _vault(tmp_path, '{"writer_floor": 4}')
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    with pytest.raises(ValueError, match="never falls"):
        floor_document(stored, 3)


def test_the_text_written_reads_back_as_the_floor_it_states(tmp_path: Path) -> None:
    root = _vault(tmp_path, floor_document(Absent(), 6))

    assert read_floor(root) == Floor(6)


# ---------------------------------------------------------------------------
# The record's name
# ---------------------------------------------------------------------------


def test_the_floors_path_is_the_one_the_merge_guard_protects() -> None:
    assert machine_record_kind(FLOOR_PATH) == "format"
    assert writer_floor.FLOOR_PATH == ".knotica/format.json"
