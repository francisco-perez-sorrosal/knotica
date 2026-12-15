import type { JSX } from "preact";

import { TermHint } from "../TermHint";
import {
  ACTIVITY_HINT_NOTE,
  ACTIVITY_ORDER,
  ACTIVITY_WORDS,
} from "./overviewWords";
import type { OverviewActivity } from "./types";

/** An activity whose history could be read. */
export type ReadActivity = Extract<OverviewActivity, { status: "read" }>;

const UTC_SECONDS = 19; // "2026-12-13T18:02:11" of an ISO time

/** A commit time as `2026-12-13 18:02:11 UTC`; one that cannot be read is shown as itself. */
function utcSeconds(iso: string): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return iso;
  const stamp = new Date(then).toISOString().slice(0, UTC_SECONDS);
  return `${stamp.replace("T", " ")} UTC`;
}

/**
 * The second look at a last-activity line, shared by the card and the table:
 * all five kinds in one order, the exact time of each or `none`, and what is
 * counted. The line itself only tells the kinds that hold a time.
 */
export function ActivityHint({
  id,
  activity,
}: {
  id: string;
  activity: ReadActivity;
}): JSX.Element {
  const body = (
    <>
      {ACTIVITY_ORDER.map((kind) => {
        const iso = activity[kind];
        const when = iso === null ? "none" : utcSeconds(iso);
        return (
          <span class="activity-hint-line" key={kind}>
            {`${ACTIVITY_WORDS[kind]} ${when}`}
          </span>
        );
      })}
      <span class="activity-hint-line">{ACTIVITY_HINT_NOTE}</span>
    </>
  );
  return (
    <TermHint
      id={id}
      term="all five kinds"
      title="Last activity"
      body={body}
      align="end"
    />
  );
}
