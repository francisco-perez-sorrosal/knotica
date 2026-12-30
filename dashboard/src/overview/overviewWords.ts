// What the overview says, as plain words. Every closed set the server may
// grow is read here and nowhere else; a value not known is shown as itself
// with its spaces, so a newer server's word reaches the person before the
// dashboard learns it. Pure: no Preact, no page, no clock (callers pass `now`).

import type { IconName } from "../icons";
import type { SectionTone } from "../SectionCard";
import type {
  ActivityKind,
  GoalsSummary,
  OverviewBand,
  OverviewScore,
  Signal,
  TopicFloors,
  Trend,
  WorkInFlight,
} from "./types";

export type WordTone = SectionTone | "muted" | "running";

const SCORE_DECIMALS = 4;
const SECOND_MS = 1_000;
// Largest first, so the first unit a span reaches is the one it is told in.
const AGE_UNITS: [seconds: number, word: string][] = [
  [86_400, "d"],
  [3_600, "h"],
  [60, "min"],
];

/** An identifier as words: its underscores become spaces. */
export const spaced = (value: string): string => value.replace(/_/g, " ");

const plural = (count: number, noun: string): string =>
  `${count} ${noun}${count === 1 ? "" : "s"}`;

/** `arrow` is null for an unknown trend, which the view draws as an icon. */
export interface TrendWords {
  arrow: string | null;
  text: string;
  tone: WordTone;
}

// A fall is a reason to look, not a failure: `warn`, never `bad`.
const DIRECTION_WORDS = new Map<string, TrendWords>([
  ["rising", { arrow: "↑", text: "rising", tone: "good" }],
  ["falling", { arrow: "↓", text: "falling", tone: "warn" }],
  ["level", { arrow: "→", text: "level", tone: "muted" }],
]);

const UNKNOWN_REASON_WORDS = new Map([
  ["no_record", "no evaluation yet"],
  ["one_record", "one evaluation so far"],
  ["not_comparable", "last two evaluations not comparable"],
  ["no_band", "no noise band in use"],
]);

export function trendWords({ direction, reason }: Trend): TrendWords {
  const known = DIRECTION_WORDS.get(direction);
  if (known) return known;
  if (direction !== "unknown")
    return { arrow: null, text: spaced(direction), tone: "neutral" };
  const why =
    reason === undefined
      ? ""
      : ` — ${UNKNOWN_REASON_WORDS.get(reason) ?? spaced(reason)}`;
  return { arrow: null, text: `unknown${why}`, tone: "neutral" };
}

const TREND_HINTS = new Map([
  [
    "not_comparable",
    "The two newest evaluations used different harnesses or golden sets, so their difference says nothing.",
  ],
  [
    "no_band",
    "A move counts as a trend only beyond the measured noise, and this topic has no band in use.",
  ],
]);

export const trendHint = ({ direction, reason }: Trend): string | null =>
  direction === "unknown" ? (TREND_HINTS.get(reason ?? "") ?? null) : null;

export interface SignalWords {
  text: string;
  icon: IconName;
  tone: WordTone;
}

// Shape and tone both come from the urgency, so it never rests on colour.
const URGENCY_LOOK: Record<Signal["urgency"], Omit<SignalWords, "text">> = {
  blocked: { icon: "state:blocked", tone: "bad" },
  waiting: { icon: "state:pending", tone: "warn" },
  running: { icon: "state:running", tone: "running" },
};

const gaps = (n: number, tail: string) => `${plural(n, "open gap")}${tail}`;

const SIGNAL_WORDS = new Map<string, (n: number) => string>([
  ["refused_rework", (n) => `${n} refused, awaiting rework`],
  ["pending_suggestions", (n) => plural(n, "pending suggestion")],
  ["gaps_awaiting_discovery", (n) => gaps(n, ", no discovery yet")],
  ["gaps_answered_in_vault", (n) => gaps(n, " the vault already answers")],
  ["arena_aborted", () => "prompt race aborted"],
  ["baseline_unreachable", () => "gate baseline unreachable"],
  ["canary_alarm", () => "canary alarm fired"],
  ["compile_ready", () => "ready to compile"],
  ["runner_active", () => "runner running"],
  [
    "instrument_changed",
    (n) => `${plural(n, "instrument part")} changed without a person`,
  ],
  [
    "unattended_commits",
    (n) => `${plural(n, "unpushed commit")} made while switched off`,
  ],
]);

export function signalWords({ kind, urgency, count }: Signal): SignalWords {
  const words = SIGNAL_WORDS.get(kind);
  return {
    text: words ? words(count) : `${spaced(kind)} (${count})`,
    ...(URGENCY_LOOK[urgency] ?? URGENCY_LOOK.blocked),
  };
}

/** A topic's autonomy as words: the table's cell, and the sentence the lane tells. */
export interface AutonomyWords {
  text: string;
  /** What it means for the loop; null for a value not known, which claims nothing. */
  sentence: string | null;
  tone: WordTone;
}

const AUTONOMY_WORDS = new Map<string, Omit<AutonomyWords, "text">>([
  [
    "on",
    {
      sentence:
        "The loop works on this topic from its next cycle, and its passes may bill.",
      tone: "neutral",
    },
  ],
  ["off", { sentence: "The loop leaves this topic alone.", tone: "muted" }],
]);

/** An absent autonomy reads `off`, as an absent record does: never permission. */
export function autonomyWords(autonomy: string | undefined): AutonomyWords {
  const value = autonomy ?? "off";
  const known = AUTONOMY_WORDS.get(value);
  return known
    ? { text: value, ...known }
    : { text: spaced(value), sentence: null, tone: "neutral" };
}

/** Where a goals state is told: the overview's cell, or the Observe stage's stat. */
export type GoalsPlace = "cell" | "stat";

/** The pass rate as words, with a sentence only where a reason can be told. */
export interface GoalsWords {
  text: string;
  tone: WordTone;
  hint: string | null;
}

const GOALS_UNREADABLE_HINTS = new Map([
  [
    "malformed",
    "The goals record was changed outside knotica and cannot be read. Ask the owner to restore it from the vault's history.",
  ],
  ["read_failed", "The file could not be read; try again."],
]);

// A rate is a measurement, never a verdict: no state is `good` or `bad`, and an
// absence is muted rather than neutral so it never reads as a count of zero.
const goalsWord = (place: GoalsPlace, cell: string, stat: string): string =>
  place === "cell" ? cell : stat;

/** A state this build does not know is shown as itself, spaced. */
export function goalsWords(goals: GoalsSummary, place: GoalsPlace): GoalsWords {
  switch (goals.state) {
    case "absent":
      return { text: "no goals", tone: "muted", hint: null };
    case "none_approved":
      return {
        text: goalsWord(place, "no approved goals", "none approved"),
        tone: "neutral",
        hint: null,
      };
    case "counted":
      return {
        text: `${goals.passing} of ${goals.total} passing`,
        tone: "neutral",
        hint: null,
      };
    case "unreadable":
      return {
        text: goalsWord(place, "goals unreadable", "unreadable"),
        tone: "neutral",
        hint: GOALS_UNREADABLE_HINTS.get(goals.reason) ?? null,
      };
    default:
      return {
        text: spaced((goals as { state: string }).state),
        tone: "neutral",
        hint: null,
      };
  }
}

const FLOORS_SWITCH_SENTENCES = new Map([
  ["off", "A failed floor is recorded and refuses nothing."],
  ["on", "A candidate that fails a floor is refused before its evaluation."],
]);

/** What the switch does with a failed floor; null for a value not known. */
export const floorsSwitchSentence = (state: string): string | null =>
  FLOORS_SWITCH_SENTENCES.get(state) ?? null;

const FLOOR_MEANING =
  "A floor is a check of a candidate that calls no model: traceability, quotations, structure and source preservation.";

const FLOORS_UNREADABLE_HINTS = new Map([
  [
    "malformed",
    "A verdict record cannot be read. Restore the record from the vault's history.",
  ],
  ["read_failed", "git could not read the verdicts; try again."],
]);

export interface FloorsWords {
  text: string;
  tone: WordTone;
  hint: string | null;
}

/** A count of failed verdicts is no judgement of the topic, so it has no colour. */
export function floorsWords({
  switch: state,
  verdicts,
}: TopicFloors): FloorsWords {
  const led = (words: string) => `${spaced(state)} · ${words}`;
  switch (verdicts.state) {
    case "counted": {
      if (verdicts.total === 0)
        return { text: led("none judged"), tone: "muted", hint: FLOOR_MEANING };
      const { total, failed, doubtful, passed, not_applicable } = verdicts;
      const counts = `${failed} failed, ${doubtful} doubtful, ${passed} passed, ${not_applicable} not applicable.`;
      return {
        text: led(`${total} judged, ${failed} failed`),
        tone: "neutral",
        hint: [counts, floorsSwitchSentence(state)].filter(Boolean).join(" "),
      };
    }
    case "unreadable":
      return {
        text: led("verdicts unreadable"),
        tone: "neutral",
        hint:
          FLOORS_UNREADABLE_HINTS.get(verdicts.reason) ??
          spaced(verdicts.reason),
      };
    default:
      return {
        text: led(spaced((verdicts as { state: string }).state)),
        tone: "neutral",
        hint: null,
      };
  }
}

/** The work in flight as words, with the sentence that names its three terms. */
export interface InFlightWords {
  text: string;
  tone: WordTone;
  hint: string | null;
}

const IN_FLIGHT_HINT =
  "Work in flight on this topic: open claims are sessions' branches, open until a session publishes them; at the gate is published work waiting to be judged; refused is work the gate kept for rework.";

/** Absent (a server before the field) or null (branches not read) claims nothing,
 *  so it is a muted dash and never a zero; refused work is the one thing to warn of. */
export function inFlightWords(
  counts: WorkInFlight | null | undefined,
): InFlightWords {
  if (counts === undefined || counts === null)
    return { text: "—", tone: "muted", hint: null };
  const { open_claims, awaiting_gate, awaiting_rework } = counts;
  if (open_claims + awaiting_gate + awaiting_rework === 0)
    return { text: "none", tone: "muted", hint: IN_FLIGHT_HINT };
  return {
    text: `${open_claims} claimed · ${awaiting_gate} at the gate · ${awaiting_rework} refused`,
    tone: awaiting_rework > 0 ? "warn" : "neutral",
    hint: IN_FLIGHT_HINT,
  };
}

/** What to run to see what is wrong with a vault that cannot be read. */
export const VAULT_HOLE_FIX =
  "Run /knotica:use with no name to see what is wrong with it.";

const VAULT_REASONS = new Map([
  ["no_path", "no path is configured for it"],
  ["missing", "its folder is missing"],
  ["not_git", "its folder is not a git repository"],
  ["not_vault", "its folder has no SCHEMA.md at its root"],
  ["unreadable", "it cannot be read (a permission or system error)"],
]);

const TOPIC_REASONS = new Map([["unreadable", "its folder cannot be listed"]]);

const unavailable = (known: Map<string, string>, reason: string): string =>
  `unavailable — ${known.get(reason) ?? spaced(reason)}`;

export const vaultReasonWords = (reason: string): string =>
  unavailable(VAULT_REASONS, reason);

export const topicReasonWords = (reason: string): string =>
  unavailable(TOPIC_REASONS, reason);

/** The command that builds the catalog, which lists a vault again at its newest commit. */
export const CATALOG_BUILD_COMMAND = "knotica vault catalog --apply";

/** How a vault stands with the catalog, as the card tells it. */
export interface ManagedWords {
  /** The state, and for a vault on its own its reason after a dash. */
  text: string;
  tone: WordTone;
  /** What it means and the act that changes it; null for a state or reason
   *  this build does not know, or a server that sends no reason: it claims nothing. */
  sentence: string | null;
}

const CONNECTED_SENTENCE =
  "The catalog lists this vault at its newest commit, with its approved charter.";

const STALE_SENTENCE = `The catalog lists an older commit of this vault. A build refreshes it: ${CATALOG_BUILD_COMMAND}.`;

// The acts name the vault, so a person copies one as it stands.
const STANDALONE_SENTENCES = new Map<string, (vault: string) => string>([
  [
    "no_charter",
    (vault) =>
      `Managed on its own: the catalog cannot speak for a vault with no approved charter. A person approves one with /knotica:charter --vault ${vault}.`,
  ],
  [
    "charter_unreadable",
    (vault) =>
      `Managed on its own: its charter cannot be read. A person approves it again with /knotica:charter --vault ${vault}.`,
  ],
  [
    "no_catalog",
    () =>
      "Managed on its own: this machine has no catalog. Creating one is a person's act: knotica vault catalog create --name NAME --path PATH.",
  ],
  [
    "catalog_unreadable",
    () =>
      "Managed on its own: the registered catalog cannot be read; its card says why.",
  ],
  [
    "not_listed",
    () =>
      `Managed on its own: the catalog was built before this vault was configured. A build lists it: ${CATALOG_BUILD_COMMAND}.`,
  ],
]);

/** `reason` is the vault's `managed_reason`, read only for `standalone`; a
 *  state not known is shown as itself, whatever comes with it. */
export function managedWords(
  managed: string,
  reason: string | undefined,
  vault: string,
): ManagedWords {
  switch (managed) {
    case "connected":
      return { text: managed, tone: "good", sentence: CONNECTED_SENTENCE };
    case "stale":
      return { text: managed, tone: "neutral", sentence: STALE_SENTENCE };
    case "standalone":
      return reason === undefined
        ? { text: managed, tone: "muted", sentence: null }
        : {
            text: `${managed} — ${spaced(reason)}`,
            tone: "muted",
            sentence: STANDALONE_SENTENCES.get(reason)?.(vault) ?? null,
          };
    default:
      return { text: spaced(managed), tone: "neutral", sentence: null };
  }
}

/** The catalog's own state as words. */
export interface CatalogStateWords {
  text: string;
  tone: WordTone;
}

// A catalog changed by hand is the one to look at; a stale one only needs a build.
const CATALOG_STATE_TONES = new Map<string, WordTone>([
  ["current", "good"],
  ["stale", "neutral"],
  ["changed_by_hand", "warn"],
]);

/** A state this build does not know is shown as itself, spaced. */
export const catalogStateWords = (state: string): CatalogStateWords => ({
  text: spaced(state),
  tone: CATALOG_STATE_TONES.get(state) ?? "neutral",
});

/** The policy's commits are the loop's, so a person sees `loop`, not `policy`. */
export const ACTIVITY_WORDS: Record<ActivityKind, string> = {
  human: "person",
  agent: "agent",
  gate: "gate",
  policy: "loop",
  unattributed: "unattributed",
};

/** The order activity is told in, on the card and in its second look: the record's own. */
export const ACTIVITY_ORDER = Object.keys(ACTIVITY_WORDS) as ActivityKind[];

export const ACTIVITY_HINT_NOTE =
  "The newest commit of each kind on the default branch, by its committer date. Unattributed: a commit with no trailer saying who made it, which is all history from before trailers.";

/**
 * How long before `now` (ms since the epoch) a commit time was, in whole
 * units rounded down. A time ahead of the clock reads as 0 s, never as a
 * negative age; a time that cannot be read is shown as itself.
 */
export function relativeTime(iso: string, now: number): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return iso;
  const seconds = Math.max(0, Math.floor((now - then) / SECOND_MS));
  const unit = AGE_UNITS.find(([size]) => seconds >= size);
  return unit
    ? `${Math.floor(seconds / unit[0])} ${unit[1]} ago`
    : `${seconds} s ago`;
}

const STALE_BAND_HINT =
  "A band was measured under another harness or golden set; it is not in use.";

export const scoreHint = (
  score: OverviewScore | null,
  band: OverviewBand,
): string | null =>
  score !== null && band.state === "stale" ? STALE_BAND_HINT : null;

/** Four decimals, `±` the spread only where a band is in use; never a zero for none. */
export function scoreWords(
  score: OverviewScore | null,
  band: OverviewBand,
): string {
  if (score === null) return "no score yet";
  const value = score.scalar.toFixed(SCORE_DECIMALS);
  return band.state === "in_use"
    ? `${value} ±${band.spread.toFixed(SCORE_DECIMALS)}`
    : value;
}
