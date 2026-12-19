"""Contract tests for ``knotica.core.vcs_refs``: a bundle, its check and the guarded branch move.

The contract under test:

1. **A bundle keeps a run of commits.** ``create_bundle`` writes the commits between a base
   and a branch into a folder of the vault's own git directory, never its work tree;
   ``verify_bundle`` asks git whether the file is whole, and fetching the bundle's ref
   restores the old head.
2. **A branch moves only for a person, under the lock.** ``move_branch`` refuses a
   principal that is not of kind ``human``, a call made with no mutation span active, a
   head that is not the one expected, a ref that is not a local branch of the work tree,
   and a tree with uncommitted tracked changes -- each before anything moves.
3. **A move leaves the tree equal to its target.** Tracked files and the index equal the
   target's tree, no commit is made, an untracked file is kept and no remote is touched.

Every test runs against a real git repository (the ``template_vault`` fixture).
"""

import inspect
from pathlib import Path

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import GitError
from support.bound import VaultVcs
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

PERSON = TEST_PRINCIPAL
NOT_PEOPLE = (
    Principal("agent", "an-agent", "mcp"),
    Principal("gate", "a-gate", "cli"),
    Principal("policy", "loop", "loop"),
)


class Run:
    """A vault with a base commit and two commits after it, on the default branch."""

    def __init__(self, vault: Path) -> None:
        self.vault = vault
        self.vcs = VaultVcs(vault)
        self.branch = self.vcs.default_branch()
        self.base = self.vcs.head_sha()
        self.first = self._commit("first.md", "one\n")
        self.head = self._commit("second.md", "two\n")

    def _commit(self, name: str, text: str) -> str:
        (self.vault / name).write_text(text, encoding="utf-8")
        self.vcs.commit_paths([name], f"knotica(write_page): {name}")
        return self.vcs.head_sha()

    def move(self, *, principal: Principal = PERSON, **overrides: str) -> None:
        arguments = {"branch": self.branch, "expected_head": self.head, "to": self.base}
        arguments.update(overrides)
        with vault_mutation_span(self.vault):
            self.vcs.move_branch(principal=principal, **arguments)


@pytest.fixture
def run(template_vault: Path) -> Run:
    return Run(template_vault)


def bundle_path(run: Run, name: str = "undo.bundle") -> Path:
    return run.vcs.git_dir() / "knotica" / name


def refusal_code(call: object) -> ErrorCode:
    assert callable(call)
    with pytest.raises(KnoticaError) as refused:
        call()
    return refused.value.code


def assert_nothing_moved(run: Run, before: str) -> None:
    assert git_head_sha(run.vault) == before
    assert git_status_porcelain(run.vault) == ""
    assert (run.vault / "second.md").is_file()


# ---------------------------------------------------------------------------
# git_dir
# ---------------------------------------------------------------------------


def test_git_dir_is_the_absolute_git_directory_of_the_vault(run: Run) -> None:
    assert run.vcs.git_dir() == (run.vault / ".git").resolve()


# ---------------------------------------------------------------------------
# create_bundle and verify_bundle
# ---------------------------------------------------------------------------


def test_a_bundle_verifies_and_fetching_its_ref_restores_the_old_head(run: Run) -> None:
    bundle = bundle_path(run)

    run.vcs.create_bundle(bundle, run.branch, run.base)
    run.vcs.verify_bundle(bundle)
    run.move()
    run_git(run.vault, "fetch", "-q", str(bundle), f"refs/heads/{run.branch}:refs/heads/recovered")

    assert run.vcs.ref_sha("recovered") == run.head
    assert run.vcs.ref_sha(run.branch) == run.base


def test_a_bundle_holds_the_run_and_nothing_below_its_base(run: Run) -> None:
    bundle = bundle_path(run)

    run.vcs.create_bundle(bundle, run.branch, run.base)

    heads = run_git(run.vault, "bundle", "list-heads", str(bundle))
    assert heads.split() == [run.head, f"refs/heads/{run.branch}"]
    prerequisites = run_git(run.vault, "bundle", "verify", str(bundle))
    assert run.base in prerequisites


def test_a_bundle_is_written_into_the_git_directory_creating_its_folder(run: Run) -> None:
    bundle = bundle_path(run, "nested.bundle")
    assert not bundle.parent.exists()

    run.vcs.create_bundle(bundle, run.branch, run.base)

    assert bundle.is_file()
    assert run.vcs.git_dir() in bundle.parents
    assert git_status_porcelain(run.vault) == ""


def test_a_bundle_is_refused_outside_the_git_directory(run: Run, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere" / "undo.bundle"
    inside_the_work_tree = run.vault / "undo.bundle"

    codes = [
        refusal_code(lambda: run.vcs.create_bundle(outside, run.branch, run.base)),
        refusal_code(lambda: run.vcs.create_bundle(inside_the_work_tree, run.branch, run.base)),
    ]

    assert codes == [ErrorCode.INVALID_ARGUMENT] * 2
    assert not outside.exists()
    assert not inside_the_work_tree.exists()


def test_a_bundle_of_an_empty_range_is_a_git_error(run: Run) -> None:
    with pytest.raises(GitError):
        run.vcs.create_bundle(bundle_path(run), run.branch, run.head)


def test_a_bundle_cut_in_half_does_not_verify(run: Run) -> None:
    bundle = bundle_path(run)
    run.vcs.create_bundle(bundle, run.branch, run.base)
    written = bundle.read_bytes()
    bundle.write_bytes(written[: len(written) // 2])

    with pytest.raises(GitError):
        run.vcs.verify_bundle(bundle)


def test_a_missing_bundle_does_not_verify(run: Run) -> None:
    with pytest.raises(GitError):
        run.vcs.verify_bundle(bundle_path(run, "never-written.bundle"))


# ---------------------------------------------------------------------------
# move_branch: the move
# ---------------------------------------------------------------------------


def test_a_move_leaves_the_branch_the_tracked_files_and_the_index_equal_to_the_target(
    run: Run,
) -> None:
    commits_before = git_commit_count(run.vault)

    run.move()

    assert run.vcs.ref_sha(run.branch) == run.base
    assert run.vcs.current_branch() == run.branch
    assert not (run.vault / "first.md").exists()
    assert not (run.vault / "second.md").exists()
    assert git_status_porcelain(run.vault) == ""
    assert run_git(run.vault, "diff", "--cached", "--name-only") == ""
    assert git_commit_count(run.vault) == commits_before - 2


def test_a_move_keeps_an_untracked_file(run: Run) -> None:
    (run.vault / "obsidian-note.md").write_text("mine\n", encoding="utf-8")

    run.move()

    assert (run.vault / "obsidian-note.md").read_text(encoding="utf-8") == "mine\n"


def test_a_move_makes_no_commit_and_never_pushes(run: Run, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "-q", "--bare", str(remote))
    run_git(run.vault, "remote", "add", "origin", str(remote))
    run_git(run.vault, "push", "-q", "origin", f"{run.branch}:{run.branch}")
    run_git(run.vault, "fetch", "-q", "origin")
    run_git(run.vault, "branch", "-q", "--set-upstream-to", f"origin/{run.branch}")
    upstream_before = run.vcs.ref_sha(f"origin/{run.branch}")
    remote_head_before = run_git(remote, "rev-parse", run.branch).strip()

    run.move()

    assert run.vcs.ref_sha(f"origin/{run.branch}") == upstream_before == run.head
    assert run_git(remote, "rev-parse", run.branch).strip() == remote_head_before == run.head
    assert run.vcs.unpushed_count() == 0


# ---------------------------------------------------------------------------
# move_branch: each refusal moves nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("principal", NOT_PEOPLE, ids=lambda who: who.kind)
def test_a_move_for_a_principal_that_is_not_a_person_is_refused_before_anything_else(
    run: Run, principal: Principal
) -> None:
    # Called with no span too: the principal is read first, so the refusal is the same.
    assert (
        refusal_code(
            lambda: run.vcs.move_branch(
                run.branch, expected_head=run.head, to=run.base, principal=principal
            )
        )
        == ErrorCode.ACCESS_DENIED
    )
    assert refusal_code(lambda: run.move(principal=principal)) == ErrorCode.ACCESS_DENIED
    assert_nothing_moved(run, run.head)


def test_a_move_with_no_mutation_span_is_refused(run: Run) -> None:
    code = refusal_code(
        lambda: run.vcs.move_branch(
            run.branch, expected_head=run.head, to=run.base, principal=PERSON
        )
    )

    assert code == ErrorCode.ACCESS_DENIED
    assert_nothing_moved(run, run.head)


def test_a_move_whose_expected_head_is_not_the_head_is_refused(run: Run) -> None:
    code = refusal_code(lambda: run.move(expected_head=run.first))

    assert code == ErrorCode.INVALID_ARGUMENT
    assert_nothing_moved(run, run.head)


def test_a_move_of_a_remote_ref_is_refused(run: Run) -> None:
    remote_ref = f"origin/{run.branch}"
    run_git(run.vault, "update-ref", f"refs/remotes/{remote_ref}", run.head)

    code = refusal_code(lambda: run.move(branch=remote_ref))

    assert code == ErrorCode.INVALID_ARGUMENT
    assert run.vcs.ref_sha(f"refs/remotes/{remote_ref}") == run.head
    assert_nothing_moved(run, run.head)


def test_a_move_of_a_branch_that_is_not_checked_out_is_refused(run: Run) -> None:
    run_git(run.vault, "branch", "other", run.head)

    code = refusal_code(lambda: run.move(branch="other"))

    assert code == ErrorCode.INVALID_ARGUMENT
    assert run.vcs.ref_sha("other") == run.head
    assert_nothing_moved(run, run.head)


def test_a_move_to_something_that_is_not_a_commit_is_refused(run: Run) -> None:
    code = refusal_code(lambda: run.move(to="0" * 40))

    assert code == ErrorCode.INVALID_ARGUMENT
    assert_nothing_moved(run, run.head)


@pytest.mark.parametrize("change", ["unstaged", "staged"])
def test_a_move_over_an_uncommitted_change_to_a_tracked_file_is_refused(
    run: Run, change: str
) -> None:
    (run.vault / "index.md").write_text("edited in Obsidian\n", encoding="utf-8")
    if change == "staged":
        run_git(run.vault, "add", "index.md")

    code = refusal_code(lambda: run.move())

    assert code == ErrorCode.INVALID_ARGUMENT
    assert run.vcs.ref_sha(run.branch) == run.head
    assert (run.vault / "second.md").is_file()
    assert (run.vault / "index.md").read_text(encoding="utf-8") == "edited in Obsidian\n"


# ---------------------------------------------------------------------------
# the surface
# ---------------------------------------------------------------------------


def test_move_branch_takes_its_head_target_and_principal_by_keyword_only() -> None:
    parameters = inspect.signature(VaultVcs.move_branch).parameters

    assert [
        name for name, parameter in parameters.items() if parameter.kind is parameter.KEYWORD_ONLY
    ] == [
        "expected_head",
        "to",
        "principal",
    ]
