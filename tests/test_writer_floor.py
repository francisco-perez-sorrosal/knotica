"""A vault's writer floor: one total decision, one read of ``.knotica/format.json``, one refusal.

A build below the floor, or one that cannot read the record, refuses ``WRITER_FLOOR`` and
writes nothing; a build at the floor changes nothing; a build above it, or a vault with no
record, is told the level to raise the floor to. The record is rewritten whole by
``floor_document``, which keeps every field it does not know and never lowers the floor.
"""

import ast
import json
import os
from pathlib import Path

import pytest

from knotica.core import format_level, source_ingest, writer_floor
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.kept_whole import Absent, Parsed, Unreadable, read_for_rewrite
from knotica.core.loop_promote import loop_promote
from knotica.core.transaction import TransactionResult, vault_mutation_span
from knotica.core.vault_layout import machine_record_kind
from knotica.core.vcs import GitError, VaultVcs
from knotica.programs.query import bootstrap_query_artifact
from knotica.core.writer_floor import (
    FLOOR_PATH,
    Admit,
    Floor,
    FloorRecord,
    NoFloor,
    Refuse,
    admit,
    decide,
    floor_document,
    read_floor,
)
from knotica.store import LocalFSStore
from support.bound import TEST_PRINCIPAL, VaultTransaction, branch_delete, run_compile
from support.source_candidate import approved_suggestion
from support.trainset import populate_query_trainset
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

NEWER = {"a_newer_field": {"kept": [1, 2]}, "another": "kept"}


def _vault(tmp_path: Path, text: str | None = None) -> Path:
    root = tmp_path / "vault"
    (root / ".knotica").mkdir(parents=True)
    if text is not None:
        (root / FLOOR_PATH).write_text(text, encoding="utf-8")
    return root


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def build_at(monkeypatch: pytest.MonkeyPatch):
    def _set(level: int) -> None:
        monkeypatch.setattr(format_level, "FORMAT_LEVEL", level)

    return _set


# ---------------------------------------------------------------------------
# The decision: five rows, pure and total
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "reading", "expected"),
    [
        pytest.param(3, NoFloor(), Admit(raise_to=3), id="no-record-raises-to-the-builds-level"),
        pytest.param(4, Floor(3), Admit(raise_to=4), id="build-above-the-floor-raises-it"),
        pytest.param(3, Floor(3), Admit(raise_to=None), id="build-at-the-floor-leaves-it"),
        pytest.param(2, Floor(3), Refuse(floor=3), id="build-below-the-floor-is-refused"),
        pytest.param(9, Unreadable("it is not JSON"), Refuse(floor=None), id="unreadable-high"),
        pytest.param(1, Unreadable("it is not JSON"), Refuse(floor=None), id="unreadable-low"),
    ],
)
def test_the_decision_table_holds_row_by_row(level, reading, expected) -> None:
    assert decide(level, reading) == expected


def test_no_level_is_admitted_below_a_floor_and_a_raise_is_never_below_it() -> None:
    levels = range(1, 8)
    admitted = [
        (level, floor, decide(level, Floor(floor)))
        for level in levels
        for floor in levels
        if isinstance(decide(level, Floor(floor)), Admit)
    ]

    assert admitted and all(level >= floor for level, floor, _ in admitted)
    assert all(
        result.raise_to is None or result.raise_to > floor
        for _, floor, result in admitted
        if isinstance(result, Admit)
    )


def test_a_refusal_names_the_floor_only_when_it_could_be_read() -> None:
    assert decide(1, Floor(5)) == Refuse(floor=5)
    assert decide(9, Unreadable("x")) == Refuse(floor=None)


# ---------------------------------------------------------------------------
# Reading the record
# ---------------------------------------------------------------------------


def test_a_vault_with_no_format_record_reads_as_no_floor(tmp_path: Path) -> None:
    assert read_floor(_vault(tmp_path)) == NoFloor()


def test_a_vault_with_no_machine_folder_at_all_reads_as_no_floor(tmp_path: Path) -> None:
    (tmp_path / "bare").mkdir()

    assert read_floor(tmp_path / "bare") == NoFloor()


@pytest.mark.parametrize("text", ['{"writer_floor": 3}', json.dumps({"writer_floor": 3, **NEWER})])
def test_a_stored_floor_reads_with_or_without_fields_this_build_does_not_know(
    tmp_path: Path, text: str
) -> None:
    assert read_floor(_vault(tmp_path, text)) == Floor(3)


@pytest.mark.parametrize("version", [1, 2, "x", None])
def test_a_stored_schema_version_is_an_unknown_field_and_never_changes_the_reading(
    tmp_path: Path, version: object
) -> None:
    text = json.dumps({"schema_version": version, "writer_floor": 4})

    assert read_floor(_vault(tmp_path, text)) == Floor(4)


@pytest.mark.parametrize(
    "text",
    [
        "{ not json",
        "[]",
        '"3"',
        "null",
        "{}",
        '{"writer_floor": 0}',
        '{"writer_floor": -2}',
        '{"writer_floor": "3"}',
        '{"writer_floor": 3.0}',
        '{"writer_floor": true}',
        '{"writer_floor": null}',
        '{"writer_floor": [3]}',
        "",
    ],
    ids=lambda text: text or "empty",
)
def test_a_record_this_build_cannot_read_is_unreadable_never_absent(
    tmp_path: Path, text: str
) -> None:
    reading = read_floor(_vault(tmp_path, text))

    assert isinstance(reading, Unreadable)


def test_an_unreadable_reason_names_the_field_and_never_its_stored_value(tmp_path: Path) -> None:
    reading = read_floor(_vault(tmp_path, '{"writer_floor": "a-secret-looking-value"}'))

    assert isinstance(reading, Unreadable)
    assert "writer_floor" in reading.reason and "secret" not in reading.reason


def test_a_folder_where_the_record_belongs_is_unreadable(tmp_path: Path) -> None:
    root = _vault(tmp_path)
    (root / FLOOR_PATH).mkdir()

    assert isinstance(read_floor(root), Unreadable)


def test_a_link_where_the_record_belongs_is_unreadable_even_to_a_readable_file(
    tmp_path: Path,
) -> None:
    root = _vault(tmp_path)
    (root / "elsewhere.json").write_text('{"writer_floor": 1}', encoding="utf-8")
    os.symlink(root / "elsewhere.json", root / FLOOR_PATH)

    assert isinstance(read_floor(root), Unreadable)


# ---------------------------------------------------------------------------
# Admission
# ---------------------------------------------------------------------------


def test_admission_reads_the_builds_level_when_it_decides(tmp_path: Path, build_at) -> None:
    root = _vault(tmp_path, '{"writer_floor": 3}')

    build_at(3)
    at_the_floor = admit(root)
    build_at(5)
    above_it = admit(root)

    assert (at_the_floor, above_it) == (None, 5)


def test_a_vault_with_no_record_is_admitted_with_the_builds_level_to_record(
    tmp_path: Path, build_at
) -> None:
    build_at(2)

    assert admit(_vault(tmp_path)) == 2


def test_a_build_below_the_floor_is_refused_naming_both_levels_and_the_fix(
    tmp_path: Path, build_at
) -> None:
    build_at(1)

    with pytest.raises(KnoticaError) as refused:
        admit(_vault(tmp_path, '{"writer_floor": 7}'))

    error = refused.value
    assert error.code is ErrorCode.WRITER_FLOOR and not error.retryable
    assert "7" in error.message and "level 1" in error.message
    assert "format level 7 or above" in error.fix and "read the vault" in error.fix


def test_an_unreadable_record_refuses_every_level_without_naming_a_floor(
    tmp_path: Path, build_at
) -> None:
    build_at(9)

    with pytest.raises(KnoticaError) as refused:
        admit(_vault(tmp_path, "{ not json"))

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert "level 9" in refused.value.message and "not JSON" in refused.value.message
    assert FLOOR_PATH in refused.value.message


def test_admission_only_reads(tmp_path: Path, build_at) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 2, **NEWER}))
    before = _tree(root)

    build_at(4)
    admit(root)
    build_at(1)
    with pytest.raises(KnoticaError):
        admit(root)

    assert _tree(root) == before


# ---------------------------------------------------------------------------
# The record's text
# ---------------------------------------------------------------------------


def test_the_first_record_is_the_floor_and_nothing_else() -> None:
    assert json.loads(floor_document(Absent(), 2)) == {"writer_floor": 2}


def test_a_raise_keeps_every_field_the_stored_record_held_at_every_depth(tmp_path: Path) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 1, "schema_version": 1, **NEWER}))
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    written = json.loads(floor_document(stored, 3))

    assert written == {"writer_floor": 3, "schema_version": 1, **NEWER}


def test_a_record_written_at_the_stored_floor_is_the_same_data(tmp_path: Path) -> None:
    root = _vault(tmp_path, json.dumps({"writer_floor": 2, **NEWER}))
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    assert json.loads(floor_document(stored, 2)) == {"writer_floor": 2, **NEWER}


def test_a_floor_never_falls_under_floor_document(tmp_path: Path) -> None:
    root = _vault(tmp_path, '{"writer_floor": 4}')
    stored = read_for_rewrite(LocalFSStore(root), FLOOR_PATH, FloorRecord)
    assert isinstance(stored, Parsed)

    with pytest.raises(ValueError, match="never falls"):
        floor_document(stored, 3)


def test_the_text_written_reads_back_as_the_floor_it_states(tmp_path: Path) -> None:
    root = _vault(tmp_path, floor_document(Absent(), 6))

    assert read_floor(root) == Floor(6)


# ---------------------------------------------------------------------------
# The record's name
# ---------------------------------------------------------------------------


def test_the_floors_path_is_the_one_the_merge_guard_protects() -> None:
    assert machine_record_kind(FLOOR_PATH) == "format"
    assert writer_floor.FLOOR_PATH == ".knotica/format.json"


# ---------------------------------------------------------------------------
# Admission at the two lock entries: a transaction's and a mutation span's
# ---------------------------------------------------------------------------

PAGE = "agentic-systems/reflexion.md"
TOPIC = "agentic-systems"
NO_WAIT = 0.0


def _commit_floor(vault: Path, text: str) -> None:
    (vault / FLOOR_PATH).parent.mkdir(parents=True, exist_ok=True)
    (vault / FLOOR_PATH).write_text(text, encoding="utf-8")
    run_git(vault, "add", FLOOR_PATH)
    run_git(vault, "commit", "-m", "test: the vault's format record")


def _write_page(
    vault: Path, *, clone: bool = False, work_dir: Path | None = None
) -> TransactionResult:
    root = work_dir if work_dir is not None else vault
    with VaultTransaction(
        LocalFSStore(root),
        vault,
        "write_page",
        TOPIC,
        "a write",
        lock_timeout=NO_WAIT,
        clone=clone,
        work_dir=work_dir,
    ) as txn:
        txn.write(PAGE, "# Reflexion\n")
    return txn.result


def _refused_write_changes_nothing(vault: Path) -> KnoticaError:
    head, commits = git_head_sha(vault), git_commit_count(vault)
    with pytest.raises(KnoticaError) as refused:
        _write_page(vault)
    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert not (vault / PAGE).exists()
    assert git_head_sha(vault) == head and git_commit_count(vault) == commits
    assert git_status_porcelain(vault) == ""
    return refused.value


def test_a_transaction_below_the_floor_is_refused_naming_both_levels_and_writes_nothing(
    template_vault: Path, build_at
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)

    refusal = _refused_write_changes_nothing(template_vault)

    assert "level 2" in refusal.message and "floor of 3" in refusal.message


def test_a_refused_transaction_releases_the_lock_so_a_build_at_the_floor_writes_right_after(
    template_vault: Path, build_at
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    _refused_write_changes_nothing(template_vault)

    build_at(3)
    _write_page(template_vault)

    assert (template_vault / PAGE).exists()


@pytest.mark.parametrize("text", ["{ not json", '{"writer_floor": "3"}', "[]", ""])
def test_a_transaction_over_a_format_record_it_cannot_read_is_refused(
    template_vault: Path, text: str
) -> None:
    _commit_floor(template_vault, text)

    _refused_write_changes_nothing(template_vault)


def test_a_transaction_over_a_format_record_reached_through_a_link_is_refused(
    template_vault: Path, no_floor
) -> None:
    target = template_vault / "elsewhere.json"
    target.write_text('{"writer_floor": 1}', encoding="utf-8")
    (template_vault / FLOOR_PATH).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, template_vault / FLOOR_PATH)
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: a linked format record")

    _refused_write_changes_nothing(template_vault)


@pytest.mark.parametrize(("floor", "level"), [(None, 2), (2, 2), (2, 3)])
def test_a_transaction_with_no_record_at_the_floor_or_above_it_is_admitted(
    template_vault: Path, no_floor, build_at, floor: int | None, level: int
) -> None:
    if floor is not None:
        _commit_floor(template_vault, json.dumps({"writer_floor": floor}))
    build_at(level)

    _write_page(template_vault)

    assert (template_vault / PAGE).exists()


LOCK_FILE = ".knotica/locks/vault.lock"


def _first_look_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the early look pass, as if the floor were raised after it: the read under the lock decides."""
    real = writer_floor.admit
    calls: list[Path] = []

    def _admit(root: Path) -> int | None:
        calls.append(root)
        return None if len(calls) == 1 else real(root)

    monkeypatch.setattr(writer_floor, "admit", _admit)


def test_a_refusal_leaves_no_lock_file_behind_in_a_vault_that_had_none(
    template_vault: Path, build_at
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    assert not (template_vault / LOCK_FILE).exists()

    with pytest.raises(KnoticaError):
        _write_page(template_vault)
    with pytest.raises(KnoticaError):
        with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
            pass

    assert not (template_vault / LOCK_FILE).exists()


def test_a_floor_raised_after_the_early_look_is_refused_under_the_lock_which_is_released(
    template_vault: Path, build_at, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    _first_look_passes(monkeypatch)

    refusal = _refused_write_changes_nothing(template_vault)

    assert "floor of 3" in refusal.message
    monkeypatch.undo()
    build_at(3)
    _write_page(template_vault)
    assert (template_vault / PAGE).exists()


def test_a_floor_raised_after_the_early_look_refuses_the_span_which_is_released(
    template_vault: Path, build_at, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    _first_look_passes(monkeypatch)

    with pytest.raises(KnoticaError) as refused:
        with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
            pytest.fail("the span's body must not run")

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    monkeypatch.undo()
    build_at(3)
    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        _write_page(template_vault)


def test_a_transaction_in_a_worktree_is_admitted_against_the_canonical_vaults_floor(
    template_vault: Path, tmp_path: Path, build_at
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    work_dir = tmp_path / "wip" / "session"
    VaultVcs(template_vault).add_worktree(work_dir, branch="loop/wip/session", start_ref="HEAD")
    # The worktree holds a copy at the floor; only the canonical record is raised.
    _commit_floor(template_vault, '{"writer_floor": 5}')
    build_at(4)

    with pytest.raises(KnoticaError) as refused:
        _write_page(template_vault, work_dir=work_dir)

    assert refused.value.code is ErrorCode.WRITER_FLOOR and "floor of 5" in refused.value.message
    assert not (work_dir / PAGE).exists()


def test_a_transaction_in_a_clone_is_admitted_against_the_clones_own_floor(
    template_vault: Path, tmp_path: Path, build_at
) -> None:
    clone = VaultVcs(template_vault).clone_to(tmp_path / "clone")
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)

    _write_page(clone.root, clone=True)
    with pytest.raises(KnoticaError):
        _write_page(template_vault)

    assert (clone.root / PAGE).exists() and not (template_vault / PAGE).exists()


def test_a_span_below_the_floor_is_refused_at_entry_before_it_heals_and_releases_the_lock(
    template_vault: Path, build_at, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    healed: list[Path] = []
    monkeypatch.setattr(VaultVcs, "heal_git_mutation_state", lambda self: healed.append(self.root))
    reached: list[str] = []

    with pytest.raises(KnoticaError) as refused:
        with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
            reached.append("body")

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert reached == [] and healed == []
    build_at(3)
    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        reached.append("body")
    assert reached == ["body"] and healed == [VaultVcs(template_vault).root]


def test_a_span_at_the_floor_admits_the_transaction_opened_inside_it(
    template_vault: Path, build_at
) -> None:
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(3)

    with vault_mutation_span(template_vault, lock_timeout=NO_WAIT):
        _write_page(template_vault)

    assert (template_vault / PAGE).exists()


def test_a_loop_promote_below_the_floor_returns_the_refusal_and_merges_nothing(
    template_vault: Path, build_at
) -> None:
    vcs = VaultVcs(template_vault)
    run_git(template_vault, "branch", "loop/r/abc123")
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    refs = run_git(template_vault, "for-each-ref")

    envelope = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        "loop/r/abc123",
        apply=True,
        lock_timeout=NO_WAIT,
        principal=TEST_PRINCIPAL,
    )

    assert envelope["error"]["code"] == "WRITER_FLOOR", envelope
    assert run_git(template_vault, "for-each-ref") == refs
    assert vcs.current_branch() == vcs.default_branch()


def test_a_compile_whose_floor_rose_mid_run_returns_no_branch_onto_the_vault(
    template_vault: Path, build_at
) -> None:
    store = LocalFSStore(template_vault)
    populate_query_trainset(store, template_vault, TOPIC)
    build_at(2)

    def a_newer_build_raises_the_floor(*_args):
        _commit_floor(template_vault, '{"writer_floor": 3}')
        return (0.41, 0.72)

    with pytest.raises(KnoticaError) as refused:
        run_compile(
            store,
            template_vault,
            TOPIC,
            use_mipro=False,
            optimize_fn=lambda s, topic, train, **_: bootstrap_query_artifact(
                s, topic, train, golden_n=20
            ),
            compare_fn=a_newer_build_raises_the_floor,
            principal=TEST_PRINCIPAL,
        )

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert run_git(template_vault, "branch", "--list", "compile/*") == ""


# ---------------------------------------------------------------------------
# The ref moves made outside a transaction: a compile branch's delete, an ingest's branches
# ---------------------------------------------------------------------------


def _refs(vault: Path) -> tuple[str, str]:
    return run_git(vault, "for-each-ref"), run_git(vault, "worktree", "list")


def _an_open_ingest(vault: Path, build_at):
    """An ingest opened by a build the vault's floor allows, then a floor above the build."""
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-floor", gap_id="gap-floor")
    handle = source_ingest.open_ingest(store, vault, TOPIC, suggestion_id)
    _commit_floor(vault, '{"writer_floor": 3}')
    build_at(2)
    return store, suggestion_id, handle


def test_a_compile_branch_delete_below_the_floor_returns_the_refusal_and_deletes_nothing(
    template_vault: Path, build_at
) -> None:
    branch = f"compile/{TOPIC}/abc123"
    run_git(template_vault, "branch", branch)
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    before = _refs(template_vault)

    envelope = branch_delete(
        LocalFSStore(template_vault), template_vault, TOPIC, branch, apply=True
    )

    assert envelope["error"]["code"] == "WRITER_FLOOR", envelope
    assert _refs(template_vault) == before


def test_opening_an_ingest_below_the_floor_is_refused_and_creates_no_branch_or_worktree(
    template_vault: Path, build_at
) -> None:
    store = LocalFSStore(template_vault)
    suggestion_id = approved_suggestion(template_vault, store, qa_id="golden-floor", gap_id="g")
    _commit_floor(template_vault, '{"writer_floor": 3}')
    build_at(2)
    before = _refs(template_vault)

    with pytest.raises(KnoticaError) as refused:
        source_ingest.open_ingest(store, template_vault, TOPIC, suggestion_id)

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert _refs(template_vault) == before


@pytest.mark.parametrize("move", [source_ingest.publish_ingest, source_ingest.abandon_ingest])
def test_publishing_or_abandoning_an_ingest_below_the_floor_is_refused_and_moves_no_ref(
    template_vault: Path, build_at, move
) -> None:
    _, _, handle = _an_open_ingest(template_vault, build_at)
    before = _refs(template_vault)

    with pytest.raises(KnoticaError) as refused:
        move(handle)

    assert refused.value.code is ErrorCode.WRITER_FLOOR
    assert _refs(template_vault) == before


def test_pruning_stale_ingests_below_the_floor_removes_nothing_and_never_raises(
    template_vault: Path, build_at
) -> None:
    _an_open_ingest(template_vault, build_at)
    before = _refs(template_vault)

    removed = source_ingest.prune_stale_worktrees(template_vault, max_age_seconds=0)

    assert removed == []
    assert _refs(template_vault) == before


def test_pruning_stale_ingests_at_the_floor_removes_the_branch_the_refusal_kept(
    template_vault: Path, build_at
) -> None:
    _, _, handle = _an_open_ingest(template_vault, build_at)
    build_at(3)

    removed = source_ingest.prune_stale_worktrees(template_vault, max_age_seconds=0)

    assert removed == [handle.candidate]


# ---------------------------------------------------------------------------
# The two modules that work in a clone say so
# ---------------------------------------------------------------------------

SRC = Path(__file__).resolve().parent.parent / "src" / "knotica"
CLONE_WRITERS = ("core/compile_run.py", "evals/harness/artifacts.py")


@pytest.mark.parametrize("module", CLONE_WRITERS)
def test_a_transaction_the_runner_opens_in_a_clone_passes_clone_true(module: str) -> None:
    calls = [
        node
        for node in ast.walk(ast.parse((SRC / module).read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "VaultTransaction"
    ]

    assert calls, f"{module} opens no VaultTransaction: this pin is vacuous"
    for call in calls:
        flags = {keyword.arg: keyword.value for keyword in call.keywords}
        assert isinstance(flags.get("clone"), ast.Constant) and flags["clone"].value is True, (
            f"{module}:{call.lineno} opens a transaction in a clone without clone=True"
        )


@pytest.mark.parametrize(
    ("stored", "level", "recorded"), [(None, 1, 1), (1, 3, 3), (2, 2, None)]
)  # no record; a build above the floor; a build at it
def test_a_write_records_the_builds_level_in_its_one_commit_unless_the_floor_stands(
    template_vault: Path, no_floor, build_at, stored: int | None, level: int, recorded: int | None
) -> None:
    if stored is not None:
        _commit_floor(template_vault, json.dumps({"writer_floor": stored, **NEWER}))
    build_at(level)
    before = git_head_sha(template_vault)

    result = _write_page(template_vault)

    (sha,) = run_git(template_vault, "rev-list", f"{before}..HEAD").split()
    names = run_git(template_vault, "show", "--name-only", "--format=", sha).split()
    assert (FLOOR_PATH in names) is (recorded is not None)
    assert result.touched_paths == (PAGE,)
    assert "format.json" not in (template_vault / "log.md").read_text(encoding="utf-8")
    if recorded is not None:
        held = json.loads((template_vault / FLOOR_PATH).read_text(encoding="utf-8"))
        assert held == {"writer_floor": recorded, **(NEWER if stored else {})}


def test_a_write_that_changes_nothing_raises_nothing(template_vault: Path, build_at) -> None:
    _write_page(template_vault)
    build_at(2)
    head = git_head_sha(template_vault)

    result = _write_page(template_vault)

    assert not result.changed and git_head_sha(template_vault) == head
    assert read_floor(template_vault) == Floor(1)


def test_a_transaction_in_a_clone_or_a_worktree_raises_no_floor(
    template_vault: Path, no_floor, tmp_path: Path
) -> None:
    clone = VaultVcs(template_vault).clone_to(tmp_path / "clone")
    work_dir = tmp_path / "wip" / "session"
    VaultVcs(template_vault).add_worktree(work_dir, branch="loop/wip/session", start_ref="HEAD")

    _write_page(clone.root, clone=True)
    _write_page(template_vault, work_dir=work_dir)

    assert not any((root / FLOOR_PATH).exists() for root in (clone.root, work_dir, template_vault))


def _commit_fails(*_args: object, **_kwargs: object) -> str:
    raise GitError("commit failed")


def test_a_commit_that_fails_takes_the_raised_floor_back_with_the_page(
    template_vault: Path, no_floor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(VaultVcs, "commit_paths", _commit_fails)

    with pytest.raises(KnoticaError):
        _write_page(template_vault)

    assert not (template_vault / FLOOR_PATH).exists() and not (template_vault / PAGE).exists()
    assert git_status_porcelain(template_vault) == ""


def _mentions(tree: ast.AST) -> set[str]:
    """The names and path-like strings (no prose: a docstring has spaces) a module uses."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias | ast.FunctionDef):
            found.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.endswith("format.json") and " " not in node.value:
                found.add("format.json")
    return found


def test_only_the_transaction_and_the_scaffold_write_the_format_record() -> None:
    uses = {
        path.relative_to(SRC).as_posix(): _mentions(ast.parse(path.read_text(encoding="utf-8")))
        for path in SRC.rglob("*.py")
    }
    writers = {"core/transaction.py", "core/vault_scaffold.py", "core/writer_floor.py"}

    def users_of(name: str) -> set[str]:
        return {path for path, names in uses.items() if name in names}

    assert users_of("floor_document") == writers
    assert users_of("FLOOR_PATH") == writers
    assert users_of("format.json") == {"core/writer_floor.py", "core/vault_layout.py"}
