"""The analysis script that produces every number of the noise-floor report.

Its inputs are two sessions' measurement records and a seed, its output is the report's
numbers. The fixtures here are built so the answers are known by hand: a few questions
that flip between two grades, the rest of the questions still, scalars chosen directly.
The script recomputes everything from the kept scores, so the fields a record derives for
itself are filled with placeholders.
"""

from __future__ import annotations

import ast
import importlib.util
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from knotica.core.noise_stats import QUALITY_WEIGHT, IndependenceCheck
from knotica.core.operations import adopt_band
from knotica.core.records import NoiseMeasurement, NoiseQuestion, NoiseRun, NoiseScore
from knotica.core import status_noise
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER, is_protected_machine_record

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "noise_floor_analysis.py"

TOPIC = "memory-core"
QUESTIONS = 24
REPEATS = 5
FIRST_ID = "20261208T101500Z-1a2b3c4d"
SECOND_ID = "20261209T101500Z-5e6f7a8b"
STILL_QUALITY = 0.8
STILL_SCALAR = 0.6
SEED = 7


@pytest.fixture(scope="module")
def analysis() -> ModuleType:
    """Load the script as a module -- `scripts/` is not an importable package.

    It is registered in ``sys.modules`` before execution: its dataclasses resolve their
    string annotations through the module's own name.
    """
    spec = importlib.util.spec_from_file_location("noise_floor_analysis", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Column:
    """One question's quality in each of a session's repeats, and the answer it gave."""

    qualities: tuple[float, ...]
    answers: tuple[str, ...]


def still() -> Column:
    return Column((STILL_QUALITY,) * REPEATS, ("steady",) * REPEATS)


def alternating(first: float, second: float, *, starting: int, text_follows: bool) -> Column:
    """Alternates between two grades; ``starting`` picks which one a session opens with."""
    grades = tuple(first if (i + starting) % 2 == 0 else second for i in range(REPEATS))
    answers = tuple(f"grade {g}" for g in grades) if text_follows else ("same",) * REPEATS
    return Column(grades, answers)


def session(
    measurement_id: str, columns: list[Column], scalars: tuple[float, ...]
) -> NoiseMeasurement:
    questions = tuple(
        NoiseQuestion(
            id=f"q{index:02d}",
            scores=tuple(
                NoiseScore(qa_accuracy=q, citation_validity=1.0, quality=q, answer=a)
                for q, a in zip(column.qualities, column.answers, strict=True)
            ),
            flip_rate=0.0,
            accuracy_flip_rate=0.0,
            citation_flip_rate=0.0,
            answer_change_rate=0.0,
            regrade_flip_rate=0.0,
            variance_share=None,
        )
        for index, column in enumerate(columns)
    )
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=TOPIC,
        corpus_ref="git:0123456789abcdef0123456789abcdef01234567",
        harness_version="h-1",
        golden_manifest_sha="f" * 64,
        questions=len(columns),
        repeats_asked=REPEATS,
        repeats=REPEATS,
        stopped_reason=None,
        runs=tuple(NoiseRun(scalar=s, cost_usd=1.04) for s in scalars),
        per_question=questions,
        mean_scalar=0.0,
        pooled_spread=0.0,
        spread_of_runs=0.0,
        independence_check=IndependenceCheck.PASSED,
        spread=0.0,
        flip_rate=0.0,
        cost_usd=1.04 * REPEATS,
    )


def two_sessions(
    first: list[Column],
    second: list[Column],
    scalars: tuple[tuple[float, ...], tuple[float, ...]] = ((STILL_SCALAR,) * REPEATS,) * 2,
) -> list[NoiseMeasurement]:
    return [
        session(FIRST_ID, first, scalars[0]),
        session(SECOND_ID, second, scalars[1]),
    ]


def flippers() -> list[NoiseMeasurement]:
    """Two questions that flip between 0 and 1 in opposite phase (so the run's scalar never
    moves), 22 that stand still. Pooled over the ten repeats each flipper is five 0s and five 1s."""
    first = [
        alternating(0.0, 1.0, starting=0, text_follows=True),
        alternating(1.0, 0.0, starting=0, text_follows=False),
        *[still()] * (QUESTIONS - 2),
    ]
    second = [
        alternating(0.0, 1.0, starting=1, text_follows=True),
        alternating(1.0, 0.0, starting=1, text_follows=False),
        *[still()] * (QUESTIONS - 2),
    ]
    return two_sessions(first, second)


def all_flipping(scalars: tuple[tuple[float, ...], tuple[float, ...]]) -> list[NoiseMeasurement]:
    """Every question alternates 0.4 and 0.6, in step with every other, over the ten repeats."""
    first = [alternating(0.4, 0.6, starting=0, text_follows=True)] * QUESTIONS
    second = [alternating(0.4, 0.6, starting=1, text_follows=True)] * QUESTIONS
    return two_sessions(first, second, scalars)


def unmoving(scalars: tuple[tuple[float, ...], tuple[float, ...]]) -> list[NoiseMeasurement]:
    """Every question shifts by a hair, so the spread sits far under any line."""
    nudge = 1e-4
    first = [alternating(0.8, 0.8 + nudge, starting=0, text_follows=True)] * QUESTIONS
    second = [alternating(0.8, 0.8 + nudge, starting=1, text_follows=True)] * QUESTIONS
    return two_sessions(first, second, scalars)


def write_records(root: Path, records: list[NoiseMeasurement]) -> list[Path]:
    folder = root / TOPIC / NOISE_RECORDS_FOLDER
    folder.mkdir(parents=True)
    paths = []
    for record in records:
        path = folder / f"{record.measurement_id}.json"
        path.write_text(record.to_json(), encoding="utf-8")
        paths.append(path)
    return paths


def binomial_tail(trials: int, at_least: int) -> float:
    """P(X >= at_least) for X the number of heads in ``trials`` fair coin tosses."""
    return sum(math.comb(trials, k) for k in range(at_least, trials + 1)) / 2**trials


# ---------------------------------------------------------------------------
# Where the records live is declared once
# ---------------------------------------------------------------------------


def test_the_folder_of_a_topics_records_is_one_declaration_every_reader_shares() -> None:
    record = flippers()[0]

    assert NOISE_RECORDS_FOLDER == ".knotica/noise"
    assert record.record_path == f"{TOPIC}/{NOISE_RECORDS_FOLDER}/{FIRST_ID}.json"
    assert is_protected_machine_record(record.record_path)
    assert not hasattr(adopt_band, "_NOISE_FOLDER")
    assert not hasattr(status_noise, "_NOISE_FOLDER")


# ---------------------------------------------------------------------------
# The numbers, against answers worked by hand
# ---------------------------------------------------------------------------


def test_the_spread_and_the_degrees_of_freedom_of_two_flipping_questions(
    analysis: ModuleType,
) -> None:
    result = analysis.analyze(flippers(), SEED)

    per_question_variance = 2.5 / 9
    assert result.summary.pooled_spread == pytest.approx(
        QUALITY_WEIGHT * math.sqrt(2 * per_question_variance) / QUESTIONS
    )
    assert result.effective_degrees == pytest.approx(2 * (REPEATS * 2 - 1))
    assert result.summary.independence_check is IndependenceCheck.PASSED
    assert result.summary.spread == result.summary.pooled_spread
    assert result.scaled_to_20.point == pytest.approx(
        result.pooled.point * math.sqrt(QUESTIONS / 20)
    )


def test_each_questions_flip_rates_and_variance_share_and_how_the_moves_split(
    analysis: ModuleType,
) -> None:
    result = analysis.analyze(flippers(), SEED)

    by_text, by_grade, *the_rest = result.readings
    differing_pairs = 5 * 5 / 45
    assert (by_text.flip, by_text.answer_change, by_text.regrade_flip) == pytest.approx(
        (differing_pairs, differing_pairs, 0.0)
    )
    assert (by_grade.flip, by_grade.answer_change, by_grade.regrade_flip) == pytest.approx(
        (differing_pairs, 0.0, differing_pairs)
    )
    assert (by_text.variance_share, by_grade.variance_share) == pytest.approx((0.5, 0.5))
    assert {question.variance_share for question in the_rest} == {0.0}
    assert result.moves == analysis.Moves(pairs=45 * QUESTIONS, answer_changed=25, grade_only=25)


def test_the_exact_null_of_the_difference_matches_the_binomial_it_resamples(
    analysis: ModuleType,
) -> None:
    result = analysis.analyze(all_flipping(((STILL_SCALAR,) * REPEATS,) * 2), SEED)

    # Each side's mean quality is 0.4 + 0.2 X / 24 with X ~ Binomial(24, 1/2), so the gap
    # between two readings is 0.85 x 0.2 x (X1 - X2) / 24 and X1 - X2 + 24 ~ Binomial(48, 1/2).
    unit = QUALITY_WEIGHT * 0.2 / QUESTIONS
    alarm_steps = math.floor(result.null.threshold / unit) + 1
    margin_steps = math.floor(analysis.FIXED_MARGIN / unit) + 1
    assert result.null.draws == analysis.DEFAULT_DRAWS
    assert result.null.worse_rate == pytest.approx(binomial_tail(48, 24 + alarm_steps), abs=0.006)
    assert result.null.better_rate == pytest.approx(binomial_tail(48, 24 + alarm_steps), abs=0.006)
    assert result.null.fixed_margin_rate == pytest.approx(
        binomial_tail(48, 24 + margin_steps), abs=0.02
    )
    assert result.null.inside_range


def test_sessions_that_agree_sit_inside_the_bound_with_no_component_between_them(
    analysis: ModuleType,
) -> None:
    result = analysis.analyze(flippers(), SEED)

    contrast = result.contrast
    assert contrast.difference == 0.0
    assert contrast.bound == pytest.approx(2 * result.summary.spread * math.sqrt(2 / 5))
    assert contrast.within_bound
    assert contrast.between_spread == 0.0


def test_sessions_a_day_apart_fail_the_independence_check_and_fall_beyond_the_bound(
    analysis: ModuleType,
) -> None:
    shifted = all_flipping(((0.5,) * REPEATS, (0.6,) * REPEATS))

    result = analysis.analyze(shifted, SEED)

    direct = math.sqrt(10 * 0.05**2 / 9)
    assert result.summary.independence_check is IndependenceCheck.FAILED
    assert result.summary.spread == pytest.approx(direct)
    assert result.contrast.difference == pytest.approx(-0.1)
    assert result.contrast.bound == pytest.approx(2 * direct * math.sqrt(2 / 5))
    assert not result.contrast.within_bound
    assert result.contrast.between_variance == pytest.approx(0.1**2 / 2 - direct**2 / 5)
    assert result.falsifier.basis == "spread of runs, chi-square"


# ---------------------------------------------------------------------------
# The falsifier's verdict
# ---------------------------------------------------------------------------


def test_a_spread_far_under_the_line_fires_the_falsifier(analysis: ModuleType) -> None:
    result = analysis.analyze(unmoving(((STILL_SCALAR,) * REPEATS,) * 2), SEED)

    assert result.falsifier.verdict is analysis.Against.BELOW
    assert result.falsifier.margin is analysis.Against.BELOW


def test_a_spread_well_over_the_line_leaves_the_falsifier_unfired(analysis: ModuleType) -> None:
    result = analysis.analyze(all_flipping(((STILL_SCALAR,) * REPEATS,) * 2), SEED)

    assert result.falsifier.verdict is analysis.Against.ABOVE
    assert result.falsifier.margin is analysis.Against.ABOVE


def test_a_wide_interval_that_reaches_zero_is_a_reading_that_cannot_tell(
    analysis: ModuleType,
) -> None:
    # Two noisy questions among 24: one resample in eight draws neither, so the lower bound is 0.
    result = analysis.analyze(flippers(), SEED)

    assert result.pooled.lower_one_sided == 0.0
    assert result.falsifier.verdict is analysis.Against.CANNOT_TELL


@pytest.mark.parametrize(
    ("evidence_base", "independent", "verdict"),
    [
        ("BELOW", "ABOVE", "CANNOT_TELL"),
        ("ABOVE", "BELOW", "CANNOT_TELL"),
        ("BELOW", "CANNOT_TELL", "BELOW"),
        ("ABOVE", "ABOVE", "ABOVE"),
    ],
)
def test_two_conclusive_and_opposite_readings_leave_nothing_to_tell(
    analysis: ModuleType, evidence_base: str, independent: str, verdict: str
) -> None:
    against = analysis.Against

    combined = analysis.combined_verdict(against[evidence_base], against[independent])

    assert combined is against[verdict]


def test_the_independent_check_reads_as_the_rule_says_it_does(analysis: ModuleType) -> None:
    result = analysis.analyze(flippers(), SEED)

    independent = result.falsifier.independent
    assert independent.lower == pytest.approx(0.00269, abs=2e-5)
    assert independent.upper == pytest.approx(0.00922, abs=2e-5)
    assert result.falsifier.independent_roadmap is analysis.Against.CANNOT_TELL


# ---------------------------------------------------------------------------
# Reproducible, and nothing but a reader
# ---------------------------------------------------------------------------


def test_the_same_seed_prints_the_same_numbers_and_another_seed_other_bootstrap_numbers(
    analysis: ModuleType,
) -> None:
    records = flippers()

    first = analysis.render(analysis.analyze(records, SEED))
    again = analysis.render(analysis.analyze(records, SEED))
    other = analysis.render(analysis.analyze(records, SEED + 1))

    assert first == again
    assert first != other
    assert f"seed: {SEED}" in first


def test_the_command_reads_a_topic_folder_and_prints_the_seed_it_was_given(
    analysis: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_records(tmp_path, flippers())

    status = analysis.main([str(tmp_path / TOPIC), "--seed", "99", "--draws", "500"])

    printed = capsys.readouterr().out
    assert status == 0
    assert "seed: 99" in printed
    assert f"session 1: 2026-12-08T10:15:00Z {FIRST_ID}" in printed
    assert f"session 2: 2026-12-09T10:15:00Z {SECOND_ID}" in printed
    assert "falsifier's verdict: cannot tell" in printed


def test_the_command_reads_the_records_at_the_paths_it_is_given_and_writes_nothing(
    analysis: ModuleType, tmp_path: Path
) -> None:
    paths = write_records(tmp_path, flippers())
    before = {path: path.read_bytes() for path in sorted(tmp_path.rglob("*")) if path.is_file()}

    status = analysis.main([str(path) for path in paths] + ["--draws", "100"])

    after = {path: path.read_bytes() for path in sorted(tmp_path.rglob("*")) if path.is_file()}
    assert status == 0
    assert after == before


def test_the_script_imports_the_core_only_and_never_the_evals_extra() -> None:
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))

    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("knotica")
    }

    assert imported
    assert all(module.startswith("knotica.core") for module in imported)


# ---------------------------------------------------------------------------
# What it refuses
# ---------------------------------------------------------------------------


def test_one_record_is_not_two_sessions(analysis: ModuleType) -> None:
    with pytest.raises(analysis.UsageError, match="two sessions"):
        analysis.analyze(flippers()[:1], SEED)


def test_sessions_of_another_instrument_are_not_one_measurement(analysis: ModuleType) -> None:
    first, second = flippers()
    changed = NoiseMeasurement.from_json(
        second.to_json().replace('"harness_version": "h-1"', '"harness_version": "h-2"')
    )

    with pytest.raises(analysis.UsageError, match="harness_version"):
        analysis.analyze([first, changed], SEED)


def test_a_golden_set_smaller_than_the_estimand_is_refused(analysis: ModuleType) -> None:
    few = [still()] * 19
    records = two_sessions(few, few)

    with pytest.raises(analysis.UsageError, match="fewer than the 20"):
        analysis.analyze(records, SEED)


def test_a_record_that_does_not_parse_is_reported_with_its_file_and_a_status_of_two(
    analysis: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")

    status = analysis.main([str(broken)])

    assert status == 2
    assert "broken.json" in capsys.readouterr().err
