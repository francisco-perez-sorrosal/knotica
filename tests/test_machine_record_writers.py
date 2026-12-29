"""A topic's loop state, its records and its frozen golden set each have one writer.

The loop state is written only by ``core/loop_state.py`` (``write_loop_state``), a
measurement record only by ``core/operations/record_noise.py``, a canary reading and a
canary measurement only by ``core/operations/record_canary.py``, a canary's state file only
by ``core/operations/adopt_canary_band.py``, a canary's two set files (``canary.jsonl`` and its
``MANIFEST.json``) only by its freeze, ``evals/canary/freeze.py``, and the golden set's two
files (``golden.jsonl`` and its ``MANIFEST.json``) only by a person's freeze,
``evals/golden/freeze.py``, and the record of a candidate's verdict only by
``core/operations/record_floor_verdict.py``, and a topic's floors switch only by
``core/operations/switch_floors.py``. This scan of
``src/knotica`` fails the build when a module other than the record's owner both opens a
``VaultTransaction`` and names the record's path (the path helper, the folder constant,
the record's ``record_path`` or a literal path outside a docstring). A report is no owner:
it reads the canary and never writes it.

The adoption also reads the measurements it pools, so it may spell their folder; two rules
hold its writing instead: every write or delete of its transaction names the state file where
the write is, and every transaction it opens names ``TransactionOperation.BAND_ADOPT``. The same
two rules hold the freeze, which may spell no other record: its writes name a file of the set and
its transaction names ``TransactionOperation.CANARY_FREEZE``.

Stated limits: a path built under some other name, or reached through another module's
helper, is out of the scan's reach, so it is a structural tripwire, not a proof; a write of
the adoption whose path is built first is reported, but a write to the state file from a
helper of another module is not seen. And ``VaultTransaction`` itself does not refuse a
record written under another operation: ``write_loop_state`` commits under whatever
operation its caller names, and ``tests/test_band_adopt_writer.py`` pins that it does so for
every operation while keeping the band. Only the adoption's operation is held here; the
look writer takes its operation as a value, which a syntax scan cannot read, so the
operation of a reading and of a measurement is held by that writer's own tests.
"""

from __future__ import annotations

import ast
import fnmatch
from pathlib import Path

import pytest

from test_architecture_boundaries import _callee_name, _transaction_bound_names
from test_canary_isolation import REPORTS


SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "knotica"
TRANSACTION_CLASS = "VaultTransaction"
#: Each record's owner, and the names and literal fragments that spell its path. The
#: golden set's fragments carry their folder: ``MANIFEST.json`` alone is also a compiled
#: program's manifest, and an error message may name ``golden.jsonl`` without writing it.
OWNERS = {
    "loop state": (
        "core/loop_state.py",
        frozenset({"loop_state_path", "LOOP_STATE_FILENAME"}),
        ("loop-state.json",),
    ),
    "measurement record": (
        "core/operations/record_noise.py",
        frozenset({"NOISE_RECORDS_FOLDER", "record_path"}),
        (".knotica/noise",),
    ),
    "canary record": (
        "core/operations/record_canary.py",
        frozenset({"READINGS_FOLDER", "MEASUREMENTS_FOLDER", "record_path"}),
        (".knotica/canary/readings", ".knotica/canary/measurements"),
    ),
    "canary state": (
        "core/operations/adopt_canary_band.py",
        frozenset({"canary_state_path", "STATE_FILENAME"}),
        (".knotica/canary/state.json",),
    ),
    "canary set": (
        "evals/canary/freeze.py",
        frozenset({"canary_set_path", "canary_manifest_path", "CANARY_FILENAME"}),
        (".knotica/canary/canary.jsonl", ".knotica/canary/MANIFEST.json"),
    ),
    "golden set": (
        "evals/golden/freeze.py",
        frozenset({"golden_dataset_path", "golden_manifest_path"}),
        ("datasets/golden.jsonl", "datasets/MANIFEST.json"),
    ),
    "floors verdict": (
        "core/operations/record_floor_verdict.py",
        frozenset({"VERDICT_RECORDS_FOLDER", "verdict_record_path"}),
        (".knotica/verdicts",),
    ),
    "floors switch": (
        "core/operations/switch_floors.py",
        frozenset({"floors_switch_path"}),
        (".knotica/floors.json",),
    ),
}
#: ``record_path`` is the accessor of a measurement record and of both canary records alike, so
#: spelling it is no sign of writing the other's: the folders and the literal paths tell them apart.
RECORD_PATH = "record_path"
RECORD_PATH_OWNERS = frozenset({OWNERS["measurement record"][0], OWNERS["canary record"][0]})
#: The adoption owns the state file and reads the measurements it pools, so it may spell their
#: folder: the scan then holds, instead, that every write of its transaction names the state file
#: (:func:`writes_beyond_own_record`) and that the transaction is opened under its own operation
#: (:func:`operations_off_the_record`), as a module that owns one record and reads another must.
ADOPTION = OWNERS["canary state"][0]
#: The freeze owns the canary's two set files and reads no other record: the same two rules hold
#: it, with nothing it may spell to read.
FREEZE = OWNERS["canary set"][0]
MAY_SPELL_TO_READ = {
    ADOPTION: {"canary record": frozenset({"MEASUREMENTS_FOLDER"})},
    FREEZE: {},
}
OWN_OPERATION = {ADOPTION: "BAND_ADOPT", FREEZE: "CANARY_FREEZE"}
WRITE_METHODS = frozenset({"write", "delete"})


# --- no module but the owner opens a transaction and names the record's path ------------


def _docstring_nodes(tree: ast.Module) -> set[int]:
    owners = [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef | ast.FunctionDef))]
    return {id(doc) for node in owners if (doc := _docstring(node)) is not None}


def _docstring(node: ast.Module | ast.ClassDef | ast.FunctionDef) -> ast.Constant | None:
    first = node.body[0] if node.body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        return first.value
    return None


def _opens_a_transaction(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == TRANSACTION_CLASS)
            or (isinstance(node.func, ast.Attribute) and node.func.attr == TRANSACTION_CLASS)
        )
        for node in ast.walk(tree)
    )


def _spelled_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _literals(tree: ast.Module) -> list[str]:
    docstrings = _docstring_nodes(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def records_written_outside_their_owner(module: str, source: str) -> list[str]:
    """Each record ``module`` could write though it is not the record's owner."""
    tree = ast.parse(source)
    if not _opens_a_transaction(tree):
        return []
    names, literals = _spelled_names(tree), _literals(tree)
    if module in RECORD_PATH_OWNERS:
        names.discard(RECORD_PATH)
    reads = MAY_SPELL_TO_READ.get(module, {})
    return [
        record
        for record, (owner, spellings, fragments) in OWNERS.items()
        if module != owner
        and (
            (names & spellings) - reads.get(record, frozenset())
            or any(fragment in literal for fragment in fragments for literal in literals)
        )
    ]


def _own_record(module: str) -> tuple[frozenset[str], tuple[str, ...]]:
    """The names and the literal paths that spell the record ``module`` owns."""
    return next(
        (spellings, fragments) for owner, spellings, fragments in OWNERS.values() if owner == module
    )


def _spells(node: ast.expr, spellings: frozenset[str], fragments: tuple[str, ...]) -> bool:
    return any(
        (isinstance(part, ast.Name) and part.id in spellings)
        or (isinstance(part, ast.Attribute) and part.attr in spellings)
        or (
            isinstance(part, ast.Constant)
            and isinstance(part.value, str)
            and any(fragment in part.value for fragment in fragments)
        )
        for part in ast.walk(node)
    )


def writes_beyond_own_record(module: str, source: str) -> list[int]:
    """The line of each write or delete of ``module``'s transaction that does not name its own record.

    Only for a module that reads another record besides the one it owns (:data:`MAY_SPELL_TO_READ`):
    the path of each write must be spelled where the write is, so a path built first and handed in
    is reported too.
    """
    if module not in MAY_SPELL_TO_READ:
        return []
    tree = ast.parse(source)
    bound = _transaction_bound_names(tree)
    spellings, fragments = _own_record(module)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in WRITE_METHODS
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in bound
        and not (node.args and _spells(node.args[0], spellings, fragments))
    ]


def operations_off_the_record(module: str, source: str) -> list[int]:
    """The line of each transaction ``module`` opens under an operation but its own.

    The operation must be named in the call as ``TransactionOperation.<NAME>``: one passed in
    through a variable cannot be read, so it is reported too.
    """
    expected = OWN_OPERATION.get(module)
    if expected is None:
        return []
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and _callee_name(node.func) == TRANSACTION_CLASS
        and not _is_operation(_operation_of(node), expected)
    ]


def _operation_of(call: ast.Call) -> ast.expr | None:
    if len(call.args) > 2:
        return call.args[2]
    return next((kw.value for kw in call.keywords if kw.arg == "operation"), None)


def _is_operation(node: ast.expr | None, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name


def scan_tree(root: Path) -> dict[str, list[str]]:
    """Every module under ``root`` that could write a record it does not own."""
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        module = path.relative_to(root).as_posix()
        records = records_written_outside_their_owner(module, path.read_text(encoding="utf-8"))
        if records:
            found[module] = records
    return found


def test_only_each_records_owner_opens_a_transaction_and_names_its_path() -> None:
    assert scan_tree(SRC_ROOT) == {}


ROGUE_STATE = """
from knotica.core.loop_state import loop_state_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(loop_state_path("t"), "{}")
"""

ROGUE_RECORD_LITERAL = """
from knotica.core import transaction


def forge(store, root, principal):
    with transaction.VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/noise/r.json", "{}")
"""

ROGUE_GOLDEN_SET = """
from knotica.evals.golden.contract import golden_manifest_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(golden_manifest_path("t"), "{}")
"""

ROGUE_GOLDEN_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/datasets/golden.jsonl", "")
"""

ROGUE_VERDICT = """
from knotica.core.floors.recorded import verdict_record_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(verdict_record_path("t", "t.0123456789ab.5be01c9a"), "{}")
"""

ROGUE_FLOORS_SWITCH = """
from knotica.core.floors.switch import floors_switch_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(floors_switch_path("t"), "{}")
"""

ROGUE_READING_FOLDER = """
from knotica.core.records.canary import READINGS_FOLDER
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(f"t/{READINGS_FOLDER}/r.json", "{}")
"""

ROGUE_MEASUREMENT_FOLDER = """
from knotica.core.records import canary_measurement
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(f"t/{canary_measurement.MEASUREMENTS_FOLDER}/m.json", "{}")
"""

ROGUE_CANARY_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/canary/readings/r.json", "{}")
"""

ROGUE_CANARY_ACCESSOR = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal, reading):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(reading.record_path, reading.to_json())
"""

ROGUE_CANARY_SET_PATH = """
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import canary_set_path


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(canary_set_path("t"), "{}")
"""

ROGUE_CANARY_MANIFEST_PATH = """
from knotica.core.transaction import VaultTransaction
from knotica.evals import canary


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(canary.seal.canary_manifest_path("t"), "{}")
"""

ROGUE_CANARY_SET_NAME = """
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import CANARY_FILENAME


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(f"t/.knotica/canary/{CANARY_FILENAME}", "{}")
"""

ROGUE_CANARY_SET_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/canary/canary.jsonl", "{}")
"""

ROGUE_CANARY_MANIFEST_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/canary/MANIFEST.json", "{}")
"""

#: The shape of the freeze: the two files of the set, in one transaction, under its own operation.
THE_FREEZE = """
from knotica.core.operation_classes import TransactionOperation
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import canary_manifest_path, canary_set_path


def freeze(store, root, principal, topic, body, manifest):
    with VaultTransaction(
        store, root, TransactionOperation.CANARY_FREEZE, topic, "x", principal=principal
    ) as transaction:
        transaction.write(canary_set_path(topic), body)
        transaction.write(canary_manifest_path(topic), manifest)
"""

THE_FREEZE_UNDER_ANOTHER_OPERATION = THE_FREEZE.replace("CANARY_FREEZE", "CANARY_RECORD")

THE_FREEZE_UNDER_A_VARIABLE_OPERATION = THE_FREEZE.replace(
    "TransactionOperation.CANARY_FREEZE", "operation"
)

THE_FREEZE_WRITING_THE_STATE_FILE = THE_FREEZE + (
    '        transaction.write(f"{topic}/.knotica/canary/state.json", "{}")\n'
)

THE_FREEZE_WRITING_A_PATH_IT_BUILT_FIRST = THE_FREEZE.replace(
    "transaction.write(canary_manifest_path(topic), manifest)",
    'path = f"{topic}/.knotica/canary/state.json"\n        transaction.write(path, manifest)',
)

ROGUE_STATE_FILE = """
from knotica.core.operation_classes import TransactionOperation
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import canary_state_path


def forge(store, root, principal):
    operation = TransactionOperation.BAND_ADOPT
    with VaultTransaction(store, root, operation, "t", "x", principal=principal) as txn:
        txn.write(canary_state_path("t"), "{}")
"""

ROGUE_STATE_NAME = """
from knotica.evals.canary.seal import STATE_FILENAME
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(f"t/.knotica/canary/{STATE_FILENAME}", "{}")
"""

ROGUE_STATE_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/canary/state.json", "{}")
"""

#: The shape of the adoption: it reads the measurements and writes the state file, under its own
#: operation, naming the state path in its one write.
THE_ADOPTION = """
from knotica.core.operation_classes import TransactionOperation
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import canary_state_path


def adopt(store, root, principal, topic, ids):
    kept = [store.read_text(f"{topic}/{MEASUREMENTS_FOLDER}/{i}.json") for i in ids]
    with VaultTransaction(
        store, root, TransactionOperation.BAND_ADOPT, topic, "x", principal=principal
    ) as transaction:
        transaction.write(canary_state_path(topic), "".join(kept))
"""

THE_ADOPTION_UNDER_ANOTHER_OPERATION = THE_ADOPTION.replace("BAND_ADOPT", "CANARY_RECORD")

THE_ADOPTION_UNDER_A_VARIABLE_OPERATION = THE_ADOPTION.replace(
    "TransactionOperation.BAND_ADOPT", "operation"
)

THE_ADOPTION_WRITING_A_MEASUREMENT = THE_ADOPTION.replace(
    'transaction.write(canary_state_path(topic), "".join(kept))',
    'transaction.write(canary_state_path(topic), "{}")\n'
    '        transaction.write(f"{topic}/{MEASUREMENTS_FOLDER}/forged.json", "{}")',
)

THE_ADOPTION_WRITING_A_PATH_IT_BUILT_FIRST = THE_ADOPTION.replace(
    'transaction.write(canary_state_path(topic), "".join(kept))',
    'path = f"{topic}/{MEASUREMENTS_FOLDER}/forged.json"\n        transaction.write(path, "{}")',
)

THE_ADOPTION_DELETING_A_MEASUREMENT = THE_ADOPTION.replace(
    'transaction.write(canary_state_path(topic), "".join(kept))',
    'transaction.delete(f"{topic}/{MEASUREMENTS_FOLDER}/old.json")',
)

THE_ADOPTION_NAMING_THE_READINGS = THE_ADOPTION.replace(
    "MEASUREMENTS_FOLDER", "READINGS_FOLDER"
).replace("canary_measurement", "canary")

THE_ADOPTION_NAMING_A_RECORDS_PATH = THE_ADOPTION.replace(
    "{MEASUREMENTS_FOLDER}", "{reading.record_path}"
)


A_COMPILED_MANIFEST = """
from knotica.core.transaction import VaultTransaction


def write(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/compiled/MANIFEST.json", "{}")
"""

DOCUMENTED_ONLY = '''
"""Writes pages; the loop-state.json under .knotica/noise is someone else's."""
from knotica.core.transaction import VaultTransaction


def write(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/page.md", "# page")
'''


@pytest.mark.parametrize(
    ("source", "expected"),
    (
        pytest.param(ROGUE_STATE, ["loop state"], id="the-path-helper"),
        pytest.param(ROGUE_RECORD_LITERAL, ["measurement record"], id="a-literal-path"),
        pytest.param(ROGUE_VERDICT, ["floors verdict"], id="a-verdicts-path"),
        pytest.param(ROGUE_FLOORS_SWITCH, ["floors switch"], id="the-floors-switchs-path"),
        pytest.param(ROGUE_READING_FOLDER, ["canary record"], id="the-readings-folder"),
        pytest.param(ROGUE_MEASUREMENT_FOLDER, ["canary record"], id="the-measurements-folder"),
        pytest.param(ROGUE_CANARY_LITERAL, ["canary record"], id="a-literal-canary-path"),
        pytest.param(
            ROGUE_CANARY_ACCESSOR,
            ["measurement record", "canary record"],
            id="the-records-own-path",
        ),
        pytest.param(ROGUE_STATE_FILE, ["canary state"], id="the-state-files-path-function"),
        pytest.param(ROGUE_STATE_NAME, ["canary state"], id="the-state-files-name"),
        pytest.param(ROGUE_STATE_LITERAL, ["canary state"], id="a-literal-state-file"),
        pytest.param(ROGUE_CANARY_SET_PATH, ["canary set"], id="the-sets-path-function"),
        pytest.param(ROGUE_CANARY_MANIFEST_PATH, ["canary set"], id="the-manifests-path-function"),
        pytest.param(ROGUE_CANARY_SET_NAME, ["canary set"], id="the-sets-name"),
        pytest.param(ROGUE_CANARY_SET_LITERAL, ["canary set"], id="a-literal-set-file"),
        pytest.param(ROGUE_CANARY_MANIFEST_LITERAL, ["canary set"], id="a-literal-manifest"),
        pytest.param(ROGUE_GOLDEN_SET, ["golden set"], id="the-golden-set-helper"),
        pytest.param(ROGUE_GOLDEN_LITERAL, ["golden set"], id="a-literal-golden-set"),
        pytest.param(A_COMPILED_MANIFEST, [], id="a-compiled-programs-manifest"),
        pytest.param(DOCUMENTED_ONLY, [], id="a-docstring-names-it-only"),
    ),
)
def test_the_scan_reports_a_module_that_could_write_a_record_it_does_not_own(
    source: str, expected: list[str]
) -> None:
    assert records_written_outside_their_owner("core/rogue.py", source) == expected


def test_the_scan_leaves_each_owner_alone() -> None:
    assert records_written_outside_their_owner("core/loop_state.py", ROGUE_STATE) == []


def test_the_canary_writer_may_spell_the_records_accessor_and_its_own_folders() -> None:
    owner = "core/operations/record_canary.py"

    for source in (ROGUE_CANARY_ACCESSOR, ROGUE_READING_FOLDER, ROGUE_CANARY_LITERAL):
        assert records_written_outside_their_owner(owner, source) == []


def test_the_canary_writer_is_not_the_owner_of_the_measurement_records_folder() -> None:
    assert records_written_outside_their_owner(
        "core/operations/record_canary.py", ROGUE_RECORD_LITERAL
    ) == ["measurement record"]


def test_the_noise_writer_is_not_the_owner_of_the_canary_records() -> None:
    assert records_written_outside_their_owner(
        "core/operations/record_noise.py", ROGUE_READING_FOLDER
    ) == ["canary record"]


# --- the canary's state file: one owner, which only reads the measurements -----------------


def test_the_adoption_is_the_one_owner_of_the_state_file_and_the_look_writer_is_not() -> None:
    assert records_written_outside_their_owner(ADOPTION, THE_ADOPTION) == []
    assert records_written_outside_their_owner(
        "core/operations/record_canary.py", ROGUE_STATE_FILE
    ) == ["canary state"]
    assert records_written_outside_their_owner("core/rogue.py", THE_ADOPTION) == [
        "canary record",
        "canary state",
    ]


def test_the_adoption_may_spell_the_measurements_folder_and_nothing_else_of_the_look_writers() -> (
    None
):
    assert records_written_outside_their_owner(ADOPTION, ROGUE_MEASUREMENT_FOLDER) == []
    assert records_written_outside_their_owner(ADOPTION, THE_ADOPTION_NAMING_THE_READINGS) == [
        "canary record"
    ]
    assert records_written_outside_their_owner(ADOPTION, THE_ADOPTION_NAMING_A_RECORDS_PATH) == [
        "measurement record",
        "canary record",
    ]
    assert records_written_outside_their_owner(ADOPTION, ROGUE_CANARY_LITERAL) == ["canary record"]


@pytest.mark.parametrize(
    "source",
    (
        pytest.param(THE_ADOPTION_WRITING_A_MEASUREMENT, id="a-measurement-named-in-the-write"),
        pytest.param(THE_ADOPTION_WRITING_A_PATH_IT_BUILT_FIRST, id="a-path-built-first"),
        pytest.param(THE_ADOPTION_DELETING_A_MEASUREMENT, id="a-measurement-deleted"),
    ),
)
def test_a_write_of_the_adoption_that_does_not_name_the_state_file_is_reported(source: str) -> None:
    assert writes_beyond_own_record(ADOPTION, source) != []


def test_the_adoptions_one_write_names_the_state_file() -> None:
    assert writes_beyond_own_record(ADOPTION, THE_ADOPTION) == []


@pytest.mark.parametrize(
    "source",
    (
        pytest.param(THE_ADOPTION_UNDER_ANOTHER_OPERATION, id="another-operation"),
        pytest.param(THE_ADOPTION_UNDER_A_VARIABLE_OPERATION, id="an-operation-not-named"),
    ),
)
def test_a_transaction_of_the_adoption_not_under_band_adopt_is_reported(source: str) -> None:
    assert operations_off_the_record(ADOPTION, source) != []


def test_the_adoption_opens_its_transaction_under_band_adopt() -> None:
    assert operations_off_the_record(ADOPTION, THE_ADOPTION) == []
    assert operations_off_the_record("core/rogue.py", THE_ADOPTION_UNDER_ANOTHER_OPERATION) == []


def test_the_adoption_as_built_writes_only_the_state_file_under_band_adopt() -> None:
    source = (SRC_ROOT / ADOPTION).read_text(encoding="utf-8")

    assert writes_beyond_own_record(ADOPTION, source) == []
    assert operations_off_the_record(ADOPTION, source) == []


@pytest.mark.parametrize("report", ["core/status_canary.py", "mcp_server/tools_status.py"])
def test_a_report_that_opens_a_transaction_and_names_the_state_file_is_reported(
    report: str,
) -> None:
    assert records_written_outside_their_owner(report, ROGUE_STATE_FILE) == ["canary state"]


def test_no_owner_of_a_record_is_a_report() -> None:
    owners = [owner for owner, _names, _fragments in OWNERS.values()]

    assert [o for o in owners if any(fnmatch.fnmatch(o, pattern) for pattern in REPORTS)] == []


# --- the canary's two set files: one owner, the freeze, under its own operation -------------


def test_the_freeze_is_the_one_owner_of_the_set_and_its_manifest() -> None:
    assert records_written_outside_their_owner(FREEZE, THE_FREEZE) == []
    assert records_written_outside_their_owner("core/rogue.py", THE_FREEZE) == ["canary set"]
    for owner in ("core/operations/record_canary.py", ADOPTION):
        assert records_written_outside_their_owner(owner, THE_FREEZE) == ["canary set"]


def test_the_freeze_is_not_the_owner_of_the_other_canary_records() -> None:
    assert records_written_outside_their_owner(FREEZE, ROGUE_STATE_LITERAL) == ["canary state"]
    assert records_written_outside_their_owner(FREEZE, ROGUE_CANARY_LITERAL) == ["canary record"]


@pytest.mark.parametrize(
    "source",
    (
        pytest.param(THE_FREEZE_UNDER_ANOTHER_OPERATION, id="another-operation"),
        pytest.param(THE_FREEZE_UNDER_A_VARIABLE_OPERATION, id="an-operation-not-named"),
    ),
)
def test_a_transaction_of_the_freeze_not_under_canary_freeze_is_reported(source: str) -> None:
    assert operations_off_the_record(FREEZE, source) != []


@pytest.mark.parametrize(
    "source",
    (
        pytest.param(THE_FREEZE_WRITING_THE_STATE_FILE, id="the-state-file-named-in-the-write"),
        pytest.param(THE_FREEZE_WRITING_A_PATH_IT_BUILT_FIRST, id="a-path-built-first"),
    ),
)
def test_a_write_of_the_freeze_that_does_not_name_a_file_of_the_set_is_reported(
    source: str,
) -> None:
    assert writes_beyond_own_record(FREEZE, source) != []


def test_the_freeze_opens_its_transaction_under_canary_freeze_and_writes_the_set_only() -> None:
    assert operations_off_the_record(FREEZE, THE_FREEZE) == []
    assert writes_beyond_own_record(FREEZE, THE_FREEZE) == []


def test_the_freeze_as_built_writes_only_the_set_under_canary_freeze() -> None:
    source = (SRC_ROOT / FREEZE).read_text(encoding="utf-8")

    assert writes_beyond_own_record(FREEZE, source) == []
    assert operations_off_the_record(FREEZE, source) == []
