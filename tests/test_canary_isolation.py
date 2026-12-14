"""Only the canary's own acts reach the canary: a source scan of ``src/knotica`` by syntax tree.

Each module is read for five ways to reach a topic's canary (:class:`Reach`): parse its
questions, hash its bytes, read its two local files, read the manifest's digests, and name
its paths. :data:`ALLOWED` says, once and as data, what each module may reach and why; a
module that is not on it may reach nothing. Three rules hold over the tree:

* a module reaches nothing the entry for it does not list (a module allowed to name the paths
  for the merge guard still fails if it imports the loader);
* a module outside the list that names the canary's folder or one of its files in a string
  literal, or uses the constants and path functions that name them, fails;
* a report (:data:`REPORTS`) that imports the loader fails even when it is listed for something
  else.

A new module, or a part's new reach, is one line in :data:`ALLOWED`.

What this scan cannot see, and what holds it instead:

* it holds modules, not acts: a module allowed to read a canary file for one act could read it
  for another, which the acts' own tests hold;
* a dynamic import (``importlib``, ``__import__``);
* a path built from parts (a name that is never spelled whole, and a folder joined segment by
  segment);
* a walk of a folder that is not named (a directory listing that happens upon the canary's
  folder);
* a read through a helper that takes a path or a role (the named-path readers of
  ``core/named_paths.py`` and the dataset roles; two exist today), which the tests of those
  helpers close;
* a second process, and a tool outside knotica (``git``, a shell, an editor);
* an import of a module that itself reaches the canary: each module is read for what it names
  and imports, not for what its imports reach.

A reach is found by name, as the raw-write scan beside it finds one, so an alias of a name is
still found and a function of another module that carries the same name is found too.
"""

import ast
import fnmatch
import textwrap
from collections.abc import Mapping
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


PARSE, HASH, LOCAL_FILES, DIGESTS, PATHS = Reach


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
    "evals/canary/seal.py": _allow("spells the paths, judges the seal", PATHS, HASH, DIGESTS),
    "evals/canary/load.py": _allow("the one parser of the set", PARSE, HASH, DIGESTS),
    "evals/canary/staging.py": _allow("writes and reads the local files", PATHS, LOCAL_FILES),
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
    "evals/canary/signing.py": _allow("what a person signs: the would-be set", DIGESTS),
    "evals/canary/walk.py": _allow("the generation walk over a plan"),
    "evals/canary/freeze.py": _allow(
        "reads the local files, checks the others", PATHS, LOCAL_FILES, HASH, DIGESTS
    ),
    # A look at the canary: its plan and its records.
    "evals/canary/look_plan.py": _allow(
        "plans a look against the set in force", PARSE, HASH, DIGESTS
    ),
    "core/records/canary.py": _allow("says where a look's record is kept", PATHS),
    # The band, the alarm's reports: they read the state and the seal's check, never a question.
    "core/status_canary.py": _allow(
        "builds the one report: the state, the seal's check, the sets held", PATHS, HASH, DIGESTS
    ),
    "core/operations/adopt_canary_band.py": _allow(
        "puts the band into use on the set in force", PATHS, HASH, DIGESTS
    ),
    # The canary's command line, and the units that keep its questions out of the other sets.
    "cli/eval_canary.py": _allow("the evaluation and its repeat", PARSE, HASH, DIGESTS),
    "cli/datasets.py": _allow("generation and the freeze", LOCAL_FILES, HASH, DIGESTS),
    "core/vault_layout.py": _allow("names the folder for the merge guard", PATHS),
    "core/named_paths.py": _allow("reads a path something names", PATHS),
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
    if name in CANARY_NAMES:
        reaches.add(PATHS)
    reaches |= {reach for reach, names in READER_NAMES.items() if name in names}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if node not in docstrings and CANARY_PATH_TEXT.search(node.value):
            reaches.add(PATHS)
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
    ["core/status.py", "core/status_noise.py", "mcp_server/tools_probe.py", "cli/status.py"]
    + ["dashboard/__init__.py"],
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
