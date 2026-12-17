"""No commit or ref move reaches a vault except behind the writer floor's admission.

A vault's floor is read at two entries: a ``VaultTransaction``'s and the outermost
``vault_mutation_span``'s. A write is only as guarded as the code that reaches one of them,
so this reads ``src/knotica`` with the AST and lists every call that commits or creates,
renames, deletes or moves a ref (a ``VaultVcs`` method, or a raw ``git commit`` argv). Each
call's enclosing function, or one around it, must open a span or a transaction, or the
function must be in the one exemption table below with its reason. A call in neither fails
with its file and line, so the next bypass cannot arrive silently.

The reading is by function, not by order: it does not prove the span is entered before the
call, only that the function that makes the call also opens one. The unit tests that make a
write below the floor and read the refs afterwards pin the order.
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from knotica.core.vcs import VaultVcs

SRC = Path(__file__).resolve().parent.parent / "src" / "knotica"

#: ``VaultVcs`` methods that commit, or create, rename, delete or move a branch ref.
REF_MOVERS = frozenset(
    {
        "commit_paths",
        "merge_branch",
        "continue_merge",
        "create_branch",
        "add_worktree",  # ``git worktree add -b`` creates the branch
        "publish_branch",  # a rename
        "delete_branch",
        "fetch_ref_from",
    }
)

#: Every other public method: reads, and work that moves no branch ref (``checkout_branch``
#: moves ``HEAD`` between refs that exist; ``push`` moves the remote's; ``rollback_paths``
#: restores files). A new public method is in neither set until someone says which it is.
NOT_REF_MOVERS = frozenset(
    {
        "abort_merge",
        "activity_rows",
        "branch_exists",
        "changed_paths",
        "checkout_branch",
        "checkout_merge_side",
        "clone_to",
        "commit_present",
        "commit_rows",
        "commit_subject",
        "commit_timestamp",
        "current_branch",
        "default_branch",
        "diff_between",
        "entry_names_under",
        "file_exists_at",
        "find_merge_commit_for_branch",
        "first_parent_line",
        "head_sha",
        "heal_git_mutation_state",
        "history_rows",
        "incoming_entries",
        "is_ancestor",
        "is_dirty",
        "is_ignored",
        "is_merge_in_progress",
        "list_branch_tips",
        "list_compile_merge_commits",
        "list_dirty_entries",
        "list_worktrees",
        "local_exclude_path",
        "merge_bases",
        "merge_parents",
        "path_commit_shas",
        "push",
        "read_blobs_at",
        "read_file_at",
        "records_added",
        "ref_sha",
        "remove_worktree",
        "rollback_paths",
        "staged_entries",
        "tip_committer_iso",
        "unmerged_paths",
        "unpushed_count",
    }
)

#: Calls that open the admission: a transaction, or a span (``LoopRunner._mutation_span``
#: returns one).
OPENERS = frozenset({"vault_mutation_span", "VaultTransaction", "_mutation_span"})

#: Raw git argv that commits or moves a ref, written as a list outside ``core/vcs.py``.
RAW_GIT_VERBS = frozenset({"commit", "branch", "update-ref"})

#: The files that take ``vault_span_lock`` directly: the span itself, and two gap-fill
#: callers whose every write inside is a ``VaultTransaction`` (a direct commit there would
#: be a site below, and fail it).
SPAN_LOCK_CALLERS = frozenset(
    {"core/transaction.py", "core/gapfill/gap_review.py", "core/gapfill/drain.py"}
)


@dataclass(frozen=True)
class Exempt:
    """A function that makes a ref move without opening an admission, and why that is safe.

    ``callers_admit`` says the function is a helper whose callers hold the span; its own
    name then joins the censused calls, so each caller is held to the same rule.
    """

    reason: str
    callers_admit: bool = False


EXEMPT: dict[tuple[str, str], Exempt] = {
    ("core/transaction.py", "_commit"): Exempt(
        "the transaction's own commit, made after its entry admitted the build"
    ),
    ("core/vault_scaffold.py", "_git_bootstrap"): Exempt(
        "the bootstrap commit of a vault with files already in it: a known gap, "
        "not yet admitted against the vault's floor"
    ),
    ("core/candidate_gate.py", "_merge_or_leave_clean"): Exempt(
        "the gate's merge of a kept candidate, called inside the gate's span", callers_admit=True
    ),
    ("core/compile_promote.py", "_merge_compile_branch"): Exempt(
        "the merge of a promoted compile branch, called inside the promote's span",
        callers_admit=True,
    ),
    ("core/loop_promote.py", "_merge_loop_branch"): Exempt(
        "the merge of a promoted loop branch, called inside the promote's span",
        callers_admit=True,
    ),
    ("core/loop.py", "_safe_delete_branch"): Exempt(
        "the runner's branch delete, called inside a pass's span", callers_admit=True
    ),
    ("core/loop.py", "_prune_result_branches"): Exempt(
        "the runner's prune of merged result pointers, called inside a pass's span",
        callers_admit=True,
    ),
    ("core/source_gate.py", "_prune_quarantine_branches"): Exempt(
        "the gate's prune of old quarantine branches, called inside the refusal's span",
        callers_admit=True,
    ),
}


@dataclass(frozen=True)
class Site:
    path: str
    line: int
    function: str
    what: str
    inside_an_admission: bool

    def __str__(self) -> str:
        return f"{self.path}:{self.line} {self.what} in {self.function}()"


def _called_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def _opens_an_admission(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call) and _called_name(node.func) in OPENERS
        for node in ast.walk(function)
    )


class _Walk(ast.NodeVisitor):
    def __init__(self, path: str, names: frozenset[str], *, raw_git: bool) -> None:
        self._path, self._names, self._raw_git = path, names, raw_git
        self._functions: list[tuple[str, bool]] = []
        self.sites: list[Site] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._functions.append((node.name, _opens_an_admission(node)))
        self.generic_visit(node)
        self._functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_Call(self, node: ast.Call) -> None:
        name = _called_name(node.func)
        if name in self._names:
            self._record(node.lineno, f"{name}(...)")
        self.generic_visit(node)

    def visit_List(self, node: ast.List) -> None:
        first = node.elts[0] if node.elts else None
        if (
            self._raw_git
            and isinstance(first, ast.Constant)
            and first.value in RAW_GIT_VERBS
            and self._path != "core/vcs.py"
        ):
            self._record(node.lineno, f"git {first.value} argv")
        self.generic_visit(node)

    def _record(self, line: int, what: str) -> None:
        function = self._functions[-1][0] if self._functions else "<module>"
        held = any(opens for _, opens in self._functions)
        self.sites.append(Site(self._path, line, function, what, held))


def _sites(names: frozenset[str], *, raw_git: bool = False) -> Iterator[Site]:
    for source in sorted(SRC.rglob("*.py")):
        walk = _Walk(source.relative_to(SRC).as_posix(), names, raw_git=raw_git)
        walk.visit(ast.parse(source.read_text(encoding="utf-8")))
        yield from walk.sites


def _censused_names() -> frozenset[str]:
    helpers = {function for (_, function), exempt in EXEMPT.items() if exempt.callers_admit}
    return REF_MOVERS | helpers


def _unadmitted() -> list[Site]:
    return [
        site for site in _sites(_censused_names(), raw_git=True) if not site.inside_an_admission
    ]


def test_every_public_vcs_method_is_classified_as_moving_a_ref_or_not() -> None:
    public = {
        name
        for name in dir(VaultVcs)
        if not name.startswith("_") and callable(getattr(VaultVcs, name))
    }

    assert not REF_MOVERS & NOT_REF_MOVERS
    assert public == REF_MOVERS | NOT_REF_MOVERS, (
        f"unclassified: {sorted(public - REF_MOVERS - NOT_REF_MOVERS)}; "
        f"gone: {sorted((REF_MOVERS | NOT_REF_MOVERS) - public)}"
    )


def test_every_commit_and_ref_move_is_made_behind_a_span_a_transaction_or_a_listed_reason() -> None:
    bypasses = [site for site in _unadmitted() if (site.path, site.function) not in EXEMPT]

    assert not bypasses, "a write reaches the vault outside the floor's admission:\n" + "\n".join(
        f"  {site}" for site in bypasses
    )


def test_every_exemption_still_stands_for_a_call_that_needs_it() -> None:
    needed = {(site.path, site.function) for site in _unadmitted()}

    assert sorted(set(EXEMPT) - needed) == [], "an exemption no call needs is a hole kept open"


def test_the_span_lock_is_taken_directly_only_by_the_span_and_the_two_gapfill_writers() -> None:
    callers = {site.path for site in _sites(frozenset({"vault_span_lock"}))}

    assert callers == SPAN_LOCK_CALLERS
