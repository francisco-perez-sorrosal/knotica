/**
 * Home-lane wire shapes: the cross-topic attention inbox.
 *
 * Re-exported verbatim from `src/types.ts`, so
 * `import type { X } from "../../types"` still resolves.
 */

import type { CanaryAlarmFired, Signal } from "../../types";

// ---------------------------------------------------------------------------
// Home's cross-topic attention inbox (`dec-092`) --
// `wiki_status(view="attention")`'s wire contract.
// ---------------------------------------------------------------------------

/** Recognized `wiki_status` `view` values the dashboard calls today -- mirrors
 * `core/status.py::VALID_STATUS_VIEWS`, minus the two views (`scope`,
 * `process_model`) no client surface calls yet. */
export type StatusView = "summary" | "attention";

export interface AttentionSuggestions {
  pending: number;
  refused_awaiting_rework: number;
  /** Every suggestion ever recorded for the topic, whatever its status. What
   * lets a client tell "discovery has never run here" apart from "discovery ran
   * and everything it proposed has been dealt with" -- identical through the
   * per-status counts alone. */
  total: number;
}

export interface AttentionTopicRow {
  topic: string;
  suggestions: AttentionSuggestions;
  /** Open gap records, all fault classes. A filed gap with nothing proposed
   * against it is a stalled queue that no other signal reports.
   * `answered_in_vault` counts the open gaps a drain stamped
   * `answered_in_vault_at` — every source it could find for them is already
   * stored, so the fault is retrieval or linking, not acquisition. Optional
   * because a server predating the stamp omits it. */
  gaps: { open_total: number; answered_in_vault?: number };
  compile_ready: boolean;
  runner: { alive: boolean };
  /** The topic's last arena stage, or `null` when no race was ever recorded --
   * "no race we can speak for", never a guessed stage. Home does not read it:
   * whether an aborted race needs a person is the server's call, sent in
   * `signals`. */
  arena: { stage: string | null };
  /** `baseline_unreachable` is the server's finding that the frozen gate
   * baseline exceeds what the default branch itself measures -- a bar nothing
   * can clear, so the topic's whole pipeline is jammed. `null` when the bar is
   * reachable (or unknowable: cross-instrument, probe-anchored, unevaluated).
   * Optional: a `baseline_unreachable` signal without it is told as its kind. */
  gate?: {
    baseline_unreachable: { baseline: number; last_scalar: number } | null;
  };
  /** The canary's alarm exactly as the server sent it -- `null` unless the
   * alarm is fired. Optional: a `canary_alarm` signal without it is told as its
   * kind. */
  canary_alarm?: CanaryAlarmFired | null;
  /** The rows the server's rule raised for this topic, in its own order: the
   * one decision of what needs a person, shared with the overview and the
   * nudge. The fields above only supply the words a row is told in. */
  signals: Signal[];
}

/** The vault's human-touch metric, as `core/touch_metric.py::touch_metric_payload`
 * sends it. `reason` is for logs, never for display; `touches_per_change` is
 * `null` until a change is attributed. */
export type HumanTouch =
  | {
      state: "measured";
      touches: number;
      attributed_changes: number;
      unattributed_changes: number;
      touches_per_change: number | null;
    }
  | { state: "unavailable"; reason: string };

/** The `view="attention"` payload -- every topic's actionable signals plus
 * vault-level `last_lint` staleness and a drift marker (never a count; see
 * `AttentionRow`'s own docblock for why). */
export interface AttentionStatus {
  schema_version: number;
  vault_name: string;
  topics: AttentionTopicRow[];
  totals: {
    topics: number;
    pending: number;
    refused_awaiting_rework: number;
    compile_ready: number;
    runners_alive: number;
  };
  last_lint: { date: string | null; age_days: number | null; stale: boolean };
  /** Marker, never a count -- resolving drift means resolving every note's
   * anchor, the exact cost the `attention` view exists to avoid paying
   * unconditionally. */
  drift: { default_collapsed: boolean; count: number | null };
  /** Absent from a server that predates the metric. */
  human_touch?: HumanTouch;
}

export type AttentionUrgency = "blocked" | "waiting" | "running";

/** The kinds of signal Home has words and a destination for -- the server's
 * `SignalKind`, one entry each in `attentionMeta.ts`'s per-row rationale (why
 * it is queued, what acting on it unfolds). Never derived from `urgency`/`lane`
 * (five kinds share `waiting`, four share `fill`). */
export type AttentionKind =
  | "refused_rework"
  | "pending_suggestions"
  | "gaps_awaiting_discovery"
  | "gaps_answered_in_vault"
  | "compile_ready"
  | "arena_aborted"
  | "baseline_unreachable"
  | "canary_alarm"
  | "runner_active"
  | "instrument_changed"
  | "unattended_commits";

/** One actionable row `deriveAttentionRows` emits -- one per signal the
 * server answers, not one per topic. `kind` and `lane` are the server's words,
 * which a newer server may extend past `AttentionKind` and the six lanes (a
 * row's `lane` is `fill`, `improve` or `tend` today); the
 * row's `[Open]`/`[Watch]` button routes by them where this build knows them
 * (`attentionMeta.ts::anchorOf`). */
export interface AttentionRow {
  topic: string;
  lane: string;
  urgency: AttentionUrgency;
  kind: string;
  narration: string;
  action: "Open" | "Watch";
}
