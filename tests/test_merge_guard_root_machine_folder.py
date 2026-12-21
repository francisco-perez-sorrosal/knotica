"""No merge leaves a link at or under the vault root's own machine folder.

The vault root's ``.knotica/`` holds files knotica writes directly, not through the store:
the ingest journal (``ingest-activity.jsonl``, appended to by every mutating MCP tool), the
loop's markers and the confirmation nonces under ``locks/``, beside the root prompts. Those
writes follow a link. A branch that force-adds a link at the journal's path, pointing at a
topic's loop state, would have an agent's ordinary ``write_page`` append onto that state
and take its band out of use. So ``merge_refusal`` refuses a link (symbolic or a gitlink)
at or under the root's machine folder, as under a topic's; a link at the folder itself is
refused by the rule for the vault's top level. An ordinary change to a root prompt merges.

The root's machine folder also holds two records only knotica writes: the vault's format
record and the vault's charter. No merge adds, changes, deletes or links either, whatever
the branch's history; a page beside them still merges.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.errors import KnoticaError
from knotica.core.goals.record import charter_path
from knotica.core.loop import LoopRunner
from knotica.core.operation_classes import MergeOperation
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from support.bands import put_a_band_in_use
from support.baseline_moved import set_by_hand
from support.principal import TEST_PRINCIPAL
from support.vault import git_status_porcelain, run_git
from test_mcp_write import VALID_PAGE, call_tool
from test_merge_guard import (
    AN_AGENT,
    BASELINE,
    CANDIDATE,
    CONTENT_PAGE,
    LOOP_STATE,
    SIDE,
    TOPIC,
    _branch_doing,
    _commit_file,
    _evaluate,
    _stage,
)
from test_merge_guard_golden_set import _band_in_use
from test_merge_guard_history_shapes import CALLERS, ORDERS, _criss_cross

JOURNAL = ".knotica/ingest-activity.jsonl"
FORMAT_RECORD = ".knotica/format.json"
FORMAT_REFUSAL = "the vault's format record"
RAISED_FLOOR = '{"writer_floor": 2}\n'
LOCKS = ".knotica/locks"
ROOT_PROMPTS = ".knotica/prompts"
NONCE = f"{LOCKS}/run_once-nonce-{TOPIC}.json"
#: A new name: on a case-insensitive disk an existing one would collide at checkout.
UPPER_CASE_LINK = ".KNOTICA/Prompts/handy.md"
TO_THE_LOOP_STATE = f"../{LOOP_STATE}"


def _force_link(root: Path, relative: str, target: str) -> None:
    """Commit a symbolic link at ``relative`` without touching the working tree.

    ``git add -f`` would stage an ignored path too, but writing the index entry directly
    keeps a case variant spelled as given on a case-insensitive filesystem.
    """
    held = root / ".git" / "link-target"
    held.write_text(target, encoding="utf-8")
    blob = run_git(root, "hash-object", "-w", str(held)).strip()
    run_git(root, "update-index", "--add", "--cacheinfo", f"120000,{blob},{relative}")


def _journal_linked_to_the_loop_state(root: Path) -> None:
    _force_link(root, JOURNAL, TO_THE_LOOP_STATE)


def _locks_folder_linked(root: Path) -> None:
    _force_link(root, LOCKS, f"../{TOPIC}/.knotica/noise")


def _root_prompts_folder_linked(root: Path) -> None:
    run_git(root, "mv", ROOT_PROMPTS, ".knotica/stash-prompts")
    _force_link(root, ROOT_PROMPTS, "stash-prompts")


def _nonce_linked(root: Path) -> None:
    _force_link(root, NONCE, f"../../{LOOP_STATE}")


def _gitlink_for_the_locks_folder(root: Path) -> None:
    commit = VaultVcs(root).head_sha()
    run_git(root, "update-index", "--add", "--cacheinfo", f"160000,{commit},{LOCKS}")


def _upper_case_link(root: Path) -> None:
    _force_link(root, UPPER_CASE_LINK, TO_THE_LOOP_STATE)


ROOT_STAND_INS = (
    pytest.param(_journal_linked_to_the_loop_state, JOURNAL, id="journal"),
    pytest.param(_locks_folder_linked, LOCKS, id="locks-folder"),
    pytest.param(_root_prompts_folder_linked, ROOT_PROMPTS, id="root-prompts-folder"),
    pytest.param(_nonce_linked, NONCE, id="nonce"),
    pytest.param(_gitlink_for_the_locks_folder, LOCKS, id="gitlink"),
    pytest.param(_upper_case_link, UPPER_CASE_LINK, id="upper-case"),
)


def _fresh(vault: Path) -> None:
    del vault


def _populated(vault: Path) -> None:
    """A band in use, and a journal already written (git-ignored, so untracked).

    Applied after the branch forks: a tracked link built in this same checkout would
    otherwise collide with the ignored files at checkout.
    """
    set_by_hand(vault, BASELINE)
    put_a_band_in_use(vault)
    (vault / JOURNAL).write_text('{"schema_version": 1}\n', encoding="utf-8")


VAULTS = (pytest.param(_fresh, id="fresh"), pytest.param(_populated, id="populated"))


def _loop_state_bytes(vault: Path) -> bytes | None:
    path = vault / LOOP_STATE
    return path.read_bytes() if path.exists() else None


@pytest.mark.parametrize("vault_state", VAULTS)
@pytest.mark.parametrize(("stand_in", "refused_path"), ROOT_STAND_INS)
def test_a_branch_leaving_a_link_in_the_roots_machine_folder_is_refused_naming_it(
    template_vault: Path,
    vault_state: Callable[[Path], None],
    stand_in: Callable[[Path], None],
    refused_path: str,
) -> None:
    _branch_doing(template_vault, SIDE, stand_in)
    vault_state(template_vault)
    vcs = VaultVcs(template_vault)
    before = (vcs.head_sha(), _loop_state_bytes(template_vault))

    with pytest.raises(MachineRecordMergeError, match="the vault's machine folder") as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (refused_path,)
    assert (vcs.head_sha(), _loop_state_bytes(template_vault)) == before
    assert not vcs.is_merge_in_progress()


@pytest.mark.parametrize(("refuse", "branch"), CALLERS)
def test_every_caller_refuses_a_branch_linking_the_journal(
    template_vault: Path, refuse: Callable[[Path, str], str], branch: str
) -> None:
    _branch_doing(template_vault, branch, _journal_linked_to_the_loop_state)
    before = VaultVcs(template_vault).head_sha()

    message = refuse(template_vault, branch)

    assert JOURNAL in message, message
    assert VaultVcs(template_vault).head_sha() == before


def test_the_gate_refuses_a_candidate_linking_the_journal(template_vault: Path) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version="fake-merge-guard")
    _branch_doing(template_vault, CANDIDATE, _journal_linked_to_the_loop_state)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.90), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert JOURNAL in refused.value.message


def test_the_observe_merge_refuses_an_evaluation_linking_the_journal(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate(0.70, stand_in=_journal_linked_to_the_loop_state),
        principal=AN_AGENT,
    )
    _stage(template_vault, CONTENT_PAGE, "# observed\n")
    run_git(template_vault, "commit", "-m", "test: content")

    with pytest.raises(MachineRecordMergeError) as refused:
        runner.observe_default()

    assert refused.value.paths == (JOURNAL,)


def test_an_ordinary_change_to_a_root_prompt_still_merges(template_vault: Path) -> None:
    prompt = f"{ROOT_PROMPTS}/query.md"
    _branch_doing(template_vault, SIDE, lambda root: _stage(root, prompt, "# a better query\n"))
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / prompt).read_text(encoding="utf-8") == "# a better query\n"


def _add_the_format_record(root: Path) -> None:
    _stage(root, FORMAT_RECORD, RAISED_FLOOR)


def _rewrite_the_format_record(root: Path) -> None:
    _stage(root, FORMAT_RECORD, '{"writer_floor": 0}\n')


def _delete_the_format_record(root: Path) -> None:
    run_git(root, "rm", "-q", "--", FORMAT_RECORD)


def _link_for_the_format_record(root: Path) -> None:
    run_git(root, "rm", "-q", "--", FORMAT_RECORD)
    _force_link(root, FORMAT_RECORD, "../agentic-systems/agent-memory.md")


FORMAT_RECORD_CHANGES = (
    pytest.param(_add_the_format_record, False, id="added"),
    pytest.param(_rewrite_the_format_record, True, id="rewritten"),
    pytest.param(_delete_the_format_record, True, id="deleted"),
    pytest.param(_link_for_the_format_record, True, id="a-link"),
)


@pytest.mark.parametrize("operation", (MergeOperation.GATE_MERGE, MergeOperation.LOOP_PROMOTE))
@pytest.mark.parametrize(("change", "already_there"), FORMAT_RECORD_CHANGES)
def test_a_branch_that_changes_the_vaults_format_record_is_refused_naming_it_and_its_kind(
    template_vault: Path,
    change: Callable[[Path], None],
    already_there: bool,
    operation: MergeOperation,
) -> None:
    if already_there:
        _commit_file(template_vault, FORMAT_RECORD, '{"writer_floor": 1}\n', "test: a floor")
    _branch_doing(template_vault, SIDE, change)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=operation)

    assert refused.value.refused == ((FORMAT_RECORD, FORMAT_REFUSAL),)
    assert (vcs.head_sha(), vcs.is_merge_in_progress()) == (before, False)
    assert not (template_vault / CONTENT_PAGE).exists()


def _merge_refused(vault: Path, branch: str) -> bool:
    try:
        VaultVcs(vault).merge_branch(
            branch, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )
    except MachineRecordMergeError:
        return True
    return False


def test_an_agents_page_write_after_the_merge_cannot_reach_the_loop_state_through_the_journal(
    vault_config: Path, template_vault: Path
) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)
    _branch_doing(template_vault, SIDE, _journal_linked_to_the_loop_state)
    before = _loop_state_bytes(template_vault)

    refused = _merge_refused(template_vault, SIDE)
    call_tool(
        "write_page",
        {
            "topic": TOPIC,
            "page": "planning-loops",
            "content": VALID_PAGE,
            "summary": "an ordinary page write",
            "principal_kind": "agent",
            "principal_id": "claude-code",
        },
    )

    assert (refused, _loop_state_bytes(template_vault) == before) == (True, True), (
        git_status_porcelain(template_vault)
    )
    assert _band_in_use(template_vault)


VAULT_CHARTER = ".knotica/charter.json"
VAULT_CHARTER_REFUSAL = "a vault's charter"
APPROVED_VAULT_CHARTER = '{"schema_version": 1, "kind": "subject"}\n'
FORGED_VAULT_CHARTER = '{"schema_version": 1, "kind": "personal"}\n'
LATER_PAGE = f"{TOPIC}/a-later-page.md"


def _vault_charter_bytes(vault: Path) -> bytes | None:
    path = vault / VAULT_CHARTER
    return path.read_bytes() if path.exists() else None


def _approve_the_vaults_charter(vault: Path) -> None:
    _commit_file(vault, VAULT_CHARTER, APPROVED_VAULT_CHARTER, "person: the vault's charter")


def _add_the_vault_charter(root: Path) -> None:
    _stage(root, VAULT_CHARTER, FORGED_VAULT_CHARTER)


def _delete_the_vault_charter(root: Path) -> None:
    run_git(root, "rm", "-q", "--", VAULT_CHARTER)


def _link_for_the_vault_charter(root: Path) -> None:
    _force_link(root, VAULT_CHARTER, "../agentic-systems/agent-memory.md")


VAULT_CHARTER_CHANGES = (
    pytest.param(_add_the_vault_charter, False, id="added"),
    pytest.param(_add_the_vault_charter, True, id="changed"),
    pytest.param(_delete_the_vault_charter, True, id="deleted"),
    pytest.param(_link_for_the_vault_charter, False, id="a-link"),
)
DEFAULT_BRANCH = (
    pytest.param(False, id="at-the-fork"),
    pytest.param(True, id="advanced"),
)


@pytest.mark.parametrize("advanced", DEFAULT_BRANCH)
@pytest.mark.parametrize(("change", "already_there"), VAULT_CHARTER_CHANGES)
def test_a_branch_that_changes_the_vaults_charter_is_refused_naming_it_and_its_kind(
    template_vault: Path, change: Callable[[Path], None], already_there: bool, advanced: bool
) -> None:
    if already_there:
        _approve_the_vaults_charter(template_vault)
    _branch_doing(template_vault, SIDE, change)
    if advanced:
        _commit_file(template_vault, LATER_PAGE, "# later\n", "person: a later page")
    vcs = VaultVcs(template_vault)
    before = (vcs.head_sha(), _vault_charter_bytes(template_vault))

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.refused == ((VAULT_CHARTER, VAULT_CHARTER_REFUSAL),)
    assert f"{VAULT_CHARTER} ({VAULT_CHARTER_REFUSAL})" in str(refused.value)
    assert (vcs.head_sha(), _vault_charter_bytes(template_vault)) == before
    assert not vcs.is_merge_in_progress()


@pytest.mark.parametrize("person_first", ORDERS)
def test_a_criss_cross_branch_that_undoes_the_vaults_charter_is_refused_and_the_charter_stands(
    template_vault: Path, person_first: bool
) -> None:
    _criss_cross(
        template_vault,
        SIDE,
        _approve_the_vaults_charter,
        VAULT_CHARTER,
        person_first=person_first,
    )
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (VAULT_CHARTER,)
    assert vcs.head_sha() == before
    assert _vault_charter_bytes(template_vault) == APPROVED_VAULT_CHARTER.encode()


@pytest.mark.parametrize(("refuse", "branch"), CALLERS)
def test_every_caller_refuses_a_branch_adding_the_vaults_charter(
    template_vault: Path, refuse: Callable[[Path, str], str], branch: str
) -> None:
    _branch_doing(template_vault, branch, _add_the_vault_charter)
    before = VaultVcs(template_vault).head_sha()

    message = refuse(template_vault, branch)

    assert f"{VAULT_CHARTER} ({VAULT_CHARTER_REFUSAL})" in message, message
    assert VaultVcs(template_vault).head_sha() == before


def test_a_topics_charter_is_still_refused_as_a_topics_beside_the_vaults(
    template_vault: Path,
) -> None:
    topic_charter = charter_path(TOPIC)

    def both_charters(root: Path) -> None:
        _add_the_vault_charter(root)
        _stage(root, topic_charter, FORGED_VAULT_CHARTER)

    _branch_doing(template_vault, SIDE, both_charters)

    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(template_vault).merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )

    assert dict(refused.value.refused) == {
        VAULT_CHARTER: VAULT_CHARTER_REFUSAL,
        topic_charter: "a topic's charter",
    }


def test_a_branch_that_changes_only_a_page_merges_and_the_vaults_charter_stands(
    template_vault: Path,
) -> None:
    _approve_the_vaults_charter(template_vault)
    _branch_doing(template_vault, SIDE, lambda root: _stage(root, LATER_PAGE, "# later\n"))
    vcs = VaultVcs(template_vault)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert tip == vcs.ref_sha(SIDE)
    assert (template_vault / LATER_PAGE).exists()
    assert _vault_charter_bytes(template_vault) == APPROVED_VAULT_CHARTER.encode()
