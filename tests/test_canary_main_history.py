"""The canary's main side reads the topic's whole history of evaluations.

The loop and the gate rank on ``eval_records``, which returns the newest hundred lines of
``metrics.jsonl``; the first test pins that, so it is plain that the canary's reader is a
different one. The rest drive the alarm over a history longer than that window: a one-run
main baseline still derives its answer quality after a hundred evaluations, a look at an older
commit is still paired, and two matching lines that differ in answer quality read as not
derivable wherever they stand. Each is held on both sides of the alarm, at a look and on read.
Every question, answer and id here is invented.
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path

from test_canary_look import (
    INSTRUMENT,
    MAIN_MANIFEST,
    METRICS,
    TOPIC,
    Scripted,
    commit_all,
    confirmed,
    keep_bands,
    look,
    put,
    recorded,
    the_reading,
    vault,  # noqa: F401 -- the fixture of that module: a topic with a frozen canary
)

from knotica.core.loop_state import eval_records, read_loop_state
from knotica.core.metrics import BASELINE_PROBE_HARNESS_VERSION
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.records.canary import Decided, DecidedState, LookReason, ScoredReading, Unarmed
from knotica.core.status_canary import canary_report
from knotica.evals.canary.look_plan import LookPlan
from knotica.store import LocalFSStore
from support.vault import git_head_sha

#: What `read_metrics_window` returns by default, and so what `eval_records` sees.
WINDOW = 100
#: A commit no look is at.
ELSEWHERE = "git:" + "9" * 40
#: A look that falls well below the canary baseline of 0.95 (the band's spread is 0.01).
FALLING = Scripted(judge_score=0.1)
WEIGHTS = {"w_qa": 0.7, "w_cite": 0.3}

#: A history as a function of the commit both baselines are taken at.
History = Callable[[str], list[MetricsRecord]]


def evaluation(
    generation: int,
    corpus_ref: str,
    *,
    scalar: float = 0.8,
    qa: float = 0.8,
    cite: float = 0.8,
    harness: str = INSTRUMENT,
    examples: int = 3,
) -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-01T10:00:00+00:00",
        generation=generation,
        harness_version=harness,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=qa, citation_validity=cite, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=examples,
        corpus_ref=corpus_ref,
        artifact_ref=MAIN_MANIFEST,
    )


def keep_history(root: Path, lines: Sequence[MetricsRecord]) -> None:
    """The topic's metrics file as the loop leaves it, with the manifest each line names."""
    manifest = {"dataset_sha256": "a" * 64, "weights": WEIGHTS}
    put(root, METRICS, "".join(line.to_json_line() + "\n" for line in lines))
    put(root, MAIN_MANIFEST, json.dumps(manifest))
    commit_all(root, "a main evaluation history")


def armed_vault(root: Path, history: History) -> str:
    """``history`` kept and both bands in use, the baselines taken at the vault's head as it
    stands (the commit the canary was frozen at). Returns that commit."""
    commit = git_head_sha(root)
    keep_history(root, history(f"git:{commit}"))
    keep_bands(root, main=True, canary_baseline_ref=f"git:{commit}")
    return commit


def baseline_line_beyond_the_window(at: str) -> list[MetricsRecord]:
    """Generation 1 is the reading the main baseline was taken from and generation 2 a newer
    one at the same commit; the other ninety-nine lines are another commit's. A hundred and
    one lines: only generation 1 is beyond the window."""
    return [
        evaluation(1, at),
        evaluation(2, at, scalar=0.79),
        *(evaluation(generation, ELSEWHERE, scalar=0.7) for generation in range(3, 102)),
    ]


def a_look_at_an_older_commit_beyond_the_window(at: str) -> list[MetricsRecord]:
    """The same, a hundred and two lines: both lines at the commit are beyond the window."""
    return [*baseline_line_beyond_the_window(at), evaluation(102, ELSEWHERE, scalar=0.7)]


def matching_lines_one_beyond_the_window(at: str) -> list[MetricsRecord]:
    """Two lines that are the reading the baseline was taken from and differ in answer quality,
    the first beyond the window: a hundred and one lines."""
    return [
        evaluation(1, at),
        *(evaluation(generation, ELSEWHERE, scalar=0.7) for generation in range(2, 101)),
        evaluation(101, at, qa=0.9, cite=0.7),
    ]


def alarm_on_read(root: Path) -> dict[str, object]:
    store = LocalFSStore(root)
    alarm = canary_report(store, TOPIC, read_loop_state(store, TOPIC))["alarm"]
    assert isinstance(alarm, dict)
    return alarm


def the_decision(root: Path, commit: str) -> ScoredReading:
    result = recorded(look(root, FALLING, ref=commit))
    scored = the_reading(root, result).result
    assert isinstance(scored, ScoredReading)
    return scored


# --- what the loop and the gate rank on does not change ----------------------------------------


def test_the_loops_evaluation_records_are_the_newest_hundred_lines_with_the_probes_dropped(
    vault: Path,  # noqa: F811
) -> None:
    lines = [evaluation(generation, ELSEWHERE) for generation in range(1, 151)]
    lines[60] = evaluation(61, ELSEWHERE, harness=BASELINE_PROBE_HARNESS_VERSION)  # a probe
    lines[99] = evaluation(100, ELSEWHERE, examples=0)  # no examples
    keep_history(vault, lines)

    records = eval_records(LocalFSStore(vault), TOPIC)

    assert [record.generation for record in records] == [
        generation for generation in range(51, 151) if generation not in (61, 100)
    ]
    assert len(records) == WINDOW - 2


# --- a one-run main baseline after a hundred evaluations ---------------------------------------


def test_a_one_run_main_baseline_still_derives_its_answer_quality_past_a_hundred_lines(
    vault: Path,  # noqa: F811
) -> None:
    commit = armed_vault(vault, baseline_line_beyond_the_window)

    scored = the_decision(vault, commit)

    assert isinstance(scored.alarm, Decided)
    assert scored.alarm.state is DecidedState.FIRED
    assert scored.paired_generation == 2


def test_an_alarm_read_past_a_hundred_lines_is_armed_where_the_baseline_derives(
    vault: Path,  # noqa: F811
) -> None:
    armed_vault(vault, baseline_line_beyond_the_window)

    assert alarm_on_read(vault)["reason"] == "no-reading"


# --- a look at an older commit ----------------------------------------------------------------


def test_a_look_at_a_commit_whose_evaluation_is_past_a_hundred_lines_is_paired(
    vault: Path,  # noqa: F811
) -> None:
    commit = armed_vault(vault, a_look_at_an_older_commit_beyond_the_window)

    preview = confirmed(vault, ref=commit).plan
    scored = the_decision(vault, commit)

    assert isinstance(preview, LookPlan)
    assert (preview.paired, scored.paired_generation) == (2, 2)
    assert isinstance(scored.alarm, Decided)


# --- two matching lines that differ in answer quality -----------------------------------------


def test_two_matching_lines_that_differ_leave_the_baseline_underivable_wherever_they_stand(
    vault: Path,  # noqa: F811
) -> None:
    commit = armed_vault(vault, matching_lines_one_beyond_the_window)

    scored = the_decision(vault, commit)

    assert scored.alarm == Unarmed(
        reason=LookReason.MAIN_NO_BASELINE_QUALITY, adopted_at=scored.alarm.adopted_at
    )
    assert scored.paired_generation == 101


def test_an_alarm_read_over_two_matching_lines_that_differ_is_unarmed_for_it(
    vault: Path,  # noqa: F811
) -> None:
    armed_vault(vault, matching_lines_one_beyond_the_window)

    assert alarm_on_read(vault)["reason"] == "main-no-baseline-quality"
