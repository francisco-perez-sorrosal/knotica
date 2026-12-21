"""The build's apply: the catalog made exactly what the build generates, in one commit or none.

An apply looks as the dry run does, and with nothing to change it opens no transaction. Otherwise
it takes the catalog's lock, looks and gathers again under it (so what it commits is what the
catalog holds now, never what it held before the wait), and writes every generated file whose
bytes differ and deletes every other tracked file but the log and the format record, in one
``VaultTransaction`` with the build's operation at slot ``root``. It refuses, writing nothing, a
checkout off the default branch and a tracked link, and never commits in a knowledge vault.

The listing is passed in: each test's gather reads every knowledge vault's tip and lists it with
no topic, so a commit in a vault moves its page of what is not scored and nothing else.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core import transaction, vault_scaffold
from knotica.core.catalog import build
from knotica.core.catalog.build import Built, NoCatalog, apply_build, plan_build
from knotica.core.catalog.listing import (
    FolderCollision,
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
from knotica.core.catalog.state import CatalogRead, CatalogState, read_catalog
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import LOCK_RELATIVE_PATH, vault_lock
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction
from knotica.core.vault_layout import FORMAT_RECORD_PATH
from knotica.core.vcs import VaultVcs

from .worlds import BUILDER, OWNER, commit_all, configure, knowledge_vault

CATALOG = "knotica-catalog"
LOG = "log.md"
LOCK_FILE = LOCK_RELATIVE_PATH.as_posix()
AGENT = Principal("agent", "claude", "mcp")
GATE = Principal("gate", "ci", "cli")
EVERY_KIND = pytest.mark.parametrize("principal", [OWNER, AGENT, GATE, BUILDER], ids=str)
FIRST_DAY = datetime(2026, 12, 19, 8, 30, tzinfo=UTC)
SECOND_DAY = datetime(2026, 12, 20, 8, 30, tzinfo=UTC)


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

    def register(self, catalog: Path | None, vaults: Mapping[str, Path] | None = None) -> None:
        listed: dict[str, Path | None] = dict(vaults or self.vaults)
        if catalog is not None:
            listed[CATALOG] = catalog
        registered = CATALOG if catalog is not None else ""
        configure(self.config, listed, default=next(iter(listed)), catalog=registered)


def _person_may_commit_in(folder: Path) -> None:
    for key, value in (("user.name", "a-person"), ("user.email", "person@knotica.invalid")):
        run_git(folder, "config", key, value)
    run_git(folder, "config", "commit.gpgsign", "false")


def _create(machine: Machine, folder: Path) -> None:
    """A catalog at ``folder`` listing the vaults as they stand, made as creating makes it."""
    listing = gather_at_tips(machine.configured())
    assert isinstance(listing, Listing)
    vault_scaffold.scaffold_catalog(folder, render(listing), OWNER, len(listing.vaults))
    _person_may_commit_in(folder)


@pytest.fixture
def machine(vault_seed: Path, tmp_path: Path) -> Machine:
    """alpha, beta and gamma, and a current catalog listing them."""
    vaults = {
        name: knowledge_vault(vault_seed, tmp_path, name) for name in ("alpha", "beta", "gamma")
    }
    made = Machine(tmp_path, tmp_path / "config.toml", vaults, tmp_path / CATALOG)
    made.register(made.catalog)
    _create(made, made.catalog)
    return made


def applied(
    machine: Machine, principal: Principal = OWNER, gather: Callable[..., Any] = gather_at_tips
) -> Built:
    answered = apply_build(machine.configured(), gather, principal)
    assert isinstance(answered, Built), answered
    return answered


def refused(machine: Machine, **options: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        apply_build(machine.configured(), gather_at_tips, OWNER, **options)
    return raised.value


def _page_committed_in(vault: Path, name: str = "a-later-page") -> str:
    (vault / f"{name}.md").write_text(f"{name}.\n", encoding="utf-8")
    return commit_all(vault, name)


def _tip(folder: Path) -> str:
    return run_git(folder, "rev-parse", "HEAD").strip()


def _count(folder: Path) -> int:
    return int(run_git(folder, "rev-list", "--count", "HEAD"))


def _status(folder: Path) -> str:
    return run_git(folder, "status", "--porcelain", "--untracked-files=all")


def _tracked(folder: Path, *, but: frozenset[str] = frozenset({LOG})) -> dict[str, bytes]:
    """Every tracked file of ``folder`` with its bytes as committed, but those named in ``but``."""
    names = run_git(folder, "ls-files", "-z").split("\0")
    return {
        name: run_git(folder, "show", f"HEAD:{name}").encode()
        for name in sorted(names)
        if name and name not in but
    }


def _message(folder: Path) -> str:
    return run_git(folder, "log", "-1", "--format=%B")


def _committed_paths(folder: Path) -> set[str]:
    shown = run_git(folder, "show", "--name-only", "--format=", "HEAD")
    return set(shown.split("\n")) - {""}


def _on(monkeypatch: pytest.MonkeyPatch, day: datetime) -> None:
    """Every writer of a log entry reads ``day`` as now."""

    class Fixed(datetime):
        @classmethod
        def now(cls, tz: object = None) -> Fixed:
            return cls.fromtimestamp(day.timestamp(), UTC)

    monkeypatch.setattr(transaction, "datetime", Fixed)
    monkeypatch.setattr(vault_scaffold, "datetime", Fixed)


def _between_the_look_and_the_lock(monkeypatch: pytest.MonkeyPatch, act: Callable[[], Any]) -> None:
    """Run ``act`` once, after the apply's look and before its transaction takes the lock."""
    pending = [act]

    class AfterTheLook(VaultTransaction):
        def __enter__(self) -> VaultTransaction:
            while pending:
                pending.pop()()
            return super().__enter__()

    monkeypatch.setattr(build, "VaultTransaction", AfterTheLook)


def _hand_commit(folder: Path, message: str = "by hand") -> None:
    run_git(folder, "add", "-A")
    run_git(folder, "commit", "-q", "-m", message)


# --- the commit -----------------------------------------------------------------------------


@EVERY_KIND
def test_an_apply_makes_one_commit_in_the_catalog_naming_the_caller_and_the_build(
    machine: Machine, principal: Principal
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    vault_tips = {name: _tip(vault) for name, vault in machine.vaults.items()}
    config = machine.config.read_bytes()
    before = _count(machine.catalog)

    answered = applied(machine, principal)

    assert _count(machine.catalog) == before + 1
    assert answered.committed and answered.commit == _tip(machine.catalog)
    message = _message(machine.catalog)
    assert message.startswith("knotica(catalog_build): root — build lists 3 vaults")
    assert f"Knotica-Principal-Kind: {principal.kind}" in message
    assert f"Knotica-Principal-Id: {principal.id}" in message
    assert "Knotica-Operation: catalog-build" in message
    assert {name: _tip(vault) for name, vault in machine.vaults.items()} == vault_tips
    assert machine.config.read_bytes() == config


def test_the_answer_is_the_plan_carried_out_with_its_commit(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    looked = plan_build(machine.configured(), gather_at_tips, "apply")

    answered = applied(machine)

    assert answered.plan == looked
    assert answered.plan.mode == "apply" and answered.plan.would_commit
    assert [vault.name for vault in answered.plan.listing.vaults] == ["alpha", "beta", "gamma"]


def test_the_commit_holds_the_changed_pages_the_stamp_and_the_log_alone(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    looked = plan_build(machine.configured(), gather_at_tips, "apply")
    assert isinstance(looked, build.BuildPlan)

    applied(machine)

    assert _committed_paths(machine.catalog) == {*looked.writes, *looked.deletes, LOG}
    assert STAMP_PATH in looked.writes


def test_a_second_apply_makes_no_commit_and_leaves_the_catalog_clean(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    applied(machine)
    tip = _tip(machine.catalog)

    again = applied(machine)

    assert (again.committed, again.commit, again.plan.would_commit) == (False, None, False)
    assert _tip(machine.catalog) == tip
    assert _status(machine.catalog) == ""


def test_with_nothing_changed_the_apply_takes_no_lock_and_makes_no_commit(
    machine: Machine,
) -> None:
    tip = _tip(machine.catalog)

    with vault_lock(machine.catalog, timeout=0):
        answered = apply_build(machine.configured(), gather_at_tips, OWNER, lock_timeout=0)

    assert isinstance(answered, Built) and not answered.committed
    assert _tip(machine.catalog) == tip


def test_after_a_page_is_committed_in_alpha_the_build_changes_alpha_alone(
    machine: Machine,
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    before = _count(machine.catalog)

    answered = applied(machine)

    assert _count(machine.catalog) == before + 1
    assert (answered.plan.changes.added, answered.plan.changes.removed) == ((), ())
    assert answered.plan.changes.changed == ("alpha",)


def test_an_apply_after_a_build_reads_current(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])

    answered = applied(machine)

    assert answered.plan.catalog_state is CatalogState.STALE
    read = read_catalog(machine.configured())
    assert isinstance(read, CatalogRead) and read.state is CatalogState.CURRENT


def test_a_vault_added_and_one_removed_are_listed_and_deleted_in_one_commit(
    machine: Machine, vault_seed: Path
) -> None:
    delta = knowledge_vault(vault_seed, machine.root, "delta")
    kept = {"alpha": machine.vaults["alpha"], "beta": machine.vaults["beta"], "delta": delta}
    machine.register(machine.catalog, kept)

    answered = applied(machine)

    assert (answered.plan.changes.added, answered.plan.changes.removed) == (("delta",), ("gamma",))
    tracked = _tracked(machine.catalog)
    assert not [path for path in tracked if "gamma" in path]
    assert "about/delta.md" in tracked and "vaults/delta/vault.md" in tracked


# --- the same listing, the same bytes -------------------------------------------------------


def _holding_a_day(folder: Path) -> list[str]:
    """The tracked files but the log that hold either day a test builds on."""
    days = [f"{day:%Y-%m-%d}".encode() for day in (FIRST_DAY, SECOND_DAY)]
    return [path for path, text in _tracked(folder).items() if any(day in text for day in days)]


def test_two_catalogs_of_the_same_vaults_built_on_different_days_differ_in_their_log_alone(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = machine.root / "second-catalog"
    _on(monkeypatch, FIRST_DAY)
    _create(machine, second)
    _page_committed_in(machine.vaults["alpha"])
    _page_committed_in(machine.vaults["gamma"])
    applied(machine)
    _on(monkeypatch, SECOND_DAY)
    machine.register(second)
    applied(machine)

    assert _tracked(machine.catalog) == _tracked(second)
    assert _holding_a_day(machine.catalog) == _holding_a_day(second) == []
    assert f"## {SECOND_DAY:%Y-%m-%d}" in (second / LOG).read_text("utf-8")
    assert f"## {FIRST_DAY:%Y-%m-%d}" in (machine.catalog / LOG).read_text("utf-8")


def test_a_catalog_built_through_ten_states_holds_the_bytes_of_one_built_once(
    machine: Machine,
) -> None:
    once = machine.root / "built-once"
    _create(machine, once)
    for step in range(10):
        _page_committed_in(machine.vaults[("alpha", "beta")[step % 2]], f"page-{step}")
        applied(machine)
    machine.register(once)

    applied(machine)

    assert _tracked(once) == _tracked(machine.catalog)


# --- a catalog a person changed -------------------------------------------------------------


def _fresh(machine: Machine) -> dict[str, bytes]:
    """The tracked bytes of a catalog created now from the same vaults, but its log."""
    fresh = machine.root / "fresh-catalog"
    _create(machine, fresh)
    return _tracked(fresh)


def test_a_hand_commit_that_changes_adds_and_deletes_is_undone_in_one_commit(
    machine: Machine,
) -> None:
    (machine.catalog / "SCHEMA.md").write_text("Edited by a person.\n", encoding="utf-8")
    (machine.catalog / "vaults" / "notes.md").write_text("A person's note.\n", encoding="utf-8")
    (machine.catalog / "about" / "beta.md").unlink()
    _hand_commit(machine.catalog)
    before = _count(machine.catalog)

    answered = applied(machine)

    assert _count(machine.catalog) == before + 1
    assert answered.plan.catalog_state is CatalogState.CHANGED_BY_HAND
    assert _tracked(machine.catalog) == _fresh(machine)


def test_a_file_added_by_hand_under_about_is_deleted(machine: Machine) -> None:
    (machine.catalog / "about" / "extra.md").write_text("By hand.\n", encoding="utf-8")
    _hand_commit(machine.catalog)

    answered = applied(machine)

    assert answered.plan.deletes == ("about/extra.md",)
    assert "about/extra.md" not in _tracked(machine.catalog)
    assert not (machine.catalog / "about" / "extra.md").exists()


def test_other_tracked_files_beside_the_stamp_are_deleted_by_design(machine: Machine) -> None:
    for path in ("topic-like/page.md", "README.md", ".knotica/charter.json"):
        (machine.catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (machine.catalog / path).write_text("Not generated.\n", encoding="utf-8")
    _hand_commit(machine.catalog)

    answered = applied(machine)

    assert answered.plan.deletes == (".knotica/charter.json", "README.md", "topic-like/page.md")
    assert _tracked(machine.catalog) == _fresh(machine)


def test_a_hand_deleted_ignore_file_is_restored_in_one_commit_and_then_none(
    machine: Machine,
) -> None:
    run_git(machine.catalog, "rm", "-q", ".gitignore")
    _hand_commit(machine.catalog)
    before = _count(machine.catalog)

    applied(machine)
    again = applied(machine)

    assert _count(machine.catalog) == before + 1 and not again.committed
    assert _status(machine.catalog) == ""
    assert _tracked(machine.catalog) == _fresh(machine)


def test_a_hand_deleted_ignore_file_and_format_record_settle_in_one_commit_and_then_none(
    machine: Machine,
) -> None:
    record = (machine.catalog / FORMAT_RECORD_PATH).read_bytes()
    run_git(machine.catalog, "rm", "-q", ".gitignore", FORMAT_RECORD_PATH)
    _hand_commit(machine.catalog)
    before = _count(machine.catalog)

    first = applied(machine)
    again = applied(machine)

    assert first.committed and not again.committed
    assert _count(machine.catalog) == before + 1
    assert FORMAT_RECORD_PATH in _committed_paths(machine.catalog)
    assert (machine.catalog / FORMAT_RECORD_PATH).read_bytes() == record
    assert _tracked(machine.catalog) == _fresh(machine)


def _lock_tracked_without_ignore_file(catalog: Path) -> None:
    """A person deletes ``.gitignore`` and commits everything, the build's lock file with it."""
    run_git(catalog, "rm", "-q", ".gitignore")
    _hand_commit(catalog)


def _lock_force_added(catalog: Path) -> None:
    run_git(catalog, "add", "-f", LOCK_FILE)
    run_git(catalog, "commit", "-q", "-m", "by hand")


@pytest.mark.parametrize(
    ("track_the_lock", "commits"),
    [(_lock_tracked_without_ignore_file, 1), (_lock_force_added, 0)],
    ids=["ignore-file-deleted", "force-added"],
)
def test_a_tracked_lock_file_is_never_deleted_and_the_catalog_settles(
    machine: Machine, track_the_lock: Callable[[Path], None], commits: int
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    assert applied(machine).committed
    track_the_lock(machine.catalog)
    assert LOCK_FILE in _tracked(machine.catalog)
    before = _count(machine.catalog)

    first = applied(machine)
    again = applied(machine)

    assert LOCK_FILE not in first.plan.deletes and not again.committed
    assert _count(machine.catalog) == before + commits
    assert (machine.catalog / ".gitignore").is_file()
    assert LOCK_FILE in _tracked(machine.catalog)


def test_the_log_and_the_format_record_are_kept_whatever_they_hold(machine: Machine) -> None:
    (machine.catalog / LOG).write_text("# Log\n\nA person's line.\n", encoding="utf-8")
    _page_committed_in(machine.vaults["beta"])
    _hand_commit(machine.catalog)

    answered = applied(machine)

    assert LOG not in answered.plan.writes and FORMAT_RECORD_PATH not in answered.plan.deletes
    assert "A person's line." in (machine.catalog / LOG).read_text("utf-8")
    assert (machine.catalog / FORMAT_RECORD_PATH).exists()


# --- refused, writing nothing ---------------------------------------------------------------


def test_with_no_catalog_registered_the_apply_answers_the_offer_and_writes_nothing(
    machine: Machine,
) -> None:
    machine.register(None)
    tip = _tip(machine.catalog)

    answered = apply_build(machine.configured(), gather_at_tips, OWNER)

    assert answered == NoCatalog(propose_offer(machine.configured()))  # type: ignore[arg-type]
    assert _tip(machine.catalog) == tip


def test_a_knowledge_vault_named_as_the_catalog_is_refused_before_any_lock_and_loses_nothing(
    machine: Machine,
) -> None:
    alpha = machine.vaults["alpha"]
    _page_committed_in(alpha, "a-marker-page")
    pages = _tracked(alpha, but=frozenset())
    others = {"beta": machine.vaults["beta"], "gamma": machine.vaults["gamma"]}
    machine.register(alpha, others)

    raised = refused(machine)

    assert raised.code is ErrorCode.INVALID_ARGUMENT and "is not a catalog" in raised.message
    assert _tracked(alpha, but=frozenset()) == pages
    assert not (alpha / ".knotica" / "locks").exists()


def test_files_not_committed_refuse_the_apply_before_any_lock(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    (machine.catalog / "SCHEMA.md").write_text("Not committed.\n", encoding="utf-8")
    tip = _tip(machine.catalog)

    raised = refused(machine)

    assert raised.code is ErrorCode.GIT_ERROR and "SCHEMA.md" in raised.message
    assert _tip(machine.catalog) == tip
    assert not (machine.catalog / ".knotica" / "locks").exists()


def test_a_lock_held_past_its_wait_is_lock_busy_and_nothing_is_written(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    tip = _tip(machine.catalog)

    with vault_lock(machine.catalog, timeout=0):
        raised = refused(machine, lock_timeout=0.2)

    assert raised.code is ErrorCode.LOCK_BUSY
    assert _tip(machine.catalog) == tip and _status(machine.catalog) == ""


@pytest.mark.parametrize(
    "checkout", [("-b", "a-branch"), ("--detach",)], ids=["a-branch", "a-detached-head"]
)
def test_a_checkout_off_the_default_branch_is_refused_under_the_lock(
    machine: Machine, checkout: tuple[str, ...]
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    default = VaultVcs(machine.catalog).default_branch()
    tip = _tip(machine.catalog)
    run_git(machine.catalog, "checkout", "-q", *checkout)

    raised = refused(machine)

    assert raised.code is ErrorCode.INVALID_ARGUMENT
    assert f"not its default branch {default}" in raised.message
    assert raised.fix == f"Check out {default} in the catalog (a person's act), then run it again."
    assert _tip(machine.catalog) == tip
    assert run_git(machine.catalog, "rev-parse", default).strip() == tip


def _link(catalog: Path, path: str, target: str) -> None:
    linked = catalog / path
    linked.parent.mkdir(parents=True, exist_ok=True)
    if linked.exists() or linked.is_symlink():
        linked.unlink()
    linked.symlink_to(target)


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ("about/extra.md", "alpha.md"),
        ("about/dangling.md", "nowhere.md"),
        ("vaults/alpha/vault.md", "../../SCHEMA.md"),
    ],
    ids=["a-link-not-generated", "a-dangling-link", "a-link-at-a-generated-page"],
)
@pytest.mark.parametrize(
    "build_in",
    [
        lambda configured: plan_build(configured, gather_at_tips, "dry-run"),
        lambda configured: apply_build(configured, gather_at_tips, OWNER),
    ],
    ids=["dry-run", "apply"],
)
def test_a_tracked_link_is_refused_naming_it_and_nothing_is_written(
    machine: Machine, path: str, target: str, build_in: Callable[[ConfiguredVaults], Any]
) -> None:
    _link(machine.catalog, path, target)
    _hand_commit(machine.catalog)
    tip = _tip(machine.catalog)

    with pytest.raises(KnoticaError) as raised:
        build_in(machine.configured())

    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert f"tracks a link at {path}" in raised.value.message
    assert _tip(machine.catalog) == tip and _status(machine.catalog) == ""


# --- what happens while the apply waits for the lock ----------------------------------------


def test_a_build_that_commits_while_another_waits_leaves_the_other_nothing_to_commit(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page_committed_in(machine.vaults["alpha"])
    before = _count(machine.catalog)
    others: list[Built] = []
    _between_the_look_and_the_lock(monkeypatch, lambda: others.append(applied(machine)))

    answered = applied(machine)

    assert [other.committed for other in others] == [True]
    assert (answered.committed, answered.plan.would_commit) == (False, False)
    assert _count(machine.catalog) == before + 1


def test_a_vault_that_moves_while_the_apply_waits_is_built_at_its_newer_commit(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    alpha = machine.vaults["alpha"]
    _page_committed_in(alpha)
    newer: list[str] = []
    _between_the_look_and_the_lock(
        monkeypatch, lambda: newer.append(_page_committed_in(alpha, "newer-page"))
    )

    answered = applied(machine)

    listed = {vault.name: vault for vault in answered.plan.listing.vaults}
    assert isinstance(listed["alpha"], ReadVault) and listed["alpha"].commit == newer[0]
    assert newer[0] in (machine.catalog / STAMP_PATH).read_text("utf-8")


def test_two_builds_racing_make_one_commit(machine: Machine) -> None:
    _page_committed_in(machine.vaults["alpha"])
    before = _count(machine.catalog)
    answers: list[Built | BaseException] = []

    def one_build() -> None:
        try:
            answers.append(applied(machine))
        except BaseException as failed:  # noqa: BLE001 -- surfaced by the assertion below
            answers.append(failed)

    racers = [threading.Thread(target=one_build) for _ in range(2)]
    for racer in racers:
        racer.start()
    for racer in racers:
        racer.join(timeout=60)

    assert all(isinstance(answer, Built) for answer in answers), answers
    assert sorted(answer.committed for answer in answers if isinstance(answer, Built)) == [
        False,
        True,
    ]
    assert _count(machine.catalog) == before + 1


def test_a_stamp_removed_while_the_apply_waits_is_refused_and_nothing_is_deleted(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page_committed_in(machine.vaults["alpha"])

    def unstamped() -> None:
        run_git(machine.catalog, "rm", "-q", STAMP_PATH)
        _hand_commit(machine.catalog, "no longer a catalog")

    _between_the_look_and_the_lock(monkeypatch, unstamped)
    with pytest.raises(KnoticaError) as raised:
        applied(machine)

    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert "is not a catalog" in raised.value.message
    assert _message(machine.catalog).strip() == "no longer a catalog"
    assert "vaults/alpha/vault.md" in _tracked(machine.catalog)


def test_a_stamp_removed_during_the_gather_under_the_lock_is_refused_and_nothing_is_deleted(
    machine: Machine,
) -> None:
    (machine.catalog / "note.md").write_text("A person's note.\n", encoding="utf-8")
    _hand_commit(machine.catalog)
    calls = 0

    def unstamping_under_the_lock(configured: ConfiguredVaults) -> Listing | FolderCollision:
        nonlocal calls
        calls += 1
        if calls == 2:
            run_git(machine.catalog, "rm", "-q", STAMP_PATH)
            _hand_commit(machine.catalog, "no longer a catalog")
        return gather_at_tips(configured)

    with pytest.raises(KnoticaError) as raised:
        applied(machine, gather=unstamping_under_the_lock)

    assert calls == 2
    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert "is not a catalog" in raised.value.message
    assert _message(machine.catalog).strip() == "no longer a catalog"
    assert {"note.md", "vaults/alpha/vault.md"} <= set(_tracked(machine.catalog))
    assert _status(machine.catalog) == ""


def test_a_merge_begun_while_the_apply_waits_is_refused_and_left_in_progress(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page_committed_in(machine.vaults["alpha"])

    def merge_stopped() -> None:
        default = VaultVcs(machine.catalog).default_branch()
        for branch, text in (("theirs", "Theirs.\n"), (default, "Ours.\n")):
            run_git(
                machine.catalog, "checkout", "-q", *(("-b",) if branch == "theirs" else ()), branch
            )
            (machine.catalog / "SCHEMA.md").write_text(text, encoding="utf-8")
            run_git(machine.catalog, "commit", "-q", "-am", f"{branch} writes the schema")
        with pytest.raises(RuntimeError):
            run_git(machine.catalog, "merge", "-q", "theirs")

    _between_the_look_and_the_lock(monkeypatch, merge_stopped)
    with pytest.raises(KnoticaError) as raised:
        applied(machine)

    assert raised.value.code is ErrorCode.GIT_ERROR
    assert raised.value.message == (
        f"Building the catalog failed because a merge is in progress in {CATALOG}."
    )
    assert VaultVcs(machine.catalog).is_merge_in_progress()
    assert _message(machine.catalog).strip().endswith("writes the schema")


# --- who may build, and a vault named as the slot -------------------------------------------


def test_a_loop_policy_principal_builds_a_listing_holding_a_vault_named_root(
    machine: Machine, vault_seed: Path
) -> None:
    root_vault = knowledge_vault(vault_seed, machine.root / "elsewhere", "root")
    machine.register(machine.catalog, {**machine.vaults, "root": root_vault})

    answered = applied(machine, BUILDER)

    assert answered.committed and answered.plan.changes.added == ("root",)
    assert "Knotica-Surface: loop" in _message(machine.catalog)
    assert "vaults/root/vault.md" in _tracked(machine.catalog)
