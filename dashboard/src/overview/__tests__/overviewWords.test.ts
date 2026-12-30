import { describe, expect, it } from "vitest";

import type { ActivityKind, OverviewBand, Signal, Trend } from "../types";
import {
  ACTIVITY_HINT_NOTE,
  ACTIVITY_ORDER,
  ACTIVITY_WORDS,
  autonomyWords,
  CATALOG_BUILD_COMMAND,
  catalogStateWords,
  floorsWords,
  managedWords,
  relativeTime,
  scoreHint,
  scoreWords,
  signalWords,
  spaced,
  topicReasonWords,
  trendHint,
  trendWords,
  VAULT_HOLE_FIX,
  vaultReasonWords,
} from "../overviewWords";

/**
 * The overview's words, keyed on the closed sets the server may grow: each
 * known value reads as the interface design's table, and a value the module
 * does not know is shown as itself, its underscores read as spaces.
 */

const NOW = Date.parse("2026-12-15T12:00:00Z");

const signal = (
  kind: string,
  urgency: Signal["urgency"],
  count = 1,
): Signal => ({
  kind,
  urgency,
  lane: "fill",
  count,
});

describe("a trend that is going somewhere", () => {
  it.each([
    ["rising", "↑", "rising", "good"],
    ["falling", "↓", "falling", "warn"],
    ["level", "→", "level", "muted"],
  ])("%s reads with its arrow and its tone", (direction, arrow, text, tone) => {
    expect(trendWords({ direction })).toEqual({ arrow, text, tone });
  });

  it("never reads a fall as a failure", () => {
    expect(trendWords({ direction: "falling" }).tone).not.toBe("bad");
  });
});

describe("a trend that is not known", () => {
  it.each([
    ["no_record", "unknown — no evaluation yet"],
    ["one_record", "unknown — one evaluation so far"],
    ["not_comparable", "unknown — last two evaluations not comparable"],
    ["no_band", "unknown — no noise band in use"],
  ])("%s reads in words and never as level", (reason, text) => {
    const trend: Trend = { direction: "unknown", reason };
    expect(trendWords(trend)).toEqual({ arrow: null, text, tone: "neutral" });
  });

  it("shows a reason it does not know as itself with its spaces", () => {
    expect(
      trendWords({ direction: "unknown", reason: "golden_set_gone" }).text,
    ).toBe("unknown — golden set gone");
  });

  it("says only unknown when no reason came", () => {
    expect(trendWords({ direction: "unknown" }).text).toBe("unknown");
  });

  it("shows a direction it does not know as itself, and neutral", () => {
    expect(trendWords({ direction: "swinging_wide" })).toEqual({
      arrow: null,
      text: "swinging wide",
      tone: "neutral",
    });
  });
});

describe("a signal", () => {
  it.each([
    ["refused_rework", "blocked", 2, "2 refused, awaiting rework"],
    ["pending_suggestions", "waiting", 51, "51 pending suggestions"],
    ["pending_suggestions", "waiting", 1, "1 pending suggestion"],
    ["gaps_awaiting_discovery", "waiting", 4, "4 open gaps, no discovery yet"],
    ["gaps_awaiting_discovery", "waiting", 1, "1 open gap, no discovery yet"],
    [
      "gaps_answered_in_vault",
      "waiting",
      2,
      "2 open gaps the vault already answers",
    ],
    ["arena_aborted", "blocked", 1, "prompt race aborted"],
    ["baseline_unreachable", "blocked", 1, "gate baseline unreachable"],
    ["canary_alarm", "waiting", 1, "canary alarm fired"],
    ["compile_ready", "waiting", 1, "ready to compile"],
    ["runner_active", "running", 1, "runner running"],
    [
      "instrument_changed",
      "blocked",
      2,
      "2 instrument parts changed without a person",
    ],
    [
      "instrument_changed",
      "blocked",
      1,
      "1 instrument part changed without a person",
    ],
    [
      "unattended_commits",
      "waiting",
      16,
      "16 unpushed commits made while switched off",
    ],
    [
      "unattended_commits",
      "waiting",
      1,
      "1 unpushed commit made while switched off",
    ],
  ] as const)("%s (%i) reads %s", (kind, urgency, count, text) => {
    expect(signalWords(signal(kind, urgency, count)).text).toBe(text);
  });

  it.each([
    ["blocked", "state:blocked", "bad"],
    ["waiting", "state:pending", "warn"],
    ["running", "state:running", "running"],
  ] as const)(
    "a %s one is drawn with the %s icon in the %s tone",
    (urgency, icon, tone) => {
      const { icon: drawn, tone: tinted } = signalWords(
        signal("compile_ready", urgency),
      );
      expect({ icon: drawn, tone: tinted }).toEqual({ icon, tone });
    },
  );

  it("draws an urgency it does not know as blocked", () => {
    const { icon, tone } = signalWords(
      signal("compile_ready", "urgent" as Signal["urgency"]),
    );
    expect({ icon, tone }).toEqual({ icon: "state:blocked", tone: "bad" });
  });

  it("shows a kind it does not know as itself with its count, under its urgency's icon", () => {
    expect(signalWords(signal("disk_nearly_full", "blocked", 3))).toEqual({
      text: "disk nearly full (3)",
      icon: "state:blocked",
      tone: "bad",
    });
  });
});

describe("a topic's autonomy", () => {
  it("says on in words that a person chose it, and off in words that nothing runs", () => {
    expect(autonomyWords("on")).toEqual({
      text: "on",
      sentence:
        "The loop works on this topic from its next cycle, and its passes may bill.",
      tone: "neutral",
    });
    expect(autonomyWords("off")).toEqual({
      text: "off",
      sentence: "The loop leaves this topic alone.",
      tone: "muted",
    });
  });

  it("reads an answer with no autonomy as off, as the record's absence does", () => {
    expect(autonomyWords(undefined)).toEqual(autonomyWords("off"));
  });

  it("shows a value it does not know as itself with its spaces, and says nothing of the loop", () => {
    expect(autonomyWords("on_hold")).toEqual({
      text: "on hold",
      sentence: null,
      tone: "neutral",
    });
  });
});

describe("a vault or a topic that cannot be read", () => {
  it.each([
    ["no_path", "unavailable — no path is configured for it"],
    ["missing", "unavailable — its folder is missing"],
    ["not_git", "unavailable — its folder is not a git repository"],
    ["not_vault", "unavailable — its folder has no SCHEMA.md at its root"],
    [
      "unreadable",
      "unavailable — it cannot be read (a permission or system error)",
    ],
  ])("a vault that is %s reads in words", (reason, text) => {
    expect(vaultReasonWords(reason)).toBe(text);
  });

  it("shows a vault reason it does not know as itself with its spaces", () => {
    expect(vaultReasonWords("quota_exceeded")).toBe(
      "unavailable — quota exceeded",
    );
  });

  it("says what to run to see what is wrong", () => {
    expect(VAULT_HOLE_FIX).toBe(
      "Run /knotica:use with no name to see what is wrong with it.",
    );
  });

  it("reads the one reason of a topic in words", () => {
    expect(topicReasonWords("unreadable")).toBe(
      "unavailable — its folder cannot be listed",
    );
  });

  it("shows a topic reason it does not know as itself with its spaces", () => {
    expect(topicReasonWords("half_written")).toBe("unavailable — half written");
  });
});

describe("an identifier as words", () => {
  it.each([
    ["canary_alarm", "canary alarm"],
    ["gaps_answered_in_vault", "gaps answered in vault"],
    ["plain", "plain"],
  ])("tells %s as %s", (identifier, words) => {
    expect(spaced(identifier)).toBe(words);
  });
});

describe("how a vault stands with the catalog", () => {
  const BUILD = "knotica vault catalog --apply";

  it("says a connected vault is listed at its newest commit, in a good tone", () => {
    expect(managedWords("connected", undefined, "alpha")).toEqual({
      text: "connected",
      tone: "good",
      sentence:
        "The catalog lists this vault at its newest commit, with its approved charter.",
    });
  });

  it("says a stale vault is refreshed by a build, and names the build", () => {
    expect(managedWords("stale", undefined, "alpha")).toEqual({
      text: "stale",
      tone: "neutral",
      sentence: `The catalog lists an older commit of this vault. A build refreshes it: ${BUILD}.`,
    });
  });

  it.each([
    [
      "no_charter",
      "no charter",
      "Managed on its own: the catalog cannot speak for a vault with no approved charter. A person approves one with /knotica:charter --vault alpha.",
    ],
    [
      "charter_unreadable",
      "charter unreadable",
      "Managed on its own: its charter cannot be read. A person approves it again with /knotica:charter --vault alpha.",
    ],
    [
      "no_catalog",
      "no catalog",
      "Managed on its own: this machine has no catalog. Creating one is a person's act: knotica vault catalog create --name NAME --path PATH.",
    ],
    [
      "catalog_unreadable",
      "catalog unreadable",
      "Managed on its own: the registered catalog cannot be read; its card says why.",
    ],
    [
      "not_listed",
      "not listed",
      `Managed on its own: the catalog was built before this vault was configured. A build lists it: ${BUILD}.`,
    ],
  ])(
    "tells a vault on its own for %s, its reason after a dash",
    (reason, words, sentence) => {
      expect(managedWords("standalone", reason, "alpha")).toEqual({
        text: `standalone — ${words}`,
        tone: "muted",
        sentence,
      });
    },
  );

  it("names the vault in the act a person runs for its charter", () => {
    const { sentence } = managedWords("standalone", "no_charter", "my-notes");
    expect(sentence).toContain("/knotica:charter --vault my-notes.");
  });

  it("shows a reason it does not know as itself, spaced, with no sentence", () => {
    expect(managedWords("standalone", "needs_review", "alpha")).toEqual({
      text: "standalone — needs review",
      tone: "muted",
      sentence: null,
    });
  });

  it("claims no reason when the server sends none", () => {
    expect(managedWords("standalone", undefined, "alpha")).toEqual({
      text: "standalone",
      tone: "muted",
      sentence: null,
    });
  });

  it("shows a state it does not know as itself, spaced, whatever reason comes with it", () => {
    expect(managedWords("catalog_linked", "no_charter", "alpha")).toEqual({
      text: "catalog linked",
      tone: "neutral",
      sentence: null,
    });
  });

  it("promises no connection for later in any sentence", () => {
    const states: [string, string | undefined][] = [
      ["connected", undefined],
      ["stale", undefined],
      ["standalone", "no_charter"],
      ["standalone", "charter_unreadable"],
      ["standalone", "no_catalog"],
      ["standalone", "catalog_unreadable"],
      ["standalone", "not_listed"],
    ];
    const told = states.map(([managed, reason]) =>
      String(managedWords(managed, reason, "alpha").sentence),
    );
    expect(told.filter((sentence) => /later/.test(sentence))).toEqual([]);
  });
});

describe("how the catalog stands", () => {
  it.each([
    ["current", "current", "good"],
    ["stale", "stale", "neutral"],
    ["changed_by_hand", "changed by hand", "warn"],
    ["rebuilt_elsewhere", "rebuilt elsewhere", "neutral"],
  ])("tells %s as %s in a %s tone", (state, text, tone) => {
    expect(catalogStateWords(state)).toEqual({ text, tone });
  });

  it("names the one command that builds it", () => {
    expect(CATALOG_BUILD_COMMAND).toBe("knotica vault catalog --apply");
  });
});

describe("the kinds of author", () => {
  it("names each kind, the policy's commits as the loop's", () => {
    const words: Record<ActivityKind, string> = {
      human: "person",
      agent: "agent",
      gate: "gate",
      policy: "loop",
      unattributed: "unattributed",
    };
    expect(ACTIVITY_WORDS).toEqual(words);
  });
});

describe("how long ago", () => {
  it.each([
    ["2026-12-15T11:59:16Z", "44 s ago"],
    ["2026-12-15T11:48:00Z", "12 min ago"],
    ["2026-12-15T10:00:00Z", "2 h ago"],
    ["2026-12-14T12:00:00Z", "1 d ago"],
    ["2026-12-09T12:00:00Z", "6 d ago"],
  ])("%s reads %s", (iso, text) => {
    expect(relativeTime(iso, NOW)).toBe(text);
  });

  it("rounds down, so a day short of a day is hours", () => {
    expect(relativeTime("2026-12-14T12:00:01Z", NOW)).toBe("23 h ago");
  });

  it("reads a time ahead of the clock as now, not as a negative age", () => {
    expect(relativeTime("2026-12-15T12:00:30Z", NOW)).toBe("0 s ago");
  });

  it("shows a time it cannot read as itself", () => {
    expect(relativeTime("last tuesday", NOW)).toBe("last tuesday");
  });
});

describe("a score", () => {
  const inUse: OverviewBand = {
    state: "in_use",
    spread: 0.00288,
    harness_version: "h1",
  };
  const stale: OverviewBand = {
    state: "stale",
    reason: "harness changed",
    spread: 0.00288,
    harness_version: "h0",
  };
  const score = {
    scalar: 0.96437,
    generation: 2,
    timestamp: "t",
    harness_version: "h1",
  };

  it("is four decimals with the spread when the band is in use", () => {
    expect(scoreWords(score, inUse)).toBe("0.9644 ±0.0029");
  });

  it("is four decimals alone when no band is in use", () => {
    expect(scoreWords(score, { state: "none" })).toBe("0.9644");
  });

  it("never takes a spread from a stale band", () => {
    expect(scoreWords(score, stale)).toBe("0.9644");
  });

  it("keeps a zero-ending score at four decimals", () => {
    expect(scoreWords({ ...score, scalar: 0.5 }, { state: "none" })).toBe(
      "0.5000",
    );
  });

  it("says no score yet when there is none, never zero", () => {
    expect(scoreWords(null, inUse)).toBe("no score yet");
  });
});

describe("the second looks", () => {
  const bandOf = (state: "none" | "stale"): OverviewBand =>
    state === "none"
      ? { state }
      : { state, reason: "r", spread: 0.1, harness_version: "h" };
  const score = {
    scalar: 0.5,
    generation: 1,
    timestamp: "t",
    harness_version: "h",
  };

  it("says why two evaluations are not compared", () => {
    expect(trendHint({ direction: "unknown", reason: "not_comparable" })).toBe(
      "The two newest evaluations used different harnesses or golden sets, so their difference says nothing.",
    );
  });

  it("says what a missing band means for a trend", () => {
    expect(trendHint({ direction: "unknown", reason: "no_band" })).toBe(
      "A move counts as a trend only beyond the measured noise, and this topic has no band in use.",
    );
  });

  it.each([
    [{ direction: "rising" }],
    [{ direction: "unknown", reason: "no_record" }],
    [{ direction: "unknown", reason: "one_record" }],
    [{ direction: "unknown" }],
    [{ direction: "unknown", reason: "something_new" }],
  ])("leaves %j without a sentence, its words being enough", (trend) => {
    expect(trendHint(trend)).toBeNull();
  });

  it("says a stale band is not in use, for a score that exists", () => {
    expect(scoreHint(score, bandOf("stale"))).toBe(
      "A band was measured under another harness or golden set; it is not in use.",
    );
  });

  it("leaves a score with no band, or no score, without one", () => {
    expect(scoreHint(score, bandOf("none"))).toBeNull();
    expect(scoreHint(null, bandOf("stale"))).toBeNull();
  });

  it("lists the five kinds in a fixed order, each worded", () => {
    expect(ACTIVITY_ORDER.map((kind) => ACTIVITY_WORDS[kind])).toEqual([
      "person",
      "agent",
      "gate",
      "loop",
      "unattributed",
    ]);
  });

  it("says what the five kinds count", () => {
    expect(ACTIVITY_HINT_NOTE).toMatch(/^The newest commit of each kind/);
    expect(ACTIVITY_HINT_NOTE).toMatch(
      /Unattributed: a commit with no trailer/,
    );
  });
});

describe("floorsWords", () => {
  const counted = (total: number, failed: number) => ({
    state: "counted" as const,
    total,
    failed,
    doubtful: 0,
    passed: total - failed,
    not_applicable: 0,
  });

  it("counts what was judged and failed, under the switch as it reads", () => {
    const words = floorsWords({ switch: "off", verdicts: counted(3, 1) });
    expect(words.text).toBe("off · 3 judged, 1 failed");
    expect(words.tone).toBe("neutral");
    expect(words.hint).toBe(
      "1 failed, 0 doubtful, 2 passed, 0 not applicable. A failed floor is recorded and refuses nothing.",
    );
  });

  it("says what a switched-on floor does", () => {
    expect(
      floorsWords({ switch: "on", verdicts: counted(1, 0) }).hint,
    ).toContain(
      "A candidate that fails a floor is refused before its evaluation.",
    );
  });

  it("says none judged, muted", () => {
    const words = floorsWords({ switch: "off", verdicts: counted(0, 0) });
    expect(words.text).toBe("off · none judged");
    expect(words.tone).toBe("muted");
    expect(words.hint).toContain("calls no model");
  });

  it.each([
    ["malformed", "Restore the record from the vault's history."],
    ["read_failed", "try again"],
    ["new_reason", "new reason"],
  ])("tells an unreadable record for %s", (reason, way) => {
    const words = floorsWords({
      switch: "off",
      verdicts: { state: "unreadable", reason },
    });
    expect(words.text).toBe("off · verdicts unreadable");
    expect(words.hint).toContain(way);
  });

  it("shows a state and a switch it does not know as themselves", () => {
    const words = floorsWords({
      switch: "half_on",
      verdicts: { state: "not_yet" } as never,
    });
    expect(words.text).toBe("half on · not yet");
    expect(words.hint).toBeNull();
  });
});
