import { describe, expect, it } from "vitest";

import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import attentionFired from "../../../__tests__/fixtures/canary/attention-fired.json";
import { narrate, type Grounded } from "../attentionNarration";

/**
 * The Home lane's words for a signal, told from the fields it rests on, every
 * one present: these tests give `narrate` a grounded signal and pin only the
 * words. Reading a topic's row into that shape, and what is said when a field
 * is missing, is `attentionRows.test.ts`'s.
 */

const FIRED = attentionFired.canary_alarm;

const WORDS: [Grounded, string][] = [
  [
    { kind: "refused_rework", count: 2 },
    "2 suggestion(s) refused, awaiting rework.",
  ],
  [
    { kind: "pending_suggestions", count: 4 },
    "4 suggestion(s) pending review.",
  ],
  [
    { kind: "gaps_awaiting_discovery", count: 3 },
    "3 open gap(s), no discovery run yet.",
  ],
  [
    { kind: "gaps_answered_in_vault", count: 2 },
    "2 open gap(s) whose sources the vault already stores — retrieval or linking, not acquisition.",
  ],
  [{ kind: "arena_aborted" }, "A prompt race was refused before scoring."],
  [{ kind: "compile_ready" }, "Ready to compile."],
  [{ kind: "runner_active" }, "A loop runner is active."],
];

describe("the words for each signal kind", () => {
  it.each(WORDS)("narrates %j", (grounded, words) => {
    expect(narrate(grounded)).toBe(words);
  });

  it("narrates an unreachable baseline with both scalars to four decimals", () => {
    expect(
      narrate({
        kind: "baseline_unreachable",
        baseline: 0.9581,
        lastScalar: 0.8923,
      }),
    ).toBe(
      "Gate baseline 0.9581 is above the corpus's own 0.8923 — nothing can pass.",
    );
  });

  it("pads a short scalar to four decimals", () => {
    expect(
      narrate({
        kind: "baseline_unreachable",
        baseline: 0.9,
        lastScalar: 0.85,
      }),
    ).toBe(
      "Gate baseline 0.9000 is above the corpus's own 0.8500 — nothing can pass.",
    );
  });
});

describe("a fired canary alarm", () => {
  const alarm: Grounded = {
    kind: "canary_alarm",
    message: FIRED.message,
    fix: FIRED.fix,
  };

  it("is the alarm's message, then its fix under the card's own label", () => {
    expect(narrate(alarm)).toBe(
      `${FIRED.message}\nWhat to do next: ${FIRED.fix}`,
    );
  });

  it("carries the server's words as sent, not a phrasing of its own", () => {
    expect(
      narrate({
        kind: "canary_alarm",
        message: frozenFired.alarm.message,
        fix: frozenFired.alarm.fix,
      }).split("\n"),
    ).toEqual([
      frozenFired.alarm.message,
      `What to do next: ${frozenFired.alarm.fix}`,
    ]);
  });
});
