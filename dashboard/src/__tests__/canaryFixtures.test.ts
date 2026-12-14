import { describe, expect, it } from "vitest";

import type {
  AttentionTopicRow,
  CanaryAlarm,
  CanaryBand,
  CanaryMetrics,
  CanaryReport,
  MetricsWindow,
} from "../types";
import attentionFired from "./fixtures/canary/attention-fired.json";
import frozenFired from "./fixtures/canary/frozen-fired.json";
import frozenQuiet from "./fixtures/canary/frozen-quiet.json";
import frozenUnarmed from "./fixtures/canary/frozen-unarmed.json";
import metricsWindow from "./fixtures/canary/metrics-window.json";
import none from "./fixtures/canary/none.json";
import unloadableManifest from "./fixtures/canary/unloadable-manifest.json";
import unloadableSeal from "./fixtures/canary/unloadable-seal.json";

/**
 * The fixtures are the contract between this dashboard and the server's report
 * builder: JSON of the designed shapes, with invented values. A server-side
 * test compares the key structure of what it builds for the same states with
 * these files, so the keys each state carries are pinned here exactly -- a
 * fixture that drifts from the types, or a type that drifts from a fixture,
 * fails here before it reaches a component.
 */

const FACT_KEYS = [
  "alarm",
  "band",
  "baseline",
  "baseline_runs",
  "looks",
  "recorded_at",
  "scalar",
  "sha256",
  "size",
  "state",
];

const BAND_KEYS = [
  "adopted_at",
  "canary_manifest_sha",
  "harness_version",
  "judge_samples",
  "measurements",
  "multiples",
  "questions",
  "repeats",
  "spread",
  "state",
];

const UNARMED_KEYS = ["message", "reason", "state"];
const QUIET_KEYS = ["generation", "message", "rests_on", "state"];
const FIRED_KEYS = [
  "fix",
  "generation",
  "message",
  "rests_on",
  "state",
  "word",
];

const READING_KEYS = [
  "alarm",
  "corpus_ref",
  "detectable_loss_upper",
  "outcome",
  "paired_generation",
  "principal",
  "reading_id",
  "recorded_at",
  "scalar",
];

function keys(value: object): string[] {
  return Object.keys(value).sort();
}

/** The fixture's JSON, which widens every literal to `string`, as the typed
 * shape it stands for -- after the key and value checks below have passed. */
function asReport(fixture: unknown): CanaryReport {
  return fixture as CanaryReport;
}

describe("no canary", () => {
  it("is the one-key report", () => {
    const report: CanaryReport = asReport(none);
    expect(report).toEqual({ state: "none" });
  });
});

describe("the alarm's three states", () => {
  it("unarmed carries a closed reason and the server's sentence", () => {
    const alarm = frozenUnarmed.alarm as CanaryAlarm;
    expect(keys(alarm)).toEqual(UNARMED_KEYS);
    expect(alarm).toMatchObject({ state: "unarmed", reason: "no-band" });
  });

  it("quiet rests on readings at a generation, with no fix", () => {
    const alarm = frozenQuiet.alarm as CanaryAlarm;
    expect(keys(alarm)).toEqual(QUIET_KEYS);
    expect(alarm.state).toBe("quiet");
  });

  it("fired carries its word and the fix", () => {
    const alarm = frozenFired.alarm as CanaryAlarm;
    expect(keys(alarm)).toEqual(FIRED_KEYS);
    expect(alarm).toMatchObject({ state: "fired", word: "held" });
  });
});

describe("a frozen canary", () => {
  it.each([
    ["unarmed", frozenUnarmed],
    ["quiet", frozenQuiet],
    ["fired", frozenFired],
  ])("%s carries exactly the facts the card narrates", (_label, fixture) => {
    const report = asReport(fixture);
    expect(keys(report)).toEqual(FACT_KEYS);
    expect(report.state).toBe("frozen");
  });

  it("with no band says so in one key", () => {
    expect(frozenUnarmed.band).toEqual({ state: "none" });
  });

  it("with a band in use carries every field of the band and no reason", () => {
    const band = frozenFired.band as CanaryBand;
    expect(keys(band)).toEqual(BAND_KEYS);
    expect(band.state).toBe("in_use");
  });
});

describe("an unloadable canary", () => {
  it("with a broken seal keeps its facts and names the reason", () => {
    const report = asReport(unloadableSeal);
    expect(keys(report)).toEqual([...FACT_KEYS, "reason"].sort());
    expect(report).toMatchObject({ state: "unloadable", reason: "seal" });
    expect(unloadableSeal.alarm.reason).toBe("canary-unloadable");
  });

  it("with an unreadable manifest has no size, digest or looks", () => {
    const report = asReport(unloadableManifest);
    expect(report).toMatchObject({
      state: "unloadable",
      reason: "manifest",
      size: null,
      sha256: null,
      looks: null,
    });
    expect(unloadableManifest.band).toMatchObject({
      state: "stale",
      reason: "canary-set",
    });
  });
});

describe("the attention row", () => {
  it("carries the fired object exactly as the server's alarm", () => {
    const row = attentionFired as unknown as AttentionTopicRow;
    expect(row.canary_alarm).toEqual(frozenFired.alarm);
  });
});

describe("the metrics window", () => {
  const window = metricsWindow as unknown as MetricsWindow;

  it("keeps today's keys and adds the canary's", () => {
    expect(keys(metricsWindow)).toEqual(
      [
        "canary",
        "has_more",
        "next_before_generation",
        "records",
        "skipped_malformed",
        "topic",
      ].sort(),
    );
  });

  it("lists readings with the keys the chart reads, oldest first", () => {
    const canary = window.canary as Exclude<CanaryMetrics, { state: "none" }>;
    expect(keys(canary)).toEqual(
      ["alarm", "band", "looks", "readings", "state"].sort(),
    );
    for (const reading of canary.readings) {
      expect(keys(reading)).toEqual(READING_KEYS);
    }
    const times = canary.readings.map((r) => r.recorded_at);
    expect(times).toEqual([...times].sort());
  });

  it("holds scored, unscored and unpaired readings", () => {
    const canary = window.canary as Exclude<CanaryMetrics, { state: "none" }>;
    const scoredPaired = canary.readings.filter(
      (r) => r.outcome === "scored" && r.paired_generation !== null,
    );
    expect(scoredPaired.length).toBeGreaterThan(0);
    expect(canary.readings.some((r) => r.outcome !== "scored")).toBe(true);
    expect(canary.readings.some((r) => r.paired_generation === null)).toBe(
      true,
    );
  });

  it("gives an unscored reading no alarm", () => {
    const canary = window.canary as Exclude<CanaryMetrics, { state: "none" }>;
    for (const reading of canary.readings) {
      if (reading.outcome !== "scored") expect(reading.alarm).toBeNull();
    }
  });

  it("names a look that was not scored by how it ended, and pairs it with nothing", () => {
    const canary = window.canary as Exclude<CanaryMetrics, { state: "none" }>;
    const unscored = canary.readings.filter((r) => r.outcome !== "scored");
    expect(unscored.length).toBeGreaterThan(0);
    for (const reading of unscored) {
      expect(["ceiling", "failed", "interrupted"]).toContain(reading.outcome);
      expect(reading.scalar).toBeNull();
      expect(reading.paired_generation).toBeNull();
    }
  });

  it("writes a commit the way the record does: git: and forty hex digits", () => {
    const canary = window.canary as Exclude<CanaryMetrics, { state: "none" }>;
    for (const reading of canary.readings) {
      expect(reading.corpus_ref).toMatch(/^git:[0-9a-f]{40}$/);
    }
  });
});

describe("an unloadable canary's sentence", () => {
  it.each([
    [
      "manifest",
      unloadableManifest,
      "its manifest cannot be read as a canary's",
    ],
    ["seal", unloadableSeal, "the canary's set no longer matches its manifest"],
  ])(
    "for a %s reason is the server's, naming the reason and why",
    (reason, fixture, why) => {
      expect(fixture.alarm.message).toContain(
        `Unarmed: the canary cannot be loaded (${reason}): ${why}.`,
      );
    },
  );
});
