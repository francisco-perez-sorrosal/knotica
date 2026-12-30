"""A verdict's record a writer staged and died before committing keeps no later merge from being made.

Git refuses every merge while the index holds what no commit does. A process that really dies
between ``git add`` and ``git commit`` leaves its record so, and unless the next write is of the very
same record nothing takes it out again. Whoever takes the vault's lock next puts it back as the
last commit holds it; it is judged or ended again. Anything else that is staged is a person's.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from support.bands import evaluating, open_prompt_candidate
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, VaultTransaction, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.source_candidate import stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import _records, _turn
from test_content_gate_second_judgement import floors
from test_record_floor_verdict import PATH, RECORD, WORSE, at_the_tip, keep, leave
from test_source_endings import BASELINE, NOT_WORSE, _counted, _heads, _published_source, _runner
from test_work_gate import _publish

from knotica.core.leftover_verdicts import leftover_verdicts
from knotica.core.lock import vault_lock
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import loop_state_path
from knotica.core.operation_classes import MergeOperation
from knotica.core.transaction import MergeRefusal, vault_mutation_span
from knotica.store import LocalFSStore

__all__ = ["floors"]

_DIED = 75
_TESTS = Path(__file__).parent
_OF_A_VERDICT = "/.knotica/verdicts/"

#: One pass of the gate, whose process ends where git is about to make the nth commit of a verdict.
_A_PASS_THAT_DIES = """
import os, sys
from pathlib import Path

vault, tests, nth = sys.argv[1:4]
sys.path.insert(0, tests)

from knotica.core.vcs import VaultVcs

real, met = VaultVcs._run, []


def _run(self, arguments, **options):
    if arguments[0] == "commit" and any("/.knotica/verdicts/" in one for one in arguments):
        met.append(arguments)
        if len(met) == int(nth):
            os._exit(75)
    return real(self, arguments, **options)


VaultVcs._run = _run

from support.bands import evaluating
from test_source_endings import NOT_WORSE, _runner

_runner(Path(vault), evaluating(NOT_WORSE)).poll_once()
"""
_THE_RECORD, _THE_ENDING = 1, 2


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


@pytest.fixture
def dies(template_vault: Path, tmp_path: Path) -> Callable[[int], None]:
    """Runs one pass in a process of its own, which dies with the nth commit of a verdict staged."""
    home = tmp_path / "home-of-the-child"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home), "TMPDIR": str(home)}

    def _dies(nth: int) -> None:
        ended = subprocess.run(  # noqa: S603 -- this interpreter running a fixed script
            [sys.executable, "-c", _A_PASS_THAT_DIES, str(template_vault), str(_TESTS), str(nth)],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        assert ended.returncode == _DIED, ended.stderr[-600:]
        assert [path for path in _staged(template_vault) if _OF_A_VERDICT in path]

    return _dies


def _staged(vault: Path) -> list[str]:
    return run_git(vault, "diff", "--cached", "--name-only", "-z").split("\0")[:-1]


def _a_pass(vault: Path, asked: list[str | None]) -> LoopCycleResult:
    return _runner(vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()


# --- a process that really died ---------------------------------------------------------------------


def test_a_source_whose_merged_ending_was_left_staged_ends_on_the_next_pass(
    template_vault: Path, dies: Callable[[int], None]
) -> None:
    source = _published_source(template_vault)[1]
    behind = _publish(template_vault, "z-item")[0]
    dies(_THE_ENDING)
    assert [one.fate.state for one in _records(template_vault)] == ["waiting"]
    asked: list[str | None] = []

    first, second = _a_pass(template_vault, asked), _a_pass(template_vault, asked)

    assert (first.branch, first.decision) == (source, LoopDecision.pass_)
    assert (second.branch, second.decision) == (behind, LoopDecision.pass_)
    assert len(asked) == 2
    assert [one.fate.state for one in _records(template_vault)] == ["merged", "merged"]
    assert _heads(template_vault, "loop/c/") == {}
    assert run_git(template_vault, "status", "--porcelain") == ""


def _the_wiki_gains_a_page(vault: Path) -> None:
    """A person's own commit, of that page alone, which takes no lock of knotica's."""
    page = f"{TOPIC}/a-page-of-the-wiki.md"
    (vault / page).write_text("# the wiki's own\n", encoding="utf-8")
    run_git(vault, "add", "--", page)
    run_git(vault, "commit", "-q", "-m", "a page of the wiki", "--", page)


def _the_switch_is_turned(vault: Path) -> None:
    _turn(vault, "on")


@pytest.mark.usefixtures("floors")  # bare pages would fail a floor, which refuses once it is on
@pytest.mark.parametrize(
    "changes", [_the_wiki_gains_a_page, _the_switch_is_turned], ids=["wiki", "switch"]
)
def test_a_first_record_left_staged_and_never_written_again_stops_no_candidate(
    template_vault: Path, dies: Callable[[int], None], changes: Callable[[Path], None]
) -> None:
    waiting = [_publish(template_vault, item)[0] for item in ("a-item", "b-item")]
    set_by_hand(template_vault, BASELINE)
    dies(_THE_RECORD)
    assert _records(template_vault) == ()
    changes(template_vault)
    asked: list[str | None] = []

    results = [_a_pass(template_vault, asked) for _ in waiting]

    assert [(one.branch, one.decision) for one in results] == [
        (branch, LoopDecision.pass_) for branch in waiting
    ]
    assert len(asked) == 2
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_a_prompt_candidate_lands_past_a_record_left_staged(
    template_vault: Path, dies: Callable[[int], None]
) -> None:
    open_prompt_candidate(template_vault, "kept-aside")
    _publish(template_vault, "an-item")
    set_by_hand(template_vault, BASELINE)
    dies(_THE_RECORD)
    prompt = "loop/c/0-prompt"
    run_git(template_vault, "branch", prompt, "kept-aside")

    result = _a_pass(template_vault, [])

    assert (result.branch, result.decision) == (prompt, LoopDecision.pass_)


def test_a_branch_merged_under_a_span_lands_past_a_record_left_staged(
    template_vault: Path, dies: Callable[[int], None]
) -> None:
    """The dead writer's log entry is staged too, and any next write commits it."""
    branch = _publish(template_vault, "an-item")[0]
    set_by_hand(template_vault, BASELINE)
    dies(_THE_RECORD)
    _any_next_write(template_vault)

    with vault_mutation_span(template_vault):
        VaultVcs(template_vault).merge_branch(
            branch, principal=TEST_PRINCIPAL, operation=MergeOperation.LOOP_PROMOTE
        )

    assert (template_vault / TOPIC / "an-item-0.md").is_file()
    assert _staged(template_vault) == []


def _any_next_write(vault: Path) -> None:
    with VaultTransaction(LocalFSStore(vault), vault, "write_page", TOPIC, "a note") as txn:
        txn.write(f"{TOPIC}/a-note.md", "# a note\n")


# --- which staged record is a dead writer's ---------------------------------------------------------


def _taken_and_released(vault: Path, refusal: MergeRefusal | None = None) -> None:
    with vault_mutation_span(vault, refuse_a_merge=refusal):
        pass


def _another_fate(vault: Path) -> None:
    leave(vault, RECORD.model_copy(update={"fate": WORSE}), staged=True)


@pytest.mark.parametrize(
    "refusal", [None, MergeRefusal("the pass", "a vault")], ids=["aborts", "refuses a merge"]
)
def test_a_staged_fate_goes_back_to_the_bytes_the_last_commit_holds(
    template_vault: Path, refusal: MergeRefusal | None
) -> None:
    keep(template_vault)
    committed = (template_vault / PATH).read_bytes()
    _another_fate(template_vault)

    _taken_and_released(template_vault, refusal)

    assert (template_vault / PATH).read_bytes() == committed
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_a_staged_record_no_commit_holds_goes_away(template_vault: Path) -> None:
    leave(template_vault, RECORD, staged=True)

    _taken_and_released(template_vault)

    assert not (template_vault / PATH).exists()
    assert run_git(template_vault, "status", "--porcelain") == ""


def _rewritten(vault: Path, change: Callable[[dict[str, object]], object]) -> None:
    body = json.loads((vault / PATH).read_text(encoding="utf-8"))
    change(body)
    (vault / PATH).write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    run_git(vault, "add", "--", PATH)


def _kept_and_another_field_changed(vault: Path) -> None:
    keep(vault)
    _rewritten(vault, lambda body: body.update(branch="elsewhere"))


def _kept_and_the_fate_and_a_field_changed(vault: Path) -> None:
    keep(vault)
    _another_fate(vault)
    _rewritten(vault, lambda body: body.update(build="9.9.9"))


def _kept_and_laid_out_otherwise(vault: Path) -> None:
    keep(vault)
    body = json.loads((vault / PATH).read_text(encoding="utf-8"))
    (vault / PATH).write_text(json.dumps(body), encoding="utf-8")
    run_git(vault, "add", "--", PATH)


def _kept_and_removed(vault: Path) -> None:
    keep(vault)
    run_git(vault, "rm", "-q", "--", PATH)


def _kept_and_changed_again_after_the_fate(vault: Path) -> None:
    keep(vault)
    _another_fate(vault)
    leave(vault, RECORD)


def _kept_and_gone_after_the_fate(vault: Path) -> None:
    keep(vault)
    _another_fate(vault)
    (vault / PATH).unlink()


def _new_and_changed_after(vault: Path) -> None:
    leave(vault, RECORD, staged=True)
    leave(vault, RECORD.model_copy(update={"fate": WORSE}))


def _new_and_no_record(vault: Path) -> None:
    leave(vault, RECORD)
    (vault / PATH).write_text("notes of a person\n", encoding="utf-8")
    run_git(vault, "add", "--", PATH)


def _new_under_another_name(vault: Path) -> None:
    leave(vault, RECORD)
    copy = str(Path(PATH).with_name("a-copy.json"))
    (vault / PATH).rename(vault / copy)
    run_git(vault, "add", "--", copy)


def _new_and_behind_a_link(vault: Path) -> None:
    leave(vault, RECORD, staged=True)
    folder = (vault / PATH).parent
    folder.rename(vault.parent / "elsewhere")
    folder.symlink_to(vault.parent / "elsewhere")


def _of_other_paths(vault: Path) -> None:
    for path in (f"{TOPIC}/a-page.md", loop_state_path(TOPIC), "log.md"):
        (vault / path).parent.mkdir(parents=True, exist_ok=True)
        (vault / path).write_text("a person's\n", encoding="utf-8")
        run_git(vault, "add", "-f", "--", path)


@pytest.mark.parametrize(
    "stages",
    [
        _kept_and_another_field_changed,
        _kept_and_the_fate_and_a_field_changed,
        _kept_and_laid_out_otherwise,
        _kept_and_removed,
        _kept_and_changed_again_after_the_fate,
        _kept_and_gone_after_the_fate,
        _new_and_changed_after,
        _new_and_no_record,
        _new_under_another_name,
        _new_and_behind_a_link,
        _of_other_paths,
    ],
)
def test_anything_else_staged_is_left_byte_for_byte(
    template_vault: Path, stages: Callable[[Path], None]
) -> None:
    stages(template_vault)
    before = _index_and_files(template_vault)

    _taken_and_released(template_vault)

    assert _staged(template_vault) != []
    assert _index_and_files(template_vault) == before


def _index_and_files(vault: Path) -> tuple[str, dict[str, bytes]]:
    files = {
        str(path.relative_to(vault)): path.read_bytes()
        for path in (vault / TOPIC).rglob("*")
        if path.is_file()
    }
    return run_git(vault, "ls-files", "-s"), {**files, "log.md": (vault / "log.md").read_bytes()}


def test_what_else_is_staged_stays_beside_a_record_that_goes_away(template_vault: Path) -> None:
    _of_other_paths(template_vault)
    before = _index_and_files(template_vault)
    leave(template_vault, RECORD, staged=True)

    _taken_and_released(template_vault)

    assert _index_and_files(template_vault) == before


def test_what_a_merge_in_progress_staged_is_no_dead_writers(template_vault: Path) -> None:
    """A person's own merge may bring in the record of a verdict, and it is theirs to end."""
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", "-b", "a-persons")
    leave(template_vault, RECORD, staged=True)
    run_git(template_vault, "commit", "-q", "-m", "a record on a branch")
    run_git(template_vault, "checkout", "-q", default)
    run_git(template_vault, "merge", "-q", "--no-ff", "--no-commit", "a-persons")
    assert _staged(template_vault) == [PATH]

    assert leftover_verdicts(VaultVcs(template_vault)) == ()


# --- when it is looked for --------------------------------------------------------------------------


def test_a_span_or_a_transaction_inside_a_span_puts_nothing_back(template_vault: Path) -> None:
    """The outer span may be about to commit what it has staged."""
    with vault_mutation_span(template_vault):
        leave(template_vault, RECORD, staged=True)
        with vault_mutation_span(template_vault):
            _any_next_write(template_vault)
        assert _staged(template_vault) == [PATH]


def test_a_transaction_of_its_own_puts_a_leftover_back(template_vault: Path) -> None:
    leave(template_vault, RECORD, staged=True)

    _any_next_write(template_vault)

    assert at_the_tip(template_vault) is None
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_with_nothing_staged_one_git_call_answers(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vcs, real, calls = VaultVcs(template_vault), subprocess.run, []

    def _noted(command: list[str], **options: object) -> object:
        calls.append(command)
        return real(command, **options)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", _noted)

    assert leftover_verdicts(vcs) == ()
    assert len(calls) == 1


def test_a_staged_name_that_is_no_text_hides_no_leftover_and_stops_no_write(
    template_vault: Path,
) -> None:
    blob = run_git(template_vault, "rev-parse", "HEAD:log.md").strip()
    subprocess.run(
        ["git", "update-index", "-z", "--index-info"],
        cwd=template_vault,
        input=b"100644 " + blob.encode() + b"\tcaf\xe9.md\0",
        check=True,
    )
    leave(template_vault, RECORD, staged=True)

    _any_next_write(template_vault)

    assert not (template_vault / PATH).exists()


def test_a_look_git_cannot_answer_stops_no_one_and_leaves_the_lock_free(tmp_path: Path) -> None:
    """A repository with no commit has nothing to compare the index with."""
    run_git(tmp_path, "init", "-q")

    _taken_and_released(tmp_path)

    with vault_lock(tmp_path, timeout=0):
        pass
