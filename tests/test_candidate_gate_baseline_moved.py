"""The prompt candidate's gate decides against the baseline stored when it decides.

The gate reads the loop state, evaluates a candidate for minutes, then keeps, discards,
refuses or races it. A person may set the baseline by hand in between. Two orders are
possible: the person's write lands while the gate evaluates, before the gate takes the
vault's lock to decide; or it arrives while the gate holds that lock, and waits. In the
first order the gate must hold the candidate to the person's baseline, by today's
comparison; in the second the person's write lands after the gate's record. Either way the
person's baseline is the one left stored.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from support.baseline_moved import HARNESS, TOPIC
from support.baseline_moved import OnNextLoopStateRead as _OnNextLoopStateRead
from support.baseline_moved import PersonWaitingOnTheLock as _PersonWaitingOnTheLock
from support.baseline_moved import clear_by_hand as _clear_by_hand
from support.baseline_moved import lock_is_held_elsewhere as _lock_is_held_elsewhere
from support.baseline_moved import set_by_hand as _set_by_hand
from support.baseline_moved import stored_baseline as _stored_baseline
from support.bound import LoopDecision, LoopRunner, wrap_harness_result
from support.vault import run_git

from knotica.core.arena import ArenaStage, ScorerInfo, read_arena_state
from knotica.core.loop_state import LoopStage, read_loop_state
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import VaultVcs
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

CANDIDATE = "loop/c/wound"
#: The candidate's prompt body; the default branch holds it only once the candidate merges.
CANDIDATE_QUERY = "# candidate query\n"
#: A race whose second variant scores 0.95 and every other one below the baseline.
_SECOND_VARIANT_WINS = {1: 0.50, 2: 0.95, 3: 0.60, 4: 0.40}
#: A race may rank its variants against the gate's baseline only under this scorer.
_COMPARABLE_SCORER = ScorerInfo(id="fake-candidate-baseline-moved", comparable_to_eval=True)


def _evaluating(scalar: float, *, during: Callable[[], None] = lambda: None):
    """An evaluation of the candidate on a clone, running ``during`` before it returns."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-candidate-baseline-moved-")), ref
        )
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-08T00:00:00Z",
            generation=1,
            harness_version=HARNESS,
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


def _gate(vault: Path, evaluate, **runner_options) -> LoopRunner:
    runner_options.setdefault("arena_enabled", False)
    return LoopRunner(vault, TOPIC, evaluate=evaluate, branch_prefix="loop/c/", **runner_options)


def _open_candidate(vault: Path) -> None:
    """Land a plain prompt candidate branch, the path ``poll_once`` gates by scalar."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.checkout_branch(default)
    vcs.create_branch(CANDIDATE, default)
    vcs.checkout_branch(CANDIDATE)
    wound = vault / ".knotica" / "prompts" / "query.md"
    wound.parent.mkdir(parents=True, exist_ok=True)
    wound.write_text(CANDIDATE_QUERY, encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: candidate query.md")
    vcs.checkout_branch(default)


def _candidate_merged(vault: Path) -> bool:
    query = vault / ".knotica" / "prompts" / "query.md"
    return query.exists() and query.read_text(encoding="utf-8") == CANDIDATE_QUERY


def _scored_by_variant_tweak_index(scores: dict[int, float]) -> Callable[..., float]:
    def _score(topic: str, root: Path, body: str) -> float:
        del topic, root
        text = body.lower()
        for index, value in scores.items():
            if f"arena variant tweak {index}" in text:
                return value
        return 0.0

    return _score


def _probing_the_lock(
    vault: Path, score: Callable[..., float], lock_was_held: list[bool]
) -> Callable[..., float]:
    """``score``, recording on each call whether the vault lock is held meanwhile."""

    def _score(topic: str, root: Path, body: str) -> float:
        lock_was_held.append(_lock_is_held_elsewhere(vault))
        return score(topic, root, body)

    return _score


def test_a_candidate_that_cleared_the_old_baseline_is_discarded_below_one_raised_by_hand(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    runner = _gate(
        template_vault, _evaluating(0.60, during=lambda: _set_by_hand(template_vault, 0.90))
    )
    _open_candidate(template_vault)

    result = runner.poll_once()

    assert (result.decision, result.message) == (
        LoopDecision.fail,
        f"failed gate; deleted {CANDIDATE}",
    )
    assert not _candidate_merged(template_vault)
    assert _stored_baseline(template_vault) == (0.90, HARNESS)


def test_a_candidate_below_the_old_baseline_is_kept_above_one_lowered_by_hand(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    runner = _gate(
        template_vault, _evaluating(0.40, during=lambda: _set_by_hand(template_vault, 0.30))
    )
    _open_candidate(template_vault)

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    assert _candidate_merged(template_vault)
    assert _stored_baseline(template_vault) == (0.30, HARNESS)


def test_a_candidate_failing_a_baseline_raised_by_hand_races_against_that_baseline_without_the_lock(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.40)
    lock_was_held: list[bool] = []
    runner = _gate(
        template_vault,
        _evaluating(0.60, during=lambda: _set_by_hand(template_vault, 0.80)),
        arena_enabled=True,
        arena_score=_probing_the_lock(
            template_vault, _scored_by_variant_tweak_index(_SECOND_VARIANT_WINS), lock_was_held
        ),
        arena_scorer_info=_COMPARABLE_SCORER,
    )
    _open_candidate(template_vault)

    result = runner.poll_once()

    arena = read_arena_state(LocalFSStore(template_vault), TOPIC)
    assert arena is not None, "a candidate below the person's baseline must reach the race"
    assert (arena.baseline_scalar, arena.stage, arena.winner_id) == (
        0.80,
        ArenaStage.completed,
        "v2",
    )
    assert result.message == f"arena winner v2; deleted wound {CANDIDATE}"
    assert _stored_baseline(template_vault) == (0.80, HARNESS)
    # A race lasts minutes; holding the vault's lock through it would hold off every writer.
    assert lock_was_held and set(lock_was_held) == {False}, (
        f"the race scored its variants with the vault lock held: {lock_was_held!r}"
    )


def test_a_candidate_is_refused_not_compared_when_a_baseline_is_set_by_hand_under_another_instrument(
    template_vault: Path,
) -> None:
    # A reading under another instrument than the baseline's is exempt from the
    # comparison; the exemption is judged on the baseline stored when the gate decides.
    _set_by_hand(template_vault, 0.50)
    runner = _gate(
        template_vault,
        _evaluating(
            0.60, during=lambda: _set_by_hand(template_vault, 0.40, harness_version="harness-other")
        ),
    )
    _open_candidate(template_vault)

    result = runner.poll_once()

    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (result.decision, stored.stage) == (LoopDecision.none, LoopStage.failed)
    assert result.message.startswith(
        "gate refused: baseline 0.4000 was frozen under instrument 'harness-other'"
    )
    assert not _candidate_merged(template_vault)
    assert (stored.baseline_scalar, stored.baseline_harness_version) == (0.40, "harness-other")


def test_a_candidate_is_compared_not_refused_when_a_baseline_is_re_frozen_by_hand_under_its_instrument(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50, harness_version="harness-old")
    runner = _gate(
        template_vault, _evaluating(0.60, during=lambda: _set_by_hand(template_vault, 0.55))
    )
    _open_candidate(template_vault)

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    assert _candidate_merged(template_vault)
    assert _stored_baseline(template_vault) == (0.55, HARNESS)


def test_a_candidate_is_compared_with_zero_and_kept_when_the_baseline_is_cleared_by_hand(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    runner = _gate(template_vault, _evaluating(0.40, during=lambda: _clear_by_hand(template_vault)))
    _open_candidate(template_vault)

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    assert _candidate_merged(template_vault)
    assert _stored_baseline(template_vault) == (None, None)


def test_a_baseline_set_by_hand_while_the_gate_decides_lands_after_the_kept_candidate_and_stays(
    template_vault: Path,
) -> None:
    _set_by_hand(template_vault, 0.50)
    store = _OnNextLoopStateRead(template_vault)
    person = _PersonWaitingOnTheLock(template_vault, 0.90)
    runner = _gate(
        template_vault, _evaluating(0.60, during=lambda: store.arm(person.start)), store=store
    )
    _open_candidate(template_vault)

    result = runner.poll_once()
    person.finish()

    assert person.started_while_the_lock_was_held is True
    assert result.decision is LoopDecision.pass_
    assert _stored_baseline(template_vault) == (0.90, HARNESS)
