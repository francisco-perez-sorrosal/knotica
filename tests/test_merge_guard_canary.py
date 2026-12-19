"""No merge into the default branch changes a topic's canary folder or its golden review's file.

A canary's files, its readings, its measurements and its state are written only by the
canary's own acts, and the golden review's ``golden.staging.reviewed.jsonl`` only by the
review's own save: a merged one would reach the default branch past every writer's guard.
``merge_branch`` refuses such a branch, naming the path and what it is and nothing of the
file's content, before git merges anything, as it refuses a forged loop state
(``test_merge_guard.py``, whose branch builders this file shares). Every file in a test is
invented.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_merge_guard import (
    AN_AGENT,
    AUTONOMY,
    AUTONOMY_REFUSAL,
    CONTENT_PAGE,
    NOISE_RECORD,
    RESULT_BRANCH,
    SIDE,
    TOPIC,
    _branch_doing,
    _commit_file,
    _link,
    _stage,
)

from knotica.core.golden_review import REVIEWED_NAME
from knotica.core.loop_promote import loop_promote
from knotica.core.operation_classes import MergeOperation
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.vault_layout import CANARY_DIR
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.store import LocalFSStore

CANARY_FOLDER = f"{TOPIC}/.knotica/{CANARY_DIR}"
CANARY_FILE = f"{CANARY_FOLDER}/canary.jsonl"
CANARY_MANIFEST = f"{CANARY_FOLDER}/MANIFEST.json"
NEW_TOPICS_CANARY_FOLDER = f"new-topic/.knotica/{CANARY_DIR}"
REVIEWED_FILE = f"{TOPIC}/.knotica/datasets/{REVIEWED_NAME}"
FORMAT_RECORD = ".knotica/format.json"
A_CONTENT_MARKER = "zqforged-content"
FORGED = f'{{"question": "{A_CONTENT_MARKER}"}}\n'

CANARY_REFUSAL = "a file of a topic's canary folder"
REVIEWED_REFUSAL = "a topic's reviewed golden candidates"


def _with_a_canary(vault: Path) -> None:
    _commit_file(vault, CANARY_FILE, '{"id": "c1"}\n', "test: a canary")
    _commit_file(vault, CANARY_MANIFEST, '{"split": "canary"}\n', "test: its manifest")


def _force(root: Path, relative: str, body: str) -> None:
    """Stage a file the vault ignores, as a branch built outside knotica can."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--force", "--", relative)


def _add_the_questions(root: Path) -> None:
    _force(root, CANARY_FILE, FORGED)


def _replace_the_manifest(root: Path) -> None:
    _stage(root, CANARY_MANIFEST, FORGED)


def _delete_the_questions(root: Path) -> None:
    run_git(root, "rm", "-q", "--", CANARY_FILE)


def _add_a_reading(root: Path) -> None:
    _force(root, f"{CANARY_FOLDER}/readings/r1.json", FORGED)


def _add_the_state(root: Path) -> None:
    _force(root, f"{CANARY_FOLDER}/state.json", FORGED)


def _add_a_local_file(root: Path) -> None:
    _force(root, f"{CANARY_FOLDER}/canary.staging.jsonl", FORGED)


def _add_the_review_sheet(root: Path) -> None:
    _force(root, f"{CANARY_FOLDER}/canary.review.md", FORGED)


def _add_an_upper_case_canary(root: Path) -> None:
    _force(root, "new-topic/.KNOTICA/CANARY/Canary.JSONL", FORGED)


def _add_the_reviewed_file(root: Path) -> None:
    _force(root, REVIEWED_FILE, FORGED)


def _add_an_upper_case_reviewed_file(root: Path) -> None:
    _force(root, f"new-topic/.knotica/DATASETS/{REVIEWED_NAME.upper()}", FORGED)


def _link_for_the_canary_folder(root: Path) -> None:
    _stage(root, "outside/canary/canary.jsonl", FORGED)
    _link(root, NEW_TOPICS_CANARY_FOLDER, "../../outside/canary")


def _file_for_the_canary_folder(root: Path) -> None:
    _stage(root, NEW_TOPICS_CANARY_FOLDER, "not a folder\n")


CHANGES = (
    pytest.param(_add_the_questions, CANARY_FILE, CANARY_REFUSAL, id="the-questions"),
    pytest.param(_replace_the_manifest, CANARY_MANIFEST, CANARY_REFUSAL, id="the-manifest"),
    pytest.param(_delete_the_questions, CANARY_FILE, CANARY_REFUSAL, id="a-deletion"),
    pytest.param(
        _add_a_reading, f"{CANARY_FOLDER}/readings/r1.json", CANARY_REFUSAL, id="a-reading"
    ),
    pytest.param(_add_the_state, f"{CANARY_FOLDER}/state.json", CANARY_REFUSAL, id="the-state"),
    pytest.param(
        _add_a_local_file,
        f"{CANARY_FOLDER}/canary.staging.jsonl",
        CANARY_REFUSAL,
        id="a-local-file",
    ),
    pytest.param(
        _add_the_review_sheet,
        f"{CANARY_FOLDER}/canary.review.md",
        CANARY_REFUSAL,
        id="the-review-sheet",
    ),
    pytest.param(
        _add_an_upper_case_canary,
        "new-topic/.KNOTICA/CANARY/Canary.JSONL",
        CANARY_REFUSAL,
        id="upper-case",
    ),
    pytest.param(_add_the_reviewed_file, REVIEWED_FILE, REVIEWED_REFUSAL, id="the-reviewed-file"),
    pytest.param(
        _add_an_upper_case_reviewed_file,
        f"new-topic/.knotica/DATASETS/{REVIEWED_NAME.upper()}",
        REVIEWED_REFUSAL,
        id="the-reviewed-file-upper-case",
    ),
    pytest.param(
        _link_for_the_canary_folder,
        NEW_TOPICS_CANARY_FOLDER,
        "a link where a topic's canary folder belongs",
        id="a-link-for-the-canary-folder",
    ),
    pytest.param(
        _file_for_the_canary_folder,
        NEW_TOPICS_CANARY_FOLDER,
        "a file where a topic's canary folder belongs",
        id="a-file-for-the-canary-folder",
    ),
)


@pytest.mark.parametrize("operation", (MergeOperation.GATE_MERGE, MergeOperation.LOOP_PROMOTE))
@pytest.mark.parametrize(("change", "refused_path", "what"), CHANGES)
def test_a_branch_that_changes_a_canary_file_or_the_reviewed_file_is_refused_naming_it(
    template_vault: Path,
    change: Callable[[Path], None],
    refused_path: str,
    what: str,
    operation: MergeOperation,
) -> None:
    _with_a_canary(template_vault)
    _branch_doing(template_vault, SIDE, change)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=operation)

    assert refused.value.refused == ((refused_path, what),)
    assert A_CONTENT_MARKER not in str(refused.value)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert not (template_vault / CONTENT_PAGE).exists()


def test_a_promote_of_a_branch_that_changes_the_canary_is_refused_naming_the_file(
    template_vault: Path,
) -> None:
    _with_a_canary(template_vault)
    _branch_doing(template_vault, RESULT_BRANCH, _replace_the_manifest)
    before = VaultVcs(template_vault).head_sha()

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    message = result["error"]["message"]
    assert CANARY_MANIFEST in message and CANARY_REFUSAL in message, message
    assert A_CONTENT_MARKER not in message
    assert VaultVcs(template_vault).head_sha() == before


def _add_every_kind_of_record_at_once(root: Path) -> None:
    _force(root, CANARY_FILE, FORGED)
    _force(root, REVIEWED_FILE, FORGED)
    _force(root, NOISE_RECORD, FORGED)
    _force(root, AUTONOMY, FORGED)
    _force(root, FORMAT_RECORD, FORGED)


def test_a_refusal_names_every_path_it_refuses_and_a_record_refused_before_stays_refused(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, SIDE, _add_every_kind_of_record_at_once)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert set(refused.value.refused) == {
        (CANARY_FILE, CANARY_REFUSAL),
        (REVIEWED_FILE, REVIEWED_REFUSAL),
        (NOISE_RECORD, "a measurement record"),
        (AUTONOMY, AUTONOMY_REFUSAL),
        (FORMAT_RECORD, "the vault's format record"),
    }


# --- what still merges beside them -------------------------------------------------------


def _add_what_only_resembles_them(root: Path) -> None:
    _stage(root, f"{TOPIC}/{CANARY_DIR}/page.md", "# a page about canaries\n")
    _stage(root, f"{TOPIC}/.knotica/{CANARY_DIR}x/other.md", "# beside\n")
    _force(root, f"{TOPIC}/.knotica/datasets/golden.staging.jsonl", FORGED)
    _force(root, qa_dataset_path(TOPIC), FORGED)


def test_a_branch_that_changes_only_what_resembles_them_still_merges(template_vault: Path) -> None:
    _with_a_canary(template_vault)
    _branch_doing(template_vault, SIDE, _add_what_only_resembles_them)
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / f"{TOPIC}/{CANARY_DIR}/page.md").is_file()
    assert (template_vault / CANARY_FILE).read_text(encoding="utf-8") == '{"id": "c1"}\n'
