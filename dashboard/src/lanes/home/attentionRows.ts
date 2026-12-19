import type {
  AttentionKind,
  AttentionRow,
  AttentionStatus,
  AttentionTopicRow,
  AttentionUrgency,
  Signal,
} from "../../types";
import { spaced } from "../../overview/overviewWords";
import { isAttentionKind } from "./attentionMeta";
import { narrate, type Grounded } from "./attentionNarration";

/**
 * One Home row per signal the server answers for a topic, in the answer's
 * order. Whether a signal holds, its urgency and its lane are the server's
 * decision (`core/attention_signals.py`); nothing here re-derives them from the
 * topic's other fields, which only supply the words. The overview shows every
 * signal the server counts, so Home does too: one this build does not know is
 * told as its kind, with no detail of its own.
 */
export function deriveAttentionRows(payload: AttentionStatus): AttentionRow[] {
  return payload.topics.flatMap((topic) =>
    topic.signals.map((signal) => rowOf(payload.vault_name, topic, signal)),
  );
}

// The one place a signal is read into a row, and so the one place a signal the
// build cannot word is decided: an unknown kind, or a known one missing the
// field its words rest on, is told as its kind and never thrown from a render.
function rowOf(
  vault: string,
  topic: AttentionTopicRow,
  signal: Signal,
): AttentionRow {
  const { kind, lane } = signal;
  const urgency = urgencyOf(signal);
  const grounded = isAttentionKind(kind)
    ? ground(kind, topic, { vault, count: signal.count })
    : null;
  return {
    topic: topic.topic,
    lane,
    urgency,
    kind,
    narration: grounded ? narrate(grounded) : spaced(kind),
    action: urgency === "running" ? "Watch" : "Open",
  };
}

// What the server did not rank is read as the most urgent class, never as one
// that can wait; the overview's words fall back the same way.
const UNRANKED_URGENCY: AttentionUrgency = "blocked";

function urgencyOf({ urgency }: Signal): AttentionUrgency {
  return Object.hasOwn(URGENCY_RANK, urgency) ? urgency : UNRANKED_URGENCY;
}

/** What the two repair kinds are told from: the signal's own count, and the
 * vault the answer was read from (the preview command names it). */
interface SignalFacts {
  vault: string;
  count: number;
}

/** The topic's fields a kind is told from, or `null` when one is missing. */
function ground(
  kind: AttentionKind,
  topic: AttentionTopicRow,
  { vault, count }: SignalFacts,
): Grounded | null {
  const { suggestions, gaps, gate, canary_alarm } = topic;
  switch (kind) {
    case "refused_rework":
      return { kind, count: suggestions.refused_awaiting_rework };
    case "pending_suggestions":
      return { kind, count: suggestions.pending };
    case "gaps_awaiting_discovery":
      return { kind, count: gaps.open_total };
    case "gaps_answered_in_vault":
      return gaps.answered_in_vault
        ? { kind, count: gaps.answered_in_vault }
        : null;
    case "baseline_unreachable": {
      const unreachable = gate?.baseline_unreachable;
      return unreachable
        ? {
            kind,
            baseline: unreachable.baseline,
            lastScalar: unreachable.last_scalar,
          }
        : null;
    }
    case "canary_alarm":
      return canary_alarm
        ? { kind, message: canary_alarm.message, fix: canary_alarm.fix }
        : null;
    case "instrument_changed":
    case "unattended_commits":
      return { kind, count, vault };
    case "arena_aborted":
    case "compile_ready":
    case "runner_active":
      return { kind };
  }
}

/** Display priority per urgency class -- lower sorts first. */
const URGENCY_RANK: Record<AttentionUrgency, number> = {
  blocked: 0,
  waiting: 1,
  running: 2,
};

/**
 * Orders `deriveAttentionRows`'s flat output for display: blocked outranks
 * waiting outranks running -- stopped pipelines first, then things awaiting
 * a decision, then things merely running unattended. Stable within a class
 * (`Array.prototype.sort` is spec-guaranteed stable since ES2019), so a
 * cross-topic interleave keeps each class in the answer's own topic order
 * rather than re-sorting by topic name. Returns a new array; never mutates
 * `rows`.
 */
export function sortAttentionRows(rows: AttentionRow[]): AttentionRow[] {
  return [...rows].sort(
    (a, b) => URGENCY_RANK[a.urgency] - URGENCY_RANK[b.urgency],
  );
}
