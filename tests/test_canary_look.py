"""One look at the canary (``knotica.evals.canary.look.run_evaluation``): score, pair, decide, commit.

The order is the contract. A confirmed plan is scored outside the vault's lock, the reading is
committed whatever the outcome, and only a committed reading becomes something a person is
shown. These tests run the act over a real temporary vault with git and a scripted model that
bills nothing, and hold: each of the four outcomes commits one reading that holds the usage and
no score when unscored; the pairing is worked out again when the look is scored; the decision is
recorded with the look (unarmed with its reason while no band is in use, decided when every
reason clears); the loss figures exist only with the band and baseline in use; nothing is
printed before the commit; a commit that fails shows nothing of a score and counts no look; and
nothing of the main evaluation is touched. Every question, answer and record is invented.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import knotica.cli as cli_mod

from knotica.core.band import Band, CanaryBand, CanaryBaseline, CanaryState, Multiples
from knotica.core.canary_looks import read_readings
from knotica.core.errors import ErrorCode
from knotica.core.lock import LockBusyError, vault_lock
from knotica.core.loop_state import LoopState
from knotica.core.principal import Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.records.canary import (
    Decided,
    DecidedState,
    LookOutcome,
    LookReason,
    ScoredReading,
    Unarmed,
    UnscoredReading,
)
from knotica.core.vcs import VaultVcs
from knotica.evals.canary import look as look_module
from knotica.evals.canary.look import run_evaluation
from knotica.evals.canary.look_output import LookRecorded
from knotica.evals.canary.look_plan import Confirmed, LookPlan, decide_start, plan_look
from knotica.evals.canary.output import Refused
from knotica.evals.canary.refusals import CommitFailure, RefusalReason, refusal
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.seal import CanaryQuestion, CitationKey, canary_id, canary_state_path
from knotica.evals.config import DEFAULT_CONFIG, HarnessConfig, harness_version
from knotica.evals.golden import golden_manifest_path
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import Completion, LLMIncompleteResponseError, TokenUsage
from knotica.store import LocalFSStore
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git
from test_canary_in_force import write_canary
from test_evals_harness import _JUDGE_MARKER

pytest.importorskip("dspy")

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
AGENT = Principal("agent", "assistant", "mcp")
CONFIG = DEFAULT_CONFIG.with_overrides(num_threads=1)
INSTRUMENT = harness_version(JUDGE_PROMPT_HASH, CONFIG)
#: Invented words each standing in a question, its reference answer, a model's answer or a model's
#: reasoning: any place one turns up outside the process is a leak.
MARKERS = ("quasarfluxium", "orbitellate", "zephyrmantle")
ANSWER_WORD = "heliotropic"
REASONING_WORD = "tessellated"
GOLDEN = "a" * 64
GOLDEN_MANIFEST = golden_manifest_path(TOPIC)
LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"
METRICS = f"{TOPIC}/.knotica/metrics.jsonl"
MAIN_MANIFEST = f"{TOPIC}/.knotica/eval-runs/gen-1/manifest.json"
MAIN_FILES = (METRICS, LOOP_STATE, MAIN_MANIFEST, GOLDEN_MANIFEST)
WORKER_USAGE = TokenUsage(input_tokens=1000, output_tokens=100)
JUDGE_USAGE = TokenUsage(input_tokens=200, output_tokens=20)


def marked_question(marker: str) -> CanaryQuestion:
    asked = f"Which routine does the {marker} pattern reuse across episodes?"
    reference = f"The {marker} pattern reuses a distilled routine."
    return CanaryQuestion(
        id=canary_id(asked, reference),
        question=asked,
        reference_answer=reference,
        citation_key=CitationKey(f"smith2024-{marker[:4]}"),
        support=f"A stored line about the {marker} pattern.",
    )


QUESTIONS = tuple(marked_question(marker) for marker in MARKERS)


@dataclass
class Scripted:
    """A model that answers a worker call and grades a judge call, and counts what it billed.

    ``worker`` is how the answerer fails, if it does: ``cut`` is a reply the API billed and the
    client would not hand over; ``crash`` raises with a question in the message; ``interrupt``
    is a person's Ctrl-C reaching the request. ``free_of`` names a vault: while a call is made
    its mutation lock must be free.
    """

    worker: str = "answer"
    judge_score: float = 0.5
    free_of: Path | None = None
    billed: list[TokenUsage] = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.billed)

    def complete(self, *, system: str, **_call: Any) -> Completion:
        if self.free_of is not None:
            self._hold_no_lock(self.free_of)
        if _JUDGE_MARKER in system:
            return self._graded()
        return self._answered()

    def _answered(self) -> Completion:
        if self.worker == "cut":
            self.billed.append(WORKER_USAGE)
            raise LLMIncompleteResponseError(
                ErrorCode.LLM_API_ERROR, "cut off mid-answer", usage=WORKER_USAGE
            )
        if self.worker == "crash":
            raise RuntimeError(f"the service said: {QUESTIONS[0].question}")
        if self.worker == "interrupt":
            raise KeyboardInterrupt
        self.billed.append(WORKER_USAGE)
        payload = {"answer": f"A {ANSWER_WORD} answer.", "citations": [QUESTIONS[0].citation_key]}
        return Completion(text=json.dumps(payload), usage=WORKER_USAGE)

    def _graded(self) -> Completion:
        self.billed.append(JUDGE_USAGE)
        payload = {"reasoning": f"the {REASONING_WORD} answer", "score": self.judge_score}
        return Completion(text=json.dumps(payload), usage=JUDGE_USAGE)

    @staticmethod
    def _hold_no_lock(vault: Path) -> None:
        try:
            with vault_lock(vault, timeout=0):
                pass
        except LockBusyError:
            pytest.fail("the vault's lock was held while a model was being called")


def commit_all(vault: Path, message: str) -> str:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", message)
    return git_head_sha(vault)


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """A topic with a frozen canary of three questions, the source record each cites, and a main
    evaluation's files (a history, a loop state and a manifest) the look must leave as they are."""
    write_canary(template_vault, QUESTIONS, topic=TOPIC)
    for question in QUESTIONS:
        source = template_vault / "sources" / TOPIC / f"{question.citation_key}.md"
        source.write_text(f"# {question.citation_key}\n\nProse of a record.\n", encoding="utf-8")
    commit_all(template_vault, "freeze the canary and store its records")
    return template_vault


def put(vault: Path, path: str, text: str) -> None:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def keep_main_reading(vault: Path, *, generation: int = 1, weights: bool = True) -> str:
    """A main evaluation at the head: its line, its manifest, and the commit it was taken at."""
    commit = git_head_sha(vault)
    line = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-01T10:00:00+00:00",
        generation=generation,
        harness_version=INSTRUMENT,
        scalar=0.8,
        components=MetricsComponents(
            qa_accuracy=0.8, citation_validity=0.8, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=3,
        corpus_ref=f"git:{commit}",
        artifact_ref=MAIN_MANIFEST,
    )
    put(vault, METRICS, line.to_json_line() + "\n")
    manifest: dict[str, Any] = {"dataset_sha256": GOLDEN}
    if weights:
        manifest["weights"] = {"w_qa": 0.7, "w_cite": 0.3}
    put(vault, MAIN_MANIFEST, json.dumps(manifest))
    commit_all(vault, "a main evaluation")
    return commit


def keep_bands(vault: Path, *, main: bool, canary_baseline_ref: str) -> None:
    """The canary's band and baseline, and the main side's, each in use on the instrument in force."""
    sha = json.loads((vault / TOPIC / ".knotica/canary/MANIFEST.json").read_text())["sha256"]
    measurements = ("20261208T100000Z-aaaaaaaa",)
    canary = CanaryState(
        topic=TOPIC,
        band=CanaryBand(
            spread=0.01,
            spread_upper=0.02,
            repeats=5,
            questions=len(QUESTIONS),
            measurement_ids=measurements,
            harness_version=INSTRUMENT,
            judge_samples=CONFIG.n_judge_samples,
            canary_manifest_sha=sha,
            adopted_at=datetime(2026, 12, 8, 10, 30, tzinfo=UTC),
            multiples=Multiples(),
        ),
        baseline=CanaryBaseline(
            scalar=0.95,
            baseline_runs=5,
            harness_version=INSTRUMENT,
            judge_samples=CONFIG.n_judge_samples,
            canary_manifest_sha=sha,
            baseline_corpus_ref=canary_baseline_ref,
            measurement_ids=measurements,
        ),
    )
    put(vault, canary_state_path(TOPIC), canary.model_dump_json())
    if main:
        main_band = Band(
            spread=0.02,
            repeats=5,
            questions=20,
            measurement_ids=measurements,
            harness_version=INSTRUMENT,
            golden_manifest_sha=GOLDEN,
            adopted_at="2026-12-08T10:30:00Z",
            multiples={},
        )
        state = LoopState(
            topic=TOPIC,
            baseline_scalar=0.8,
            baseline_harness_version=INSTRUMENT,
            baseline_corpus_ref=canary_baseline_ref,
            baseline_golden_manifest_sha=GOLDEN,
            band=main_band,
        )
        put(vault, LOOP_STATE, state.model_dump_json())
        put(vault, GOLDEN_MANIFEST, json.dumps({"sha256": GOLDEN}))
    commit_all(vault, "put the bands into use")


def confirmed(vault: Path, *, ref: str | None = None, config: HarnessConfig = CONFIG) -> Confirmed:
    plan = plan_look(
        VaultVcs(vault),
        LocalFSStore(vault),
        topic=TOPIC,
        ref=ref,
        config=config,
        instrument=harness_version(JUDGE_PROMPT_HASH, config),
    )
    assert isinstance(plan, LookPlan), plan
    decision = decide_start(plan, 50.0)
    assert isinstance(decision, Confirmed), decision
    return decision


def look(
    vault: Path,
    model: Scripted,
    *,
    ref: str | None = None,
    config: HarnessConfig = CONFIG,
    principal: Principal = OWNER,
    plan: Confirmed | None = None,
) -> LookRecorded | Refused:
    with sealed_channels():  # the span the command runs an act in: libraries' own logging is closed
        return run_evaluation(
            plan or confirmed(vault, ref=ref, config=config),
            source_root=vault,
            client=model,  # type: ignore[arg-type]
            config=config,
            principal=principal,
        )


def recorded(result: LookRecorded | Refused) -> LookRecorded:
    assert isinstance(result, LookRecorded), result
    return result


def the_reading(vault: Path, result: LookRecorded):
    readings = read_readings(LocalFSStore(vault), TOPIC)
    assert [r.reading_id for r in readings] == [result.reading_id]
    return readings[0]


# --- each outcome commits one reading ---------------------------------------------------------


def test_a_scored_look_commits_one_reading_and_returns_what_that_reading_holds(vault: Path) -> None:
    commits = git_commit_count(vault)

    result = recorded(look(vault, Scripted()))

    reading = the_reading(vault, result)
    assert git_commit_count(vault) == commits + 1
    assert isinstance(reading.result, ScoredReading)
    assert (result.outcome, result.look, result.scalar) == (
        LookOutcome.SCORED,
        1,
        reading.result.scalar,
    )
    assert (result.record_path, result.cost_usd) == (reading.record_path, reading.cost_usd)


def test_a_reading_is_the_mean_quality_of_its_questions_with_three_scores_a_row(
    vault: Path,
) -> None:
    result = recorded(look(vault, Scripted()))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert [row.id for row in scored.per_question] == [q.id for q in QUESTIONS]
    assert scored.scalar == pytest.approx(sum(r.quality for r in scored.per_question) / 3)


@pytest.mark.parametrize(
    ("model", "config", "outcome"),
    [
        (Scripted(), CONFIG.with_overrides(max_total_tokens=1), LookOutcome.CEILING),
        (Scripted(worker="crash"), CONFIG, LookOutcome.FAILED),
        (Scripted(worker="interrupt"), CONFIG, LookOutcome.INTERRUPTED),
    ],
    ids=["ceiling", "failed", "interrupted"],
)
def test_a_look_that_does_not_score_commits_a_reading_with_its_outcome_and_no_score(
    vault: Path, model: Scripted, config: HarnessConfig, outcome: LookOutcome
) -> None:
    result = recorded(look(vault, model, config=config))

    reading = the_reading(vault, result)
    assert reading.result == UnscoredReading(outcome=outcome)
    assert (result.outcome, result.look) == (outcome, 1)
    assert (result.scalar, result.alarm, result.paired_generation) == (None, None, None)
    assert (result.detectable_loss_upper, result.detectable_loss_upper_questions) == (None, None)


def test_an_unscored_look_records_the_tokens_and_the_cost_the_requests_made_were_billed(
    vault: Path,
) -> None:
    model = Scripted()
    result = recorded(look(vault, model, config=CONFIG.with_overrides(max_total_tokens=1)))

    reading = the_reading(vault, result)
    assert model.calls > 0
    assert sum(t.input_tokens + t.output_tokens for t in reading.tokens) == sum(
        usage.total_tokens for usage in model.billed
    )
    assert reading.cost_usd > 0


def test_a_reply_billed_and_not_handed_over_is_counted_in_the_tokens_and_cost_recorded(
    vault: Path,
) -> None:
    model = Scripted(worker="cut")

    result = recorded(look(vault, model))

    reading = the_reading(vault, result)
    assert result.outcome is LookOutcome.FAILED
    assert model.calls > 0
    assert sum(t.output_tokens for t in reading.tokens) == model.calls * WORKER_USAGE.output_tokens
    assert sum(t.input_tokens for t in reading.tokens) == model.calls * WORKER_USAGE.input_tokens
    assert reading.cost_usd > 0


def test_a_look_is_counted_whatever_its_outcome(vault: Path) -> None:
    look(vault, Scripted(worker="crash"))
    second = recorded(look(vault, Scripted()))

    assert second.look == 2


# --- the pairing and the decision recorded with the look ----------------------------------------


def test_a_look_at_the_commit_of_a_main_reading_is_paired_with_its_generation(vault: Path) -> None:
    commit = keep_main_reading(vault, generation=4)

    result = recorded(look(vault, Scripted(), ref=commit))

    assert result.paired_generation == 4
    assert the_reading(vault, result).result.paired_generation == 4  # type: ignore[union-attr]


def test_the_pairing_is_worked_out_again_when_the_look_is_scored(vault: Path) -> None:
    commit = git_head_sha(vault)
    plan = confirmed(vault, ref=commit)
    assert plan.plan.paired is None  # type: ignore[union-attr]
    keep_main_reading(vault, generation=2)

    result = recorded(look(vault, Scripted(), plan=plan))

    assert result.paired_generation == 2


def test_with_no_band_in_use_the_decision_is_unarmed_with_its_reason_and_records_no_loss(
    vault: Path,
) -> None:
    result = recorded(look(vault, Scripted()))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert scored.alarm == Unarmed(reason=LookReason.NO_BAND, adopted_at=None)
    assert (scored.loss, result.band, result.detectable_loss_upper) == (None, None, None)


def test_with_the_canary_band_in_use_the_loss_is_recorded_and_the_reason_is_the_first_that_holds(
    vault: Path,
) -> None:
    keep_bands(vault, main=False, canary_baseline_ref=f"git:{git_head_sha(vault)}")

    result = recorded(look(vault, Scripted()))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert isinstance(scored.alarm, Unarmed)
    assert scored.alarm.reason is LookReason.UNPAIRED
    assert scored.alarm.adopted_at is not None
    assert scored.loss is not None
    assert result.detectable_loss_upper == scored.loss.detectable_loss_upper
    assert result.band is not None and result.band.stale is None


def test_a_look_no_reason_holds_for_is_decided_and_the_decision_is_recorded_with_the_look(
    vault: Path,
) -> None:
    commit = keep_main_reading(vault)
    keep_bands(vault, main=True, canary_baseline_ref=f"git:{commit}")

    result = recorded(look(vault, Scripted(judge_score=0.1), ref=commit))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert isinstance(scored.alarm, Decided)
    assert scored.alarm.state is DecidedState.FIRED
    assert scored.alarm.main.generation == 1
    assert scored.loss is not None


def test_a_paired_reading_whose_manifest_records_no_weights_leaves_the_look_unpaired_in_the_decision(
    vault: Path,
) -> None:
    commit = keep_main_reading(vault, weights=False)
    keep_bands(vault, main=True, canary_baseline_ref=f"git:{commit}")

    result = recorded(look(vault, Scripted(), ref=commit))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert isinstance(scored.alarm, Unarmed)
    assert scored.alarm.reason is LookReason.UNPAIRED


def test_a_reading_the_decision_cannot_use_is_recorded_as_no_pairing_at_all(vault: Path) -> None:
    commit = keep_main_reading(vault, weights=False)
    keep_bands(vault, main=True, canary_baseline_ref=f"git:{commit}")

    result = recorded(look(vault, Scripted(), ref=commit))

    scored = the_reading(vault, result).result
    assert isinstance(scored, ScoredReading)
    assert (scored.paired_generation, result.paired_generation) == (None, None)


# --- the order: score outside the lock, commit, and only then show ---------------------------------


def test_the_models_are_called_while_the_vaults_lock_is_free(vault: Path) -> None:
    model = Scripted(free_of=vault)

    recorded(look(vault, model))

    assert model.calls > 0


def test_a_commit_that_fails_returns_the_closed_refusal_counts_no_look_and_shows_no_score(
    vault: Path,
) -> None:
    head = git_head_sha(vault)

    result = look(vault, Scripted(), principal=AGENT)

    assert isinstance(result, Refused)
    assert (result.reason, result.commit_failure) == (
        RefusalReason.COMMIT_FAILED,
        CommitFailure.ACCESS_DENIED,
    )
    assert git_head_sha(vault) == head
    assert read_readings(LocalFSStore(vault), TOPIC) == ()
    assert recorded(look(vault, Scripted())).look == 1


def test_a_look_refused_because_the_branch_was_switched_says_the_look_was_billed_and_not_recorded(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scored_then = look_module.score_canary
    head = git_head_sha(vault)

    def score_then_switch(*args: Any, **kwargs: Any) -> Any:
        result = scored_then(*args, **kwargs)
        run_git(vault, "checkout", "-q", "-b", "elsewhere")
        return result

    monkeypatch.setattr(look_module, "score_canary", score_then_switch)

    result = look(vault, Scripted())

    assert isinstance(result, Refused)
    assert result.commit_failure is CommitFailure.BRANCH_SWITCHED
    said = refusal(result)
    assert "default branch is no longer checked out" in said
    assert "billed" in said and "not recorded" in said
    assert git_head_sha(vault) == head


def test_the_result_is_built_from_the_reading_as_the_vault_stored_it(vault: Path) -> None:
    result = recorded(look(vault, Scripted()))

    stored = json.loads((vault / result.record_path).read_text(encoding="utf-8"))
    assert (result.reading_id, result.scalar, result.look) == (
        stored["reading_id"],
        stored["scalar"],
        stored["look"],
    )
    assert stored["principal"] == {"kind": "human", "id": "owner"}


def test_a_canary_changed_since_the_plan_is_not_looked_at_and_bills_nothing(vault: Path) -> None:
    plan = confirmed(vault)
    write_canary(vault, QUESTIONS[:2], topic=TOPIC)
    model = Scripted()

    with pytest.raises(ValueError, match="canary"):
        look(vault, model, plan=plan)

    assert model.calls == 0
    assert read_readings(LocalFSStore(vault), TOPIC) == ()


def test_a_failure_in_the_decision_commits_nothing(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = git_head_sha(vault)

    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the decision failed")

    monkeypatch.setattr(look_module, "decide_at_look", broken)

    with pytest.raises(RuntimeError):
        look(vault, Scripted())

    assert git_head_sha(vault) == head


# --- what a look leaves, and what it never lets out ----------------------------------------------


def test_a_look_commits_its_reading_and_the_log_and_leaves_the_main_files_as_they_were(
    vault: Path,
) -> None:
    keep_main_reading(vault)
    before = {path: (vault / path).read_bytes() for path in (METRICS, MAIN_MANIFEST)}
    before_tree = run_git(vault, "ls-tree", "-r", "HEAD", "--", TOPIC)

    result = recorded(look(vault, Scripted()))

    after_tree = run_git(vault, "ls-tree", "-r", "HEAD", "--", TOPIC)
    added = set(after_tree.splitlines()) - set(before_tree.splitlines())
    assert [line.split("\t")[1] for line in added] == [result.record_path]
    assert before == {path: (vault / path).read_bytes() for path in before}
    assert git_status_porcelain(vault) == ""
    leftovers = run_git(vault, "status", "--porcelain", "--ignored").split("\n")
    assert [line for line in leftovers if line.strip() and ".knotica/locks" not in line] == []


def test_a_look_that_scored_holds_the_models_and_the_instrument_it_ran_on(vault: Path) -> None:
    result = recorded(look(vault, Scripted()))

    reading = the_reading(vault, result)
    assert reading.harness_version == INSTRUMENT
    assert (reading.models.judge, reading.models.worker) == (
        CONFIG.judge_snapshot,
        CONFIG.worker_snapshot,
    )
    assert reading.judge_samples == CONFIG.n_judge_samples


# --- the command: nothing is shown before the commit, and a failure either side of it ---------------

EVALUATE = ["improve", "eval", "--topic", TOPIC, "--canary", "--num-threads", "1"]
CONFIRMED = [*EVALUATE, "--confirm-usd", "50"]


@pytest.fixture
def command(
    vault: Path,
    vault_config: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
):
    """Run the command against the vault with a scripted model: its status, output and error."""

    def run(argv: list[str], model: Scripted | None = None) -> tuple[int, str, str]:
        monkeypatch.setattr(
            "knotica.cli.eval_canary_looks.AnthropicClient", lambda: model or Scripted()
        )
        status = cli_mod.main(argv)
        out, err = capfd.readouterr()
        return status, out, err

    return run


@pytest.mark.parametrize(
    ("extra", "model", "status"),
    [
        ([], Scripted(), 0),
        (["--max-total-tokens", "1"], Scripted(), 1),
        ([], Scripted(worker="crash"), 1),
        ([], Scripted(worker="interrupt"), 1),
    ],
    ids=["scored", "ceiling", "failed", "interrupted"],
)
def test_the_command_prints_nothing_until_the_reading_is_committed_whatever_the_outcome(
    command,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    extra,
    model,
    status,
) -> None:
    printed_at_commit: list[tuple[str, str]] = []
    commit = look_module.commit_reading

    def spy(*args: Any, **kwargs: Any) -> Any:
        printed_at_commit.append(capfd.readouterr())
        return commit(*args, **kwargs)

    monkeypatch.setattr(look_module, "commit_reading", spy)

    exit_status, out, _err = command([*CONFIRMED, *extra], model)

    assert (printed_at_commit, exit_status) == ([("", "")], status)
    assert out != ""


def test_nothing_of_the_set_reaches_a_channel_the_record_the_commit_or_the_log(
    command, vault: Path
) -> None:
    _, out, err = command(CONFIRMED)

    reading = next((vault / TOPIC / ".knotica/canary/readings").iterdir())
    kept = " ".join(
        (
            out,
            err,
            reading.read_text(),
            run_git(vault, "log", "-1", "--format=%B"),
            (vault / "log.md").read_text(),
        )
    ).lower()
    leaked = [word for word in (*MARKERS, ANSWER_WORD, REASONING_WORD) if word in kept]
    assert leaked == []


def test_a_failure_carrying_a_question_leaves_nothing_of_it_on_a_channel_or_in_the_vault(
    command, vault: Path
) -> None:
    _, out, err = command(CONFIRMED, Scripted(worker="crash"))

    reading = next((vault / TOPIC / ".knotica/canary/readings").iterdir())
    kept = " ".join(
        (out, err, reading.read_text(), run_git(vault, "log", "-1", "--format=%B"))
    ).lower()
    assert [word for word in MARKERS if word in kept] == []


def test_a_failure_after_the_commit_leaves_the_reading_in_history_and_a_rerun_says_so(
    command, vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commits = git_commit_count(vault)

    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the output failed")

    monkeypatch.setattr(look_module.LookRecorded, "from_record", classmethod(broken))

    status, out, _ = command(CONFIRMED)

    assert (status, out) == (1, "")
    assert git_commit_count(vault) == commits + 1
    _, preview, _ = command([*EVALUATE, "--json"])
    assert json.loads(preview)["looks"] == 1


def test_a_failure_before_the_commit_leaves_nothing_in_the_vault_and_shows_nothing(
    command, vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commits = git_commit_count(vault)

    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the decision failed")

    monkeypatch.setattr(look_module, "decide_at_look", broken)

    status, out, _ = command(CONFIRMED)

    assert (status, out) == (1, "")
    assert git_commit_count(vault) == commits
    _, preview, _ = command([*EVALUATE, "--json"])
    assert json.loads(preview)["looks"] == 0
