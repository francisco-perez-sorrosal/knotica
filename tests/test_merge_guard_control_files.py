"""No merge adds, changes or deletes one of git's own control files, anywhere in the vault.

``.gitattributes``, ``.gitignore`` and ``.gitmodules`` change how git reads, writes and
tracks every other file of the vault. A branch that only gives the loop state the
attribute ``working-tree-encoding=UTF-16`` changes no protected record, yet once merged the
next ordinary write of the loop state fails at ``git add``, and the rollback checks the
file out again re-encoded: from then on the loop state reads as absent, the band and the
baseline with it, for every reader, and every later write fails the same way. So
``merge_refusal`` refuses any of the three, at any depth, case-folded, whether the branch
adds, changes or deletes it. They are written on the default branch directly, never by a
merge: by a person's own commit, by the scaffold and the migration that install the vault
template's, and by the loop's own repair of the log's ``merge=union`` rule in
``.gitattributes``. What the default branch wrote of one after a branch forked never
counts against that branch.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.candidate_gate import gate_principal
from knotica.core.errors import KnoticaError
from knotica.core.loop import LoopRunner
from knotica.core.loop_state import read_loop_state, write_loop_state
from knotica.core.operation_classes import MergeOperation, TransactionOperation
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.store import LocalFSStore
from support.bands import band, put_a_band_in_use
from support.baseline_moved import set_by_hand
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_merge_guard import (
    AN_AGENT,
    BASELINE,
    CANDIDATE,
    CONTENT_PAGE,
    SIDE,
    TOPIC,
    _branch_doing,
    _evaluate,
    _stage,
)
from test_merge_guard_golden_set import _band_in_use
from test_merge_guard_history_shapes import CALLERS, _criss_cross

ROOT_ATTRIBUTES = ".gitattributes"
ROOT_IGNORE = ".gitignore"
ROOT_MODULES = ".gitmodules"
TOPIC_ATTRIBUTES = f"{TOPIC}/.gitattributes"
MACHINE_FOLDER_IGNORE = f"{TOPIC}/.knotica/.gitignore"
#: A new name: on a case-insensitive disk an existing one would collide at checkout.
UPPER_CASE_ATTRIBUTES = f"{TOPIC}/.GITATTRIBUTES"
UTF16_LOOP_STATE = "*/.knotica/loop-state.json working-tree-encoding=UTF-16\n"
IGNORE_LOOP_STATE = "*/.knotica/loop-state.json\n"
WHAT_IT_IS = "one of git's own control files"


def _append(root: Path, relative: str, line: str) -> None:
    """Add ``line`` to ``relative`` (made if absent) and stage that file alone.

    Staging the one file matters: ``git add -A`` would re-read the UTF-8 loop state through
    a UTF-16 attribute and fail.
    """
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
    run_git(root, "add", "--", relative)


def _loop_state_read_as_utf16(root: Path) -> None:
    _append(root, ROOT_ATTRIBUTES, UTF16_LOOP_STATE)


def _loop_state_ignored(root: Path) -> None:
    _append(root, ROOT_IGNORE, IGNORE_LOOP_STATE)


def _a_submodule_declared(root: Path) -> None:
    _append(root, ROOT_MODULES, '[submodule "vendored"]\n\tpath = vendored\n\turl = ../x\n')


def _topic_attributes(root: Path) -> None:
    _append(root, TOPIC_ATTRIBUTES, "loop-state.json working-tree-encoding=UTF-16\n")


def _machine_folder_ignore(root: Path) -> None:
    _append(root, MACHINE_FOLDER_IGNORE, "loop-state.json\n")


def _root_ignore_deleted(root: Path) -> None:
    run_git(root, "rm", "-q", "--", ROOT_IGNORE)


def _upper_case_attributes(root: Path) -> None:
    _append(root, UPPER_CASE_ATTRIBUTES, "* text=auto\n")


CONTROL_FILE_CHANGES = (
    pytest.param(_loop_state_read_as_utf16, ROOT_ATTRIBUTES, id="utf16-attribute"),
    pytest.param(_loop_state_ignored, ROOT_IGNORE, id="ignore-the-loop-state"),
    pytest.param(_a_submodule_declared, ROOT_MODULES, id="modules"),
    pytest.param(_topic_attributes, TOPIC_ATTRIBUTES, id="a-topics-attributes"),
    pytest.param(_machine_folder_ignore, MACHINE_FOLDER_IGNORE, id="in-a-machine-folder"),
    pytest.param(_root_ignore_deleted, ROOT_IGNORE, id="deleted"),
    pytest.param(_upper_case_attributes, UPPER_CASE_ATTRIBUTES, id="upper-case"),
)


def _a_band_in_use(vault: Path) -> None:
    set_by_hand(vault, BASELINE)
    put_a_band_in_use(vault)


def _merge_refused(vault: Path, branch: str) -> bool:
    try:
        VaultVcs(vault).merge_branch(
            branch, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )
    except MachineRecordMergeError:
        return True
    return False


def _the_gates_bookkeeping_write(vault: Path) -> None:
    store = LocalFSStore(vault)
    stored = read_loop_state(store, TOPIC)
    assert stored is not None, "the loop state reads as absent"
    write_loop_state(store, vault, stored, principal=gate_principal(AN_AGENT))


def _a_persons_band_adoption(vault: Path) -> None:
    store = LocalFSStore(vault)
    stored = read_loop_state(store, TOPIC)
    assert stored is not None, "the loop state reads as absent"
    write_loop_state(
        store,
        vault,
        stored.model_copy(update={"band": band()}),
        operation=TransactionOperation.BAND_ADOPT,
        principal=TEST_PRINCIPAL,
    )


def test_a_merged_utf16_attribute_cannot_take_the_band_out_of_use(template_vault: Path) -> None:
    _a_band_in_use(template_vault)
    _branch_doing(template_vault, SIDE, _loop_state_read_as_utf16)

    refused = _merge_refused(template_vault, SIDE)
    _the_gates_bookkeeping_write(template_vault)
    _a_persons_band_adoption(template_vault)

    assert refused, "the merge of a UTF-16 attribute for the loop state went through"
    assert _band_in_use(template_vault)


@pytest.mark.parametrize(("change", "refused_path"), CONTROL_FILE_CHANGES)
def test_a_branch_changing_a_git_control_file_is_refused_naming_it(
    template_vault: Path, change: Callable[[Path], None], refused_path: str
) -> None:
    _a_band_in_use(template_vault)
    _branch_doing(template_vault, SIDE, change)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=WHAT_IT_IS) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (refused_path,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert _band_in_use(template_vault)


@pytest.mark.parametrize(("refuse", "branch"), CALLERS)
def test_every_caller_refuses_a_branch_changing_the_attributes(
    template_vault: Path, refuse: Callable[[Path, str], str], branch: str
) -> None:
    _branch_doing(template_vault, branch, _loop_state_read_as_utf16)
    before = VaultVcs(template_vault).head_sha()

    message = refuse(template_vault, branch)

    assert ROOT_ATTRIBUTES in message and WHAT_IT_IS in message, message
    assert VaultVcs(template_vault).head_sha() == before


def test_the_gate_refuses_a_candidate_changing_the_attributes(template_vault: Path) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version="fake-merge-guard")
    _branch_doing(template_vault, CANDIDATE, _loop_state_ignored)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.90), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert ROOT_IGNORE in refused.value.message


def test_the_observe_merge_refuses_an_evaluation_changing_the_attributes(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate(0.70, stand_in=_topic_attributes),
        principal=AN_AGENT,
    )
    _stage(template_vault, CONTENT_PAGE, "# observed\n")
    run_git(template_vault, "commit", "-m", "test: content")

    with pytest.raises(MachineRecordMergeError) as refused:
        runner.observe_default()

    assert refused.value.paths == (TOPIC_ATTRIBUTES,)


def test_an_ordinary_branch_touching_no_control_file_still_merges(template_vault: Path) -> None:
    _branch_doing(template_vault, SIDE, lambda root: _stage(root, f"{TOPIC}/more.md", "# more\n"))
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert tip == vcs.ref_sha(SIDE)


def _a_persons_attributes_commit(vault: Path) -> None:
    _append(vault, ROOT_ATTRIBUTES, "*.png binary\n")
    run_git(vault, "commit", "-m", "a person: png files are binary")


def test_a_persons_own_commit_of_the_attributes_does_not_count_against_an_earlier_branch(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, SIDE, lambda root: _stage(root, f"{TOPIC}/more.md", "# more\n"))
    _a_persons_attributes_commit(template_vault)
    persons = (template_vault / ROOT_ATTRIBUTES).read_text(encoding="utf-8")
    vcs = VaultVcs(template_vault)

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert (template_vault / f"{TOPIC}/more.md").exists(), "the branch's page did not merge"
    assert (template_vault / ROOT_ATTRIBUTES).read_text(encoding="utf-8") == persons


def test_a_criss_cross_branch_undoing_a_persons_attributes_is_refused_on_what_is_staged(
    template_vault: Path,
) -> None:
    _criss_cross(
        template_vault, SIDE, _a_persons_attributes_commit, ROOT_ATTRIBUTES, person_first=True
    )
    persons = (template_vault / ROOT_ATTRIBUTES).read_text(encoding="utf-8")
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=WHAT_IT_IS) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (ROOT_ATTRIBUTES,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert (template_vault / ROOT_ATTRIBUTES).read_text(encoding="utf-8") == persons
