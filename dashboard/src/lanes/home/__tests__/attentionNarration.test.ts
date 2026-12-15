import { describe, expect, it } from "vitest";

import type { AttentionKind, AttentionTopicRow } from "../../../types";
import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import attentionFired from "../../../__tests__/fixtures/canary/attention-fired.json";
import { narrateSignal } from "../attentionNarration";

/**
 * The Home lane's words for a signal, read from the fields the `attention`
 * view answers beside it. The server decides that a signal holds; these tests
 * give narration a topic and a kind and pin only the words.
 */

const FIRED = attentionFired.canary_alarm as NonNullable<
  AttentionTopicRow["canary_alarm"]
>;

const QUIET: AttentionTopicRow = {
  topic: "rag-patterns",
  suggestions: { pending: 0, refused_awaiting_rework: 0, total: 0 },
  gaps: { open_total: 0 },
  arena: { stage: null },
  compile_ready: false,
  runner: { alive: false },
};

function narrate(kind: AttentionKind, fields: Partial<AttentionTopicRow>) {
  return narrateSignal(kind, { ...QUIET, ...fields });
}

describe("the words for each signal kind", () => {
  it("narrates a refused suggestion by its count", () => {
    expect(
      narrate("refused_rework", {
        suggestions: { pending: 0, refused_awaiting_rework: 2, total: 2 },
      }),
    ).toBe("2 suggestion(s) refused, awaiting rework.");
  });

  it("narrates pending suggestions by their count", () => {
    expect(
      narrate("pending_suggestions", {
        suggestions: { pending: 4, refused_awaiting_rework: 0, total: 4 },
      }),
    ).toBe("4 suggestion(s) pending review.");
  });

  it("narrates open gaps no discovery has reached by their count", () => {
    expect(
      narrate("gaps_awaiting_discovery", { gaps: { open_total: 3 } }),
    ).toBe("3 open gap(s), no discovery run yet.");
  });

  it("narrates the gaps the vault already answers, by their own count", () => {
    expect(
      narrate("gaps_answered_in_vault", {
        gaps: { open_total: 5, answered_in_vault: 2 },
      }),
    ).toBe(
      "2 open gap(s) whose sources the vault already stores — retrieval or linking, not acquisition.",
    );
  });

  it("narrates a race refused before scoring", () => {
    expect(narrate("arena_aborted", { arena: { stage: "aborted" } })).toBe(
      "A prompt race was refused before scoring.",
    );
  });

  it("narrates an unreachable baseline with both scalars to four decimals", () => {
    expect(
      narrate("baseline_unreachable", {
        gate: {
          baseline_unreachable: { baseline: 0.9581, last_scalar: 0.8923 },
        },
      }),
    ).toBe(
      "Gate baseline 0.9581 is above the corpus's own 0.8923 — nothing can pass.",
    );
  });

  it("pads a short scalar to four decimals", () => {
    expect(
      narrate("baseline_unreachable", {
        gate: { baseline_unreachable: { baseline: 0.9, last_scalar: 0.85 } },
      }),
    ).toBe(
      "Gate baseline 0.9000 is above the corpus's own 0.8500 — nothing can pass.",
    );
  });

  it("narrates a compile-ready topic", () => {
    expect(narrate("compile_ready", { compile_ready: true })).toBe(
      "Ready to compile.",
    );
  });

  it("narrates an active runner", () => {
    expect(narrate("runner_active", { runner: { alive: true } })).toBe(
      "A loop runner is active.",
    );
  });
});

describe("a fired canary alarm", () => {
  it("is the alarm's message, then its fix under the card's own label", () => {
    expect(narrate("canary_alarm", { canary_alarm: FIRED })).toBe(
      `${FIRED.message}\nWhat to do next: ${FIRED.fix}`,
    );
  });

  it("carries the server's words as sent, not a phrasing of its own", () => {
    expect(
      narrate("canary_alarm", { canary_alarm: FIRED }).split("\n"),
    ).toEqual([
      frozenFired.alarm.message,
      `What to do next: ${frozenFired.alarm.fix}`,
    ]);
  });
});

describe("a signal reads only its own field", () => {
  it("does not let another signal's counts into a count's words", () => {
    expect(
      narrate("pending_suggestions", {
        suggestions: { pending: 1, refused_awaiting_rework: 7, total: 8 },
        gaps: { open_total: 9, answered_in_vault: 6 },
      }),
    ).toBe("1 suggestion(s) pending review.");
  });
});

describe("a signal that arrives without the field it rests on", () => {
  it.each([
    ["gaps_answered_in_vault", { gaps: { open_total: 2 } }],
    ["baseline_unreachable", { gate: { baseline_unreachable: null } }],
    ["baseline_unreachable", {}],
    ["canary_alarm", { canary_alarm: null }],
    ["canary_alarm", {}],
  ] as [AttentionKind, Partial<AttentionTopicRow>][])(
    "refuses to word %s from nothing",
    (kind, fields) => {
      expect(() => narrate(kind, fields)).toThrow(
        `The ${kind} signal arrived without the field it rests on.`,
      );
    },
  );
});
