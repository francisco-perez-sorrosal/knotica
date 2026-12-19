import type { AttentionKind } from "../../types";

/** The card's own label for the fix sentence, so the two surfaces agree. */
const WHAT_TO_DO_LABEL = "What to do next:";

const SCALAR_DIGITS = 4;

/** The one command that previews the repair of either unattended-writer kind. */
const PREVIEW_COMMAND = "knotica tend doctor unattended";

type CountedKind = Extract<
  AttentionKind,
  | "refused_rework"
  | "pending_suggestions"
  | "gaps_awaiting_discovery"
  | "gaps_answered_in_vault"
>;

type RepairKind = Extract<
  AttentionKind,
  "instrument_changed" | "unattended_commits"
>;

type PlainKind = Exclude<
  AttentionKind,
  CountedKind | RepairKind | "baseline_unreachable" | "canary_alarm"
>;

/**
 * What a signal's words rest on, every field present: the answer's topic row
 * read once into the one shape each kind is told from, so the narration below
 * trusts its input and cannot throw. A kind added to `AttentionKind` without a
 * case here is a compile error.
 */
export type Grounded =
  | { kind: CountedKind; count: number }
  | { kind: RepairKind; count: number; vault: string }
  | { kind: PlainKind }
  | { kind: "baseline_unreachable"; baseline: number; lastScalar: number }
  | { kind: "canary_alarm"; message: string; fix: string };

const COUNTED_WORDS: Record<CountedKind, (count: number) => string> = {
  refused_rework: (n) => `${n} suggestion(s) refused, awaiting rework.`,
  pending_suggestions: (n) => `${n} suggestion(s) pending review.`,
  gaps_awaiting_discovery: (n) => `${n} open gap(s), no discovery run yet.`,
  gaps_answered_in_vault: (n) =>
    `${n} open gap(s) whose sources the vault already stores — retrieval or linking, not acquisition.`,
};

const REPAIR_WORDS: Record<RepairKind, (count: number) => string> = {
  instrument_changed: (n) =>
    `${n} part(s) of the instrument (band, baseline, golden set, canary) changed without a person's act.`,
  unattended_commits: (n) =>
    `${n} unpushed commit(s) made while no switch allowed the loop to write.`,
};

const PLAIN_WORDS: Record<PlainKind, string> = {
  arena_aborted: "A prompt race was refused before scoring.",
  compile_ready: "Ready to compile.",
  runner_active: "A loop runner is active.",
};

/**
 * The Home lane's words for a signal the server raises. The server decides
 * that a signal holds; this only words it.
 */
export function narrate(grounded: Grounded): string {
  switch (grounded.kind) {
    case "baseline_unreachable":
      return `Gate baseline ${grounded.baseline.toFixed(SCALAR_DIGITS)} is above the corpus's own ${grounded.lastScalar.toFixed(SCALAR_DIGITS)} — nothing can pass.`;
    // The alarm's own sentence, then on its own line the card's label and its
    // `fix`: a row that is only a button leaves a person to open the card to
    // learn what to do. The table keeps a narration's line breaks.
    case "canary_alarm":
      return `${grounded.message}\n${WHAT_TO_DO_LABEL} ${grounded.fix}`;
    case "instrument_changed":
    case "unattended_commits":
      return `${REPAIR_WORDS[grounded.kind](grounded.count)} Preview the repair: ${PREVIEW_COMMAND} --vault ${grounded.vault}`;
    case "arena_aborted":
    case "compile_ready":
    case "runner_active":
      return PLAIN_WORDS[grounded.kind];
    default:
      return COUNTED_WORDS[grounded.kind](grounded.count);
  }
}
