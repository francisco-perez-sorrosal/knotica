"""Behavioral contract tests for ``knotica.store``.

Covers three behavioral areas of the storage boundary:

1. **Protocol conformance** — every ``VaultStore`` backend must satisfy the same
   observable behaviors (round-trip, overwrite, exists lifecycle, listing,
   deletion, missing-path errors). The ``store`` fixture is parametrized over
   ``STORE_KINDS`` so any future backend joins the suite by adding one entry to
   the registry in ``_make_store``.
2. **Atomicity** — ``write_text_atomic`` must commit via a same-directory
   temp+rename: no partial content is ever observable at the target path, and a
   simulated crash at the commit point leaves the previous state fully intact.
   These tests intercept ``os.replace`` / ``os.rename`` (the standard commit
   spelling for temp+rename, including ``pathlib.Path.replace``).
3. **Path safety** — no operation may escape the vault root; traversal and
   absolute-path attempts are rejected and provably write nothing outside.

Production imports are deferred into fixtures/test bodies so collection
succeeds while the implementation is still in flight (expected-red until the
store module lands).
"""

import errno
import os
import threading
from pathlib import Path, PurePosixPath

import pytest

# ---------------------------------------------------------------------------
# Fixtures: parametrizable store construction
# ---------------------------------------------------------------------------

# Registry of VaultStore backends under conformance test. Future backends:
# append a kind here and add a construction branch in _make_store.
STORE_KINDS = ["local-fs"]


def _make_store(kind: str, root: Path):
    if kind == "local-fs":
        from knotica.store.local import LocalFSStore

        return LocalFSStore(root)
    raise ValueError(f"unknown store kind: {kind!r}")


@pytest.fixture
def vault_root(tmp_path: Path) -> Path:
    """A throwaway vault root, one level below tmp_path.

    The parent directory exists and is writable, so an unguarded traversal
    (``../…``) would *succeed* — keeping the path-safety assertions non-vacuous.
    """
    root = tmp_path / "vault"
    root.mkdir()
    return root


@pytest.fixture(params=STORE_KINDS)
def store(request, vault_root: Path):
    """Any VaultStore backend bound to a fresh vault root (conformance suite)."""
    return _make_store(request.param, vault_root)


@pytest.fixture
def local_store(vault_root: Path):
    """The filesystem backend specifically (atomicity-mechanism tests)."""
    from knotica.store.local import LocalFSStore

    return LocalFSStore(vault_root)


# ---------------------------------------------------------------------------
# Helpers: rename-commit interception
# ---------------------------------------------------------------------------


def _simulate_crash_at_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every rename-family commit fail, as if the process died mid-write.

    RuntimeError (not OSError) on purpose: shutil.move silently falls back to a
    non-atomic copy when rename raises OSError — a RuntimeError propagates
    through every spelling, so a copy-fallback cannot mask the injected crash.
    """

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated crash at the rename commit point")

    monkeypatch.setattr(os, "replace", _boom)
    monkeypatch.setattr(os, "rename", _boom)


def _record_renames(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Let renames proceed, recording (src, dst, full src content at call time)."""
    calls: list[dict] = []

    def _wrap(real):
        def _wrapper(src, dst, **kwargs):
            src_path = Path(os.fspath(src))
            content = None
            if src_path.is_file():
                content = src_path.read_text(encoding="utf-8")
            calls.append({"src": src_path, "dst": Path(os.fspath(dst)), "src_content": content})
            return real(src, dst, **kwargs)

        return _wrapper

    monkeypatch.setattr(os, "replace", _wrap(os.replace))
    monkeypatch.setattr(os, "rename", _wrap(os.rename))
    return calls


# ---------------------------------------------------------------------------
# Protocol conformance (any VaultStore backend)
# ---------------------------------------------------------------------------


def test_local_fs_store_satisfies_the_vault_store_protocol(vault_root: Path):
    from knotica.store import VaultStore
    from knotica.store.local import LocalFSStore

    impl = LocalFSStore(vault_root)
    for method in ("read_text", "write_text_atomic", "exists", "list_dir", "delete"):
        assert callable(getattr(impl, method, None)), f"missing protocol method: {method}"

    try:
        conforms = isinstance(impl, VaultStore)
    except TypeError:
        # Protocol is not runtime_checkable — the structural check above suffices.
        conforms = True
    assert conforms


def test_written_text_round_trips_through_read(store):
    text = "# Página\n\nRésumé of [[Agent Workflow Memory]] — naïve ✓ 🧠\n"

    store.write_text_atomic("page.md", text)

    assert store.read_text("page.md") == text


def test_overwriting_replaces_the_previous_content(store):
    store.write_text_atomic("page.md", "first version\n")

    store.write_text_atomic("page.md", "second version\n")

    assert store.read_text("page.md") == "second version\n"


def test_exists_tracks_the_write_and_delete_lifecycle(store):
    assert not store.exists("page.md")

    store.write_text_atomic("page.md", "alive\n")
    assert store.exists("page.md")

    store.delete("page.md")
    assert not store.exists("page.md")


def test_reading_a_missing_path_raises_file_not_found(store):
    with pytest.raises(FileNotFoundError):
        store.read_text("nowhere/absent.md")


def test_reading_a_folder_raises_is_a_directory(store):
    store.write_text_atomic("topic/page.md", "alive\n")

    with pytest.raises(IsADirectoryError):
        store.read_text("topic")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="the platform has no named pipes")
@pytest.mark.parametrize("through_a_link", [False, True], ids=["pipe", "link-to-a-pipe"])
def test_reading_a_pipe_is_refused_at_once_without_naming_the_machine(
    local_store, vault_root: Path, through_a_link: bool
):
    # Opening a pipe for reading waits for a writer for ever, so it must never be opened.
    os.mkfifo(vault_root / "pipe")
    if through_a_link:
        (vault_root / "alias").symlink_to("pipe")
    asked = "alias" if through_a_link else "pipe"
    outcome: list[BaseException] = []

    def read() -> None:
        try:
            local_store.read_text(asked)
        except BaseException as error:  # noqa: BLE001 - the thread reports whatever came
            outcome.append(error)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout=10)

    assert not reader.is_alive(), "reading a pipe waited for a writer"
    (error,) = outcome
    assert isinstance(error, OSError)
    assert f"not a regular file: {asked}" in str(error)
    assert str(vault_root) not in str(error)


def test_deleted_content_is_no_longer_readable(store):
    store.write_text_atomic("page.md", "soon gone\n")

    store.delete("page.md")

    with pytest.raises(FileNotFoundError):
        store.read_text("page.md")


def test_write_creates_missing_parent_directories(store):
    # The protocol exposes no mkdir: nested vault paths (sources/<topic>/<key>)
    # are only reachable if writes create their parents.
    store.write_text_atomic("sources/agentic-systems/wang2024awm.md", "provenance\n")

    assert store.read_text("sources/agentic-systems/wang2024awm.md") == "provenance\n"


def test_list_dir_reports_the_written_entries(store):
    store.write_text_atomic("notes/alpha.md", "a\n")
    store.write_text_atomic("notes/beta.md", "b\n")

    entries = store.list_dir("notes")

    # Backends may return names, relative paths, or Path objects — normalize to
    # final path components before asserting membership.
    names = {Path(os.fspath(entry)).name for entry in entries}
    assert {"alpha.md", "beta.md"} <= names


# ---------------------------------------------------------------------------
# Atomicity: temp+rename semantics (filesystem backend)
# ---------------------------------------------------------------------------


def test_interrupted_overwrite_preserves_the_previous_content(
    local_store, vault_root: Path, monkeypatch: pytest.MonkeyPatch
):
    local_store.write_text_atomic("page.md", "v1: the committed original\n")

    _simulate_crash_at_commit(monkeypatch)
    with pytest.raises(Exception):
        local_store.write_text_atomic("page.md", "v2: must never land\n")

    surviving = (vault_root / "page.md").read_text(encoding="utf-8")
    assert surviving == "v1: the committed original\n", (
        "a crash at the commit point exposed partial/new content at the target"
    )


def test_interrupted_new_file_write_leaves_no_file_behind(
    local_store, vault_root: Path, monkeypatch: pytest.MonkeyPatch
):
    _simulate_crash_at_commit(monkeypatch)

    with pytest.raises(Exception):
        local_store.write_text_atomic("fresh.md", "never committed\n")

    assert not (vault_root / "fresh.md").exists()


def test_commit_is_a_same_directory_rename_carrying_the_full_content(
    local_store, vault_root: Path, monkeypatch: pytest.MonkeyPatch
):
    text = "complete body\nline two\n"
    target = vault_root / "page.md"
    renames = _record_renames(monkeypatch)

    local_store.write_text_atomic("page.md", text)

    commits = [call for call in renames if call["dst"] == target]
    assert commits, (
        f"no rename targeted {target} — the write did not commit via temp+rename; "
        f"observed renames: {renames}"
    )
    commit = commits[-1]
    # Same-directory rename: the guarantee that the move is a single-filesystem
    # atomic operation (a cross-directory temp can silently degrade to a copy).
    assert commit["src"].parent == target.parent
    # The temp file already carried the complete content at the commit point —
    # readers can never observe a partially written target.
    assert commit["src_content"] == text
    assert target.read_text(encoding="utf-8") == text


def test_successful_write_leaves_only_the_target_in_its_directory(local_store, vault_root: Path):
    local_store.write_text_atomic("notes/solo.md", "content\n")

    leftovers = sorted(p.name for p in (vault_root / "notes").iterdir())
    assert leftovers == ["solo.md"], f"stray temp artifacts left beside the target: {leftovers}"


# ---------------------------------------------------------------------------
# Path safety: nothing escapes the vault root (any backend)
# ---------------------------------------------------------------------------


def test_write_escaping_the_vault_root_is_rejected(store, vault_root: Path):
    escaped = vault_root.parent / "escaped.md"

    with pytest.raises(Exception):
        store.write_text_atomic("../escaped.md", "outside the vault\n")

    assert not escaped.exists(), "a traversal write escaped the vault root"


def test_write_via_nested_traversal_is_rejected(store, vault_root: Path):
    escaped = vault_root.parent / "escaped-nested.md"

    with pytest.raises(Exception):
        store.write_text_atomic("notes/../../escaped-nested.md", "outside via nesting\n")

    assert not escaped.exists(), "a nested traversal write escaped the vault root"


def test_absolute_path_outside_the_vault_is_rejected(store, vault_root: Path):
    outside = vault_root.parent / "absolute-target.md"

    with pytest.raises(Exception):
        store.write_text_atomic(str(outside), "absolute escape\n")

    assert not outside.exists(), "an absolute-path write escaped the vault root"


def test_delete_escaping_the_vault_root_is_rejected(store, vault_root: Path):
    victim = vault_root.parent / "victim.md"
    victim.write_text("must survive\n", encoding="utf-8")

    with pytest.raises(Exception):
        store.delete("../victim.md")

    assert victim.read_text(encoding="utf-8") == "must survive\n"


def test_read_escaping_the_vault_root_is_rejected(store, vault_root: Path):
    secret = vault_root.parent / "secret.md"
    secret.write_text("outside content\n", encoding="utf-8")

    with pytest.raises(Exception):
        store.read_text("../secret.md")


# ---------------------------------------------------------------------------
# Links: nothing is written or deleted through a symbolic link below the root
# ---------------------------------------------------------------------------
#
# A path the store writes or deletes is refused when it, or a folder on the way to it
# below the vault's root, is a symbolic link: through a link a page's name would alias
# any other file of the vault. Reads are unchanged. The root itself may be reached
# through a link.

RECORD_BODY = '{"band": "in use"}\n'


def _a_record_and_a_link_to_it(vault_root: Path) -> Path:
    record = vault_root / "topic" / ".knotica" / "loop-state.json"
    record.parent.mkdir(parents=True)
    record.write_text(RECORD_BODY, encoding="utf-8")
    (vault_root / "topic" / "handy.md").symlink_to(".knotica/loop-state.json")
    return record


def _entries_under(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


def test_a_write_to_a_link_is_refused_and_the_linked_file_is_unchanged(store, vault_root: Path):
    from knotica.store import PathOutsideVaultError

    record = _a_record_and_a_link_to_it(vault_root)
    before = _entries_under(vault_root)

    with pytest.raises(PathOutsideVaultError, match=r"topic/handy\.md.*symbolic link"):
        store.write_text_atomic("topic/handy.md", "# a page\n")

    assert record.read_text(encoding="utf-8") == RECORD_BODY
    assert _entries_under(vault_root) == before, "a refused write left a file behind"


def test_a_write_through_a_linked_folder_is_refused(store, vault_root: Path):
    from knotica.store import PathOutsideVaultError

    record = _a_record_and_a_link_to_it(vault_root)
    (vault_root / "alias").symlink_to("topic/.knotica")
    before = _entries_under(vault_root)

    with pytest.raises(PathOutsideVaultError, match=r"alias.*symbolic link"):
        store.write_text_atomic("alias/loop-state.json", "{}\n")

    assert record.read_text(encoding="utf-8") == RECORD_BODY
    assert _entries_under(vault_root) == before


def test_a_write_to_a_dangling_link_is_refused_and_creates_nothing(store, vault_root: Path):
    from knotica.store import PathOutsideVaultError

    (vault_root / "dangling.md").symlink_to("nowhere/page.md")

    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        store.write_text_atomic("dangling.md", "# a page\n")

    assert not (vault_root / "nowhere").exists()
    assert _entries_under(vault_root) == ["dangling.md"]


def test_a_delete_of_a_link_is_refused_and_both_link_and_file_remain(store, vault_root: Path):
    from knotica.store import PathOutsideVaultError

    record = _a_record_and_a_link_to_it(vault_root)

    with pytest.raises(PathOutsideVaultError, match=r"topic/handy\.md.*symbolic link"):
        store.delete("topic/handy.md")

    assert (vault_root / "topic" / "handy.md").is_symlink()
    assert record.read_text(encoding="utf-8") == RECORD_BODY


def test_a_delete_through_a_linked_folder_is_refused(store, vault_root: Path):
    from knotica.store import PathOutsideVaultError

    record = _a_record_and_a_link_to_it(vault_root)
    (vault_root / "alias").symlink_to("topic/.knotica")

    with pytest.raises(PathOutsideVaultError, match=r"alias.*symbolic link"):
        store.delete("alias/loop-state.json")

    assert record.read_text(encoding="utf-8") == RECORD_BODY


def test_a_read_through_a_link_is_unchanged(store, vault_root: Path):
    _a_record_and_a_link_to_it(vault_root)

    assert store.read_text("topic/handy.md") == RECORD_BODY


def test_a_vault_whose_root_is_reached_through_a_link_is_written_and_deleted(tmp_path: Path):
    from knotica.store.local import LocalFSStore

    real = tmp_path / "real-vault"
    real.mkdir()
    (tmp_path / "linked-vault").symlink_to(real)
    store = LocalFSStore(tmp_path / "linked-vault")

    store.write_text_atomic("topic/page.md", "# a page\n")
    written = (real / "topic" / "page.md").read_text(encoding="utf-8")
    store.delete("topic/page.md")

    assert written == "# a page\n"
    assert not (real / "topic" / "page.md").exists()


# ---------------------------------------------------------------------------
# A '..' segment: refused by a write or a delete, wherever it leads
# ---------------------------------------------------------------------------
#
# The walk that finds a link checks each segment as written. Through a folder that does
# not exist, ``missing/..`` names no location the filesystem can check, while the
# resolution folds it away and follows whatever stands beyond it. A path spelled with no
# ``..`` has every prefix a real location, so the store refuses the segment outright.

THROUGH_A_MISSING_FOLDER = [
    pytest.param("topic/missing/../handy.md", id="to-a-linked-file"),
    pytest.param("topic/missing/../linkdir/loop-state.json", id="through-a-linked-folder"),
]
SPELLED_WITHOUT_DOTDOT = [
    pytest.param("topic/./handy.md", id="dot-segment"),
    pytest.param("topic//handy.md", id="doubled-separator"),
    pytest.param("topic/./linkdir//loop-state.json", id="dot-and-doubled-through-a-folder"),
]


def _a_record_a_link_to_it_and_a_linked_folder(vault_root: Path) -> Path:
    record = _a_record_and_a_link_to_it(vault_root)
    (vault_root / "topic" / "linkdir").symlink_to(".knotica")
    return record


@pytest.mark.parametrize("path", THROUGH_A_MISSING_FOLDER)
def test_a_write_reaching_a_link_through_a_missing_folder_is_refused(
    store, vault_root: Path, path: str
):
    from knotica.store import PathOutsideVaultError

    record = _a_record_a_link_to_it_and_a_linked_folder(vault_root)
    before = _entries_under(vault_root)

    with pytest.raises(PathOutsideVaultError, match=r"missing/\.\..*'\.\.' segment"):
        store.write_text_atomic(path, "{}\n")

    assert record.read_text(encoding="utf-8") == RECORD_BODY
    assert _entries_under(vault_root) == before, "a refused write created something"


@pytest.mark.parametrize("path", THROUGH_A_MISSING_FOLDER)
def test_a_delete_reaching_a_link_through_a_missing_folder_is_refused(
    store, vault_root: Path, path: str
):
    from knotica.store import PathOutsideVaultError

    record = _a_record_a_link_to_it_and_a_linked_folder(vault_root)
    before = _entries_under(vault_root)

    with pytest.raises(PathOutsideVaultError, match=r"missing/\.\..*'\.\.' segment"):
        store.delete(path)

    assert record.read_text(encoding="utf-8") == RECORD_BODY
    assert _entries_under(vault_root) == before, "a refused delete removed something"


@pytest.mark.parametrize("path", SPELLED_WITHOUT_DOTDOT)
def test_a_write_to_a_link_spelled_with_dots_or_doubled_separators_is_refused(
    store, vault_root: Path, path: str
):
    from knotica.store import PathOutsideVaultError

    record = _a_record_a_link_to_it_and_a_linked_folder(vault_root)

    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        store.write_text_atomic(path, "{}\n")

    assert record.read_text(encoding="utf-8") == RECORD_BODY


@pytest.mark.parametrize("path", SPELLED_WITHOUT_DOTDOT)
def test_a_delete_of_a_link_spelled_with_dots_or_doubled_separators_is_refused(
    store, vault_root: Path, path: str
):
    from knotica.store import PathOutsideVaultError

    record = _a_record_a_link_to_it_and_a_linked_folder(vault_root)

    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        store.delete(path)

    assert record.read_text(encoding="utf-8") == RECORD_BODY


@pytest.fixture
def case_insensitive_vault_root(vault_root: Path) -> Path:
    """The vault root, on a filesystem that folds case (the macOS default)."""
    (vault_root / "probe").mkdir()
    if not (vault_root / "PROBE").exists():
        pytest.skip("this filesystem keeps case apart: an upper-case name is another file")
    (vault_root / "probe").rmdir()
    return vault_root


def test_a_write_and_a_delete_of_a_link_spelled_in_upper_case_are_refused(
    case_insensitive_vault_root: Path,
):
    from knotica.store import PathOutsideVaultError
    from knotica.store.local import LocalFSStore

    record = _a_record_a_link_to_it_and_a_linked_folder(case_insensitive_vault_root)
    store = LocalFSStore(case_insensitive_vault_root)

    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        store.write_text_atomic("TOPIC/HANDY.md", "{}\n")
    with pytest.raises(PathOutsideVaultError, match="symbolic link"):
        store.delete("TOPIC/LINKDIR/loop-state.json")

    assert record.read_text(encoding="utf-8") == RECORD_BODY


def test_a_dotdot_segment_that_stays_inside_the_vault_is_refused_by_a_write(
    store, vault_root: Path
):
    from knotica.store import PathOutsideVaultError

    (vault_root / "topic" / "sub").mkdir(parents=True)

    with pytest.raises(PathOutsideVaultError, match=r"topic/sub/\.\./page\.md.*'\.\.' segment"):
        store.write_text_atomic("topic/sub/../page.md", "# a page\n")

    assert _entries_under(vault_root) == ["topic", "topic/sub"]


def test_a_dotdot_segment_that_stays_inside_the_vault_is_refused_by_a_delete(
    store, vault_root: Path
):
    from knotica.store import PathOutsideVaultError

    (vault_root / "topic" / "sub").mkdir(parents=True)
    (vault_root / "topic" / "page.md").write_text("# a page\n", encoding="utf-8")

    with pytest.raises(PathOutsideVaultError, match=r"'\.\.' segment"):
        store.delete("topic/sub/../page.md")

    assert (vault_root / "topic" / "page.md").read_text(encoding="utf-8") == "# a page\n"


# ---------------------------------------------------------------------------
# The read-only link query: the check a write makes, asked without writing
# ---------------------------------------------------------------------------


def _folders_and_links(vault_root: Path, outside: Path) -> None:
    (vault_root / "topic" / "real").mkdir(parents=True)
    (vault_root / "topic" / "real" / "page.md").write_text("# a page\n", encoding="utf-8")
    (vault_root / "topic" / "inside").symlink_to("real")
    (vault_root / "topic" / "dangling").symlink_to("nowhere")
    (vault_root / "topic" / "out").symlink_to(outside)


@pytest.mark.parametrize(
    ("path", "linked"),
    [
        pytest.param("topic/real", False, id="a-real-folder"),
        pytest.param("topic/real/page.md", False, id="a-real-file"),
        pytest.param("topic/missing/page.md", False, id="nothing-and-no-link-on-the-way"),
        pytest.param("topic/inside", True, id="a-link-to-a-folder-in-the-vault"),
        pytest.param("topic/inside/page.md", True, id="a-file-through-a-linked-folder"),
        pytest.param("topic/dangling", True, id="a-link-to-nowhere"),
        pytest.param("topic/dangling/page.md", True, id="beyond-a-link-to-nowhere"),
        pytest.param("topic/out", True, id="a-link-out-of-the-vault"),
        pytest.param("topic/out/page.md", True, id="beyond-a-link-out-of-the-vault"),
        pytest.param("topic/./real//page.md", False, id="dot-and-doubled-separator"),
    ],
)
def test_a_path_is_linked_when_it_or_a_folder_on_the_way_to_it_is_a_symbolic_link(
    store, vault_root: Path, tmp_path: Path, path: str, linked: bool
):
    outside = tmp_path / "outside"
    outside.mkdir()
    _folders_and_links(vault_root, outside)

    assert store.is_linked(path) is linked


def test_the_link_query_writes_nothing_and_follows_no_link(store, vault_root: Path, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _folders_and_links(vault_root, outside)
    before = _entries_under(vault_root)

    store.is_linked("topic/out/page.md")

    assert _entries_under(vault_root) == before
    assert list(outside.iterdir()) == []


def test_a_vault_whose_root_is_reached_through_a_link_has_no_linked_path(tmp_path: Path):
    from knotica.store.local import LocalFSStore

    real = tmp_path / "real-vault"
    (real / "topic").mkdir(parents=True)
    (tmp_path / "linked-vault").symlink_to(real)

    assert LocalFSStore(tmp_path / "linked-vault").is_linked("topic") is False


@pytest.mark.parametrize("path", ["topic/real/../page.md", "/etc/passwd"])
def test_the_link_query_refuses_a_path_it_cannot_judge(store, path: str):
    from knotica.store import PathOutsideVaultError

    with pytest.raises(PathOutsideVaultError):
        store.is_linked(path)


# ---------------------------------------------------------------------------
# A symbolic link that leads back to itself: the same answer on every Python
# ---------------------------------------------------------------------------

#: Each loop as (the path asked about, the links that make it: name -> target).
LOOPS = [
    pytest.param("loopy", {"loopy": "loopy"}, id="self-at-the-root"),
    pytest.param("one", {"one": "two", "two": "one"}, id="two-links-at-the-root"),
    pytest.param("topic/loopy", {"topic/loopy": "loopy"}, id="self-below-a-topic"),
    pytest.param(
        "topic/one", {"topic/one": "two", "topic/two": "one"}, id="two-links-below-a-topic"
    ),
]


def _make_links(vault_root: Path, links: dict[str, str]) -> None:
    (vault_root / "topic").mkdir()
    for name, target in links.items():
        (vault_root / name).symlink_to(target)


def _names_no_path_of_the_machine(error: OSError, vault_root: Path) -> bool:
    return all(
        spelling not in str(error) for spelling in {str(vault_root), str(vault_root.resolve())}
    )


@pytest.mark.parametrize(("path", "links"), LOOPS)
def test_a_link_that_loops_does_not_exist(
    store, vault_root: Path, path: str, links: dict[str, str]
):
    _make_links(vault_root, links)

    assert store.exists(path) is False


@pytest.mark.parametrize("operation", ["read_text", "list_dir"])
@pytest.mark.parametrize(("path", "links"), LOOPS)
def test_reading_a_link_that_loops_raises_eloop_naming_only_the_vault_relative_path(
    store, vault_root: Path, path: str, links: dict[str, str], operation: str
):
    import errno

    _make_links(vault_root, links)

    with pytest.raises(OSError) as raised:
        getattr(store, operation)(path)

    assert raised.value.errno == errno.ELOOP
    assert path in str(raised.value)
    assert _names_no_path_of_the_machine(raised.value, vault_root), str(raised.value)


def test_a_recursion_error_while_resolving_is_not_read_as_a_loop(
    local_store, monkeypatch: pytest.MonkeyPatch
):
    def recurse(_self: Path, strict: bool = False) -> Path:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(Path, "resolve", recurse)

    with pytest.raises(RecursionError):
        local_store.exists("page.md")


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda store, path: store.write_text_atomic(path, "x\n"), id="write"),
        pytest.param(lambda store, path: store.delete(path), id="delete"),
    ],
)
@pytest.mark.parametrize(("path", "links"), LOOPS)
def test_a_write_or_a_delete_through_a_link_that_loops_is_refused_as_a_link(
    store, vault_root: Path, path: str, links: dict[str, str], mutate
):
    from knotica.store import PathOutsideVaultError

    _make_links(vault_root, links)

    with pytest.raises(PathOutsideVaultError) as refused:
        mutate(store, path)

    assert f"{path} is a symbolic link" in str(refused.value)
    assert _names_no_path_of_the_machine(refused.value, vault_root), str(refused.value)


# The location of a name: where it resolves inside the vault, asked without reading or writing.
REAL_PAGE = "topic/real/page.md"


def _a_page_with_links(vault_root: Path, outside: Path) -> None:
    (vault_root / "topic" / "real").mkdir(parents=True)
    (vault_root / REAL_PAGE).write_text("# a page\n", encoding="utf-8")
    (vault_root / "topic" / "filelink").symlink_to("real/page.md")
    (vault_root / "topic" / "folderlink").symlink_to("real")
    (vault_root / "topic" / "out").symlink_to(outside)


@pytest.mark.parametrize(
    ("path", "location"),
    [
        pytest.param(REAL_PAGE, REAL_PAGE, id="a-plain-file"),
        pytest.param("topic/./real//page.md", REAL_PAGE, id="dot-and-doubled-separator"),
        pytest.param("topic/filelink", REAL_PAGE, id="a-file-link-followed-to-its-end"),
        pytest.param("topic/folderlink/page.md", REAL_PAGE, id="a-folder-link-on-the-way"),
        pytest.param("topic/missing/../real/page.md", REAL_PAGE, id="a-missing-folder-folded"),
        pytest.param("topic/nothing.md", "topic/nothing.md", id="a-missing-path-by-folding"),
        pytest.param("", "", id="the-root"),
    ],
)
def test_the_location_of_a_name_is_where_it_resolves_inside_the_vault(
    store, vault_root: Path, tmp_path: Path, path: str, location: str
):
    _a_page_with_links(vault_root, tmp_path)

    assert store.location(path) == PurePosixPath(location)


@pytest.mark.parametrize("path", ["topic/out/page.md", "/etc/passwd", "topic/../../escape"])
def test_the_location_of_a_name_that_leaves_the_vault_is_refused(
    store, vault_root: Path, tmp_path: Path, path: str
):
    from knotica.store import PathOutsideVaultError

    _a_page_with_links(vault_root, tmp_path)

    with pytest.raises(PathOutsideVaultError):
        store.location(path)


@pytest.mark.parametrize(("path", "links"), LOOPS)
def test_the_location_of_a_link_that_loops_raises_eloop_naming_only_the_vault_relative_path(
    store, vault_root: Path, path: str, links: dict[str, str]
):
    _make_links(vault_root, links)

    with pytest.raises(OSError) as raised:
        store.location(path)

    assert raised.value.errno == errno.ELOOP
    assert _names_no_path_of_the_machine(raised.value, vault_root), str(raised.value)
