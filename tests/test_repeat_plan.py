"""The plan of a repeat run: what it would cost, what refuses it, when the next repeat may start.

A repeat run bills, so it is planned before a single request: the commit it will evaluate,
the two models, the per-repeat ceilings and an estimate of its cost, read off the topic's
last evaluation when it used the same two models and off the ceilings otherwise. The plan
makes no model call; these tests build a throwaway vault, write the history a plan reads
and look at what the plan says.
"""

import hashlib
import json
from pathlib import Path

import pytest

from knotica.core.records import MetricsComponents, MetricsRecord, QARecord
from knotica.evals.config import DEFAULT_CONFIG, JUDGE_SNAPSHOT, WORKER_SNAPSHOT, HarnessConfig
from knotica.evals.golden import GoldenSetMissingError
from knotica.evals.harness.repeat import (
    Confirmed,
    Previewed,
    Refused,
    RepeatPlan,
    decide_start,
    plan_repeats,
)
from support.vault import git_head_sha, run_git

# ``dspy`` lives in the eval-only dependency group; the golden loader imports it.
pytest.importorskip("dspy")

TOPIC = "agentic-systems"
REPEATS = 5
UNPRICED_SNAPSHOT = "claude-model-nobody-priced"
MANIFEST_REF = f"{TOPIC}/.knotica/eval-runs/gen-1/manifest.json"
# At the price table's rates: the judge 0.4 * 2 + 0.02 * 10 = 1.0 USD, the answerer
# 0.6 * 1 + 0.1 * 5 = 1.1 USD, so one evaluation priced from these tokens is 2.1 USD.
RECORDED_TOKENS = {
    JUDGE_SNAPSHOT: {"input_tokens": 400_000, "output_tokens": 20_000},
    WORKER_SNAPSHOT: {"input_tokens": 600_000, "output_tokens": 100_000},
}
RECORDED_EVALUATION_USD = 2.1


def _seed_golden_set(vault: Path, size: int = 3) -> None:
    records = [
        QARecord(
            id=f"golden-{index:04d}",
            topic=TOPIC,
            created="2026-07-16",
            query=f"What is question {index}?",
            pages_used=("agent-workflow-memory",),
            answer="An answer.",
            citations=("wang2024awm",),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        )
        for index in range(size)
    ]
    datasets = vault / TOPIC / ".knotica" / "datasets"
    datasets.mkdir(parents=True, exist_ok=True)
    body = "".join(record.to_json_line() + "\n" for record in records)
    (datasets / "golden.jsonl").write_text(body, encoding="utf-8")
    manifest = {
        "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "version": "2026-07-16",
        "source": "synthetic",
        "split": "held_out",
        "size": size,
    }
    (datasets / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "eval: seed frozen golden set")


def _metrics_line(generation: int, artifact_ref: str | None) -> str:
    return MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-01T10:00:00+00:00",
        generation=generation,
        harness_version="h",
        scalar=0.8,
        components=MetricsComponents(
            qa_accuracy=0.8, citation_validity=0.8, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=3,
        corpus_ref="git:" + "0" * 40,
        artifact_ref=artifact_ref,
    ).to_json_line()


def _write_history(vault: Path, *lines: str) -> None:
    metrics = vault / TOPIC / ".knotica" / "metrics.jsonl"
    metrics.parent.mkdir(parents=True, exist_ok=True)
    metrics.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def _write_manifest(
    vault: Path,
    *,
    judge: str = JUDGE_SNAPSHOT,
    worker: str = WORKER_SNAPSHOT,
    tokens: dict[str, dict[str, int]] | None = None,
) -> None:
    manifest = {
        "judge": {"snapshot": judge},
        "worker": {"snapshot": worker},
        "token_usage": {"by_snapshot": RECORDED_TOKENS if tokens is None else tokens},
    }
    path = vault / MANIFEST_REF
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _record_last_evaluation(vault: Path, **manifest: object) -> None:
    _write_manifest(vault, **manifest)  # type: ignore[arg-type]
    _write_history(vault, _metrics_line(1, MANIFEST_REF))


def _plan(vault: Path, config: HarnessConfig = DEFAULT_CONFIG, **kwargs: object) -> RepeatPlan:
    planned = plan_repeats(TOPIC, source_root=vault, repeats=REPEATS, config=config, **kwargs)  # type: ignore[arg-type]
    assert isinstance(planned, RepeatPlan), planned
    return planned


@pytest.fixture
def vault(template_vault: Path) -> Path:
    _seed_golden_set(template_vault)
    return template_vault


# ---------------------------------------------------------------------------
# What the plan names
# ---------------------------------------------------------------------------


def test_the_plan_names_the_commit_the_models_the_ceilings_and_the_questions(vault: Path) -> None:
    config = DEFAULT_CONFIG.with_overrides(max_usd=0.25, max_total_tokens=123_456)

    plan = _plan(vault, config)

    assert plan.commit == git_head_sha(vault)
    assert plan.corpus_ref == f"git:{git_head_sha(vault)}"
    assert (plan.judge_snapshot, plan.worker_snapshot) == (JUDGE_SNAPSHOT, WORKER_SNAPSHOT)
    assert (plan.max_usd, plan.max_total_tokens) == (0.25, 123_456)
    assert (plan.topic, plan.repeats, plan.questions) == (TOPIC, REPEATS, 3)


def test_an_explicit_ref_is_resolved_to_its_commit_rather_than_the_head(vault: Path) -> None:
    first = run_git(vault, "rev-list", "--max-parents=0", "HEAD").strip()

    plan = _plan(vault, ref=first)

    assert plan.commit == first != git_head_sha(vault)


def test_a_topic_with_no_golden_set_cannot_be_planned(template_vault: Path) -> None:
    with pytest.raises(GoldenSetMissingError):
        plan_repeats(TOPIC, source_root=template_vault, repeats=REPEATS, config=DEFAULT_CONFIG)


def test_a_run_of_fewer_than_two_repeats_is_not_a_plan(vault: Path) -> None:
    with pytest.raises(ValueError, match="at least 2"):
        plan_repeats(TOPIC, source_root=vault, repeats=1, config=DEFAULT_CONFIG)


# ---------------------------------------------------------------------------
# The estimate
# ---------------------------------------------------------------------------


def test_the_estimate_reprices_the_last_evaluations_tokens_and_multiplies_by_the_repeats(
    vault: Path,
) -> None:
    _record_last_evaluation(vault)

    plan = _plan(vault)

    assert plan.estimate_basis == "last-evaluation"
    assert plan.estimated_usd == pytest.approx(REPEATS * RECORDED_EVALUATION_USD)
    assert plan.per_repeat_usd == pytest.approx(RECORDED_EVALUATION_USD)


def test_with_no_evaluation_recorded_the_estimate_is_the_usd_ceiling_times_the_repeats(
    vault: Path,
) -> None:
    config = DEFAULT_CONFIG.with_overrides(max_usd=0.25)

    plan = _plan(vault, config)

    assert plan.estimate_basis == "ceiling"
    assert plan.estimated_usd == pytest.approx(REPEATS * 0.25)


def test_another_judge_than_the_last_evaluations_falls_back_to_the_ceiling(vault: Path) -> None:
    _record_last_evaluation(vault)
    config = DEFAULT_CONFIG.with_overrides(judge_snapshot=WORKER_SNAPSHOT, max_usd=0.5)

    plan = _plan(vault, config)

    assert plan.estimate_basis == "ceiling"
    assert plan.estimated_usd == pytest.approx(REPEATS * 0.5)


def test_another_answerer_than_the_last_evaluations_falls_back_to_the_ceiling(
    vault: Path,
) -> None:
    _record_last_evaluation(vault, worker=JUDGE_SNAPSHOT, tokens={})
    config = DEFAULT_CONFIG.with_overrides(max_usd=0.5)

    assert _plan(vault, config).estimate_basis == "ceiling"


def test_a_record_with_no_manifest_is_passed_over_for_the_evaluation_before_it(
    vault: Path,
) -> None:
    _write_manifest(vault)
    _write_history(
        vault,
        _metrics_line(1, MANIFEST_REF),
        _metrics_line(2, "baseline-probe:naive-cold-start"),
        _metrics_line(3, None),
    )

    plan = _plan(vault)

    assert plan.estimate_basis == "last-evaluation"
    assert plan.per_repeat_usd == pytest.approx(RECORDED_EVALUATION_USD)


def test_a_manifest_that_cannot_be_read_falls_back_to_the_ceiling(vault: Path) -> None:
    _write_history(vault, _metrics_line(1, MANIFEST_REF))
    (vault / MANIFEST_REF).parent.mkdir(parents=True, exist_ok=True)
    (vault / MANIFEST_REF).write_text("{not json", encoding="utf-8")

    assert _plan(vault).estimate_basis == "ceiling"


def test_a_missing_manifest_falls_back_to_the_ceiling(vault: Path) -> None:
    _write_history(vault, _metrics_line(1, MANIFEST_REF))

    assert _plan(vault).estimate_basis == "ceiling"


def test_an_evaluation_that_billed_nothing_does_not_make_a_repeat_free(vault: Path) -> None:
    _record_last_evaluation(vault, tokens={})
    config = DEFAULT_CONFIG.with_overrides(max_usd=0.4)

    plan = _plan(vault, config)

    assert plan.estimate_basis == "ceiling"
    assert plan.estimated_usd == pytest.approx(REPEATS * 0.4)


# ---------------------------------------------------------------------------
# Refusals before any request
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["judge_snapshot", "worker_snapshot"])
def test_a_model_the_price_table_does_not_price_is_refused_and_named(
    vault: Path, which: str
) -> None:
    config = DEFAULT_CONFIG.with_overrides(**{which: UNPRICED_SNAPSHOT})  # type: ignore[arg-type]

    refused = plan_repeats(TOPIC, source_root=vault, repeats=REPEATS, config=config)

    assert isinstance(refused, Refused)
    assert refused.reason == "unpriced-model"
    assert UNPRICED_SNAPSHOT in refused.message


def test_both_models_are_named_when_neither_is_priced(vault: Path) -> None:
    config = DEFAULT_CONFIG.with_overrides(
        judge_snapshot=UNPRICED_SNAPSHOT, worker_snapshot="claude-another-unpriced"
    )

    refused = plan_repeats(TOPIC, source_root=vault, repeats=REPEATS, config=config)

    assert isinstance(refused, Refused)
    assert UNPRICED_SNAPSHOT in refused.message and "claude-another-unpriced" in refused.message


def test_a_confirmed_amount_below_the_estimate_is_refused_naming_both(vault: Path) -> None:
    plan = _plan(vault, DEFAULT_CONFIG.with_overrides(max_usd=0.5))  # estimate: 2.50 USD

    decision = decide_start(plan, 0.75)

    assert isinstance(decision, Refused)
    assert decision.reason == "below-estimate"
    assert "$0.75" in decision.message and "$2.50" in decision.message


def test_a_confirmed_amount_equal_to_the_estimate_is_accepted(vault: Path) -> None:
    plan = _plan(vault, DEFAULT_CONFIG.with_overrides(max_usd=0.5))

    decision = decide_start(plan, plan.estimated_usd)

    assert decision == Confirmed(plan, plan.estimated_usd)


def test_a_confirmed_amount_above_the_estimate_is_accepted(vault: Path) -> None:
    plan = _plan(vault, DEFAULT_CONFIG.with_overrides(max_usd=0.5))

    assert decide_start(plan, 10.0) == Confirmed(plan, 10.0)


def test_no_confirmed_amount_is_a_preview_of_the_plan(vault: Path) -> None:
    plan = _plan(vault)

    assert decide_start(plan, None) == Previewed(plan)


# ---------------------------------------------------------------------------
# The rule for starting the next repeat
# ---------------------------------------------------------------------------


def test_a_repeat_starts_while_spent_plus_its_estimate_stays_within_the_confirmed_amount(
    vault: Path,
) -> None:
    plan = _plan(vault, DEFAULT_CONFIG.with_overrides(max_usd=0.5))  # 0.5 USD per repeat
    confirmed = Confirmed(plan, 2.5)

    assert confirmed.allows_another_repeat(0.0)
    assert confirmed.allows_another_repeat(1.75)
    assert confirmed.allows_another_repeat(2.0)  # 2.0 + 0.5 equals the amount: it may start


def test_no_repeat_starts_when_spent_plus_its_estimate_passes_the_confirmed_amount(
    vault: Path,
) -> None:
    plan = _plan(vault, DEFAULT_CONFIG.with_overrides(max_usd=0.5))
    confirmed = Confirmed(plan, 2.5)

    assert not confirmed.allows_another_repeat(2.0001)
    assert not confirmed.allows_another_repeat(3.0)
