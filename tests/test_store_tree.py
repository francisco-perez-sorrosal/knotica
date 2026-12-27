"""The read-only store over a tree: a commit read through the contract of a vault on disk.

What both stores can hold they answer alike, down to every lint finding. They differ on purpose
where a tree cannot say: a link leads nowhere, bytes that are no text are no page, and nothing
is ever written.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path, PurePosixPath

import pytest

from knotica.core.lint import LintCheck, lint_vault
from knotica.core.links import iter_page_paths
from knotica.store import LocalFSStore, PathOutsideVaultError, VaultStore
from knotica.store.tree import Opaque, TreeStore

FILES = {
    "SCHEMA.md": "root\n",
    "topic/a.md": "one\r\ntwo\rthree\n",
    "topic/concepts/b.md": "b, caf\u00e9\n",
    "topic/concepts/B.md.d/c.txt": "c\n",
    "sources/topic/rivera2021tides.md": "said\n",
}


def on_disk(root: Path, files: dict[str, str]) -> LocalFSStore:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(text.encode())
    return LocalFSStore(root)


def tree_of(root: Path) -> TreeStore:
    """The tree a commit of everything under ``root`` would hold."""
    files: dict[str, str | Opaque] = {}
    for file in root.rglob("*"):
        path = file.relative_to(root).as_posix()
        if path.startswith(".git/") or (file.is_dir() and not file.is_symlink()):
            continue
        files[path] = Opaque.LINK if file.is_symlink() else file.read_bytes().decode()
    return TreeStore(files)


@pytest.fixture
def stores(tmp_path: Path) -> tuple[VaultStore, VaultStore]:
    return on_disk(tmp_path, FILES), TreeStore(FILES)


def answered(ask: Callable[[], object]) -> object:
    """What a call returns, or the type of what it raises."""
    try:
        return ask()
    except (OSError, ValueError) as error:
        return type(error)


@pytest.mark.parametrize(
    "path",
    [
        "",
        ".",
        "SCHEMA.md",
        "topic",
        "topic/",
        "topic/a.md",
        "./topic//a.md",
        "topic/concepts/../a.md",
        "topic/missing/../a.md",
        "topic/concepts",
        "topic/concepts/b.md",
        "topic/missing.md",
        "missing/a.md",
        "topic/a.md/below",
        "../outside.md",
        "topic/../../outside.md",
        "/etc/passwd",
        PurePosixPath("topic/a.md"),
    ],
)
@pytest.mark.parametrize(
    "ask", ["read_text", "read_text_as_stored", "exists", "list_dir", "is_linked", "location"]
)
def test_every_read_answers_as_the_store_on_disk_does(
    stores: tuple[VaultStore, VaultStore], ask: str, path: str | PurePosixPath
) -> None:
    local, tree = stores

    assert answered(lambda: getattr(tree, ask)(path)) == answered(lambda: getattr(local, ask)(path))


def test_line_ends_are_read_as_line_feeds_and_kept_when_asked_as_stored() -> None:
    tree = TreeStore(FILES)

    assert tree.read_text("topic/a.md") == "one\ntwo\nthree\n"
    assert tree.read_text_as_stored("topic/a.md") == "one\r\ntwo\rthree\n"


def test_an_empty_tree_has_a_root_with_nothing_in_it() -> None:
    assert TreeStore({}).list_dir() == []
    assert TreeStore({}).exists("")


@pytest.mark.parametrize("opaque", list(Opaque))
def test_an_entry_with_no_text_stands_there_and_reads_as_no_file(opaque: Opaque) -> None:
    tree = TreeStore({"topic/a.md": opaque})

    assert tree.exists("topic/a.md")
    with pytest.raises(IsADirectoryError, match="topic/a.md"):
        tree.read_text("topic/a.md")
    with pytest.raises(IsADirectoryError, match="topic/a.md"):
        tree.read_text_as_stored("topic/a.md")


def test_a_text_that_spells_what_an_entry_is_stays_a_text() -> None:
    assert TreeStore({"a.md": "a link"}).read_text("a.md") == "a link"
    assert "a link" not in list(Opaque)


def test_a_page_walk_lists_an_entry_with_no_text_and_enters_no_link() -> None:
    tree = TreeStore({"topic/a.md": Opaque.LINK, "topic/more": Opaque.LINK, "topic/z.md": "z"})

    assert list(iter_page_paths(tree)) == ["topic/a.md", "topic/z.md"]
    with pytest.raises(NotADirectoryError):
        tree.list_dir("topic/more")


def test_a_link_is_told_and_what_lies_behind_it_is_not() -> None:
    tree = TreeStore({"topic/more": Opaque.LINK, "topic/a.md": "a"})

    assert tree.is_linked("topic/more") and tree.is_linked("topic/more/page.md")
    assert not tree.is_linked("topic/a.md")
    assert not tree.exists("topic/more/page.md")
    with pytest.raises(OSError, match="topic/more"):
        tree.location("topic/more/page.md")


def test_nothing_is_written_or_deleted() -> None:
    tree = TreeStore(FILES)

    with pytest.raises(OSError, match="read-only"):
        tree.write_text_atomic("topic/a.md", "other")
    with pytest.raises(OSError, match="read-only"):
        tree.delete("topic/a.md")
    with pytest.raises(PathOutsideVaultError):
        tree.write_text_atomic("../a.md", "other")
    assert tree.read_text_as_stored("topic/a.md") == FILES["topic/a.md"]


def test_the_tree_is_what_it_was_built_from_whatever_becomes_of_that() -> None:
    files: dict[str, str | Opaque] = {"a.md": "a"}
    tree = TreeStore(files)

    files["b.md"] = "b"

    assert tree.list_dir() == ["a.md"]


def _with_faults(vault: Path) -> None:
    page = "---\ntype: concept\ntopic: agentic-systems\nsources: [ghost1999none]\n---\n"
    for path, text in {
        "agentic-systems/faulty.md": f"{page}See [[no-such-page]], [[SCHEMA]], [[.knotica/x]].\n",
        "agentic-systems/deep/er/bare.md": "No frontmatter, and\r\n[[agentic-systems/faulty]].\n",
        "agentic-systems/broken.md": "---\nnot an entry\n---\n",
        "second/only.md": "[[agentic-systems/deep/er/bare]] and [[agentic-systems/gone]]\n",
        "prompts/x.md": "a reserved name\n",
        "log.md": "# Log\n\n## [2026-11-20] write_page | second | a page\n- second/gone.md\n",
    }.items():
        (vault / path).parent.mkdir(parents=True, exist_ok=True)
        (vault / path).write_bytes(text.encode())


@pytest.mark.parametrize("topic", ["", "agentic-systems", "second"])
def test_lint_finds_the_same_through_both_stores(template_vault: Path, topic: str) -> None:
    _with_faults(template_vault)
    found = lint_vault(LocalFSStore(template_vault), topic)

    assert {LintCheck.LINK_UNRESOLVED, LintCheck.PAGE_ORPHANED} & {one.check for one in found}
    assert lint_vault(tree_of(template_vault), topic) == found
