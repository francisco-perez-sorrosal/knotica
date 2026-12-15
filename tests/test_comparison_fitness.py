"""Fitness test: a scalar meets its baseline only through the one decision.

``core.comparison.decide`` is the one place a reading is judged better, worse or within
noise of its reference. The closed set of places that ask it (the members) lives in a
handful of modules. This scan keeps the set closed over ``src/knotica`` by reading the
syntax tree, so it fails the build, naming the file and line, when:

* a module outside :data:`MEMBER_MODULES` reaches ``decide``, ``comparison_for`` or
  ``verdict_against`` (the three ways to get a verdict), however it imported them; or
* anywhere, an operand that carries a scalar (or an answer quality, the alarm's main
  side compares) meets one that carries a baseline: ordered
  with ``<``, ``<=``, ``>`` or ``>=``, or compared with ``==`` or ``!=``; passed to one of
  the ``operator`` module's comparisons or ``sub``; selected between by ``max``, ``min`` or
  ``sorted``; or subtracted one from the other, with the difference (bare or inside a call
  such as ``abs``) compared with a number (``scalar - baseline > 0``). Each is a
  thirteenth member in all but name; or
* outside :data:`MEMBER_MODULES`, a stored baseline (``baseline_scalar``) is an operand of
  a value comparison (an ordering, ``==`` or ``!=``; ``is None`` is a presence check) or
  of arithmetic.

A name is matched by its words, not resolved: an operand "carries" a scalar or a baseline
when an identifier, attribute or string subscript in it says so. That is a lint for the
way this codebase names things, not a proof; the members' own tests pin the outcomes.

Stated limits, which no reliable scan of the syntax closes: two values named without the
words (``reading < reference``) are not seen, nor a baseline read under another name
first and compared later, nor the decision reached by a name built at run time
(``getattr(__import__(...), "decide")``), nor a difference of a scalar and a baseline
compared with anything but a number (``scalar - baseline > margin``).

Seven places compare or select without the decision on purpose, each named in
:data:`EXEMPT_SITES` with its reason; they are keyed by module and function so an
exemption never silences the rest of its module.
"""

from __future__ import annotations

import ast
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from knotica.core.comparison import Member

SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "knotica"

#: The modules that host a member or define the decision's entry points, relative to
#: ``src/knotica``. A new member in a new module is a change to the specification and
#: to this set together.
MEMBER_MODULES = frozenset(
    {
        "core/comparison.py",
        "core/band.py",
        "core/loop_state.py",
        "core/loop_observe.py",
        "core/status_noise.py",
        "core/source_gate.py",
        "core/candidate_gate.py",
        "core/compile_run.py",
        "core/arena.py",
        "core/branch_scoreboard.py",
        "core/canary_comparisons.py",
        "core/topic_trend.py",
    }
)

#: The ways to a verdict, each with the module that defines it.
ENTRY_POINTS = {
    "decide": "knotica.core.comparison",
    "comparison_for": "knotica.core.band",
    "verdict_against": "knotica.core.loop_state",
}

#: (module, function) -> why that function compares or selects without the decision.
EXEMPT_SITES: dict[tuple[str, str], str] = {
    (
        "core/gap_classifier.py",
        "regressed_ids_from_manifest",
    ): "one question's score against its earlier score, not the topic's scalar against its baseline; zero margin by the owner's decision, tracked as td-087",
    (
        "core/source_gate.py",
        "_top_regressed",
    ): "lists a refusal's regressed questions by each one's own delta; per-question like the classifier, tracked as td-087",
    (
        "core/gapfill/drain.py",
        "_select_gaps",
    ): "ranks gaps by each one's own quality delta, tracked as td-087",
    (
        "core/loop.py",
        "rebaseline",
    ): "`rebaseline best` picks the highest reading of the comparable history to freeze as the new baseline: a selection among readings, with no baseline to compare against yet",
    (
        "core/arena.py",
        "race_variants",
    ): "picks the best of the scored variants of one race: a selection among readings; whether that best clears the baseline is member arena_clearance, decided through the decision",
    (
        "core/loop_state.py",
        "_refuse_a_baseline_that_is_not_its_reading",
    ): "an identity check, not a better-or-worse decision: a baseline written with a reading must be that very reading, and the write is refused when it is not",
    (
        "mcp_server/tools_vault.py",
        "_loop_rebaseline_payload",
    ): "an identity check, not a better-or-worse decision: tells the caller whether a re-freeze moved the baseline, by comparing the new baseline with the previous one",
}

_ORDERINGS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_VALUE_COMPARISONS = (*_ORDERINGS, ast.Eq, ast.NotEq)
#: The ``operator`` module's functions that compare or subtract two values.
_OPERATOR_FUNCTIONS = frozenset({"lt", "le", "gt", "ge", "eq", "ne", "sub"})
_SELECTIONS = frozenset({"max", "min", "sorted"})
_STORED_BASELINE = "baseline_scalar"
#: What a reading is called: the scalar, or the answer quality the alarm's main side compares.
_SCALAR_WORDS = ("scalar", "quality")
_BASELINE_WORD = "baseline"
_ROOT_SCOPE = "<module>"


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    why: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.why}"


def _imported_module(node: ast.ImportFrom, path: str) -> str:
    """The absolute module a ``from`` import names, a relative one resolved against ``path``."""
    if node.level == 0:
        return node.module or ""
    package = ["knotica", *Path(path).parent.parts]
    anchor = package[: len(package) - (node.level - 1)]
    return ".".join([*anchor, *([node.module] if node.module else [])])


def _import_aliases(tree: ast.Module, path: str) -> tuple[dict[str, str], dict[str, str]]:
    """What each imported name stands for: bare entry points, and dotted module spellings."""
    entry_aliases: dict[str, str] = {}
    module_aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = _imported_module(node, path)
            for alias in node.names:
                if ENTRY_POINTS.get(alias.name) == module:
                    entry_aliases[alias.asname or alias.name] = alias.name
                module_aliases[alias.asname or alias.name] = f"{module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                module_aliases[alias.asname or alias.name] = alias.name
    return entry_aliases, module_aliases


def _entry_point_reached(
    node: ast.expr, entry_aliases: dict[str, str], module_aliases: dict[str, str]
) -> str | None:
    """The entry point a name or attribute reads, resolved through the imports."""
    if isinstance(node, ast.Name):
        return entry_aliases.get(node.id)
    if isinstance(node, ast.Attribute) and node.attr in ENTRY_POINTS:
        home = module_aliases.get(ast.unparse(node.value))
        return node.attr if home == ENTRY_POINTS[node.attr] else None
    return None


def _words(node: ast.expr) -> Iterator[str]:
    for part in ast.walk(node):
        if isinstance(part, ast.Name):
            yield part.id.lower()
        elif isinstance(part, ast.Attribute):
            yield part.attr.lower()
        elif isinstance(part, ast.Subscript) and isinstance(part.slice, ast.Constant):
            if isinstance(part.slice.value, str):
                yield part.slice.value.lower()


def _carries(node: ast.expr, *words: str) -> bool:
    return any(word in spelled for spelled in _words(node) for word in words)


def _scalar_against_baseline(left: ast.expr, right: ast.expr) -> bool:
    """One side a scalar, the other a baseline (a baseline's own scalar is a baseline)."""

    def scalar_only(side: ast.expr) -> bool:
        return _carries(side, *_SCALAR_WORDS) and not _carries(side, _BASELINE_WORD)

    return (scalar_only(left) and _carries(right, _BASELINE_WORD)) or (
        scalar_only(right) and _carries(left, _BASELINE_WORD)
    )


def _operator_function(func: ast.expr, module_aliases: dict[str, str]) -> str | None:
    """The ``operator`` comparison a call target names, resolved through the imports."""
    if isinstance(func, ast.Attribute) and func.attr in _OPERATOR_FUNCTIONS:
        return func.attr if module_aliases.get(ast.unparse(func.value)) == "operator" else None
    if isinstance(func, ast.Name) and module_aliases.get(func.id) == f"operator.{func.id}":
        return func.id if func.id in _OPERATOR_FUNCTIONS else None
    return None


def _selected_among(call: ast.Call) -> list[ast.expr]:
    """What ``max``/``min``/``sorted`` choose among: one literal collection's items, or the arguments."""
    only = call.args[0] if len(call.args) == 1 else None
    if isinstance(only, ast.Tuple | ast.List | ast.Set):
        return list(only.elts)
    return list(call.args)


def _any_scalar_against_baseline(values: list[ast.expr]) -> bool:
    return any(
        _scalar_against_baseline(left, right)
        for index, left in enumerate(values)
        for right in values[index + 1 :]
    )


def _is_a_number(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    )


def _a_difference_of_scalar_and_baseline(node: ast.expr) -> bool:
    """Whether ``node`` holds ``scalar - baseline`` (either way round), bare or inside a call."""
    return any(
        isinstance(part, ast.BinOp)
        and isinstance(part.op, ast.Sub)
        and _scalar_against_baseline(part.left, part.right)
        for part in ast.walk(node)
    )


def _difference_against_a_number(left: ast.expr, right: ast.expr) -> bool:
    return (_a_difference_of_scalar_and_baseline(left) and _is_a_number(right)) or (
        _a_difference_of_scalar_and_baseline(right) and _is_a_number(left)
    )


def _names_a_stored_baseline(operand: ast.expr) -> bool:
    """Whether ``operand`` itself reads ``baseline_scalar`` (a name, an attribute or a key)."""
    if isinstance(operand, ast.Attribute):
        return operand.attr == _STORED_BASELINE
    if isinstance(operand, ast.Name):
        return operand.id == _STORED_BASELINE
    if isinstance(operand, ast.Subscript) and isinstance(operand.slice, ast.Constant):
        return operand.slice.value == _STORED_BASELINE
    return False


class _Scan(ast.NodeVisitor):
    def __init__(self, path: str, tree: ast.Module) -> None:
        self._path = path
        self._entry_aliases, self._module_aliases = _import_aliases(tree, path)
        self._may_reach_decision = path in MEMBER_MODULES
        self._scope = [_ROOT_SCOPE]
        self.findings: list[Finding] = []

    def _report(self, node: ast.AST, why: str) -> None:
        if (self._path, self._scope[-1]) in EXEMPT_SITES:
            return
        self.findings.append(Finding(self._path, getattr(node, "lineno", 0), why))

    def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._scope.append(node.name)
        self.generic_visit(node)
        self._scope.pop()

    visit_FunctionDef = _enter
    visit_AsyncFunctionDef = _enter

    def visit_Name(self, node: ast.Name) -> None:
        self._check_entry_point(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self._check_entry_point(node)
        self.generic_visit(node)

    def _check_entry_point(self, node: ast.Name | ast.Attribute) -> None:
        if self._may_reach_decision or isinstance(getattr(node, "ctx", None), ast.Store):
            return
        reached = _entry_point_reached(node, self._entry_aliases, self._module_aliases)
        if reached is not None:
            self._report(node, f"`{reached}` is reached outside the modules of the members")

    def visit_Compare(self, node: ast.Compare) -> None:
        operands = [node.left, *node.comparators]
        for operator, left, right in zip(node.ops, operands, operands[1:], strict=False):
            if not isinstance(operator, _VALUE_COMPARISONS):
                continue
            if _scalar_against_baseline(left, right):
                self._report(node, f"a scalar is compared with a baseline: `{ast.unparse(node)}`")
            elif _difference_against_a_number(left, right):
                self._report(
                    node, f"a scalar's difference from a baseline is weighed: `{ast.unparse(node)}`"
                )
        if any(isinstance(operator, _VALUE_COMPARISONS) for operator in node.ops):
            self._check_stored_baseline(node, operands)
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        self._check_stored_baseline(node, [node.left, node.right])
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        among: list[ast.expr] = []
        named = _operator_function(node.func, self._module_aliases)
        if named is not None:
            among = list(node.args)
        elif isinstance(node.func, ast.Name) and node.func.id in _SELECTIONS:
            named, among = node.func.id, _selected_among(node)
        if named is not None and _any_scalar_against_baseline(among):
            self._report(node, f"`{named}` meets a scalar with a baseline: `{ast.unparse(node)}`")
        self.generic_visit(node)

    def _check_stored_baseline(self, node: ast.AST, operands: list[ast.expr]) -> None:
        if self._may_reach_decision or not any(map(_names_a_stored_baseline, operands)):
            return
        self._report(node, f"a stored baseline is an operand: `{ast.unparse(node)}`")


def scan_source(source: str, path: str) -> list[Finding]:
    """Every place ``source``, living at ``path`` under ``src/knotica``, breaks the closed set."""
    tree = ast.parse(source, filename=path)
    scan = _Scan(path, tree)
    scan.visit(tree)
    return scan.findings


def scan_tree(root: Path) -> list[Finding]:
    return [
        finding
        for file in sorted(root.rglob("*.py"))
        for finding in scan_source(
            file.read_text(encoding="utf-8"), file.relative_to(root).as_posix()
        )
    ]


# --- the live tree ------------------------------------------------------------------


def test_no_module_reaches_the_decision_or_orders_a_scalar_against_a_baseline_outside_the_members() -> (
    None
):
    findings = scan_tree(SRC_ROOT)

    assert not findings, "\n".join(str(finding) for finding in findings)


def test_every_member_is_spelled_in_a_member_module() -> None:
    spelled = {
        Member[node.attr]
        for path in MEMBER_MODULES - {"core/comparison.py"}
        for node in ast.walk(ast.parse((SRC_ROOT / path).read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "Member"
        and node.attr in Member.__members__
    }

    assert spelled == set(Member)


@pytest.mark.parametrize("path", sorted(MEMBER_MODULES))
def test_each_member_module_exists(path: str) -> None:
    assert (SRC_ROOT / path).is_file()


@pytest.mark.parametrize(("path", "function"), sorted(EXEMPT_SITES))
def test_each_exemption_names_a_function_that_exists_and_says_why(path: str, function: str) -> None:
    tree = ast.parse((SRC_ROOT / path).read_text(encoding="utf-8"))
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }

    assert function in defined, f"{path} has no function {function}"
    assert EXEMPT_SITES[(path, function)].strip()


# --- the scanner, seen failing on probes ----------------------------------------------

_STRANGER = "core/gap_filler.py"

_REACHES = {
    "bare import": (
        "from knotica.core.comparison import decide\n\n\ndef judge(c):\n    return decide(c)\n",
        5,
        "decide",
    ),
    "aliased import": (
        "from knotica.core.band import comparison_for as cf\n\n\ndef judge():\n    return cf()\n",
        5,
        "comparison_for",
    ),
    "module attribute": (
        "from knotica.core import comparison\n\n\ndef judge(c):\n    return comparison.decide(c)\n",
        5,
        "decide",
    ),
    "dotted import": (
        "import knotica.core.loop_state\n\n\ndef judge():\n    return knotica.core.loop_state.verdict_against()\n",
        5,
        "verdict_against",
    ),
    "relative import": (
        "from .comparison import decide\n\n\ndef judge(c):\n    return decide(c)\n",
        5,
        "decide",
    ),
    "relative import of the module": (
        "from . import comparison\n\n\ndef judge(c):\n    return comparison.decide(c)\n",
        5,
        "decide",
    ),
    "relative import climbing a package": (
        "from ..core.band import comparison_for\n\n\ndef judge():\n    return comparison_for()\n",
        5,
        "comparison_for",
    ),
    "handed on, not called": (
        "from knotica.core.comparison import decide\n\nVERDICTS = list(map(decide, []))\n",
        3,
        "decide",
    ),
}


@pytest.mark.parametrize(
    ("source", "line", "entry_point"), list(_REACHES.values()), ids=list(_REACHES)
)
def test_a_module_outside_the_members_that_reaches_the_decision_is_reported_at_its_line(
    source: str, line: int, entry_point: str
) -> None:
    findings = scan_source(source, _STRANGER)

    assert [(f.path, f.line) for f in findings] == [(_STRANGER, line)]
    assert entry_point in findings[0].why


def test_a_member_module_may_reach_the_decision() -> None:
    source = "from knotica.core.comparison import decide\n\n\ndef judge(c):\n    return decide(c)\n"

    assert scan_source(source, "core/arena.py") == []


def test_the_access_decision_that_shares_the_name_is_not_the_comparison() -> None:
    source = "from knotica.core.access import decide\n\n\ndef gate(request):\n    return decide(request)\n"

    assert scan_source(source, "cli/loop.py") == []


@pytest.mark.parametrize(
    "comparison",
    [
        "scalar < baseline",
        "scalar <= self.baseline.scalar",
        "state.baseline_scalar > last_scalar",
        "row['scalar'] >= baseline",
        "0.1 < scalar < baseline",
    ],
)
def test_ordering_a_scalar_against_a_baseline_is_reported_with_its_line_in_any_module(
    comparison: str,
) -> None:
    source = f"def judge(scalar, baseline, last_scalar, state, row):\n    return {comparison}\n"

    findings = scan_source(source, "core/arena.py")

    assert [(f.path, f.line) for f in findings] == [("core/arena.py", 2)]


@pytest.mark.parametrize(
    "comparison",
    [
        "baseline_runs == 1",
        "scalar < limit",
        "baseline_runs < 5",
        "scalar.value > 0.5",
        "count < len(rows)",
        "quality < limit",
    ],
)
def test_comparisons_that_are_not_a_scalar_against_a_baseline_are_left_alone(
    comparison: str,
) -> None:
    source = (
        "def judge(scalar, baseline, baseline_runs, limit, count, rows, quality):\n"
        f"    return {comparison}\n"
    )

    assert scan_source(source, "core/arena.py") == []


def test_an_exemption_silences_its_own_function_and_nothing_else_in_its_module() -> None:
    exempt_function = "def rebaseline(scalar, baseline):\n    return scalar < baseline\n"
    sibling_function = "def other(scalar, baseline):\n    return scalar < baseline\n"

    assert scan_source(exempt_function, "core/loop.py") == []
    assert [f.line for f in scan_source(sibling_function, "core/loop.py")] == [2]


def test_a_probe_written_into_a_scratch_copy_of_the_tree_is_reported_where_it_was_written(
    tmp_path: Path,
) -> None:
    scratch = tmp_path / "knotica"
    shutil.copytree(
        SRC_ROOT, scratch, ignore=shutil.ignore_patterns("__pycache__", "dashboard", "*.html")
    )
    probed = scratch / "core" / "status.py"
    original_lines = len(probed.read_text(encoding="utf-8").splitlines())
    probed.write_text(
        probed.read_text(encoding="utf-8")
        + "\n\ndef _probe(scalar, baseline):\n    return scalar < baseline\n",
        encoding="utf-8",
    )

    findings = scan_tree(scratch)

    assert [(f.path, f.line) for f in findings] == [("core/status.py", original_lines + 4)]


_EVASIONS = {
    "operator module, attribute": (
        "import operator\n\n\ndef judge(scalar, baseline):\n    return operator.lt(scalar, baseline)\n",
        5,
    ),
    "operator module, imported name": (
        "from operator import gt\n\n\ndef judge(scalar, baseline):\n    return gt(scalar, baseline)\n",
        5,
    ),
    "max then identity": (
        "def judge(last_scalar, baseline_scalar):\n"
        "    return max(last_scalar, baseline_scalar) is last_scalar\n",
        2,
    ),
    "sorted over a literal pair": (
        "def judge(scalar, baseline):\n    return sorted([scalar, baseline])[0]\n",
        2,
    ),
    "stored baseline in arithmetic": (
        "def judge(state, margin):\n    return state.baseline_scalar + margin\n",
        2,
    ),
    "stored baseline compared for equality": (
        "def judge(state, reading):\n    return reading == state.baseline_scalar\n",
        2,
    ),
    "a scalar equal to a baseline": (
        "def judge(measured, baseline):\n    return (baseline, 1) != (measured.scalar, 1)\n",
        2,
    ),
    "a difference compared with a number": (
        "def judge(previous_scalar, baseline):\n"
        "    return abs(float(previous_scalar) - float(baseline)) > 1e-12\n",
        2,
    ),
    "a canary scalar against the canary's baseline": (
        "def judge(canary, canary_baseline):\n    return canary.scalar < canary_baseline.scalar\n",
        2,
    ),
    "an answer quality ordered against a baseline": (
        "def judge(answer_quality, baseline):\n    return answer_quality < baseline\n",
        2,
    ),
    "an answer quality against a baseline's answer quality": (
        "def judge(main, baseline_quality):\n    return main.answer_quality >= baseline_quality\n",
        2,
    ),
    "an answer quality's difference from a baseline compared with a number": (
        "def judge(answer_quality, baseline):\n    return abs(answer_quality - baseline) > 1e-9\n",
        2,
    ),
    "the larger of an answer quality and a baseline": (
        "def judge(answer_quality, baseline):\n    return max(answer_quality, baseline)\n",
        2,
    ),
}


@pytest.mark.parametrize(("source", "line"), list(_EVASIONS.values()), ids=list(_EVASIONS))
def test_a_scalar_meeting_a_baseline_by_another_spelling_is_reported_at_its_line(
    source: str, line: int
) -> None:
    findings = scan_source(source, _STRANGER)

    assert [(f.path, f.line) for f in findings] == [(_STRANGER, line)]


def test_a_stored_baseline_checked_for_presence_or_used_in_a_member_is_left_alone() -> None:
    presence = "def judge(state):\n    return state.baseline_scalar is None\n"
    arithmetic = "def judge(state, margin):\n    return state.baseline_scalar + margin\n"

    assert scan_source(presence, _STRANGER) == []
    assert scan_source(arithmetic, "core/band.py") == []


# --- the canary's two modules of this part: a report and the adoption --------------------
#
# Neither is a member: the report prints what the alarm decided and the adoption stores what it
# pooled, so a comparison of a canary scalar with a canary baseline in either is a thirteenth
# member in all but name. The probes are the spellings the canary's own words take.

_CANARY_MODULES = ("core/status_canary.py", "core/operations/adopt_canary_band.py")

_CANARY_COMPARISONS = {
    "a canary scalar ordered against the canary's baseline": (
        "def judge(canary, canary_baseline):\n    return canary.scalar < canary_baseline.scalar\n"
    ),
    "a pooled scalar against the stored canary baseline": (
        "def judge(pooled_scalar, state):\n    return pooled_scalar >= state.baseline.scalar\n"
    ),
    "the larger of a canary scalar and its baseline": (
        "def judge(reading, canary_baseline):\n"
        "    return max(reading.scalar, canary_baseline.scalar)\n"
    ),
    "a canary scalar's difference from its baseline compared with a number": (
        "def judge(canary_scalar, canary_baseline):\n"
        "    return abs(canary_scalar - canary_baseline) > 1e-9\n"
    ),
    "a canary answer quality against a baseline's": (
        "def judge(canary, baseline_quality):\n    return canary.answer_quality < baseline_quality\n"
    ),
}


@pytest.mark.parametrize("module", _CANARY_MODULES)
@pytest.mark.parametrize(
    "source", list(_CANARY_COMPARISONS.values()), ids=list(_CANARY_COMPARISONS)
)
def test_a_canary_scalar_met_with_a_canary_baseline_in_the_report_or_the_adoption_is_reported(
    module: str, source: str
) -> None:
    findings = scan_source(source, module)

    assert [(f.path, f.line) for f in findings] == [
        (module, source.count("\n", 0, source.rindex("return")) + 1)
    ]


@pytest.mark.parametrize("module", _CANARY_MODULES)
def test_the_decision_reached_in_the_report_or_the_adoption_is_reported(module: str) -> None:
    source = "from knotica.core.comparison import decide\n\n\ndef judge(c):\n    return decide(c)\n"

    assert [(f.path, f.line) for f in scan_source(source, module)] == [(module, 5)]


@pytest.mark.parametrize("module", _CANARY_MODULES)
def test_a_module_of_the_part_holds_no_finding_and_is_no_member_or_exemption(module: str) -> None:
    source = (SRC_ROOT / module).read_text(encoding="utf-8")

    assert module not in MEMBER_MODULES
    assert [site for site in EXEMPT_SITES if site[0] == module] == []
    assert scan_source(source, module) == []


@pytest.mark.parametrize("module", _CANARY_MODULES)
def test_a_probe_planted_in_a_scratch_copy_of_the_module_is_reported_where_it_was_written(
    tmp_path: Path, module: str
) -> None:
    scratch = tmp_path / "knotica"
    planted = scratch / module
    planted.parent.mkdir(parents=True)
    real = (SRC_ROOT / module).read_text(encoding="utf-8")
    planted.write_text(
        real
        + "\n\ndef _probe(canary, canary_baseline):\n    return canary.scalar < canary_baseline.scalar\n",
        encoding="utf-8",
    )

    findings = scan_tree(scratch)

    assert [(f.path, f.line) for f in findings] == [(module, len(real.splitlines()) + 4)]
