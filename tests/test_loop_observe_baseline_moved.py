"""A pass decides against the baseline stored when it decides, not the one it read first.

An observation reads the loop state, evaluates for minutes, then merges and records. A
person may set the baseline by hand in between. Two orders are possible: the person's
write lands while the pass evaluates, before the pass takes the vault's lock to decide;
or it arrives while the pass holds that lock, and waits. In the first order the pass must
see the person's baseline, decide against it and write no baseline of its own; in the
second the person's write lands after the pass's record. Either way the person's
baseline is the one left stored.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from support.baseline_moved import HARNESS, TOPIC
from support.baseline_moved import OnNextLoopStateRead as _OnNextLoopStateRead
from support.baseline_moved import PersonWaitingOnTheLock as _PersonWaitingOnTheLock
from support.baseline_moved import clear_by_hand as _clear_by_hand
from support.baseline_moved import set_by_hand as _set_by_hand
from support.baseline_moved import stored_baseline as _stored_baseline
from support.bound import LoopDecision, LoopRunner, seed_baseline_policy, wrap_harness_result
from support.vault import run_git

from knotica.core.loop_state import LoopStage, read_loop_state
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import VaultVcs
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore


def _evaluating(
    scalar: float, *, harness_version: str = HARNESS, during: Callable[[], None] = lambda: None
):
    """An evaluation that commits its metrics on a clone, running ``during`` before it returns."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-baseline-moved-")), ref
        )
        marker = clone.root / TOPIC / ".knotica" / "loop-eval-marker.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"scalar={scalar}\n", encoding="utf-8")
        run_git(clone.root, "add", "-A")
        run_git(clone.root, "commit", "-m", f"eval: record scalar {scalar}")
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-08T00:00:00Z",
            generation=1,
            harness_version=harness_version,
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        during()
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _commit_content_change(vault: Path) -> None:
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    (vault / TOPIC / "baseline-moved-note.md").write_text("# note\n\nnew content\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: content the pass observes")


def test_a_baseline_set_by_hand_during_a_first_evaluation_is_not_replaced_by_a_freeze(
    template_vault: Path,
) -> None:
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.42, during=lambda: _set_by_hand(template_vault, 0.90)),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    assert _stored_baseline(template_vault) == (0.90, HARNESS)
    assert result.decision is LoopDecision.fail
    assert result.message == "observation 0.4200 regressed below baseline 0.9000"


def test_a_pass_under_the_best_policy_decides_against_a_baseline_raised_by_hand_meanwhile(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    seed_baseline_policy(LocalFSStore(template_vault), template_vault, TOPIC, "best")
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.70, during=lambda: _set_by_hand(template_vault, 0.95)),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    assert _stored_baseline(template_vault) == (0.95, HARNESS)
    assert result.decision is LoopDecision.fail


def test_a_pass_decides_against_a_baseline_set_by_hand_meanwhile_under_its_own_instrument(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.90, harness_version="harness-old")
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(
            0.60,
            harness_version="harness-new",
            during=lambda: _set_by_hand(template_vault, 0.80, harness_version="harness-new"),
        ),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    assert _stored_baseline(template_vault) == (0.80, "harness-new")
    assert result.message == "observation 0.6000 regressed below baseline 0.8000"


def test_a_baseline_cleared_by_hand_during_an_evaluation_is_not_replaced_by_a_first_freeze(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.42, during=lambda: _clear_by_hand(template_vault)),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    assert _stored_baseline(template_vault) == (None, None)
    assert result.message == "observation 0.4200 holds baseline"


def test_a_baseline_lowered_by_hand_under_the_best_policy_is_not_replaced_by_a_high_water_raise(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    seed_baseline_policy(LocalFSStore(template_vault), template_vault, TOPIC, "best")
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.70, during=lambda: _set_by_hand(template_vault, 0.30)),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    assert _stored_baseline(template_vault) == (0.30, HARNESS)
    assert result.decision is LoopDecision.pass_
    assert result.message == "observation 0.7000 holds baseline"


def test_a_baseline_set_by_hand_under_another_instrument_is_not_re_frozen_nor_called_regressed(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.90, harness_version="harness-old")
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(
            0.60,
            harness_version="harness-new",
            during=lambda: _set_by_hand(template_vault, 0.80, harness_version="harness-other"),
        ),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_scalar, stored.baseline_harness_version) == (0.80, "harness-other")
    assert (result.decision, stored.stage) == (LoopDecision.pass_, LoopStage.passed)
    assert result.message == (
        "instrument changed; observation 0.6000 not compared with baseline 0.8000 "
        "set under another harness"
    )


def test_a_pass_decides_against_a_baseline_lowered_by_hand_and_still_records_its_reading(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.40, during=lambda: _set_by_hand(template_vault, 0.30)),
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()

    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert result.decision is LoopDecision.pass_
    assert result.message == "observation 0.4000 holds baseline"
    assert (stored.baseline_scalar, stored.last_scalar, stored.stage) == (
        0.30,
        0.40,
        LoopStage.passed,
    )
    assert stored.cursors[VaultVcs(template_vault).default_branch()] is not None


def test_a_baseline_set_by_hand_while_the_pass_decides_lands_after_the_pass_and_stays(
    template_vault: Path,
) -> None:
    store = _OnNextLoopStateRead(template_vault)
    person = _PersonWaitingOnTheLock(template_vault, 0.90)
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluating(0.42, during=lambda: store.arm(person.start)),
        store=store,
        arena_enabled=False,
    )
    _commit_content_change(template_vault)

    result = runner.observe_default()
    person.finish()

    assert person.started_while_the_lock_was_held is True
    assert result.message == "first observation auto-froze baseline at 0.4200"
    assert _stored_baseline(template_vault) == (0.90, HARNESS)
