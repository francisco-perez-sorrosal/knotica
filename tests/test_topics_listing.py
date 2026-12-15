"""Behavioral spec for the topic listing that names a folder it cannot list.

``topic_directories`` answers "which topics does this vault hold?" and lets a
folder the process may not read stop the whole walk. A caller that reports on a
vault (rather than guarding it) needs the other answer: every topic it can see,
and a named marker in place of each one it cannot open. ``topic_listing`` is that
answer, built on the same predicate so the two never disagree about what counts
as a topic:

- **A readable vault lists exactly as ``topic_directories`` does**, names in the
  same order.
- **A folder the process may not list comes back as ``Unlistable(name)``** at its
  place in that order, and its siblings still list.
- **The vault's root is not a topic folder.** An ``OSError`` there propagates: the
  caller's vault guard owns it.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from knotica.core.topics import Unlistable, topic_directories, topic_listing
from knotica.store import LocalFSStore


@pytest.fixture
def store(tmp_path: Path) -> LocalFSStore:
    """An empty vault store rooted at a fresh temp directory."""
    return LocalFSStore(tmp_path)


@contextmanager
def _held_at(path: Path, mode: int) -> Iterator[Path]:
    """Hold ``path`` at ``mode`` for the test, then give its permissions back."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("permissions do not bind for the superuser")
    before = path.stat().st_mode & 0o777
    path.chmod(mode)
    try:
        yield path
    finally:
        path.chmod(before)


def _make_topics(root: Path, *names: str) -> None:
    for name in names:
        (root / name).mkdir()


def test_a_readable_vault_lists_the_names_topic_directories_returns_in_that_order(
    tmp_path: Path, store: LocalFSStore
) -> None:
    _make_topics(tmp_path, "physics", "biology", "chemistry")

    assert topic_listing(store) == topic_directories(store) == ["biology", "chemistry", "physics"]


def test_an_empty_vault_lists_nothing(store: LocalFSStore) -> None:
    assert topic_listing(store) == []


def test_hidden_reserved_and_file_entries_are_not_listed(
    tmp_path: Path, store: LocalFSStore
) -> None:
    _make_topics(tmp_path, "physics", ".knotica", "sources", "notes")
    (tmp_path / "loose.md").write_text("", encoding="utf-8")

    assert topic_listing(store) == topic_directories(store) == ["physics"]


def test_a_folder_the_process_may_not_list_comes_back_named_in_its_place(
    tmp_path: Path, store: LocalFSStore
) -> None:
    _make_topics(tmp_path, "alpha", "beta", "gamma")

    with _held_at(tmp_path / "beta", 0o000):
        listing = topic_listing(store)

    assert listing == ["alpha", Unlistable("beta"), "gamma"]


def test_the_siblings_of_an_unlistable_folder_still_list(
    tmp_path: Path, store: LocalFSStore
) -> None:
    _make_topics(tmp_path, "alpha", "beta")

    with _held_at(tmp_path / "alpha", 0o000):
        listing = topic_listing(store)

    assert listing[1] == "beta"


def test_more_than_one_unlistable_folder_is_named_each(tmp_path: Path, store: LocalFSStore) -> None:
    _make_topics(tmp_path, "alpha", "beta", "gamma")

    with _held_at(tmp_path / "alpha", 0o000), _held_at(tmp_path / "gamma", 0o000):
        listing = topic_listing(store)

    assert listing == [Unlistable("alpha"), "beta", Unlistable("gamma")]


def test_an_unlistable_marker_is_not_a_name_and_carries_the_folders_name() -> None:
    marker = Unlistable("beta")

    assert not isinstance(marker, str)
    assert marker.name == "beta"


def test_an_unlistable_marker_is_immutable() -> None:
    marker = Unlistable("beta")

    with pytest.raises(AttributeError):
        marker.name = "other"  # type: ignore[misc]


def test_an_unreadable_vault_root_propagates_its_error(tmp_path: Path, store: LocalFSStore) -> None:
    _make_topics(tmp_path, "alpha")

    with _held_at(tmp_path, 0o000), pytest.raises(PermissionError):
        topic_listing(store)


def test_a_vault_root_that_is_gone_propagates_its_error(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    store = LocalFSStore(vault)
    vault.rmdir()

    with pytest.raises(FileNotFoundError):
        topic_listing(store)


def test_topic_directories_still_lets_an_unlistable_folder_raise(
    tmp_path: Path, store: LocalFSStore
) -> None:
    _make_topics(tmp_path, "alpha", "beta")

    with _held_at(tmp_path / "beta", 0o000), pytest.raises(PermissionError):
        topic_directories(store)
