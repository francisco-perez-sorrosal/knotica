"""The code that judges is pinned beside the version of the rules.

A verdict names the version of the rules that judged it, and that number is raised by hand. This
tripwire stops the code from changing under it: a digest of every module that can move what the
floors answer for one change is recorded next to the version.

The digest reads code alone. A comment, a docstring or a change of layout leaves it as it is; a
rename or a moved line of code does not, and is answered by recording the digest again.

It cannot see what is no code of knotica: git, the interpreter's Unicode tables, ``pydantic``.
And it is written out alike by every Python from 3.12 on for the code pinned today; Python
3.12.0 alone writes a format spec nested in an f-string its own way, and no pinned module
holds one.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

import knotica
from knotica.core.floors.verdict import RULES_VERSION
from knotica.core.vcs import VaultVcs
from knotica.core.vcs_trees import VaultTreeReads

RECORDED_RULES_VERSION = 3
#: What moved since version 1, under which the first reading was taken: lint takes no word in code,
#: and none whose digits are no year, for a citation key, so a change that names ``pg8000`` passes.
#: The digest was recorded again under version 3, and no outcome moves, for the merge that brings the
#: wiki into a reopened source: a trailer may name one more operation, which no earlier commit holds.
#: Recorded again under version 3 for the record of a candidate's verdict. No outcome moves: its
#: operation is not the guillotine's, so it still names nobody who applied a trial, and its folder
#: lies below a dot name, where no floor and no lint reads.
#: Recorded again under version 3 for the record of a candidate's verdict, and for the floors'
#: switch. No outcome moves: their operations are not the guillotine's, so they still name nobody
#: who applied a trial, and both lie below a dot name, where no floor and no lint reads.
RECORDED_CODE_DIGEST = "3207f38011ced11eab820c659d844ceada23540c7b387e1000b793f831ed4f0a"

_SOURCE = Path(knotica.__file__).parent

#: The modules pinned whole, and what each decides.
_PINNED = {
    "core/floors/change.py": "what a page and a stored source are, and what may be read",
    "core/floors/folding.py": "when two texts read the same",
    "core/floors/judge.py": "which floors are asked, and what one that raises reads",
    "core/floors/passages.py": "what a page's claims, quotations and citations are",
    "core/floors/preservation.py": "the source preservation floor",
    "core/floors/quotations.py": "the quotations floor",
    "core/floors/read.py": "what a commit reads as, and which trials stand on it",
    "core/floors/replay.py": "which commits are judged, against what, and what an unread one reads",
    "core/floors/sizes.py": "what is measured",
    "core/floors/structure.py": "the structure floor",
    "core/floors/traceability.py": "the traceability floor",
    "core/floors/verdict.py": "how findings add up to outcomes, and the shrink threshold",
    "core/lint.py": "the findings the structure floor compares",
    "core/links.py": "what a wikilink is and where it leads",
    "core/operation_classes.py": "what a trailer block says, so who applied a trial",
    "core/page.py": "where frontmatter ends and what it says",
    "core/principal.py": "which declared principals are valid, a person among them",
    "core/schema.py": "the findings on a topic's schema",
    "core/vault_layout.py": "which folders are topics, sources, notes or machine records",
    "core/vcs_trees.py": "what git is asked of a tree, an object, the line and a path's writer",
    "guillotine/models.py": "the verdicts a trial's record may hold",
    "guillotine/paths.py": "where a trial's record stands",
    "store/tree.py": "what lint sees of a commit",
}

#: A module that is mostly the writing of a vault: only the named definitions are pinned, the
#: runner every read of a tree goes through and the error that names a damaged object.
#:
#: If a pinned module comes to call another method of the vault (a merge base, the default
#: branch's tip), add that method here by name: the list below follows what a module imports,
#: not what it calls on the vault it is handed.
_PINNED_DEFINITIONS = {
    "core/vcs.py": ("GitError", "VaultVcs._run_bytes", "_GIT_COMMAND_TIMEOUT_SECONDS"),
}

#: The modules of the floors, or imported by a pinned one, whose code can move no outcome,
#: but for the one way its reason names.
_LEFT_OUT = {
    "core/errors.py": "the words of an error: whatever is raised, the floor reads doubtful",
    "core/floors/__init__.py": "a docstring alone",
    "core/floors/audit.py": "draws which verdicts a person reads, and judges none",
    "core/floors/recorded.py": "keeps a verdict already reached, and judges none",
    "core/floors/switch.py": "whether a failed floor refuses, never whether one fails",
    "core/topics.py": "lint lists a vault's topics only when none is named; a floor names one",
    "okf/index.py": "lint's other profile, which no floor asks for",
    "okf/links.py": "lint's other profile, which no floor asks for",
    "okf/log_fmt.py": (
        "feeds findings on the vault's log alone, which no topic's count holds; only an error"
        " it came to raise could move an outcome, and then to doubtful"
    ),
    "store/__init__.py": "the store's interface and its error: the tree store inherits no rule",
}

_WHAT_TO_DO = """
The code that judges is not the code recorded under this version of the rules.
Decide which of the two holds, and record it in this file:

1. An outcome can move for some change: raise RULES_VERSION in core/floors/verdict.py, then
   record the new version and the new digest here.
2. No outcome moves: keep the version, record the new digest here, and write beside it why no
   outcome moves.

The version is now {version} and the digest {digest}.
"""


def test_the_code_that_judges_is_the_code_recorded_under_this_version() -> None:
    digest = _digest_of_the_rules()

    assert (RULES_VERSION, digest) == (RECORDED_RULES_VERSION, RECORDED_CODE_DIGEST), (
        _WHAT_TO_DO.format(version=RULES_VERSION, digest=digest)
    )


def test_every_module_of_the_floors_and_of_their_imports_is_pinned_or_left_out() -> None:
    of_the_floors = {f"core/floors/{path.name}" for path in _SOURCE.glob("core/floors/*.py")}
    imported = {module for path in _PINNED for module in _imported_by(path)}

    unpinned = (of_the_floors | imported) - set(_PINNED) - set(_PINNED_DEFINITIONS)

    assert unpinned == set(_LEFT_OUT), (
        "Pin each new module, or say here why its code can move no outcome."
    )


def test_a_pinned_read_of_the_vault_is_answered_by_the_pinned_module_alone() -> None:
    class Shadowing(VaultVcs):
        def read_objects(self) -> None:  # type: ignore[override]
            """Stands for a read another base of the vault came to define."""

    assert _reads_answered_elsewhere(VaultVcs) == set(), (
        "Another base of the vault answers for a read the pin holds: pin that definition too."
    )
    assert _reads_answered_elsewhere(Shadowing) == {"read_objects"}


def test_the_digest_reads_code_and_nothing_else() -> None:
    plain = "LIMIT = 300\ndef near(gap):\n    return gap <= LIMIT\n"
    retold = (
        '"""Module."""\n\n# Why.\nLIMIT = 300  # characters\n\n\n'
        'def near(gap):\n    """Function."""\n    return (\n        gap <= LIMIT\n    )\n'
    )
    changed = plain.replace("<=", "<")

    assert _code_of(ast.parse(retold)) == _code_of(ast.parse(plain))
    assert _code_of(ast.parse(changed)) != _code_of(ast.parse(plain))


def _reads_answered_elsewhere(vault: type) -> set[str]:
    """The reads of the pinned tree module that ``vault`` takes from another class."""
    pinned = {name: read for name, read in vars(VaultTreeReads).items() if callable(read)}
    return {name for name, read in pinned.items() if getattr(vault, name) is not read}


def _digest_of_the_rules() -> str:
    digest = hashlib.sha256()
    for path in sorted([*_PINNED, *_PINNED_DEFINITIONS]):
        module = _parsed(path)
        names = _PINNED_DEFINITIONS.get(path, ())
        pinned = [_definition(module, name) for name in names] if names else [module]
        digest.update(f"{path}\0{''.join(map(_code_of, pinned))}\0".encode())
    return digest.hexdigest()


def _parsed(path: str) -> ast.Module:
    return ast.parse((_SOURCE / path).read_text(encoding="utf-8"))


def _code_of(node: object) -> str:
    """The node written out alike by every Python. Absent fields and empty lists are left out,
    since a version may add one; so are bare strings, which do nothing."""
    if isinstance(node, ast.AST):
        fields = (
            f"{name}={_code_of(value)}"
            for name, value in ast.iter_fields(node)
            if value is not None and value != []
        )
        return f"{type(node).__name__}({','.join(fields)})"
    if isinstance(node, list):
        return f"[{','.join(_code_of(item) for item in node if not _is_bare_string(item))}]"
    return ascii(node)  # not ``repr``: what it escapes follows the interpreter's Unicode tables


def _is_bare_string(node: object) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _definition(module: ast.Module, dotted: str) -> ast.stmt:
    """The statement that defines ``dotted``, a name of the module or of a class in it."""
    body = module.body
    for name in dotted.split("."):
        found = next((node for node in body if _defines(node, name)), None)
        if found is None:
            raise LookupError(f"{dotted} is no longer defined: pin what now does its work")
        body = found.body if isinstance(found, ast.ClassDef) else []
    return found


def _defines(node: ast.stmt, name: str) -> bool:
    if isinstance(node, ast.Assign):
        return any(isinstance(to, ast.Name) and to.id == name for to in node.targets)
    return isinstance(node, ast.ClassDef | ast.FunctionDef) and node.name == name


def _imported_by(path: str) -> Iterator[str]:
    """The file of each knotica module ``path`` imports, wherever in it the import stands."""
    package = ".".join(("knotica", *Path(path).parent.parts))
    for node in ast.walk(_parsed(path)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            names = [f"{source}.{alias.name}" for alias in node.names]
        else:
            continue
        yield from (_file_of(name) for name in names if name.split(".")[0] == "knotica")


def _file_of(dotted: str) -> str:
    """The file of the module ``dotted`` names, or of the module that holds that name."""
    parts = dotted.split(".")[1:]
    while parts:
        stem = "/".join(parts)
        for file in (f"{stem}.py", f"{stem}/__init__.py"):
            if (_SOURCE / file).is_file():
                return file
        parts.pop()
    return "__init__.py"
