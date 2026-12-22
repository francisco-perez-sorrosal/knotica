"""The catalog's first commit: its folder, its one commit, and the log entry's one text.

A catalog's folder is made once, whole and committed, before any transaction can touch it (a
transaction on a folder with no commit fails on git's own error). The first commit holds the
rendered pages, the stamp, the constitution, the ignore line for the lock folder, the format
record of the build that made it, and a log of one dated entry in the form a transaction appends.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from knotica.core import transaction, vault_scaffold
from knotica.core.catalog.listing import (
    Chartered,
    ListedTopic,
    Listing,
    ReadVault,
    Uncharted,
    folder_of,
)
from knotica.core.catalog.render import render
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction, log_with_entry
from knotica.core.vault_scaffold import scaffold_catalog
from knotica.core.writer_floor import FLOOR_PATH
from knotica.store import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

PERSON = Principal("human", "owner", "cli")
BUILD = TransactionOperation.CATALOG_BUILD
LOCK_TIMEOUT = 5.0


def _listing() -> Listing:
    chartered = Chartered("subject", "Orchids and their care", ("orchid care",), ())
    topic = ListedTopic("care", folder_of("care"), None, "Watering", ("watering",), ())
    alpha = ReadVault("alpha", folder_of("alpha"), chartered, None, "c0ffee", (topic,))
    beta = ReadVault("beta", folder_of("beta"), Uncharted("absent"), None, "c0ffee", ())
    listing = Listing.of([alpha, beta])
    assert isinstance(listing, Listing)
    return listing


def _files() -> dict[str, str]:
    return render(_listing())


def _tracked(folder: Path) -> set[str]:
    return set(run_git(folder, "ls-files").split("\n")) - {""}


class _FixedClock(datetime):
    """``datetime`` whose ``now`` is a fixed day, so no test reads the wall clock."""

    @classmethod
    def now(cls, tz: object = None) -> _FixedClock:  # type: ignore[override]
        return cls(2026, 12, 19, 8, 30, tzinfo=UTC)


@pytest.fixture
def fixed_day(monkeypatch: pytest.MonkeyPatch) -> datetime:
    """Both writers of a log entry read the same fixed day."""
    monkeypatch.setattr(transaction, "datetime", _FixedClock)
    monkeypatch.setattr(vault_scaffold, "datetime", _FixedClock)
    return _FixedClock.now()


def test_the_first_commit_holds_the_rendered_files_the_floor_and_the_log_and_nothing_else(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "catalog"
    files = _files()

    scaffold_catalog(folder, files, PERSON, 2)

    assert _tracked(folder) == set(files) | {FLOOR_PATH, "log.md"}
    assert {path: (folder / path).read_text(encoding="utf-8") for path in files} == files
    assert run_git(folder, "show", "--name-only", "--format=", "HEAD").split() == sorted(
        _tracked(folder)
    )
    assert git_commit_count(folder) == 1


def test_the_commit_names_the_build_the_person_and_the_listing_size(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"

    sha = scaffold_catalog(folder, _files(), PERSON, 2)

    assert sha == git_head_sha(folder)
    subject, _, trailers = run_git(folder, "log", "-1", "--format=%s%n%n%b").partition("\n\n")
    assert subject == "knotica(catalog_build): root — build lists 2 vaults"
    recorded = read_trailer_block(trailers)
    assert recorded is not None
    assert (recorded.principal, recorded.operation) == (PERSON, BUILD)


def test_the_format_record_is_this_builds_level(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"

    scaffold_catalog(folder, _files(), PERSON, 2)

    record = json.loads(run_git(folder, "show", f"HEAD:{FLOOR_PATH}"))
    assert set(record) == {"writer_floor"}


def test_the_first_log_entry_is_the_one_a_transaction_would_append(
    tmp_path: Path, fixed_day: datetime
) -> None:
    folder = tmp_path / "catalog"
    files = _files()

    scaffold_catalog(folder, files, PERSON, 2)

    assert (folder / "log.md").read_text(encoding="utf-8") == log_with_entry(
        "# Log\n", BUILD, "root", "build lists 2 vaults", tuple(sorted(files)), on=fixed_day
    )


def test_the_log_holds_one_dated_entry_naming_the_build(
    tmp_path: Path, fixed_day: datetime
) -> None:
    folder = tmp_path / "catalog"

    scaffold_catalog(folder, _files(), PERSON, 2)

    log = (folder / "log.md").read_text(encoding="utf-8")
    assert log.startswith("# Log\n")
    assert log.count("## ") == 1
    assert "## 2026-12-19" in log
    assert "catalog_build · root — build lists 2 vaults" in log


def test_a_transaction_appends_the_text_the_shared_function_renders(
    tmp_path: Path, fixed_day: datetime
) -> None:
    folder = tmp_path / "catalog"
    scaffold_catalog(folder, _files(), PERSON, 2)
    before = (folder / "log.md").read_text(encoding="utf-8")

    with VaultTransaction(
        LocalFSStore(folder), folder, BUILD, "root", "build lists 3 vaults", principal=PERSON
    ) as built:
        built.write("vaults/gamma/vault.md", "# gamma\n")

    assert (folder / "log.md").read_text(encoding="utf-8") == log_with_entry(
        before, BUILD, "root", "build lists 3 vaults", ("vaults/gamma/vault.md",), on=fixed_day
    )


def test_the_folder_is_clean_after_the_commit_and_after_a_lock_is_taken_and_released(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "catalog"
    scaffold_catalog(folder, _files(), PERSON, 2)
    assert git_status_porcelain(folder) == ""

    with vault_lock(folder, timeout=LOCK_TIMEOUT):
        pass

    assert git_status_porcelain(folder) == ""


def test_a_folder_that_holds_files_is_refused_and_left_as_it_was(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"
    folder.mkdir()
    (folder / "mine.txt").write_text("a person's file", encoding="utf-8")

    with pytest.raises(KnoticaError) as refusal:
        scaffold_catalog(folder, _files(), PERSON, 2)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT
    assert str(folder) in refusal.value.message
    assert sorted(path.name for path in folder.iterdir()) == ["mine.txt"]
    assert (folder / "mine.txt").read_text(encoding="utf-8") == "a person's file"


def test_an_existing_empty_folder_is_accepted(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"
    folder.mkdir()

    scaffold_catalog(folder, _files(), PERSON, 2)

    assert git_commit_count(folder) == 1


def test_a_folder_below_a_missing_parent_is_made_with_its_parent(tmp_path: Path) -> None:
    folder = tmp_path / "machine" / "catalog"

    scaffold_catalog(folder, _files(), PERSON, 2)

    assert git_commit_count(folder) == 1


def _failing_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the bootstrap's commit fail after the repository exists and the files are written."""
    real_git = vault_scaffold._git

    def failing(path: Path, *args: str, check: bool = True) -> object:
        if "commit" in args:
            raise KnoticaError(code=ErrorCode.GIT_ERROR, message="the commit failed")
        return real_git(path, *args, check=check)

    monkeypatch.setattr(vault_scaffold, "_git", failing)


def test_a_failure_after_git_init_leaves_no_folder_the_call_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "catalog"
    _failing_commit(monkeypatch)

    with pytest.raises(KnoticaError) as failure:
        scaffold_catalog(folder, _files(), PERSON, 2)

    assert failure.value.code is ErrorCode.GIT_ERROR
    assert not folder.exists()


def test_a_failure_in_an_existing_empty_folder_leaves_it_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "catalog"
    folder.mkdir()
    _failing_commit(monkeypatch)

    with pytest.raises(KnoticaError):
        scaffold_catalog(folder, _files(), PERSON, 2)

    assert list(folder.iterdir()) == []


def test_a_machine_with_no_git_identity_still_commits_as_knotica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("EMAIL", "")
    folder = tmp_path / "catalog"

    scaffold_catalog(folder, _files(), PERSON, 2)

    assert run_git(folder, "log", "-1", "--format=%an").strip() == "knotica"


def _no_git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("EMAIL", "")


def test_on_a_machine_with_no_git_identity_a_later_build_commits_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_git_identity(monkeypatch)
    folder = tmp_path / "catalog"
    scaffold_catalog(folder, _files(), PERSON, 2)

    with VaultTransaction(
        LocalFSStore(folder), folder, BUILD, "root", "build lists 3 vaults", principal=PERSON
    ) as built:
        built.write("vaults/gamma/vault.md", "# gamma\n")

    assert built.result.changed
    assert run_git(folder, "log", "-1", "--format=%an").strip() == "knotica"


def test_a_machine_with_a_git_identity_keeps_it_for_the_catalogs_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_git_identity(monkeypatch)
    machine = tmp_path / "gitconfig"
    machine.write_text("[user]\n\tname = Ada\n\temail = ada@example.invalid\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(machine))
    folder = tmp_path / "catalog"

    scaffold_catalog(folder, _files(), PERSON, 2)

    assert run_git(folder, "log", "-1", "--format=%an").strip() == "Ada"
    assert "user.email" not in run_git(folder, "config", "--local", "--list")


@pytest.mark.parametrize("own", ["log.md", FLOOR_PATH])
def test_the_files_given_never_name_the_two_the_scaffold_writes_itself(
    tmp_path: Path, own: str
) -> None:
    folder = tmp_path / "catalog"

    with pytest.raises(ValueError, match=own):
        scaffold_catalog(folder, {**_files(), own: "given"}, PERSON, 2)

    assert not folder.exists()


def test_a_build_of_the_same_content_makes_no_commit_on_the_result(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"
    files = _files()
    head = scaffold_catalog(folder, files, PERSON, 2)

    with VaultTransaction(
        LocalFSStore(folder), folder, BUILD, "root", "build lists 2 vaults", principal=PERSON
    ) as rebuild:
        for path, text in files.items():
            rebuild.write(path, text)

    assert rebuild.result.changed is False
    assert git_head_sha(folder) == head
    assert git_commit_count(folder) == 1
    assert git_status_porcelain(folder) == ""


def test_a_second_call_on_the_made_folder_is_refused_and_makes_no_commit(tmp_path: Path) -> None:
    folder = tmp_path / "catalog"
    head = scaffold_catalog(folder, _files(), PERSON, 2)

    with pytest.raises(KnoticaError) as refusal:
        scaffold_catalog(folder, _files(), PERSON, 2)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT
    assert git_head_sha(folder) == head
