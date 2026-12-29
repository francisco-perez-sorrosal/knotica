"""No merge into the default branch brings in a topic's loop state or a measurement record.

Both are written on the default branch by their own writers, under the vault lock and
behind the writer's guards. A branch built outside knotica could otherwise carry a
baseline, a band or a measurement past every one of those guards, so ``merge_branch``
reads what the branch changes since it forked and refuses, naming the file, before git
merges anything. Every caller that merges is driven here with a forged branch: the
observe merge, the gate, a person's loop promote (directly and through the branches
dispatcher) and a compile promote.

What the incoming side changes is read from the fork point, so a loop state the default
branch itself wrote after a branch forked never counts against that branch.

The store reads through a link, so a link (or a gitlink) standing where a topic's folder,
its machine folder or anything in it belongs would carry a forged state or record under
an unprotected name; so would a file where the machine folder or its records folder
belongs block their writers. Those tests start from a topic with no loop state and no
record yet, where no protected file has to be deleted for the stand-in to land.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.compile_promote import compile_promote
from knotica.core.autonomy import autonomy_path
from knotica.core.floors.switch import floors_switch_path
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.record import charter_path, goals_path
from knotica.core.loop import LoopRunner, wrap_harness_result
from knotica.core.loop_promote import loop_promote
from knotica.core.loop_state import loop_state_path, read_loop_state
from knotica.core.operation_classes import MergeOperation
from knotica.core.principal import Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.evals.harness import EvalRunResult
from knotica.mcp_server.tools_dispatch_branches import _dispatch_payload
from knotica.store import LocalFSStore
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

TOPIC = "agentic-systems"
HARNESS = "fake-merge-guard"
BASELINE = 0.50
LOOP_STATE = loop_state_path(TOPIC)
NOISE_RECORD = f"{TOPIC}/.knotica/noise/20261208T101500Z-0a1b2c3d.json"
VERDICT_RECORD = f"{TOPIC}/.knotica/verdicts/{TOPIC}.0123456789ab.5be01c9a.json"
AUTONOMY = autonomy_path(TOPIC)
AUTONOMY_REFUSAL = "a topic's autonomy switch"
SWITCHES = (
    pytest.param(AUTONOMY, AUTONOMY_REFUSAL, id="autonomy"),
    pytest.param(floors_switch_path(TOPIC), "a topic's floors switch", id="floors"),
)
GOALS_RECORDS = (
    pytest.param(goals_path(TOPIC), "a topic's goals record", id="goals"),
    pytest.param(charter_path(TOPIC), "a topic's charter", id="charter"),
)
APPROVED = json.dumps({"schema_version": 1, "goals": []})
SWITCHED_ON = json.dumps({"schema_version": 1, "state": "on"})
SWITCHED_OFF = json.dumps({"schema_version": 1, "state": "off"})
CONTENT_PAGE = f"{TOPIC}/forged-branch-page.md"
SIDE = "outside/forged"
RESULT_BRANCH = "loop/r/0123456789ab"
COMPILE_BRANCH = f"compile/{TOPIC}/0123456789ab"
CANDIDATE = "loop/c/forged"
AN_AGENT = Principal("agent", "claude-code", "mcp")
FORGED_LOOP_STATE = json.dumps(
    {"schema_version": 1, "topic": TOPIC, "baseline_scalar": 0.99, "baseline_harness": HARNESS}
)


# --- building a branch outside knotica -------------------------------------------------


def _commit_file(root: Path, relative: str, body: str, message: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)
    run_git(root, "commit", "-m", message)


def _branch_carrying(vault: Path, branch: str, relative: str, body: str) -> None:
    """Fork ``branch`` from the default branch, commit one file on it, come back."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(branch, default)
    vcs.checkout_branch(branch)
    _commit_file(vault, CONTENT_PAGE, "# a page\n", "outside: page")
    _commit_file(vault, relative, body, "outside: forged")
    vcs.checkout_branch(default)


def _branch_doing(vault: Path, branch: str, act: Callable[[Path], None]) -> None:
    """Fork ``branch``, commit a page and then whatever ``act`` stages, come back."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(branch, default)
    vcs.checkout_branch(branch)
    _commit_file(vault, CONTENT_PAGE, "# a page\n", "outside: page")
    act(vault)
    run_git(vault, "commit", "-m", "outside: stand-in")
    vcs.checkout_branch(default)


def _head_and_file(vault: Path, relative: str) -> tuple[str, bool]:
    return VaultVcs(vault).head_sha(), (vault / relative).exists()


# --- the guard itself -------------------------------------------------------------------


def test_merging_a_branch_that_forges_a_topics_loop_state_is_refused_naming_the_file(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, SIDE, LOOP_STATE, FORGED_LOOP_STATE)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=LOOP_STATE) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (LOOP_STATE,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)


@pytest.mark.parametrize("record", (NOISE_RECORD, VERDICT_RECORD), ids=("noise", "verdict"))
def test_merging_a_branch_that_carries_a_runs_record_is_refused_naming_the_file(
    template_vault: Path, record: str
) -> None:
    _branch_carrying(template_vault, SIDE, record, "{}\n")
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=record):
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert _head_and_file(template_vault, record) == (before, False)


@pytest.mark.parametrize(
    "change",
    (
        pytest.param(lambda root: _stage(root, VERDICT_RECORD, "{ }\n"), id="rewritten"),
        pytest.param(lambda root: run_git(root, "rm", "-q", "--", VERDICT_RECORD), id="removed"),
    ),
)
def test_a_branch_that_rewrites_or_removes_a_verdict_the_gate_recorded_is_refused(
    template_vault: Path, change: Callable[[Path], None]
) -> None:
    _commit_file(template_vault, VERDICT_RECORD, "{}\n", "test: the gate's verdict")
    _branch_doing(template_vault, SIDE, change)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert refused.value.refused == ((VERDICT_RECORD, "the record of a candidate's verdict"),)


@pytest.mark.parametrize(("switch", "refusal"), SWITCHES)
def test_merging_a_branch_that_turns_a_topics_switch_on_is_refused_naming_it_and_its_kind(
    template_vault: Path, switch: str, refusal: str
) -> None:
    _branch_carrying(template_vault, SIDE, switch, SWITCHED_ON)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=switch) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert refused.value.refused == ((switch, refusal),)
    assert _head_and_file(template_vault, switch) == (before, False)
    assert not vcs.is_merge_in_progress()


def _rewrite_the_switch(root: Path, switch: str) -> None:
    _stage(root, switch, SWITCHED_OFF)


def _delete_the_switch(root: Path, switch: str) -> None:
    run_git(root, "rm", "-q", "--", switch)


@pytest.mark.parametrize(("switch", "refusal"), SWITCHES)
@pytest.mark.parametrize("change", (_rewrite_the_switch, _delete_the_switch))
def test_a_branch_that_rewrites_or_deletes_a_switch_a_person_made_is_refused(
    template_vault: Path, change: Callable[[Path, str], None], switch: str, refusal: str
) -> None:
    _commit_file(template_vault, switch, SWITCHED_ON, "test: a person switched it on")
    _branch_doing(template_vault, SIDE, lambda root: change(root, switch))
    vcs = VaultVcs(template_vault)

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.refused == ((switch, refusal),)
    assert (template_vault / switch).read_text(encoding="utf-8") == SWITCHED_ON


@pytest.mark.parametrize(("record", "refusal"), GOALS_RECORDS)
def test_merging_a_branch_that_forges_a_goals_record_is_refused_naming_it_and_its_kind(
    template_vault: Path, record: str, refusal: str
) -> None:
    _branch_carrying(template_vault, SIDE, record, APPROVED)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError, match=record) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert refused.value.refused == ((record, refusal),)
    assert _head_and_file(template_vault, record) == (before, False)
    assert not vcs.is_merge_in_progress()


@pytest.mark.parametrize(("record", "refusal"), GOALS_RECORDS)
@pytest.mark.parametrize("change", ("rewrite", "delete"))
def test_a_branch_that_rewrites_or_deletes_a_goals_record_a_person_approved_is_refused(
    template_vault: Path, record: str, refusal: str, change: str
) -> None:
    _commit_file(template_vault, record, APPROVED, "test: an approval")
    act = (
        (lambda root: _stage(root, record, "{}"))
        if change == "rewrite"
        else (lambda root: run_git(root, "rm", "-q", "--", record))
    )
    _branch_doing(template_vault, SIDE, act)
    vcs = VaultVcs(template_vault)

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.refused == ((record, refusal),)
    assert (template_vault / record).read_text(encoding="utf-8") == APPROVED


@pytest.mark.parametrize(("record", "refusal"), GOALS_RECORDS)
def test_a_branch_that_stands_a_link_in_for_a_goals_record_is_refused_as_a_link(
    template_vault: Path, record: str, refusal: str
) -> None:
    _branch_doing(template_vault, SIDE, lambda root: _link(root, record, "../agent-memory.md"))
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.refused == ((record, refusal),)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)


@pytest.mark.parametrize(
    "record", (goals_path(TOPIC), charter_path(TOPIC)), ids=("goals", "charter")
)
def test_a_branch_changing_neither_goals_record_merges_beside_a_person_approval(
    template_vault: Path, record: str
) -> None:
    _commit_file(template_vault, record, APPROVED, "test: an approval")
    _branch_carrying(template_vault, SIDE, f"{TOPIC}/.knotica/metrics.jsonl", "{}\n")

    VaultVcs(template_vault).merge_branch(
        SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE
    )

    assert (template_vault / record).read_text(encoding="utf-8") == APPROVED
    assert (template_vault / CONTENT_PAGE).exists()


def test_a_branch_carrying_the_loop_state_under_another_case_is_refused(
    template_vault: Path,
) -> None:
    # A case-insensitive filesystem writes this spelling onto the real loop state.
    upper_case = f"{TOPIC}/.knotica/LOOP-STATE.JSON"
    _branch_carrying(template_vault, SIDE, upper_case, FORGED_LOOP_STATE)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert refused.value.paths == (upper_case,)


def test_a_loop_state_under_a_topic_named_outside_ascii_is_read_unquoted_and_refused(
    template_vault: Path,
) -> None:
    # git quotes a non-ASCII path by default; a quoted path ends in a quote, not the name.
    forged = loop_state_path("t\N{LATIN SMALL LETTER O WITH ACUTE}pico")
    _branch_carrying(template_vault, SIDE, forged, FORGED_LOOP_STATE)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert refused.value.paths == (forged,)


def test_a_branch_that_renames_the_loop_state_away_is_refused_naming_the_loop_state(
    template_vault: Path,
) -> None:
    _commit_file(template_vault, LOOP_STATE, FORGED_LOOP_STATE, "default: its own state")
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    run_git(template_vault, "mv", LOOP_STATE, f"{LOOP_STATE}.bak")
    run_git(template_vault, "commit", "-m", "outside: move the state away")
    vcs.checkout_branch(default)

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert refused.value.paths == (LOOP_STATE,)
    assert (template_vault / LOOP_STATE).exists()


def test_an_ordinary_content_branch_still_merges(template_vault: Path) -> None:
    _branch_carrying(template_vault, SIDE, f"{TOPIC}/.knotica/metrics.jsonl", "{}\n")
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / CONTENT_PAGE).exists()


def test_a_loop_state_the_default_branch_wrote_after_the_fork_does_not_count_against_a_branch(
    template_vault: Path,
) -> None:
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    _commit_file(template_vault, CONTENT_PAGE, "# a page\n", "outside: page")
    vcs.checkout_branch(default)
    _commit_file(template_vault, LOOP_STATE, FORGED_LOOP_STATE, "default: its own state")

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.OBSERVE_MERGE)

    assert (template_vault / CONTENT_PAGE).exists()


# --- a link or a file standing in for the folders the records are read through --------

MACHINE_FOLDER = f"{TOPIC}/.knotica"
NOISE_FOLDER = f"{MACHINE_FOLDER}/noise"
FORGED_RECORD = "20261210T000000Z-feedf00d.json"


def _stage(root: Path, relative: str, body: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(root, "add", "--", relative)


def _link(root: Path, relative: str, target: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)
    run_git(root, "add", "--", relative)


def _machine_folder_linked_to_a_forged_state(root: Path) -> None:
    run_git(root, "mv", MACHINE_FOLDER, f"{TOPIC}/stash")
    _stage(root, f"{TOPIC}/stash/loop-state.json", FORGED_LOOP_STATE)
    _link(root, MACHINE_FOLDER, "stash")


def _new_topics_machine_folder_linked(root: Path) -> None:
    _stage(root, "outside/stash/loop-state.json", FORGED_LOOP_STATE)
    _link(root, "new-topic/.knotica", "../outside/stash")


def _records_folder_linked_to_forged_records(root: Path) -> None:
    _stage(root, f"{TOPIC}/forged-records/{FORGED_RECORD}", "{}\n")
    _link(root, NOISE_FOLDER, "../forged-records")


def _topic_linked_to_a_forged_topic(root: Path) -> None:
    _stage(root, "outside/deep/.knotica/loop-state.json", FORGED_LOOP_STATE)
    _link(root, "forged-topic", "outside/deep")


def _upper_case_machine_folder_linked(root: Path) -> None:
    _stage(root, "outside/stash/loop-state.json", FORGED_LOOP_STATE)
    _link(root, "new-topic/.KNOTICA", "../outside/stash")


def _link_elsewhere_in_the_machine_folder(root: Path) -> None:
    _link(root, f"{MACHINE_FOLDER}/metrics.jsonl", "../agent-memory.md")


def _gitlink_for_the_records_folder(root: Path) -> None:
    commit = VaultVcs(root).head_sha()
    run_git(root, "update-index", "--add", "--cacheinfo", f"160000,{commit},{NOISE_FOLDER}")


def _file_for_the_records_folder(root: Path) -> None:
    _stage(root, NOISE_FOLDER, "not a folder\n")


STAND_INS = (
    pytest.param(_machine_folder_linked_to_a_forged_state, MACHINE_FOLDER, id="machine-folder"),
    pytest.param(_new_topics_machine_folder_linked, "new-topic/.knotica", id="new-topic"),
    pytest.param(_records_folder_linked_to_forged_records, NOISE_FOLDER, id="records-folder"),
    pytest.param(_topic_linked_to_a_forged_topic, "forged-topic", id="topic-folder"),
    pytest.param(_upper_case_machine_folder_linked, "new-topic/.KNOTICA", id="upper-case"),
    pytest.param(
        _link_elsewhere_in_the_machine_folder, f"{MACHINE_FOLDER}/metrics.jsonl", id="elsewhere"
    ),
    pytest.param(_gitlink_for_the_records_folder, NOISE_FOLDER, id="gitlink"),
    pytest.param(_file_for_the_records_folder, NOISE_FOLDER, id="file-for-records-folder"),
)


@pytest.mark.parametrize(("stand_in", "refused_path"), STAND_INS)
def test_a_branch_standing_something_in_for_a_machine_folder_is_refused_naming_it(
    template_vault: Path, stand_in: Callable[[Path], None], refused_path: str
) -> None:
    _branch_doing(template_vault, SIDE, stand_in)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (refused_path,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert not (template_vault / CONTENT_PAGE).exists()


def test_a_refused_link_is_named_as_a_link_where_a_machine_folder_belongs(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, SIDE, _machine_folder_linked_to_a_forged_state)

    with pytest.raises(MachineRecordMergeError, match="a link where a topic's machine folder"):
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )


def test_a_content_branch_with_a_link_among_a_topics_pages_still_merges(
    template_vault: Path,
) -> None:
    _branch_doing(
        template_vault,
        SIDE,
        lambda root: _link(root, f"{TOPIC}/figures/memory.md", "../agent-memory.md"),
    )
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / f"{TOPIC}/figures/memory.md").is_symlink()


def test_a_link_a_branch_added_and_later_removed_does_not_count_against_it(
    template_vault: Path,
) -> None:
    def add_then_remove(root: Path) -> None:
        _link(root, NOISE_FOLDER, "../forged-records")
        run_git(root, "commit", "-m", "outside: link")
        run_git(root, "rm", "-q", "--", NOISE_FOLDER)

    _branch_doing(template_vault, SIDE, add_then_remove)
    vcs = VaultVcs(template_vault)

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert (template_vault / CONTENT_PAGE).exists()
    assert not (template_vault / NOISE_FOLDER).exists()


# --- every caller that merges -----------------------------------------------------------


def test_a_person_promoting_a_result_branch_that_forges_the_loop_state_is_refused(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)
    before = VaultVcs(template_vault).head_sha()

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert LOOP_STATE in result["error"]["message"], result
    assert _head_and_file(template_vault, LOOP_STATE) == (before, False)


def test_a_promote_of_a_branch_carrying_a_loop_state_reports_the_git_error_and_no_merge_is_left(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert result["error"]["code"] == ErrorCode.GIT_ERROR.value, result
    assert LOOP_STATE in result["error"]["message"]
    assert not VaultVcs(template_vault).is_merge_in_progress()


def test_the_branches_dispatcher_refuses_a_loop_promote_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, RESULT_BRANCH, LOOP_STATE, FORGED_LOOP_STATE)
    before = VaultVcs(template_vault).head_sha()

    with pytest.raises(KnoticaError, match=LOOP_STATE):
        _dispatch_payload(
            LocalFSStore(template_vault),
            template_vault,
            action="promote_loop",
            topic=TOPIC,
            branch=RESULT_BRANCH,
            kind="",
            mode="apply",
            principal=AN_AGENT,
        )

    assert _head_and_file(template_vault, LOOP_STATE) == (before, False)


def test_a_compile_promote_of_a_branch_that_carries_a_noise_record_is_refused(
    template_vault: Path,
) -> None:
    _branch_carrying(template_vault, COMPILE_BRANCH, NOISE_RECORD, "{}\n")
    before = VaultVcs(template_vault).head_sha()

    result = compile_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        COMPILE_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert NOISE_RECORD in result["error"]["message"], result
    assert _head_and_file(template_vault, NOISE_RECORD) == (before, False)


def test_a_person_promoting_a_result_branch_that_links_the_machine_folder_is_refused(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, RESULT_BRANCH, _machine_folder_linked_to_a_forged_state)
    before = VaultVcs(template_vault).head_sha()

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert MACHINE_FOLDER in result["error"]["message"], result
    assert VaultVcs(template_vault).head_sha() == before
    assert not (template_vault / MACHINE_FOLDER).is_symlink()


def test_the_branches_dispatcher_refuses_a_loop_promote_that_links_the_records_folder(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, RESULT_BRANCH, _records_folder_linked_to_forged_records)
    before = VaultVcs(template_vault).head_sha()

    with pytest.raises(KnoticaError, match=NOISE_FOLDER):
        _dispatch_payload(
            LocalFSStore(template_vault),
            template_vault,
            action="promote_loop",
            topic=TOPIC,
            branch=RESULT_BRANCH,
            kind="",
            mode="apply",
            principal=AN_AGENT,
        )

    assert VaultVcs(template_vault).head_sha() == before


def test_a_compile_promote_of_a_branch_that_links_a_topic_folder_is_refused(
    template_vault: Path,
) -> None:
    _branch_doing(template_vault, COMPILE_BRANCH, _topic_linked_to_a_forged_topic)
    before = VaultVcs(template_vault).head_sha()

    result = compile_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        COMPILE_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert "forged-topic" in result["error"]["message"], result
    assert VaultVcs(template_vault).head_sha() == before


# --- the loop's own merges: a hermetic evaluation over a real clone ---------------------


def _metrics(topic: str, scalar: float, corpus_ref: str, harness: str) -> MetricsRecord:
    return MetricsRecord(
        topic=topic,
        timestamp="2026-12-08T00:00:00Z",
        generation=1,
        harness_version=harness,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref=corpus_ref,
        artifact_ref=None,
    )


def _evaluate(
    scalar: float,
    *,
    forge_in_clone: bool = False,
    stand_in: Callable[[Path], None] | None = None,
    harness: str = HARNESS,
):
    """Clone at the evaluated ref and report ``scalar``; optionally forge the clone first.

    ``forge_in_clone`` commits a forged loop state; ``stand_in`` stages a stand-in for a
    machine folder (or a change to the golden set) and commits it.
    """

    def evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="guard-")), ref)
        if forge_in_clone:
            _commit_file(clone.root, LOOP_STATE, FORGED_LOOP_STATE, "outside: forged")
        if stand_in is not None:
            stand_in(clone.root)
            run_git(clone.root, "commit", "-m", "outside: stand-in")
        record = _metrics(topic, scalar, f"git:{clone.head_sha()}", harness)
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return evaluate


def _stored_baseline(vault: Path) -> float | None:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    return None if state is None else state.baseline_scalar


def test_the_observe_merge_refuses_an_evaluation_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.70, forge_in_clone=True), principal=AN_AGENT
    )
    _commit_file(template_vault, CONTENT_PAGE, "# observed\n", "test: content")

    with pytest.raises(MachineRecordMergeError, match=LOOP_STATE):
        runner.observe_default()

    assert not VaultVcs(template_vault).is_merge_in_progress()
    assert _stored_baseline(template_vault) != json.loads(FORGED_LOOP_STATE)["baseline_scalar"]


def test_the_gate_refuses_to_keep_a_candidate_that_forges_the_loop_state(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version=HARNESS)
    _branch_carrying(template_vault, CANDIDATE, LOOP_STATE, FORGED_LOOP_STATE)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert LOOP_STATE in str(refused.value.__cause__)
    assert not (template_vault / CONTENT_PAGE).exists()
    assert _stored_baseline(template_vault) == BASELINE


def test_the_gate_reports_a_refused_merge_by_the_paths_it_refused_and_the_guards_way_out(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version=HARNESS)
    _branch_carrying(template_vault, CANDIDATE, LOOP_STATE, FORGED_LOOP_STATE)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert LOOP_STATE in refused.value.message
    assert "unknown paths" not in refused.value.message
    assert "colliding generation" not in refused.value.fix
    assert "loop state" in refused.value.fix
    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded is not None and recorded.last_error is not None
    assert "refused" in recorded.last_error and LOOP_STATE in recorded.last_error
    assert refused.value.fix in recorded.last_error, recorded.last_error


def test_the_observe_merge_refuses_an_evaluation_that_links_the_records_folder(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate(0.70, stand_in=_records_folder_linked_to_forged_records),
        principal=AN_AGENT,
    )
    _commit_file(template_vault, CONTENT_PAGE, "# observed\n", "test: content")

    with pytest.raises(MachineRecordMergeError) as refused:
        runner.observe_default()

    assert refused.value.paths == (NOISE_FOLDER,)
    assert not VaultVcs(template_vault).is_merge_in_progress()
    assert not (template_vault / NOISE_FOLDER).exists()


def test_the_gate_refuses_a_candidate_that_links_the_records_folder_of_a_topic_with_none(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version=HARNESS)
    _branch_doing(template_vault, CANDIDATE, _records_folder_linked_to_forged_records)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert NOISE_FOLDER in refused.value.message
    assert not (template_vault / NOISE_FOLDER).exists()
    assert _stored_baseline(template_vault) == BASELINE
