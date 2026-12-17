"""Running a repeat measurement: K cold evaluations, one record, and the ways a run stops.

A repeat run bills, so what it does with a confirmed plan is pinned here without a
network: a scripted client stands in for both models and counts every request per model.
Each test builds a throwaway vault with a frozen golden set, plans a run against it,
runs it and looks at what the vault holds afterwards.

The harness's default clone and cache directories are aimed at a directory the test owns,
so a clone left behind or a disk cache served would show.
"""

import dataclasses
import hashlib
import json
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core.errors import ErrorCode, KnoticaError, err
from knotica.core.noise_stats import RepeatScores, flip_rate, summarize
from knotica.core.operation_classes import read_trailer_block
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement, QARecord
from knotica.evals.cache import ResponseCache
from knotica.evals.config import DEFAULT_CONFIG, JUDGE_SNAPSHOT, WORKER_SNAPSHOT, HarnessConfig
from knotica.evals.harness import repeat as repeat_module
from knotica.evals.harness.repeat import (
    Completed,
    Confirmed,
    RepeatPlan,
    Stopped,
    decide_start,
    plan_repeats,
    run_repeats,
)
from knotica.evals.harness.run import discard_run_clone
from knotica.evals.llm import Completion, Message, TokenUsage
from support.bound import run_eval
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

# ``dspy`` lives in the eval-only dependency group; skip the module, not the collection.
pytest.importorskip("dspy")

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
AGENT = Principal("agent", "noise-meter", "cli")
RESOLVING_CITATION = "wang2024awm"
QUESTIONS = 3
REPEATS = 3
ENTROPY = b"\x01\x02\x03\x04"
NORMAL_USAGE = TokenUsage(input_tokens=120, output_tokens=60)
SWOLLEN_USAGE = TokenUsage(input_tokens=1200, output_tokens=600)
NOISE_FOLDER = f"{TOPIC}/.knotica/noise"


class ScriptedClient:
    """Answers every request from ``completion_for(index)``, counting requests per model."""

    def __init__(self, completion_for: Callable[[int], Completion]) -> None:
        self.snapshots: list[str] = []
        self._completion_for = completion_for
        self._lock = threading.Lock()

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        with self._lock:
            index = len(self.snapshots)
            self.snapshots.append(snapshot)
        return self._completion_for(index)

    def requests_per_model(self) -> Counter[str]:
        return Counter(self.snapshots)


def _completion(
    answer: str = "A scripted answer.", score: float = 0.8, usage: TokenUsage = NORMAL_USAGE
) -> Completion:
    payload = {
        "answer": answer,
        "citations": [RESOLVING_CITATION],
        "reasoning": "the candidate matches the reference",
        "score": score,
    }
    return Completion(text=json.dumps(payload), usage=usage)


def _steady_client() -> ScriptedClient:
    return ScriptedClient(lambda index: _completion())


def _seed_golden_set(vault: Path) -> None:
    records = [
        QARecord(
            id=f"golden-{index:04d}",
            topic=TOPIC,
            created="2026-07-16",
            query=f"What is question {index}?",
            pages_used=("agent-workflow-memory",),
            answer="Reusable task strategies persisted and reused across episodes.",
            citations=(RESOLVING_CITATION,),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        )
        for index in range(QUESTIONS)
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
        "size": QUESTIONS,
    }
    (datasets / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "eval: seed frozen golden set")


@pytest.fixture
def vault(template_vault: Path) -> Path:
    _seed_golden_set(template_vault)
    return template_vault


@pytest.fixture(autouse=True)
def scratch_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Aim the harness's clones and disk cache at a directory this test owns."""
    scratch = tmp_path / "os-temp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return scratch


def _plan(
    vault: Path, config: HarnessConfig = DEFAULT_CONFIG, repeats: int = REPEATS
) -> RepeatPlan:
    planned = plan_repeats(TOPIC, source_root=vault, repeats=repeats, config=config)
    assert isinstance(planned, RepeatPlan), planned
    return planned


def _confirmed(vault: Path, config: HarnessConfig = DEFAULT_CONFIG, repeats: int = REPEATS):
    plan = _plan(vault, config, repeats)
    confirmed = decide_start(plan, plan.estimated_usd)
    assert isinstance(confirmed, Confirmed), confirmed
    return confirmed


def _confirmed_with_per_repeat_estimate(
    vault: Path,
    per_repeat_usd: float,
    config: HarnessConfig = DEFAULT_CONFIG,
    repeats: int = REPEATS,
) -> Confirmed:
    """A run the owner confirmed at an estimate that the real repeats will overrun."""
    plan = dataclasses.replace(
        _plan(vault, config, repeats), estimated_usd=repeats * per_repeat_usd
    )
    confirmed = decide_start(plan, plan.estimated_usd)
    assert isinstance(confirmed, Confirmed), confirmed
    return confirmed


def _run(
    confirmed: Confirmed,
    vault: Path,
    client: ScriptedClient,
    config: HarnessConfig = DEFAULT_CONFIG,
    principal: Principal = OWNER,
) -> Completed | Stopped:
    return run_repeats(
        confirmed,
        source_root=vault,
        config=config,
        principal=principal,
        llm_client=client,
        random_bytes=lambda count: ENTROPY[:count],
    )


def _one_evaluation(vault: Path) -> tuple[Counter[str], float]:
    """The requests per model and the cost of one cold evaluation, measured on its own."""
    client = _steady_client()
    result = run_eval(TOPIC, source_root=vault, llm_client=client, cache=ResponseCache())
    manifest = json.loads((result.clone_root / str(result.record.artifact_ref)).read_text())
    discard_run_clone(result)
    return client.requests_per_model(), float(manifest["cost_usd"])


def _records(vault: Path) -> list[Path]:
    return sorted((vault / NOISE_FOLDER).glob("*.json")) if (vault / NOISE_FOLDER).is_dir() else []


def _files_of_head(vault: Path) -> set[str]:
    return set(run_git(vault, "show", "--name-only", "--format=", "HEAD").split())


def _recorded(vault: Path) -> NoiseMeasurement:
    (path,) = _records(vault)
    return NoiseMeasurement.from_json(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# What a run asks of the models
# ---------------------------------------------------------------------------


def test_each_repeat_makes_one_evaluations_requests_even_when_a_warm_disk_cache_exists(
    vault: Path,
) -> None:
    cold = _steady_client()
    run_eval(TOPIC, source_root=vault, llm_client=cold)  # fills the default disk cache
    warm = _steady_client()
    run_eval(TOPIC, source_root=vault, llm_client=warm)
    assert sum(warm.requests_per_model().values()) < sum(cold.requests_per_model().values())

    client = _steady_client()
    _run(_confirmed(vault), vault, client)

    per_model = client.requests_per_model()
    assert set(per_model) == {JUDGE_SNAPSHOT, WORKER_SNAPSHOT}
    assert per_model == Counter(
        {model: REPEATS * count for model, count in cold.requests_per_model().items()}
    )


# ---------------------------------------------------------------------------
# A run that completes
# ---------------------------------------------------------------------------


def test_a_completed_run_commits_one_record_and_changes_nothing_else_in_the_vault(
    vault: Path,
) -> None:
    commits_before = git_commit_count(vault)

    outcome = _run(_confirmed(vault), vault, _steady_client(), principal=AGENT)

    assert isinstance(outcome, Completed)
    assert git_commit_count(vault) == commits_before + 1
    assert _files_of_head(vault) == {outcome.recorded.record_path, "log.md", ".knotica/format.json"}
    assert outcome.recorded.record_path.startswith(f"{NOISE_FOLDER}/")
    assert git_status_porcelain(vault) == ""
    assert not (vault / TOPIC / ".knotica" / "eval-runs").exists()
    assert not (vault / TOPIC / ".knotica" / "metrics.jsonl").exists()
    assert not (vault / TOPIC / ".knotica" / "loop-state.json").exists()


def test_the_commit_names_the_noise_record_operation_and_the_runs_principal(vault: Path) -> None:
    _run(_confirmed(vault), vault, _steady_client(), principal=AGENT)

    recorded = read_trailer_block(run_git(vault, "log", "-1", "--format=%B"))

    assert recorded is not None
    assert (recorded.principal, recorded.operation.trailer) == (AGENT, "noise-record")


def test_the_record_keeps_every_repeats_answers_and_its_statistics_follow_from_its_scores(
    vault: Path,
) -> None:
    requests_per_repeat = sum(_one_evaluation(vault)[0].values())

    def drifting(index: int) -> Completion:
        repeat = index // requests_per_repeat
        return _completion(answer=f"answer {repeat}", score=0.5 + 0.1 * repeat)

    confirmed = _confirmed(vault)

    outcome = _run(confirmed, vault, ScriptedClient(drifting))

    record = _recorded(vault)
    assert isinstance(outcome, Completed)
    assert record.measurement_id == outcome.recorded.measurement_id
    assert (record.repeats, record.repeats_asked, record.stopped_reason) == (REPEATS, REPEATS, None)
    assert record.corpus_ref == confirmed.plan.corpus_ref
    assert [score.answer for score in record.per_question[0].scores] == [
        "answer 0",
        "answer 1",
        "answer 2",
    ]
    assert len({run.scalar for run in record.runs}) == REPEATS
    summary = summarize(
        RepeatScores(
            scalars=tuple(run.scalar for run in record.runs),
            qualities=tuple(
                tuple(score.quality for score in question.scores)
                for question in record.per_question
            ),
        )
    )
    assert (record.mean_scalar, record.pooled_spread, record.spread_of_runs, record.spread) == (
        summary.mean_scalar,
        summary.pooled_spread,
        summary.spread_of_runs,
        summary.spread,
    )
    assert record.per_question[0].flip_rate == flip_rate(
        [score.quality for score in record.per_question[0].scores]
    )
    assert record.cost_usd == pytest.approx(sum(run.cost_usd for run in record.runs))


def test_a_completed_run_leaves_no_clone_behind(vault: Path, scratch_tempdir: Path) -> None:
    _run(_confirmed(vault), vault, _steady_client())

    assert [path.name for path in scratch_tempdir.iterdir()] == []


# ---------------------------------------------------------------------------
# A run that stops early
# ---------------------------------------------------------------------------


def test_a_run_stopped_by_the_confirmed_amount_records_the_two_repeats_it_kept(
    vault: Path, scratch_tempdir: Path
) -> None:
    _, repeat_usd = _one_evaluation(vault)
    confirmed = _confirmed_with_per_repeat_estimate(vault, 0.4 * repeat_usd, repeats=4)

    outcome = _run(confirmed, vault, _steady_client())

    assert isinstance(outcome, Stopped)
    assert outcome.repeats_kept == 2
    assert outcome.recorded is not None
    record = _recorded(vault)
    assert (record.repeats, record.repeats_asked) == (2, 4)
    assert record.stopped_reason == outcome.reason
    assert "confirmed amount" in outcome.reason
    assert outcome.dropped is False
    assert outcome.spent_usd == pytest.approx(2 * repeat_usd)
    assert [path.name for path in scratch_tempdir.iterdir()] == []


def test_a_run_stopped_after_one_repeat_records_nothing(vault: Path) -> None:
    _, repeat_usd = _one_evaluation(vault)
    confirmed = _confirmed_with_per_repeat_estimate(vault, 0.4 * repeat_usd)
    head_before = git_head_sha(vault)

    outcome = _run(confirmed, vault, _steady_client())

    assert isinstance(outcome, Stopped)
    assert (outcome.repeats_kept, outcome.recorded) == (1, None)
    assert git_head_sha(vault) == head_before
    assert _records(vault) == []


def test_a_repeat_that_breaches_a_ceiling_is_dropped_and_the_earlier_ones_are_recorded(
    vault: Path,
) -> None:
    requests_per_repeat = sum(_one_evaluation(vault)[0].values())
    normal_tokens = requests_per_repeat * (NORMAL_USAGE.input_tokens + NORMAL_USAGE.output_tokens)
    config = DEFAULT_CONFIG.with_overrides(max_total_tokens=normal_tokens + 1)

    def swelling_on_the_third_repeat(index: int) -> Completion:
        swollen = index >= 2 * requests_per_repeat
        return _completion(usage=SWOLLEN_USAGE if swollen else NORMAL_USAGE)

    outcome = _run(
        _confirmed(vault, config), vault, ScriptedClient(swelling_on_the_third_repeat), config
    )

    assert isinstance(outcome, Stopped)
    assert outcome.repeats_kept == 2
    assert "ceiling" in outcome.reason
    assert outcome.dropped is True
    record = _recorded(vault)
    assert (record.repeats, record.stopped_reason) == (2, outcome.reason)


def test_a_first_repeat_that_breaches_a_ceiling_ends_the_run_with_nothing_recorded(
    vault: Path,
) -> None:
    config = DEFAULT_CONFIG.with_overrides(max_total_tokens=1)
    head_before = git_head_sha(vault)

    outcome = _run(_confirmed(vault, config), vault, _steady_client(), config)

    assert isinstance(outcome, Stopped)
    assert (outcome.repeats_kept, outcome.recorded, outcome.spent_usd) == (0, None, 0.0)
    assert git_head_sha(vault) == head_before


def test_a_failed_request_ends_the_run_and_the_repeats_before_it_are_kept(vault: Path) -> None:
    requests_per_repeat = sum(_one_evaluation(vault)[0].values())

    def failing_from_the_third_repeat(index: int) -> Completion:
        if index >= 2 * requests_per_repeat:
            return Completion(text="not json at all", usage=NORMAL_USAGE)
        return _completion()

    outcome = _run(_confirmed(vault), vault, ScriptedClient(failing_from_the_third_repeat))

    assert isinstance(outcome, Stopped)
    assert outcome.repeats_kept == 2
    assert "failed" in outcome.reason
    assert outcome.dropped is True
    assert _recorded(vault).stopped_reason == outcome.reason


def test_a_run_stopped_by_a_failed_repeat_leaves_no_clone_behind(
    vault: Path, scratch_tempdir: Path
) -> None:
    requests_per_repeat = sum(_one_evaluation(vault)[0].values())

    def failing_from_the_third_repeat(index: int) -> Completion:
        if index >= 2 * requests_per_repeat:
            return Completion(text="not json at all", usage=NORMAL_USAGE)
        return _completion()

    outcome = _run(_confirmed(vault), vault, ScriptedClient(failing_from_the_third_repeat))

    assert isinstance(outcome, Stopped)
    assert list(scratch_tempdir.iterdir()) == []


def test_a_run_stopped_by_a_breached_ceiling_leaves_no_clone_behind(
    vault: Path, scratch_tempdir: Path
) -> None:
    config = DEFAULT_CONFIG.with_overrides(max_total_tokens=1)

    outcome = _run(_confirmed(vault, config), vault, _steady_client(), config)

    assert isinstance(outcome, Stopped)
    assert list(scratch_tempdir.iterdir()) == []


def test_a_record_the_operation_refuses_is_raised_after_the_repeats_were_paid_for(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refusal = err(ErrorCode.INVALID_ARGUMENT, "record_noise failed because it is scripted to")
    monkeypatch.setattr(repeat_module, "record_noise", lambda *args, **kwargs: refusal)
    client = _steady_client()

    with pytest.raises(KnoticaError) as refused:
        _run(_confirmed(vault), vault, client)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert client.snapshots
