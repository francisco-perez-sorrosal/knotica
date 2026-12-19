"""The two guards at a loop tick's entries: the vault's checkout, and whose candidate it is.

A tick acts only while the vault is checked out on its default branch: off it (another branch or
a detached head) the observation and the candidate gate each decline, ask no evaluation and change
no ref, checkout or file, at every entry. A runner judges only its own topic's candidates: one
named for another topic of the vault is passed over, unrecorded and unevaluated, and that topic's
runner judges it. The evaluation is a stand-in over a real clone, so no scenario calls a model;
the assertion that matters most in each is that the stand-in was never asked.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest
from test_work_gate import BASELINE, HARNESS, NOT_WORSE, TOPIC, _publish, _stand_in, _tip

import knotica.cli.loop as loop_cli
import knotica.service.manager as service_manager
from knotica.core.branch_namespaces import candidate_topic
from knotica.core.candidate_gate import belongs_to_another_topic
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopCycleResult, LoopDecision
from knotica.core.operations.create_topic import create_topic
from knotica.mcp_server.tools_source_ingest import _run_gate
from knotica.mcp_server.tools_vault import _execute_run_eval, _execute_run_once, _hold_preview
from knotica.store import LocalFSStore
from support.autonomy import switch_topic_on
from support.bound import LoopRunner, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)
from support.vault import run_git

PERSON_BRANCH = "a-persons-branch"
ANOTHER_TOPIC = "robotics"


def _runner(vault: Path, topic: str = TOPIC) -> tuple[LoopRunner, list[str | None]]:
    """A runner for ``topic`` over a person-frozen baseline and the stand-in, and what it asked."""
    asked: list[str | None] = []
    evaluate = _stand_in(NOT_WORSE, asked)
    LoopRunner(vault, topic, evaluate=evaluate, principal=TEST_PRINCIPAL).set_baseline(
        BASELINE, harness_version=HARNESS
    )
    runner = LoopRunner(
        vault, topic, evaluate=evaluate, branch_prefix="loop/c/", principal=TEST_PRINCIPAL
    )
    return runner, asked


def _the_vaults_git(vault: Path) -> tuple[str, str, str, str]:
    """Every ref, the head, the checked-out branch and the working tree: equal when nothing moved."""
    return (
        run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
        run_git(vault, "rev-parse", "HEAD"),
        run_git(vault, "rev-parse", "--abbrev-ref", "HEAD"),
        run_git(vault, "status", "--porcelain"),
    )


def _a_prompt_candidate(vault: Path, name: str, page: str) -> tuple[str, str]:
    """A candidate branch ``name`` one commit ahead of the default branch, writing ``page``."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", name, default)
    (vault / page).parent.mkdir(parents=True, exist_ok=True)
    (vault / page).write_text("# a proposed change\n", encoding="utf-8")
    run_git(vault, "add", "--", page)
    run_git(vault, "commit", "-q", "-m", f"candidate {name}")
    run_git(vault, "checkout", "-q", default)
    return name, _tip(vault, name)


def _a_source_candidate(vault: Path) -> tuple[str, str]:
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-guard", gap_id="gap-guard")
    branch = publish_source_candidate(vault, store, suggestion_id)
    return branch, _tip(vault, branch)


def _a_pending_candidate(vault: Path, kind: str) -> str:
    if kind == "source":
        return _a_source_candidate(vault)[0]
    if kind == "work":
        return _publish(vault, "three-pages")[0]
    return _a_prompt_candidate(vault, f"loop/c/{TOPIC}/a-prompt-change", f"{TOPIC}/proposed.md")[0]


def _leave_the_default_branch(vault: Path, how: str) -> str:
    """Check out a person's branch or detach the head; answer what the decline should name."""
    if how == "detached":
        run_git(vault, "checkout", "-q", "--detach")
        return "detached"
    run_git(vault, "checkout", "-q", "-b", PERSON_BRANCH)
    return PERSON_BRANCH


def _assert_declined_off(result: LoopCycleResult, checked_out: str, default: str) -> None:
    assert (result.acted, result.decision, result.scalar) == (False, LoopDecision.none, None)
    assert checked_out in result.message
    assert repr(default) in result.message
    assert f"checking out {default!r} resumes the loop" in result.message


# --- off the default branch, a tick declines at both entries -------------------------------------

_ENTRIES: dict[str, Callable[[LoopRunner], LoopCycleResult]] = {
    "the observation": lambda runner: runner.observe_default(),
    "the forced observation": lambda runner: runner.observe_default(force=True),
    "the candidate gate": lambda runner: runner.poll_once(),
}


@pytest.mark.parametrize("how", ["a persons branch", "detached"])
@pytest.mark.parametrize("entry", list(_ENTRIES))
def test_a_tick_off_the_default_branch_declines_asks_nothing_and_moves_nothing(
    template_vault: Path, entry: str, how: str
) -> None:
    runner, asked = _runner(template_vault)
    _a_pending_candidate(template_vault, "prompt")
    default = VaultVcs(template_vault).default_branch()
    checked_out = _leave_the_default_branch(template_vault, how)
    before = _the_vaults_git(template_vault)

    declined = _ENTRIES[entry](runner)

    assert asked == []
    assert _the_vaults_git(template_vault) == before
    _assert_declined_off(declined, checked_out, default)


@pytest.mark.parametrize("kind", ["source", "prompt", "work"])
def test_the_gate_declines_off_the_default_branch_whatever_kind_is_pending(
    template_vault: Path, kind: str
) -> None:
    runner, asked = _runner(template_vault)
    _a_pending_candidate(template_vault, kind)
    default = VaultVcs(template_vault).default_branch()
    _leave_the_default_branch(template_vault, "a persons branch")
    before = _the_vaults_git(template_vault)

    declined = runner.poll_once()

    assert asked == []
    assert _the_vaults_git(template_vault) == before
    _assert_declined_off(declined, PERSON_BRANCH, default)


def test_back_on_the_default_branch_the_next_tick_judges_as_before(
    template_vault: Path,
) -> None:
    runner, asked = _runner(template_vault)
    branch = _a_pending_candidate(template_vault, "prompt")
    tip = _tip(template_vault, branch)
    default = VaultVcs(template_vault).default_branch()
    _leave_the_default_branch(template_vault, "a persons branch")
    runner.observe_default()
    runner.poll_once()
    run_git(template_vault, "checkout", "-q", default)

    judged = runner.poll_once()

    assert (judged.acted, judged.decision, judged.branch) == (True, LoopDecision.pass_, branch)
    assert asked == [tip]


def test_back_on_the_default_branch_the_next_observation_evaluates_its_head(
    template_vault: Path,
) -> None:
    runner, asked = _runner(template_vault)
    default = VaultVcs(template_vault).default_branch()
    _leave_the_default_branch(template_vault, "detached")
    runner.observe_default()
    run_git(template_vault, "checkout", "-q", default)
    (template_vault / TOPIC / "new-content.md").write_text("# new\n", encoding="utf-8")
    run_git(template_vault, "add", "--", f"{TOPIC}/new-content.md")
    run_git(template_vault, "commit", "-q", "-m", "a person's page")

    observed = runner.observe_default()

    assert observed.acted is True
    assert len(asked) == 1


# --- the billed entries and their previews --------------------------------------------------------


def _stand_in_asked(asked: list[str | None]):
    """The stand-in, tolerating the evaluation knobs ``run_eval`` binds into it."""
    stand_in = _stand_in(NOT_WORSE, asked)
    return lambda topic, root, ref, **_knobs: stand_in(topic, root, ref)


def _data(answered: dict) -> dict:
    return answered["data"] if "data" in answered else answered


def test_run_once_off_the_default_branch_declines_both_legs_and_bills_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    runner, _ = _runner(template_vault)
    _a_pending_candidate(template_vault, "prompt")
    _leave_the_default_branch(template_vault, "a persons branch")
    before = _the_vaults_git(template_vault)
    asked: list[str | None] = []

    with (
        patch("knotica.core.loop.harness_evaluate", _stand_in_asked(asked)),
        patch("knotica.mcp_server.tools_vault.harness_evaluate", _stand_in_asked(asked)),
    ):
        data = _data(
            _execute_run_once(runner._store, template_vault, TOPIC, principal=TEST_PRINCIPAL)
        )

    assert asked == []
    assert _the_vaults_git(template_vault) == before
    assert (data["billed"], data["acted"], data["observed"]["acted"]) == (False, False, False)
    assert PERSON_BRANCH in data["message"] and PERSON_BRANCH in data["observed"]["message"]


def test_run_eval_off_the_default_branch_declines_and_bills_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    runner, _ = _runner(template_vault)
    _leave_the_default_branch(template_vault, "detached")
    before = _the_vaults_git(template_vault)
    asked: list[str | None] = []

    with patch("knotica.mcp_server.tools_vault.harness_evaluate", _stand_in_asked(asked)):
        data = _data(
            _execute_run_eval(
                runner._store,
                template_vault,
                TOPIC,
                worker="a-worker",
                judge="a-judge",
                num_threads=1,
                principal=TEST_PRINCIPAL,
            )
        )

    assert asked == []
    assert _the_vaults_git(template_vault) == before
    assert (data["billed"], data["acted"]) == (False, False)
    assert "detached" in data["message"]


@pytest.mark.parametrize("force", [False, True], ids=["run_once", "run_eval"])
def test_the_preview_holds_off_the_default_branch_with_the_ticks_own_words(
    vault_config: Path, template_vault: Path, force: bool
) -> None:
    runner, asked = _runner(template_vault)
    _leave_the_default_branch(template_vault, "a persons branch")
    declined = runner.poll_once()

    preview = _hold_preview(
        runner._store, template_vault, TOPIC, force=force, principal=TEST_PRINCIPAL
    )

    assert asked == []
    assert preview["held"] is True
    assert declined.message in preview["reasons"]


def test_the_preview_on_the_default_branch_names_no_checkout_hold(
    vault_config: Path, template_vault: Path
) -> None:
    runner, _ = _runner(template_vault)

    preview = _hold_preview(
        runner._store, template_vault, TOPIC, force=True, principal=TEST_PRINCIPAL
    )

    assert not any("resumes the loop" in reason for reason in preview["reasons"])


# --- whose candidate: a runner judges only its own topic's ----------------------------------------


def _two_topics(vault: Path) -> tuple[tuple[LoopRunner, list], tuple[LoopRunner, list]]:
    """The runner of ``ANOTHER_TOPIC`` (``a``) and of ``TOPIC`` (``b``), each with what it asked."""
    create_topic(LocalFSStore(vault), vault, ANOTHER_TOPIC, principal=TEST_PRINCIPAL)
    return _runner(vault, ANOTHER_TOPIC), _runner(vault, TOPIC)


def _b_candidate(vault: Path, kind: str) -> tuple[str, str]:
    if kind == "source":
        return _a_source_candidate(vault)
    return _a_prompt_candidate(vault, f"loop/c/{TOPIC}/a-prompt-change", f"{TOPIC}/proposed.md")


@pytest.mark.parametrize("kind", ["source", "prompt"])
def test_another_topics_candidate_is_passed_over_and_judged_by_its_own_runner(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    stub_headless_trainset_grower(monkeypatch)
    (a, a_asked), (b, b_asked) = _two_topics(template_vault)
    branch, tip = _b_candidate(template_vault, kind)
    before = _the_vaults_git(template_vault)

    passed_over = a.poll_once()

    assert a_asked == []
    assert _the_vaults_git(template_vault) == before
    assert passed_over.acted is False
    assert passed_over.message == "no pending loop branches"

    judged = b.poll_once()

    assert (judged.acted, judged.branch) == (True, branch)
    assert b_asked == [tip]


@pytest.mark.parametrize(
    "name",
    ["loop/c/an-untopiced-change", "loop/c/not-a-topic/a-change"],
    ids=["no name segment", "a name that is no topic"],
)
def test_a_candidate_whose_name_carries_no_topic_is_judged_as_before(
    template_vault: Path, name: str
) -> None:
    (a, a_asked), _ = _two_topics(template_vault)
    branch, tip = _a_prompt_candidate(template_vault, name, f"{ANOTHER_TOPIC}/proposed.md")

    judged = a.poll_once()

    assert (judged.acted, judged.branch) == (True, branch)
    assert a_asked == [tip]


@pytest.mark.parametrize(
    ("branch", "carried"),
    [
        (f"loop/c/{TOPIC}/source-abcd1234", TOPIC),
        (f"loop/c/{TOPIC}/a-prompt-change", TOPIC),
        ("loop/c/an-untopiced-change", None),
        ("loop/c//a-change", None),
        (f"loop/c/{TOPIC}/", None),
        ("loop/r/agentic-systems/x", None),
    ],
)
def test_a_candidates_name_carries_the_segment_after_the_candidate_root(
    branch: str, carried: str | None
) -> None:
    assert candidate_topic(branch) == carried


@pytest.mark.parametrize(
    ("leaf", "topic_exists", "passed_over"),
    [
        ("source-abcd1234", False, True),
        ("work-three-pages.0123456789ab", False, True),
        ("a-prompt-change", True, True),
        ("a-prompt-change", False, False),
    ],
    ids=[
        "a source names its topic by form",
        "published work names its topic by form",
        "a prompt naming a topic of the vault",
        "a prompt naming no topic of the vault",
    ],
)
def test_whose_candidate_is_decided_by_its_kind_and_the_vaults_topics(
    template_vault: Path, leaf: str, topic_exists: bool, passed_over: bool
) -> None:
    if topic_exists:
        create_topic(
            LocalFSStore(template_vault), template_vault, ANOTHER_TOPIC, principal=TEST_PRINCIPAL
        )
    runner, _ = _runner(template_vault)

    assert belongs_to_another_topic(runner, f"loop/c/{ANOTHER_TOPIC}/{leaf}") is passed_over
    assert belongs_to_another_topic(runner, f"loop/c/{TOPIC}/{leaf}") is False


# --- where the loop runs unattended, a tick declined for the checkout says why, once -------------


def _switched_on(vault: Path) -> LoopRunner:
    """A runner of ``TOPIC`` over a frozen baseline, the topic switched on, on the default branch."""
    runner, _ = _runner(vault)
    switch_topic_on(vault, TOPIC)
    return runner


def _the_daemons_tick(vault: Path, asked: list[str | None]) -> None:
    with patch("knotica.core.loop.harness_evaluate", _stand_in_asked(asked)):
        service_manager._default_run_topic(vault, TOPIC)


def _the_watchers_cycle(
    runner: LoopRunner, vault: Path, asked: list[str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One cycle of the poll-forever watcher over ``runner`` on the stand-in, then a Ctrl-C."""
    runner._evaluate = _stand_in_asked(asked)

    def _interrupt(_seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(loop_cli, "time", type("Clock", (), {"sleep": staticmethod(_interrupt)}))
    monkeypatch.setattr(loop_cli, "_refresh_runner", lambda runner, cadence, *_: (runner, cadence))
    args = argparse.Namespace(interval=0.2, topic=TOPIC, no_observe=False, no_arena=False)
    assert loop_cli._watch(runner, args, vault) == 0


def _commit_content(vault: Path) -> None:
    """A person's page on the default branch: content the next observation evaluates."""
    (vault / TOPIC / "new-content.md").write_text("# new\n", encoding="utf-8")
    run_git(vault, "add", "--", f"{TOPIC}/new-content.md")
    run_git(vault, "commit", "-q", "-m", "a person's page")


def test_the_daemons_tick_off_the_default_branch_says_why_once_and_asks_nothing(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _switched_on(template_vault)
    asked: list[str | None] = []
    _leave_the_default_branch(template_vault, "a persons branch")
    reason = runner.poll_once().message
    capsys.readouterr()

    _the_daemons_tick(template_vault, asked)

    assert asked == []
    assert capsys.readouterr().err.splitlines() == [reason]
    assert PERSON_BRANCH in reason


def test_the_daemons_tick_on_the_default_branch_prints_what_it_did_before(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _switched_on(template_vault)
    asked: list[str | None] = []
    _commit_content(template_vault)

    _the_daemons_tick(template_vault, asked)

    printed = capsys.readouterr().err.splitlines()
    assert len(asked) == 1
    assert len(printed) == 1 and "tick declined" not in printed[0], printed


def test_the_watchers_cycle_off_the_default_branch_says_why_once_and_asks_nothing(
    template_vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _switched_on(template_vault)
    asked: list[str | None] = []
    _leave_the_default_branch(template_vault, "detached")
    reason = runner.poll_once().message
    capsys.readouterr()

    _the_watchers_cycle(runner, template_vault, asked, monkeypatch)

    assert asked == []
    assert capsys.readouterr().out.splitlines() == [reason]
    assert "detached" in reason


def test_the_watchers_cycle_on_the_default_branch_prints_what_it_did_before(
    template_vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _switched_on(template_vault)
    asked: list[str | None] = []
    _commit_content(template_vault)

    _the_watchers_cycle(runner, template_vault, asked, monkeypatch)

    printed = capsys.readouterr().out.splitlines()
    assert len(asked) == 1
    assert len(printed) == 1 and "tick declined" not in printed[0], printed


@pytest.mark.parametrize("how", ["a persons branch", "detached"])
def test_a_one_shot_tick_off_the_default_branch_says_why_once_and_asks_nothing(
    template_vault: Path, capsys: pytest.CaptureFixture[str], how: str
) -> None:
    runner, asked = _runner(template_vault)
    _a_pending_candidate(template_vault, "prompt")
    _leave_the_default_branch(template_vault, how)
    reason = runner.poll_once().message
    capsys.readouterr()

    failed = loop_cli._tick(runner, observe=True)

    assert asked == []
    assert failed is False
    assert capsys.readouterr().out.splitlines() == [reason]


def test_a_submitted_ingest_off_the_default_branch_raises_the_checkouts_reason_at_once(
    vault_config: Path, template_vault: Path
) -> None:
    runner, _ = _runner(template_vault)
    branch, _tip_sha = _a_source_candidate(template_vault)
    _leave_the_default_branch(template_vault, "a persons branch")
    reason = runner.poll_once().message
    before = _the_vaults_git(template_vault)
    asked: list[str | None] = []

    with (
        patch("knotica.mcp_server.tools_source_ingest.harness_evaluate", _stand_in_asked(asked)),
        pytest.raises(KnoticaError) as refused,
    ):
        _run_gate(runner._store, template_vault, TOPIC, branch, principal=TEST_PRINCIPAL)

    assert asked == []
    assert _the_vaults_git(template_vault) == before
    assert refused.value.code is ErrorCode.GIT_ERROR
    assert reason in refused.value.message
    assert "stays published" in refused.value.fix and "tend doctor" not in refused.value.fix
