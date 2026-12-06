"""Race prompt variants and dispatch on the winner outcome.

Extracted from :mod:`knotica.core.loop` — shared by the post-observation-
regression heal and the post-gate-fail candidate heal, both of which build
variants identically, race with the same ``promote_on_win`` contract, and
compute the winner the same way. They differ only in ``candidate_branch``
(``None`` for a regression heal, the wound branch for a gate-fail heal) and
in what the win/lose branches do afterward — expressed by the two callbacks.

Zero runtime dependency on :mod:`knotica.core.loop`: the ``LoopCycleResult``
return type is only referenced under ``TYPE_CHECKING`` to avoid a runtime
import cycle.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from knotica.core.arena import (
    ArenaStage,
    ArenaState,
    ScoreFn,
    ScorerInfo,
    VariantSpec,
    generate_variant_bodies,
    load_base_query_body,
    race_variants,
)
from knotica.core.best_effort import best_effort
from knotica.core.principal import Principal
from knotica.store import VaultStore

if TYPE_CHECKING:
    from knotica.core.loop import LoopCycleResult

__all__ = ["run_arena_and_resolve"]


def run_arena_and_resolve(
    *,
    store: VaultStore,
    root: Path,
    topic: str,
    arena_score: ScoreFn | None,
    arena_variants: list[VariantSpec] | None,
    arena_scorer_info: ScorerInfo | None = None,
    arena_n: int,
    candidate_branch: str | None,
    baseline: float,
    on_win: Callable[[ArenaState], "LoopCycleResult"],
    on_lose: Callable[[ArenaState], "LoopCycleResult"],
    principal: Principal | None = None,
) -> "LoopCycleResult":
    """Generate prompt variants, race them, and dispatch on the winner outcome.

    The caller writes the ``racing`` state before calling this helper (the
    pre-set state args that genuinely diverge between the two call sites).
    ``principal`` is recorded on every commit the race makes; this helper makes
    none of its own.
    """
    assert arena_score is not None
    # The base body is what the per-variant change summary/diff is derived
    # against, so it is wanted on both paths -- but only the generate path
    # genuinely *requires* it. A caller that brought its own bodies has already
    # routed around the vault's prompt defaults, and ``race_variants`` documents
    # ``base_body=None`` as a degradation (no summary, no diff) rather than a
    # reason to abort the race, so an absent default must not become one.
    base_body: str | None
    if arena_variants is None:
        base_body = load_base_query_body(store, topic)
        variants = generate_variant_bodies(base_body, n=arena_n)
    else:
        base_body = _optional_base_body(store, topic)
        variants = arena_variants
    arena = race_variants(
        store,
        root,
        topic,
        variants,
        baseline_scalar=baseline,
        score=arena_score,
        candidate_branch=candidate_branch,
        promote_on_win=True,
        scorer=arena_scorer_info,
        baseline_golden_manifest_sha=_baseline_manifest_sha(store, topic),
        base_body=base_body,
        principal=principal,
    )
    won = arena.stage == ArenaStage.completed and arena.winner_id is not None
    return on_win(arena) if won else on_lose(arena)


def _optional_base_body(store: VaultStore, topic: str) -> str | None:
    """The topic's base query prompt, or ``None`` when the vault has no default."""
    body: str | None = None
    with best_effort():
        body = load_base_query_body(store, topic)
    return body


def _baseline_manifest_sha(store: VaultStore, topic: str) -> str | None:
    """Golden set the gate baseline was measured on (``None`` when unrecorded).

    Read here rather than passed down from the caller so both heal paths get it
    without either having to remember -- the same reasoning the loop factory
    applies to ``arena_score`` itself.
    """
    from knotica.core.loop_state import read_loop_state

    state = read_loop_state(store, topic)
    return state.baseline_golden_manifest_sha if state is not None else None
