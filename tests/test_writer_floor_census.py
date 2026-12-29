"""No commit or ref move reaches a vault except behind the writer floor's admission.

A vault's floor is read at two entries: a ``VaultTransaction``'s and the outermost
``vault_mutation_span``'s. A write is only as guarded as the code that reaches one of them,
so this reads ``src/knotica`` with the AST and lists every call that commits or creates,
renames, deletes or moves a ref: a ``VaultVcs`` method, a git argv written outside
``core/vcs*.py``, and the vcs's private runner.

A site is admitted only when it stands lexically inside the ``with`` of a span or a
transaction in its own function (or inside the ``try`` of a manual ``__enter__`` whose
``finally`` makes the matching ``__exit__``), and the opener names the same root as the
receiver where both are written in that function. A transaction opened with ``clone=True``
admits nothing on the live vault. A closure starts outside the ``with`` it was defined under.
Any other site fails with its file and line, unless its function is in the one exemption
table below with its reason. A reference that is not a call (an alias, a ``getattr`` name)
is never admitted.

What it does not see: the root of a receiver that is not bound in the function (a runner's
own ``_vcs``, a parameter), which it takes to be the span's; a git argv built from names
alone; a subprocess helper outside the tree's own runners. Those reach a unit test that
makes the write below the floor and reads the refs afterwards.
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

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
        "point_branch_here",  # ``checkout -B`` moves the branch it checks out
        "move_branch",  # ``reset --keep`` moves the checked-out branch without a commit
    }
)

#: Every other public method: reads, and work that moves no branch ref (``checkout_branch``
#: moves ``HEAD`` between refs that exist; ``push`` moves the remote's; ``rollback_paths``
#: restores files; ``create_bundle`` writes one file in the git directory). A new public method
#: is in neither set until someone says which it is.
NOT_REF_MOVERS = frozenset(
    {
        "abort_merge",
        "activity_rows",
        "branch_exists",
        "branch_work",
        "changed_paths",
        "checkout_branch",
        "checkout_merge_side",
        "clear_stale_index_lock",
        "clone_to",
        "commit_present",
        "commit_rows",
        "commit_subject",
        "commit_timestamp",
        "commits_beyond",
        "create_bundle",
        "current_branch",
        "default_branch",
        "default_ref",
        "default_tip",
        "diff_between",
        "discard_merge",  # ``reset --hard`` to where ``HEAD`` stands
        "entry_names_under",
        "file_exists_at",
        "find_merge_commit_for_branch",
        "first_parent_line",
        "git_dir",
        "has_worktree_at",
        "head_sha",
        "heal_git_mutation_state",
        "history_rows",
        "incoming_entries",
        "is_ancestor",
        "is_dirty",
        "is_ignored",
        "is_link_at",
        "is_merge_in_progress",
        "last_writer",
        "line_commits",
        "list_branch_tips",
        "list_compile_merge_commits",
        "list_dirty_entries",
        "list_worktrees",
        "local_exclude_path",
        "merge_bases",
        "merged_branches",
        "merge_parents",
        "origin_address",
        "own_merges",
        "path_commit_shas",
        "paths_written_since",
        "predicted_merge_refusals",
        "push",
        "read_blobs_at",
        "read_file_at",
        "read_objects",
        "records_added",
        "ref_sha",
        "regular_files_at",
        "remove_worktree",
        "rollback_paths",
        "staged_entries",
        "take_our_side",
        "text_at",
        "timed_branch_tips",
        "tip_committer_iso",
        "topic_log",
        "tree_entries",
        "unmerged_paths",
        "unpushed_count",
        "upstream_sha",
        "verify_bundle",
    }
)

#: Calls that open the admission: a transaction, or a span (``LoopRunner._mutation_span``
#: returns one).
OPENERS = frozenset({"vault_mutation_span", "VaultTransaction", "_mutation_span"})

#: Git verbs that commit or move a ref, wherever they sit in an argv written outside the vcs.
RAW_GIT_VERBS = frozenset(
    {
        "commit",
        "branch",
        "update-ref",
        "worktree",
        "merge",
        "fetch",
        "reset",
        "tag",
        "push",
        "cherry-pick",
        "rebase",
        "revert",
        "stash",
        "pull",
    }
)

#: Callables that run git or a process: a verb passed to one of them as an argument is an argv.
RUNNERS = frozenset({"_run", "_git", "run", "call", "check_call", "check_output", "Popen"})

#: The vcs's own files -- the class and its mixins -- where a git argv and the private runner
#: are the implementation, not a bypass. What each public method there does to a ref is said
#: by the two sets above, so a caller of a mover is still held to the admission.
VCS_FILES = frozenset(f"core/{path.name}" for path in (SRC / "core").glob("vcs*.py"))

#: The vcs's underscore methods: its private runner and merge steps. Reaching one from outside
#: the vcs is a way round the public methods this census follows.
PRIVATE_VCS = frozenset(
    name
    for name in dir(VaultVcs)
    if name.startswith("_") and not name.startswith("__") and callable(getattr(VaultVcs, name))
)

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
        "the bootstrap commit of a vault with files already in it: its one caller, "
        "``scaffold_vault``, admits the build against the vault's floor before it runs"
    ),
    ("core/repair_plan.py", "<module>"): Exempt(
        "``ActionKind.MOVE_BRANCH``'s value: the label of a planned act, never a call; the call "
        "is made by the repair's executor, which is held like any other caller"
    ),
    ("core/prompt_diff.py", "_previous_ref_for_query"): Exempt(
        "a read: ``rev-parse`` of a commit's parent through the vcs's runner"
    ),
    ("core/candidate_gate.py", "merge_or_refuse"): Exempt(
        "the gate's merge, answering a guard refusal as a result; called inside the gate's span",
        callers_admit=True,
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
    ("core/loop.py", "_drop_candidate"): Exempt(
        "the arena's closure that drops a candidate, called inside the resolve's span",
        callers_admit=True,
    ),
    ("core/source_quarantine.py", "prune_quarantine_branches"): Exempt(
        "the gate's prune of old quarantine branches, called inside the refusal's span",
        callers_admit=True,
    ),
    ("core/trial_merge.py", "_merge_in"): Exempt(
        "the gate's merge tried in a throwaway clone, which is deleted: no vault is written"
    ),
    ("core/trial_merge.py", "wiki_digest"): Exempt(
        "a read: the exact ``ls-tree`` of one commit through the vcs's runner"
    ),
}


@dataclass(frozen=True)
class Site:
    path: str
    line: int
    function: str
    what: str
    admitted: bool

    def __str__(self) -> str:
        return f"{self.path}:{self.line} {self.what} in {self.function}()"


@dataclass(frozen=True)
class Held:
    """An opener around a node; ``root`` is its root as written, or ``None`` when it names none."""

    root: str | None


@dataclass
class _Frame:
    """What one function body has bound and opened so far."""

    name: str
    held: list[Held] = field(default_factory=list)
    spans: dict[str, Held] = field(default_factory=dict)
    entered: set[str] = field(default_factory=set)
    vcs_roots: dict[str, str] = field(default_factory=dict)


def _called_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def _unwrapped(expr: ast.expr) -> ast.expr:
    while (
        isinstance(expr, ast.Call)
        and _called_name(expr.func) in {"Path", "PurePath", "str"}
        and len(expr.args) == 1
    ):
        expr = expr.args[0]
    return expr


def _is_a_clone(call: ast.Call) -> bool:
    return any(
        keyword.arg == "clone"
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
        for keyword in call.keywords
    )


def _is_a_verb_string(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value in RAW_GIT_VERBS


def _is_an_argv(elements: list[ast.expr]) -> bool:
    """Whether a literal reads as a git command line: it opens with git, a flag or a verb."""
    first = elements[0] if elements else None
    return (
        isinstance(first, ast.Constant)
        and isinstance(first.value, str)
        and (first.value == "git" or first.value.startswith("-") or first.value in RAW_GIT_VERBS)
        and any(_is_a_verb_string(element) for element in elements)
    )


class _Walk(ast.NodeVisitor):
    def __init__(self, path: str, names: frozenset[str]) -> None:
        self._path, self._names = path, names
        self._frames = [_Frame("<module>")]
        self._called: set[int] = set()
        self.sites: list[Site] = []

    @property
    def _frame(self) -> _Frame:
        return self._frames[-1]

    def _in_a_function(self, node: ast.AST, name: str) -> None:
        self._frames.append(_Frame(name))
        self.generic_visit(node)
        self._frames.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._in_a_function(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._in_a_function(node, "<lambda>")

    def visit_With(self, node: ast.With) -> None:
        held, before = self._frame.held, len(self._frame.held)
        for item in node.items:
            self.visit(item)
            opener = self._opener(item.context_expr)
            if opener is not None:
                held.append(opener)
        for statement in node.body:
            self.visit(statement)
        del held[before:]

    visit_AsyncWith = visit_With  # type: ignore[assignment]

    def visit_Try(self, node: ast.Try) -> None:
        held, before = self._frame.held, len(self._frame.held)
        held.extend(self._frame.spans[name] for name in self._exited_after_entering(node))
        for statement in node.body:
            self.visit(statement)
        del held[before:]
        for part in [*node.handlers, *node.orelse, *node.finalbody]:
            self.visit(part)

    def visit_Assign(self, node: ast.Assign) -> None:
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if isinstance(node.value, ast.Call):
            opener = self._opener(node.value)
            if opener is not None:
                self._frame.spans.update({name: opener for name in names})
            elif _called_name(node.value.func) == "VaultVcs" and node.value.args:
                root = self._root_key(node.value.args[0])
                self._frame.vcs_roots.update({name: root for name in names})
        self.generic_visit(node)

    def visit_Expr(self, node: ast.Expr) -> None:
        if not isinstance(node.value, ast.Constant):  # a docstring names things it does not do
            self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        self._called.add(id(node.func))
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "__enter__"
            and isinstance(func.value, ast.Name)
        ):
            self._frame.entered.add(func.value.id)
        if _called_name(func) in RUNNERS and any(_is_a_verb_string(arg) for arg in node.args):
            self._raw_git(node.lineno)
        self.generic_visit(node)

    def visit_List(self, node: ast.List) -> None:
        if _is_an_argv(node.elts):
            self._raw_git(node.lineno)
        self.generic_visit(node)

    visit_Tuple = visit_List  # type: ignore[assignment]

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in self._names:
            called = id(node) in self._called
            self._record(node.lineno, f"{node.attr}(...)", called, receiver=node.value)
        elif node.attr in PRIVATE_VCS and self._path not in VCS_FILES:
            self._record(node.lineno, f"the vcs's {node.attr}", called=False)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in self._names and isinstance(node.ctx, ast.Load):
            self._record(node.lineno, f"{node.id}(...)", id(node) in self._called)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and node.value in self._names:
            self._record(node.lineno, f"the name {node.value!r} as a string", called=False)

    def _opener(self, expr: ast.expr) -> Held | None:
        if not isinstance(expr, ast.Call) or _is_a_clone(expr):
            return None
        name = _called_name(expr.func)
        if name == "vault_mutation_span" and expr.args:
            return Held(self._root_key(expr.args[0]))
        return Held(None) if name in OPENERS else None

    def _exited_after_entering(self, node: ast.Try) -> list[str]:
        exited = [
            statement.value.func.value.id
            for statement in node.finalbody
            if isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and statement.value.func.attr == "__exit__"
            and isinstance(statement.value.func.value, ast.Name)
        ]
        return [
            name for name in exited if name in self._frame.spans and name in self._frame.entered
        ]

    def _root_key(self, expr: ast.expr) -> str:
        expr = _unwrapped(expr)
        if (
            isinstance(expr, ast.Attribute)
            and expr.attr == "root"
            and isinstance(expr.value, ast.Name)
            and expr.value.id in self._frame.vcs_roots
        ):
            return self._frame.vcs_roots[expr.value.id]
        return ast.unparse(expr)

    def _receiver_root(self, receiver: ast.expr | None) -> str | None:
        if isinstance(receiver, ast.Call) and _called_name(receiver.func) == "VaultVcs":
            return self._root_key(receiver.args[0]) if receiver.args else None
        if isinstance(receiver, ast.Name):
            return self._frame.vcs_roots.get(receiver.id)
        return None

    def _held_for(self, receiver: ast.expr | None) -> bool:
        root = self._receiver_root(receiver)
        return any(h.root is None or root is None or h.root == root for h in self._frame.held)

    def _raw_git(self, line: int) -> None:
        if self._path not in VCS_FILES:
            self._record(line, "a git argv", called=True)

    def _record(self, line: int, what: str, called: bool, receiver: ast.expr | None = None) -> None:
        admitted = called and self._held_for(receiver)
        self.sites.append(Site(self._path, line, self._frame.name, what, admitted))


def census_source(path: str, source: str, names: frozenset[str] | None = None) -> list[Site]:
    """Every censused site in ``source``, said to be at ``path`` below ``src/knotica``."""
    walk = _Walk(path, _censused_names() if names is None else names)
    walk.visit(ast.parse(source))
    return walk.sites


def _sites(names: frozenset[str]) -> Iterator[Site]:
    for source in sorted(SRC.rglob("*.py")):
        yield from census_source(
            source.relative_to(SRC).as_posix(), source.read_text(encoding="utf-8"), names
        )


def _censused_names() -> frozenset[str]:
    helpers = {function for (_, function), exempt in EXEMPT.items() if exempt.callers_admit}
    return REF_MOVERS | helpers


def _unadmitted() -> list[Site]:
    return [site for site in _sites(_censused_names()) if not site.admitted]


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
    sites = _sites(frozenset({"vault_span_lock"}))
    callers = {site.path for site in sites if site.what.startswith("vault_span_lock")}

    assert callers == SPAN_LOCK_CALLERS


# The detector, seen to fail: each snippet is a bypass the census has to name.
_SCRATCH_BYPASSES = {
    "a live delete beside only a clone's transaction": """
def run(root, clone_dir, store):
    vcs = VaultVcs(root)
    with VaultTransaction(store, clone_dir, op, topic, "t", principal=p, clone=True):
        pass
    vcs.delete_branch(branch, force=True)
    vcs.fetch_ref_from(clone_dir, "HEAD", branch)
""",
    "a live delete inside a clone's transaction": """
def run(root, clone_dir, store):
    with VaultTransaction(store, clone_dir, op, topic, "t", principal=p, clone=True):
        VaultVcs(root).delete_branch(branch)
""",
    "a span opened in one branch only": """
def run(root, flag):
    if flag:
        with vault_mutation_span(root):
            pass
    VaultVcs(root).delete_branch(branch)
""",
    "a span opened after the call": """
def run(root):
    VaultVcs(root).delete_branch(branch)
    with vault_mutation_span(root):
        pass
""",
    "a span for another root": """
def run(root, other):
    with vault_mutation_span(other):
        VaultVcs(root).delete_branch(branch)
""",
    "a span for another root, through a bound name": """
def run(root, other):
    vcs = VaultVcs(root)
    with vault_mutation_span(other):
        vcs.delete_branch(branch)
""",
    "a call in a closure defined under the span": """
def run(root):
    with vault_mutation_span(root):
        def later():
            VaultVcs(root).delete_branch(branch)
    later()
""",
    "a manual enter that is never made": """
def run(root):
    span = vault_mutation_span(root)
    try:
        VaultVcs(root).delete_branch(branch)
    finally:
        span.__exit__(None, None, None)
""",
    "a git argv that starts with git": """
def run(root):
    subprocess.run(["git", "-C", str(root), "branch", "-D", branch])
""",
    "a git commit argv that starts with git": """
def run(root):
    subprocess.run(["git", "commit", "-m", "x"], cwd=root)
""",
    "a private runner with a worktree argv": """
def run(vcs, path):
    vcs._run(["worktree", "add", path])
""",
    "a private runner with a reset argv": """
def run(vcs):
    vcs._run(["reset", "--hard", "HEAD~1"])
""",
    "a varargs git call": """
def run(path):
    _git(path, "commit", "-m", "x")
""",
    "an alias of a ref mover": """
def run(root):
    delete = VaultVcs(root).delete_branch
    delete(branch)
""",
    "a getattr of a ref mover": """
def run(root):
    getattr(VaultVcs(root), "delete_branch")(branch)
""",
    "a use of the vcs's private runner": """
def run(vcs):
    vcs._run(["rev-parse", "HEAD"])
""",
    "a branch move beside no span": """
def run(root, principal):
    VaultVcs(root).move_branch("main", expected_head=a, to=b, principal=principal)
""",
    "a bundle verb through the private runner outside the vcs": """
def run(vcs, path):
    vcs._run(["bundle", "verify", path])
""",
}

_SCRATCH_ADMITTED = {
    "a delete inside a span for the same root": """
def run(root):
    with vault_mutation_span(root):
        VaultVcs(root).delete_branch(branch)
""",
    "a delete through a bound name and a wrapped root": """
def run(root):
    vcs = VaultVcs(Path(root))
    with vault_mutation_span(root):
        vcs.delete_branch(branch)
""",
    "a delete on a runner's own vcs in the runner's span": """
def run(runner):
    with runner._mutation_span():
        runner._vcs.delete_branch(branch)
""",
    "a delete inside a transaction": """
def run(store, root):
    with VaultTransaction(store, root, op, topic, "t", principal=p) as txn:
        VaultVcs(root).delete_branch(branch)
""",
    "a delete in a span nested in another with": """
def run(root, lock):
    with lock, vault_mutation_span(root):
        VaultVcs(root).delete_branch(branch)
""",
    "a manual enter and exit": """
def run(vcs):
    span = vault_mutation_span(vcs.root)
    span.__enter__()
    try:
        vcs.merge_branch(branch)
    finally:
        span.__exit__(None, None, None)
""",
    "a branch move inside a span for the same root": """
def run(root, principal):
    with vault_mutation_span(root):
        VaultVcs(root).move_branch("main", expected_head=a, to=b, principal=principal)
""",
    "a read": """
def run(root):
    return VaultVcs(root).branch_exists(branch)
""",
    "a docstring that names a mover": '''
def run():
    """Calls delete_branch later."""
''',
}


def _scratch(source: str) -> list[Site]:
    return [site for site in census_source("core/scratch.py", source) if not site.admitted]


@pytest.mark.parametrize("source", _SCRATCH_BYPASSES.values(), ids=_SCRATCH_BYPASSES.keys())
def test_the_census_names_each_known_shape_of_a_bypass(source: str) -> None:
    assert _scratch(source), "the census let this shape through"


@pytest.mark.parametrize("source", _SCRATCH_ADMITTED.values(), ids=_SCRATCH_ADMITTED.keys())
def test_the_census_admits_a_call_lexically_inside_its_span_or_transaction(source: str) -> None:
    assert _scratch(source) == []


def test_a_vcs_file_runs_git_through_its_own_runner_and_any_other_file_does_not() -> None:
    source = """
class Mixin:
    def move(self):
        self._run(["reset", "--keep", "HEAD~1"])
        self._run(["bundle", "verify", "x"])
"""

    assert census_source("core/vcs_refs.py", source) == []
    assert [site.what for site in census_source("core/other.py", source)] != []
