// What the GOALS card says, as plain words, and the shape of the answer it
// reads. A closed set the server may grow (a reason, a verdict) is read here
// and nowhere else; a word not known is shown as itself, spaced. Pure: no
// Preact, no page, no clock.
//
// The wire shapes sit here, not in `types.ts`: that file stands at the module
// ceiling and the card's answer is read by nothing else.

import { spaced } from "../../overview/overviewWords";
import type { GoalsSummary } from "../../overview/types";
import type { SectionTone } from "../../SectionCard";

interface GoalsPrincipal {
  kind: string;
  id: string;
  surface: string;
}

/** The charter as `goals.read` states it: absent, unreadable, or set. */
export type GoalsCharter =
  | { state: "absent" }
  | { state: "unreadable"; reason: string }
  | {
      state: "set";
      summary: string;
      covers: string[];
      leaves_out: string[];
      owner_words: string;
      approved_at: string;
      approved_by: GoalsPrincipal;
    };

/** The part of a check's record the card reads. */
export interface GoalEvidence {
  at: string;
  verdict: string;
  reasons: string[];
}

/**
 * A current goal. `sibling` and `sibling_check` are sent only once the goal has
 * closed; `sibling_check` is `"not_answered"` or the sibling's own evidence.
 */
export interface GoalItem {
  id: string;
  rank: number;
  question: string;
  must_cite: string[];
  passes: boolean;
  closed_at: string | null;
  checks_run: number;
  checks_passed: number;
  last_check: GoalEvidence | null;
  sibling?: string;
  sibling_check?: "not_answered" | GoalEvidence;
}

/** `goals.read`'s answer: the rate, the charter and one page of current goals. */
export interface GoalsRead {
  topic: string;
  goals: GoalsSummary;
  charter: GoalsCharter;
  items: GoalItem[];
  total_count: number;
  has_more: boolean;
  next_cursor: string | null;
  next?: string;
}

export interface GoalWords {
  text: string;
  tone: SectionTone;
}

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

/** `16 Dec`, by the UTC calendar; a time that cannot be read is shown as itself. */
export function shortDate(iso: string): string {
  const time = Date.parse(iso);
  if (Number.isNaN(time)) return iso;
  const date = new Date(time);
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]}`;
}

/** What a failed check did, in words; the sources the goal wanted cited fill the third. */
export function reasonWords(
  reasons: readonly string[],
  mustCite: readonly string[],
): string {
  return reasons
    .map((reason) => {
      switch (reason) {
        case "no_citations":
          return "cited nothing";
        case "unresolved_citation":
          return "cited a source that is not stored";
        case "must_cite_not_cited":
          return `did not cite any of ${mustCite.join(", ")}`;
        default:
          return spaced(reason);
      }
    })
    .join(" and ");
}

/** A goal's condition: closed and passing, reopened, failing after a check, or unchecked. */
export function goalStateWords(goal: GoalItem): GoalWords {
  const closed = goal.closed_at === null ? null : shortDate(goal.closed_at);
  if (goal.passes) {
    return {
      text: closed === null ? "passing" : `passing, closed ${closed}`,
      tone: "good",
    };
  }
  const last = goal.last_check;
  if (last === null) return { text: "failing, never checked", tone: "neutral" };
  if (closed !== null) {
    return {
      text: `failing: reopened ${shortDate(last.at)}, closed ${closed}`,
      tone: "warn",
    };
  }
  const why = reasonWords(last.reasons, goal.must_cite);
  return {
    text: `failing: last check ${shortDate(last.at)}${why && ` ${why}`}`,
    tone: "neutral",
  };
}

/** `4 checks, 3 passed`; nothing before a first check, which the state already says. */
export function checksHint(goal: GoalItem): string {
  if (goal.checks_run === 0) return "";
  const noun = goal.checks_run === 1 ? "check" : "checks";
  return `${goal.checks_run} ${noun}, ${goal.checks_passed} passed`;
}

/** The sibling's question and how its check ended; none while the goal is still open. */
export function siblingWords(goal: GoalItem): string | null {
  if (goal.sibling === undefined || goal.sibling_check === undefined)
    return null;
  const outcome =
    goal.sibling_check === "not_answered"
      ? "not answered"
      : verdictWords(goal.sibling_check.verdict);
  return `Sibling: ${goal.sibling} (${outcome})`;
}

function verdictWords(verdict: string): string {
  if (verdict === "pass") return "passed";
  if (verdict === "fail") return "failed";
  return spaced(verdict);
}
