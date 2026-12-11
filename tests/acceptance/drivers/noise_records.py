"""Read a measurement record from the vault, and recompute what it reports from its scores.

The record is read the way any git user reads it: the file at the vault-relative path
the repeat run's output names, on the default branch. It is one JSON object. The
recomputation applies the specification's own rules to the scores the record keeps,
so a record can be checked against itself without trusting how it was produced.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from support.vault import run_git

#: The weight answer quality carries in the scalar.
QUALITY_WEIGHT = 0.85

#: A score that moves by no more than this between two repeats has not moved.
UNMOVED = 1e-6

#: The 95th percentile of the chi-square distribution, by degrees of freedom.
CHI_SQUARE_95 = {
    1: 3.8415,
    2: 5.9915,
    3: 7.8147,
    4: 9.4877,
    5: 11.0705,
    6: 12.5916,
    7: 14.0671,
    8: 15.5073,
    9: 16.9190,
    10: 18.3070,
    11: 19.6751,
    12: 21.0261,
    13: 22.3620,
    14: 23.6848,
    15: 24.9958,
    16: 26.2962,
    17: 27.5871,
    18: 28.8693,
    19: 30.1435,
    20: 31.4104,
}


def read_record(vault: Path, record_path: str) -> dict[str, Any]:
    """The measurement record at ``record_path`` on the vault's default branch."""
    return dict(json.loads(run_git(vault, "show", f"HEAD:{record_path}")))


def record_blob(vault: Path, record_path: str) -> str:
    """The git object id of the record as committed, to tell whether it was ever rewritten."""
    return run_git(vault, "rev-parse", f"HEAD:{record_path}").strip()


# ---------------------------------------------------------------------------
# The recomputation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Spread:
    """The spread fields a measurement (or several pooled) reports."""

    mean_scalar: float
    pooled_spread: float
    spread_of_runs: float
    independence_check: str
    spread: float


def spread_of(records: Sequence[dict[str, Any]]) -> Spread:
    """Pool the repeats of ``records`` as one measurement and apply the spread rules to them."""
    scalars = [float(run["scalar"]) for record in records for run in record["runs"]]
    qualities = _qualities_by_question(records)
    repeats = len(scalars)
    questions = len(qualities)
    pooled = (
        QUALITY_WEIGHT
        * math.sqrt(sum(_variance(values) for values in qualities.values()))
        / questions
    )
    of_runs = math.sqrt(_variance(scalars))
    limit = pooled * math.sqrt(CHI_SQUARE_95[repeats - 1] / (repeats - 1))
    check = "failed" if of_runs > limit else "passed"
    return Spread(
        mean_scalar=sum(scalars) / repeats,
        pooled_spread=pooled,
        spread_of_runs=of_runs,
        independence_check=check,
        spread=pooled if check == "passed" else of_runs,
    )


def independence_margin(records: Sequence[dict[str, Any]]) -> float:
    """How far the spread of runs sits from the check's limit, as a ratio (1.0 is on it)."""
    spread = spread_of(records)
    repeats = sum(len(record["runs"]) for record in records)
    limit = spread.pooled_spread * math.sqrt(CHI_SQUARE_95[repeats - 1] / (repeats - 1))
    return spread.spread_of_runs / limit


@dataclass(frozen=True)
class QuestionRates:
    flip_rate: float
    accuracy_flip_rate: float
    citation_flip_rate: float
    answer_change_rate: float
    regrade_flip_rate: float
    variance_share: float | None


def rates_of(record: dict[str, Any]) -> dict[str, QuestionRates]:
    """Each question's movement over the pairs of its repeats, by question id."""
    total_variance = sum(
        _variance([float(score["quality"]) for score in question["scores"]])
        for question in record["per_question"]
    )
    return {
        str(question["id"]): _question_rates(question["scores"], total_variance)
        for question in record["per_question"]
    }


def topic_flip_rate(record: dict[str, Any]) -> float:
    rates = rates_of(record)
    return sum(rate.flip_rate for rate in rates.values()) / len(rates)


def _question_rates(scores: Sequence[dict[str, Any]], total_variance: float) -> QuestionRates:
    pairs = list(itertools.combinations(scores, 2))

    def share(moved: Any) -> float:
        return sum(1 for first, second in pairs if moved(first, second)) / len(pairs)

    def differs(key: str) -> Any:
        return lambda first, second: abs(float(first[key]) - float(second[key])) > UNMOVED

    def regraded(first: dict[str, Any], second: dict[str, Any]) -> bool:
        return first["answer"] == second["answer"] and differs("qa_accuracy")(first, second)

    variance = _variance([float(score["quality"]) for score in scores])
    return QuestionRates(
        flip_rate=share(differs("quality")),
        accuracy_flip_rate=share(differs("qa_accuracy")),
        citation_flip_rate=share(differs("citation_validity")),
        answer_change_rate=share(lambda first, second: first["answer"] != second["answer"]),
        regrade_flip_rate=share(regraded),
        variance_share=None if total_variance == 0 else variance / total_variance,
    )


def _qualities_by_question(records: Sequence[dict[str, Any]]) -> dict[str, list[float]]:
    qualities: dict[str, list[float]] = {}
    for record in records:
        for question in record["per_question"]:
            qualities.setdefault(str(question["id"]), []).extend(
                float(score["quality"]) for score in question["scores"]
            )
    return qualities


def _variance(values: Sequence[float]) -> float:
    """The sample variance, dividing by the count minus one."""
    mean = sum(values) / len(values)
    return sum((value - mean) ** 2 for value in values) / (len(values) - 1)
