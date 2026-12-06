"""The principal the loop runner holds for a pass, and the exact operation each write names.

Every loop write commits under one subject name, ``loop``, for different things: a
person freezing a baseline (``rebaseline``) or changing its policy
(``baseline-policy``) is a *decision*; the runner's own bookkeeping
(``loop-state``) and the self-healed union-merge attribute (``merge-attribute``)
are *records*. The runner is built with the principal that started the pass and
records it on every commit the pass makes, the arena's included, without changing
any commit subject.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from knotica.core.arena import HEURISTIC_SCORER, ScorerInfo, VariantSpec
from knotica.core.loop import LoopDecision, LoopRunner, build_loop_runner, harness_evaluate
from knotica.core.loop_attempt import record_failed_attempt
from knotica.core.loop_gap_redirect import classify_and_persist_gaps, maybe_redirect_to_gaps
from knotica.core.loop_state import (
    empty_loop_state,
    read_loop_state,
    write_loop_state,
)
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.store import LocalFSStore
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

TOPIC = "agentic-systems"
HARNESS = "fake-loop-principal"
BASELINE = 0.5
CANDIDATE = "loop/c/wound"
_COMPARABLE_SCORER = ScorerInfo(id="fake-loop-principal", comparable_to_eval=True)
_TESTER_PRINCIPAL_LINES = [
    "Knotica-Principal-Kind: human",
    "Knotica-Principal-Id: test-owner",
    "Knotica-Surface: cli",
]


# --- reading a commit back ----------------------------------------------------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    """A commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _subject(vault: Path, revision: str = "HEAD") -> str:
    return run_git(vault, "log", "-1", "--format=%s", revision).strip()


def _tester_block(operation: str) -> list[str]:
    return [*_TESTER_PRINCIPAL_LINES, f"Knotica-Operation: {operation}"]


def _commits_since(vault: Path, base: str) -> list[str]:
    """Every commit made after ``base``, oldest first."""
    return run_git(vault, "rev-list", "--reverse", f"{base}..HEAD").split()


def _principals_of(vault: Path, commits: list[str]) -> set[tuple[str, ...]]:
    """The distinct principal lines (the operation line left out) across ``commits``."""
    return {
        tuple(line for line in _trailers(vault, sha) if not line.startswith("Knotica-Operation:"))
        for sha in commits
    }


def _operations_of(vault: Path, commits: list[str]) -> set[str]:
    return {
        line.removeprefix("Knotica-Operation: ")
        for sha in commits
        for line in _trailers(vault, sha)
        if line.startswith("Knotica-Operation:")
    }


# --- building a runner and its inputs -----------------------------------------------


def _unused_evaluate(topic: str, source_root: Path, ref: str | None) -> object:
    raise AssertionError("this case never evaluates")


def _runner(vault: Path, **extra: object) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=_unused_evaluate,  # type: ignore[arg-type]
        principal=TEST_PRINCIPAL,
        **extra,  # type: ignore[arg-type]
    )


def _seed_metrics(vault: Path, scalar: float) -> None:
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-18T00:01:00Z",
        generation=1,
        harness_version=HARNESS,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref="git:seeded",
        artifact_ref=None,
    )
    path = vault / TOPIC / ".knotica" / "metrics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.to_json_line() + "\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: seed metrics history")


def _drop_union_merge_rule(vault: Path) -> None:
    (vault / ".gitattributes").write_text("# no merge rules yet\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: drop the union merge rule")


def _outcome(vault: Path, scalar: float = 0.4) -> SimpleNamespace:
    return SimpleNamespace(
        scalar=scalar,
        generation=2,
        harness_version=HARNESS,
        corpus_ref="git:seeded",
        clone_root=vault,
    )


def _fake_run_eval(seen: dict[str, object]):
    """Stand-in for the billed harness: records the principal it was handed."""

    def _run_eval(topic: str, *, source_root: Path, **kwargs: object) -> SimpleNamespace:
        seen["principal"] = kwargs.get("principal")
        return SimpleNamespace(
            record=SimpleNamespace(
                scalar=0.9, generation=1, harness_version=HARNESS, corpus_ref="corpus-1"
            ),
            clone_root=source_root,
        )

    return _run_eval


def _race_inside_a_pass(vault: Path, *, best: float) -> list[str]:
    """Run the runner's gate-fail arena leg on a candidate; return the commits it made."""
    scalars = iter([0.1, best])
    runner = _runner(
        vault,
        arena_score=lambda *_a: next(scalars),
        arena_scorer_info=_COMPARABLE_SCORER,
        arena_variants=[
            VariantSpec(id=f"v{i}", label=f"variant-{i}", body=f"body {i}\n") for i in (1, 2)
        ],
    )
    runner.set_baseline(BASELINE, harness_version=HARNESS)
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None
    base = git_head_sha(vault)

    runner._race_then_resolve(state, CANDIDATE, "0" * 40, _outcome(vault))  # type: ignore[arg-type]

    return _commits_since(vault, base)


# --- the four members ---------------------------------------------------------------


def test_writing_loop_state_records_the_state_member_and_keeps_the_subject(
    template_vault: Path,
) -> None:
    write_loop_state(
        LocalFSStore(template_vault),
        template_vault,
        empty_loop_state(TOPIC),
        title="update loop state",
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("loop-state")
    assert _subject(template_vault) == f"knotica(loop): {TOPIC} — update loop state"


def test_freezing_a_baseline_records_a_rebaseline_decision_by_the_runners_principal(
    template_vault: Path,
) -> None:
    _runner(template_vault).set_baseline(BASELINE, harness_version=HARNESS)

    assert _trailers(template_vault) == _tester_block("rebaseline")
    assert _subject(template_vault) == f"knotica(loop): {TOPIC} — freeze baseline 0.5000"


def test_rebaselining_from_history_records_a_rebaseline_decision(template_vault: Path) -> None:
    _seed_metrics(template_vault, 0.7)

    _runner(template_vault).rebaseline("latest")

    assert _trailers(template_vault) == _tester_block("rebaseline")
    assert _subject(template_vault) == f"knotica(loop): {TOPIC} — rebaseline latest at 0.7000"


def test_changing_the_baseline_policy_records_the_baseline_policy_decision(
    template_vault: Path,
) -> None:
    _runner(template_vault).set_baseline_policy("best")

    assert _trailers(template_vault) == _tester_block("baseline-policy")
    assert _subject(template_vault) == f"knotica(loop): {TOPIC} — baseline policy best"


def test_self_healing_the_union_merge_attribute_records_the_merge_attribute_member(
    template_vault: Path,
) -> None:
    _drop_union_merge_rule(template_vault)

    _runner(template_vault)._ensure_union_log_merge()

    assert _trailers(template_vault) == _tester_block("merge-attribute")
    assert _subject(template_vault) == (
        f"knotica(loop): {TOPIC} — union-merge attribute for log.md"
    )


def test_marking_the_head_observed_records_loop_state_by_the_runners_principal(
    template_vault: Path,
) -> None:
    _runner(template_vault).mark_observed()

    assert _trailers(template_vault) == _tester_block("loop-state")


def test_a_runner_given_no_principal_records_no_block(template_vault: Path) -> None:
    runner = LoopRunner(template_vault, TOPIC, evaluate=_unused_evaluate)  # type: ignore[arg-type]

    runner.set_baseline_policy("best")

    assert _trailers(template_vault) == []
    assert _subject(template_vault) == f"knotica(loop): {TOPIC} — baseline policy best"


# --- an arena resolved inside a loop pass -------------------------------------------


def test_every_commit_of_an_arena_heal_that_wins_carries_the_runners_principal(
    template_vault: Path,
) -> None:
    made = _race_inside_a_pass(template_vault, best=0.9)

    assert read_loop_state(LocalFSStore(template_vault), TOPIC).last_decision is (  # type: ignore[union-attr]
        LoopDecision.pass_
    )
    assert _principals_of(template_vault, made) == {tuple(_TESTER_PRINCIPAL_LINES)}
    assert _operations_of(template_vault, made) == {"loop-state", "arena-state", "arena-promote"}


def test_every_commit_of_an_arena_heal_nobody_wins_carries_the_runners_principal(
    template_vault: Path,
) -> None:
    made = _race_inside_a_pass(template_vault, best=0.2)

    assert read_loop_state(LocalFSStore(template_vault), TOPIC).last_decision is (  # type: ignore[union-attr]
        LoopDecision.fail
    )
    assert _principals_of(template_vault, made) == {tuple(_TESTER_PRINCIPAL_LINES)}
    assert _operations_of(template_vault, made) == {"loop-state", "arena-state"}


# --- the other legs of a pass -------------------------------------------------------


def test_a_failed_observation_attempt_records_loop_state_as_the_principal_given(
    template_vault: Path,
) -> None:
    record_failed_attempt(
        LocalFSStore(template_vault),
        template_vault,
        stored=empty_loop_state(TOPIC),
        attempt=empty_loop_state(TOPIC),
        branch="main",
        head="0" * 40,
        exc=RuntimeError("eval exploded"),
        same_content=False,
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("loop-state")


def test_a_failed_gap_classification_records_its_state_as_the_runners_principal(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _raising(*_args: object) -> None:
        raise RuntimeError("classifier exploded")

    monkeypatch.setattr("knotica.core.loop_gap_redirect.classify_and_persist_gaps", _raising)

    maybe_redirect_to_gaps(
        _runner(template_vault),
        empty_loop_state(TOPIC),
        "main",
        "0" * 40,
        0.4,
        BASELINE,
        _outcome(template_vault),  # type: ignore[arg-type]
    )

    assert _trailers(template_vault) == _tester_block("loop-state")
    assert "gap classification failed" in _subject(template_vault)


def test_a_regression_redirected_to_gaps_records_its_state_as_the_runners_principal(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "knotica.core.loop_gap_redirect.classify_and_persist_gaps",
        lambda *_args: (SimpleNamespace(route="REDIRECT"), []),
    )

    maybe_redirect_to_gaps(
        _runner(template_vault),
        empty_loop_state(TOPIC),
        "main",
        "0" * 40,
        0.4,
        BASELINE,
        _outcome(template_vault),  # type: ignore[arg-type]
    )

    assert _trailers(template_vault) == _tester_block("loop-state")
    assert "regression redirected to 0 knowledge gaps" in _subject(template_vault)


def test_the_gap_records_and_the_discovery_drain_are_written_as_the_runners_principal(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed: dict[str, object] = {}
    classifier = "knotica.core.gap_classifier"
    monkeypatch.setattr(f"{classifier}.read_regression_manifest", lambda *_a: {})
    monkeypatch.setattr(f"{classifier}.regressed_ids_from_manifest", lambda *_a: [])
    monkeypatch.setattr(f"{classifier}.prior_generation_of", lambda *_a: None)
    monkeypatch.setattr(f"{classifier}.build_gap_records", lambda *_a, **_k: [])
    monkeypatch.setattr(
        f"{classifier}.classify_regression", lambda **_k: SimpleNamespace(verdicts=[])
    )
    monkeypatch.setattr(
        f"{classifier}.write_gap_records",
        lambda *_a, principal=None: handed.update(gaps=principal),
    )
    monkeypatch.setattr("knotica.core.gapfill.build_default_discovery_service", lambda: None)
    monkeypatch.setattr(
        "knotica.core.gapfill.refresh_suggestions_for_gaps",
        lambda *_a, principal=None, **_k: handed.update(drain=principal),
    )

    classify_and_persist_gaps(
        _runner(template_vault, discover_on_regression=True),
        _outcome(template_vault),  # type: ignore[arg-type]
        0.4,
        BASELINE,
    )

    assert handed == {"gaps": TEST_PRINCIPAL, "drain": TEST_PRINCIPAL}


# --- the evaluate the factory resolves, and the eval commit it makes ---------------


def test_the_harness_evaluate_hands_the_principal_to_the_eval_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr("knotica.evals.harness.run_eval", _fake_run_eval(seen))

    harness_evaluate(TOPIC, tmp_path, None, principal=TEST_PRINCIPAL)

    assert seen == {"principal": TEST_PRINCIPAL}


def test_the_factory_runner_holds_the_principal_and_its_default_evaluate_carries_it(
    template_vault: Path, isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr("knotica.evals.harness.run_eval", _fake_run_eval(seen))
    runner = build_loop_runner(template_vault, TOPIC, arena_enabled=False, principal=TEST_PRINCIPAL)

    runner.set_baseline_policy("best")
    runner._evaluate(TOPIC, template_vault, None)

    assert _trailers(template_vault) == _tester_block("baseline-policy")
    assert seen == {"principal": TEST_PRINCIPAL}


def test_the_factory_hands_the_principal_to_the_configured_eval_arena_scorer(
    template_vault: Path, isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed: dict[str, object] = {}
    monkeypatch.setattr(
        "knotica.core.loop_cadence_config.resolve_loop_cadence_config",
        lambda: SimpleNamespace(arena_scorer="eval", eval_num_threads=1),
    )

    def _spy_scorer(*_args: object, principal: object = None, **_kwargs: object) -> tuple:
        handed["principal"] = principal
        return (lambda *_a: 0.0), HEURISTIC_SCORER

    monkeypatch.setattr("knotica.core.arena_eval.build_eval_scorer", _spy_scorer)

    build_loop_runner(
        template_vault,
        TOPIC,
        principal=TEST_PRINCIPAL,
    )

    assert handed == {"principal": TEST_PRINCIPAL}
