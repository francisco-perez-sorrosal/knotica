"""Planning a canary look or measurement (``knotica.evals.canary.look_plan``).

The plan decides, before one request is made, where a look is taken, against what, at what
cost, and whether it is refused. The owner pays for the run, so the estimate is a ceiling:
an amount below it is refused, and a model without a price is refused before the amount
is compared. Every case runs on a real temporary vault with git and no model client, since
a plan has none to call. Every question, record and amount is invented, and each expected
amount is worked out below from the tokens and the price table, never by calling the code.
"""

import ast
import inspect
import json
import math
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.loop_state import LoopState
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.records.canary import LookModels, ModelTokens
from knotica.core.vault_layout import CANARY_DIR
from knotica.core.vcs import VaultVcs
from knotica.evals.canary import look_plan
from knotica.evals.canary.generate import UnknownRefError
from knotica.evals.canary.look_plan import (
    BelowEstimate,
    BranchNotDefault,
    CanaryUnloadable,
    CommitOffLine,
    Confirmed,
    LookPlan,
    MeasurementPlan,
    NoFrozenCanary,
    PlanRefusal,
    Previewed,
    RecordsMissing,
    Unpriced,
    decide_start,
    paired_generation,
    plan_look,
    plan_measurement,
)
from knotica.evals.canary.seal import OtherSet, UnloadableReason
from knotica.evals.config import DEFAULT_CONFIG, JUDGE_SNAPSHOT, WORKER_SNAPSHOT
from knotica.evals.harness.accounting import price_of
from knotica.store import LocalFSStore
from support.vault import git_head_sha, git_status_porcelain, run_git
from test_canary_in_force import a_question, qa_line, write_canary
from test_canary_measurement_record import measurement
from test_canary_records import reading

TOPIC = "memory-core"
INSTRUMENT = "instrument-now"
OTHER_INSTRUMENT = "instrument-then"
UNPRICED = "a-model-the-price-table-lacks"
QUESTIONS = tuple(a_question(number) for number in range(1, 4))
KEYS = tuple(question.citation_key for question in QUESTIONS)
SOURCES = f"sources/{TOPIC}"
CONFIG = DEFAULT_CONFIG.with_overrides(max_usd=8.0)
MODELS = LookModels(judge=JUDGE_SNAPSHOT, worker=WORKER_SNAPSHOT)
MANIFEST_REF = f"{TOPIC}/.knotica/eval-runs/gen-3/manifest.json"
METRICS = f"{TOPIC}/.knotica/metrics.jsonl"
LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"

# What one look costs, worked from first principles at the price table's rates (pinned just
# below, so a change of rates fails there and not here). The judge billed 1,000,000 tokens
# in and 100,000 out: 1.0 * $2 + 0.1 * $10 = $3.00. The answerer billed 2,000,000 in and
# 50,000 out: 2.0 * $1 + 0.05 * $5 = $2.25. One look is $5.25.
LOOK_TOKENS = tuple(
    sorted(
        (
            ModelTokens(model=JUDGE_SNAPSHOT, input_tokens=1_000_000, output_tokens=100_000),
            ModelTokens(model=WORKER_SNAPSHOT, input_tokens=2_000_000, output_tokens=50_000),
        ),
        key=lambda entry: entry.model,
    )
)
ONE_LOOK_USD = 5.25
# A main evaluation of 12 examples billed the judge 500,000 in and 50,000 out (0.5 * $2 +
# 0.05 * $10 = $1.50) and the answerer 1,000,000 in and 100,000 out (1.0 * $1 + 0.1 * $5 =
# $1.50): $3.00 for 12 questions, so $0.75 for the canary's 3.
EVALUATION_TOKENS = {
    JUDGE_SNAPSHOT: {"input_tokens": 500_000, "output_tokens": 50_000},
    WORKER_SNAPSHOT: {"input_tokens": 1_000_000, "output_tokens": 100_000},
}
EVALUATION_QUESTIONS = 12
SCALED_USD = 0.75
CEILING_USD = 8.0


def test_the_price_table_holds_the_rates_the_expected_amounts_were_worked_from() -> None:
    assert price_of(JUDGE_SNAPSHOT) == (2.0, 10.0)
    assert price_of(WORKER_SNAPSHOT) == (1.0, 5.0)


def commit_all(root: Path, message: str) -> str:
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", message)
    return git_head_sha(root)


def store_sources(root: Path, keys: tuple[str, ...]) -> None:
    for key in keys:
        path = root / SOURCES / f"{key}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {key}\n\nProse of {key}.\n", encoding="utf-8")


@dataclass(frozen=True)
class World:
    """Main holds four commits; a side branch forked at the first lacks every record.

    ``bare`` holds no source record, ``partial`` two of the three, ``whole`` all three and
    ``head`` is the merge that brought the side branch in, so ``side`` is reachable only
    through the merge's second parent.
    """

    root: Path
    vcs: VaultVcs
    store: LocalFSStore
    bare: str
    partial: str
    whole: str
    side: str
    head: str
    set_sha: str


@pytest.fixture
def world(tmp_path: Path) -> World:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    write_canary(root, QUESTIONS, topic=TOPIC)
    bare = commit_all(root, "freeze the canary")
    run_git(root, "checkout", "-q", "-b", "side")
    (root / "side-notes.md").write_text("a side note\n", encoding="utf-8")
    side = commit_all(root, "a side branch")
    run_git(root, "checkout", "-q", "main")
    store_sources(root, KEYS[:2])
    partial = commit_all(root, "store two records")
    store_sources(root, KEYS[2:])
    whole = commit_all(root, "store the third record")
    run_git(root, "merge", "-q", "--no-ff", "-m", "merge the side branch", "side")
    head = git_head_sha(root)
    set_sha = json.loads((root / TOPIC / ".knotica" / CANARY_DIR / "MANIFEST.json").read_text())[
        "sha256"
    ]
    return World(
        root, VaultVcs(root), LocalFSStore(root), bare, partial, whole, side, head, set_sha
    )


def look(world: World, **kwargs: Any) -> LookPlan | Any:
    arguments: dict[str, Any] = {"ref": None, "config": CONFIG, "instrument": INSTRUMENT}
    return plan_look(world.vcs, world.store, topic=TOPIC, **{**arguments, **kwargs})


def measure(world: World, repeats: int = 4, **kwargs: Any) -> MeasurementPlan | Any:
    arguments: dict[str, Any] = {"ref": None, "config": CONFIG, "instrument": INSTRUMENT}
    return plan_measurement(
        world.vcs, world.store, topic=TOPIC, repeats=repeats, **{**arguments, **kwargs}
    )


def looked(world: World, **kwargs: Any) -> LookPlan:
    result = look(world, **kwargs)
    assert isinstance(result, LookPlan), result
    return result


def measured(world: World, repeats: int = 4, **kwargs: Any) -> MeasurementPlan:
    result = measure(world, repeats, **kwargs)
    assert isinstance(result, MeasurementPlan), result
    return result


# --- What the plan reads: the vault's history, written by hand -----------------------------


def metrics_record(
    generation: int,
    commit: str,
    *,
    harness_version: str = INSTRUMENT,
    n_examples: int = EVALUATION_QUESTIONS,
    artifact_ref: str | None = None,
) -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-01T10:00:00+00:00",
        generation=generation,
        harness_version=harness_version,
        scalar=0.8,
        components=MetricsComponents(
            qa_accuracy=0.8, citation_validity=0.8, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=n_examples,
        corpus_ref=f"git:{commit}",
        artifact_ref=artifact_ref,
    )


def put(world: World, path: str, text: str) -> None:
    target = world.root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def keep_history(world: World, *records: MetricsRecord) -> None:
    put(world, METRICS, "".join(record.to_json_line() + "\n" for record in records))


def keep_evaluation_manifest(
    world: World, *, judge: str = JUDGE_SNAPSHOT, worker: str = WORKER_SNAPSHOT
) -> None:
    usage = {"by_snapshot": EVALUATION_TOKENS}
    manifest = {"judge": {"snapshot": judge}, "worker": {"snapshot": worker}, "token_usage": usage}
    put(world, MANIFEST_REF, json.dumps(manifest))


def keep_baseline(world: World, *, commit: str | None, scalar: float | None = 0.8) -> None:
    corpus_ref = None if commit is None else f"git:{commit}"
    state = LoopState(topic=TOPIC, baseline_scalar=scalar, baseline_corpus_ref=corpus_ref)
    put(world, LOOP_STATE, state.model_dump_json())


def of_this_canary(world: World, tokens: tuple[ModelTokens, ...], changes: dict[str, Any]) -> Any:
    return {
        "topic": TOPIC,
        "canary_manifest_sha": world.set_sha,
        "models": MODELS,
        "tokens": tokens,
        **changes,
    }


def keep_reading(world: World, reading_id: str, **changes: Any) -> None:
    record = reading(reading_id=reading_id, **of_this_canary(world, LOOK_TOKENS, changes))
    put(world, record.record_path, record.to_json())


def keep_measurement(world: World, measurement_id: str, **changes: Any) -> None:
    """Three kept repeats, so the tokens held are three looks' worth."""
    three = tuple(
        replace(entry, input_tokens=entry.input_tokens * 3, output_tokens=entry.output_tokens * 3)
        for entry in LOOK_TOKENS
    )
    record = measurement(measurement_id=measurement_id, **of_this_canary(world, three, changes))
    put(world, record.record_path, record.to_json())


# --- Where a look is taken ---------------------------------------------------------------


def test_with_no_ref_and_no_history_a_look_and_a_measurement_are_taken_at_the_head(
    world: World,
) -> None:
    plan = looked(world)

    assert measured(world).commit == plan.commit == world.head
    assert plan.corpus_ref == f"git:{world.head}"
    assert (plan.topic, plan.questions, plan.looks) == (TOPIC, len(QUESTIONS), 0)
    assert plan.canary_manifest_sha == world.set_sha


def test_a_ref_names_the_commit_whatever_the_history_says(world: World) -> None:
    keep_history(world, metrics_record(1, world.partial))
    keep_baseline(world, commit=world.bare)

    assert looked(world, ref=world.whole).commit == world.whole
    assert measured(world, ref=world.whole).commit == world.whole


def test_a_ref_may_be_a_branch_or_a_tag_and_means_its_commit(world: World) -> None:
    run_git(world.root, "tag", "-a", "-m", "the partial", "partial-tag", world.partial)

    assert looked(world, ref="partial-tag").commit == world.partial
    assert looked(world, ref="main").commit == world.head


def test_a_look_defaults_to_the_commit_of_the_newest_main_reading_on_the_instrument_in_use(
    world: World,
) -> None:
    keep_history(
        world,
        metrics_record(1, world.bare),
        metrics_record(2, world.whole),
        metrics_record(3, world.partial, harness_version=OTHER_INSTRUMENT),
        metrics_record(4, world.bare, harness_version="naive-cold-start", n_examples=0),
    )

    assert looked(world).commit == world.whole


def test_a_measurement_defaults_to_the_commit_the_stored_main_baseline_records(
    world: World,
) -> None:
    keep_history(world, metrics_record(1, world.partial))
    keep_baseline(world, commit=world.whole)

    assert measured(world).commit == world.whole
    assert looked(world).commit == world.partial


@pytest.mark.parametrize("baseline", [{"commit": None}, {"commit": "partial", "scalar": None}])
def test_a_baseline_that_records_no_commit_or_no_value_leaves_the_evaluations_default(
    world: World, baseline: dict[str, Any]
) -> None:
    keep_history(world, metrics_record(1, world.whole))
    commit = None if baseline["commit"] is None else world.partial
    keep_baseline(world, commit=commit, scalar=baseline.get("scalar", 0.8))

    assert measured(world).commit == world.whole


def test_a_baseline_whose_commit_is_not_a_commit_id_is_not_handed_to_git(world: World) -> None:
    keep_history(world, metrics_record(1, world.whole))
    state = LoopState(topic=TOPIC, baseline_scalar=0.8, baseline_corpus_ref="git:--output=x")
    put(world, LOOP_STATE, state.model_dump_json())

    assert measured(world).commit == world.whole


def test_a_default_commit_that_the_vault_no_longer_holds_is_off_the_line(world: World) -> None:
    gone = "9" * 40
    keep_history(world, metrics_record(1, gone))

    assert look(world) == CommitOffLine(commit=gone, default="main")


@pytest.mark.parametrize("ref", ["no-such-ref", "--output=elsewhere", "HEAD^{tree}", "main..side"])
def test_a_ref_that_names_no_single_commit_is_not_a_plan_and_not_a_refusal(
    world: World, ref: str
) -> None:
    with pytest.raises(UnknownRefError):
        look(world, ref=ref)
    with pytest.raises(UnknownRefError):
        measure(world, ref=ref)


@pytest.mark.parametrize("name", ["bare", "partial", "whole", "head"])
def test_a_commit_on_the_first_parent_line_is_accepted_wherever_it_lies(
    world: World, name: str
) -> None:
    commit = getattr(world, name)

    assert looked(world, ref=commit).commit == commit


# --- The canary in force ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("damaged", "text", "reason"),
    [
        ("MANIFEST.json", "{not json", UnloadableReason.MANIFEST),
        ("canary.jsonl", "{}\n", UnloadableReason.SEAL),
    ],
)
def test_a_canary_whose_manifest_or_seal_is_damaged_is_unloadable_for_that_reason(
    world: World, damaged: str, text: str, reason: UnloadableReason
) -> None:
    (world.root / TOPIC / ".knotica" / CANARY_DIR / damaged).write_text(text)

    expected = CanaryUnloadable(reason=reason, other_set=None, count=None)
    assert look(world) == expected
    assert measure(world) == expected


def test_a_canary_that_equals_another_set_is_unloadable_naming_the_set_and_a_count(
    world: World,
) -> None:
    trainset = world.root / TOPIC / ".knotica" / "datasets" / "qa.jsonl"
    trainset.parent.mkdir(parents=True, exist_ok=True)
    trainset.write_text(qa_line(QUESTIONS[0].question) + qa_line(QUESTIONS[1].question))

    expected = CanaryUnloadable(
        reason=UnloadableReason.EQUAL_TEXT, other_set=OtherSet.TRAINSET, count=2
    )
    assert look(world) == expected


# --- A model without a price --------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "named"),
    [
        ({"judge_snapshot": UNPRICED}, (UNPRICED,)),
        ({"worker_snapshot": UNPRICED}, (UNPRICED,)),
        (
            {"judge_snapshot": UNPRICED, "worker_snapshot": "another-unpriced-model"},
            (UNPRICED, "another-unpriced-model"),
        ),
        ({"judge_snapshot": UNPRICED, "worker_snapshot": UNPRICED}, (UNPRICED,)),
    ],
)
def test_a_configured_model_without_a_price_is_refused_naming_each_once(
    world: World, overrides: dict[str, str], named: tuple[str, ...]
) -> None:
    config = CONFIG.with_overrides(**overrides)  # type: ignore[arg-type]

    assert look(world, config=config) == Unpriced(models=named)
    assert measure(world, config=config) == Unpriced(models=named)


# --- Source records at the commit ---------------------------------------------------------


@pytest.mark.parametrize(("name", "missing"), [("bare", 3), ("partial", 1)])
def test_a_measurement_at_a_commit_lacking_records_says_how_many_and_never_which(
    world: World, name: str, missing: int
) -> None:
    commit = getattr(world, name)

    assert measure(world, ref=commit) == RecordsMissing(commit=commit, missing=missing, size=3)


def test_an_evaluation_is_not_refused_at_a_commit_lacking_records(world: World) -> None:
    assert looked(world, ref=world.bare).commit == world.bare


# --- The order of the refusals ------------------------------------------------------------

RUNGS = ["no-canary", "unloadable", "branch", "off-line", "unpriced", "missing", "below"]
LADDER = [
    (act, rung)
    for act in ("evaluation", "measurement")
    for rung in RUNGS
    if (act, rung) != ("evaluation", "missing")  # an evaluation is never refused for records
]
CONFIRMED_BELOW = 0.01
REPEATS = 4


def hold_from(world: World, rung: str) -> dict[str, Any]:
    """Make every refusal from ``rung`` down hold at once; return the act's keyword arguments."""
    holding = RUNGS[RUNGS.index(rung) :]
    folder = world.root / TOPIC / ".knotica" / CANARY_DIR
    if "no-canary" in holding:
        shutil.rmtree(folder)
    elif "unloadable" in holding:
        (folder / "MANIFEST.json").write_text("{not json")
    if "branch" in holding:
        run_git(world.root, "checkout", "-q", "side")
    config = CONFIG.with_overrides(judge_snapshot=UNPRICED) if "unpriced" in holding else CONFIG
    ref = world.bare if "missing" in holding else world.whole
    return {"ref": world.side if "off-line" in holding else ref, "config": config}


def refusal_of(world: World, act: str, arguments: dict[str, Any]) -> Any:
    plan = look(world, **arguments) if act == "evaluation" else measure(world, **arguments)
    return plan if isinstance(plan, PlanRefusal) else decide_start(plan, CONFIRMED_BELOW)


def expected_refusal(world: World, act: str, rung: str) -> Any:
    estimate = CEILING_USD * (REPEATS if act == "measurement" else 1)
    return {
        "no-canary": NoFrozenCanary(),
        "unloadable": CanaryUnloadable(
            reason=UnloadableReason.MANIFEST, other_set=None, count=None
        ),
        "branch": BranchNotDefault(branch="side", default="main"),
        "off-line": CommitOffLine(commit=world.side, default="main"),
        "unpriced": Unpriced(models=(UNPRICED,)),
        "missing": RecordsMissing(commit=world.bare, missing=3, size=3),
        "below": BelowEstimate(confirmed=CONFIRMED_BELOW, estimate=estimate),
    }[rung]


@pytest.mark.parametrize(("act", "rung"), LADDER)
def test_the_refusals_come_in_the_one_order_whatever_else_also_holds(
    world: World, act: str, rung: str
) -> None:
    refused = refusal_of(world, act, hold_from(world, rung))

    assert refused == expected_refusal(world, act, rung)


# --- The pairing --------------------------------------------------------------------------


def test_a_look_is_paired_with_the_newest_main_reading_at_its_commit_and_instrument(
    world: World,
) -> None:
    keep_history(
        world,
        metrics_record(1, world.whole),
        metrics_record(2, world.whole),
        metrics_record(3, world.whole, harness_version=OTHER_INSTRUMENT),
        metrics_record(4, world.partial),
        metrics_record(5, world.whole, harness_version="naive-cold-start", n_examples=0),
    )

    assert looked(world, ref=world.whole).paired == 2
    assert looked(world, ref=world.partial).paired == 4


def test_a_look_where_no_main_reading_stands_is_unpaired(world: World) -> None:
    keep_history(world, metrics_record(1, world.whole, harness_version=OTHER_INSTRUMENT))

    assert looked(world, ref=world.whole).paired is None
    assert looked(world, ref=world.bare).paired is None


def test_pairing_is_one_function_over_the_records_the_act_will_read_again() -> None:
    records = [metrics_record(5, "a" * 40), metrics_record(7, "a" * 40)]

    assert paired_generation(records, "a" * 40, INSTRUMENT) == 7
    assert paired_generation(records, "b" * 40, INSTRUMENT) is None
    assert paired_generation(records, "a" * 40, OTHER_INSTRUMENT) is None


# --- The looks taken ----------------------------------------------------------------------


def test_every_look_of_the_set_in_force_is_counted_and_no_other(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001", look=1)
    keep_reading(world, "20261202T090000Z-00000002", look=2, canary_manifest_sha="1" * 64)
    keep_measurement(world, "20261203T090000Z-00000003")

    assert looked(world).looks == 4
    assert measured(world).looks == 4


# --- The estimate --------------------------------------------------------------------------


def test_with_nothing_to_estimate_from_the_estimate_is_the_per_run_ceiling(world: World) -> None:
    plan = looked(world)

    assert (plan.estimated_usd, plan.estimate.basis) == (CEILING_USD, "ceiling")
    assert (plan.max_usd, plan.max_total_tokens) == (CEILING_USD, CONFIG.max_total_tokens)


def test_a_measurement_estimates_the_ceiling_once_per_repeat(world: World) -> None:
    plan = measured(world, 4)

    assert (plan.estimated_usd, plan.estimate.basis) == (4 * CEILING_USD, "ceiling")
    assert (plan.repeats_asked, plan.estimate.per_look_usd) == (4, CEILING_USD)


def test_the_last_canary_look_is_repriced_at_todays_rates_not_the_cost_it_recorded(
    world: World,
) -> None:
    keep_reading(world, "20261201T090000Z-00000001", cost_usd=0.42)

    plan = looked(world)

    assert (plan.estimated_usd, plan.estimate.basis) == (ONE_LOOK_USD, "last-canary")
    assert measured(world, 4).estimated_usd == 4 * ONE_LOOK_USD


def test_a_kept_repeat_of_a_measurement_stands_for_its_share_of_the_tokens(
    world: World,
) -> None:
    keep_measurement(world, "20261201T090000Z-00000001")

    plan = looked(world)

    assert (plan.estimated_usd, plan.estimate.basis) == (ONE_LOOK_USD, "last-canary")


def test_the_newest_scored_look_is_the_one_estimated_from(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001", tokens=LOOK_TOKENS[:1])
    keep_reading(world, "20261202T090000Z-00000002")

    assert looked(world).estimated_usd == ONE_LOOK_USD


OTHER_LOOKS = {
    "another judge": {"models": LookModels(judge="some-other-judge", worker=WORKER_SNAPSHOT)},
    "another set": {"canary_manifest_sha": "1" * 64},
    "a model without a price": {
        "tokens": (ModelTokens(model=UNPRICED, input_tokens=10, output_tokens=10),)
    },
}


@pytest.mark.parametrize("other", OTHER_LOOKS)
def test_a_look_that_is_not_this_sets_on_these_models_is_not_estimated_from(
    world: World, other: str
) -> None:
    keep_reading(world, "20261201T090000Z-00000001", **OTHER_LOOKS[other])

    assert looked(world).estimate.basis == "ceiling"


def test_with_no_canary_look_the_last_main_evaluation_is_scaled_by_the_canarys_size(
    world: World,
) -> None:
    keep_evaluation_manifest(world)
    keep_history(world, metrics_record(3, world.whole, artifact_ref=MANIFEST_REF))

    plan = looked(world)

    assert (plan.estimated_usd, plan.estimate.basis) == (SCALED_USD, "last-evaluation-scaled")
    assert measured(world, 4).estimated_usd == 4 * SCALED_USD


def test_a_canary_look_is_preferred_to_a_main_evaluation(world: World) -> None:
    keep_evaluation_manifest(world)
    keep_history(world, metrics_record(3, world.whole, artifact_ref=MANIFEST_REF))
    keep_reading(world, "20261201T090000Z-00000001")

    assert looked(world).estimate.basis == "last-canary"


def test_a_main_evaluation_on_other_models_is_not_scaled_from(world: World) -> None:
    keep_evaluation_manifest(world, judge="some-other-judge")
    keep_history(world, metrics_record(3, world.whole, artifact_ref=MANIFEST_REF))

    assert looked(world).estimate.basis == "ceiling"


@pytest.mark.parametrize("artifact_ref", [None, "baseline-probe:cold-start", MANIFEST_REF])
def test_a_main_record_with_no_usable_manifest_leaves_the_ceiling(
    world: World, artifact_ref: str | None
) -> None:
    keep_history(world, metrics_record(3, world.whole, artifact_ref=artifact_ref))

    assert looked(world).estimate.basis == "ceiling"


# --- The confirmed amount ------------------------------------------------------------------


def test_without_an_amount_a_plan_is_previewed_and_nothing_is_confirmed(world: World) -> None:
    plan = looked(world)

    assert decide_start(plan, None) == Previewed(plan)


def test_an_amount_equal_to_the_printed_estimate_is_accepted(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    plan = looked(world)

    assert decide_start(plan, ONE_LOOK_USD) == Confirmed(plan=plan, confirmed_usd=ONE_LOOK_USD)


def test_an_amount_one_step_below_the_estimate_is_refused_naming_both(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    plan = looked(world)
    below = math.nextafter(ONE_LOOK_USD, 0.0)

    assert decide_start(plan, below) == BelowEstimate(confirmed=below, estimate=ONE_LOOK_USD)
    assert decide_start(plan, 0.0) == BelowEstimate(confirmed=0.0, estimate=ONE_LOOK_USD)


def test_a_measurement_is_confirmed_against_the_whole_runs_estimate(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    plan = measured(world, 4)

    assert isinstance(decide_start(plan, 4 * ONE_LOOK_USD), Confirmed)
    assert isinstance(decide_start(plan, 3 * ONE_LOOK_USD), BelowEstimate)


def test_another_repeat_starts_only_while_its_estimate_would_stay_within_the_amount(
    world: World,
) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    confirmed = decide_start(measured(world, 4), 4 * ONE_LOOK_USD)
    assert isinstance(confirmed, Confirmed)

    assert confirmed.allows_another_repeat(0.0)
    assert confirmed.allows_another_repeat(3 * ONE_LOOK_USD)
    assert not confirmed.allows_another_repeat(3 * ONE_LOOK_USD + 0.01)
    assert not confirmed.allows_another_repeat(4 * ONE_LOOK_USD)


def test_a_confirmed_evaluation_allows_its_one_look_and_no_second(world: World) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    confirmed = decide_start(looked(world), ONE_LOOK_USD)
    assert isinstance(confirmed, Confirmed)

    assert confirmed.allows_another_repeat(0.0)
    assert not confirmed.allows_another_repeat(0.01)


@pytest.mark.parametrize("repeats", [0, 1])
def test_a_measurement_asks_for_at_least_two_repeats(world: World, repeats: int) -> None:
    with pytest.raises(ValueError, match="repeats"):
        measure(world, repeats)


# --- The plan imports and takes nothing a request needs ------------------------------------


@pytest.mark.parametrize("function", [plan_look, plan_measurement])
def test_a_plan_takes_no_client_so_it_can_make_no_request(function: Any) -> None:
    names = " ".join(inspect.signature(function).parameters)

    assert "client" not in names
    assert "llm" not in names


def imported_modules(path: str) -> set[str]:
    nodes = ast.walk(ast.parse(Path(path).read_text(encoding="utf-8")))
    plain = {alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names}
    nodes = ast.walk(ast.parse(Path(path).read_text(encoding="utf-8")))
    return plain | {n.module for n in nodes if isinstance(n, ast.ImportFrom) and n.module}


def test_the_plan_imports_no_model_sdk_no_dspy_and_no_output() -> None:
    imported = imported_modules(look_plan.__file__)
    forbidden = {"anthropic", "dspy", "knotica.evals.llm", "knotica.evals.canary.output"}

    assert not {name for name in imported if name.split(".")[0] in {"anthropic", "dspy"}}
    assert not imported & forbidden


# --- Every outcome: no request, nothing written, nothing of the canary's text -------------------


def without_canary(world: World) -> Callable[[], Any]:
    shutil.rmtree(world.root / TOPIC / ".knotica" / CANARY_DIR)
    return lambda: look(world)


def equal_to_the_trainset(world: World) -> Callable[[], Any]:
    trainset = world.root / TOPIC / ".knotica" / "datasets" / "qa.jsonl"
    trainset.parent.mkdir(parents=True, exist_ok=True)
    trainset.write_text(qa_line(QUESTIONS[0].question))
    return lambda: look(world)


def on_the_side_branch(world: World) -> Callable[[], Any]:
    run_git(world.root, "checkout", "-q", "side")
    return lambda: look(world)


def prepared(act: Callable[[World], Any]) -> Callable[[World], Callable[[], Any]]:
    return lambda world: lambda: act(world)


UNPRICED_CONFIG = CONFIG.with_overrides(judge_snapshot=UNPRICED)
OUTCOMES: dict[str, Callable[[World], Callable[[], Any]]] = {
    "no canary": without_canary,
    "an unloadable canary": equal_to_the_trainset,
    "another branch": on_the_side_branch,
    "a look's plan": prepared(lambda w: look(w)),
    "a measurement's plan": prepared(lambda w: measure(w)),
    "a preview": prepared(lambda w: decide_start(looked(w), None)),
    "a confirmation": prepared(lambda w: decide_start(looked(w), ONE_LOOK_USD * 2)),
    "an amount below the estimate": prepared(lambda w: decide_start(looked(w), CONFIRMED_BELOW)),
    "a commit off the line": prepared(lambda w: look(w, ref=w.side)),
    "an unpriced model": prepared(lambda w: look(w, config=UNPRICED_CONFIG)),
    "records missing": prepared(lambda w: measure(w, ref=w.partial)),
}


def canary_text() -> list[str]:
    return [
        text
        for question in QUESTIONS
        for text in (question.question, question.reference_answer, question.citation_key)
    ]


def snapshot(world: World) -> tuple[str, str, dict[str, bytes]]:
    files = {
        str(path.relative_to(world.root)): path.read_bytes()
        for path in sorted(world.root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(world.root).parts
    }
    return git_head_sha(world.root), git_status_porcelain(world.root), files


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_every_outcome_leaves_the_vault_and_its_history_as_they_were(
    world: World, outcome: str
) -> None:
    keep_reading(world, "20261201T090000Z-00000001")
    keep_history(world, metrics_record(1, world.whole))
    act = OUTCOMES[outcome](world)
    before = snapshot(world)

    act()

    assert snapshot(world) == before


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_no_outcome_holds_a_question_a_reference_answer_or_a_record_key(
    world: World, outcome: str
) -> None:
    result = OUTCOMES[outcome](world)()

    assert not [text for text in canary_text() if text in repr(result)]
