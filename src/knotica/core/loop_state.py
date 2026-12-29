"""Persisted loop-runner state — the dashboard/MCP exposure surface for M2+.

The loop runner is otherwise stateless: it re-derives work from git tips. The
small JSON document at ``<topic>/.knotica/loop-state.json`` is the *only*
orchestration metadata the live vault carries so :func:`wiki_status` can
surface ``gate`` / ``loop.stage`` without a side channel.

Writes go through :class:`~knotica.core.transaction.VaultTransaction` (one
``knotica(loop): …`` commit). Reads are pure :class:`~knotica.store.VaultStore`
lookups. Shape is a Pydantic model so future LLM-facing loop payloads (M5
arena) share one validation style.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from knotica.core.band import Band, BandStatus, band_status, comparison_for, parse_stored_band
from knotica.core.capabilities import INSTRUMENT_OPERATIONS
from knotica.core.comparison import Member, Verdict, decide, passes
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.kept_whole import (
    Absent,
    Parsed,
    Unreadable,
    document,
    read_for_rewrite,
    record_unreadable,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.transaction import VaultTransaction, vault_mutation_span
from knotica.store import VaultStore

if TYPE_CHECKING:
    from knotica.core.records import MetricsRecord
    from knotica.core.vcs import VaultVcs
    from knotica.core.vcs_branches import TopicCommit

__all__ = [
    "LOOP_STATE_FILENAME",
    "SINGLE_RUN",
    "BaselineIdentity",
    "GateDecision",
    "LoopDecision",
    "LoopStage",
    "LoopState",
    "Reading",
    "baseline_identity",
    "compute_gate",
    "decide_gate",
    "eval_records",
    "loop_records",
    "loop_state_path",
    "newest_eval_scalar",
    "read_loop_state",
    "refuse_unreachable",
    "write_baseline_policy",
    "write_loop_state",
]

_KNOTICA_DIR = ".knotica"
LOOP_STATE_FILENAME = "loop-state.json"
LOOP_STATE_SCHEMA_VERSION: Literal[1] = 1
#: A baseline taken from one evaluation's reading, or set by hand, averages one run.
SINGLE_RUN = 1


class LoopStage(StrEnum):
    """Coarse runner stage exposed on ``wiki_status.loop.stage``."""

    idle = "idle"
    evaluating = "evaluating"
    racing = "racing"
    promoting = "promoting"
    merging = "merging"
    reverting = "reverting"
    passed = "passed"
    failed = "failed"


class LoopDecision(StrEnum):
    """Last gate decision recorded for the topic."""

    none = "none"
    pass_ = "pass"
    fail = "fail"

    @classmethod
    def from_gate(cls, passed: bool) -> LoopDecision:
        """Map a boolean gate outcome onto the enum."""
        return cls.pass_ if passed else cls.fail


class LoopState(BaseModel):
    """Topic-scoped loop orchestration metadata (JSON on disk)."""

    schema_version: Literal[1] = LOOP_STATE_SCHEMA_VERSION
    topic: str
    stage: LoopStage = LoopStage.idle
    #: How the gate reference evolves: ``latest`` tracks reality (auto-freeze /
    #: instrument re-freeze only); ``best`` is a high-water mark — better
    #: observations ratchet it up, and anything below it is a regression.
    baseline_policy: Literal["latest", "best"] = "latest"
    baseline_scalar: float | None = None
    baseline_harness_version: str | None = None
    baseline_corpus_ref: str | None = None
    #: Content digest of the golden set the baseline was measured on. A scalar is
    #: only rankable against another measured on the *same* questions, so this is
    #: the corpus-side counterpart of ``baseline_harness_version``: together they
    #: identify the measurement, not just its value. ``None`` on a state written
    #: before this field existed, which reads as "unknown" -- never as "matching".
    baseline_golden_manifest_sha: str | None = None
    #: How many evaluations the baseline averages: one for a baseline taken from a reading
    #: or set by hand (and for any stored before this field existed), the pooled repeats for
    #: a mean a person put into use.
    baseline_runs: int = Field(default=SINGLE_RUN, ge=SINGLE_RUN)
    #: The measurements a mean baseline was taken from; empty exactly when it is one run.
    baseline_measurements: tuple[str, ...] = ()
    #: The band a person put into use, stored beside the baseline it was measured against.
    #: Whether it applies is derived on each read (``band.band_status``), never stored.
    band: Band | None = None
    candidate_branch: str | None = None
    candidate_sha: str | None = None
    last_scalar: float | None = None
    last_generation: int | None = None
    last_harness_version: str | None = None
    last_decision: LoopDecision = LoopDecision.none
    last_error: str | None = None
    #: branch name → last tip SHA the runner finished processing
    cursors: dict[str, str] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    #: Wall-clock time the most recent observation eval attempt started (cadence gating).
    last_eval_started_at: datetime | None = None
    #: Set when an observation eval failed and the cursor was left unadvanced for retry.
    pending_retry: bool = False
    #: Whether the failure behind ``pending_retry`` can succeed on a retry with no
    #: operator action. Sourced from the raised error's own ``retryable`` contract
    #: (``KnoticaError.retryable``), not guessed by the loop. ``False`` means a
    #: precondition is missing -- a frozen golden set, a credential -- so retrying
    #: at the transient cadence only burns clones and writes commits. Defaults to
    #: ``True`` so a state written before this field existed keeps its old meaning.
    last_failure_retryable: bool = True

    @field_validator("topic")
    @classmethod
    def _topic_is_single_segment(cls, value: str) -> str:
        cleaned = value.strip().strip("/")
        if not cleaned or "/" in cleaned or cleaned in {".", ".."}:
            raise ValueError(f"topic must be a single path segment, got {value!r}")
        return cleaned

    @field_validator("band", mode="before")
    @classmethod
    def _malformed_band_reads_as_none(cls, raw: object) -> Band | None:
        # A bad band must not make the whole state unreadable: read_loop_state answers
        # None for any invalid document, and the baseline would be lost with it.
        return parse_stored_band(raw)

    @model_validator(mode="after")
    def _measurements_exactly_when_a_mean(self) -> Self:
        if (self.baseline_runs == SINGLE_RUN) != (not self.baseline_measurements):
            raise ValueError(
                "baseline_measurements must be empty exactly when baseline_runs is 1, got "
                f"{self.baseline_runs} runs from {list(self.baseline_measurements)}"
            )
        return self

    def touch(self) -> LoopState:
        """Return a copy with ``updated_at`` set to now (UTC)."""
        return self.model_copy(update={"updated_at": datetime.now(UTC)})

    def mark_processed(self, branch: str, sha: str) -> LoopState:
        """Record that ``branch`` tip ``sha`` has been fully handled."""
        cursors = dict(self.cursors)
        cursors[branch] = sha
        return self.model_copy(update={"cursors": cursors}).touch()


@dataclass(frozen=True)
class Reading:
    """What one evaluation measured: the pair a baseline is taken from."""

    scalar: float
    harness_version: str


class BaselineIdentity(NamedTuple):
    """What makes two baselines the same one: its value, instrument, corpus, golden set,
    how many runs it averages and which measurements they came from.

    Each name is a ``LoopState`` field, and this is the one list of them: the writer keeps
    exactly these on a write with no reading. ``baseline_policy`` says how the baseline
    evolves, not what it is, and the band is measured beside it, so neither is here; each
    is guarded by the writer on its own.
    """

    baseline_scalar: float | None
    baseline_harness_version: str | None
    baseline_corpus_ref: str | None
    baseline_golden_manifest_sha: str | None
    baseline_runs: int
    baseline_measurements: tuple[str, ...]


#: What the writer forces on a baseline taken from a reading or set by hand.
_ONE_RUN: dict[str, object] = {"baseline_runs": SINGLE_RUN, "baseline_measurements": ()}


def baseline_identity(state: LoopState | None) -> BaselineIdentity:
    """The baseline ``state`` holds, as one comparable value; no state holds no baseline.

    A caller that read the state before slow work compares this with a fresh read's to
    learn whether a person set the baseline meanwhile; the policy, the band and the
    runner's own bookkeeping are not part of it. No state has the identity of an empty one.
    """
    if state is None:
        return BaselineIdentity(
            **{name: LoopState.model_fields[name].default for name in BaselineIdentity._fields}
        )
    return BaselineIdentity(**{name: getattr(state, name) for name in BaselineIdentity._fields})


def loop_state_path(topic: str) -> str:
    """Vault-relative path of a topic's ``loop-state.json``."""
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned or cleaned in {".", ".."}:
        raise ValueError(f"topic must be a single path segment, got {topic!r}")
    return f"{cleaned}/{_KNOTICA_DIR}/{LOOP_STATE_FILENAME}"


def loop_records(vcs: "VaultVcs", topic: str, limit: int) -> "list[TopicCommit]":
    """The ``limit`` newest commits that wrote the loop state of ``topic``, newest first."""
    return vcs.topic_log([loop_state_path(topic)], limit)


def read_loop_state(store: VaultStore, topic: str) -> LoopState | None:
    """Load loop state for ``topic``, or ``None`` when absent/unparseable."""
    path = loop_state_path(topic)
    if not store.exists(path):
        return None
    try:
        return LoopState.model_validate_json(store.read_text(path))
    except Exception:
        return None


def write_loop_state(
    store: VaultStore,
    vault_root: Path,
    state: LoopState,
    *,
    title: str = "update loop state",
    operation: TransactionOperation = TransactionOperation.LOOP_STATE,
    principal: Principal,
    measured: Reading | None = None,
) -> LoopState:
    """Persist ``state`` via one ``VaultTransaction`` and return the touched copy.

    Every member ``operation`` may name commits under the ``loop`` subject, so the
    subject stays what it was; the member says what the write meant (a person's
    rebaseline or policy change, or the runner's own record) and ``principal`` who
    made it.

    The baseline (each field of ``BaselineIdentity``) changes only by a person's hand (a
    hand-set ``operation``, which the transaction holds to a person) or together with the
    ``measured`` reading it was taken from, and it is one run with no measurements unless a
    person puts measurements into use (``band-adopt``); the baseline's policy changes only by
    a person's hand, and the band only by ``band-adopt``, which changes nothing else. Any
    other write keeps the policy as stored and the baseline too unless it carries its
    reading, and writes the rest, so a state the loop read minutes ago cannot put a stale
    baseline, policy or band over one a person set meanwhile. A state the model would
    refuse is never written. The state returned is the one written.

    The stored state is read under the same vault flock the commit takes (the span is
    re-entrant, so the transaction reuses it): a hand-set write that arrives between the
    read and the commit waits and lands after, rather than being overwritten. A caller
    must not hold the plain, non-re-entrant ``vault_lock`` around this call.
    """
    path = loop_state_path(state.topic)
    with vault_mutation_span(vault_root):
        stored = read_for_rewrite(store, path, LoopState)
        if isinstance(stored, Unreadable):
            record_unreadable(path, stored.reason)
        allowed = _with_the_protected_fields_this_write_may_set(
            None if isinstance(stored, Absent) else stored.value, state, operation, measured
        ).touch()
        # model_copy skips validation; the bytes about to land must read back as a state.
        fresh = LoopState.model_validate(allowed.model_dump())
        with VaultTransaction(
            store, vault_root, operation, fresh.topic, title, principal=principal
        ) as txn:
            txn.write(path, _document(stored, fresh))
    return fresh


def write_baseline_policy(
    store: VaultStore, vault_root: Path, topic: str, policy: str, principal: Principal
) -> LoopState:
    """Persist the gate policy: ``latest`` (track reality) or ``best`` (ratchet).

    The one writer of a topic's policy; the runner's setter and the repair both call it,
    so neither needs a runner built to change a policy.
    """
    cleaned = policy.strip().lower()
    if cleaned not in {"latest", "best"}:
        raise ValueError(f"baseline policy must be 'latest' or 'best', got {policy!r}")
    state = read_loop_state(store, topic) or empty_loop_state(topic)
    return write_loop_state(
        store,
        vault_root,
        state.model_copy(update={"baseline_policy": cleaned}),
        title=f"baseline policy {cleaned}",
        operation=TransactionOperation.BASELINE_POLICY,
        principal=principal,
    )


def _document(stored: Absent | Parsed[LoopState], state: LoopState) -> str:
    """The bytes stored for ``state``: no ``band`` key while the topic has no band.

    A topic with no band is stored as it was before bands existed, so putting measurements
    into use or taking them out changes no field but the ones the act names. A stored
    ``"band": null`` and a missing key both still read as no band.
    """
    return document(stored, state, exclude=None if state.band is not None else {"band"})


#: The canary's acts are instrument operations too, held to a person like the others, but
#: none of them sets a baseline: without this, one passed here would read as a baseline set
#: by hand and store a one-run baseline over the stored one.
_NEVER_LOOP_STATE: frozenset[TransactionOperation] = frozenset(
    {
        TransactionOperation.CANARY_FREEZE,
        TransactionOperation.CANARY_RECORD,
        TransactionOperation.CANARY_NOISE_RECORD,
    }
)


def _with_the_protected_fields_this_write_may_set(
    stored: LoopState | None,
    state: LoopState,
    operation: TransactionOperation,
    measured: Reading | None,
) -> LoopState:
    """``state`` with the baseline, policy and band it is entitled to carry; a reading that disagrees is refused.

    Every principal is held to it, because the label a caller passes is its own word:
    a record of the runner's own bookkeeping must not be able to choose the bar the
    gate holds the topic to, nor whether that bar may fall. A reading justifies a
    baseline value of one run, never a policy, a band or a mean.

    Putting measurements into use takes the band and the baseline from ``state`` and every
    other field from what is stored: the act changes only what it is entitled to. A
    person's policy change keeps the stored baseline whole, and any other hand-set
    baseline is one run with no measurements: only ``band-adopt`` writes a mean.
    """
    if operation in _NEVER_LOOP_STATE:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"refusing to write loop state for {state.topic!r} as {operation.trailer!r}: "
            "an act on the canary records under the canary's own folder and never writes loop state.",
            fix="Record the canary's look, measurement or freeze through its own writer.",
        )
    before = stored or empty_loop_state(state.topic)
    if operation is TransactionOperation.BAND_ADOPT:
        return before.model_copy(update={"band": state.band, **baseline_identity(state)._asdict()})
    kept: dict[str, object] = {"band": before.band}
    if operation is TransactionOperation.BASELINE_POLICY:
        return state.model_copy(update={**kept, **baseline_identity(before)._asdict()})
    if operation in INSTRUMENT_OPERATIONS:
        return state.model_copy(update={**kept, **_ONE_RUN})
    kept["baseline_policy"] = before.baseline_policy
    if measured is None:
        return state.model_copy(update={**kept, **baseline_identity(before)._asdict()})
    _refuse_a_baseline_that_is_not_its_reading(state, measured)
    return state.model_copy(update={**kept, **_ONE_RUN})


def _refuse_a_baseline_that_is_not_its_reading(state: LoopState, measured: Reading) -> None:
    if (state.baseline_scalar, state.baseline_harness_version) != (
        measured.scalar,
        measured.harness_version,
    ):
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            f"refusing to write loop state for {state.topic!r}: the baseline "
            f"({state.baseline_scalar!r} under {state.baseline_harness_version!r}) is not "
            f"the reading it claims ({measured.scalar!r} under {measured.harness_version!r}).",
            fix="A baseline written with a reading must equal it; pass the reading it came from.",
        )


def verdict_against(
    member: Member,
    stored: LoopState,
    *,
    reading: float,
    reference: float,
    golden_in_force: str | None,
) -> Verdict:
    """How ``reading`` stands against ``reference`` for ``member``, under what ``stored`` holds.

    The reference is the stored baseline, or what the caller compares with in its place;
    its run count and the band's status come from the stored state (the band applies only
    on the baseline's instrument and on ``golden_in_force``, read by the caller, never
    taken from the band). A reference that is not the stored baseline (a proposed one) is
    not this function's to judge.
    """
    return decide(
        comparison_for(
            member,
            reading=reading,
            reference=reference,
            reference_runs=stored.baseline_runs,
            status=band_status(stored.band, stored.baseline_harness_version, golden_in_force),
        )
    )


class GateDecision(NamedTuple):
    """The status gate's object and the verdict it was decided from (``None`` while unknown)."""

    gate: dict[str, Any]
    verdict: Verdict | None


def compute_gate(
    state: LoopState | None,
    *,
    last_scalar: float | None,
    last_harness_version: str | None = None,
    golden_in_force: str | None,
) -> dict[str, Any]:
    """The ``wiki_status.gate`` object alone; see :func:`decide_gate` for how it is derived."""
    return decide_gate(
        state,
        last_scalar=last_scalar,
        last_harness_version=last_harness_version,
        golden_in_force=golden_in_force,
    ).gate


def decide_gate(
    state: LoopState | None,
    *,
    last_scalar: float | None,
    last_harness_version: str | None = None,
    golden_in_force: str | None,
) -> GateDecision:
    """Derive the ``wiki_status.gate`` object from persisted state + last eval, with its verdict.

    * No baseline → ``unknown`` (honest until the runner freezes one).
    * Harness mismatch vs baseline → ``unknown`` (incomparable scalars).
    * Otherwise ``pass`` unless the last scalar is worse than the baseline, beyond the
      alarm multiple of the comparison's standard error under the band in use (none
      when the stored band is stale; ``golden_in_force`` None, an unreadable golden set,
      counts as different). Prefer the metrics.jsonl scalar; fall back to
      ``state.last_scalar``.

    The verdict is the decision the gate's ``state`` came from, made once here; it is
    ``None`` whenever the gate is ``unknown``, which compared nothing.
    """
    scalar = last_scalar
    if scalar is None and state is not None:
        scalar = state.last_scalar

    if state is None or state.baseline_scalar is None:
        return GateDecision({"state": "unknown", "baseline": None, "last_scalar": scalar}, None)

    baseline = float(state.baseline_scalar)
    harness = last_harness_version or (state.last_harness_version if state else None)
    if state.baseline_harness_version and harness and harness != state.baseline_harness_version:
        return GateDecision({"state": "unknown", "baseline": baseline, "last_scalar": scalar}, None)

    if scalar is None:
        return GateDecision({"state": "unknown", "baseline": baseline, "last_scalar": None}, None)

    verdict = verdict_against(
        Member.STATUS_GATE,
        state,
        reading=float(scalar),
        reference=baseline,
        golden_in_force=golden_in_force,
    )
    gate = {
        "state": "pass" if passes(Member.STATUS_GATE, verdict) else "fail",
        "baseline": baseline,
        "last_scalar": float(scalar),
    }
    return GateDecision(gate, verdict)


def eval_records(store: VaultStore, topic: str) -> list["MetricsRecord"]:
    """``topic``'s metrics history, restricted to real eval instruments.

    ``metrics.jsonl`` is mixed-provenance: a cold-start probe appends a fixed
    ``0.0`` under a synthetic harness label with no examples. Ranking a
    baseline against one is meaningless (the same predicate
    ``status._baseline_unreachable`` applies), and freezing *at* one would set a
    bar of 0.0 under a non-instrument, which passes everything.
    """
    from knotica.core.metrics import (
        BASELINE_PROBE_HARNESS_VERSION,
        LEGACY_BASELINE_PROBE_HARNESS_VERSIONS,
        read_metrics_window,
    )

    probes = {BASELINE_PROBE_HARNESS_VERSION, *LEGACY_BASELINE_PROBE_HARNESS_VERSIONS}
    window = read_metrics_window(store, topic)
    return [
        record
        for record in window["records"]
        if record.harness_version not in probes and int(record.n_examples or 0) > 0
    ]


def newest_eval_scalar(store: VaultStore, topic: str, harness_version: str | None) -> float | None:
    """Newest same-instrument eval scalar, or ``None`` when there is none.

    ``None`` means *unknowable*, never *zero*: with no comparable history there
    is no reachable bar to measure a candidate freeze against.
    """
    if harness_version is None:
        return None
    comparable = [r for r in eval_records(store, topic) if r.harness_version == harness_version]
    return float(comparable[-1].scalar) if comparable else None


def refuse_unreachable(
    scalar: float, newest: float | None, *, baseline_runs: int, status: BandStatus
) -> None:
    """Refuse a baseline the corpus cannot currently reach.

    Shared by both freeze-time entry points (``LoopRunner.rebaseline`` and
    ``LoopRunner.set_baseline``): a bar beyond the noise above the newest same-instrument
    measurement fails every candidate and every arena variant by construction,
    jamming the queue with no surface saying why. The newest reading is decided
    against the proposed baseline (averaging ``baseline_runs``) under the band that
    ``status`` says would be in use with it; with none, any bar above it is refused.
    ``newest is None`` means there is no comparable history, so nothing can be
    refused honestly.
    """
    if newest is None:
        return
    comparison = comparison_for(
        Member.UNREACHABLE_BASELINE_REFUSAL,
        reading=newest,
        reference=scalar,
        reference_runs=baseline_runs,
        status=status,
    )
    if not passes(Member.UNREACHABLE_BASELINE_REFUSAL, decide(comparison)):
        return
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"refusing to freeze baseline {scalar:.4f}: the newest measurement on this "
        f"instrument is {newest:.4f}, so that bar would be unreachable and every "
        "candidate would fail by construction",
        fix=(
            "Rebaseline with mode='latest' to freeze what the corpus currently "
            "measures, or restore the corpus and re-run an eval before re-picking "
            "the high-water mark."
        ),
    )


def empty_loop_state(topic: str) -> LoopState:
    """Construct a fresh idle state document for ``topic``."""
    return LoopState(topic=topic)
