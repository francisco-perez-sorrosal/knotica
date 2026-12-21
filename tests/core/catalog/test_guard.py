"""A catalog has one writer, its build: the stamp's presence refuses every other operation.

Resolution declines the catalog's name; this guard is the second line, for a write given a
folder rather than a name (``improve loop --vault PATH``, ``fill discover --vault PATH``). It
reads the root alone -- no git, no configuration -- and refuses before the lock folder is made
or a byte is written. Presence is what counts: an empty file, a folder or a link at the stamp's
path makes a catalog, and so does a stamp a person commits by hand in a knowledge vault, which
then refuses every write there until the stamp is removed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core import writer_floor
from knotica.core.catalog.guard import is_catalog_root, refuse_unless_build
from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_promote import loop_promote
from knotica.core.loop_state import empty_loop_state, loop_state_path, write_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.core.transaction import MergeRefusal, VaultTransaction, vault_mutation_span
from knotica.core.vcs import VaultVcs
from knotica.core.writer_floor import FLOOR_PATH
from knotica.store import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

PERSON = Principal("human", "owner", "cli")
AN_AGENT = Principal("agent", "worker-7", "mcp")
BUILD = TransactionOperation.CATALOG_BUILD
ALL_BUT_THE_BUILD = tuple(op for op in TransactionOperation if op is not BUILD)
TOPIC = "agentic-systems"
PAGE = f"{TOPIC}/guard-probe.md"
LOCKS = ".knotica/locks"
NO_WAIT = 0.0
STAMP_SHAPES = ("file", "empty-file", "folder", "link-to-a-file", "dangling-link")
CONTESTED = f"{TOPIC}/contested.md"
A_RESULT_BRANCH = "loop/r/abc123def456"
REFUSAL_FIX = (
    "Write in a knowledge vault (vault action=list names them), or refresh the catalog with"
    " vault action=catalog_build mode=apply."
)


def _stamped_folder(tmp_path: Path) -> Path:
    """A folder holding the stamp and nothing else: not a git repository at all."""
    root = tmp_path / "catalog"
    (root / STAMP_PATH).parent.mkdir(parents=True)
    (root / STAMP_PATH).write_text("{}\n", encoding="utf-8")
    return root


def _stamp_shaped(tmp_path: Path, shape: str) -> Path:
    """A folder whose stamp path holds ``shape``: presence counts, whatever it holds."""
    root = tmp_path / "vault"
    stamp = root / STAMP_PATH
    stamp.parent.mkdir(parents=True)
    match shape:
        case "file":
            stamp.write_text("{}\n", encoding="utf-8")
        case "empty-file":
            stamp.write_bytes(b"")
        case "folder":
            stamp.mkdir()
        case "link-to-a-file":
            (root / "elsewhere.json").write_text("{}\n", encoding="utf-8")
            stamp.symlink_to(root / "elsewhere.json")
        case "dangling-link":
            stamp.symlink_to(root / "nowhere.json")
    return root


def _stamp_by_hand(vault: Path) -> None:
    (vault / STAMP_PATH).write_text("{}\n", encoding="utf-8")
    run_git(vault, "add", STAMP_PATH)
    run_git(vault, "commit", "-m", "a stamp committed by hand")


def _begin_a_conflicted_merge(vault: Path) -> None:
    """A person's merge of another branch, stopped on a conflict in one page."""
    default = VaultVcs(vault).default_branch()
    page = vault / CONTESTED
    page.write_text("base\n", encoding="utf-8")
    run_git(vault, "add", CONTESTED)
    run_git(vault, "commit", "-q", "-m", "add the contested page")
    run_git(vault, "switch", "-q", "-c", "scratch/theirs")
    page.write_text("theirs\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "theirs")
    run_git(vault, "switch", "-q", default)
    page.write_text("ours\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "ours")
    with pytest.raises(RuntimeError):
        run_git(vault, "merge", "scratch/theirs")
    assert (vault / ".git" / "MERGE_HEAD").exists(), "the merge was meant to stop on its conflict"


def _forbid_git_and_the_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    def _never(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("read before the guard refused")

    monkeypatch.setattr(VaultVcs, "_run", _never)
    monkeypatch.setattr(writer_floor, "admit", _never)


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def _write(root: Path, operation: TransactionOperation = TransactionOperation.WRITE_PAGE) -> str:
    with VaultTransaction(
        LocalFSStore(root), root, operation, TOPIC, "a probe", principal=PERSON
    ) as txn:
        txn.write(PAGE, "# Probe\n")
    return txn.result.commit_sha


def _refused(root: Path, operation: TransactionOperation) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        _write(root, operation)
    return refused.value


# ---------------------------------------------------------------------------
# The guard's own decision
# ---------------------------------------------------------------------------


def test_the_refusal_names_the_operation_the_folder_and_the_fix(tmp_path: Path) -> None:
    root = _stamped_folder(tmp_path)

    with pytest.raises(KnoticaError) as refused:
        refuse_unless_build(root, TransactionOperation.WRITE_PAGE)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert refused.value.message == (
        f"write_page failed because {root} is the catalog, which only its build writes."
    )
    assert refused.value.fix == REFUSAL_FIX


def test_the_build_passes_the_guard_on_a_stamped_root(tmp_path: Path) -> None:
    assert refuse_unless_build(_stamped_folder(tmp_path), BUILD) is None


@pytest.mark.parametrize("shape", STAMP_SHAPES)
def test_anything_at_the_stamps_path_makes_the_root_a_catalog(tmp_path: Path, shape: str) -> None:
    root = _stamp_shaped(tmp_path, shape)

    assert is_catalog_root(root)
    with pytest.raises(KnoticaError, match="is the catalog"):
        refuse_unless_build(root, TransactionOperation.WRITE_PAGE)


@pytest.mark.parametrize(
    "where",
    [
        pytest.param(None, id="no-machine-folder"),
        pytest.param(".knotica/format.json", id="machine-folder-without-the-stamp"),
        pytest.param(f"{TOPIC}/.knotica/catalog.json", id="a-stamp-inside-a-topic"),
    ],
)
def test_without_a_stamp_at_the_root_the_folder_is_no_catalog(
    tmp_path: Path, where: str | None
) -> None:
    root = tmp_path / "vault"
    root.mkdir()
    if where is not None:
        (root / where).parent.mkdir(parents=True)
        (root / where).write_text("{}\n", encoding="utf-8")

    assert not is_catalog_root(root)
    assert refuse_unless_build(root, TransactionOperation.WRITE_PAGE) is None


# ---------------------------------------------------------------------------
# The transaction: every operation but the build refused, before anything
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("operation", ALL_BUT_THE_BUILD, ids=lambda op: op.trailer)
def test_every_operation_but_the_build_is_refused_on_a_stamped_root_before_any_lock(
    tmp_path: Path, operation: TransactionOperation
) -> None:
    root = _stamped_folder(tmp_path)
    before = _files(root)

    refusal = _refused(root, operation)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert refusal.message.startswith(f"{operation.subject_op} failed because ")
    assert not (root / LOCKS).exists()
    assert _files(root) == before


def test_the_refusal_comes_before_any_git_read_the_merge_look_or_the_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _stamped_folder(tmp_path)
    _forbid_git_and_the_floor(monkeypatch)

    with pytest.raises(KnoticaError) as refused:
        with VaultTransaction(
            LocalFSStore(root),
            root,
            TransactionOperation.WRITE_PAGE,
            TOPIC,
            "a probe",
            principal=PERSON,
            refuse_a_merge=MergeRefusal("Probing", "the catalog"),
        ):
            pass

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT


@pytest.mark.parametrize("shape", STAMP_SHAPES)
def test_a_stamp_of_any_shape_refuses_a_write_before_any_lock(tmp_path: Path, shape: str) -> None:
    root = _stamp_shaped(tmp_path, shape)

    refusal = _refused(root, TransactionOperation.WRITE_PAGE)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert not (root / LOCKS).exists()


def test_a_knowledge_vault_given_a_stamp_by_hand_refuses_a_write_and_keeps_no_trace(
    template_vault: Path,
) -> None:
    _stamp_by_hand(template_vault)
    head, commits = git_head_sha(template_vault), git_commit_count(template_vault)
    before = _files(template_vault)

    refusal = _refused(template_vault, TransactionOperation.WRITE_PAGE)

    assert refusal.message == (
        f"write_page failed because {template_vault.resolve()} is the catalog,"
        " which only its build writes."
    )
    assert refusal.fix == REFUSAL_FIX
    assert not (template_vault / LOCKS).exists()
    assert _files(template_vault) == before
    assert git_head_sha(template_vault) == head
    assert git_commit_count(template_vault) == commits
    assert git_status_porcelain(template_vault) == ""


def test_the_build_on_a_stamped_root_commits_once(template_vault: Path) -> None:
    _stamp_by_hand(template_vault)
    commits = git_commit_count(template_vault)

    sha = _write(template_vault, BUILD)

    assert sha == git_head_sha(template_vault)
    assert git_commit_count(template_vault) == commits + 1
    assert (template_vault / PAGE).read_text(encoding="utf-8") == "# Probe\n"


def test_switching_a_topic_of_the_catalog_on_is_refused_and_writes_no_switch(
    template_vault: Path,
) -> None:
    _stamp_by_hand(template_vault)
    head = git_head_sha(template_vault)

    with pytest.raises(KnoticaError) as refused:
        switch_autonomy(
            LocalFSStore(template_vault), template_vault, topic=TOPIC, state="on", principal=PERSON
        )

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert "is the catalog" in refused.value.message
    assert not (template_vault / TOPIC / ".knotica" / "autonomy.json").exists()
    assert git_head_sha(template_vault) == head
    assert not (template_vault / LOCKS).exists()


def test_a_loop_state_written_inside_its_span_is_refused_before_the_lock_and_keeps_a_merge(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stamp_by_hand(template_vault)
    _begin_a_conflicted_merge(template_vault)
    head, contested = git_head_sha(template_vault), (template_vault / CONTESTED).read_bytes()
    _forbid_git_and_the_floor(monkeypatch)

    with pytest.raises(KnoticaError) as refused:
        write_loop_state(
            LocalFSStore(template_vault),
            template_vault,
            empty_loop_state(TOPIC),
            principal=PERSON,
        )

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert (template_vault / ".git" / "MERGE_HEAD").exists(), "the person's merge was aborted"
    assert (template_vault / CONTESTED).read_bytes() == contested
    assert not (template_vault / LOCKS).exists()
    assert not (template_vault / loop_state_path(TOPIC)).exists()
    assert git_head_sha(template_vault) == head


@pytest.mark.parametrize("given", [".", TOPIC], ids=["the-catalogs-top", "a-folder-inside-it"])
def test_a_span_on_a_catalog_is_refused_before_any_git_read_or_lock(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    _stamp_by_hand(template_vault)
    _forbid_git_and_the_floor(monkeypatch)

    with pytest.raises(KnoticaError) as refused:
        with vault_mutation_span(template_vault / given):
            pass

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert refused.value.message == (
        f"Changing the vault failed because {template_vault.resolve()} is the catalog,"
        " which only its build writes."
    )
    assert refused.value.fix == REFUSAL_FIX
    assert not (template_vault / LOCKS).exists()
    assert not (template_vault / given / LOCKS).exists()


def test_a_loop_promote_on_a_catalog_is_refused_and_merges_nothing(template_vault: Path) -> None:
    _stamp_by_hand(template_vault)
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "switch", "-q", "-c", A_RESULT_BRANCH)
    (template_vault / PAGE).write_text("# A result\n", encoding="utf-8")
    run_git(template_vault, "add", PAGE)
    run_git(template_vault, "commit", "-q", "-m", "a loop result")
    run_git(template_vault, "switch", "-q", default)
    head = git_head_sha(template_vault)

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        A_RESULT_BRANCH,
        apply=True,
        principal=PERSON,
    )

    assert result["error"]["code"] == ErrorCode.INVALID_ARGUMENT.value
    assert git_head_sha(template_vault) == head
    assert not (template_vault / PAGE).exists()
    assert not (template_vault / LOCKS).exists()


def test_a_write_given_a_folder_inside_the_catalog_is_refused_naming_the_catalog(
    template_vault: Path,
) -> None:
    _stamp_by_hand(template_vault)
    head, before = git_head_sha(template_vault), _files(template_vault)

    refusal = _refused(template_vault / TOPIC, TransactionOperation.LOOP_STATE)

    assert refusal.message == (
        f"loop failed because {template_vault.resolve()} is the catalog,"
        " which only its build writes."
    )
    assert git_head_sha(template_vault) == head
    assert git_status_porcelain(template_vault) == ""
    assert _files(template_vault) == before
    assert not (template_vault / TOPIC / LOCKS).exists()


@pytest.mark.parametrize(
    ("stamp", "given", "is_catalog"),
    [
        pytest.param(STAMP_PATH, TOPIC, True, id="a-folder-inside-a-stamped-repository"),
        pytest.param(f"{TOPIC}/{STAMP_PATH}", TOPIC, False, id="a-stamp-below-the-top"),
    ],
)
def test_a_folder_is_judged_by_the_top_of_the_repository_it_is_in(
    tmp_path: Path, stamp: str, given: str, is_catalog: bool
) -> None:
    root = tmp_path / "vault"
    (root / ".git").mkdir(parents=True)
    (root / stamp).parent.mkdir(parents=True)
    (root / stamp).write_text("{}\n", encoding="utf-8")

    assert is_catalog_root(root / given) is is_catalog


# ---------------------------------------------------------------------------
# An unstamped vault: admitted as before, the other checks still decide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "operation",
    [
        TransactionOperation.WRITE_PAGE,
        TransactionOperation.STORE_SOURCE,
        TransactionOperation.CREATE_TOPIC,
        TransactionOperation.AUTONOMY,
        TransactionOperation.GOLDEN_FREEZE,
        TransactionOperation.LOOP_STATE,
        TransactionOperation.REPAIR,
        BUILD,
    ],
    ids=lambda op: op.trailer,
)
def test_an_unstamped_vault_admits_each_operation_as_before(
    template_vault: Path, operation: TransactionOperation
) -> None:
    commits = git_commit_count(template_vault)

    _write(template_vault, operation)

    assert git_commit_count(template_vault) == commits + 1
    assert f"Knotica-Operation: {operation.trailer}\n" in run_git(
        template_vault, "log", "-1", "--format=%B"
    )


def test_on_an_unstamped_vault_the_instrument_backstop_still_refuses_a_non_person(
    template_vault: Path,
) -> None:
    with pytest.raises(KnoticaError) as refused:
        VaultTransaction(
            LocalFSStore(template_vault),
            template_vault,
            TransactionOperation.GOLDEN_FREEZE,
            TOPIC,
            "a probe",
            principal=AN_AGENT,
        )

    assert refused.value.code is ErrorCode.ACCESS_DENIED


def test_on_an_unstamped_vault_the_writer_floor_still_refuses_a_build_below_it(
    template_vault: Path,
) -> None:
    (template_vault / FLOOR_PATH).write_text('{"writer_floor": 999}\n', encoding="utf-8")
    run_git(template_vault, "commit", "-am", "a floor above this build")

    refusal = _refused(template_vault, TransactionOperation.WRITE_PAGE)

    assert refusal.code is ErrorCode.WRITER_FLOOR
