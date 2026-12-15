import { describe, expect, it } from "vitest";

import type {
  AttentionStatus,
  AttentionTopicRow,
  Signal,
} from "../../../types";
import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import attentionFired from "../../../__tests__/fixtures/canary/attention-fired.json";
import { deriveAttentionRows, sortAttentionRows } from "../attentionRows";

/**
 * The Home row for a fired canary alarm. The server decides whether the alarm
 * is fired (it sends the `canary_alarm` signal) and words it; the row is the
 * alarm's `message` and its `fix` verbatim (what happened, then what to do),
 * present for the signal and for nothing else -- the client derives no state.
 */

const FIRED = attentionFired.canary_alarm as NonNullable<
  AttentionTopicRow["canary_alarm"]
>;

const QUIET: AttentionTopicRow = {
  topic: "quiet-topic",
  suggestions: { pending: 0, refused_awaiting_rework: 0, total: 0 },
  gaps: { open_total: 0 },
  arena: { stage: null },
  compile_ready: false,
  runner: { alive: false },
  signals: [],
};

const ALARM: Signal = {
  kind: "canary_alarm",
  urgency: "waiting",
  lane: "improve",
  count: 1,
};
const UNREACHABLE: Signal = {
  kind: "baseline_unreachable",
  urgency: "blocked",
  lane: "improve",
  count: 1,
};
const COMPILE: Signal = {
  kind: "compile_ready",
  urgency: "waiting",
  lane: "improve",
  count: 1,
};
const RUNNER: Signal = {
  kind: "runner_active",
  urgency: "running",
  lane: "improve",
  count: 1,
};

function payload(topics: AttentionTopicRow[]): AttentionStatus {
  return {
    schema_version: 1,
    vault_name: "kb",
    topics,
    totals: {
      topics: topics.length,
      pending: 0,
      refused_awaiting_rework: 0,
      compile_ready: 0,
      runners_alive: 0,
    },
    last_lint: { date: "2026-08-20", age_days: 6, stale: false },
    drift: { default_collapsed: true, count: null },
  };
}

describe("the canary_alarm row", () => {
  it("is one waiting improve row carrying the server's message and what to do", () => {
    const rows = deriveAttentionRows(
      payload([
        {
          ...QUIET,
          topic: "memory-core",
          canary_alarm: FIRED,
          signals: [ALARM],
        },
      ]),
    );
    expect(rows).toEqual([
      {
        topic: "memory-core",
        lane: "improve",
        urgency: "waiting",
        kind: "canary_alarm",
        narration: `${FIRED.message}\nWhat to do next: ${FIRED.fix}`,
        action: "Open",
      },
    ]);
  });

  it("narrates the message, then the fix, as sent, not a phrasing of its own", () => {
    const [row] = deriveAttentionRows(
      payload([{ ...QUIET, canary_alarm: FIRED, signals: [ALARM] }]),
    );
    expect(row.narration).toBe(
      `${frozenFired.alarm.message}\nWhat to do next: ${frozenFired.alarm.fix}`,
    );
  });

  it("tells what happened and what to do apart: two lines, the second under the card's own label", () => {
    const [row] = deriveAttentionRows(
      payload([{ ...QUIET, canary_alarm: FIRED, signals: [ALARM] }]),
    );
    expect(row.narration.split("\n")).toEqual([
      frozenFired.alarm.message,
      `What to do next: ${frozenFired.alarm.fix}`,
    ]);
  });

  it("carries the what-to-do sentence in the row itself, not only behind its button", () => {
    const [row] = deriveAttentionRows(
      payload([{ ...QUIET, canary_alarm: FIRED, signals: [ALARM] }]),
    );
    expect(row.narration).toContain(frozenFired.alarm.fix);
  });

  it("shows nothing for a null alarm the server sent no signal for", () => {
    const rows = deriveAttentionRows(
      payload([{ ...QUIET, canary_alarm: null }]),
    );
    expect(rows).toEqual([]);
  });

  it("shows nothing when the topic carries no alarm and no signal", () => {
    expect(deriveAttentionRows(payload([QUIET]))).toEqual([]);
  });

  it("shows nothing for an alarm the server sent no signal for", () => {
    const rows = deriveAttentionRows(
      payload([{ ...QUIET, canary_alarm: FIRED }]),
    );
    expect(rows).toEqual([]);
  });

  it("sits after the gate's blocked row and before compile_ready", () => {
    const topic: AttentionTopicRow = {
      ...QUIET,
      topic: "memory-core",
      compile_ready: true,
      gate: { baseline_unreachable: { baseline: 0.9, last_scalar: 0.8 } },
      canary_alarm: FIRED,
      signals: [UNREACHABLE, ALARM, COMPILE],
    };
    const kinds = deriveAttentionRows(payload([topic])).map((r) => r.kind);
    expect(kinds).toEqual([
      "baseline_unreachable",
      "canary_alarm",
      "compile_ready",
    ]);
  });

  it("sorts among the waiting rows, after the blocked ones", () => {
    const topics: AttentionTopicRow[] = [
      { ...QUIET, topic: "a", canary_alarm: FIRED, signals: [ALARM] },
      {
        ...QUIET,
        topic: "b",
        gate: { baseline_unreachable: { baseline: 0.9, last_scalar: 0.8 } },
        signals: [UNREACHABLE],
      },
      { ...QUIET, topic: "c", runner: { alive: true }, signals: [RUNNER] },
    ];
    const sorted = sortAttentionRows(deriveAttentionRows(payload(topics)));
    expect(sorted.map((r) => [r.topic, r.urgency])).toEqual([
      ["b", "blocked"],
      ["a", "waiting"],
      ["c", "running"],
    ]);
  });
});
