"""Prompt Evolution Arena — race ``query.md`` variants, promote winner or revert.

N prompt bodies are scored (injectable evaluator), leaderboard state is
persisted for the dashboard, and a winner that clears the baseline is committed
as the topic (or root) ``query.md`` override.

**A race is only meaningful when its scorer and its baseline are the same
instrument.** The default :func:`heuristic_arena_score` is a keyword heuristic
with no model behind it; its scalars live on their own scale and mean nothing
next to an eval-derived baseline. Racing one against the other is not a close
contest, it is a category error -- and it produced a real one: four variants
scoring 0.79/0.80/0.81/0.82 were all reverted for failing to clear a 0.9548
baseline, on a topic whose own corpus scored 0.6562 on the same golden set two
seconds earlier. Every variant in fact beat the live corpus by 0.13-0.16, and
all four were discarded.

So each race now carries the provenance needed to interpret it --
:class:`ScorerInfo` (which scorer, how many examples, which golden set) -- and
:func:`race_variants` **aborts** rather than scores when that provenance cannot
be ranked against the baseline. Aborting is the point: ``reverted`` is the
normal terminal state for a race no variant won, so an unwinnable race
disguised itself as a fair one that everybody lost.
"""

from __future__ import annotations

import difflib
import json
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from knotica.core.comparison import Member, passes
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.kept_whole import Unreadable, document, read_for_rewrite, record_unreadable
from knotica.core.loop_state import empty_loop_state, read_loop_state, verdict_against
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.prompts import PROMPTS_DIR, resolve_prompt
from knotica.core.transaction import VaultTransaction
from knotica.store import VaultStore

__all__ = [
    "ARENA_HISTORY_FILENAME",
    "ARENA_STATE_FILENAME",
    "EVAL_SCORER_ID",
    "HEURISTIC_SCORER",
    "HEURISTIC_SCORER_ID",
    "ArenaStage",
    "ArenaState",
    "ArenaVariant",
    "ScoreFn",
    "ScorerInfo",
    "VariantSpec",
    "append_arena_history",
    "arena_history_path",
    "arena_state_path",
    "generate_variant_bodies",
    "heuristic_arena_score",
    "incomparable_reason",
    "load_base_query_body",
    "query_prompt_path",
    "race_variants",
    "read_arena_history",
    "read_arena_state",
    "write_arena_state",
]

_KNOTICA_DIR = ".knotica"
ARENA_STATE_FILENAME = "arena-state.json"
ARENA_HISTORY_FILENAME = "arena-history.jsonl"
ARENA_STATE_SCHEMA_VERSION: Literal[1] = 1

#: Score a (topic, vault_root, prompt_body) → scalar. Tests inject fakes.
ScoreFn = Callable[[str, Path, str], float]

#: ``scorer_id`` of the default keyword heuristic -- deterministic, network-free,
#: and **not** on the same scale as anything an eval produces.
HEURISTIC_SCORER_ID = "heuristic-keyword"

#: ``scorer_id`` of the golden-set eval scorer (:mod:`knotica.core.arena_eval`).
EVAL_SCORER_ID = "golden-eval"


@dataclass(frozen=True, slots=True)
class ScorerInfo:
    """What produced a race's scalars, and whether they can be ranked at all.

    ``comparable_to_eval`` is the load-bearing field: it says whether this
    scorer's output shares a scale with the eval-derived gate baseline. Only an
    eval-backed scorer may claim it. The heuristic must not, however plausible
    its numbers look -- looking plausible is exactly how it went unnoticed.
    """

    id: str = HEURISTIC_SCORER_ID
    comparable_to_eval: bool = False
    n_examples: int | None = None
    golden_manifest_sha: str | None = None
    harness_version: str | None = None


#: Descriptor for the default scorer, used when a caller supplies none.
HEURISTIC_SCORER = ScorerInfo()


class ArenaStage(StrEnum):
    """Coarse arena stage for dashboard / wiki_status."""

    idle = "idle"
    racing = "racing"
    promoting = "promoting"
    completed = "completed"
    reverted = "reverted"
    #: Refused before scoring: the scorer and the baseline are not the same
    #: instrument, so no ranking between them would mean anything. Distinct from
    #: ``reverted`` on purpose -- that word already means "raced and nobody won".
    aborted = "aborted"


class ArenaVariant(BaseModel):
    """One raced prompt variant and its score (null while pending)."""

    #: A rewrite matches a stored variant to this one by ``id``, so a field a newer build
    #: stored on it comes back with it (see :mod:`knotica.core.kept_whole`).
    KEEP_IDENTITY: ClassVar[str] = "id"

    id: str
    label: str
    scalar: float | None = None
    status: Literal["pending", "scored", "winner", "lost"] = "pending"
    #: Provenance of this variant's scalar. Carried per-variant, not only on the
    #: race, so a history row stays interpretable on its own -- a bare number
    #: cannot be re-read later to find out what measured it, or against how many
    #: questions.
    scorer_id: str | None = None
    n_examples: int | None = None
    #: What this variant changes relative to the base prompt -- a compact line
    #: DERIVED from the two bodies at race start, never a self-description
    #: (a mutator's account of its own edit is not evidence). ``None`` on races
    #: recorded before this existed, or when the base body was unavailable.
    change_summary: str | None = None
    #: Capped unified diff of the variant body against the base prompt, so the
    #: full change stays inspectable after the bodies themselves are discarded.
    diff: str | None = None


class ArenaState(BaseModel):
    """Current/last arena race for a topic (JSON on disk)."""

    schema_version: Literal[1] = ARENA_STATE_SCHEMA_VERSION
    topic: str
    race_id: str | None = None
    stage: ArenaStage = ArenaStage.idle
    baseline_scalar: float | None = None
    variants: list[ArenaVariant] = Field(default_factory=list)
    winner_id: str | None = None
    winner_scalar: float | None = None
    candidate_branch: str | None = None
    message: str | None = None
    #: What scored this race, and against what. ``None`` on a race recorded
    #: before this existed -- which is why :func:`read_arena_history` marks such
    #: rows ``unverified`` rather than assuming they were eval-backed.
    scorer_id: str | None = None
    n_examples: int | None = None
    golden_manifest_sha: str | None = None
    #: True when the race ran but its golden set could not be shown to match the
    #: baseline's -- an eval-backed scorer with provenance missing on one side.
    #: The result is usable but not proven comparable, which is worth saying.
    provenance_unverified: bool = False
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def touch(self) -> ArenaState:
        return self.model_copy(update={"updated_at": datetime.now(UTC)})

    def render(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class VariantSpec(BaseModel):
    """Input variant before scoring."""

    id: str
    label: str
    body: str


def arena_state_path(topic: str) -> str:
    cleaned = _clean_topic(topic)
    return f"{cleaned}/{_KNOTICA_DIR}/{ARENA_STATE_FILENAME}"


def arena_history_path(topic: str) -> str:
    cleaned = _clean_topic(topic)
    return f"{cleaned}/{_KNOTICA_DIR}/{ARENA_HISTORY_FILENAME}"


def query_prompt_path(topic: str, *, prefer_override: bool = True) -> str:
    """Vault-relative path written on promote (topic override when preferred)."""
    cleaned = _clean_topic(topic)
    if prefer_override:
        return f"{cleaned}/{PROMPTS_DIR}/query.md"
    return f"{PROMPTS_DIR}/query.md"


def read_arena_state(store: VaultStore, topic: str) -> ArenaState | None:
    path = arena_state_path(topic)
    if not store.exists(path):
        return None
    try:
        return ArenaState.model_validate_json(store.read_text(path))
    except Exception:
        return None


def write_arena_state(
    store: VaultStore,
    vault_root: str | Path,
    state: ArenaState,
    *,
    title: str,
    principal: Principal,
) -> ArenaState:
    """Persist arena state under the vault lock (one commit) as ``principal``.

    Fields a newer build stored are written back; a stored state this build cannot read is
    refused with ``RECORD_UNREADABLE`` and left as it is.
    """
    touched = state.touch()
    path = arena_state_path(touched.topic)
    with VaultTransaction(
        store,
        Path(vault_root),
        TransactionOperation.ARENA_STATE,
        touched.topic,
        title,
        principal=principal,
    ) as txn:
        # Read under the lock, so no other writer's fields are lost between read and commit.
        stored = read_for_rewrite(store, path, ArenaState)
        if isinstance(stored, Unreadable):
            record_unreadable(path, stored.reason)
        txn.write(path, document(stored, touched))
    return touched


def read_arena_history(store: VaultStore, topic: str, *, limit: int = 20) -> list[dict[str, Any]]:
    path = arena_history_path(topic)
    if not store.exists(path):
        return []
    lines = [line for line in store.read_text(path).splitlines() if line.strip()]
    rows: list[dict[str, Any]] = []
    for line in lines[-max(1, limit) :]:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        # A row with no ``scorer_id`` predates scorer provenance. It cannot be
        # shown to have been eval-backed, and the races that existed when it was
        # written were not -- so it is reported as unverified rather than left
        # to be read as a measurement.
        if isinstance(row, dict):
            row.setdefault("scorer_id", None)
            row["unverified"] = row.get("scorer_id") is None
        rows.append(row)
    return rows


def append_arena_history(
    store: VaultStore,
    vault_root: str | Path,
    topic: str,
    entry: dict[str, Any],
    *,
    principal: Principal,
) -> None:
    """Append one JSONL history row (commit) as ``principal``."""
    path = arena_history_path(topic)
    existing = store.read_text(path) if store.exists(path) else ""
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    with VaultTransaction(
        store,
        Path(vault_root),
        TransactionOperation.ARENA_STATE,
        topic,
        "arena history",
        principal=principal,
    ) as txn:
        txn.write(path, existing + line + "\n")


def race_variants(
    store: VaultStore,
    vault_root: str | Path,
    topic: str,
    variants: Sequence[VariantSpec],
    *,
    baseline_scalar: float,
    score: ScoreFn,
    candidate_branch: str | None = None,
    promote_on_win: bool = True,
    scorer: ScorerInfo | None = None,
    baseline_golden_manifest_sha: str | None = None,
    base_body: str | None = None,
    principal: Principal,
) -> ArenaState:
    """Score variants, persist leaderboard, promote winner or mark reverted.

    Promotion writes the winning body to the topic ``query.md`` override when
    ``promote_on_win`` and the best scalar clears ``baseline_scalar``.

    Refuses to score at all -- :attr:`ArenaStage.aborted`, no promotion and no
    revert -- when ``scorer`` cannot be ranked against the baseline. See
    :func:`incomparable_reason` for the two ways that happens.

    ``base_body`` (the prompt the variants rewrote) enables the per-variant
    ``change_summary``/``diff`` fields; without it they stay ``None`` -- the
    race still runs, it just cannot say what each variant changed.

    ``principal`` is recorded on every commit the race makes: its state and
    history as records, a winner's promotion as a decision of that principal.
    """
    cleaned = _clean_topic(topic)
    _reject_duplicate_ids(variants)
    root = Path(vault_root)
    race_id = uuid.uuid4().hex[:12]
    info = scorer or HEURISTIC_SCORER
    board: list[ArenaVariant] = []
    for spec in variants:
        change_summary, diff = _variant_change_fields(base_body, spec.body)
        board.append(
            ArenaVariant(
                id=spec.id,
                label=spec.label,
                status="pending",
                change_summary=change_summary,
                diff=diff,
            )
        )
    state = ArenaState(
        topic=cleaned,
        race_id=race_id,
        stage=ArenaStage.racing,
        baseline_scalar=float(baseline_scalar),
        variants=board,
        candidate_branch=candidate_branch,
        message="racing variants",
        scorer_id=info.id,
        n_examples=info.n_examples,
        golden_manifest_sha=info.golden_manifest_sha,
        provenance_unverified=not (info.golden_manifest_sha and baseline_golden_manifest_sha),
    )

    blocked = incomparable_reason(info, baseline_golden_manifest_sha)
    if blocked is not None:
        # Before the first score, so an unwinnable race costs nothing and
        # discards nothing. The variants stay ``pending``: they were never
        # measured, and marking them ``lost`` would assert a contest happened.
        state = state.model_copy(update={"stage": ArenaStage.aborted, "message": blocked})
        return write_arena_state(
            store, root, state, title=f"arena race {race_id} aborted", principal=principal
        )

    state = write_arena_state(
        store, root, state, title=f"arena race {race_id} start", principal=principal
    )

    bodies = {spec.id: spec.body for spec in variants}
    # Scored rows evolve the pending board row rather than being rebuilt, so
    # fields set at construction (the change summary/diff) survive scoring.
    pending_by_id = {row.id: row for row in board}
    scored: list[ArenaVariant] = []
    for spec in variants:
        scalar = float(score(cleaned, root, spec.body))
        scored.append(
            pending_by_id[spec.id].model_copy(
                update={
                    "scalar": scalar,
                    "status": "scored",
                    "scorer_id": info.id,
                    "n_examples": info.n_examples,
                }
            )
        )
        state = state.model_copy(update={"variants": list(scored) + board[len(scored) :]})
        state = write_arena_state(
            store, root, state, title=f"arena race {race_id} scored {spec.id}", principal=principal
        )

    if not scored:
        state = state.model_copy(
            update={
                "stage": ArenaStage.reverted,
                "message": "no variants to race",
                "variants": [],
            }
        )
        return write_arena_state(
            store, root, state, title=f"arena race {race_id} empty", principal=principal
        )

    best = max(scored, key=lambda row: float(row.scalar or 0.0))
    cleared = _clears_the_baseline(store, cleaned, float(best.scalar or 0.0), baseline_scalar)
    final_variants: list[ArenaVariant] = []
    for row in scored:
        if cleared and row.id == best.id:
            final_variants.append(row.model_copy(update={"status": "winner"}))
        else:
            final_variants.append(row.model_copy(update={"status": "lost"}))

    if cleared and promote_on_win:
        state = state.model_copy(
            update={
                "stage": ArenaStage.promoting,
                "variants": final_variants,
                "winner_id": best.id,
                "winner_scalar": best.scalar,
                "message": f"promoting {best.id}",
            }
        )
        state = write_arena_state(
            store, root, state, title=f"arena race {race_id} promoting", principal=principal
        )
        _promote_prompt(store, root, cleaned, bodies[best.id], principal=principal)
        state = state.model_copy(
            update={
                "stage": ArenaStage.completed,
                "message": f"winner {best.id} cleared baseline",
            }
        )
    else:
        state = state.model_copy(
            update={
                "stage": ArenaStage.reverted,
                "variants": final_variants,
                "winner_id": None,
                "winner_scalar": best.scalar,
                "message": (
                    f"best {best.id}={best.scalar:.4f} did not clear baseline {baseline_scalar:.4f}"
                ),
            }
        )

    state = write_arena_state(
        store, root, state, title=f"arena race {race_id} done", principal=principal
    )
    append_arena_history(
        store,
        root,
        cleaned,
        {
            "race_id": race_id,
            "topic": cleaned,
            "stage": state.stage.value,
            "baseline_scalar": baseline_scalar,
            "winner_id": state.winner_id,
            "winner_scalar": state.winner_scalar,
            "variants": [row.model_dump(mode="json") for row in state.variants],
            "candidate_branch": candidate_branch,
            "scorer_id": info.id,
            "n_examples": info.n_examples,
            "golden_manifest_sha": info.golden_manifest_sha,
            "provenance_unverified": state.provenance_unverified,
            "finished_at": datetime.now(UTC).isoformat(),
        },
        principal=principal,
    )
    return state


def _clears_the_baseline(
    store: VaultStore, topic: str, best_scalar: float, baseline_scalar: float
) -> bool:
    """Whether the best variant is better than the baseline the race ran against.

    The band the topic holds and the golden set in force are read here, at the decision,
    so the band's applicability is judged on both; with no band in use only a variant
    strictly above the baseline clears, and a scalar that is not a finite number never does.
    """
    stored = read_loop_state(store, topic) or empty_loop_state(topic)
    verdict = verdict_against(
        Member.ARENA_CLEARANCE,
        stored,
        reading=best_scalar,
        reference=float(baseline_scalar),
        golden_in_force=read_golden_manifest_sha(store, topic),
    )
    return passes(Member.ARENA_CLEARANCE, verdict)


def incomparable_reason(scorer: ScorerInfo, baseline_golden_manifest_sha: str | None) -> str | None:
    """Why this scorer's scalars cannot be ranked against the gate baseline.

    ``None`` means the race is meaningful. Two ways it is not:

    1. **The scorer is not eval-backed.** A heuristic emits numbers on its own
       scale. Comparing them to an eval-derived baseline is a category error
       that reads as a legitimate loss.
    2. **The golden sets differ.** Two eval scalars are only rankable when they
       answer the same questions, so a baseline measured on a different frozen
       set -- or on an unrecorded one -- cannot bound this race. Unknown counts
       as different, for the same reason it does everywhere else here: absence
       of evidence is not evidence of sameness.
    """
    if not scorer.comparable_to_eval:
        return (
            f"arena aborted: scorer {scorer.id!r} does not produce eval-comparable scalars, "
            "so no ranking against the gate baseline would be meaningful. Enable the "
            "eval-backed scorer to race against the gate."
        )
    if not scorer.golden_manifest_sha or not baseline_golden_manifest_sha:
        # Unknown, not mismatched -- and here that resolves toward racing, which
        # is the opposite of how :mod:`knotica.core.gate_inputs` treats an
        # unknown component. The costs are not symmetric. There, proceeding
        # replays a verdict that reports a measurement nobody took; the fallback
        # is one extra eval. Here, refusing disables the topic's self-healing
        # outright -- and would do so for every baseline frozen before this
        # provenance was recorded at all. So the race runs and says its
        # provenance is unverified, rather than silently not running.
        return None
    if scorer.golden_manifest_sha != baseline_golden_manifest_sha:
        return (
            f"arena aborted: the baseline was measured on golden set "
            f"{baseline_golden_manifest_sha[:12]} but this race scores against "
            f"{scorer.golden_manifest_sha[:12]}; the two are not comparable. Re-freeze "
            "the baseline against the current golden set, then race again."
        )
    return None


#: Unified-diff cap per variant: generous for a prompt file, but a hard bound
#: so one runaway mutation cannot bloat the persisted state or the wire.
_DIFF_MAX_LINES = 400


def _variant_change_fields(base_body: str | None, body: str) -> tuple[str | None, str | None]:
    """Diff-derived ``(change_summary, diff)`` for one variant, or ``(None, None)``.

    Derived from the two bodies -- never from a mutator's account of itself.
    The summary leads with the first added heading (or first added line) so a
    reader can tell variants apart without opening the diff.
    """
    if base_body is None:
        return None, None
    raw = list(
        difflib.unified_diff(
            base_body.splitlines(),
            body.splitlines(),
            fromfile="query.md (current)",
            tofile="variant",
            lineterm="",
        )
    )
    added = [
        line[1:].strip() for line in raw if line.startswith("+") and not line.startswith("+++")
    ]
    removed_n = sum(1 for line in raw if line.startswith("-") and not line.startswith("---"))
    added_nonempty = [line for line in added if line]
    lead = next((line for line in added_nonempty if line.startswith("#")), "") or (
        added_nonempty[0] if added_nonempty else ""
    )
    summary = f"+{len(added)} / -{removed_n} lines vs the current prompt"
    summary += f" — first change: {lead[:120]!r}" if lead else " — no textual change"
    if len(raw) > _DIFF_MAX_LINES:
        raw = raw[:_DIFF_MAX_LINES] + [f"… diff truncated at {_DIFF_MAX_LINES} lines"]
    return summary, "\n".join(raw)


def generate_variant_bodies(
    base_body: str,
    *,
    n: int = 4,
    mutator: Callable[[str, int], str] | None = None,
) -> list[VariantSpec]:
    """Build N variant specs from ``base_body``.

    Default mutator appends a small numbered instruction tweak (deterministic,
    no LLM) so tests and demos can race without network. Production passes an
    LLM-backed mutator.
    """
    mutate = mutator or _default_mutator
    return [
        VariantSpec(id=f"v{i + 1}", label=f"variant-{i + 1}", body=mutate(base_body, i))
        for i in range(max(1, n))
    ]


def load_base_query_body(store: VaultStore, topic: str) -> str:
    """Resolved ``query.md`` body for ``topic`` (override or root default)."""
    return resolve_prompt(store, "query", topic).body


def _promote_prompt(
    store: VaultStore, vault_root: Path, topic: str, body: str, *, principal: Principal
) -> None:
    path = query_prompt_path(topic, prefer_override=True)
    payload = body if body.endswith("\n") else body + "\n"
    with VaultTransaction(
        store,
        vault_root,
        TransactionOperation.ARENA_PROMOTE,
        topic,
        "arena promote query.md",
        principal=principal,
    ) as txn:
        txn.write(path, payload)


def _default_mutator(body: str, index: int) -> str:
    tweak = (
        f"\n\n## Arena variant tweak {index + 1}\n"
        "Prefer shorter answers and keep citation discipline strict.\n"
    )
    return body.rstrip() + tweak


def heuristic_arena_score(topic: str, root: Path, body: str) -> float:
    """Default arena scorer — no LLM; citation-preserving prompts score higher.

    Demo-safe and deterministic. Real eval-backed scoring can replace this later
    without changing the LoopRunner / dashboard contract.
    """
    del topic, root
    text = body.lower()
    score = 0.40
    if "citation discipline is mandatory" in text:
        score += 0.28
    if "prefer shorter answers" in text and "citation" in text:
        score += 0.06
    if "do not invent sources" in text or "cite" in text:
        score += 0.04
    for index in range(1, 9):
        if f"arena variant tweak {index}" in text:
            score += 0.01 * index
            break
    if "citation discipline is mandatory" not in text and "citations" not in text:
        score = min(score, 0.42)
    return min(0.99, score)


def _reject_duplicate_ids(variants: Sequence[VariantSpec]) -> None:
    """Refuse a variant set whose ids collide.

    Scored rows are looked up by id to inherit their pending row's
    ``change_summary``/``diff``, so a duplicate id silently attributes one
    variant's change to the other -- wrong provenance on the one field that
    survives once the bodies are gone. Reachable from a caller-supplied
    ``--arena-variants`` file, so it is an argument error, not an assertion.
    """
    counts = Counter(spec.id for spec in variants)
    duplicates = sorted(variant_id for variant_id, count in counts.items() if count > 1)
    if duplicates:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"arena variant ids must be unique; duplicated: {', '.join(duplicates)}",
            fix="Give every variant its own id in the variants file.",
        )


def _clean_topic(topic: str) -> str:
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned or cleaned in {".", ".."}:
        raise ValueError(f"topic must be a single path segment, got {topic!r}")
    return cleaned
