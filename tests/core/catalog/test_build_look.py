"""The build looks before it writes, and its dry run says what an apply would add, change, remove.

With no catalog registered the build answers the offer to create one and reads nothing else. With
one registered it looks first, writing nothing and creating no transaction: a folder that cannot be
read, holds no commit, holds no stamp at its tip (a knowledge vault named as the catalog by hand),
holds a stamp of a newer knotica, or is in the middle of a merge is refused; so are two configured
names that differ only in letter case, a machine with no knowledge vault, and a listing whose pages
could not be files. Files changed and not committed are reported by a dry run and refuse an apply.
Then it gathers, renders and compares with the tracked files at the catalog's tip.

The listing is passed in: each test's gather reads every knowledge vault's tip and lists it with
no topic, so a commit in a vault moves its page of what is not scored and nothing else.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.catalog.build import BuildPlan, Changes, NoCatalog, plan_build
from knotica.core.catalog.listing import (
    FolderCollision,
    ListedTopic,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.offer import propose_offer
from knotica.core.catalog.render import render
from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.catalog.state import CatalogState
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.lock import LOCK_RELATIVE_PATH
from knotica.core.vault_scaffold import scaffold_catalog
from knotica.core.vcs import VaultVcs

from .worlds import OWNER, commit_all, configure, hand_commit, knowledge_vault

CATALOG = "knotica-catalog"
DRY_RUN = "dry-run"
APPLY = "apply"
BOTH_MODES = pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
MERGE_FIX = "Finish or abort the merge (a person's act), then run it again."
LATER_AT = "2026-12-10T10:00:00Z"


# --- the machine and the gather passed in ---------------------------------------------------


def _listed(entry: ConfiguredVault) -> ListedVault:
    """``entry`` read at its default tip with no topic, or the hole a gather would list."""
    folder = folder_of(entry.name)
    tip = None if entry.root is None or entry.problem else VaultVcs(entry.root).default_tip()
    if tip is None:
        return UnreadableVault(entry.name, folder, entry.problem or VaultProblem.UNREADABLE)
    return ReadVault(entry.name, folder, Uncharted("absent"), None, tip, ())


def gather_at_tips(configured: ConfiguredVaults) -> Listing | FolderCollision:
    return Listing.of(_listed(entry) for entry in configured.knowledge)


def gathering(listing: Listing | FolderCollision) -> Callable[[ConfiguredVaults], Any]:
    return lambda configured: listing


def never_gathers(configured: ConfiguredVaults) -> Listing:
    raise AssertionError("the build gathered before its look refused")


@dataclass(frozen=True)
class Machine:
    """Knowledge vaults by name, a catalog built from them by a person, and the configuration."""

    root: Path
    config: Path
    vaults: dict[str, Path]
    catalog: Path

    def configured(self) -> ConfiguredVaults:
        found = configured_vaults(self.config)
        assert isinstance(found, ConfiguredVaults), found
        return found

    def reconfigure(self, vaults: Mapping[str, Path | None], catalog_path: Path | None) -> None:
        listed: dict[str, Path | None] = dict(vaults)
        if catalog_path is not None:
            listed[CATALOG] = catalog_path
        registered = CATALOG if catalog_path is not None else ""
        configure(self.config, listed, default=next(iter(vaults), CATALOG), catalog=registered)


def _catalog_built(machine: Machine) -> None:
    listing = gather_at_tips(machine.configured())
    assert isinstance(listing, Listing)
    scaffold_catalog(machine.catalog, render(listing), OWNER, len(listing.vaults))
    for key, value in (("user.name", "a-person"), ("user.email", "person@knotica.invalid")):
        run_git(machine.catalog, "config", key, value)
    run_git(machine.catalog, "config", "commit.gpgsign", "false")


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path) -> Machine:
    """alpha, beta and gamma, and a current catalog listing them, made as creating makes it."""
    vaults = {
        name: knowledge_vault(vault_seed, tmp_path, name) for name in ("alpha", "beta", "gamma")
    }
    made = Machine(tmp_path, tmp_path / "config.toml", vaults, tmp_path / CATALOG)
    made.reconfigure(vaults, made.catalog)
    _catalog_built(made)
    return made


def plan(
    machine: Machine, mode: str = DRY_RUN, gather: Callable[..., Any] = gather_at_tips
) -> BuildPlan:
    answered = plan_build(machine.configured(), gather, mode)  # type: ignore[arg-type]
    assert isinstance(answered, BuildPlan), answered
    return answered


def refused(
    machine: Machine, mode: str, gather: Callable[..., Any] = never_gathers
) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        plan_build(machine.configured(), gather, mode)  # type: ignore[arg-type]
    return raised.value


def _files_of(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(folder).parts
    }


def _as_it_stands(machine: Machine) -> tuple[Any, ...]:
    """The configuration's bytes and, per folder, every file with its bytes, its status and refs."""
    folders = [*machine.vaults.values(), machine.catalog]
    return (
        machine.config.read_bytes(),
        [
            (
                _files_of(folder),
                run_git(folder, "status", "--porcelain", "--ignored", "--untracked-files=all"),
                run_git(folder, "for-each-ref", "--format=%(refname) %(objectname)"),
                run_git(folder, "rev-parse", "--symbolic-full-name", "HEAD"),
            )
            for folder in folders
            if (folder / ".git").exists()
        ],
    )


def _page_committed_in(vault: Path) -> None:
    (vault / "a-later-page.md").write_text("A later page.\n", encoding="utf-8")
    commit_all(vault, "a later page")


# --- no catalog registered ------------------------------------------------------------------


@BOTH_MODES
def test_with_no_catalog_registered_the_build_answers_the_offer_and_writes_nothing(
    machine: Machine, mode: str
) -> None:
    machine.reconfigure(machine.vaults, None)
    before = _as_it_stands(machine)

    answered = plan_build(machine.configured(), never_gathers, mode)  # type: ignore[arg-type]

    assert answered == NoCatalog(propose_offer(machine.configured()))  # type: ignore[arg-type]
    assert _as_it_stands(machine) == before


@BOTH_MODES
def test_with_no_catalog_the_offer_comes_before_any_other_look(machine: Machine, mode: str) -> None:
    beta = machine.vaults["beta"]
    configure(machine.config, {"alpha": machine.vaults["alpha"], "Alpha": beta}, default="alpha")

    answered = plan_build(machine.configured(), never_gathers, mode)  # type: ignore[arg-type]

    assert isinstance(answered, NoCatalog)


@BOTH_MODES
def test_with_no_catalog_and_no_vault_the_build_is_not_configured(
    machine: Machine, mode: str
) -> None:
    configure(machine.config, {}, default="")

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.NOT_CONFIGURED
    assert raised.not_configured_cause is NotConfiguredCause.NO_VAULT


# --- a registered folder that cannot be built -----------------------------------------------


@BOTH_MODES
def test_a_registered_folder_that_is_missing_is_refused_naming_it(
    machine: Machine, mode: str
) -> None:
    gone = machine.root / "moved-away"
    machine.reconfigure(machine.vaults, gone)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert str(gone) in raised.message and "missing" in raised.message
    assert "catalog_vault" in raised.fix


@BOTH_MODES
def test_a_registered_folder_that_is_no_repository_is_refused_and_left_as_it_was(
    machine: Machine, mode: str
) -> None:
    plain = machine.root / "plain-folder"
    plain.mkdir()
    (plain / "notes.md").write_text("A page kept outside git.\n", encoding="utf-8")
    machine.reconfigure(machine.vaults, plain)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert str(plain) in raised.message
    assert _files_of(plain) == {"notes.md": b"A page kept outside git.\n"}


@BOTH_MODES
def test_a_catalog_with_no_commit_is_refused_as_a_git_error(machine: Machine, mode: str) -> None:
    unborn = machine.root / "unborn"
    unborn.mkdir()
    (unborn / "SCHEMA.md").write_text("# A vault\n", encoding="utf-8")
    run_git(unborn, "init", "-q")
    machine.reconfigure(machine.vaults, unborn)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.GIT_ERROR
    assert "has no commit" in raised.message and str(unborn) in raised.message
    assert "creates the catalog again" in raised.fix


@BOTH_MODES
def test_a_knowledge_vault_named_as_the_catalog_by_hand_is_refused_and_loses_no_page(
    machine: Machine, mode: str
) -> None:
    alpha = machine.vaults["alpha"]
    (alpha / "a-marker-page.md").write_text("A page the person keeps.\n", encoding="utf-8")
    commit_all(alpha, "a marker page")
    others = {name: path for name, path in machine.vaults.items() if name != "alpha"}
    machine.reconfigure(others, alpha)
    before = _as_it_stands(machine)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert str(alpha) in raised.message and STAMP_PATH in raised.message
    assert "catalog_vault" in raised.fix and STAMP_PATH in raised.fix
    assert _as_it_stands(machine) == before
    assert (alpha / "a-marker-page.md").read_text(encoding="utf-8") == "A page the person keeps.\n"


@BOTH_MODES
def test_a_stamp_deleted_from_the_tip_is_refused_though_the_work_tree_holds_it(
    machine: Machine, mode: str
) -> None:
    run_git(machine.catalog, "rm", "-q", "--cached", STAMP_PATH)
    run_git(machine.catalog, "commit", "-q", "-m", "the stamp untracked by hand")

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert STAMP_PATH in raised.message


@BOTH_MODES
def test_a_stamp_of_a_newer_knotica_is_refused_as_invalid_frontmatter(
    machine: Machine, mode: str
) -> None:
    (machine.catalog / STAMP_PATH).write_text(
        '{"schema_version": 2, "layout": 1, "vaults": []}\n', encoding="utf-8"
    )
    commit_all(machine.catalog, "a newer stamp")

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_FRONTMATTER
    assert "newer knotica" in raised.message


@BOTH_MODES
def test_a_stamp_that_cannot_be_read_is_refused_naming_the_folder(
    machine: Machine, mode: str
) -> None:
    (machine.catalog / STAMP_PATH).write_text("not a record\n", encoding="utf-8")
    commit_all(machine.catalog, "a broken stamp")

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert str(machine.catalog) in raised.message and "stamp_unreadable" in raised.message


def _merge_stopped_in(catalog: Path) -> None:
    default = VaultVcs(catalog).default_branch()
    for branch, text in (("theirs", "Theirs.\n"), (default, "Ours.\n")):
        run_git(catalog, "checkout", "-q", *(("-b",) if branch == "theirs" else ()), branch)
        (catalog / "SCHEMA.md").write_text(text, encoding="utf-8")
        run_git(catalog, "commit", "-q", "-am", f"{branch} writes the schema")
    with pytest.raises(RuntimeError):
        run_git(catalog, "merge", "-q", "theirs")


@BOTH_MODES
def test_a_merge_in_progress_in_the_catalog_is_refused_and_left_in_progress(
    machine: Machine, mode: str
) -> None:
    _merge_stopped_in(machine.catalog)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.GIT_ERROR
    assert (
        raised.message
        == f"Building the catalog failed because a merge is in progress in {CATALOG}."
    )
    assert raised.fix == MERGE_FIX
    assert VaultVcs(machine.catalog).is_merge_in_progress()


@BOTH_MODES
def test_two_configured_names_that_differ_only_in_case_are_refused_naming_both(
    machine: Machine, mode: str
) -> None:
    machine.reconfigure({**machine.vaults, "Alpha": machine.vaults["beta"]}, machine.catalog)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert "Alpha" in raised.message and "alpha" in raised.message
    assert "configuration" in raised.fix


@BOTH_MODES
def test_a_folder_collision_the_gather_finds_is_refused_naming_both(
    machine: Machine, mode: str
) -> None:
    raised = refused(machine, mode, gathering(FolderCollision("Beta", "beta")))

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert "Beta" in raised.message and "beta" in raised.message


@BOTH_MODES
def test_a_catalog_with_no_knowledge_vault_configured_is_not_configured(
    machine: Machine, mode: str
) -> None:
    machine.reconfigure({}, machine.catalog)

    raised = refused(machine, mode)

    assert raised.code is ErrorCode.NOT_CONFIGURED


def _with_topics(*names: str) -> Listing:
    topics = tuple(ListedTopic(name, folder_of(name), None, None, (), ()) for name in names)
    listing = Listing.of([ReadVault("alpha", "alpha", Uncharted("absent"), None, "c0ffee", topics)])
    assert isinstance(listing, Listing)
    return listing


@BOTH_MODES
def test_two_topics_of_one_vault_that_differ_only_in_case_are_refused_naming_them(
    machine: Machine, mode: str
) -> None:
    raised = refused(machine, mode, gathering(_with_topics("Care", "care")))

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert "alpha" in raised.message and "Care" in raised.message and "care" in raised.message


@BOTH_MODES
def test_a_topic_whose_page_could_not_be_a_file_is_refused_naming_it(
    machine: Machine, mode: str
) -> None:
    long_name = "t" * 253

    raised = refused(machine, mode, gathering(_with_topics(long_name)))

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert long_name in raised.message and "alpha" in raised.message and "255" in raised.message


@BOTH_MODES
def test_a_vault_whose_pages_could_not_be_files_is_refused_naming_it(
    machine: Machine, mode: str
) -> None:
    long_name = "ü" * 43  # each letter is six bytes once its folder is encoded
    vault = UnreadableVault(long_name, folder_of(long_name), VaultProblem.MISSING)
    listing = Listing.of([vault])
    assert isinstance(listing, Listing)

    raised = refused(machine, mode, gathering(listing))

    assert raised.code is ErrorCode.INVALID_ARGUMENT and long_name in raised.message


def test_a_name_whose_page_is_exactly_255_bytes_is_built(machine: Machine) -> None:
    longest = "t" * 252

    answered = plan(machine, DRY_RUN, gathering(_with_topics(longest)))

    assert f"vaults/alpha/topics/{longest}.md" in answered.writes


# --- files changed and not committed --------------------------------------------------------


def _changed_not_committed(catalog: Path, count: int) -> list[str]:
    pages = sorted(path for path in VaultVcs(catalog).entry_names_under("HEAD", "about"))
    names = [f"about/{page}" for page in pages]
    for index in range(count):
        target = catalog / names[index] if index < len(names) else catalog / f"extra-{index:02}.md"
        target.write_text("Changed, not committed.\n", encoding="utf-8")
    return sorted(path.relative_to(catalog).as_posix() for path in _dirty(catalog))


def _dirty(catalog: Path) -> list[Path]:
    porcelain = run_git(catalog, "status", "--porcelain").splitlines()
    return [catalog / line[3:] for line in porcelain]


def test_a_dry_run_reports_the_files_not_committed_and_still_answers(machine: Machine) -> None:
    changed = _changed_not_committed(machine.catalog, 2)
    before = _as_it_stands(machine)

    answered = plan(machine, DRY_RUN)

    assert answered.uncommitted == tuple(changed)
    assert answered.would_commit is False
    assert _as_it_stands(machine) == before


def test_a_dry_run_reports_the_first_ten_files_not_committed_sorted(machine: Machine) -> None:
    changed = _changed_not_committed(machine.catalog, 12)

    answered = plan(machine, DRY_RUN)

    assert answered.uncommitted == tuple(changed[:10])


def test_an_apply_over_files_not_committed_is_refused_naming_them_and_the_fix(
    machine: Machine,
) -> None:
    changed = _changed_not_committed(machine.catalog, 2)
    before = _as_it_stands(machine)

    raised = refused(machine, APPLY, gather_at_tips)

    assert raised.code is ErrorCode.GIT_ERROR
    assert raised.message == (
        "Building the catalog failed because 2 of its files hold changes not committed: "
        f"{changed[0]}, {changed[1]}."
    )
    assert "discard those changes by hand" in raised.fix
    assert _as_it_stands(machine) == before


def test_an_apply_over_twelve_files_not_committed_counts_all_and_names_ten(
    machine: Machine,
) -> None:
    changed = _changed_not_committed(machine.catalog, 12)

    raised = refused(machine, APPLY, gather_at_tips)

    assert raised.message.startswith("Building the catalog failed because 12 of its files")
    assert all(path in raised.message for path in changed[:10])
    assert changed[10] not in raised.message


@BOTH_MODES
def test_the_lock_folder_is_never_counted_as_not_committed(machine: Machine, mode: str) -> None:
    run_git(machine.catalog, "rm", "-q", ".gitignore")
    run_git(machine.catalog, "commit", "-q", "-m", "the ignore line removed by hand")
    lock = machine.catalog / LOCK_RELATIVE_PATH
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("", encoding="utf-8")

    answered = plan(machine, mode)

    assert answered.uncommitted == ()
    assert ".gitignore" in answered.writes


# --- what a dry run answers -----------------------------------------------------------------


def test_the_dry_run_answers_vaults_added_changed_and_removed_in_name_order_writing_nothing(
    machine: Machine, vault_seed: Path
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    added = {name: knowledge_vault(vault_seed, machine.root, name) for name in ("epsilon", "delta")}
    kept = {name: machine.vaults[name] for name in ("alpha", "gamma")}
    machine.reconfigure({**kept, **added}, machine.catalog)
    before = _as_it_stands(machine)

    answered = plan(machine, DRY_RUN)

    assert answered.changes == Changes(
        added=("delta", "epsilon"), changed=("alpha",), removed=("beta",)
    )
    assert answered.would_commit is True
    assert [vault.name for vault in answered.listing.vaults] == [
        "alpha",
        "delta",
        "epsilon",
        "gamma",
    ]
    assert _as_it_stands(machine) == before


@BOTH_MODES
def test_a_page_committed_in_one_vault_changes_that_vault_and_no_other(
    machine: Machine, mode: str
) -> None:
    _page_committed_in(machine.vaults["beta"])

    answered = plan(machine, mode)

    assert answered.changes == Changes(added=(), changed=("beta",), removed=())
    assert answered.catalog_state is CatalogState.STALE
    assert answered.would_commit is True
    assert set(answered.writes) == {STAMP_PATH, "about/beta.md"}


@BOTH_MODES
def test_a_catalog_changed_by_hand_would_commit_with_no_vault_changed(
    machine: Machine, mode: str
) -> None:
    hand_commit(machine.catalog, LATER_AT)

    answered = plan(machine, mode)

    assert answered.catalog_state is CatalogState.CHANGED_BY_HAND
    assert answered.changes == Changes(added=(), changed=(), removed=())
    assert answered.would_commit is True
    assert answered.deletes == ("note.md",)


@BOTH_MODES
def test_nothing_changed_answers_that_nothing_would_be_committed(
    machine: Machine, mode: str
) -> None:
    answered = plan(machine, mode)

    assert answered.catalog_state is CatalogState.CURRENT
    assert answered.changes == Changes(added=(), changed=(), removed=())
    assert (answered.would_commit, dict(answered.writes), answered.deletes) == (False, {}, ())
    assert (answered.catalog, answered.mode, answered.uncommitted) == (CATALOG, mode, ())


def test_the_answer_lists_every_vault_the_gather_lists_in_name_order(machine: Machine) -> None:
    answered = plan(machine)

    assert answered.listing == gather_at_tips(machine.configured())
    assert [vault.name for vault in answered.listing.vaults] == ["alpha", "beta", "gamma"]


def test_a_hand_edit_of_a_vaults_page_changes_that_vault(machine: Machine) -> None:
    (machine.catalog / "vaults/gamma/vault.md").write_text("# gamma, edited\n", encoding="utf-8")
    commit_all(machine.catalog, "an edit by hand")

    answered = plan(machine)

    assert answered.changes == Changes(added=(), changed=("gamma",), removed=())
    assert set(answered.writes) == {"vaults/gamma/vault.md"}


def test_a_file_of_bytes_that_are_not_text_reads_as_changed_and_raises_nothing(
    machine: Machine,
) -> None:
    (machine.catalog / "about/alpha.md").write_bytes(b"\xff\xfe\x00binary")
    commit_all(machine.catalog, "a binary page by hand")

    answered = plan(machine)

    assert answered.changes.changed == ("alpha",)
    assert "about/alpha.md" in answered.writes


def test_a_hand_added_file_under_a_vaults_folder_is_deleted_and_changes_it(
    machine: Machine,
) -> None:
    extra = "vaults/beta/topics/added-by-hand.md"
    (machine.catalog / extra).parent.mkdir(parents=True, exist_ok=True)
    (machine.catalog / extra).write_text("# added by hand\n", encoding="utf-8")
    commit_all(machine.catalog, "a page added by hand")

    answered = plan(machine)

    assert answered.deletes == (extra,)
    assert answered.changes.changed == ("beta",)


def test_the_log_and_the_format_record_are_never_written_nor_deleted(machine: Machine) -> None:
    (machine.catalog / "log.md").write_text("# Log\n\nRewritten by hand.\n", encoding="utf-8")
    commit_all(machine.catalog, "the log rewritten by hand")

    answered = plan(machine)

    assert answered.would_commit is False
    assert "log.md" not in answered.writes and "log.md" not in answered.deletes


def _as_built_with_gamma_missing(machine: Machine) -> None:
    """The catalog as a build that found gamma's folder missing would have written it."""
    read = [entry for entry in machine.configured().knowledge if entry.name != "gamma"]
    holed = Listing.of(
        [*map(_listed, read), UnreadableVault("gamma", "gamma", VaultProblem.MISSING)]
    )
    assert isinstance(holed, Listing)
    for path, text in render(holed).items():
        (machine.catalog / path).write_text(text, encoding="utf-8")
    commit_all(machine.catalog, "as a build that found gamma missing wrote it")


def test_a_vault_that_reads_again_after_a_hole_is_changed(machine: Machine) -> None:
    _as_built_with_gamma_missing(machine)

    answered = plan(machine)

    assert answered.changes == Changes(added=(), changed=("gamma",), removed=())
