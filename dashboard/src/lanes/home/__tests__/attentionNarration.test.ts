import { describe, expect, it } from "vitest";

import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import attentionFired from "../../../__tests__/fixtures/canary/attention-fired.json";
import { ATTENTION_KIND_META } from "../attentionMeta";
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
  [
    { kind: "instrument_changed", count: 2, vault: "kb" },
    "2 part(s) of the instrument (band, baseline, golden set, canary) changed without a person's act. Preview the repair: knotica tend doctor unattended --vault kb",
  ],
  [
    { kind: "unattended_commits", count: 16, vault: "main" },
    "16 unpushed commit(s) made while no switch allowed the loop to write. Preview the repair: knotica tend doctor unattended --vault main",
  ],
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

describe("the two kinds of an unattended writer", () => {
  const PREVIEW = "knotica tend doctor unattended";

  it.each(["instrument_changed", "unattended_commits"] as const)(
    "%s names the preview command with the vault it was read from",
    (kind) => {
      expect(narrate({ kind, count: 1, vault: "scratch" })).toContain(
        `${PREVIEW} --vault scratch`,
      );
    },
  );

  it("every kind the server answers has a sentence that is not its bare name", () => {
    const grounded = (kind: string): Grounded =>
      ({
        refused_rework: { kind: "refused_rework", count: 1 },
        pending_suggestions: { kind: "pending_suggestions", count: 1 },
        gaps_awaiting_discovery: { kind: "gaps_awaiting_discovery", count: 1 },
        gaps_answered_in_vault: { kind: "gaps_answered_in_vault", count: 1 },
        arena_aborted: { kind: "arena_aborted" },
        baseline_unreachable: {
          kind: "baseline_unreachable",
          baseline: 0.9,
          lastScalar: 0.8,
        },
        canary_alarm: { kind: "canary_alarm", message: "m", fix: "f" },
        compile_ready: { kind: "compile_ready" },
        runner_active: { kind: "runner_active" },
        instrument_changed: {
          kind: "instrument_changed",
          count: 1,
          vault: "kb",
        },
        unattended_commits: {
          kind: "unattended_commits",
          count: 1,
          vault: "kb",
        },
      })[kind] as Grounded;

    const kinds = Object.keys(ATTENTION_KIND_META);
    expect(kinds).toHaveLength(11);
    for (const kind of kinds) {
      expect(narrate(grounded(kind))).not.toBe(kind);
    }
  });
});
