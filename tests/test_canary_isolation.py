"""Only the canary's own acts reach the canary: a source scan of ``src/knotica`` by syntax tree.

Each module is read for eight ways to reach a topic's canary (:class:`Reach`): parse its
questions, hash its bytes, read its two local files, read the manifest's digests, name its
paths, and read the three records it keeps (the readings, the measurements and the state
file). :data:`ALLOWED` says, once and as data, what each module may reach and why; a module
that is not on it may reach nothing. Five rules hold over the tree:

* a module reaches nothing the entry for it does not list (a module allowed to name the paths
  for the merge guard still fails if it imports the loader);
* an entry lists nothing its module does not reach: an entry wider than its module is a hole,
  so each is exactly what the scan finds in the module (:func:`unused_entries`);
* a module outside the list that names the canary's folder or one of its files in a string
  literal, or uses the constants and path functions that name them, fails;
* a report (:data:`REPORTS`) that imports the loader fails even when it is listed for something
  else;
* a module outside the list that reads or spells the readings, the measurements or the state
  file (by the constant, the path function or the reader, or by the path spelled out) fails.

A new module, or a part's new reach, is one line in :data:`ALLOWED`.

A second rule holds who may import what a look is made of and what it lets out
(:data:`IMPORTERS`): the acts, their values and their layouts only by the canary's own package
and the one command that carries the acts out, and the output only by those and the two other
commands that print a canary's refusals through it. Every canary text that leaves a process
leaves through those closed values, so a module that could reach one without being listed is a
way around them.

A name that a module *defines* with ``def`` is no use of it: a reader's body reaches the canary
through the paths and names it spells, which the scan reads, so the module that defines
``read_staging`` is held by the paths it names, and counting the definition would list a module
for what it is rather than for what it does. The call of a name, its import and its binding are
uses.

What this scan cannot see, and what holds it instead (each of the first four was shown to pass
the scan by a reviewer, and ``test_the_routes_the_docstring_says_the_scan_cannot_see_are_not_seen``
keeps each true: a scan changed to see one fails there, and the sentence is taken out):

* a path whose letters differ in case from the names the scan knows (``.Knotica/Canary/``):
  a case-insensitive disk opens it. What it could change in the default branch is held by the
  merge guard, which case-folds the path and refuses a branch that changes the canary's folder
  (``tests/test_merge_guard_canary.py``), and what it could let out of a process by the
  child-process tests of the acts, which search every channel of a real process for the
  invented words of a set;
* a path given as bytes, which the scan does not read as a string: the same two hold it;
* a path taken from a docstring, which the scan reads as prose and so never as a path: the
  acts' own child-process tests hold it, as they hold anything that reads the canary and lets
  its text out;
* a reader reached through ``getattr`` or another name built at run time: the acts' own tests
  (``tests/test_canary_look.py``, ``tests/test_canary_measure.py``, ``tests/test_canary_seal.py``),
  which hold what each act reads and what it lets out;
* it holds modules, not acts: a module allowed to read a canary file for one act could read it
  for another, which the acts' own tests hold;
* it holds who may read the three records, never who may write them: that is the write scan's
  (``tests/test_machine_record_writers.py``), and a record's text read by one module and parsed
  by another is seen only where a name or a spelled path appears;
* a dynamic import (``importlib``, ``__import__``);
* a path built from parts (a name that is never spelled whole, and a folder joined segment by
  segment);
* a walk of a folder that is not named (a directory listing that happens upon the canary's
  folder);
* a read through a helper that takes a path or a role (the named-path readers of
  ``core/named_paths.py`` and the dataset roles; two exist today), which the tests of those
  helpers close;
* a read by another module's helper: ``evals/canary/look.py`` and ``measure.py`` get the set's
  questions from ``look_plan.canary_planned_for``, which is listed for the parse, and the scan
  reads each module for what it names and imports, not for what its imports reach;
* a second process, and a tool outside knotica (``git``, a shell, an editor).

A reach is found by name, as the raw-write scan beside it finds one, so an alias of a name is
still found and a function of another module that carries the same name is found too.
"""

import ast
import fnmatch
import re
import shutil
import textwrap
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pytest

from test_architecture_boundaries import SRC_ROOT, _parse
from test_canary_raw_writes import CANARY_NAMES, CANARY_PATH_TEXT


class Reach(StrEnum):
    """One way to reach a topic's canary; the vocabulary of the allowed list."""

    PARSE = "parse the set"
    HASH = "hash its bytes"
    LOCAL_FILES = "read the local files"
    DIGESTS = "read the manifest's digests"
    PATHS = "name the paths"
    READINGS = "read the readings"
    MEASUREMENTS = "read the measurements"
    STATE = "read the state file"


PARSE, HASH, LOCAL_FILES, DIGESTS, PATHS, READINGS, MEASUREMENTS, STATE = Reach


@dataclass(frozen=True)
class Allowance:
    """What one module may reach, and the reason, in a phrase."""

    reaches: frozenset[Reach]
    why: str


def _allow(why: str, *reaches: Reach) -> Allowance:
    return Allowance(reaches=frozenset(reaches), why=why)


#: Module (relative to ``src/knotica``) -> what it may reach. A module not here reaches nothing.
ALLOWED: Mapping[str, Allowance] = {
    # The canary's own package: each module reaches what its act needs and no more.
    "evals/canary/seal.py": _allow(
        "spells the paths, judges the seal; its readers of the manifest's digests are found where"
        " they are called",
        PATHS,
        HASH,
        STATE,
    ),  # fmt: skip
    "evals/canary/load.py": _allow("the one parser of the set", PARSE, HASH, DIGESTS),
    "evals/canary/staging.py": _allow(
        "writes and reads the local files by spelling their paths; its reader of them is found"
        " where it is called",
        PATHS,
    ),  # fmt: skip
    "evals/canary/generate.py": _allow("takes citation keys of the set", PARSE, HASH, DIGESTS),
    "evals/canary/output.py": _allow("names the two local files it prints", PATHS),
    "evals/canary/select.py": _allow("orders sources from values it is handed"),
    "evals/canary/checks.py": _allow("compares values it is handed"),
    "evals/canary/prompts.py": _allow("builds requests from values it is handed"),
    "evals/canary/quiet.py": _allow("seals the process's channels"),
    "evals/canary/summary.py": _allow("value types of a summary"),
    "evals/canary/tables.py": _allow("lays out values it is handed"),
    "evals/canary/refusals.py": _allow("the words of each refusal"),
    "evals/canary/sheet.py": _allow("renders the sheet from values it is handed"),
    "evals/canary/signing.py": _allow("what a person signs: the would-be set, from values"),
    "evals/canary/walk.py": _allow("the generation walk over a plan"),
    "evals/canary/freeze.py": _allow(
        "reads the local files, checks the others", PATHS, LOCAL_FILES, HASH, DIGESTS
    ),
    # A look at the canary: its plan and its records.
    "evals/canary/look_plan.py": _allow(
        "plans a look against the set in force, from the looks taken",
        PARSE,
        HASH,
        DIGESTS,
        READINGS,
        MEASUREMENTS,
    ),  # fmt: skip
    "evals/canary/look.py": _allow(
        "gets the set's questions from look_plan.canary_planned_for, the loader's one call; no file itself"
    ),
    "evals/canary/measure.py": _allow(
        "gets the set's questions from look_plan.canary_planned_for, the loader's one call; no file itself"
    ),
    "core/canary_looks.py": _allow("the one reader of the looks taken", READINGS, MEASUREMENTS),
    "core/records/canary.py": _allow("says where a reading is kept", PATHS, READINGS),
    "core/records/canary_measurement.py": _allow("says where a measurement is kept", MEASUREMENTS),
    "core/operations/record_canary.py": _allow(
        "the one writer of a look: numbers it from the looks taken", READINGS, MEASUREMENTS
    ),
    # The band, the alarm's reports: they read the state and the seal's check, never a question.
    "core/status_canary.py": _allow(
        "builds the one report: the state, the looks, the seal's check, the sets held",
        PATHS,
        HASH,
        DIGESTS,
        READINGS,
        MEASUREMENTS,
        STATE,
    ),  # fmt: skip
    "core/operations/adopt_canary_band.py": _allow(
        "puts the band into use: reads the measurements and the set in force, writes the state",
        HASH,
        DIGESTS,
        MEASUREMENTS,
        STATE,
    ),  # fmt: skip
    # The canary's command line, and the units that keep its questions out of the other sets.
    "cli/eval_canary.py": _allow("generation alone: plans and runs it, reads no file of the set"),
    "cli/eval_canary_looks.py": _allow(
        "the two look modes; reads the measurements to name the one a new measurement pairs with",
        MEASUREMENTS,
    ),
    "cli/datasets.py": _allow("generation and the freeze", LOCAL_FILES, HASH, DIGESTS),
    "core/vault_layout.py": _allow("names the folder for the merge guard", PATHS),
    "core/named_paths.py": _allow("reads a path a caller names, and answers absent in the canary"),
    "evals/golden/freeze.py": _allow("refuses a canary question, by digest", DIGESTS),
    "evals/train_bootstrap.py": _allow("skips a canary question, by digest", DIGESTS),
    "core/operations/curate_example.py": _allow("refuses a canary question, by digest", DIGESTS),
}

#: Listed modules that a lane of the part has built and the tree does not hold yet; their entries
#: follow the requirement, not code, so widen one on the merge if its module needs more. Delete a
#: name here when its module merges.
WAITING_TO_MERGE: frozenset[str] = frozenset()

#: Modules that report on a topic; none may import the loader, whatever else is listed for it.
REPORTS = ("core/status*.py", "mcp_server/*", "cli/status.py", "dashboard/*")

#: The canary's loader, the one place its questions are parsed.
LOADER = "knotica.evals.canary.load"

#: What reads the canary, by name; the paths are :data:`CANARY_NAMES` and the literals beside it.
READER_NAMES: Mapping[Reach, frozenset[str]] = {
    PARSE: frozenset({"parse_canary_line"}),
    HASH: frozenset({"canary_in_force", "judge_canary", "read_canary_files"}),
    LOCAL_FILES: frozenset({"read_staging"}),
    DIGESTS: frozenset({"digests_held", "other_sets_held"}),
    READINGS: frozenset({"READINGS_FOLDER", "read_readings", "read_readings_at"}),
    MEASUREMENTS: frozenset({"MEASUREMENTS_FOLDER", "read_measurements", "read_measurements_at"}),
    STATE: frozenset({"STATE_FILENAME", "canary_state_path"}),
}

#: The three records' own names reach each record and nothing else: they are not a way to name
#: the folder.
FOLDER_NAMES = (
    CANARY_NAMES - READER_NAMES[STATE] - READER_NAMES[READINGS] - READER_NAMES[MEASUREMENTS]
)

#: A string literal that spells one of the three records. A bare ``state.json`` counts, but the
#: other machine files that end in ``state.json`` (``loop-state.json``, ``compile-state.json``,
#: ``arena-state.json``) are not it.
RECORD_TEXT: Mapping[Reach, re.Pattern[str]] = {
    READINGS: re.compile(r"canary/readings"),
    MEASUREMENTS: re.compile(r"canary/measurements"),
    STATE: re.compile(r"(?<![\w-])state\.json"),
}


def violations(root: Path, allowed: Mapping[str, Allowance] = ALLOWED) -> list[str]:
    """``<module>:<line> reaches <what>`` for each reach a module of ``root`` is not allowed."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        label = path.relative_to(root).as_posix()
        permitted = allowed[label].reaches if label in allowed else frozenset()
        is_report = any(fnmatch.fnmatch(label, pattern) for pattern in REPORTS)
        if is_report:
            permitted = permitted - {PARSE}
        for reach, line in sorted(reaches_of(_parse(path)).items(), key=lambda item: item[1]):
            if reach not in permitted:
                found.append(f"{label}:{line} reaches the canary ({reach.value})")
    return found


def unused_entries(root: Path, allowed: Mapping[str, Allowance] = ALLOWED) -> dict[str, list[str]]:
    """For each listed module ``root`` holds, the reaches its entry allows and the module does not make.

    An entry wider than its module is a hole: a later edit to the module reaches the canary by it
    and no rule notices.
    """
    found: dict[str, list[str]] = {}
    for label, entry in sorted(allowed.items()):
        if (root / label).is_file():
            made = set(reaches_of(_parse(root / label)))
            unused = sorted(reach.value for reach in entry.reaches - made)
            if unused:
                found[label] = unused
    return found


def reaches_of(tree: ast.Module) -> dict[Reach, int]:
    """Each way ``tree`` reaches the canary, with the first line that does."""
    docstrings = _docstrings(tree)
    found: dict[Reach, int] = {}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        for reach in _reaches_at(node, docstrings):
            found[reach] = min(found.get(reach, line), line)
    return found


def _reaches_at(node: ast.AST, docstrings: list[ast.Constant]) -> set[Reach]:
    reaches: set[Reach] = set()
    if isinstance(node, ast.Import | ast.ImportFrom):
        reaches |= _loader_imported_by(node)
    name = _identifier(node)
    if name in FOLDER_NAMES:
        reaches.add(PATHS)
    reaches |= {reach for reach, names in READER_NAMES.items() if name in names}
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings:
        if CANARY_PATH_TEXT.search(node.value):
            reaches.add(PATHS)
        reaches |= {reach for reach, text in RECORD_TEXT.items() if text.search(node.value)}
    return reaches


def _identifier(node: ast.AST) -> str | None:
    """The name a node uses or imports, however it was imported or bound."""
    match node:
        case ast.Name(id=name):
            return name
        case ast.Attribute(attr=name) | ast.alias(name=name):
            return name
    return None


def _loader_imported_by(node: ast.Import | ast.ImportFrom) -> set[Reach]:
    """``PARSE`` when the statement imports the loader, as a module or from its package."""
    if isinstance(node, ast.Import):
        modules = [alias.name for alias in node.names]
    else:
        modules = [node.module or ""] + [f"{node.module}.{alias.name}" for alias in node.names]
    return {PARSE} if LOADER in modules else set()


def _docstrings(tree: ast.Module) -> list[ast.Constant]:
    """The docstring of the module and of each class and function: prose, never a path."""
    found: list[ast.Constant] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.append(first.value)
    return found


def listed_modules(
    root: Path, allowed: Mapping[str, Allowance] = ALLOWED
) -> tuple[set[str], set[str]]:
    """The listed modules ``root`` holds and those it does not."""
    present = {label for label in allowed if (root / label).is_file()}
    return present, set(allowed) - present


def test_no_module_of_the_tree_reaches_the_canary_beyond_what_the_list_allows() -> None:
    assert violations(SRC_ROOT) == []


#: Scripts outside the package that read a vault and must reach nothing of the canary; the list
#: above is the package's, so a script is held to the same rule with no entry at all.
SCANNED_SCRIPTS = (SRC_ROOT.parents[1] / "scripts" / "goals_pre_canary.py",)


@pytest.mark.parametrize("script", SCANNED_SCRIPTS, ids=lambda script: script.name)
def test_a_script_that_reads_a_vault_reaches_nothing_of_the_canary(script: Path) -> None:
    assert reaches_of(_parse(script)) == {}


def test_every_listed_module_is_in_the_tree_or_waiting_to_merge() -> None:
    present, absent = listed_modules(SRC_ROOT)

    stale = absent - WAITING_TO_MERGE
    assert not stale, (
        f"listed and absent, and not waiting to merge: {sorted(stale)}; present: {len(present)}"
    )


def test_every_entry_of_the_list_says_why() -> None:
    assert [label for label, entry in ALLOWED.items() if not entry.why.strip()] == []


def _violations_of_probe(
    tmp_path: Path, label: str, source: str, allowed: Mapping[str, Allowance] | None = None
) -> list[str]:
    probe = tmp_path / label
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(textwrap.dedent(source), encoding="utf-8")
    return violations(tmp_path, ALLOWED if allowed is None else allowed)


NAMES_THE_PATHS = {
    "a path spelled out": 'FOLDER = "memory/.knotica/canary"',
    "a file name spelled out": 'NAME = "canary.jsonl"',
    "a local file's name spelled out": 'NAME = "canary.review.md"',
    "a path spelled out inside an f-string": 'def path(t):\n    return f"{t}/.knotica/canary/x"',
    "the folder's constant": "from knotica.core.vault_layout import CANARY_DIR",
    "a path function of the seal": (
        "from knotica.evals.canary import seal\n\n\ndef at(t):\n    return seal.canary_set_path(t)"
    ),
}


@pytest.mark.parametrize("source", NAMES_THE_PATHS.values(), ids=NAMES_THE_PATHS.keys())
def test_a_module_outside_the_list_that_names_the_canarys_paths_fails_naming_it(
    tmp_path: Path, source: str
) -> None:
    found = _violations_of_probe(tmp_path, "core/probe.py", source)

    assert [
        line for line in found if line.startswith("core/probe.py:") and "name the paths" in line
    ]


READS_THE_CANARY = {
    "the loader by its module": ("from knotica.evals.canary.load import load", PARSE),
    "the loader from the package": ("from knotica.evals.canary import load", PARSE),
    "the loader by a plain import": ("import knotica.evals.canary.load", PARSE),
    "a question's parser": ("from knotica.evals.canary.seal import parse_canary_line", PARSE),
    "the reader of the local files": (
        "from knotica.evals.canary.staging import read_staging",
        LOCAL_FILES,
    ),
    "the reader of the local files through the module": (
        "from knotica.evals.canary import staging\n\n\ndef files(s, t):\n    return staging.read_staging(s, t)",
        LOCAL_FILES,
    ),
    "the check that hashes the set": (
        "from knotica.evals.canary.seal import canary_in_force",
        HASH,
    ),
    "the manifest's digests": ("from knotica.evals.canary import digests_held", DIGESTS),
}


@pytest.mark.parametrize(
    ("source", "reach"), READS_THE_CANARY.values(), ids=READS_THE_CANARY.keys()
)
def test_a_module_outside_the_list_that_reads_the_canary_fails_naming_it(
    tmp_path: Path, source: str, reach: Reach
) -> None:
    found = _violations_of_probe(tmp_path, "core/probe.py", source)

    assert [line for line in found if line.startswith("core/probe.py:") and reach.value in line]


READS_THE_RECORDS = {
    "the readings' folder": ("from knotica.core.records.canary import READINGS_FOLDER", READINGS),
    "the readings' reader": ("from knotica.core.canary_looks import read_readings", READINGS),
    "the readings' folder spelled out": ('FOLDER = "t/.knotica/canary/readings"', READINGS),
    "the readings' reader at a commit": (
        "from knotica.core.canary_looks import read_readings_at",
        READINGS,
    ),
    "the measurements' reader at a commit": (
        "from knotica.core.canary_looks import read_measurements_at",
        MEASUREMENTS,
    ),
    "the measurements' folder": (
        "from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER",
        MEASUREMENTS,
    ),
    "the measurements' reader": (
        "from knotica.core.canary_looks import read_measurements",
        MEASUREMENTS,
    ),
    "the measurements' folder spelled out": (
        'def at(t):\n    return f"{t}/.knotica/canary/measurements/x.json"',
        MEASUREMENTS,
    ),
    "the state file's path": ("from knotica.evals.canary.seal import canary_state_path", STATE),
    "the state file's name": ("from knotica.evals.canary.seal import STATE_FILENAME", STATE),
    "the state file's name spelled out": ('NAME = "state.json"', STATE),
    "the state file spelled out inside an f-string": (
        'def at(t):\n    return f"{t}/.knotica/canary/state.json"',
        STATE,
    ),
}


@pytest.mark.parametrize(
    ("source", "reach"), READS_THE_RECORDS.values(), ids=READS_THE_RECORDS.keys()
)
def test_a_module_outside_the_list_that_names_a_record_the_canary_keeps_fails_naming_it(
    tmp_path: Path, source: str, reach: Reach
) -> None:
    found = _violations_of_probe(tmp_path, "core/probe.py", source)

    assert [line for line in found if line.startswith("core/probe.py:") and reach.value in line]


@pytest.mark.parametrize(
    "source",
    [
        'NAME = "loop-state.json"',
        'NAME = "compile-state.json"',
        'NAME = "arena_state.json"',
        'FOLDER = "t/.knotica/readings-of-a-reader"',
        "from knotica.core.vault_layout import NOISE_RECORDS_FOLDER",
    ],
)
def test_a_name_that_is_not_one_of_the_canarys_records_is_left_alone(
    tmp_path: Path, source: str
) -> None:
    assert _violations_of_probe(tmp_path, "core/probe.py", source) == []


def test_a_module_allowed_the_state_file_may_not_read_the_readings(tmp_path: Path) -> None:
    allowed = {"core/probe.py": _allow("reads the state", STATE)}

    found = _violations_of_probe(
        tmp_path,
        "core/probe.py",
        """
        from knotica.evals.canary.seal import canary_state_path
        from knotica.core.canary_looks import read_readings
        """,
        allowed,
    )

    assert len(found) == 1, found
    assert found[0].startswith("core/probe.py:3 ") and READINGS.value in found[0]


def test_the_entry_of_each_listed_module_is_what_the_module_reaches_and_no_more() -> None:
    assert unused_entries(SRC_ROOT) == {}


def test_an_entry_that_lists_a_reach_its_module_does_not_make_is_reported(tmp_path: Path) -> None:
    allowed = {"core/probe.py": _allow("says more than it does", PARSE, DIGESTS, PATHS)}
    probe = tmp_path / "core/probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_text("from knotica.evals.canary.seal import digests_held\n", encoding="utf-8")

    assert unused_entries(tmp_path, allowed) == {
        "core/probe.py": sorted([PARSE.value, PATHS.value])
    }


def test_an_entry_that_lists_exactly_what_its_module_reaches_is_not_reported(
    tmp_path: Path,
) -> None:
    allowed = {"core/probe.py": _allow("checks disjointness", DIGESTS)}
    probe = tmp_path / "core/probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_text("from knotica.evals.canary.seal import digests_held\n", encoding="utf-8")

    assert unused_entries(tmp_path, allowed) == {}


def test_a_module_allowed_one_reach_still_fails_on_another(tmp_path: Path) -> None:
    allowed = {"cli/probe.py": _allow("names the paths for the merge guard", PATHS)}

    found = _violations_of_probe(
        tmp_path,
        "cli/probe.py",
        """
        from knotica.core.vault_layout import CANARY_DIR
        from knotica.evals.canary.load import load
        """,
        allowed,
    )

    assert len(found) == 1, found
    assert found[0].startswith("cli/probe.py:3 ") and PARSE.value in found[0]


@pytest.mark.parametrize(
    "label",
    ["core/status.py", "core/status_noise.py", "core/status_canary.py", "mcp_server/tools_probe.py"]
    + ["cli/status.py", "dashboard/__init__.py"],
)
def test_a_report_that_imports_the_loader_fails_even_when_listed_for_it(
    tmp_path: Path, label: str
) -> None:
    allowed = {label: _allow("listed for the wrong thing", PARSE, HASH)}

    found = _violations_of_probe(
        tmp_path, label, "from knotica.evals.canary.load import load\n", allowed
    )

    assert [line for line in found if line.startswith(f"{label}:") and PARSE.value in line]


def test_a_report_listed_for_the_hash_check_may_call_it(tmp_path: Path) -> None:
    allowed = {"core/status.py": _allow("tells a state, never a question", HASH)}

    found = _violations_of_probe(
        tmp_path,
        "core/status.py",
        "from knotica.evals.canary.seal import canary_in_force\n",
        allowed,
    )

    assert found == []


def test_a_listed_module_may_reach_what_its_entry_lists(tmp_path: Path) -> None:
    allowed = {"evals/probe.py": _allow("checks disjointness", DIGESTS)}

    found = _violations_of_probe(
        tmp_path, "evals/probe.py", "from knotica.evals.canary.seal import digests_held\n", allowed
    )

    assert found == []


def test_a_docstring_that_mentions_the_canarys_file_names_nothing(tmp_path: Path) -> None:
    found = _violations_of_probe(
        tmp_path,
        "core/probe.py",
        '''
        """Reads ``canary.jsonl`` never; the ``.knotica/canary`` folder is not named."""


        def fine() -> None:
            """Neither does ``canary.review.md`` appear here as a path."""
        ''',
    )

    assert found == []


# --- What the scan does not see, held as a fact so its docstring cannot go stale ------------------

#: A probe that reaches the canary by one of the routes the docstring admits it cannot see, and
#: what the scan says of it: nothing. A scan changed to see one of them fails here, and the
#: docstring's sentence for it is then taken out.
STILL_UNSEEN = {
    "a path whose letters differ in case": 'ROOT = "t/.Knotica/Canary/Canary.jsonl"',
    "a path given as bytes": 'ROOT = b"t/.knotica/canary/canary.jsonl"',
    "a path taken from a docstring": '"""t/.knotica/canary/canary.jsonl"""\nROOT = __doc__\n',
    "a name reached through getattr": (
        "from knotica.evals.canary import seal\n\nREAD = getattr(seal, 'canary_in_force')\n"
    ),
}


@pytest.mark.parametrize("source", STILL_UNSEEN.values(), ids=STILL_UNSEEN.keys())
def test_the_routes_the_docstring_says_the_scan_cannot_see_are_not_seen(
    tmp_path: Path, source: str
) -> None:
    assert _violations_of_probe(tmp_path, "core/probe.py", source) == []


def test_a_name_defined_with_def_is_no_use_of_it_but_a_call_of_it_is(tmp_path: Path) -> None:
    """A definition reaches nothing: the reader's body does, through the paths it spells."""
    defined = "def read_staging(store, topic):\n    return None\n"
    called = "from elsewhere import read_staging\n\nread_staging(1, 2)\n"

    assert _violations_of_probe(tmp_path, "core/probe.py", defined) == []
    found = _violations_of_probe(tmp_path, "core/probe.py", called)
    assert [line for line in found if LOCAL_FILES.value in line]


# --- Who may import the acts, their values and their output -------------------------------------------

CANARY_PACKAGE = "knotica.evals.canary"
CANARY_OWN = "evals/canary/*"
#: The command, and the module it hands a look and a measurement to.
THE_COMMAND = ("cli/eval_canary.py", "cli/eval_canary_looks.py")
#: What a look is made of: the acts that answer the questions, the values they return and the
#: layouts that print them.
LOOK_MODULES = ("look", "measure", "scored", "look_output", "look_tables")
#: Module of the canary's package -> the modules (by path, relative to ``src/knotica``) that may
#: import it. The output is also the printer of the freeze's and the loop's own canary refusals.
IMPORTERS: Mapping[str, tuple[str, ...]] = {
    **{name: (CANARY_OWN, *THE_COMMAND) for name in LOOK_MODULES},
    "output": (CANARY_OWN, *THE_COMMAND, "cli/datasets.py", "cli/loop.py"),
}


def importers_violations(
    root: Path, importers: Mapping[str, tuple[str, ...]] = IMPORTERS
) -> list[str]:
    """``<module>:<line> imports <canary module>`` for each import of ``root`` that is not allowed."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        label = path.relative_to(root).as_posix()
        for imported, line in sorted(_canary_imports(_parse(path), label), key=lambda i: i[1]):
            permitted = importers.get(imported)
            if permitted is not None and not any(fnmatch.fnmatch(label, p) for p in permitted):
                found.append(f"{label}:{line} imports {CANARY_PACKAGE}.{imported}")
    return found


def _canary_imports(tree: ast.Module, label: str) -> Iterator[tuple[str, int]]:
    """Each module of the canary's package ``tree`` imports, with its line: by statement or by name."""
    for node in ast.walk(tree):
        match node:
            case ast.Import(names=aliases):
                spelled = [alias.name for alias in aliases]
            case ast.ImportFrom(names=aliases):
                module = _absolute(node, label)
                spelled = [module, *(f"{module}.{alias.name}" for alias in aliases)]
            case ast.Constant(value=str(text)):
                spelled = [text]  # an ``importlib.import_module("...")`` spells the name whole
            case _:
                continue
        named = {
            name.removeprefix(f"{CANARY_PACKAGE}.").split(".")[0]
            for name in spelled
            if name.startswith(f"{CANARY_PACKAGE}.")
        }
        yield from ((imported, node.lineno) for imported in sorted(named))


def _absolute(node: ast.ImportFrom, label: str) -> str:
    """The dotted module a ``from`` statement names, a relative one resolved against ``label``."""
    if not node.level:
        return node.module or ""
    package = ["knotica", *label.split("/")[:-1]]
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


@pytest.fixture(scope="module")
def scratch_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of ``src/knotica`` that a probe may be written into without touching the real one."""
    scratch = tmp_path_factory.mktemp("tree") / "knotica"
    shutil.copytree(SRC_ROOT, scratch, ignore=shutil.ignore_patterns("__pycache__", "*.html"))
    return scratch


@contextmanager
def _probed(tree: Path, label: str, source: str) -> Iterator[None]:
    """``source`` written at ``label`` of ``tree`` (over the module there, if any), put back after."""
    target = tree / label
    original = target.read_bytes() if target.exists() else None
    target.write_text(textwrap.dedent(source), encoding="utf-8")
    try:
        yield
    finally:
        if original is None:
            target.unlink()
        else:
            target.write_bytes(original)


def test_only_the_canarys_own_modules_and_its_command_import_the_acts_and_their_output() -> None:
    assert importers_violations(SRC_ROOT) == []


def test_every_module_an_importer_entry_names_exists() -> None:
    names = {path.stem for path in (SRC_ROOT / "evals" / "canary").glob("*.py")}
    commands = {pattern for allowed in IMPORTERS.values() for pattern in allowed}

    assert set(IMPORTERS) <= names
    assert [p for p in commands - {CANARY_OWN} if not (SRC_ROOT / p).is_file()] == []


#: A probe module's source, and the line of its import.
IMPORTS_THE_ACTS = {
    "an act by its module": ("from knotica.evals.canary.look import run_evaluation\n", 1),
    "an act from the package": ("from knotica.evals.canary import measure\n", 1),
    "the scoring by a plain import": ("import knotica.evals.canary.scored\n", 1),
    "the values of a look": ("from knotica.evals.canary.look_output import LookRecorded\n", 1),
    "the layouts of a look": ("from knotica.evals.canary import look_tables\n", 1),
    "the output": ("from knotica.evals.canary.output import render\n", 1),
    "an act by a relative import": ("from ..evals.canary.look import run_evaluation\n", 1),
    "an act imported inside a function": (
        "def late():\n    from knotica.evals.canary.measure import run_measurement\n",
        2,
    ),
    "an act named by its dotted path": (
        'import importlib\n\nLOADED = importlib.import_module("knotica.evals.canary.look")\n',
        3,
    ),
}


@pytest.mark.parametrize(("source", "line"), IMPORTS_THE_ACTS.values(), ids=IMPORTS_THE_ACTS.keys())
def test_a_module_outside_the_list_that_imports_an_act_or_the_output_fails_naming_it(
    scratch_tree: Path, source: str, line: int
) -> None:
    with _probed(scratch_tree, "core/probe.py", source):
        found = importers_violations(scratch_tree)

    assert [entry.split(" ")[0] for entry in found] == [f"core/probe.py:{line}"]


def test_a_command_that_may_print_through_the_output_still_fails_on_an_act(
    scratch_tree: Path,
) -> None:
    probe = "from knotica.evals.canary.output import render\nfrom knotica.evals.canary.look import run_evaluation\n"

    with _probed(scratch_tree, "cli/loop.py", probe):
        found = importers_violations(scratch_tree)

    assert found == ["cli/loop.py:2 imports knotica.evals.canary.look"]


def test_a_module_of_the_canarys_own_package_may_import_the_acts(scratch_tree: Path) -> None:
    probe = "from knotica.evals.canary.look import run_evaluation\nfrom .output import render\n"

    with _probed(scratch_tree, "evals/canary/probe.py", probe):
        assert importers_violations(scratch_tree) == []
