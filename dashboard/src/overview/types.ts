/**
 * Wire shapes of the `vault` dispatcher's `overview` action: every configured
 * vault, each with its topics, as the server renders them in one read.
 *
 * A vault is read or it is a hole, and so is each of its topics: the two are
 * discriminated on `status`, so a hole has no score or attention to mistake
 * for a zero. Closed sets the server may grow (`managed`, `reason`,
 * `direction`, a signal's `kind`) are `string` here and are narrowed by the
 * words module, which shows a value it does not know as itself. Re-exported
 * from `src/types.ts`.
 */

/** The five kinds of author a commit is attributed to, as the server counts them. */
export type ActivityKind =
  | "human"
  | "agent"
  | "gate"
  | "policy"
  | "unattributed";

/** Each kind's newest commit time (ISO 8601, UTC) or `null`; or that the history could not be read. */
export type OverviewActivity =
  | { status: "unavailable" }
  | ({ status: "read" } & Record<ActivityKind, string | null>);

/** A topic's newest evaluation, which a baseline probe's fixed zero never is. */
export interface OverviewScore {
  scalar: number;
  generation: number;
  timestamp: string;
  harness_version: string;
}

/** The noise band, as far as the overview reads it: whether one is in use, and its spread. */
export type OverviewBand =
  | { state: "none" }
  | { state: "in_use"; spread: number; harness_version: string }
  | { state: "stale"; reason: string; spread: number; harness_version: string };

/** Where a topic is heading; `reason` is present only for `unknown`. */
export interface Trend {
  direction: string;
  reason?: string;
}

/** One row of what needs a person: its urgency, the lane to act in, and how many. */
export interface Signal {
  kind: string;
  urgency: "blocked" | "waiting" | "running";
  lane: string;
  count: number;
}

/**
 * A topic's pass rate over its current goals, as the server states it: no goals
 * at all, a charter with none approved, a count, or a record that cannot be
 * read (`malformed` or `read_failed`). The words module shows a state or reason
 * it does not know as itself.
 */
export type GoalsSummary =
  | { state: "absent" }
  | { state: "none_approved" }
  | { state: "counted"; passing: number; total: number }
  | { state: "unreadable"; reason: string };

/** A topic's recorded verdicts by outcome, or that they cannot be read
 *  (`malformed` or `read_failed`): then there is no count, so none reads as zero. */
export type FloorsVerdicts =
  | {
      state: "counted";
      total: number;
      failed: number;
      doubtful: number;
      passed: number;
      not_applicable: number;
    }
  | { state: "unreadable"; reason: string };

/** A topic's floors: its switch (`on` or `off`) and what was judged. */
export interface TopicFloors {
  switch: string;
  verdicts: FloorsVerdicts;
}

/** A topic's work in flight: open claims, published work awaiting the gate, and
 *  refused work awaiting rework. */
export interface WorkInFlight {
  open_claims: number;
  awaiting_gate: number;
  awaiting_rework: number;
}

export interface OverviewTopicRead {
  name: string;
  status: "read";
  score: OverviewScore | null;
  band: OverviewBand;
  trend: Trend;
  last_activity: OverviewActivity;
  signals: Signal[];
  /** Whether the loop works on the topic: `on` or `off`, a closed set the server
   *  may grow. Absent on a server that predates it: read it as `off`, as an
   *  absent record is. A hole has none. */
  autonomy?: string;
  /** The topic's pass rate. Absent on a server that predates it: claim nothing. */
  goals?: GoalsSummary;
  /** The topic's work in flight. `null` when the vault's branches could not be
   *  read, absent on a server that predates the field: either way, claim nothing. */
  work_in_flight?: WorkInFlight | null;
  /** The floors' switch and verdicts. Absent on a server that predates it: claim nothing. */
  floors?: TopicFloors;
}

export interface OverviewTopicHole {
  name: string;
  status: "unavailable";
  reason: string;
}

export type OverviewTopic = OverviewTopicRead | OverviewTopicHole;

/** How many signal rows of each urgency a vault's topics hold. */
export interface OverviewAttention {
  blocked: number;
  waiting: number;
  running: number;
}

interface OverviewVaultIdentity {
  name: string;
  /** The configured default: the vault an act acts on when it names none. */
  default: boolean;
  managed: string;
}

export interface OverviewVaultRead extends OverviewVaultIdentity {
  status: "read";
  /** Why the vault is on its own: present exactly when `managed` is
   *  `standalone`, and absent on a server that predates it (claim nothing). A
   *  closed set the server may grow. */
  managed_reason?: string;
  last_activity: OverviewActivity;
  attention: OverviewAttention;
  topics: OverviewTopic[];
}

export interface OverviewVaultHole extends OverviewVaultIdentity {
  status: "unavailable";
  reason: string;
}

/**
 * The catalog's own row, one more entry of the list and never a knowledge
 * vault: no topics and no attention. `catalog_state` is a closed set the server
 * may grow; `built_at` and `built_commit` are the newest build's, `null` when
 * the catalog's history holds none. An unreadable catalog is an
 * `OverviewVaultHole` whose `managed` is `catalog`.
 */
export interface OverviewCatalogRead extends OverviewVaultIdentity {
  status: "catalog";
  catalog_state: string;
  built_at: string | null;
  built_commit: string | null;
  vaults_listed: number;
}

export type OverviewVault =
  | OverviewVaultRead
  | OverviewVaultHole
  | OverviewCatalogRead;

/** Every configured vault, in the order the server lists them. */
export interface VaultOverview {
  vaults: OverviewVault[];
}
