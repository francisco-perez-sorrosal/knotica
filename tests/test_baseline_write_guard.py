"""The loop-state writer takes a baseline change only from a person's hand or with its reading.

The operation label a caller passes is the caller's own word, so a write that changes the
baseline under the runner's own ``loop-state`` label must prove where the baseline came from:
the reading the evaluation took, equal to what is written. A write with no reading keeps the
baseline as stored and lands everything else; a reading that is not the baseline is refused;
the hand-set operations stay a person's.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from support.bound import (
    LoopRunner,
    VaultVcs,
    seed_baseline,
    seed_baseline_policy,
    write_loop_state,
)
from support.autonomy import switch_topic_on
from support.vault import git_head_sha, run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopDecision, wrap_harness_result
from knotica.core.loop_state import (
    LoopState,
    Reading,
    empty_loop_state,
    loop_state_path,
    read_loop_state,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
HARNESS = "fake-guard"
SCALAR = 0.62
KINDS: tuple[PrincipalKind, ...] = ("human", "agent", "gate", "policy")


@pytest.fixture(autouse=True)
def _topic_switched_on(template_vault: Path) -> None:
    """These tests act as the loop's surface, which works only on a topic a person switched on."""
    switch_topic_on(template_vault, TOPIC)


def _principal(kind: PrincipalKind) -> Principal:
    return Principal(kind, f"{kind}-under-test", "loop")


def _with_baseline(scalar: float = SCALAR, harness: str = HARNESS) -> LoopState:
    return empty_loop_state(TOPIC).model_copy(
        update={"baseline_scalar": scalar, "baseline_harness_version": harness}
    )


def _write(vault: Path, state: LoopState, kind: PrincipalKind, **kwargs: object) -> LoopState:
    return write_loop_state(
        LocalFSStore(vault),
        vault,
        state,
        title="record loop state",
        principal=_principal(kind),
        **kwargs,
    )


@pytest.mark.parametrize("kind", KINDS)
def test_a_baseline_change_with_no_reading_keeps_the_stored_baseline_and_writes_the_rest(
    template_vault: Path, kind: PrincipalKind
) -> None:
    seed_baseline(LocalFSStore(template_vault), template_vault, _with_baseline())
    before = git_head_sha(template_vault)
    handed = _with_baseline(scalar=0.99, harness="another-instrument").model_copy(
        update={
            "baseline_corpus_ref": "git:elsewhere",
            "baseline_golden_manifest_sha": "f" * 64,
            "last_error": "seen",
        }
    )
    written = _write(template_vault, handed, kind)
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_scalar, stored.baseline_harness_version) == (SCALAR, HARNESS)
    assert (stored.baseline_corpus_ref, stored.baseline_golden_manifest_sha) == (None, None)
    assert stored.last_error == "seen"
    assert written.baseline_scalar == SCALAR
    assert written.last_error == "seen"
    assert git_head_sha(template_vault) != before
    assert run_git(template_vault, "rev-list", "--count", f"{before}..HEAD").strip() == "1"


@pytest.mark.parametrize("kind", KINDS)
def test_a_baseline_handed_over_when_none_is_stored_stays_absent(
    template_vault: Path, kind: PrincipalKind
) -> None:
    written = _write(template_vault, _with_baseline().model_copy(update={"last_error": "x"}), kind)
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_scalar, stored.baseline_harness_version) == (None, None)
    assert stored.last_error == "x"
    assert written.baseline_scalar is None


def test_a_reading_that_is_not_the_baseline_written_is_refused_naming_both(
    template_vault: Path,
) -> None:
    with pytest.raises(KnoticaError) as refused:
        _write(template_vault, _with_baseline(), "agent", measured=Reading(SCALAR + 0.1, HARNESS))
    assert "0.62" in str(refused.value) and "0.72" in str(refused.value)


@pytest.mark.parametrize("kind", KINDS)
def test_a_baseline_change_with_the_reading_it_was_taken_from_proceeds(
    template_vault: Path, kind: PrincipalKind
) -> None:
    written = _write(template_vault, _with_baseline(), kind, measured=Reading(SCALAR, HARNESS))
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_scalar, stored.baseline_harness_version) == (SCALAR, HARNESS)
    assert written.baseline_scalar == SCALAR
    trailer = run_git(template_vault, "log", "-1", "--format=%(trailers:only,unfold)")
    assert "Knotica-Operation: loop-state" in trailer


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "reading",
    [Reading(SCALAR + 0.1, HARNESS), Reading(SCALAR, "another-instrument")],
    ids=["another-scalar", "another-instrument"],
)
def test_a_baseline_that_differs_from_its_reading_is_refused(
    template_vault: Path, kind: PrincipalKind, reading: Reading
) -> None:
    head = git_head_sha(template_vault)
    with pytest.raises(KnoticaError) as refused:
        _write(template_vault, _with_baseline(), kind, measured=reading)
    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert git_head_sha(template_vault) == head
    assert not (template_vault / loop_state_path(TOPIC)).exists()


@pytest.mark.parametrize("kind", KINDS)
def test_a_write_that_leaves_the_baseline_as_stored_needs_no_reading(
    template_vault: Path, kind: PrincipalKind
) -> None:
    seed_baseline(LocalFSStore(template_vault), template_vault, _with_baseline())
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    _write(template_vault, stored.model_copy(update={"last_error": "seen"}), kind)
    after = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert after is not None
    assert after.last_error == "seen"
    assert after.baseline_scalar == SCALAR


@pytest.mark.parametrize("kind", KINDS)
def test_a_state_with_no_baseline_is_written_without_a_reading(
    template_vault: Path, kind: PrincipalKind
) -> None:
    _write(template_vault, empty_loop_state(TOPIC), kind)
    assert read_loop_state(LocalFSStore(template_vault), TOPIC) is not None


def _stored_policy(vault: Path) -> str:
    stored = read_loop_state(LocalFSStore(vault), TOPIC)
    assert stored is not None
    return stored.baseline_policy


@pytest.mark.parametrize("kind", KINDS)
def test_a_write_keeps_the_stored_policy_and_writes_the_rest(
    template_vault: Path, kind: PrincipalKind
) -> None:
    seed_baseline_policy(LocalFSStore(template_vault), template_vault, TOPIC, "best")
    handed = empty_loop_state(TOPIC).model_copy(
        update={"baseline_policy": "latest", "last_error": "seen"}
    )
    written = _write(template_vault, handed, kind)
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_policy, stored.last_error) == ("best", "seen")
    assert (written.baseline_policy, written.last_error) == ("best", "seen")


@pytest.mark.parametrize("kind", KINDS)
def test_a_write_naming_a_policy_where_none_is_stored_keeps_the_policy_of_an_empty_state(
    template_vault: Path, kind: PrincipalKind
) -> None:
    handed = empty_loop_state(TOPIC).model_copy(update={"baseline_policy": "best"})
    written = _write(template_vault, handed, kind)
    assert written.baseline_policy == empty_loop_state(TOPIC).baseline_policy
    assert _stored_policy(template_vault) == "latest"


@pytest.mark.parametrize("kind", KINDS)
def test_a_write_with_a_matching_reading_changes_the_baseline_and_keeps_the_stored_policy(
    template_vault: Path, kind: PrincipalKind
) -> None:
    seed_baseline_policy(LocalFSStore(template_vault), template_vault, TOPIC, "best")
    handed = _with_baseline().model_copy(update={"baseline_policy": "latest"})
    written = _write(template_vault, handed, kind, measured=Reading(SCALAR, HARNESS))
    stored = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert stored is not None
    assert (stored.baseline_scalar, stored.baseline_policy) == (SCALAR, "best")
    assert written.baseline_policy == "best"


def test_a_hand_set_operation_by_a_person_proceeds_with_no_reading(template_vault: Path) -> None:
    written = _write(
        template_vault,
        _with_baseline(),
        "human",
        operation=TransactionOperation.REBASELINE,
    )
    assert written.baseline_scalar == SCALAR
    trailer = run_git(template_vault, "log", "-1", "--format=%(trailers:only,unfold)")
    assert "Knotica-Operation: rebaseline" in trailer


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_hand_set_operation_by_anyone_else_is_still_refused_by_the_transaction(
    template_vault: Path, kind: PrincipalKind
) -> None:
    head = git_head_sha(template_vault)
    with pytest.raises(KnoticaError) as refused:
        _write(
            template_vault,
            _with_baseline(),
            kind,
            operation=TransactionOperation.REBASELINE,
            measured=Reading(SCALAR, HARNESS),
        )
    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert "instrument commit" in str(refused.value)
    assert git_head_sha(template_vault) == head


def test_the_runners_own_hand_set_methods_behave_as_before(template_vault: Path) -> None:
    person = _runner(template_vault, "human")
    assert person.set_baseline(0.5, harness_version=HARNESS).baseline_scalar == 0.5

    agent = _runner(template_vault, "agent")
    head = git_head_sha(template_vault)
    with pytest.raises(KnoticaError) as refused:
        agent.set_baseline(0.4, harness_version=HARNESS)
    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert git_head_sha(template_vault) == head


def test_the_runners_hand_set_policy_method_changes_the_policy_for_a_person_only(
    template_vault: Path,
) -> None:
    assert _runner(template_vault, "human").set_baseline_policy("best").baseline_policy == "best"
    assert _stored_policy(template_vault) == "best"

    for kind in ("agent", "gate", "policy"):
        head = git_head_sha(template_vault)
        with pytest.raises(KnoticaError) as refused:
            _runner(template_vault, kind).set_baseline_policy("latest")
        assert refused.value.code is ErrorCode.ACCESS_DENIED
        assert git_head_sha(template_vault) == head
    assert _stored_policy(template_vault) == "best"


# --- the pass: a first freeze, a re-freeze and a high-water raise carry their reading ---


def _evaluating(scalar: float, harness: str = HARNESS):
    """An evaluation that reads ``scalar`` under ``harness`` from a clone of the vault."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="knotica-guard-")), ref)
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-07-17T00:00:00Z",
            generation=1,
            harness_version=harness,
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
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _content_change(vault: Path, note: str) -> None:
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    (vault / TOPIC / "observed-note.md").write_text(f"# note\n\n{note}\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", f"test: {note}")


def _runner(
    vault: Path, kind: PrincipalKind, scalar: float = SCALAR, harness: str = HARNESS
) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=_evaluating(scalar, harness),
        arena_enabled=False,
        principal=_principal(kind),
    )


def _pass_by(vault: Path, kind: PrincipalKind, scalar: float, harness: str = HARNESS):
    runner = _runner(vault, kind, scalar, harness)
    _content_change(vault, f"content read at {scalar} under {harness}")
    return runner.observe_default()


@pytest.mark.parametrize("kind", ["agent", "policy"])
def test_a_pass_freezes_a_first_baseline_from_what_it_measured(
    template_vault: Path, kind: PrincipalKind
) -> None:
    observed = _pass_by(template_vault, kind, 0.7)
    assert observed.decision is LoopDecision.pass_
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert (state.baseline_scalar, state.baseline_harness_version) == (0.7, HARNESS)


@pytest.mark.parametrize("kind", ["agent", "policy"])
def test_a_pass_re_freezes_after_the_instrument_changes(
    template_vault: Path, kind: PrincipalKind
) -> None:
    person = _runner(template_vault, "human")
    person.set_baseline(0.9, harness_version="harness-old")

    observed = _pass_by(template_vault, kind, 0.6)
    assert "re-frozen" in observed.message
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert (state.baseline_scalar, state.baseline_harness_version) == (0.6, HARNESS)


@pytest.mark.parametrize("kind", ["agent", "policy"])
def test_a_pass_raises_a_high_water_mark_to_what_it_measured(
    template_vault: Path, kind: PrincipalKind
) -> None:
    person = _runner(template_vault, "human")
    person.set_baseline(0.5, harness_version=HARNESS)
    person.set_baseline_policy("best")

    observed = _pass_by(template_vault, kind, 0.8)
    assert "high-water" in observed.message
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert state.baseline_scalar == 0.8


@pytest.mark.parametrize("kind", ["agent", "policy"])
def test_a_pass_that_finishes_after_a_person_set_a_baseline_leaves_it_in_place(
    template_vault: Path, kind: PrincipalKind
) -> None:
    person = _runner(template_vault, "human")
    person.set_baseline(0.5, harness_version=HARNESS)
    measuring = _evaluating(0.6)

    def _evaluate_while_a_person_rebaselines(topic: str, source_root: Path, ref: str | None):
        person.set_baseline(0.55, harness_version=HARNESS)
        return measuring(topic, source_root, ref)

    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate_while_a_person_rebaselines,
        arena_enabled=False,
        principal=_principal(kind),
    )
    _content_change(template_vault, "content read while a person rebaselines")
    observed = runner.observe_default()
    assert "holds baseline" in observed.message
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert state.baseline_scalar == 0.55
    assert state.last_scalar == 0.6


@pytest.mark.parametrize("kind", ["agent", "policy"])
def test_a_pass_that_finishes_after_a_person_changed_the_policy_leaves_it_in_place(
    template_vault: Path, kind: PrincipalKind
) -> None:
    person = _runner(template_vault, "human")
    person.set_baseline(0.5, harness_version=HARNESS)
    measuring = _evaluating(0.6)

    def _evaluate_while_a_person_changes_the_policy(topic: str, source_root: Path, ref: str | None):
        person.set_baseline_policy("best")
        return measuring(topic, source_root, ref)

    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=_evaluate_while_a_person_changes_the_policy,
        arena_enabled=False,
        principal=_principal(kind),
    )
    _content_change(template_vault, "content read while a person changes the policy")
    runner.observe_default()
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert state is not None
    assert state.baseline_policy == "best"
    assert state.last_scalar == 0.6
