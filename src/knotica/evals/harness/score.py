"""Scoring a set of examples against a vault: the core of an evaluation, persisting nothing.

:func:`score_examples` is the step ``run_eval`` and a look share: build the baseline
program and the metric over a vault store, drive the examples through
``dspy.Evaluate``, refuse an instrument failure, enforce the spend ceilings, and
recover each example's two legs. What the result is *for* -- a scalar, a generation,
a record, a manifest -- stays with the caller.

:func:`score_set` is the look's entry: it clones the vault at a commit into a
temporary folder, scores there, and removes the folder on every exit it reaches
(a return, a raise, an interrupt). It reads no golden set and writes no metrics
line, manifest, ``eval.toml`` or cache file. The caller builds the runner and the
usage-accounting client and hands both in, so the client's totals are readable after
any exit -- a raised one included, which carries no usage of its own.
"""

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any

from knotica.core.vcs import VaultVcs
from knotica.evals.cache import ResponseCache
from knotica.evals.config import HarnessConfig
from knotica.evals.error_capture import OnOutcome
from knotica.evals.harness.accounting import UsageAccountingClient, _enforce_spend_ceilings
from knotica.evals.harness.evaluate import (
    _EvalTriple,
    _question_id_map,
    _reject_on_failures,
    _remap_scorer_outcome_by_question,
    _run_evaluate,
    _with_example_progress,
)
from knotica.evals.harness.scoring import _ExampleBreakdown, _per_example_breakdown
from knotica.evals.harness.scratch import new_scratch_directory
from knotica.evals.program import BaselineProgram
from knotica.evals.runner import BaselineRunner
from knotica.evals.scorer import build_metric
from knotica.store import LocalFSStore, VaultStore

#: Prefix of the temporary folder a look clones into (under the OS temp directory).
_SCORE_DIRNAME_PREFIX = "knotica-score-"
#: Name of the clone inside that folder.
_CLONE_DIRNAME = "clone"


@dataclass(frozen=True, slots=True)
class Scored:
    """What scoring a set yields: each example's triple and its two recovered legs, in order."""

    results: tuple[_EvalTriple, ...]
    breakdown: tuple[_ExampleBreakdown, ...]


def score_examples(
    topic: str,
    *,
    store: VaultStore,
    examples: Sequence[Any],
    runner: BaselineRunner,
    client: UsageAccountingClient,
    cache: ResponseCache,
    config: HarnessConfig,
    on_example: Callable[[int, int, str], None] | None = None,
    on_substage: Callable[[str, int, int], None] | None = None,
    on_outcome: OnOutcome | None = None,
) -> Scored:
    """Score ``examples`` over ``store`` and return every example's results and breakdown.

    ``client`` is the usage-accounting proxy the judge calls through (and the one the
    caller built ``runner`` over, so one accumulator totals every billed call);
    ``cache`` sits above it, so a warm hit is not billed. Raises the harness's own
    refusals, in their order: ``EvalRunError`` for an instrument failure first, then
    ``SpendCeilingExceededError`` for a crossed ceiling.
    """
    import dspy  # lazy: keeps ``import knotica.evals`` free of the eval group

    question_id_map = _question_id_map(examples)
    metric = build_metric(
        client,
        config.judge_snapshot,
        store,
        topic,
        cache=cache,
        w_qa=config.w_qa,
        w_cite=config.w_cite,
        threshold=config.threshold,
        n_judge_samples=config.n_judge_samples,
        on_substage=on_substage,
        on_outcome=(
            None
            if on_outcome is None
            else _remap_scorer_outcome_by_question(on_outcome, examples, question_id_map)
        ),
    )
    program = BaselineProgram(store, topic, runner)
    scored_program = (
        program
        if on_example is None and on_substage is None and on_outcome is None
        else _with_example_progress(
            dspy, program, len(examples), on_example, on_substage, on_outcome, question_id_map
        )
    )
    results = _run_evaluate(dspy, examples, scored_program, metric, config)
    _reject_on_failures(topic, results)
    _enforce_spend_ceilings(topic, client, config)
    breakdown = _per_example_breakdown(client, store, topic, cache, config, results)
    return Scored(results=tuple(results), breakdown=tuple(breakdown))


def score_set(
    topic: str,
    *,
    source_root: str | PurePath,
    ref: str,
    examples: Sequence[Any],
    runner: BaselineRunner,
    client: UsageAccountingClient,
    cache: ResponseCache,
    config: HarnessConfig,
    on_example: Callable[[int, int, str], None] | None = None,
    on_substage: Callable[[str, int, int], None] | None = None,
    on_outcome: OnOutcome | None = None,
) -> Scored:
    """Score ``examples`` against the vault as it stood at ``ref``, and persist nothing.

    The clone lives in a fresh temporary folder that is removed on every exit,
    ``KeyboardInterrupt`` included. The caller's ``client`` keeps the tokens and cost
    of whatever was billed before an exit, so a look that raised can still report them.
    """
    scratch = new_scratch_directory(_SCORE_DIRNAME_PREFIX)
    try:
        clone = VaultVcs(Path(source_root)).clone_to(scratch / _CLONE_DIRNAME, ref)
        return score_examples(
            topic,
            store=LocalFSStore(clone.root),
            examples=examples,
            runner=runner,
            client=client,
            cache=cache,
            config=config,
            on_example=on_example,
            on_substage=on_substage,
            on_outcome=on_outcome,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
