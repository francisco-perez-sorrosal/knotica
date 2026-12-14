"""Putting the canary's band and baseline into use (``adopt_canary_band``).

The adoption is the only writer of the canary's ``state.json`` and the only way to arm the
alarm. It pools the kept repeats of the named canary measurements, sets the band to their
spread (weight 1: the canary's scalar is the mean quality alone) with an upper bound seeded by
the measurement ids and never below the spread, and with ``mean`` sets the baseline and the
commit it was taken at. Every expected figure below is worked out by hand from records built
here, with the arithmetic written out beside it. Every question id, digest and sentence is
invented; every refusal is compared on head, tree and status, so "writes nothing" is a fact.
"""

import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_head_sha, git_status_porcelain, run_git
from test_canary_in_force import QUESTIONS, write_canary
from test_canary_records import reading

from knotica.core.band import CanaryBand, CanaryState, parse_canary_state
from knotica.core.canary_band_stats import bootstrap_seed, spread_upper
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import loop_state_path
from knotica.core.noise_stats import (
    IndependenceCheck,
    RepeatScores,
    bootstrap_pooled_spreads,
    summarize,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations import adopt_canary_band as module
from knotica.core.operations.adopt_canary_band import adopt_canary_band
from knotica.core.principal import Principal, PrincipalKind
from knotica.core.records.canary import LookOutcome
from knotica.core.records.canary_measurement import (
    CanaryMeasurement,
    CanaryQuestionScores,
    CanaryRun,
    CanaryScore,
    MeasurementSummary,
    QuestionRates,
    StopReason,
)
from knotica.core.transaction import VaultTransaction
from knotica.evals.canary.seal import canary_state_path
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
PERSON = Principal("human", "owner", "cli")
RUNNER = Principal("agent", "runner", "loop")
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
HARNESS = "canary-h-1"
JUDGE = 3
COMMIT = "git:" + "1" * 40
OTHER_COMMIT = "git:" + "2" * 40
FIRST_ID = "20261210T100000Z-aaaa0001"
SECOND_ID = "20261211T100000Z-bbbb0002"
THIRD_ID = "20261212T100000Z-cccc0003"
#: Who took a look, with which models and tokens: the fields the adoption never reads.
TAKEN = reading()
MARKER = "MARKER-3f9a-do-not-print"
Q1, Q2, Q3, Q4 = (f"canary-{n:016x}" for n in (1, 2, 3, 4))
STATE_PATH = canary_state_path(TOPIC)
NOISE_FOLDER = f"{TOPIC}/.knotica/noise"

#: Three questions over five pooled repeats, the first measurement holding the first three.
#: Q1 and Q3 each lose one repeat in a different place; Q2 never moves.
STEADY = ((1.0, 0.0, 1.0, 1.0, 1.0), (1.0,) * 5, (1.0, 1.0, 0.0, 1.0, 1.0))
#: Every question moves together: a shock shared by all of them, so the check fails.
SHARED_SHOCK = ((1.0, 0.0, 1.0, 0.0, 1.0),) * 3
#: Three questions, each losing one repeat in its own place: all three variances are equal.
EVEN = ((1.0, 0.0, 1.0, 1.0, 1.0), (1.0, 1.0, 0.0, 1.0, 1.0), (1.0, 1.0, 1.0, 0.0, 1.0))
#: Four questions of distinct variances, so the bootstrap's draws spread out.
VARIED = (
    (0.9, 0.7, 0.8, 0.6, 0.9),
    (0.5, 0.5, 0.6, 0.4, 0.5),
    (1.0, 0.8, 1.0, 0.9, 1.0),
    (0.2, 0.4, 0.3, 0.2, 0.1),
)
#: Never read by the adoption, which pools the kept scores and not a record's own summary.
RECORDED_SUMMARY = 0.999


# --- the world -----------------------------------------------------------------------


def a_measurement(
    measurement_id: str,
    rows: tuple[tuple[float, ...], ...],
    *,
    first_look: int = 1,
    failed_after_first: bool = False,
    **changes: Any,
) -> CanaryMeasurement:
    """A measurement whose question ``i`` scored ``rows[i][j]`` in its ``j``-th kept repeat."""
    kept = len(rows[0])
    scalars = [sum(row[j] for row in rows) / len(rows) for j in range(kept)]
    outcomes: list[tuple[LookOutcome, float | None]] = [
        (LookOutcome.SCORED, scalar) for scalar in scalars
    ]
    if failed_after_first:
        outcomes.insert(1, (LookOutcome.FAILED, None))
    runs = tuple(
        CanaryRun(look=first_look + i, outcome=outcome, cost_usd=0.1, scalar=scalar)
        for i, (outcome, scalar) in enumerate(outcomes)
    )
    digest = "d" * 64
    rates = QuestionRates(
        flip_rate=0.5,
        accuracy_flip_rate=0.0,
        citation_flip_rate=0.0,
        answer_change_rate=0.5,
        regrade_flip_rate=0.0,
        variance_share=0.4,
    )
    base: dict[str, Any] = {
        "measurement_id": measurement_id,
        "topic": TOPIC,
        "principal": TAKEN.principal,
        "corpus_ref": COMMIT,
        "harness_version": HARNESS,
        "judge_samples": JUDGE,
        "models": TAKEN.models,
        "tokens": TAKEN.tokens,
        "canary_manifest_sha": "0" * 64,
        "questions": len(rows),
        "repeats_asked": len(runs),
        "repeats": kept,
        "stopped_reason": StopReason.FAILED if failed_after_first else None,
        "runs": runs,
        "per_question": tuple(
            CanaryQuestionScores(
                id=question_id,
                scores=tuple(
                    CanaryScore(
                        qa_accuracy=1.0, citation_validity=1.0, quality=q, answer_sha256=digest
                    )
                    for q in row
                ),
                rates=rates if kept >= 2 else None,
            )
            for question_id, row in zip((Q1, Q2, Q3, Q4), rows, strict=False)
        ),
        "summary": MeasurementSummary(
            mean_scalar=0.5,
            pooled_spread=RECORDED_SUMMARY,
            spread_of_runs=RECORDED_SUMMARY,
            independence_check=IndependenceCheck.PASSED,
            spread=RECORDED_SUMMARY,
            flip_rate=0.5,
        )
        if kept >= 2
        else None,
        "cost_usd": 0.1 * len(runs),
    }
    return CanaryMeasurement(**{**base, **changes})


def settle(vault: Path) -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "set the world up")


def put(vault: Path, record: CanaryMeasurement) -> None:
    path = vault / record.record_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.to_json(), encoding="utf-8")


def in_force_sha(vault: Path) -> str:
    """The digest the frozen manifest names: the sha of the canary set in force."""
    manifest = json.loads((vault / TOPIC / ".knotica/canary/MANIFEST.json").read_text("utf-8"))
    return str(manifest["sha256"])


MAIN_STATE: dict[str, Any] = {
    "schema_version": 1,
    "topic": TOPIC,
    "stage": "idle",
    "baseline_policy": "best",
    "baseline_scalar": 0.62,
    "baseline_harness_version": "main-h",
    "baseline_corpus_ref": OTHER_COMMIT,
    "baseline_golden_manifest_sha": "a" * 64,
    "band": {
        "spread": 0.012,
        "repeats": 5,
        "questions": 20,
        "measurement_ids": ["20261208T000000Z-dddd0001"],
        "harness_version": "main-h",
        "golden_manifest_sha": "a" * 64,
        "adopted_at": "2026-12-08T00:00:00Z",
        "multiples": {"better": 2.0, "worse": 2.0, "alarm": 3.0},
    },
    "updated_at": "2026-12-08T00:00:00Z",
}


def build_world(
    vault: Path,
    rows: tuple[tuple[float, ...], ...] = STEADY,
    *,
    first: dict[str, Any] | None = None,
    second: dict[str, Any] | None = None,
) -> None:
    """A frozen canary, a main baseline at ``OTHER_COMMIT`` and two measurements of ``rows``."""
    write_canary(vault, QUESTIONS, topic=TOPIC)
    sha = in_force_sha(vault)
    with VaultTransaction(
        LocalFSStore(vault),
        vault,
        TransactionOperation.LOOP_STATE,
        TOPIC,
        "store",
        principal=RUNNER,
    ) as txn:
        txn.write(loop_state_path(TOPIC), json.dumps(MAIN_STATE))
    split = 3
    put(
        vault,
        a_measurement(
            FIRST_ID,
            tuple(row[:split] for row in rows),
            **{"canary_manifest_sha": sha, **(first or {})},
        ),
    )
    put(
        vault,
        a_measurement(
            SECOND_ID,
            tuple(row[split:] for row in rows),
            first_look=split + 1,
            **{"canary_manifest_sha": sha, **(second or {})},
        ),
    )
    settle(vault)


@pytest.fixture
def world(template_vault: Path) -> Path:
    build_world(template_vault)
    return template_vault


def adopt(vault: Path, ids: tuple[str, ...] = (FIRST_ID, SECOND_ID), **kwargs: Any) -> CanaryState:
    options: dict[str, Any] = {
        "topic": TOPIC,
        "ids": ids,
        "baseline_from": "mean",
        "multiples": {},
        "principal": PERSON,
        "now": NOW,
    }
    return adopt_canary_band(LocalFSStore(vault), vault, **{**options, **kwargs})


def stored(vault: Path) -> CanaryState:
    return parse_canary_state((vault / STATE_PATH).read_text("utf-8"), topic=TOPIC)


def band_of(state: CanaryState) -> CanaryBand:
    assert state.band is not None
    return state.band


def snapshot(vault: Path) -> tuple[str, str, str]:
    """Head, tree id and status: what a refusal leaves exactly as it found it."""
    return (
        git_head_sha(vault),
        run_git(vault, "rev-parse", "HEAD^{tree}").strip(),
        git_status_porcelain(vault),
    )


def refusal(vault: Path, **kwargs: Any) -> KnoticaError:
    before = snapshot(vault)
    with pytest.raises(KnoticaError) as refused:
        adopt(vault, **kwargs)
    assert snapshot(vault) == before
    return refused.value


# --- the band: spread, upper bound, floor ---------------------------------------------


def test_the_band_is_the_pooled_spread_at_weight_one_of_the_kept_scores(world: Path) -> None:
    """Q1 and Q3 each have one zero among five repeats: sample variance (4 x 0.2^2 + 0.8^2) / 4
    = 0.8 / 4 = 0.2 each; Q2 never moves, 0. Sum 0.4; sqrt(0.4) = 0.632456; over 3 questions
    0.210819. At the main band's weight (0.85) it would be 0.179196: a record's own summary
    (0.999) and that weight are both wrong."""
    band = band_of(adopt(world))

    assert band.spread == pytest.approx(0.2108185, rel=1e-6)
    assert band.spread != pytest.approx(0.85 * 0.2108185, rel=1e-3)
    assert (band.repeats, band.questions) == (5, 3)


def test_the_band_records_its_provenance_and_the_default_multiples(world: Path) -> None:
    band = band_of(adopt(world, ids=(SECOND_ID, FIRST_ID)))

    assert band.measurement_ids == (FIRST_ID, SECOND_ID)
    assert (band.harness_version, band.judge_samples) == (HARNESS, JUDGE)
    assert band.canary_manifest_sha == in_force_sha(world)
    assert band.adopted_at == NOW
    assert (band.multiples.better, band.multiples.worse, band.multiples.alarm) == (2.0, 2.0, 3.0)


def test_only_the_kept_repeats_are_pooled(template_vault: Path) -> None:
    """The second measurement asked for three repeats and kept two (one failed): five kept."""
    build_world(template_vault, second={"failed_after_first": True})

    band = band_of(adopt(template_vault))

    assert band.repeats == 5
    assert band.spread == pytest.approx(0.2108185, rel=1e-6)


def test_the_upper_bound_is_the_95th_percentile_of_the_bootstraps_draws(world: Path) -> None:
    """A draw picks three of the variances [0.2, 0, 0.2]; k of them 0.2 with probability 2/3,
    so its spread is sqrt(0.2 k) / 3. The largest, k = 3 (sqrt(0.6) / 3 = 0.258199), comes up
    in 8/27 = 30% of draws, so the 95th percentile of 2,000 draws is that value."""
    band = band_of(adopt(world))

    assert band.spread_upper == pytest.approx(0.2581989, rel=1e-6)
    assert band.spread_upper >= band.spread


def test_the_upper_bound_of_a_fixed_pair_of_ids_is_a_literal_in_any_order(
    template_vault: Path,
) -> None:
    """The bound is the 95th percentile of 2,000 draws seeded from the SHA-256 of the two ids
    joined by a newline; it is pinned so a changed seed, percentile or generator fails here."""
    build_world(template_vault, VARIED)

    first = band_of(adopt(template_vault, ids=(FIRST_ID, SECOND_ID)))
    second = band_of(adopt(template_vault, ids=(SECOND_ID, FIRST_ID), now=LATER))

    assert first.spread_upper == pytest.approx(PINNED_UPPER, rel=1e-9)
    assert second.spread_upper == first.spread_upper
    assert second.spread == first.spread


def test_the_upper_bound_is_the_step_function_over_draws_seeded_by_the_sorted_ids(
    template_vault: Path,
) -> None:
    build_world(template_vault, VARIED)
    qualities = tuple(tuple(row) for row in VARIED)
    summary = summarize(RepeatScores(scalars=_scalars(VARIED), qualities=qualities), weight=1.0)
    draws = bootstrap_pooled_spreads(
        qualities, random.Random(bootstrap_seed((FIRST_ID, SECOND_ID))), weight=1.0
    )
    expected = spread_upper(
        summary.spread,
        check=summary.independence_check,
        spread_of_runs=summary.spread_of_runs,
        repeats=5,
        draws=draws,
    )

    band = band_of(adopt(template_vault))

    assert summary.independence_check is IndependenceCheck.PASSED
    assert (band.spread, band.spread_upper) == (summary.spread, expected)


def _scalars(rows: tuple[tuple[float, ...], ...]) -> tuple[float, ...]:
    return tuple(sum(row[j] for row in rows) / len(rows) for j in range(len(rows[0])))


def test_the_upper_bound_is_never_below_the_spread(template_vault: Path) -> None:
    """Three questions of one variance: every draw is the spread itself, up to rounding."""
    build_world(template_vault, EVEN)

    band = band_of(adopt(template_vault))

    assert band.spread == pytest.approx(0.2581989, rel=1e-6)  # sqrt(3 x 0.2) / 3
    assert band.spread_upper >= band.spread


def test_a_bootstrap_that_falls_below_the_spread_stores_the_spread(
    world: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "bootstrap_pooled_spreads", lambda *a, **k: [0.001] * 2000)

    band = band_of(adopt(world))

    assert band.spread_upper == band.spread


def test_a_failed_independence_check_puts_the_spread_of_runs_and_its_chi_square_bound_in_use(
    template_vault: Path,
) -> None:
    """Every question moves with every other: each variance is 1.2 / 4 = 0.3, so the pooled
    spread is sqrt(0.9) / 3 = 0.316228 and the spread of runs sqrt(0.3) = 0.547723, above the
    pooled one by more than 1.540 (K = 5): the check fails and the spread of runs is the band.
    Its bound is 0.547723 x sqrt(4 / 0.7107) = 0.547723 x 2.3724 = 1.2994."""
    build_world(template_vault, SHARED_SHOCK)

    band = band_of(adopt(template_vault))

    assert band.spread == pytest.approx(0.5477226, rel=1e-6)
    assert band.spread_upper == pytest.approx(1.2994, rel=1e-3)


# --- the baseline ----------------------------------------------------------------------


def test_mean_sets_the_baseline_to_the_mean_of_the_scalars_at_their_commit(world: Path) -> None:
    """Scalars: 1, 2/3, 2/3, 1, 1; mean (3 + 4/3) / 5 = 13/15 = 0.866667."""
    baseline = adopt(world).baseline

    assert baseline is not None
    assert baseline.scalar == pytest.approx(13 / 15)
    assert baseline.baseline_runs == 5
    assert baseline.baseline_corpus_ref == COMMIT != MAIN_STATE["baseline_corpus_ref"]
    assert baseline.measurement_ids == (FIRST_ID, SECOND_ID)
    assert (baseline.harness_version, baseline.judge_samples) == (HARNESS, JUDGE)
    assert baseline.canary_manifest_sha == in_force_sha(world)


def test_the_state_file_holds_what_the_call_returns(world: Path) -> None:
    assert not (world / STATE_PATH).exists()
    state = adopt(world)
    assert stored(world) == state


def test_keep_leaves_the_stored_baseline_and_changes_the_band_and_its_multiples(
    world: Path,
) -> None:
    first = adopt(world, multiples={"better": 1.5})

    kept = adopt(world, baseline_from="keep", multiples={"alarm": 4.0}, now=LATER)

    assert kept.baseline == first.baseline
    multiples = band_of(kept).multiples
    assert (multiples.better, multiples.worse, multiples.alarm) == (1.5, 2.0, 4.0)
    assert band_of(kept).adopted_at == LATER


# --- what the commit is ----------------------------------------------------------------


def test_an_adoption_is_one_band_adopt_commit_of_the_state_file_and_the_log(world: Path) -> None:
    head = git_head_sha(world)

    adopt(world)

    assert run_git(world, "rev-list", "--count", f"{head}..HEAD").strip() == "1"
    trailer = run_git(world, "log", "-1", "--format=%(trailers:key=Knotica-Operation,valueonly)")
    assert trailer.strip() == "band-adopt"
    changed = run_git(world, "show", "--name-only", "--format=", "HEAD").split()
    assert sorted(changed) == sorted([STATE_PATH, "log.md"])
    assert git_status_porcelain(world) == ""


def test_the_main_band_baseline_and_loop_state_are_byte_for_byte_what_they_were(
    world: Path,
) -> None:
    path = world / loop_state_path(TOPIC)
    before = path.read_bytes()

    adopt(world)

    assert path.read_bytes() == before


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_principal_that_is_not_a_person_is_refused_by_the_writer_whatever_path_reached_it(
    world: Path, kind: PrincipalKind
) -> None:
    before = snapshot(world)

    with pytest.raises(KnoticaError) as refused:
        adopt(world, principal=Principal(kind, "somebody", "mcp"))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert "band-adopt" in str(refused.value)
    assert snapshot(world) == before
    assert not (world / STATE_PATH).exists()


# --- taking the band out of use ----------------------------------------------------------


def test_none_takes_the_band_out_of_use_and_leaves_the_baseline(world: Path) -> None:
    adopted = adopt(world)
    before = json.loads((world / STATE_PATH).read_text("utf-8"))
    assert before["band"] is not None and before["baseline"] is not None

    off = adopt(world, ids=("none",), baseline_from="keep", now=LATER)

    after = json.loads((world / STATE_PATH).read_text("utf-8"))
    assert after["band"] is None
    assert after["baseline"] == before["baseline"]
    assert (after["schema_version"], after["topic"]) == (before["schema_version"], TOPIC)
    assert off.band is None and off.baseline == adopted.baseline


# --- a stored state that cannot be read, and a seal that is broken -----------------------


def test_a_malformed_stored_state_is_read_as_none_and_replaced(world: Path) -> None:
    (world / STATE_PATH).write_text("not json at all", encoding="utf-8")
    settle(world)

    state = adopt(world)

    assert stored(world) == state


def test_a_canary_whose_seal_is_broken_adopts_on_the_set_its_manifest_names(
    template_vault: Path,
) -> None:
    build_world(template_vault)
    body = template_vault / TOPIC / ".knotica/canary/canary.jsonl"
    body.write_text(body.read_text("utf-8") + "\n", encoding="utf-8")
    settle(template_vault)

    band = band_of(adopt(template_vault))

    assert band.canary_manifest_sha == in_force_sha(template_vault)


# --- every refusal, in the existing grammar, writing nothing -----------------------------

FIX = "Nothing was written; correct the request and put the measurements into use again."


def test_a_refusal_is_the_adoptions_sentence_and_its_closing_fix(world: Path) -> None:
    refused = refusal(world, ids=())

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert refused.message == "adopt_band failed because no measurement was named."
    assert refused.fix == FIX


def test_a_topic_that_does_not_exist_is_refused_as_such(world: Path) -> None:
    before = snapshot(world)

    with pytest.raises(KnoticaError) as refused:
        adopt(world, topic="no-such-topic")

    assert refused.value.code is ErrorCode.TOPIC_NOT_FOUND
    assert snapshot(world) == before


def test_an_invalid_topic_is_refused_without_the_validators_words(world: Path) -> None:
    refused = refusal(world, topic="../up")

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert "bare top-level" not in str(refused)


@pytest.mark.parametrize(
    ("ids", "words"),
    [
        ((FIRST_ID, FIRST_ID), "name one measurement twice"),
        ((FIRST_ID, THIRD_ID), f"'{THIRD_ID}' names no canary measurement of topic '{TOPIC}'"),
        (("../loop-state",), f"'../loop-state' names no canary measurement of topic '{TOPIC}'"),
        (
            ("none", FIRST_ID),
            "'none' takes the band out of use and names no measurement besides it",
        ),
        (("none",), f"topic '{TOPIC}' has no band to take out of use"),
    ],
    ids=["twice", "absent", "not-a-file-name", "none-with-an-id", "none-with-no-band"],
)
def test_the_ids_that_cannot_be_put_into_use(world: Path, ids: tuple[str, ...], words: str) -> None:
    refused = refusal(world, ids=ids, baseline_from="keep")

    assert words in refused.message
    assert refused.code is ErrorCode.INVALID_ARGUMENT


def test_none_takes_no_mean_and_no_multiple(world: Path) -> None:
    assert "cannot take baseline_from 'mean'" in refusal(world, ids=("none",)).message
    assert (
        "so it takes none"
        in refusal(world, ids=("none",), baseline_from="keep", multiples={"alarm": 4.0}).message
    )


def test_a_main_measurements_id_names_no_canary_measurement(world: Path) -> None:
    noise = world / NOISE_FOLDER
    noise.mkdir(parents=True, exist_ok=True)
    (noise / f"{THIRD_ID}.json").write_text("{}", encoding="utf-8")
    settle(world)

    assert (
        f"'{THIRD_ID}' names no canary measurement"
        in refusal(world, ids=(FIRST_ID, THIRD_ID)).message
    )


def test_a_record_that_names_another_id_is_not_the_measurement_asked_for(world: Path) -> None:
    path = world / TOPIC / ".knotica/canary/measurements"
    (path / f"{THIRD_ID}.json").write_text((path / f"{FIRST_ID}.json").read_text("utf-8"), "utf-8")
    settle(world)

    assert (
        f"'{THIRD_ID}' names no canary measurement"
        in refusal(world, ids=(THIRD_ID, SECOND_ID)).message
    )


def test_a_record_that_cannot_be_parsed_is_said_unreadable_and_never_why(world: Path) -> None:
    path = world / TOPIC / ".knotica/canary/measurements" / f"{SECOND_ID}.json"
    path.write_text('{"measurement_id": "' + MARKER + '"', encoding="utf-8")
    settle(world)

    refused = refusal(world)

    assert refused.message == (
        f"adopt_band failed because the record of measurement '{SECOND_ID}' is unreadable."
    )
    assert MARKER not in str(refused) + refused.fix


class _FailingStore(LocalFSStore):
    """A store whose read of one file raises with a marker in the message."""

    def __init__(self, root: Path, failing: str) -> None:
        super().__init__(root)
        self._failing = failing

    def read_text(self, path: Any) -> str:
        if str(path).endswith(self._failing):
            raise OSError(f"{MARKER} at /somewhere/a/person/did/not/type")
        return super().read_text(path)


@pytest.mark.parametrize("failing", [f"{FIRST_ID}.json", "state.json"])
def test_a_store_that_raises_leaves_its_message_in_no_refusal(world: Path, failing: str) -> None:
    (world / STATE_PATH).write_text(
        adopt(world).model_dump_json(), encoding="utf-8"
    )  # a stored state to fail on
    settle(world)
    before = snapshot(world)

    with pytest.raises(KnoticaError) as refused:
        adopt_canary_band(
            _FailingStore(world, failing),
            world,
            topic=TOPIC,
            ids=(FIRST_ID, SECOND_ID),
            baseline_from="mean",
            multiples={},
            principal=PERSON,
            now=NOW,
        )

    assert "unreadable" in refused.value.message
    assert MARKER not in refused.value.message + refused.value.fix
    assert "/somewhere" not in refused.value.message + refused.value.fix
    assert snapshot(world) == before


def test_measurements_taken_at_different_commits_name_both_and_the_way_out(
    template_vault: Path,
) -> None:
    build_world(template_vault, second={"corpus_ref": OTHER_COMMIT})

    # Named newest first: the way out still names the older measurement's commit.
    refused = refusal(template_vault, ids=(SECOND_ID, FIRST_ID))

    assert f"differ in corpus_ref ({COMMIT}, {OTHER_COMMIT})" in refused.message
    assert "improve eval --canary --repeats K --ref " + "1" * 40 in refused.message


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"harness_version": "canary-h-2"}, "harness_version"),
        ({"judge_samples": 5}, "judge_samples"),
        ({"canary_manifest_sha": "9" * 64}, "canary_manifest_sha"),
    ],
)
def test_measurements_that_differ_in_the_instrument_or_the_set_are_refused_by_field(
    template_vault: Path, change: dict[str, Any], field: str
) -> None:
    build_world(template_vault, second=change)

    refused = refusal(template_vault)

    assert refused.message == f"adopt_band failed because the measurements differ in {field}."


def test_measurements_on_a_set_that_is_not_in_force_are_refused(template_vault: Path) -> None:
    other = {"canary_manifest_sha": "9" * 64}
    build_world(template_vault, first=other, second=other)

    refused = refusal(template_vault)

    assert refused.message == (
        "adopt_band failed because the measurements were taken on a canary set that is not "
        f"the one in force for topic '{TOPIC}'."
    )


def test_a_topic_with_no_readable_canary_has_no_set_in_force(template_vault: Path) -> None:
    build_world(template_vault)
    (template_vault / TOPIC / ".knotica/canary/MANIFEST.json").unlink()
    settle(template_vault)

    assert "not the one in force" in refusal(template_vault).message


def test_fewer_than_five_kept_repeats_are_refused(template_vault: Path) -> None:
    build_world(template_vault)

    refused = refusal(template_vault, ids=(FIRST_ID,))

    assert refused.message == (
        "adopt_band failed because the measurements hold 3 repeats in all, fewer than the 5 a "
        "band rests on."
    )


def test_a_pooled_spread_of_zero_is_refused(template_vault: Path) -> None:
    build_world(template_vault, ((1.0,) * 5, (0.5,) * 5, (0.8,) * 5))

    refused = refusal(template_vault)

    assert "the pooled spread is zero" in refused.message


def test_a_multiple_outside_zero_to_ten_is_refused_naming_the_range(world: Path) -> None:
    refused = refusal(world, multiples={"alarm": 11.0})

    assert "a multiple must be a number from 0 to 10, got {'alarm': 11.0}" in refused.message


def test_keep_with_no_baseline_is_refused(world: Path) -> None:
    refused = refusal(world, baseline_from="keep")

    assert "has no baseline to keep" in refused.message
    assert f"topic '{TOPIC}'" in refused.message


@pytest.mark.parametrize(
    "baseline_change",
    [{"harness_version": "canary-h-0"}, {"judge_samples": 1}, {"canary_manifest_sha": "8" * 64}],
)
def test_keep_with_a_baseline_on_another_set_or_instrument_is_refused(
    world: Path, baseline_change: dict[str, Any]
) -> None:
    state = adopt(world)
    assert state.baseline is not None
    other = state.model_copy(update={"baseline": state.baseline.model_copy(update=baseline_change)})
    (world / STATE_PATH).write_text(other.model_dump_json(), encoding="utf-8")
    settle(world)

    refused = refusal(world, baseline_from="keep", now=LATER)

    assert "the canary's baseline" in refused.message
    assert "another set or instrument" in refused.message


def test_different_instruments_are_refused_before_a_multiple_is_looked_at(
    template_vault: Path,
) -> None:
    build_world(template_vault, second={"harness_version": "canary-h-2"})

    refused = refusal(template_vault, multiples={"alarm": 11.0})

    assert "differ in harness_version" in refused.message


def test_a_set_not_in_force_is_refused_before_too_few_repeats(template_vault: Path) -> None:
    other = {"canary_manifest_sha": "9" * 64}
    build_world(template_vault, first=other, second=other)

    refused = refusal(template_vault, ids=(FIRST_ID,))

    assert "not the one in force" in refused.message


def test_too_few_repeats_are_refused_before_a_multiple_is_looked_at(world: Path) -> None:
    refused = refusal(world, ids=(FIRST_ID,), multiples={"alarm": 11.0})

    assert "fewer than the 5" in refused.message


def test_a_bad_multiple_is_refused_before_keep_looks_for_a_baseline(world: Path) -> None:
    refused = refusal(world, baseline_from="keep", multiples={"alarm": 11.0})

    assert "a multiple must be" in refused.message


# The 95th percentile of 2,000 draws over ``VARIED``, seeded from the SHA-256 of the two ids
# above joined by a newline, as the first adoption of the test that pins it computed it.
PINNED_UPPER = 0.06072478900745561
