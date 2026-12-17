"""A canary measurement: K cold looks, stopped at the amount, committed as one record.

The act takes a confirmed plan and looks at the frozen canary up to the number of times asked,
each look scored from nothing: a cache of its own, a clone of its own, an accounting client of
its own. It stops when one more look, at its estimate, would pass the amount confirmed, or when
a look breaches a ceiling, fails or is interrupted, and in every case commits the one record of
what it did when at least one request was made, before returning anything to be shown. These
tests run it over a temporary vault with a scripted model: every question, answer and grade is
invented, and nothing is billed.
"""

import hashlib
import json
import re
import statistics
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from knotica.core.principal import Principal
from knotica.core.records.canary import LookModels, LookOutcome
from knotica.core.records.canary_measurement import CanaryMeasurement, StopReason
from knotica.evals.canary.look_output import CONFIRM_HEADROOM, MeasurementRecorded
from knotica.evals.canary.look_plan import Confirmed, LookEstimate, MeasurementPlan
from knotica.evals.canary.measure import run_measurement
from knotica.evals.canary.output import Refused
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import CommitFailure, RefusalReason, refusal
from knotica.evals.canary.scored import Scored, score_canary
from knotica.evals.canary.seal import CommitSha
from knotica.evals.config import DEFAULT_CONFIG, HarnessConfig
from knotica.evals.harness.accounting import UsageAccountingClient
from knotica.evals.llm import Completion
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git
from test_canary_in_force import a_question, write_canary
from test_evals_harness import (
    _JUDGE_MARKER,
    RESOLVING_CITATION,
    TOPIC,
    _judge_completion,
    _worker_completion,
)

pytest.importorskip("dspy")

KEYS = (RESOLVING_CITATION, "smith2024-s02", "smith2024-s03")
QUESTIONS = tuple(a_question(number, key) for number, key in enumerate(KEYS, start=1))
OWNER = Principal("human", "owner", "cli")
AGENT = Principal("agent", "assistant", "mcp")
SERIAL = DEFAULT_CONFIG.with_overrides(num_threads=1)
#: The answer every question gets unless a test scripts another.
ANSWER = "Agentic memory distils reusable routines from past episodes."
#: What the scripted judge grades each question (columns) in each repeat (rows), so the
#: repeats differ and the pooled numbers are not all zero.
GRADES = ((0.2, 0.6, 1.0), (0.4, 0.6, 0.8), (0.0, 0.6, 1.0))
_QUESTION_NUMBER = re.compile(r"choice (?:number )?(\d)")
_RECORD_FOLDER = f"{TOPIC}/.knotica/canary/measurements"


class ScriptedModel:
    """A model that answers each worker call and grades each judge call from a script.

    The repeat a call belongs to is read from how many worker calls came before it, which is
    exact when the look runs serially; ``calls`` counts requests by kind and repeat.
    """

    def __init__(
        self,
        *,
        answer: Callable[[int, int], str] = lambda repeat, question: ANSWER,
        fail_at_worker_call: int | None = None,
        interrupt_at_worker_call: int | None = None,
    ) -> None:
        self._answer = answer
        self._fail_at = fail_at_worker_call
        self._interrupt_at = interrupt_at_worker_call
        self.worker_calls = 0
        self.calls: Counter[tuple[str, int]] = Counter()

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Any],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        asked = " ".join(message.content for message in messages)
        question = int(_QUESTION_NUMBER.search(asked).group(1)) - 1  # type: ignore[union-attr]
        if _JUDGE_MARKER in system:
            repeat = (self.worker_calls - 1) // len(QUESTIONS)
            self.calls["judge", repeat] += 1
            return _judge_completion(score=GRADES[repeat % len(GRADES)][question])
        self.worker_calls += 1
        repeat = (self.worker_calls - 1) // len(QUESTIONS)
        self.calls["worker", repeat] += 1
        if self.worker_calls == self._interrupt_at:
            raise KeyboardInterrupt
        if self.worker_calls == self._fail_at:
            raise RuntimeError(f"the service said: {QUESTIONS[question].question}")
        return _worker_completion(answer=self._answer(repeat, question))

    def calls_in(self, repeat: int) -> int:
        return sum(count for (_, at), count in self.calls.items() if at == repeat)


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """The template vault with a frozen canary committed beside its topic."""
    write_canary(template_vault, QUESTIONS, topic=TOPIC)
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "-m", "freeze the canary")
    return template_vault


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder every temporary directory is made in, so anything left behind shows."""
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def plan_of(vault: Path, repeats: int, per_look_usd: float = 1.0) -> MeasurementPlan:
    manifest = json.loads((vault / TOPIC / ".knotica/canary/MANIFEST.json").read_text())
    return MeasurementPlan(
        topic=TOPIC,
        commit=CommitSha(git_head_sha(vault)),
        canary_manifest_sha=manifest["sha256"],
        questions=len(QUESTIONS),
        looks=0,
        models=LookModels(
            judge=DEFAULT_CONFIG.judge_snapshot, worker=DEFAULT_CONFIG.worker_snapshot
        ),
        estimate=LookEstimate(per_look_usd=per_look_usd, basis="ceiling"),
        max_usd=DEFAULT_CONFIG.max_usd,
        max_total_tokens=DEFAULT_CONFIG.max_total_tokens,
        why="head",
        repeats_asked=repeats,
    )


def measure(
    vault: Path,
    model: ScriptedModel,
    repeats: int = 3,
    *,
    amount: float = 100.0,
    per_look_usd: float = 1.0,
    config: HarnessConfig = SERIAL,
    principal: Principal = OWNER,
) -> MeasurementRecorded | Refused:
    confirmed = Confirmed(plan=plan_of(vault, repeats, per_look_usd), confirmed_usd=amount)
    return run_measurement(
        confirmed,
        source_root=vault,
        client=model,  # type: ignore[arg-type]
        config=config,
        principal=principal,
    )


def recorded(result: MeasurementRecorded | Refused) -> MeasurementRecorded:
    assert isinstance(result, MeasurementRecorded), result
    return result


def stored(vault: Path, result: MeasurementRecorded) -> dict[str, Any]:
    return json.loads((vault / result.record_path).read_text(encoding="utf-8"))


def cost_of_one_look(vault: Path) -> float:
    """What one look bills with this model, measured by scoring once and writing nothing."""
    accounting = UsageAccountingClient(ScriptedModel())  # type: ignore[arg-type]
    looked = score_canary(
        QUESTIONS,
        topic=TOPIC,
        source_root=vault,
        commit=git_head_sha(vault),
        client=accounting,
        config=SERIAL,
    )
    assert isinstance(looked, Scored) and looked.cost_usd > 0
    return looked.cost_usd


# --------------------------------------------------------------------------------------
# A measurement that keeps every repeat
# --------------------------------------------------------------------------------------


def test_a_measurement_keeps_every_repeat_and_lists_each_as_a_numbered_look(vault: Path) -> None:
    done = recorded(measure(vault, ScriptedModel(), 3))

    record = stored(vault, done)
    assert (done.repeats_asked, done.repeats, done.stopped_reason) == (3, 3, None)
    assert [(run["look"], run["outcome"]) for run in record["runs"]] == [
        (1, "scored"),
        (2, "scored"),
        (3, "scored"),
    ]
    assert record["repeats"] == 3 and record["stopped_reason"] is None


def test_the_looks_of_a_measurement_continue_the_count_of_the_looks_already_taken(
    vault: Path,
) -> None:
    first = recorded(measure(vault, ScriptedModel(), 2))
    second = recorded(measure(vault, ScriptedModel(), 3))

    assert [run["look"] for run in stored(vault, first)["runs"]] == [1, 2]
    assert [run["look"] for run in stored(vault, second)["runs"]] == [3, 4, 5]
    assert (second.first_look, second.looks) == (3, 5)


def test_a_record_holds_the_digest_of_every_answer_and_never_an_answer(vault: Path) -> None:
    done = recorded(measure(vault, ScriptedModel(), 3))

    text = (vault / done.record_path).read_text(encoding="utf-8")
    scores = [score for row in json.loads(text)["per_question"] for score in row["scores"]]
    assert len(scores) == len(QUESTIONS) * 3
    assert {score["answer_sha256"] for score in scores} == {
        hashlib.sha256(ANSWER.encode()).hexdigest()
    }
    assert all("answer" not in score for score in scores)
    assert ANSWER not in text
    for question in QUESTIONS:
        assert question.question not in text and question.reference_answer not in text


def test_the_pooled_spread_is_the_root_of_the_summed_question_variances_over_n(
    vault: Path,
) -> None:
    done = recorded(measure(vault, ScriptedModel(), 3))

    record = stored(vault, done)
    variances = [
        statistics.variance(score["quality"] for score in row["scores"])
        for row in record["per_question"]
    ]
    assert record["pooled_spread"] == pytest.approx(sum(variances) ** 0.5 / len(variances))
    assert record["mean_scalar"] == pytest.approx(
        statistics.fmean(run["scalar"] for run in record["runs"])
    )
    assert record["spread"] in (record["pooled_spread"], record["spread_of_runs"])


def test_each_question_holds_one_score_in_every_kept_repeat_in_the_sets_order(
    vault: Path,
) -> None:
    done = recorded(measure(vault, ScriptedModel(), 3))

    rows = stored(vault, done)["per_question"]
    assert [row["id"] for row in rows] == [question.id for question in QUESTIONS]
    assert [len(row["scores"]) for row in rows] == [3, 3, 3]
    assert [row["scores"][1]["qa_accuracy"] for row in rows] == list(GRADES[1])


def test_a_rate_that_needs_the_answers_is_decided_by_equal_digests(vault: Path) -> None:
    # the first question's answer changes in the second repeat only: two of its three pairs differ
    def drifting(repeat: int, question: int) -> str:
        return f"{ANSWER} (reworded)" if (repeat, question) == (1, 0) else ANSWER

    done = recorded(measure(vault, ScriptedModel(answer=drifting), 3))

    rates = [row["answer_change_rate"] for row in stored(vault, done)["per_question"]]
    assert rates == [pytest.approx(2 / 3), 0.0, 0.0]
    # the judge moved while an answer stood still: the first question's repeats 1 and 3 agree on
    # the answer and differ in grade; the third question's grades move in two of its three pairs
    regraded = [row["regrade_flip_rate"] for row in stored(vault, done)["per_question"]]
    assert regraded == [pytest.approx(1 / 3), 0.0, pytest.approx(2 / 3)]


# --------------------------------------------------------------------------------------
# Cold means cold
# --------------------------------------------------------------------------------------


def test_every_repeat_makes_the_same_requests_so_none_reuses_another_s_cache(vault: Path) -> None:
    model = ScriptedModel()

    recorded(measure(vault, model, 3))

    per_repeat = [model.calls_in(repeat) for repeat in range(3)]
    assert per_repeat[0] > len(QUESTIONS)  # the worker's and the judge's calls
    assert per_repeat == [per_repeat[0]] * 3
    assert [model.calls["worker", repeat] for repeat in range(3)] == [len(QUESTIONS)] * 3


def test_a_look_after_a_measurement_reuses_nothing_of_it(vault: Path) -> None:
    first, second = ScriptedModel(), ScriptedModel()

    recorded(measure(vault, first, 2))
    recorded(measure(vault, second, 2))

    assert first.calls_in(0) > len(QUESTIONS)
    assert first.calls_in(0) == second.calls_in(0) == first.calls_in(1)


def test_a_measurement_leaves_no_clone_and_no_cache_in_the_temporary_folder(
    vault: Path, scratch: Path
) -> None:
    recorded(measure(vault, ScriptedModel(), 2))

    assert list(scratch.iterdir()) == []


# --------------------------------------------------------------------------------------
# Money: no repeat starts that would pass the amount
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("looks_that_fit", "amount_in_looks", "stopped"),
    [
        pytest.param(3, 3.0, StopReason.CONFIRMED_AMOUNT, id="exactly-three"),
        pytest.param(3, 3.5, StopReason.CONFIRMED_AMOUNT, id="three-and-a-half"),
        pytest.param(2, 2.999, StopReason.CONFIRMED_AMOUNT, id="a-hair-under-three"),
        pytest.param(5, 5.0, None, id="exactly-all-five"),
    ],
)
def test_an_amount_that_fits_n_repeats_at_their_estimate_runs_n_and_not_one_more(
    vault: Path, looks_that_fit: int, amount_in_looks: float, stopped: StopReason | None
) -> None:
    one_look = cost_of_one_look(vault)
    model = ScriptedModel()

    done = recorded(
        measure(vault, model, 5, amount=amount_in_looks * one_look, per_look_usd=one_look)
    )

    assert (done.repeats, done.stopped_reason) == (looks_that_fit, stopped)
    assert model.worker_calls == looks_that_fit * len(QUESTIONS)
    assert [run.look for run in done.runs] == list(range(1, looks_that_fit + 1))
    assert done.cost_usd == pytest.approx(looks_that_fit * one_look)


def test_the_amount_a_preview_asks_for_keeps_every_repeat_when_each_costs_a_hair_over_its_estimate(
    vault: Path,
) -> None:
    """The estimate is what the last look cost; the next ones cost a hair more or a hair less.

    Confirmed at exactly five estimates, a run whose looks cost a hair more starts no fifth.
    Confirmed with the room a preview adds, it keeps all five.
    """
    estimate = cost_of_one_look(vault) * 0.999
    bare, with_room = 5 * estimate, 5 * estimate * CONFIRM_HEADROOM

    short = recorded(measure(vault, ScriptedModel(), 5, amount=bare, per_look_usd=estimate))
    whole = recorded(measure(vault, ScriptedModel(), 5, amount=with_room, per_look_usd=estimate))

    assert (short.repeats, short.stopped_reason) == (4, StopReason.CONFIRMED_AMOUNT)
    assert (whole.repeats, whole.stopped_reason) == (5, None)


def test_a_measurement_stopped_at_the_amount_is_recorded_and_says_why(vault: Path) -> None:
    one_look = cost_of_one_look(vault)

    done = recorded(
        measure(vault, ScriptedModel(), 5, amount=2.5 * one_look, per_look_usd=one_look)
    )

    record = stored(vault, done)
    assert (record["stopped_reason"], record["repeats"], record["repeats_asked"]) == (
        "confirmed-amount",
        2,
        5,
    )
    assert record["cost_usd"] == pytest.approx(sum(run["cost_usd"] for run in record["runs"]))


def test_an_amount_below_one_repeat_s_estimate_makes_no_request_and_commits_nothing(
    vault: Path,
) -> None:
    model = ScriptedModel()
    commits = git_commit_count(vault)

    refused = measure(vault, model, 3, amount=0.5, per_look_usd=1.0)

    assert isinstance(refused, Refused) and refused.reason is RefusalReason.BELOW_ESTIMATE
    assert refused.usd == (0.5, 1.0)
    assert model.worker_calls == 0 and git_commit_count(vault) == commits


# --------------------------------------------------------------------------------------
# A look that does not score ends the measurement, and the repeats before it are kept
# --------------------------------------------------------------------------------------


def test_a_failed_request_after_one_repeat_commits_one_record_listing_both_looks(
    vault: Path,
) -> None:
    commits = git_commit_count(vault)

    done = recorded(measure(vault, ScriptedModel(fail_at_worker_call=len(QUESTIONS) + 1), 5))

    record = stored(vault, done)
    assert git_commit_count(vault) == commits + 1
    assert [(run["look"], run["outcome"]) for run in record["runs"]] == [
        (1, "scored"),
        (2, "failed"),
    ]
    assert (record["repeats"], record["stopped_reason"]) == (1, "failed")
    assert record["runs"][1]["cost_usd"] > 0 and "scalar" not in record["runs"][1]
    assert all(len(row["scores"]) == 1 for row in record["per_question"])


def test_one_kept_repeat_has_no_summary_and_no_rate_and_is_never_a_zero(vault: Path) -> None:
    done = recorded(measure(vault, ScriptedModel(fail_at_worker_call=len(QUESTIONS) + 1), 5))

    record = stored(vault, done)
    assert record["pooled_spread"] is None and record["spread"] is None
    assert record["mean_scalar"] is None and record["flip_rate"] is None
    assert all(
        row["flip_rate"] is None and row["variance_share"] is None for row in record["per_question"]
    )


def test_a_look_that_breaches_a_ceiling_is_recorded_unscored_with_what_it_billed(
    vault: Path,
) -> None:
    ceiling = DEFAULT_CONFIG.with_overrides(num_threads=1, max_total_tokens=1)

    done = recorded(measure(vault, ScriptedModel(), 3, config=ceiling))

    record = stored(vault, done)
    assert [(run["look"], run["outcome"]) for run in record["runs"]] == [(1, "ceiling")]
    assert (record["repeats"], record["stopped_reason"]) == (0, "ceiling")
    assert record["cost_usd"] > 0 and record["tokens"]
    assert [(row["id"], row["scores"]) for row in record["per_question"]] == [
        (question.id, []) for question in QUESTIONS
    ]
    assert record["pooled_spread"] is None


def test_an_interrupted_repeat_is_recorded_as_interrupted_and_the_earlier_ones_kept(
    vault: Path,
) -> None:
    done = recorded(measure(vault, ScriptedModel(interrupt_at_worker_call=len(QUESTIONS) + 2), 4))

    record = stored(vault, done)
    assert [run["outcome"] for run in record["runs"]] == ["scored", "interrupted"]
    assert (record["repeats"], record["stopped_reason"]) == (1, "interrupted")
    assert [run.outcome for run in done.runs] == [LookOutcome.SCORED, LookOutcome.INTERRUPTED]


def test_an_interrupt_in_the_first_repeat_still_commits_a_record_of_it(vault: Path) -> None:
    done = recorded(measure(vault, ScriptedModel(interrupt_at_worker_call=1), 3))

    record = stored(vault, done)
    assert [run["outcome"] for run in record["runs"]] == ["interrupted"]
    assert record["repeats"] == 0 and record["stopped_reason"] == "interrupted"


def test_a_failure_text_that_holds_a_question_is_kept_out_of_the_record_and_the_commit(
    vault: Path,
) -> None:
    done = recorded(measure(vault, ScriptedModel(fail_at_worker_call=2), 3))

    everything = (vault / done.record_path).read_text() + run_git(vault, "log", "-1", "--format=%B")
    everything += (vault / "log.md").read_text() if (vault / "log.md").exists() else ""
    for question in QUESTIONS:
        assert question.question not in everything


# --------------------------------------------------------------------------------------
# One record, committed before anything is returned, and nothing else written
# --------------------------------------------------------------------------------------


def test_the_act_prints_nothing_and_what_it_returns_is_read_from_the_committed_record(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        sealed_channels()
    ):  # the adapter's span: the libraries log inside it, the act prints nothing
        done = recorded(measure(vault, ScriptedModel(), 3))

    assert capsys.readouterr() == ("", "")
    committed = CanaryMeasurement.from_json(run_git(vault, "show", f"HEAD:{done.record_path}"))
    assert MeasurementRecorded.from_record(committed) == done
    assert git_status_porcelain(vault) == ""


def test_a_measurement_makes_one_commit_whose_only_files_are_its_record_and_the_log(
    vault: Path,
) -> None:
    commits = git_commit_count(vault)

    done = recorded(measure(vault, ScriptedModel(), 3))

    assert git_commit_count(vault) == commits + 1
    changed = set(run_git(vault, "diff", "--name-only", "HEAD~1", "HEAD").split())
    assert changed - {"log.md", ".knotica/format.json"} == {done.record_path}
    assert done.record_path.startswith(_RECORD_FOLDER)


def test_the_commit_carries_the_operation_the_principal_and_no_text_of_the_set(
    vault: Path,
) -> None:
    recorded(measure(vault, ScriptedModel(), 2))

    message = run_git(vault, "log", "-1", "--format=%B")
    assert "Knotica-Operation: canary-noise-record" in message
    assert "Knotica-Principal-Kind: human" in message
    for question in QUESTIONS:
        assert question.question not in message and question.citation_key not in message


def test_the_record_names_the_principal_models_instrument_and_the_commit_looked_at(
    vault: Path,
) -> None:
    looked_at = git_head_sha(vault)

    done = recorded(measure(vault, ScriptedModel(), 2))

    record = stored(vault, done)
    assert record["principal"] == {"kind": "human", "id": "owner"}
    assert record["models"] == {
        "judge": DEFAULT_CONFIG.judge_snapshot,
        "worker": DEFAULT_CONFIG.worker_snapshot,
    }
    assert record["corpus_ref"] == f"git:{looked_at}"
    assert record["judge_samples"] == DEFAULT_CONFIG.n_judge_samples
    assert record["questions"] == len(QUESTIONS)


def test_the_tokens_of_the_record_add_up_what_every_repeat_billed(vault: Path) -> None:
    model = ScriptedModel()

    done = recorded(measure(vault, model, 3))

    record = stored(vault, done)
    tokens = {entry: record["tokens"][entry] for entry in record["tokens"]}
    assert sum(
        used["input_tokens"] + used["output_tokens"] for used in tokens.values()
    ) == 3 * _tokens_of_one_look(vault)


def _tokens_of_one_look(vault: Path) -> int:
    accounting = UsageAccountingClient(ScriptedModel())  # type: ignore[arg-type]
    score_canary(
        QUESTIONS,
        topic=TOPIC,
        source_root=vault,
        commit=git_head_sha(vault),
        client=accounting,
        config=SERIAL,
    )
    return accounting.total_tokens


def test_nothing_of_the_main_evaluation_or_the_noise_record_is_touched(vault: Path) -> None:
    before = {
        path: (vault / path).read_bytes()
        for path in run_git(vault, "ls-files", f"{TOPIC}/.knotica").split()
        if (vault / path).is_file()
    }

    recorded(measure(vault, ScriptedModel(), 3))

    for path, content in before.items():
        assert (vault / path).read_bytes() == content, path
    assert not (vault / TOPIC / ".knotica" / "noise").exists() or not any(
        (vault / TOPIC / ".knotica" / "noise").glob("*.json")
    )


def test_a_principal_that_is_not_a_person_gets_a_refusal_and_no_record(vault: Path) -> None:
    commits = git_commit_count(vault)

    refused = measure(vault, ScriptedModel(), 2, principal=AGENT)

    assert isinstance(refused, Refused) and refused.reason is RefusalReason.COMMIT_FAILED
    assert refused.commit_failure is CommitFailure.ACCESS_DENIED
    assert git_commit_count(vault) == commits
    assert not (vault / TOPIC / ".knotica/canary/measurements").exists()


def test_a_measurement_refused_because_the_branch_was_switched_says_it_was_billed_and_not_recorded(
    vault: Path,
) -> None:
    class SwitchingModel(ScriptedModel):
        def complete(self, **call: Any) -> Completion:
            if self.worker_calls == 0:
                run_git(vault, "checkout", "-q", "-b", "elsewhere")
            return super().complete(**call)

    head = git_head_sha(vault)

    refused = measure(vault, SwitchingModel(), 2)

    assert isinstance(refused, Refused)
    assert refused.commit_failure is CommitFailure.BRANCH_SWITCHED
    said = refusal(refused)
    assert "default branch is no longer checked out" in said
    assert "billed" in said and "not recorded" in said
    assert git_head_sha(vault) == head


def test_a_second_measurement_never_rewrites_the_first(vault: Path) -> None:
    first = recorded(measure(vault, ScriptedModel(), 2))
    before = (vault / first.record_path).read_bytes()

    second = recorded(measure(vault, ScriptedModel(), 2))

    assert second.record_path != first.record_path
    assert (vault / first.record_path).read_bytes() == before


def test_the_act_returns_numbers_of_the_record_and_holds_no_text_of_the_set(vault: Path) -> None:
    done = recorded(measure(vault, ScriptedModel(), 2))

    shown = repr(done)
    for question in QUESTIONS:
        assert question.question not in shown and question.reference_answer not in shown
    assert ANSWER not in shown
