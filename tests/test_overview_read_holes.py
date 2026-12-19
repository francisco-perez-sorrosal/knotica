"""The overview's reader of the vaults: what is a hole, what a call leaves alone, what it never uses.

``read_overview`` reads the catalog once and each vault by itself. A vault with a problem is a
hole and nothing of it is read; otherwise three guards, each over the same ``READ_FAILURES``,
decide what a failure of reading costs: the vault's listing (the vault is a hole), the vault's
history (its times are unavailable and everything else is read), and each topic (the topic is a
hole). A failure that is not a failure of reading, a ``TypeError``, fails the call. A vault that
cannot be read hides no other, and no path or text of a failure reaches the answer. Fixture
vaults and the configuration are real; each injected failure replaces one reader the module calls.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git
from test_overview_read import (
    TOPIC,
    _overview,
    _record,
    _write_metrics,
    two_vaults,
    write_config,
)

from knotica.core import overview_read
from knotica.core.config import VaultProblem
from knotica.core.last_activity import ActivityUnavailable
from knotica.core.overview import (
    Managed,
    TopicHole,
    TopicRead,
    VaultHole,
    VaultRead,
    render_overview,
)
from knotica.core.overview_read import read_overview
from knotica.core.vcs import GitError

#: A root the process may search but not list: the catalog reads it as unreadable.
NOT_LISTABLE = 0o300
#: A folder the process may not open: the topic listing names it ``Unlistable``.
NOT_OPENABLE = 0o000
#: What a failure carries that must never reach the answer: a path and the system's own text.
SECRET = "/secret/place"
FAILURES: list[BaseException] = [
    PermissionError(13, f"Permission denied: {SECRET}"),
    GitError(f"git failed in {SECRET}"),
]
FAILURE_IDS = ["os-error", "git-error"]

#: What a module that starts a process, takes a lock, reads the home folder or makes a temporary
#: folder would import or call; the reader may name none of them but the one exception type.
_FORBIDDEN_IMPORTS = {"tempfile", "fcntl", "knotica.core.lock", "knotica.core.transaction"}
_FORBIDDEN_CALLS = {"home", "expanduser", "mkdtemp", "mkstemp", "TemporaryDirectory", "flock"}
_SUBPROCESS_NAMES_ALLOWED = {"TimeoutExpired"}


# --- what a call leaves alone, and what the module never uses -----------------------------------


def _footprint(vault: Path) -> tuple[dict[str, str], str, str]:
    """Every file's digest (git's own included), the head, and what git calls changed.

    Git is asked first: ``status`` refreshes the index, and the digests must see that settled.
    """
    head = run_git(vault, "rev-parse", "HEAD")
    changed = run_git(vault, "status", "--porcelain")
    files = {
        str(path.relative_to(vault)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file()
    }
    return files, head, changed


def test_a_call_writes_nothing_and_takes_no_lock(
    tmp_path: Path, template_vault: Path, vault_seed: Path
) -> None:
    config = two_vaults(tmp_path, template_vault, vault_seed, default="alpha")
    before = _footprint(template_vault)

    _overview(config)

    assert _footprint(template_vault) == before
    assert not (template_vault / ".knotica" / "locks").exists()


def test_nothing_is_kept_between_calls(tmp_path: Path, template_vault: Path) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    first = render_overview(_overview(config))
    assert render_overview(_overview(config)) == first

    _write_metrics(template_vault, [_record(1, scalar=0.4)])

    assert render_overview(_overview(config)) != first


def test_the_module_adds_no_process_lock_home_or_temporary_directory_use() -> None:
    tree = ast.parse(Path(overview_read.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    from_subprocess = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "subprocess"
    }

    assert imported.isdisjoint(_FORBIDDEN_IMPORTS)
    assert called.isdisjoint(_FORBIDDEN_CALLS)
    assert from_subprocess <= _SUBPROCESS_NAMES_ALLOWED


# --- the holes: a vault with a problem, a folder that cannot be listed ------------------------


@pytest.fixture
def held() -> Iterator[Callable[[Path, int], None]]:
    """Hold a path at a mode for the test; its permissions are given back at the end."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("permissions do not bind for the superuser")
    before: list[tuple[Path, int]] = []

    def hold(path: Path, mode: int) -> None:
        before.append((path, path.stat().st_mode & 0o777))
        path.chmod(mode)

    yield hold
    for path, mode in reversed(before):
        path.chmod(mode)


def _a_vault_with(
    problem: VaultProblem, tmp_path: Path, vault_seed: Path, hold: Callable[[Path, int], None]
) -> Path | None:
    """The path a configuration gives a vault whose first problem is ``problem``."""
    root = tmp_path / "broken-vault"
    if problem is VaultProblem.NO_PATH:
        return None
    if problem is VaultProblem.NOT_GIT:
        root.mkdir()
    if problem is VaultProblem.NOT_VAULT:
        (root / ".git").mkdir(parents=True)
    if problem is VaultProblem.UNREADABLE:
        shutil.copytree(vault_seed, root)
        hold(root, NOT_LISTABLE)
    return root


def _fail_if_called(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    for name in names:
        _raising(monkeypatch, name, AssertionError(f"{name} must not be called"))


def _raising(monkeypatch: pytest.MonkeyPatch, name: str, failure: BaseException) -> None:
    def fail(*_args: object, **_kwargs: object) -> object:
        raise failure

    monkeypatch.setattr(overview_read, name, fail)


def _raising_for(
    monkeypatch: pytest.MonkeyPatch, name: str, vault: Path, failure: BaseException
) -> None:
    """Make the reader ``name`` raise for ``vault`` and work as it does for any other."""
    original: Callable[..., Any] = getattr(overview_read, name)

    def reader(subject: Any, *args: Any, **kwargs: Any) -> Any:
        root = subject if isinstance(subject, Path) else subject.root
        if root.resolve() == vault.resolve():
            raise failure
        return original(subject, *args, **kwargs)

    monkeypatch.setattr(overview_read, name, reader)


@pytest.mark.parametrize("problem", list(VaultProblem), ids=lambda problem: problem.value)
def test_a_vault_with_a_problem_is_a_hole_with_its_reason_and_nothing_of_it_is_read(
    problem: VaultProblem,
    tmp_path: Path,
    vault_seed: Path,
    held: Callable[[Path, int], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _a_vault_with(problem, tmp_path, vault_seed, held)
    config = write_config(tmp_path, {"broken": root}, default="broken")
    _fail_if_called(
        monkeypatch,
        "LocalFSStore",
        "VaultVcs",
        "topic_listing",
        "fold_activity",
        "read_switches",
        "read_vault_history",
        "read_topic",
    )

    assert _overview(config).vaults == (VaultHole("broken", True, Managed.STANDALONE, problem),)


@pytest.mark.parametrize("problem", list(VaultProblem), ids=lambda problem: problem.value)
def test_a_hole_is_answered_with_its_name_and_reason_and_no_path(
    problem: VaultProblem, tmp_path: Path, vault_seed: Path, held: Callable[[Path, int], None]
) -> None:
    root = _a_vault_with(problem, tmp_path, vault_seed, held)
    config = write_config(tmp_path, {"broken": root}, default="")

    (answered,) = render_overview(_overview(config))["vaults"]  # type: ignore[misc]

    assert answered == {
        "name": "broken",
        "default": False,
        "managed": "standalone",
        "status": "unavailable",
        "reason": problem.value,
    }


@pytest.mark.parametrize("problem", list(VaultProblem), ids=lambda problem: problem.value)
def test_a_vault_that_cannot_be_read_hides_no_other(
    problem: VaultProblem,
    tmp_path: Path,
    template_vault: Path,
    vault_seed: Path,
    held: Callable[[Path, int], None],
) -> None:
    alone = write_config(tmp_path, {"alpha": template_vault}, default="alpha", file="alone.toml")
    config = write_config(
        tmp_path,
        {
            "alpha": template_vault,
            "beta": _a_vault_with(problem, tmp_path, vault_seed, held),
            "gamma": template_vault,
        },
        default="alpha",
    )

    first, second, third = _overview(config).vaults

    assert first == _overview(alone).vaults[0]
    assert isinstance(second, VaultHole)
    assert isinstance(third, VaultRead)
    assert [topic.name for topic in third.topics] == [TOPIC]


def test_a_topic_folder_the_process_cannot_list_is_a_hole_and_its_siblings_are_read(
    tmp_path: Path, template_vault: Path, held: Callable[[Path, int], None]
) -> None:
    locked = template_vault / "locked-topic"
    locked.mkdir()
    held(locked, NOT_OPENABLE)
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.topics[1] == TopicHole("locked-topic")
    assert isinstance(vault.topics[0], TopicRead)
    assert vault.topics[0].name == TOPIC


# --- the three guards --------------------------------------------------------------------------


@pytest.mark.parametrize("failure", FAILURES, ids=FAILURE_IDS)
@pytest.mark.parametrize("reader", ["LocalFSStore", "topic_listing"])
def test_a_reading_failure_of_the_vault_makes_it_a_hole_and_hides_no_other(
    tmp_path: Path,
    template_vault: Path,
    vault_seed: Path,
    monkeypatch: pytest.MonkeyPatch,
    reader: str,
    failure: BaseException,
) -> None:
    config = two_vaults(tmp_path, template_vault, vault_seed, default="alpha")
    _raising_for(monkeypatch, reader, template_vault, failure)

    first, second = _overview(config).vaults

    assert first == VaultHole("alpha", True, Managed.STANDALONE, VaultProblem.UNREADABLE)
    assert isinstance(second, VaultRead)


@pytest.mark.parametrize("failure", FAILURES, ids=FAILURE_IDS)
@pytest.mark.parametrize("reader", ["VaultVcs", "read_switches"])
def test_a_failure_of_the_history_leaves_its_times_unavailable_every_topic_off_and_the_rest_read(
    tmp_path: Path,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    reader: str,
    failure: BaseException,
) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    _raising_for(monkeypatch, reader, template_vault, failure)

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.last_activity == ActivityUnavailable()
    (topic,) = vault.topics
    assert isinstance(topic, TopicRead)
    assert topic.last_activity == ActivityUnavailable()
    assert topic.autonomy == "off"


@pytest.mark.parametrize("failure", FAILURES, ids=FAILURE_IDS)
def test_a_reading_failure_of_a_topic_makes_the_topic_a_hole_and_the_vault_is_read(
    tmp_path: Path,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    _raising_for(monkeypatch, "read_for_rewrite", template_vault, failure)

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.topics == (TopicHole(TOPIC),)


GUARDED_READERS = ["LocalFSStore", "topic_listing", "VaultVcs", "read_switches"]


@pytest.mark.parametrize("reader", [*GUARDED_READERS, "read_for_rewrite"])
@pytest.mark.parametrize("failure", FAILURES, ids=FAILURE_IDS)
def test_no_path_and_no_text_of_a_failure_reaches_the_answer_and_the_log_names_the_vault(
    tmp_path: Path,
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    reader: str,
    failure: BaseException,
) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    _raising_for(monkeypatch, reader, template_vault, failure)

    with caplog.at_level(logging.WARNING, logger=overview_read.__name__):
        answered = json.dumps(render_overview(_overview(config)))

    assert SECRET not in answered
    assert str(template_vault) not in answered
    (record,) = caplog.records
    assert "'alpha'" in record.getMessage()
    assert record.exc_info is not None
    assert record.exc_info[1] is failure


@pytest.mark.parametrize("reader", GUARDED_READERS)
def test_a_type_error_in_a_vault_reader_fails_the_call(
    tmp_path: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch, reader: str
) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    _raising(monkeypatch, reader, TypeError("a defect"))

    with pytest.raises(TypeError, match="a defect"):
        read_overview(config)


def test_a_damaged_git_directory_is_a_vault_read_with_its_history_unavailable(
    tmp_path: Path, template_vault: Path
) -> None:
    (template_vault / ".git" / "HEAD").write_text("not a reference\n", encoding="utf-8")
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.last_activity == ActivityUnavailable()
    (topic,) = vault.topics
    assert isinstance(topic, TopicRead)
    assert topic.name == TOPIC
