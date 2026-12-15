"""The ``wiki_status`` attention view: every topic's actionable counts, on a hard budget.

Pulled out of :mod:`knotica.core.status` so the cross-topic inbox has one home
that the dashboard's Home rail and ``knotica status --nudge`` both read through
the served payload. Pure reads over a :class:`~knotica.store.VaultStore`: small
file reads per topic, one git history read per vault, no lock, no mutation.

The canary is read through :mod:`knotica.core.status_canary` and nowhere else;
this module opens no canary file of its own.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from knotica.core.arena import read_arena_state
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.lint import LOG_PATH
from knotica.core.loop_heartbeat import read_runner_liveness
from knotica.core.loop_state import LoopState, read_loop_state
from knotica.core.metrics import last_eval_summary, read_last_metrics
from knotica.core import status_canary
from knotica.core.records import parse_log_entries
from knotica.core.status_counts import (
    gap_block,
    golden_count,
    is_compile_ready,
    suggestion_block,
)
from knotica.core.status_noise import _baseline_unreachable
from knotica.core.topics import topic_directories
from knotica.core.touch_metric import read_touch_metric, touch_metric_payload
from knotica.core.trainset import count_query_train_examples
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = [
    "LINT_STALE_AFTER_DAYS",
    "attention_arena_block",
    "attention_row",
    "attention_status",
    "last_lint",
    "last_lint_status",
]

#: Days after which the last recorded mechanical lint counts as stale. The
#: attention view reports staleness against this instead of re-walking the
#: vault, so the threshold is a server-side policy the client only renders.
#: 7 is a policy default, not a measurement: one human working week -- a vault
#: whose last lint predates the week you are working in has plausibly drifted.
#: Tune it when real usage shows the attention row nagging too early or too
#: late; it gates a *hint*, never an action.
LINT_STALE_AFTER_DAYS = 7

#: Log ops that count as a lint run for the "last lint" readout.
_LINT_OPS = frozenset({"lint", "lint_check"})


def attention_status(
    store: VaultStore, vault_path: Path, vault_name: str, *, schema_version: int
) -> dict[str, Any]:
    """The ``view="attention"`` payload: the cross-topic inbox, on a hard budget.

    Reports, for every topic in the vault, the honest fields its two consumers
    -- ``knotica status --nudge`` and the dashboard's Home rail -- derive the
    same eight attention signals from: pending suggestions,
    refused-awaiting-rework, open gaps with no discovery yet, open gaps the
    vault already answers, an aborted arena race, compile-readiness, runner
    liveness, and an unreachable gate baseline.
    Which of them *means* a row is the client's call, so this docstring names
    the fields, never the rules -- ``cli/status.py`` and
    ``dashboard/src/lanes/home/attentionRows.ts`` are where a signal is added.

    Three costs ``view="summary"`` pays are deliberately *not* paid here
    (dec-092), because a projection that costs what summary costs is not a
    projection:

    * **No mechanical lint walk.** ``last_lint`` reports the newest recorded
      lint date and whether it has gone stale; no ``lint_vault`` pass runs.
    * **No note-anchor resolution.** The drift row is a marker only, with no
      computed count -- it pays for itself on expansion, not on every poll.
    * **One git subprocess, whatever the topic count**: the single history read
      behind ``human_touch``. Every other field is a small file read, so the
      whole-vault cost grows only in the number of topics, never in git spawns.

    Runner liveness reads :func:`~knotica.core.loop_heartbeat.read_runner_liveness`
    per topic -- the same producer ``service.manager.status()`` uses -- rather
    than the summary's gate-and-loop readout, whose multi-topic branch reports
    every topic dead unconditionally. A wrong answer is worse than an absent one.

    The ``topic`` argument the other views scope by is ignored: "which topics
    need me?" has no single-topic reading. ``schema_version`` is the envelope's
    version, which the dispatcher in :mod:`knotica.core.status` owns.
    """
    rows = [
        attention_row(
            store,
            vault_path,
            name,
            loop_state=read_loop_state(store, name),
            golden_in_force=read_golden_manifest_sha(store, name),
        )
        for name in topic_directories(store)
    ]
    return {
        "schema_version": schema_version,
        "vault_name": vault_name,
        "topics": rows,
        "totals": {
            "topics": len(rows),
            "pending": sum(row["suggestions"]["pending"] for row in rows),
            "refused_awaiting_rework": sum(
                row["suggestions"]["refused_awaiting_rework"] for row in rows
            ),
            "compile_ready": sum(1 for row in rows if row["compile_ready"]),
            "runners_alive": sum(1 for row in rows if row["runner"]["alive"]),
        },
        "last_lint": last_lint_status(store),
        "human_touch": touch_metric_payload(read_touch_metric(VaultVcs(vault_path))),
        # Marker, never a count: resolving drift means resolving every note's
        # anchor, which is exactly the cost this view exists to avoid.
        "drift": {"default_collapsed": True, "count": None},
    }


def attention_row(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    *,
    loop_state: LoopState | None,
    golden_in_force: str | None,
) -> dict[str, Any]:
    """One topic's attention row -- small file reads only, no git, no lint.

    ``loop_state`` and ``golden_in_force`` are read once per topic by the caller
    and handed in, so the row spends no read of its own on either.

    Counted at the store's read methods (``exists``, ``read_text``, ``list_dir``), a vault
    costs 3 reads and a topic with no canary 12, the canary folder's ``exists`` among them,
    plus 4 for a golden set (its file, and its manifest, which two places read). A topic with a
    canary whose band is in use and no look on record costs 29: the 12, then the canary's two
    files and the other sets' digests, ``state.json``, the folders of readings and
    measurements, and the main side's records (the loop state is read once, for both). Each
    look then adds 2 reads for the first (the folder's listing and the look) and 1 for each
    after, and a measurement the same.
    Not counted: the runner's heartbeat file and the one git read of the touch metric. All stay
    inside the dec-092 budget: no git subprocess per topic, no lint walk, no note-anchor
    resolution, and cost linear in topic count and in the looks a canary has.

    The ``gaps`` block's ``answered_in_vault`` costs nothing beyond that same
    read: it counts open gaps carrying the drain's ``answered_in_vault_at``
    stamp, a field the drain persisted precisely so this view never has to
    re-run discovery to learn it (td-070).

    They exist because "needs a human" conditions reached Home through no
    signal at all. A topic with open gaps and no suggestions -- because
    discovery never ran against them -- tripped none of the four original
    branches, so Home reported "nothing needs you" while the gap queue rotted.
    An arena race refused before scoring is a *stopped* pipeline that was
    visible only to someone already standing in Improve -> Heal on that topic.
    And a baseline the default branch cannot measure up to fails every
    candidate by construction while Home stayed silent -- a field report found
    exactly that topic reading "nothing needs you" as its whole pipeline
    jammed.

    Only the honest numbers are returned; whether they *mean* a row is the
    client's call, exactly as every other attention signal is derived
    client-side.
    """
    trainset_n = count_query_train_examples(store, topic)
    gaps = gap_block(store, topic)
    return {
        "topic": topic,
        "suggestions": suggestion_block(store, topic),
        "gaps": {
            "open_total": gaps["open_total"],
            "answered_in_vault": gaps["answered_in_vault"],
        },
        "compile_ready": is_compile_ready(trainset_n, golden_count(store, topic)),
        "runner": read_runner_liveness(vault_path, topic),
        "arena": attention_arena_block(store, topic),
        "gate": {
            "baseline_unreachable": _baseline_unreachable(
                topic,
                last_eval_summary(read_last_metrics(store, topic)),
                loop_state,
                golden_in_force,
            )
        },
        "canary_alarm": status_canary.attention_alarm(
            status_canary.canary_report(store, topic, loop_state)
        ),
    }


def attention_arena_block(store: VaultStore, topic: str) -> dict[str, Any]:
    """The topic's last arena stage, or null when no race was ever recorded.

    One small file read; no git, no scoring, no variant resolution. The *stage
    word* is all this returns -- whether an ``aborted`` race needs a decision is
    the client's call. A corrupt or absent state file reads as ``None`` via
    :func:`~knotica.core.arena.read_arena_state`, which is the honest answer:
    "no race we can speak for", never a guessed stage.
    """
    state = read_arena_state(store, topic)
    return {"stage": state.stage.value if state is not None else None}


def last_lint_status(store: VaultStore, *, today: date | None = None) -> dict[str, Any]:
    """Last recorded lint date and its staleness -- read from the log, not re-walked.

    A vault that has never been linted, and one whose recorded date cannot be
    parsed, are both reported stale with a null age: "unknown" would invite a
    surface to render nothing, and never-linted is precisely the case that
    warrants attention.
    """
    recorded = last_lint(store)
    reference = today if today is not None else datetime.now(UTC).date()
    try:
        age_days = (reference - date.fromisoformat(recorded or "")).days
    except ValueError:
        return {"date": recorded, "age_days": None, "stale": True}
    return {"date": recorded, "age_days": age_days, "stale": age_days >= LINT_STALE_AFTER_DAYS}


def last_lint(store: VaultStore) -> str | None:
    """Return the latest recorded lint date from ``log.md``, or ``None``."""
    if not store.exists(LOG_PATH):
        return None
    try:
        entries = parse_log_entries(store.read_text(LOG_PATH))
    except ValueError:
        return None
    lint_dates = [entry.date for entry in entries if entry.op in _LINT_OPS]
    return max(lint_dates) if lint_dates else None
