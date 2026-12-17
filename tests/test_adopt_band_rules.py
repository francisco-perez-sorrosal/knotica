"""The sentences and rules of ``adopt_band`` that another adoption shares, pinned word for word.

Every message here is what ``adopt_band`` itself says, character for character, through its
whole envelope: the refusals that depend on no record (naming nothing, naming one twice, the
four off-form ones in their order), the range a multiple must lie in, the closing fix, and
the rule that a multiple given beats the topic's band's, which beats the default. The pieces
behind them are public so a second adoption can say the same words; those tests hold that
what each says is what ``adopt_band`` says.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.autonomy import switch_topic_on
from support.vault import git_head_sha

from knotica.core.band import Multiples
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import loop_state_path, read_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.adopt_band import (
    OUT_OF_USE,
    BaselineFrom,
    adopt_band,
    merged_multiples,
    refuse,
    refuse_off_form,
)
from knotica.core.operations.record_noise import record_noise
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement, NoiseQuestion, NoiseRun, NoiseScore
from knotica.core.noise_stats import IndependenceCheck
from knotica.core.transaction import VaultTransaction
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"
HARNESS = "fake-adopt-band-rules"
GOLDEN = "a" * 64
CORPUS = "git:" + "1" * 40
PERSON = Principal("human", "owner", "cli")
RUNNER = Principal("agent", "runner", "loop")
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

FIRST_ID = "20261208T100000Z-aaaa0001"
SECOND_ID = "20261209T100000Z-aaaa0002"
SCALARS = (0.70, 0.72, 0.68, 0.71, 0.69)
QUALITIES = ((0.8, 0.9, 0.7, 0.85, 0.75), (0.6, 0.6, 0.7, 0.65, 0.6), (0.9, 0.8, 0.9, 0.9, 0.85))

FIX = "Nothing was written; correct the request and put the measurements into use again."
STORED_MULTIPLES = {"better": 1.5, "worse": 2.5, "alarm": 4.0}
STORED_BAND: dict[str, Any] = {
    "spread": 0.012,
    "repeats": 5,
    "questions": 3,
    "measurement_ids": [FIRST_ID],
    "harness_version": HARNESS,
    "golden_manifest_sha": GOLDEN,
    "adopted_at": "2026-12-08T00:00:00Z",
    "multiples": STORED_MULTIPLES,
}


# --- the vault in front of the act ----------------------------------------------------


def _measurement(measurement_id: str) -> NoiseMeasurement:
    questions = tuple(
        NoiseQuestion(
            id=f"golden-{index:04d}",
            scores=tuple(
                NoiseScore(qa_accuracy=q, citation_validity=1.0, quality=q, answer="a") for q in row
            ),
            flip_rate=0.0,
            accuracy_flip_rate=0.0,
            citation_flip_rate=0.0,
            answer_change_rate=0.0,
            regrade_flip_rate=0.0,
            variance_share=None,
        )
        for index, row in enumerate(QUALITIES)
    )
    return NoiseMeasurement(
        measurement_id=measurement_id,
        topic=TOPIC,
        questions=len(questions),
        repeats_asked=len(SCALARS),
        repeats=len(SCALARS),
        stopped_reason=None,
        runs=tuple(NoiseRun(scalar=s, cost_usd=1.0) for s in SCALARS),
        per_question=questions,
        mean_scalar=0.5,
        pooled_spread=0.5,
        spread_of_runs=0.5,
        independence_check=IndependenceCheck.PASSED,
        spread=0.5,
        flip_rate=0.0,
        cost_usd=float(len(SCALARS)),
        corpus_ref=CORPUS,
        harness_version=HARNESS,
        golden_manifest_sha=GOLDEN,
    )


def _commit_file(vault: Path, rel_path: str, text: str) -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    run_git(vault, "add", rel_path)
    run_git(vault, "commit", "-m", f"test: seed {rel_path}")


def _store_state(vault: Path, **overrides: object) -> None:
    document = {
        "schema_version": 1,
        "topic": TOPIC,
        "baseline_policy": "best",
        "baseline_scalar": 0.62,
        "baseline_harness_version": HARNESS,
        "baseline_corpus_ref": "git:stored",
        "baseline_golden_manifest_sha": GOLDEN,
        "last_error": "stored",
        "cursors": {"loop/c/one": "0" * 40},
        "updated_at": "2026-12-08T00:00:00Z",
        **overrides,
    }
    switch_topic_on(vault, TOPIC)
    with VaultTransaction(
        LocalFSStore(vault),
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "store",
        principal=RUNNER,
    ) as txn:
        txn.write(loop_state_path(TOPIC), json.dumps(document))


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """A topic with its golden set in force and one measurement of five repeats."""
    _commit_file(template_vault, golden_manifest_path(TOPIC), json.dumps({"sha256": GOLDEN}))
    record = record_noise(
        LocalFSStore(template_vault),
        template_vault,
        _measurement(FIRST_ID),
        principal=PERSON,
    )
    assert "error" not in record, record
    return template_vault


def _adopt(vault: Path, *ids: str, **options: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {"principal": PERSON, "now": NOW, **options}
    return adopt_band(LocalFSStore(vault), vault, topic=TOPIC, ids=ids, **arguments)


def _refused_with(result: dict[str, Any], reason: str) -> None:
    """The whole envelope of a refusal: code, message, fix and retryability."""
    assert result == {
        "error": {
            "code": ErrorCode.INVALID_ARGUMENT.value,
            "message": f"adopt_band failed because {reason}.",
            "fix": FIX,
            "retryable": False,
        }
    }, result


# --- what depends on no record --------------------------------------------------------


def test_naming_no_measurement_says_so_and_writes_nothing(vault: Path) -> None:
    head = git_head_sha(vault)

    _refused_with(_adopt(vault), "no measurement was named")

    assert git_head_sha(vault) == head


def test_naming_one_measurement_twice_says_the_list_it_was_given(vault: Path) -> None:
    head = git_head_sha(vault)

    _refused_with(
        _adopt(vault, FIRST_ID, SECOND_ID, FIRST_ID),
        f"the measurements {[FIRST_ID, SECOND_ID, FIRST_ID]} name one measurement twice",
    )

    assert git_head_sha(vault) == head


@pytest.mark.parametrize(
    ("ids", "options", "reason"),
    [
        (
            ("none", FIRST_ID),
            {"baseline_from": "mean", "multiples": {"better": 1.0}},
            "'none' takes the band out of use and names no measurement besides it",
        ),
        (
            ("none",),
            {"baseline_from": "mean", "multiples": {"better": 1.0}},
            "'none' sets no baseline, so it cannot take baseline_from 'mean'",
        ),
        (
            ("none",),
            {"multiples": {"better": 1.0}},
            "'none' removes the band with its multiples, so it takes none",
        ),
        (("none",), {}, f"topic '{TOPIC}' has no band to take out of use"),
    ],
    ids=["an-id-first", "mean-second", "a-multiple-third", "no-band-last"],
)
def test_the_off_form_refuses_in_its_order_with_each_sentence(
    vault: Path, ids: tuple[str, ...], options: dict[str, Any], reason: str
) -> None:
    """Each request is wrong in every way the later checks look for, so the first says."""
    head = git_head_sha(vault)

    _refused_with(_adopt(vault, *ids, **options), reason)

    assert git_head_sha(vault) == head


# --- the multiples --------------------------------------------------------------------


@pytest.mark.parametrize("multiple", [-0.5, 10.5])
def test_a_multiple_outside_zero_to_ten_says_the_range_and_the_dict_given(
    vault: Path, multiple: float
) -> None:
    head = git_head_sha(vault)

    result = _adopt(vault, FIRST_ID, baseline_from="mean", multiples={"worse": multiple})

    _refused_with(result, f"a multiple must be a number from 0 to 10, got {{'worse': {multiple}}}")
    assert git_head_sha(vault) == head


def _multiples_in_use(vault: Path, **options: Any) -> dict[str, float]:
    result = _adopt(vault, FIRST_ID, baseline_from="mean", **options)
    assert "error" not in result, result
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None
    assert state.band is not None
    return dict(state.band.multiples.model_dump())


def test_a_multiple_given_beats_the_bands_which_beats_the_default(vault: Path) -> None:
    _store_state(vault, band=STORED_BAND)

    kept = _multiples_in_use(vault, multiples={"worse": 1.0})

    assert kept == {"better": 1.5, "worse": 1.0, "alarm": 4.0}


def test_with_no_band_a_multiple_not_given_takes_the_default(vault: Path) -> None:
    given = _multiples_in_use(vault, multiples={"alarm": 5.0})

    assert given == {"better": 2.0, "worse": 2.0, "alarm": 5.0}


# --- the pieces a second adoption shares ----------------------------------------------


def _says(refusal: KnoticaError, reason: str) -> None:
    """The refusal raised, whole: the envelope ``adopt_band`` returns for the same reason."""
    _refused_with(refusal.envelope(), reason)


def test_refuse_raises_the_refusal_adopt_band_returns() -> None:
    with pytest.raises(KnoticaError) as raised:
        refuse("the rest of the sentence")

    _says(raised.value, "the rest of the sentence")


def test_the_single_id_that_takes_a_band_out_of_use_and_the_baseline_forms_are_public() -> None:
    forms: tuple[BaselineFrom, ...] = ("keep", "mean")

    assert (OUT_OF_USE, forms) == ("none", ("keep", "mean"))


def test_merged_multiples_gives_the_default_for_no_stored_multiples_and_none_given() -> None:
    assert merged_multiples(None, {}) == Multiples()


def test_merged_multiples_lets_a_given_one_beat_the_stored_which_beats_the_default() -> None:
    stored = Multiples(better=1.5, worse=2.5, alarm=4.0)

    assert merged_multiples(stored, {"worse": 1.0}).model_dump() == {
        "better": 1.5,
        "worse": 1.0,
        "alarm": 4.0,
    }


@pytest.mark.parametrize("multiple", [-0.5, 10.5])
def test_merged_multiples_refuses_a_multiple_outside_zero_to_ten_as_adopt_band_does(
    multiple: float,
) -> None:
    with pytest.raises(KnoticaError) as raised:
        merged_multiples(None, {"worse": multiple})

    _says(raised.value, f"a multiple must be a number from 0 to 10, got {{'worse': {multiple}}}")


def test_the_off_form_with_nothing_beside_it_and_a_band_to_take_out_refuses_nothing() -> None:
    assert refuse_off_form(TOPIC, ("none",), "keep", {}, has_band=True) is None


@pytest.mark.parametrize(
    ("ids", "baseline_from", "multiples", "has_band", "reason"),
    [
        (
            ("none", FIRST_ID),
            "mean",
            {"better": 1.0},
            False,
            "'none' takes the band out of use and names no measurement besides it",
        ),
        (
            ("none",),
            "mean",
            {"better": 1.0},
            False,
            "'none' sets no baseline, so it cannot take baseline_from 'mean'",
        ),
        (
            ("none",),
            "keep",
            {"better": 1.0},
            False,
            "'none' removes the band with its multiples, so it takes none",
        ),
        (("none",), "keep", {}, False, f"topic '{TOPIC}' has no band to take out of use"),
    ],
    ids=["an-id-first", "mean-second", "a-multiple-third", "no-band-last"],
)
def test_refuse_off_form_refuses_in_the_order_and_words_adopt_band_does(
    ids: tuple[str, ...],
    baseline_from: BaselineFrom,
    multiples: dict[str, float],
    has_band: bool,
    reason: str,
) -> None:
    with pytest.raises(KnoticaError) as raised:
        refuse_off_form(TOPIC, ids, baseline_from, multiples, has_band=has_band)  # type: ignore[arg-type]

    _says(raised.value, reason)
