"""The build's format level is stated against the shapes of the records it writes.

A vault's writer floor compares one number, so the number has to move when a record's meaning
does. This test computes the shape of every record a rewriter writes whole or the merge guard
protects, from the code, and fails until ``knotica.core.format_level`` states the same shape:
either the level is raised by one and every shape redeclared, or the level is kept and the
change is appended to ``KEPT`` with a one-line reason. It imports record models and reads no
vault file.

A shape is the JSON schema of a Pydantic model, or the field names and types of a dataclass
together with those of every dataclass and the members of every enum its fields reach.
"""

import ast
import dataclasses
import enum
import hashlib
import json
from collections.abc import Mapping
from dataclasses import make_dataclass
from pathlib import Path
from typing import Any, get_args, get_type_hints

import pytest
from pydantic import BaseModel, create_model

from knotica.core import format_level
from knotica.core.arena import ArenaState
from knotica.core.autonomy import AutonomyRecord
from knotica.core.band import CanaryState
from knotica.core.compile_state import CompileState
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.floors.switch import SwitchRecord
from knotica.core.format_level import Kept
from knotica.core.goals.record import Charter, GoalsRecord
from knotica.core.golden_review import _CANDIDATE_KEYS
from knotica.core.loop_state import LoopState
from knotica.core.records import QARecord
from knotica.core.records.canary import CanaryReading
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.core.records.gaps import GapRecord
from knotica.core.records.noise import NoiseMeasurement
from knotica.core.vault_charter import VaultCharter
from knotica.core.vault_layout import MachineRecord
from knotica.core.writer_floor import FloorRecord
from knotica.evals.canary.seal import CanaryManifest, CanaryQuestion
from knotica.evals.golden.manifest import GoldenManifest

#: Each record by name to what states its shape: a model, a dataclass, or the fixed key list of
#: a dict the code builds by hand (the reviewed golden file's line).
RECORDS: Mapping[str, Any] = {
    "loop-state": LoopState,
    "arena-state": ArenaState,
    "compile-state": CompileState,
    "canary-state": CanaryState,
    "gap-record": GapRecord,
    "autonomy": AutonomyRecord,
    "format": FloorRecord,
    "noise-measurement": NoiseMeasurement,
    "golden-line": QARecord,
    "golden-manifest": GoldenManifest,
    "golden-review-line": _CANDIDATE_KEYS,
    "canary-question": CanaryQuestion,
    "canary-manifest": CanaryManifest,
    "canary-reading": CanaryReading,
    "canary-measurement": CanaryMeasurement,
    "goals-record": GoalsRecord,
    "charter-record": Charter,
    "vault-charter-record": VaultCharter,
    "verdict-record": VerdictRecord,
    "floors-switch": SwitchRecord,
}

#: Which of ``RECORDS`` each kind of record the merge guard protects is, so a kind added to the
#: guard without a declared shape fails here.
GUARDED_KINDS: Mapping[str, tuple[str, ...]] = {
    "loop-state": ("loop-state",),
    "measurement": ("noise-measurement",),
    "golden-set": ("golden-line", "golden-manifest"),
    "golden-review": ("golden-review-line",),
    "canary": ("canary-question", "canary-manifest", "canary-reading", "canary-measurement"),
    "autonomy": ("autonomy",),
    "format": ("format",),
    "goals": ("goals-record",),
    "charter": ("charter-record",),
    "vault-charter": ("vault-charter-record",),
    "verdict": ("verdict-record",),
    "floors-switch": ("floors-switch",),
}

#: The nine records a writer rewrites whole.
REWRITTEN_WHOLE = {
    "loop-state",
    "arena-state",
    "compile-state",
    "canary-state",
    "gap-record",
    "autonomy",
    "format",
    "verdict-record",
    "floors-switch",
}


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _reached(tp: object) -> list[type]:
    """The dataclasses and enums a type annotation names, however deeply it nests them."""
    found = [
        item
        for item in (tp, *get_args(tp))
        if isinstance(item, type)
        and (dataclasses.is_dataclass(item) or issubclass(item, enum.Enum))
    ]
    return found + [inner for arg in get_args(tp) for inner in _reached(arg)]


def _members(tp: type, seen: dict[str, object]) -> None:
    if tp.__qualname__ in seen:
        return
    if issubclass(tp, enum.Enum):
        seen[tp.__qualname__] = [member.value for member in tp]
        return
    seen[tp.__qualname__] = [(field.name, str(field.type)) for field in dataclasses.fields(tp)]
    for hint in get_type_hints(tp).values():
        for nested in _reached(hint):
            _members(nested, seen)


def shape_text(source: object) -> str:
    """The canonical JSON of ``source``'s shape (see the module docstring)."""
    if isinstance(source, type) and issubclass(source, BaseModel):
        return _canonical(source.model_json_schema())
    if isinstance(source, type) and dataclasses.is_dataclass(source):
        reached: dict[str, object] = {}
        _members(source, reached)
        return _canonical(reached)
    return _canonical(list(source))  # type: ignore[call-overload]


def shape_digest(source: object) -> str:
    return hashlib.sha256(shape_text(source).encode()).hexdigest()


def stated_shapes(declared: Mapping[str, str], kept: tuple[Kept, ...] = ()) -> dict[str, str]:
    """Each record's newest declaration: its last ``KEPT`` line, else its ``RECORD_SHAPES`` row."""
    newest = dict(declared)
    newest.update({line.record: line.digest for line in kept})
    return newest


def unstated(computed: Mapping[str, str], stated: Mapping[str, str]) -> list[str]:
    """The records whose shape the code has and the level does not state."""
    return sorted(name for name, digest in computed.items() if stated.get(name) != digest)


def remedy(names: list[str]) -> str:
    return (
        f"The shape of {', '.join(names)} changed without the build's format level saying so. "
        "Either raise FORMAT_LEVEL in knotica/core/format_level.py by one, redeclare every "
        "shape in RECORD_SHAPES and empty KEPT; or keep the level and append a Kept(record, "
        "digest, reason) line to KEPT with a one-line reason a build at the current level "
        "carries the change safely."
    )


COMPUTED = {name: shape_digest(source) for name, source in RECORDS.items()}


def test_every_record_shape_is_stated_by_the_format_level() -> None:
    stale = unstated(COMPUTED, stated_shapes(format_level.RECORD_SHAPES, format_level.KEPT))

    assert not stale, remedy(stale)


def test_a_changed_shape_is_unstated_and_the_message_names_both_remedies() -> None:
    stated = stated_shapes(COMPUTED)
    changed = {**COMPUTED, "loop-state": shape_digest(("a", "field", "added"))}

    stale = unstated(changed, stated)

    assert stale == ["loop-state"]
    words = remedy(stale)
    assert "raise FORMAT_LEVEL" in words and "append a Kept" in words


def test_stating_the_change_by_keeping_the_level_or_raising_it_is_enough() -> None:
    declared = {"loop-state": "old"}
    computed = {"loop-state": "new"}

    assert unstated(computed, stated_shapes(declared)) == ["loop-state"]
    kept = (Kept("loop-state", "new", "an optional field a build at this level ignores"),)
    assert unstated(computed, stated_shapes(declared, kept)) == []
    assert unstated(computed, stated_shapes({"loop-state": "new"})) == []


def test_the_newest_kept_line_of_a_record_is_its_declaration() -> None:
    kept = (Kept("format", "first", "one"), Kept("format", "second", "two"))

    assert stated_shapes({"format": "base"}, kept) == {"format": "second"}


def test_a_new_field_on_a_model_changes_its_digest() -> None:
    narrow = create_model("Model", name=(str, ...))
    wide = create_model("Model", name=(str, ...), added=(int, 0))

    assert shape_digest(narrow) != shape_digest(wide)


def test_a_new_field_on_a_dataclass_changes_its_digest() -> None:
    narrow = make_dataclass("Holder", [("name", str)])
    wide = make_dataclass("Holder", [("name", str), ("added", int)])

    assert shape_digest(narrow) != shape_digest(wide)


def test_a_new_member_of_an_enum_a_dataclass_holds_changes_its_digest() -> None:
    def holder(*members: str) -> type:
        return make_dataclass("Holder", [("color", enum.Enum("Color", members))])

    assert shape_digest(holder("red")) != shape_digest(holder("red", "blue"))


def test_a_change_inside_a_dataclass_nested_in_a_tuple_changes_the_outer_digest() -> None:
    def outer(value_type: type) -> type:
        inner = make_dataclass("Inner", [("value", value_type)])
        return make_dataclass("Outer", [("inner", tuple[inner, ...])])  # type: ignore[valid-type]

    assert shape_digest(outer(int)) != shape_digest(outer(str))
    assert shape_digest(outer(int)) == shape_digest(outer(int))


def test_the_fixed_keys_of_a_hand_built_dict_are_a_shape_too() -> None:
    assert shape_digest(("a", "b")) != shape_digest(("a", "b", "c"))


@pytest.mark.parametrize("record", sorted(RECORDS))
def test_no_shape_holds_an_object_address_that_would_differ_between_processes(
    record: str,
) -> None:
    assert " at 0x" not in shape_text(RECORDS[record])


def test_every_record_the_merge_guard_protects_has_a_declared_shape() -> None:
    declared = {name for names in GUARDED_KINDS.values() for name in names}

    assert set(GUARDED_KINDS) == set(get_args(MachineRecord))
    assert declared | REWRITTEN_WHOLE == set(RECORDS)


def test_the_stated_shapes_name_exactly_the_records_and_no_other() -> None:
    assert set(format_level.RECORD_SHAPES) == set(RECORDS)
    assert {line.record for line in format_level.KEPT} <= set(RECORDS)


def test_each_kept_line_gives_one_non_empty_line_of_reason() -> None:
    assert all(line.reason.strip() and "\n" not in line.reason for line in format_level.KEPT)


def test_the_format_level_is_a_positive_whole_number_and_is_one_in_this_build() -> None:
    assert type(format_level.FORMAT_LEVEL) is int
    assert format_level.FORMAT_LEVEL == 1


def test_the_module_that_states_the_level_imports_nothing_of_the_package() -> None:
    tree = ast.parse(Path(format_level.__file__).read_text(encoding="utf-8"))
    imported = {
        (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in getattr(node, "names", [])
    }

    assert "knotica" not in imported
