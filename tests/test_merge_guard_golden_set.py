"""No merge into the default branch changes a topic's frozen golden set.

The golden set (``golden.jsonl`` and its ``MANIFEST.json`` in the topic's
``.knotica/datasets/``) is written only by a person's freeze. A band in use was measured on
the golden set in force, so a merged golden set would make that band stale: out of use,
with no person's act. ``merge_branch`` refuses such a branch, naming the file, before git
merges anything, as it refuses a forged loop state (``test_merge_guard.py``, whose branch
builders and scripted evaluation this file shares).

Only the branch's net change since its fork counts, and only those two files at that
folder: the review's staging files, the training set and a compile's own ``MANIFEST.json``
still merge, and so does a branch that forked before a person froze a new golden set.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.band import InUse, band_status
from knotica.core.compile_promote import compile_promote
from knotica.core.errors import KnoticaError
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.golden_review import REVIEWED_NAME
from knotica.core.loop import LoopRunner
from knotica.core.loop_promote import loop_promote
from knotica.core.loop_state import read_loop_state
from knotica.core.operation_classes import MergeOperation
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.evals.golden import freeze
from knotica.evals.golden.contract import (
    golden_dataset_path,
    golden_manifest_path,
    golden_staging_path,
)
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.store import LocalFSStore
from support.bands import put_a_band_in_use
from support.baseline_moved import HARNESS as BAND_HARNESS
from support.baseline_moved import set_by_hand
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_merge_guard import (
    AN_AGENT,
    BASELINE,
    CANDIDATE,
    COMPILE_BRANCH,
    CONTENT_PAGE,
    RESULT_BRANCH,
    SIDE,
    TOPIC,
    _branch_carrying,
    _branch_doing,
    _commit_file,
    _evaluate,
    _link,
    _stage,
)


# --- a topic's frozen golden set: only a person's freeze changes it -------------------
#
# The band in use was measured on the golden set in force; a merged golden set would make
# it stale, taking it out of use with no person's act. Each refusal below starts from a
# topic with a band in use and ends with that band still in use.

GOLDEN_SET = golden_dataset_path(TOPIC)
GOLDEN_MANIFEST = golden_manifest_path(TOPIC)
NEW_TOPICS_GOLDEN_SET = golden_dataset_path("new-topic")
NEW_TOPICS_DATASETS = NEW_TOPICS_GOLDEN_SET.rsplit("/", 1)[0]
REPLACED_MANIFEST = json.dumps({"sha256": "b" * 64})
GOLDEN_SET_REFUSAL = "a topic's frozen golden set"


def _with_a_band_in_use(vault: Path) -> None:
    set_by_hand(vault, BASELINE)
    put_a_band_in_use(vault)
    assert _band_in_use(vault)


def _band_in_use(vault: Path) -> bool:
    store = LocalFSStore(vault)
    state = read_loop_state(store, TOPIC)
    assert state is not None
    golden_in_force = read_golden_manifest_sha(store, TOPIC)
    status = band_status(state.band, state.baseline_harness_version, golden_in_force)
    return isinstance(status, InUse)


def _replace_the_manifest(root: Path) -> None:
    _stage(root, GOLDEN_MANIFEST, REPLACED_MANIFEST)


def _replace_the_questions(root: Path) -> None:
    _stage(root, GOLDEN_SET, '{"id": "forged"}\n')


def _delete_the_manifest(root: Path) -> None:
    run_git(root, "rm", "-q", "--", GOLDEN_MANIFEST)


def _add_a_golden_set_to_a_topic_with_none(root: Path) -> None:
    _stage(root, NEW_TOPICS_GOLDEN_SET, '{"id": "forged"}\n')


def _upper_case_golden_set(root: Path) -> None:
    _stage(root, "new-topic/.KNOTICA/Datasets/GOLDEN.JSONL", '{"id": "forged"}\n')


def _link_for_the_datasets_folder(root: Path) -> None:
    _stage(root, "outside/golden/golden.jsonl", '{"id": "forged"}\n')
    _link(root, NEW_TOPICS_DATASETS, "../../outside/golden")


def _file_for_the_datasets_folder(root: Path) -> None:
    _stage(root, NEW_TOPICS_DATASETS, "not a folder\n")


GOLDEN_SET_CHANGES = (
    pytest.param(_replace_the_manifest, GOLDEN_MANIFEST, GOLDEN_SET_REFUSAL, id="manifest"),
    pytest.param(_replace_the_questions, GOLDEN_SET, GOLDEN_SET_REFUSAL, id="questions"),
    pytest.param(_delete_the_manifest, GOLDEN_MANIFEST, GOLDEN_SET_REFUSAL, id="deleted"),
    pytest.param(
        _add_a_golden_set_to_a_topic_with_none,
        NEW_TOPICS_GOLDEN_SET,
        GOLDEN_SET_REFUSAL,
        id="a-topic-with-none",
    ),
    pytest.param(
        _upper_case_golden_set,
        "new-topic/.KNOTICA/Datasets/GOLDEN.JSONL",
        GOLDEN_SET_REFUSAL,
        id="upper-case",
    ),
    pytest.param(
        _link_for_the_datasets_folder,
        NEW_TOPICS_DATASETS,
        "a link where a topic's datasets folder belongs",
        id="a-link-for-the-datasets-folder",
    ),
    pytest.param(
        _file_for_the_datasets_folder,
        NEW_TOPICS_DATASETS,
        "a file where a topic's datasets folder belongs",
        id="a-file-for-the-datasets-folder",
    ),
)


@pytest.mark.parametrize(("change", "refused_path", "what"), GOLDEN_SET_CHANGES)
def test_a_branch_that_changes_a_topics_golden_set_is_refused_and_the_band_stays_in_use(
    template_vault: Path, change: Callable[[Path], None], refused_path: str, what: str
) -> None:
    _with_a_band_in_use(template_vault)
    _branch_doing(template_vault, SIDE, change)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.refused == ((refused_path, what),)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert _band_in_use(template_vault)


def test_a_refused_golden_set_is_named_as_a_topics_frozen_golden_set(
    template_vault: Path,
) -> None:
    _with_a_band_in_use(template_vault)
    _branch_doing(template_vault, SIDE, _replace_the_manifest)

    with pytest.raises(MachineRecordMergeError, match=f"{GOLDEN_MANIFEST} \\({GOLDEN_SET_REFUSAL}"):
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )


def _promote_as_a_person(vault: Path) -> str:
    result = loop_promote(
        LocalFSStore(vault), vault, TOPIC, RESULT_BRANCH, apply=True, principal=TEST_PRINCIPAL
    )
    return result["error"]["message"]


def _promote_through_the_dispatcher(vault: Path) -> str:
    with pytest.raises(KnoticaError) as refused:
        _dispatch_payload(
            LocalFSStore(vault),
            vault,
            action="promote_loop",
            topic=TOPIC,
            branch=RESULT_BRANCH,
            kind="",
            mode="apply",
            principal=AN_AGENT,
        )
    return refused.value.message


def _compile_promote(vault: Path) -> str:
    result = compile_promote(
        LocalFSStore(vault), vault, TOPIC, COMPILE_BRANCH, apply=True, principal=TEST_PRINCIPAL
    )
    return result["error"]["message"]


@pytest.mark.parametrize(
    ("branch", "promote"),
    (
        pytest.param(RESULT_BRANCH, _promote_as_a_person, id="loop-promote"),
        pytest.param(RESULT_BRANCH, _promote_through_the_dispatcher, id="branches-dispatcher"),
        pytest.param(COMPILE_BRANCH, _compile_promote, id="compile-promote"),
    ),
)
def test_a_promote_of_a_branch_that_replaces_the_golden_set_is_refused_and_the_band_stays(
    template_vault: Path, branch: str, promote: Callable[[Path], str]
) -> None:
    _with_a_band_in_use(template_vault)
    _branch_doing(template_vault, branch, _replace_the_manifest)
    before = VaultVcs(template_vault).head_sha()

    message = promote(template_vault)

    assert GOLDEN_MANIFEST in message and GOLDEN_SET_REFUSAL in message, message
    assert VaultVcs(template_vault).head_sha() == before
    assert _band_in_use(template_vault)


def test_the_observe_merge_refuses_an_evaluation_that_replaces_the_golden_set(
    template_vault: Path,
) -> None:
    _with_a_band_in_use(template_vault)
    evaluate = _evaluate(0.70, stand_in=_replace_the_manifest, harness=BAND_HARNESS)
    runner = LoopRunner(template_vault, TOPIC, evaluate=evaluate, principal=AN_AGENT)
    _commit_file(template_vault, CONTENT_PAGE, "# observed\n", "test: content")

    with pytest.raises(MachineRecordMergeError) as refused:
        runner.observe_default()

    assert refused.value.paths == (GOLDEN_MANIFEST,)
    assert not VaultVcs(template_vault).is_merge_in_progress()
    assert _band_in_use(template_vault)


def test_the_gate_refuses_to_keep_a_candidate_that_replaces_the_golden_set(
    template_vault: Path,
) -> None:
    _with_a_band_in_use(template_vault)
    _branch_doing(template_vault, CANDIDATE, _replace_the_manifest)
    evaluate = _evaluate(0.70, harness=BAND_HARNESS)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=evaluate, branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert GOLDEN_MANIFEST in refused.value.message
    assert not (template_vault / CONTENT_PAGE).exists()
    assert _band_in_use(template_vault)


# --- what still merges beside the golden set --------------------------------------------


@pytest.mark.parametrize(
    "relative",
    (
        pytest.param(golden_staging_path(TOPIC), id="the-review-staging"),
        pytest.param(f"{GOLDEN_SET.rsplit('/', 1)[0]}/{REVIEWED_NAME}", id="the-reviewed-staging"),
        pytest.param(qa_dataset_path(TOPIC), id="the-training-set"),
        pytest.param(f"{TOPIC}/.knotica/compiled/MANIFEST.json", id="a-compiles-manifest"),
    ),
)
def test_a_branch_that_changes_the_other_files_beside_the_golden_set_still_merges(
    template_vault: Path, relative: str
) -> None:
    _with_a_band_in_use(template_vault)

    def carry(root: Path) -> None:
        # The vault ignores the review's staging file; a branch built outside can force it in.
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text('{"id": "q"}\n', encoding="utf-8")
        run_git(root, "add", "--force", "--", relative)

    _branch_doing(template_vault, SIDE, carry)
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert relative in run_git(template_vault, "ls-files", "--", relative)
    assert _band_in_use(template_vault)


def test_a_branch_that_changes_the_golden_set_and_changes_it_back_still_merges(
    template_vault: Path,
) -> None:
    _with_a_band_in_use(template_vault)
    as_frozen = (template_vault / GOLDEN_MANIFEST).read_text(encoding="utf-8")

    def change_and_change_back(root: Path) -> None:
        _replace_the_manifest(root)
        run_git(root, "commit", "-m", "outside: replace")
        _stage(root, GOLDEN_MANIFEST, as_frozen)

    _branch_doing(template_vault, SIDE, change_and_change_back)
    vcs = VaultVcs(template_vault)

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert (template_vault / CONTENT_PAGE).exists()
    assert _band_in_use(template_vault)


def test_a_branch_that_carries_the_golden_set_as_it_found_it_still_merges(
    template_vault: Path,
) -> None:
    _with_a_band_in_use(template_vault)
    _branch_carrying(template_vault, SIDE, f"{TOPIC}/another-page.md", "# another\n")
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert _band_in_use(template_vault)


@pytest.mark.filterwarnings("ignore::knotica.evals.golden.GoldenSetFloorWarning")
def test_a_golden_set_a_person_froze_after_a_branch_forked_does_not_count_against_it(
    template_vault: Path,
) -> None:
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    _commit_file(template_vault, CONTENT_PAGE, "# a page\n", "outside: page")
    vcs.checkout_branch(default)
    accepted = [{"question": "What did the person freeze?", "reference_answer": "A golden set."}]
    freeze(LocalFSStore(template_vault), template_vault, TOPIC, accepted, TEST_PRINCIPAL)

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.OBSERVE_MERGE)

    assert (template_vault / CONTENT_PAGE).exists()
    assert "What did the person freeze?" in (template_vault / GOLDEN_SET).read_text("utf-8")
