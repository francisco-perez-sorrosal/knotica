import type { AttentionKind, AttentionTopicRow } from "../../types";

/** The card's own label for the fix sentence, so the two surfaces agree. */
const WHAT_TO_DO_LABEL = "What to do next:";

const SCALAR_DIGITS = 4;

type Narrate = (topic: AttentionTopicRow) => string;

/**
 * The Home lane's words for each signal the server raises.
 *
 * The server decides that a signal holds; this table only words it, reading
 * the fields the `attention` view answers beside the signal. A kind with no
 * entry is a compile error, so a signal added on the server cannot reach Home
 * unworded.
 */
const NARRATIONS: Record<AttentionKind, Narrate> = {
  refused_rework: (topic) =>
    `${topic.suggestions.refused_awaiting_rework} suggestion(s) refused, awaiting rework.`,
  pending_suggestions: (topic) =>
    `${topic.suggestions.pending} suggestion(s) pending review.`,
  gaps_awaiting_discovery: (topic) =>
    `${topic.gaps.open_total} open gap(s), no discovery run yet.`,
  gaps_answered_in_vault: (topic) =>
    `${answeredInVault(topic)} open gap(s) whose sources the vault already stores — retrieval or linking, not acquisition.`,
  arena_aborted: () => "A prompt race was refused before scoring.",
  baseline_unreachable: (topic) => {
    const { baseline, last_scalar } = held(
      topic.gate?.baseline_unreachable,
      "baseline_unreachable",
    );
    return `Gate baseline ${baseline.toFixed(SCALAR_DIGITS)} is above the corpus's own ${last_scalar.toFixed(SCALAR_DIGITS)} — nothing can pass.`;
  },
  // The alarm's own sentence, then on its own line the card's label and its
  // `fix`: a row that is only a button leaves a person to open the card to
  // learn what to do. The table keeps a narration's line breaks.
  canary_alarm: (topic) => {
    const { message, fix } = held(topic.canary_alarm, "canary_alarm");
    return `${message}\n${WHAT_TO_DO_LABEL} ${fix}`;
  },
  compile_ready: () => "Ready to compile.",
  runner_active: () => "A loop runner is active.",
};

export function narrateSignal(
  kind: AttentionKind,
  topic: AttentionTopicRow,
): string {
  return NARRATIONS[kind](topic);
}

function answeredInVault(topic: AttentionTopicRow): number {
  return held(topic.gaps.answered_in_vault, "gaps_answered_in_vault");
}

/**
 * A signal the server raised implies the field that grounds it. Its absence
 * is a contradiction in the answer, so it fails loudly rather than rendering
 * words about a finding nobody sent.
 */
function held<T>(value: T | null | undefined, kind: AttentionKind): T {
  if (value === null || value === undefined) {
    throw new Error(
      `The ${kind} signal arrived without the field it rests on.`,
    );
  }
  return value;
}
