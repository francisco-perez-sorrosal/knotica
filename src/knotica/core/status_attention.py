"""The ``wiki_status`` attention view: every topic's actionable counts, on a hard budget.

Pulled out of :mod:`knotica.core.status` so the cross-topic inbox has one home
that the dashboard's Home rail and ``knotica status --nudge`` both read through
the served payload. Pure reads over a :class:`~knotica.store.VaultStore`: small
file reads per topic, a fixed set of git reads per vault, no lock, no mutation.

What needs a person is decided here, once per topic, by the rule of
:mod:`knotica.core.attention_signals` over the very fields the row answers.

The canary is read through :mod:`knotica.core.status_canary` and nowhere else;
this module opens no canary file of its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from knotica.core.arena import read_arena_state
from knotica.core.attention_signals import AttentionFacts, Signal, render_signals, signals_of
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.lint import LOG_PATH
from knotica.core.loop_heartbeat import read_runner_liveness
from knotica.core.loop_state import LoopState, loop_state_path, read_loop_state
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
from knotica.core.unattended_facts import (
    LoopStateDrift,
    TopicUnattended,
    VaultHistoryFacts,
    flagged_by_topic,
    instrument_drift,
)
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vcs import VaultVcs
from knotica.store import VaultStore

__all__ = [
    "LINT_STALE_AFTER_DAYS",
    "AttentionReading",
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

    Reports, for every topic in the vault, the honest fields behind what needs
    a person -- pending suggestions, refused-awaiting-rework, open gaps with no
    discovery yet, open gaps the vault already answers, an aborted arena race,
    an unreachable gate baseline, a fired canary alarm, compile-readiness and
    runner liveness -- and, as ``signals``, the rows the rule of
    :mod:`knotica.core.attention_signals` decides from those same fields. The
    rule is the server's; a surface draws its rows and words, never its own
    decision, and a kind is added in that module, nowhere else.

    Three costs ``view="summary"`` pays are deliberately *not* paid here
    (dec-092), because a projection that costs what summary costs is not a
    projection:

    * **No mechanical lint walk.** ``last_lint`` reports the newest recorded
      lint date and whether it has gone stale; no ``lint_vault`` pass runs.
    * **No note-anchor resolution.** The drift row is a marker only, with no
      computed count -- it pays for itself on expansion, not on every poll.
    * **A fixed number of git subprocesses, whatever the topic count**: the history
      read behind ``human_touch`` and the vault's history read once for the two
      unattended kinds (:func:`~knotica.core.unattended_read.read_vault_history`, at
      most eight processes). Every other field is a small file read, so the
      whole-vault cost grows only in the number of topics, never in git spawns.

    Runner liveness reads :func:`~knotica.core.loop_heartbeat.read_runner_liveness`
    per topic -- the same producer ``service.manager.status()`` uses -- rather
    than the summary's gate-and-loop readout, whose multi-topic branch reports
    every topic dead unconditionally. A wrong answer is worse than an absent one.

    The ``topic`` argument the other views scope by is ignored: "which topics
    need me?" has no single-topic reading. ``schema_version`` is the envelope's
    version, which the dispatcher in :mod:`knotica.core.status` owns.
    """
    vcs = VaultVcs(vault_path)
    names = topic_directories(store)
    history = read_vault_history(vcs, names)
    rows = [
        attention_row(
            store,
            vault_path,
            name,
            loop_state=read_loop_state(store, name),
            golden_in_force=read_golden_manifest_sha(store, name),
            history=history,
        ).rendered
        for name in names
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
        "human_touch": touch_metric_payload(read_touch_metric(vcs)),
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
    history: VaultHistoryFacts | HistoryUnavailable,
) -> AttentionReading:
    """One topic's attention row -- small file reads only, no git, no lint.

    ``loop_state``, ``golden_in_force`` and ``history`` (the vault's, read once for all its
    topics) are handed in by the caller, so the row spends no read of its own on any of them.
    A ``loop_state`` of ``None`` is an absent file or one that cannot be parsed, and the row
    tells them apart by one ``exists`` only when that decides whether the loop state moved.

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

    The signals cost no read at all: they are decided from the fields just
    read, so a row's ``signals`` and the numbers beside them cannot disagree.
    """
    trainset_n = count_query_train_examples(store, topic)
    gaps = gap_block(store, topic)
    fields: dict[str, Any] = {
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
    return AttentionReading.of(fields, _unattended_of(store, topic, loop_state, history))


def _unattended_of(
    store: VaultStore,
    topic: str,
    head: LoopState | None,
    history: VaultHistoryFacts | HistoryUnavailable,
) -> TopicUnattended:
    """The two counts of the unattended kinds; both zero when the vault's history was not read.

    A head loop state that cannot be parsed is not an absent one: read as empty it would look
    like a band removed, so it raises no part of the loop state.
    """
    if isinstance(history, HistoryUnavailable):
        return TopicUnattended(drift_parts=0, flagged=0)
    parts = instrument_drift(history, topic, head)
    if (
        head is None
        and any(isinstance(part, LoopStateDrift) for part in parts)
        and store.exists(loop_state_path(topic))
    ):
        parts = frozenset(part for part in parts if not isinstance(part, LoopStateDrift))
    return TopicUnattended(
        drift_parts=len(parts), flagged=len(flagged_by_topic(history).get(topic, ()))
    )


@dataclass(frozen=True)
class AttentionReading:
    """One topic's attention as read once: the facts, the rule's rows over them, the answer.

    ``rendered`` is the row the view answers: every field it held before the
    rule moved to the server, then ``signals``. Build it with :meth:`of`, which
    takes the facts from those fields themselves and the two unattended counts beside them.
    """

    facts: AttentionFacts
    signals: tuple[Signal, ...]
    rendered: dict[str, Any]

    @classmethod
    def of(cls, fields: Mapping[str, Any], unattended: TopicUnattended) -> AttentionReading:
        facts = _facts_of(fields, unattended)
        signals = signals_of(facts)
        return cls(facts, signals, {**fields, "signals": render_signals(signals)})


def _facts_of(fields: Mapping[str, Any], unattended: TopicUnattended) -> AttentionFacts:
    """The facts the rule reads: the row's own fields, and the history's two counts."""
    suggestions, gaps = fields["suggestions"], fields["gaps"]
    return AttentionFacts(
        refused_awaiting_rework=suggestions["refused_awaiting_rework"],
        pending=suggestions["pending"],
        suggestions_total=suggestions["total"],
        open_gaps=gaps["open_total"],
        answered_in_vault=gaps["answered_in_vault"],
        arena_stage=fields["arena"]["stage"],
        # The finding is an object naming both scalars, or null when withheld.
        baseline_unreachable=fields["gate"]["baseline_unreachable"] is not None,
        canary_alarm=fields["canary_alarm"],
        compile_ready=fields["compile_ready"],
        runner_alive=fields["runner"]["alive"],
        instrument_drift_parts=unattended.drift_parts,
        flagged_commits=unattended.flagged,
    )


def attention_arena_block(store: VaultStore, topic: str) -> dict[str, Any]:
    """The topic's last arena stage, or null when no race was ever recorded.

    One small file read; no git, no scoring, no variant resolution. The *stage
    word* is all this returns; whether that stage needs a person is the rule's
    call, in :mod:`knotica.core.attention_signals`. A corrupt or absent state
    file reads as ``None`` via :func:`~knotica.core.arena.read_arena_state`,
    which is the honest answer: "no race we can speak for", never a guessed
    stage.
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
