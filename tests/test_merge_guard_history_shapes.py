"""The merge guard judges what a merge would commit, whatever the shape of the history.

A branch and the default branch can share more than one merge base: each merged the
other (a criss-cross). ``git diff HEAD...branch`` then compares the branch with one of
those bases, while the merge itself starts from a virtual base built from all of them.
The construction here: the default branch takes a person's act on a protected file (D1),
a branch commits a page (B1), the default branch merges B1, the branch merges D1 and then
puts the protected file back as it was before the act (B3). Seen from B1 the branch
changed nothing protected; the merge undoes the person's act. So ``merge_branch`` compares
what is staged for the merge commit with the default branch's head and aborts when a
protected location would change, as it does before ``continue_merge`` commits a merge a
caller resolved, and for a conflict whose unmerged side would leave one.

What the default branch itself wrote after a fork still never counts against a branch,
and a branch that changes a protected file and changes it back still merges.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.compile_promote import compile_promote
from knotica.core.errors import KnoticaError
from knotica.core.goals.record import charter_path, goals_path
from knotica.core.loop import LoopRunner
from knotica.core.loop_promote import loop_promote
from knotica.core.operation_classes import MergeOperation
from knotica.core.vcs import MachineRecordMergeError, VaultVcs
from knotica.evals.golden.contract import golden_manifest_path
from knotica.store import LocalFSStore
from support.bands import put_a_band_in_use
from support.baseline_moved import set_by_hand, stored_baseline
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_merge_guard import (
    AN_AGENT,
    BASELINE,
    CANDIDATE,
    COMPILE_BRANCH,
    CONTENT_PAGE,
    LOOP_STATE,
    NOISE_RECORD,
    RESULT_BRANCH,
    SIDE,
    TOPIC,
    _commit_file,
    _evaluate,
)
from test_merge_guard_golden_set import _band_in_use

GOLDEN_MANIFEST = golden_manifest_path(TOPIC)
GOALS = goals_path(TOPIC)
CHARTER = charter_path(TOPIC)
RAISED_BASELINE = 0.60
LOG = "log.md"


# --- building a criss-cross history ------------------------------------------------------


def _page_on(vault: Path, branch: str, relative: str = CONTENT_PAGE) -> None:
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.checkout_branch(branch)
    _commit_file(vault, relative, "# a page\n", "outside: page")
    vcs.checkout_branch(default)


def _put_back(vault: Path, relative: str, before: bytes | None) -> None:
    if before is None:
        run_git(vault, "rm", "-q", "--", relative)
        return
    (vault / relative).write_bytes(before)
    run_git(vault, "add", "--", relative)


def _criss_cross(
    vault: Path,
    branch: str,
    act: Callable[[Path], None],
    protected: str,
    *,
    person_first: bool,
    undo: bool = True,
) -> None:
    """Build ``branch`` sharing two merge bases with the default branch, undoing ``act``.

    The default branch takes ``act`` (D1) and the branch commits a page (B1), in the order
    ``person_first`` names; the default branch merges B1; the branch merges D1, then puts
    ``protected`` back as it was before the act (B3) -- or, with ``undo=False``, commits
    a second page instead.
    """
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    path = vault / protected
    before = path.read_bytes() if path.exists() else None
    vcs.create_branch(branch, default)
    if person_first:
        act(vault)
        _page_on(vault, branch)
    else:
        _page_on(vault, branch)
        act(vault)
    person_act = vcs.ref_sha(default)
    run_git(vault, "merge", "--no-edit", branch)
    vcs.checkout_branch(branch)
    run_git(vault, "merge", "--no-edit", person_act)
    if undo:
        _put_back(vault, protected, before)
        run_git(vault, "commit", "-m", "outside: put it back")
    else:
        _commit_file(vault, f"{TOPIC}/another-page.md", "# another\n", "outside: page")
    vcs.checkout_branch(default)
    assert len(_merge_bases(vault, default, branch)) == 2


def _merge_bases(vault: Path, one: str, other: str) -> list[str]:
    return run_git(vault, "merge-base", "--all", one, other).split()


def _adopt_a_band(vault: Path) -> None:
    put_a_band_in_use(vault)


def _raise_the_baseline(vault: Path) -> None:
    set_by_hand(vault, RAISED_BASELINE)


def _record_a_measurement(vault: Path) -> None:
    _commit_file(vault, NOISE_RECORD, "{}\n", "person: a measurement")


def _freeze_a_new_golden_set(vault: Path) -> None:
    _commit_file(vault, GOLDEN_MANIFEST, '{"sha256": "b"}\n', "person: a new golden set")


def _with_a_baseline(vault: Path) -> None:
    set_by_hand(vault, BASELINE)


def _with_a_golden_set(vault: Path) -> None:
    _commit_file(vault, GOLDEN_MANIFEST, '{"sha256": "a"}\n', "person: a golden set")


def _approve_goals(vault: Path) -> None:
    _commit_file(vault, GOALS, '{"schema_version": 1}\n', "person: an approval")


def _approve_a_charter(vault: Path) -> None:
    _commit_file(vault, CHARTER, '{"schema_version": 1}\n', "person: an approval")


def _nothing_first(vault: Path) -> None:
    del vault


def _manifest(vault: Path) -> str:
    return (vault / GOLDEN_MANIFEST).read_text(encoding="utf-8")


def _record_kept(vault: Path) -> bool:
    return (vault / NOISE_RECORD).exists()


#: Each person's act, the file it changes, the setup before the fork, and what reads back
#: the act's effect after a refused merge.
PERSONS_ACTS = (
    pytest.param(_adopt_a_band, LOOP_STATE, _with_a_baseline, _band_in_use, True, id="band"),
    pytest.param(
        _raise_the_baseline,
        LOOP_STATE,
        _with_a_baseline,
        lambda vault: stored_baseline(vault)[0],
        RAISED_BASELINE,
        id="baseline",
    ),
    pytest.param(
        _record_a_measurement, NOISE_RECORD, _with_a_baseline, _record_kept, True, id="record"
    ),
    pytest.param(
        _freeze_a_new_golden_set,
        GOLDEN_MANIFEST,
        _with_a_golden_set,
        _manifest,
        '{"sha256": "b"}\n',
        id="golden-set",
    ),
    pytest.param(
        _approve_goals,
        GOALS,
        _nothing_first,
        lambda vault: (vault / GOALS).exists(),
        True,
        id="goals",
    ),
    pytest.param(
        _approve_a_charter,
        CHARTER,
        _nothing_first,
        lambda vault: (vault / CHARTER).exists(),
        True,
        id="charter",
    ),
)
ORDERS = (
    pytest.param(True, id="person-first"),
    pytest.param(False, id="page-first"),
)


# --- the guard judges the merge's own result ---------------------------------------------


@pytest.mark.parametrize("person_first", ORDERS)
@pytest.mark.parametrize(("act", "protected", "setup", "effect", "kept"), PERSONS_ACTS)
def test_a_criss_cross_branch_that_undoes_a_persons_act_is_refused_and_the_act_stands(
    template_vault: Path,
    act: Callable[[Path], None],
    protected: str,
    setup: Callable[[Path], None],
    effect: Callable[[Path], object],
    kept: object,
    person_first: bool,
) -> None:
    setup(template_vault)
    _criss_cross(template_vault, SIDE, act, protected, person_first=person_first)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()
    assert effect(template_vault) == kept

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert refused.value.paths == (protected,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress(), vcs.is_dirty()) == (before, False, False)
    assert effect(template_vault) == kept


@pytest.mark.parametrize("person_first", ORDERS)
def test_a_criss_cross_branch_that_leaves_the_persons_act_alone_still_merges(
    template_vault: Path, person_first: bool
) -> None:
    _with_a_baseline(template_vault)
    _criss_cross(
        template_vault, SIDE, _adopt_a_band, LOOP_STATE, person_first=person_first, undo=False
    )

    VaultVcs(template_vault).merge_branch(
        SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
    )

    assert (template_vault / f"{TOPIC}/another-page.md").exists()
    assert _band_in_use(template_vault)


def test_a_branch_that_changes_the_loop_state_and_changes_it_back_still_merges(
    template_vault: Path,
) -> None:
    _with_a_baseline(template_vault)
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    before = (template_vault / LOOP_STATE).read_bytes()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    _commit_file(template_vault, LOOP_STATE, "{}\n", "outside: change the state")
    _put_back(template_vault, LOOP_STATE, before)
    run_git(template_vault, "commit", "-m", "outside: and back")
    _commit_file(template_vault, CONTENT_PAGE, "# a page\n", "outside: page")
    vcs.checkout_branch(default)
    _commit_file(template_vault, f"{TOPIC}/default-page.md", "# x\n", "default: diverge")

    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert (template_vault / CONTENT_PAGE).exists()
    assert (template_vault / LOOP_STATE).read_bytes() == before


@pytest.mark.parametrize(
    "protected", (LOOP_STATE, GOALS, CHARTER), ids=("state", "goals", "charter")
)
def test_a_fast_forward_that_carries_a_protected_change_is_refused_before_the_pointer_moves(
    template_vault: Path, protected: str
) -> None:
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    vcs.create_branch(SIDE, default)
    vcs.checkout_branch(SIDE)
    _commit_file(template_vault, protected, "{}\n", "outside: forged")
    vcs.checkout_branch(default)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE, ff_only=True
        )

    assert refused.value.paths == (protected,)
    assert (vcs.head_sha(), vcs.is_dirty()) == (before, False)


# --- through each caller that merges -----------------------------------------------------


def _refused_by_merge_branch(vault: Path, branch: str) -> str:
    with pytest.raises(MachineRecordMergeError) as refused:
        VaultVcs(vault).merge_branch(
            branch, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE
        )
    return str(refused.value)


def _refused_by_loop_promote(vault: Path, branch: str) -> str:
    result = loop_promote(
        LocalFSStore(vault), vault, TOPIC, branch, apply=True, principal=TEST_PRINCIPAL
    )
    return str(result["error"]["message"])


def _refused_by_compile_promote(vault: Path, branch: str) -> str:
    result = compile_promote(
        LocalFSStore(vault), vault, TOPIC, branch, apply=True, principal=TEST_PRINCIPAL
    )
    return str(result["error"]["message"])


CALLERS = (
    pytest.param(_refused_by_merge_branch, SIDE, id="merge-branch"),
    pytest.param(_refused_by_loop_promote, RESULT_BRANCH, id="loop-promote"),
    pytest.param(_refused_by_compile_promote, COMPILE_BRANCH, id="compile-promote"),
)


@pytest.mark.parametrize(("refuse", "branch"), CALLERS)
def test_every_caller_refuses_a_criss_cross_branch_that_removes_a_measurement_record(
    template_vault: Path, refuse: Callable[[Path, str], str], branch: str
) -> None:
    _criss_cross(template_vault, branch, _record_a_measurement, NOISE_RECORD, person_first=True)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    message = refuse(template_vault, branch)

    assert NOISE_RECORD in message, message
    assert (vcs.head_sha(), vcs.is_merge_in_progress(), vcs.is_dirty()) == (before, False, False)
    assert _record_kept(template_vault)


def test_the_gate_refuses_a_criss_cross_candidate_that_removes_a_measurement_record(
    template_vault: Path,
) -> None:
    LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.60), principal=TEST_PRINCIPAL
    ).set_baseline(BASELINE, harness_version="fake-merge-guard")
    _criss_cross(template_vault, CANDIDATE, _record_a_measurement, NOISE_RECORD, person_first=True)
    runner = LoopRunner(
        template_vault, TOPIC, evaluate=_evaluate(0.90), branch_prefix="loop/c/", principal=AN_AGENT
    )

    with pytest.raises(KnoticaError) as refused:
        runner.poll_once()

    assert isinstance(refused.value.__cause__, MachineRecordMergeError), refused.value
    assert NOISE_RECORD in refused.value.message
    assert not VaultVcs(template_vault).is_merge_in_progress()
    assert _record_kept(template_vault)


# --- a merge that conflicts -------------------------------------------------------------


def _log_line_on(vault: Path, branch: str, line: str) -> None:
    """Make ``log.md`` conflict: each side appends its own line, merged as plain text.

    The template merges ``log.md`` with the union driver; a vault without that rule (or
    with it overridden, as here) conflicts, and the promotes resolve it to their side.
    """
    (vault / ".git" / "info").mkdir(exist_ok=True)
    (vault / ".git" / "info" / "attributes").write_text(f"{LOG} merge=text\n", encoding="utf-8")
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.checkout_branch(branch)
    log = vault / LOG
    _commit_file(vault, LOG, log.read_text(encoding="utf-8") + line, "outside: log")
    vcs.checkout_branch(default)
    _commit_file(vault, LOG, log.read_text(encoding="utf-8") + "default line\n", "default: log")


def test_a_promote_resolving_a_log_conflict_still_merges_when_nothing_protected_changes(
    template_vault: Path,
) -> None:
    vcs = VaultVcs(template_vault)
    vcs.create_branch(RESULT_BRANCH, vcs.default_branch())
    _page_on(template_vault, RESULT_BRANCH)
    _log_line_on(template_vault, RESULT_BRANCH, "branch line\n")

    result = loop_promote(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        RESULT_BRANCH,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    assert result.get("error") is None, result
    assert (template_vault / CONTENT_PAGE).exists()
    assert "branch line" not in (template_vault / LOG).read_text(encoding="utf-8")


def test_a_promote_with_a_log_conflict_is_refused_when_the_branch_also_undoes_a_record(
    template_vault: Path,
) -> None:
    _criss_cross(
        template_vault, RESULT_BRANCH, _record_a_measurement, NOISE_RECORD, person_first=True
    )
    _log_line_on(template_vault, RESULT_BRANCH, "branch line\n")
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    message = _refused_by_loop_promote(template_vault, RESULT_BRANCH)

    assert NOISE_RECORD in message, message
    assert (vcs.head_sha(), vcs.is_merge_in_progress(), vcs.is_dirty()) == (before, False, False)
    assert _record_kept(template_vault)


def test_a_merge_conflicting_on_the_loop_state_itself_is_refused_not_left_in_progress(
    template_vault: Path,
) -> None:
    _with_a_baseline(template_vault)
    _criss_cross(template_vault, SIDE, _adopt_a_band, LOOP_STATE, person_first=True)
    set_by_hand(template_vault, RAISED_BASELINE)
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert LOOP_STATE in refused.value.paths
    assert (vcs.head_sha(), vcs.is_merge_in_progress(), vcs.is_dirty()) == (before, False, False)
    assert _band_in_use(template_vault)


@pytest.mark.parametrize(
    "protected", (LOOP_STATE, GOALS, CHARTER), ids=("state", "goals", "charter")
)
def test_continuing_a_merge_whose_resolution_stages_a_protected_change_is_refused(
    template_vault: Path, protected: str
) -> None:
    vcs = VaultVcs(template_vault)
    vcs.create_branch(SIDE, vcs.default_branch())
    _page_on(template_vault, SIDE)
    _log_line_on(template_vault, SIDE, "branch line\n")
    before = vcs.head_sha()
    with pytest.raises(Exception) as conflicted:
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)
    assert not isinstance(conflicted.value, MachineRecordMergeError)
    vcs.checkout_merge_side(LOG, "ours")
    _commit_file_staged_only(template_vault, protected, "{}\n")

    with pytest.raises(MachineRecordMergeError) as refused:
        vcs.continue_merge(principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert refused.value.paths == (protected,)
    assert (vcs.head_sha(), vcs.is_merge_in_progress(), vcs.is_dirty()) == (before, False, False)


def _commit_file_staged_only(vault: Path, relative: str, body: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    run_git(vault, "add", "--", relative)
