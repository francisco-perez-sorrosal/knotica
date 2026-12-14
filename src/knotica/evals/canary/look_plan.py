"""Planning a canary look or measurement: where, against what, at what cost, and why not.

:func:`plan_look` and :func:`plan_measurement` decide everything that can be decided before
one request is made, and make none: they hold no model client and write nothing. They return
a plan or the first refusal that holds, in one fixed order: no canary or one that cannot be
loaded, the default branch not checked out, a commit off its first-parent line, a model the
price table lacks and, for a measurement only, source records missing at the commit. An amount
below the estimate is :func:`decide_start`'s, after the plan, so a preview goes through every
refusal but that one. A ``ref`` that names no single commit raises ``UnknownRefError``, as in a
generation: there is no commit to name. The estimate is a ceiling and the owner pays for the
run. A refusal holds counts, ids and commits, never a question or the key of a record.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, fields
from typing import Any, Literal

from knotica.core.band import CanaryBandStatus, canary_band_status
from knotica.core.canary_looks import (
    looks_taken,
    newest_scored_look,
    read_measurements,
    read_readings,
)
from knotica.core.loop_state import eval_records, read_loop_state
from knotica.core.metrics import BASELINE_PROBE_ARTIFACT_PREFIX
from knotica.core.records import MetricsRecord
from knotica.core.records.canary import CanaryReading, LookModels
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.core.vault_layout import SOURCES_DIR
from knotica.core.vcs import GitError, VaultVcs
from knotica.evals.canary.generate import Tokens, UnknownRefError, commit_named, usd_of
from knotica.evals.canary.load import CanaryUnloadableError, citation_keys
from knotica.evals.canary.look_inputs import read_canary_state
from knotica.evals.canary.seal import (
    CitationKey,
    CommitSha,
    NoCanary,
    OtherSet,
    Unloadable,
    UnloadableReason,
    canary_in_force,
    other_sets_held,
)
from knotica.evals.config import HarnessConfig
from knotica.evals.harness.repeat import MIN_REPEATS, _parse_manifest_usage, _unpriced_models
from knotica.store import VaultStore

EstimateBasis = Literal["last-canary", "last-evaluation-scaled", "ceiling"]
#: Why a look is at its commit: the newest main reading's, ``--ref``, or the head. The preview
#: prints these words (``look_output`` spells the same two sets; a test holds them equal).
LookCommitWhy = Literal["main-reading", "ref", "head"]
#: Why a measurement is at its commit: the stored main baseline's first of all.
MeasurementCommitWhy = Literal["main-baseline", "main-reading", "ref", "head"]

#: What a detached head is called where a branch's name is wanted.
_DETACHED = "HEAD"
#: A commit id read from the vault's own history reaches git only when it is a full one.
_FULL_COMMIT_ID = re.compile(r"git:([0-9a-f]{40}|[0-9a-f]{64})")


# --- What a plan is, and every way it is refused ------------------------------------------


@dataclass(frozen=True, kw_only=True)
class NoFrozenCanary:
    """The topic has no canary: nothing to look at."""


@dataclass(frozen=True, kw_only=True)
class CanaryUnloadable:
    """A canary is present and cannot be used: the first reason, and the set and count if any."""

    reason: UnloadableReason
    other_set: OtherSet | None
    count: int | None

    @classmethod
    def of(cls, unloadable: Unloadable) -> "CanaryUnloadable":
        return cls(reason=unloadable.reason, other_set=unloadable.other_set, count=unloadable.count)


@dataclass(frozen=True, kw_only=True)
class BranchNotDefault:
    """The branch checked out in the vault is not its default branch."""

    branch: str
    default: str


@dataclass(frozen=True, kw_only=True)
class CommitOffLine:
    """The commit is not on the default branch's first-parent line, or the vault lacks it."""

    commit: CommitSha
    default: str


@dataclass(frozen=True, kw_only=True)
class Unpriced:
    """The configured models the price table lacks, each named once."""

    models: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class RecordsMissing:
    """A measurement's commit lacks ``missing`` of the ``size`` source records its questions cite."""

    commit: CommitSha
    missing: int
    size: int


@dataclass(frozen=True, kw_only=True)
class BelowEstimate:
    """The confirmed amount is below the estimate; both are in USD."""

    confirmed: float
    estimate: float


PlanRefusal = (
    NoFrozenCanary | CanaryUnloadable | BranchNotDefault | CommitOffLine | Unpriced | RecordsMissing
)


@dataclass(frozen=True, kw_only=True)
class LookEstimate:
    """What one look is expected to cost and what the figure rests on."""

    per_look_usd: float
    basis: EstimateBasis


@dataclass(frozen=True, kw_only=True)
class _PlanBase:
    """What both acts share. ``looks`` is how many looks the canary in force has taken so far."""

    topic: str
    commit: CommitSha
    canary_manifest_sha: str
    questions: int
    looks: int
    models: LookModels
    estimate: LookEstimate
    max_usd: float
    max_total_tokens: int

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.commit}"

    @property
    def looks_asked(self) -> int:
        return 1

    @property
    def estimated_usd(self) -> float:
        return self.estimate.per_look_usd * self.looks_asked


@dataclass(frozen=True, kw_only=True)
class LookPlan(_PlanBase):
    """One evaluation: why it is at its commit, the main generation it would be read beside if
    any, and the canary band it would be decided under."""

    why: LookCommitWhy
    paired: int | None
    band: CanaryBandStatus


@dataclass(frozen=True, kw_only=True)
class MeasurementPlan(_PlanBase):
    """``repeats_asked`` looks at one commit; each is a look whether it is kept or not."""

    why: MeasurementCommitWhy
    repeats_asked: int

    @property
    def looks_asked(self) -> int:
        return self.repeats_asked


Plan = LookPlan | MeasurementPlan


@dataclass(frozen=True)
class Previewed:
    """No amount was confirmed: the plan is shown and nothing is billed."""

    plan: Plan


@dataclass(frozen=True)
class Confirmed:
    """A plan and the amount, in USD, the owner agreed the act may spend."""

    plan: Plan
    confirmed_usd: float

    def allows_another_repeat(self, spent_usd: float) -> bool:
        """Whether a look started now, costing its estimate, would stay within the amount."""
        return spent_usd + self.plan.estimate.per_look_usd <= self.confirmed_usd


def decide_start(plan: Plan, confirm_usd: float | None) -> Previewed | BelowEstimate | Confirmed:
    """What a plan and the owner's confirmed amount (if any) allow.

    No amount previews. An amount equal to the estimate is accepted, so the figure a preview
    printed can be confirmed as it stands; one below it is refused with both named.
    """
    if confirm_usd is None:
        return Previewed(plan=plan)
    if confirm_usd < plan.estimated_usd:
        return BelowEstimate(confirmed=confirm_usd, estimate=plan.estimated_usd)
    return Confirmed(plan=plan, confirmed_usd=confirm_usd)


# --- Planning ------------------------------------------------------------------------------


def plan_look(
    vcs: VaultVcs,
    store: VaultStore,
    *,
    topic: str,
    ref: str | None,
    config: HarnessConfig,
    instrument: str,
) -> LookPlan | PlanRefusal:
    """Plan one evaluation at ``ref``, else the newest main reading's commit, else the head.

    ``instrument`` is the ``harness_version`` of ``config``: the caller computes it, so this
    module never reaches the judge.
    """
    based = _base(vcs, store, topic, ref, config, instrument, measuring=False)
    if not isinstance(based, _Based):
        return based
    base = based.plan
    return LookPlan(
        **_fields_of(base),
        why=_why_of_a_look(based.why),
        paired=paired_generation(eval_records(store, topic), base.commit, instrument),
        band=canary_band_status(
            read_canary_state(store, topic), canary_manifest_sha=base.canary_manifest_sha
        ),
    )


def plan_measurement(
    vcs: VaultVcs,
    store: VaultStore,
    *,
    topic: str,
    ref: str | None,
    repeats: int,
    config: HarnessConfig,
    instrument: str,
) -> MeasurementPlan | PlanRefusal:
    """Plan ``repeats`` looks at ``ref``, else the stored main baseline's commit, else as a look.

    Raises:
        ValueError: ``repeats`` is below the least a measurement can pool.
    """
    if repeats < MIN_REPEATS:
        raise ValueError(f"a measurement needs at least {MIN_REPEATS} repeats, got {repeats}")
    based = _base(vcs, store, topic, ref, config, instrument, measuring=True)
    if not isinstance(based, _Based):
        return based
    return MeasurementPlan(**_fields_of(based.plan), why=based.why, repeats_asked=repeats)


def paired_generation(
    evaluations: Sequence[MetricsRecord], commit: str, instrument: str
) -> int | None:
    """The generation of the newest main evaluation at ``commit`` on ``instrument``, or None.

    The one function the preview and the scoring both call. ``evaluations`` are the topic's
    evaluation records as ``eval_records`` gives them: a baseline probe is not among them.
    """
    generations = [
        record.generation
        for record in evaluations
        if record.corpus_ref == f"git:{commit}" and record.harness_version == instrument
    ]
    return max(generations, default=None)


def _fields_of(base: _PlanBase) -> dict[str, Any]:
    return {field.name: getattr(base, field.name) for field in fields(base)}


def _why_of_a_look(why: MeasurementCommitWhy) -> LookCommitWhy:
    """A look never reads the stored baseline's commit, so that reason cannot reach it."""
    if why == "main-baseline":
        raise ValueError("a look's commit is never chosen by the main baseline")
    return why


@dataclass(frozen=True, kw_only=True)
class _Canary:
    manifest_sha: str
    keys: frozenset[CitationKey]


@dataclass(frozen=True, kw_only=True)
class _Based:
    """What both plans share, and why the commit is the one chosen."""

    plan: _PlanBase
    why: MeasurementCommitWhy


@dataclass(frozen=True, kw_only=True)
class _Chosen:
    """The commit a look or a measurement is at, and what chose it."""

    commit: CommitSha
    why: MeasurementCommitWhy


def _base(
    vcs: VaultVcs,
    store: VaultStore,
    topic: str,
    ref: str | None,
    config: HarnessConfig,
    instrument: str,
    *,
    measuring: bool,
) -> _Based | PlanRefusal:
    """Walk the refusals in their order; what survives them is read once for the plan."""
    canary = _canary_in_force(store, topic)
    if not isinstance(canary, _Canary):
        return canary
    default = vcs.default_branch()
    checked_out = vcs.current_branch() or _DETACHED
    if checked_out != default:
        return BranchNotDefault(branch=checked_out, default=default)
    evaluations = eval_records(store, topic)
    chosen = _commit(vcs, store, topic, ref, evaluations, instrument, default, measuring=measuring)
    if isinstance(chosen, CommitOffLine):
        return chosen
    commit = chosen.commit
    if unpriced := _unpriced_models((config.judge_snapshot, config.worker_snapshot)):
        return Unpriced(models=tuple(unpriced))
    if measuring and (missing := _records_missing(vcs, commit, topic, canary.keys)):
        return RecordsMissing(commit=commit, missing=missing, size=len(canary.keys))
    models = LookModels(judge=config.judge_snapshot, worker=config.worker_snapshot)
    readings = read_readings(store, topic)
    measurements = read_measurements(store, topic)
    estimate = _estimate(store, evaluations, config, models, canary, readings, measurements)
    plan = _PlanBase(
        topic=topic,
        commit=commit,
        canary_manifest_sha=canary.manifest_sha,
        questions=len(canary.keys),
        looks=looks_taken(readings, measurements, canary.manifest_sha),
        models=models,
        estimate=estimate,
        max_usd=config.max_usd,
        max_total_tokens=config.max_total_tokens,
    )
    return _Based(plan=plan, why=chosen.why)


def _canary_in_force(store: VaultStore, topic: str) -> _Canary | NoFrozenCanary | CanaryUnloadable:
    presence = canary_in_force(store, topic, other_sets_held(store, topic))
    if isinstance(presence, NoCanary):
        return NoFrozenCanary()
    if isinstance(presence, Unloadable):
        return CanaryUnloadable.of(presence)
    try:
        keys = citation_keys(store, topic)
    except CanaryUnloadableError as error:
        return CanaryUnloadable.of(error.unloadable)
    return _Canary(manifest_sha=presence.manifest.sha256, keys=keys)


# --- The commit ----------------------------------------------------------------------------


def _commit(
    vcs: VaultVcs,
    store: VaultStore,
    topic: str,
    ref: str | None,
    evaluations: Sequence[MetricsRecord],
    instrument: str,
    default: str,
    *,
    measuring: bool,
) -> _Chosen | CommitOffLine:
    """The commit to look at, on the default branch's line, and what chose it; or why it is not.

    ``--ref`` goes through ``ref_sha`` alone. A default read from the vault's own history
    reaches git only as a full commit id, and one the vault no longer holds is off the line.
    """
    derived = None if ref else _default_commit(store, topic, evaluations, instrument, measuring)
    try:
        commit = commit_named(vcs, derived[0] if derived else ref)
    except UnknownRefError:
        if derived is None:
            raise
        return CommitOffLine(commit=CommitSha(derived[0]), default=default)
    if commit not in vcs.first_parent_line(default):
        return CommitOffLine(commit=commit, default=default)
    return _Chosen(commit=commit, why=derived[1] if derived else "ref" if ref else "head")


def _default_commit(
    store: VaultStore,
    topic: str,
    evaluations: Sequence[MetricsRecord],
    instrument: str,
    measuring: bool,
) -> tuple[str, MeasurementCommitWhy] | None:
    """The commit the history names when no ``--ref`` was given, with the record that named it.

    None means the history names none and the head is taken.
    """
    state = read_loop_state(store, topic) if measuring else None
    if state is not None and state.baseline_scalar is not None:
        if baseline := _full_commit_id(state.baseline_corpus_ref):
            return baseline, "main-baseline"
    on_instrument = [record for record in evaluations if record.harness_version == instrument]
    newest = _full_commit_id(on_instrument[-1].corpus_ref) if on_instrument else None
    return None if newest is None else (newest, "main-reading")


def _full_commit_id(corpus_ref: str | None) -> str | None:
    found = None if corpus_ref is None else _FULL_COMMIT_ID.fullmatch(corpus_ref)
    return None if found is None else found.group(1)


def _records_missing(
    vcs: VaultVcs, commit: CommitSha, topic: str, keys: frozenset[CitationKey]
) -> int:
    """How many of the questions' source records the commit's tree lacks (a count, never which)."""
    try:
        names = vcs.entry_names_under(commit, f"{SOURCES_DIR}/{topic}")
    except GitError:
        names = frozenset()
    return sum(1 for key in keys if f"{key}.md" not in names)


# --- The estimate: pure over what was read -----------------------------------------------


def _estimate(
    store: VaultStore,
    evaluations: Sequence[MetricsRecord],
    config: HarnessConfig,
    models: LookModels,
    canary: _Canary,
    readings: Sequence[CanaryReading],
    measurements: Sequence[CanaryMeasurement],
) -> LookEstimate:
    """One look's cost: the last canary look repriced, else a main evaluation scaled, else the ceiling."""
    last = newest_scored_look(readings, measurements, canary.manifest_sha, models)
    rows = [] if last is None else [(e.model, e.input_tokens, e.output_tokens) for e in last.tokens]
    if repriced := _repriced(rows, models):
        return LookEstimate(per_look_usd=repriced, basis="last-canary")
    if scaled := _scaled_evaluation(store, evaluations, models, len(canary.keys)):
        return LookEstimate(per_look_usd=scaled, basis="last-evaluation-scaled")
    return LookEstimate(per_look_usd=config.max_usd, basis="ceiling")


def _scaled_evaluation(
    store: VaultStore, evaluations: Sequence[MetricsRecord], models: LookModels, questions: int
) -> float | None:
    """The newest main evaluation's usage repriced and scaled to ``questions``, or None.

    Only the newest evaluation that wrote a manifest counts, and only when it ran on the two
    models in use: an older one is not what the instrument does now.
    """
    written = [
        record
        for record in evaluations
        if record.artifact_ref
        and not record.artifact_ref.startswith(BASELINE_PROBE_ARTIFACT_PREFIX)
    ]
    usage = _parse_manifest_usage(store, written[-1].artifact_ref or "") if written else None
    if usage is None or (usage.judge_snapshot, usage.worker_snapshot) != (
        models.judge,
        models.worker,
    ):
        return None
    rows = [(name, tokens[0], tokens[1]) for name, tokens in usage.tokens_by_snapshot.items()]
    repriced = _repriced(rows, models)
    return None if repriced is None else repriced * (questions / written[-1].n_examples)


def _repriced(usage: Sequence[tuple[str, int, int]], models: LookModels) -> float | None:
    """What ``usage`` (model, tokens in, tokens out) costs at today's rates; None if a model is not in use."""
    if any(model not in (models.judge, models.worker) for model, _, _ in usage):
        return None
    return sum(
        usd_of(model, Tokens(tokens_in, tokens_out)) for model, tokens_in, tokens_out in usage
    )
