import { describe, expect, it } from "vitest";

import type {
  AttentionKind,
  AttentionRow,
  AttentionStatus,
  AttentionTopicRow,
  AttentionUrgency,
  Signal,
} from "../../../types";
import attentionFired from "../../../__tests__/fixtures/canary/attention-fired.json";
import { signalWords } from "../../../overview/overviewWords";
import { URGENCY_ICON } from "../AttentionTable";
import { deriveAttentionRows, sortAttentionRows } from "../attentionRows";

/**
 * `deriveAttentionRows` reads the server's own `signals`: one row per signal,
 * in the answer's order, its urgency and lane as sent, its words from the
 * topic's other fields. The rule that decides a signal is the server's; these
 * tests give the function answers and pin the rows, never a derivation.
 */

const FIRED = attentionFired.canary_alarm as NonNullable<
  AttentionTopicRow["canary_alarm"]
>;

/** The server's urgency and lane for each kind, as the fixtures below send them. */
const RULES: Record<
  AttentionKind,
  [AttentionUrgency, "fill" | "improve" | "tend"]
> = {
  refused_rework: ["blocked", "fill"],
  pending_suggestions: ["waiting", "fill"],
  gaps_awaiting_discovery: ["waiting", "fill"],
  gaps_answered_in_vault: ["waiting", "fill"],
  arena_aborted: ["blocked", "improve"],
  baseline_unreachable: ["blocked", "improve"],
  canary_alarm: ["waiting", "improve"],
  compile_ready: ["waiting", "improve"],
  runner_active: ["running", "improve"],
  instrument_changed: ["blocked", "improve"],
  unattended_commits: ["waiting", "tend"],
};

function signal(kind: AttentionKind, count = 1): Signal {
  const [urgency, lane] = RULES[kind];
  return { kind, urgency, lane, count };
}

const QUIET: AttentionTopicRow = {
  topic: "quiet-topic",
  suggestions: { pending: 0, refused_awaiting_rework: 0, total: 0 },
  gaps: { open_total: 0 },
  arena: { stage: null },
  compile_ready: false,
  runner: { alive: false },
  signals: [],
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

function rowsFor(topic: AttentionTopicRow): AttentionRow[] {
  return deriveAttentionRows(payload([topic]));
}

const ROUTED_WORDS: [AttentionKind, Partial<AttentionTopicRow>, string][] = [
  [
    "refused_rework",
    { suggestions: { pending: 0, refused_awaiting_rework: 1, total: 1 } },
    "1 suggestion(s) refused, awaiting rework.",
  ],
  [
    "pending_suggestions",
    { suggestions: { pending: 4, refused_awaiting_rework: 0, total: 4 } },
    "4 suggestion(s) pending review.",
  ],
  [
    "gaps_awaiting_discovery",
    { gaps: { open_total: 3 } },
    "3 open gap(s), no discovery run yet.",
  ],
  [
    "gaps_answered_in_vault",
    { gaps: { open_total: 2, answered_in_vault: 2 } },
    "2 open gap(s) whose sources the vault already stores — retrieval or linking, not acquisition.",
  ],
  [
    "arena_aborted",
    { arena: { stage: "aborted" } },
    "A prompt race was refused before scoring.",
  ],
  [
    "baseline_unreachable",
    {
      gate: { baseline_unreachable: { baseline: 0.9581, last_scalar: 0.8923 } },
    },
    "Gate baseline 0.9581 is above the corpus's own 0.8923 — nothing can pass.",
  ],
  ["compile_ready", { compile_ready: true }, "Ready to compile."],
  ["runner_active", { runner: { alive: true } }, "A loop runner is active."],
];

describe.each([
  [
    "instrument_changed",
    2,
    "2 part(s) of the instrument (band, baseline, golden set, canary) changed without a person's act. Preview the repair: knotica tend doctor unattended --vault kb",
  ],
  [
    "unattended_commits",
    16,
    "16 unpushed commit(s) made while no switch allowed the loop to write. Preview the repair: knotica tend doctor unattended --vault kb",
  ],
] as const)(
  "a %s signal rests on its count and the vault, not on the topic's fields",
  (kind, count, words) => {
    it("is one row on the signal's own urgency and lane, told with the vault's preview command", () => {
      const [urgency, lane] = RULES[kind];
      expect(rowsFor({ ...QUIET, signals: [signal(kind, count)] })).toEqual([
        {
          topic: "quiet-topic",
          lane,
          urgency,
          kind,
          narration: words,
          action: "Open",
        },
      ]);
    });
  },
);

describe.each(ROUTED_WORDS)("a %s signal", (kind, fields, words) => {
  const topic = {
    ...QUIET,
    topic: "rag-patterns",
    ...fields,
    signals: [signal(kind)],
  };

  it("is one row on the signal's own urgency and lane", () => {
    const [urgency, lane] = RULES[kind];
    expect(rowsFor(topic)).toEqual([
      {
        topic: "rag-patterns",
        lane,
        urgency,
        kind,
        narration: words,
        action: urgency === "running" ? "Watch" : "Open",
      },
    ]);
  });
});

describe("the rows are the server's signals, nothing derived from the fields", () => {
  it("drops a topic whose signals are empty, however its fields read", () => {
    const loud: AttentionTopicRow = {
      ...QUIET,
      suggestions: { pending: 4, refused_awaiting_rework: 1, total: 5 },
      gaps: { open_total: 3, answered_in_vault: 2 },
      arena: { stage: "aborted" },
      compile_ready: true,
      runner: { alive: true },
      signals: [],
    };
    expect(rowsFor(loud)).toEqual([]);
  });

  it("an empty vault (no topics) produces no rows", () => {
    expect(deriveAttentionRows(payload([]))).toEqual([]);
  });

  it("emits one row per signal in the answer's order, one topic or several", () => {
    const topics: AttentionTopicRow[] = [
      {
        ...QUIET,
        topic: "a",
        signals: [signal("pending_suggestions", 4), signal("refused_rework")],
      },
      { ...QUIET, topic: "b" },
      { ...QUIET, topic: "c", signals: [signal("runner_active")] },
    ];
    expect(
      deriveAttentionRows(payload(topics)).map((r) => [r.topic, r.kind]),
    ).toEqual([
      ["a", "pending_suggestions"],
      ["a", "refused_rework"],
      ["c", "runner_active"],
    ]);
  });

  it("words a row from the signal's own kind, not from another field that also reads true", () => {
    const topic: AttentionTopicRow = {
      ...QUIET,
      suggestions: { pending: 9, refused_awaiting_rework: 1, total: 10 },
      signals: [signal("refused_rework")],
    };
    expect(rowsFor(topic).map((r) => r.narration)).toEqual([
      "1 suggestion(s) refused, awaiting rework.",
    ]);
  });
});

describe("a signal of a kind, a lane or an urgency this build does not know", () => {
  const COMPILE = signal("compile_ready");
  const ROW = {
    topic: "quiet-topic",
    lane: "improve",
    urgency: "waiting",
    kind: "compile_ready",
    narration: "Ready to compile.",
    action: "Open",
  };

  it.each([
    [
      "a kind: told as its kind in words, on the urgency and lane sent",
      { ...COMPILE, kind: "from_the_future" },
      { ...ROW, kind: "from_the_future", narration: "from the future" },
    ],
    [
      "a kind named like an object's own member",
      { ...COMPILE, kind: "toString", urgency: "blocked" },
      { ...ROW, kind: "toString", urgency: "blocked", narration: "toString" },
    ],
    [
      "a lane: still told in words, the lane as sent",
      { ...COMPILE, lane: "elsewhere" },
      { ...ROW, lane: "elsewhere" },
    ],
    [
      "an urgency: reads as blocked",
      { ...COMPILE, urgency: "urgent" },
      { ...ROW, urgency: "blocked" },
    ],
    [
      "a running unknown kind: watched, not opened",
      { ...COMPILE, kind: "from_the_future", urgency: "running" },
      {
        ...ROW,
        kind: "from_the_future",
        urgency: "running",
        narration: "from the future",
        action: "Watch",
      },
    ],
  ])("gets its row, and the other rows stay: %s", (_why, odd, expected) => {
    const topic = { ...QUIET, signals: [odd, signal("runner_active")] };
    const rows = rowsFor(topic as AttentionTopicRow);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toEqual(expected);
    expect(rows[1].kind).toBe("runner_active");
  });
});

describe("sortAttentionRows -- urgency-class ordering (blocked < waiting < running)", () => {
  function row(topic: string, kind: AttentionKind): AttentionRow {
    const [urgency, lane] = RULES[kind];
    return {
      topic,
      lane,
      urgency,
      kind,
      narration: "n",
      action: urgency === "running" ? "Watch" : "Open",
    };
  }

  it("orders a cross-topic interleave into blocked, then waiting, then running", () => {
    const sorted = sortAttentionRows([
      row("topic-c", "runner_active"),
      row("topic-a", "refused_rework"),
      row("topic-b", "pending_suggestions"),
    ]);
    expect(sorted.map((r) => [r.urgency, r.topic])).toEqual([
      ["blocked", "topic-a"],
      ["waiting", "topic-b"],
      ["running", "topic-c"],
    ]);
  });

  it("is stable within a class -- same-urgency rows keep their original relative order", () => {
    const sorted = sortAttentionRows([
      row("topic-c", "refused_rework"),
      row("topic-a", "refused_rework"),
      row("topic-b", "refused_rework"),
    ]);
    expect(sorted.map((r) => r.topic)).toEqual([
      "topic-c",
      "topic-a",
      "topic-b",
    ]);
  });

  it("does not mutate its input array", () => {
    const rows = [
      row("topic-b", "pending_suggestions"),
      row("topic-a", "refused_rework"),
    ];
    const original = [...rows];
    sortAttentionRows(rows);
    expect(rows).toEqual(original);
  });

  it("puts an aborted race above open gaps, because blocked outranks waiting", () => {
    const topics: AttentionTopicRow[] = [
      {
        ...QUIET,
        topic: "gappy",
        signals: [signal("gaps_awaiting_discovery", 2)],
      },
      { ...QUIET, topic: "raced", signals: [signal("arena_aborted")] },
    ];
    const sorted = sortAttentionRows(deriveAttentionRows(payload(topics)));
    expect(sorted.map((r) => r.topic)).toEqual(["raced", "gappy"]);
  });
});

describe("a signal that arrives without the field its words rest on", () => {
  const UNGROUNDED: [AttentionKind, Partial<AttentionTopicRow>, string][] = [
    [
      "gaps_answered_in_vault",
      { gaps: { open_total: 2 } },
      "gaps answered in vault",
    ],
    [
      "baseline_unreachable",
      { gate: { baseline_unreachable: null } },
      "baseline unreachable",
    ],
    ["canary_alarm", { canary_alarm: null }, "canary alarm"],
  ];

  it.each(UNGROUNDED)(
    "tells %s as its kind in words, on the signal's own urgency and lane",
    (kind, fields, words) => {
      const [urgency, lane] = RULES[kind];
      const topic = { ...QUIET, ...fields, signals: [signal(kind)] };
      expect(rowsFor(topic)).toEqual([
        {
          topic: "quiet-topic",
          lane,
          urgency,
          kind,
          narration: words,
          action: "Open",
        },
      ]);
    },
  );

  it.each(UNGROUNDED)(
    "never throws for %s, and a topic's other rows still show beside it",
    (kind, fields) => {
      const topic = {
        ...QUIET,
        ...fields,
        signals: [
          signal("refused_rework"),
          signal(kind),
          signal("runner_active"),
        ],
      };
      expect(rowsFor(topic).map((r) => r.kind)).toEqual([
        "refused_rework",
        kind,
        "runner_active",
      ]);
    },
  );

  it("tells a signal whose field is absent the same way as one whose field is null", () => {
    const absent = rowsFor({ ...QUIET, signals: [signal("canary_alarm")] });
    const nulled = rowsFor({
      ...QUIET,
      canary_alarm: null,
      signals: [signal("canary_alarm")],
    });
    expect(absent).toEqual(nulled);
  });
});

describe("the rule's branch conditions live on the server only", () => {
  // `@types/node` is not a project dependency, so `fs` is loaded the way the
  // other source censuses load it.
  const FS = "fs";
  const OLD_CONDITIONS: [string, RegExp][] = [
    ["refused count above zero", /refused_awaiting_rework\s*>\s*0/],
    ["pending count above zero", /suggestions\??\.pending\s*>\s*0/],
    [
      "gaps with no suggestion ever",
      /suggestions\??\.total\s*\?\?\s*0|suggestionsEverProposed/,
    ],
    ["answered gaps by a defaulted count", /answered_in_vault\s*\?\?\s*0/],
    ["the arena's aborted stage", /\barena\??\.stage\s*===\s*"aborted"/],
    ["the topic's runner alive", /\btopic\.runner\??\.alive/],
    ["the topic's compile flag", /\btopic\.compile_ready/],
  ];

  interface Fs {
    readdirSync(path: string): string[];
    statSync(path: string): { isDirectory(): boolean };
    readFileSync(path: string, encoding: string): string;
  }

  function sources(fs: Fs, dir: string): string[] {
    return fs.readdirSync(dir).flatMap((name) => {
      const path = `${dir}/${name}`;
      if (fs.statSync(path).isDirectory())
        return name === "__tests__" ? [] : sources(fs, path);
      return /\.tsx?$/.test(name) ? [path] : [];
    });
  }

  it.each(OLD_CONDITIONS)(
    "no source under dashboard/src tests %s",
    async (_what, pattern) => {
      const fs = (await import(FS)) as unknown as Fs;
      const root = new URL("../../..", import.meta.url).pathname;
      const holders = sources(fs, root).filter((path) =>
        pattern.test(fs.readFileSync(path, "utf-8")),
      );
      expect(holders).toEqual([]);
    },
  );
});

describe("the overview, Home and the nudge tell one decision", () => {
  const COUNTED: AttentionKind[] = [
    "refused_rework",
    "pending_suggestions",
    "gaps_awaiting_discovery",
    "gaps_answered_in_vault",
  ];
  const URGENCIES: AttentionUrgency[] = ["blocked", "waiting", "running"];
  /** Kinds and lanes a newer server might send; the overview words them too. */
  const FUTURE_KINDS = ["from_the_future", "disk_nearly_full"];
  const LANES_SENT = ["fill", "improve", "tend", "elsewhere"];

  type Counts = Partial<Record<AttentionKind, number>>;

  /** The fields a topic's words rest on, set from the counts its signals carry. */
  function fieldsFor(counts: Counts): AttentionTopicRow {
    const refused = counts.refused_rework ?? 0;
    const pending = counts.pending_suggestions ?? 0;
    return {
      ...QUIET,
      suggestions: {
        pending,
        refused_awaiting_rework: refused,
        total: pending + refused,
      },
      gaps: {
        open_total:
          counts.gaps_awaiting_discovery ?? counts.gaps_answered_in_vault ?? 0,
        answered_in_vault: counts.gaps_answered_in_vault,
      },
      arena: { stage: "aborted" },
      gate: { baseline_unreachable: { baseline: 0.9, last_scalar: 0.8 } },
      canary_alarm: FIRED,
      compile_ready: true,
      runner: { alive: true },
    };
  }

  /** A small seeded generator, so a failing answer is the same answer next run. */
  function seeded(seed: number): () => number {
    let state = seed;
    return () => {
      state = (state * 1664525 + 1013904223) % 2 ** 32;
      return state / 2 ** 32;
    };
  }

  function generated(next: () => number): AttentionStatus {
    const pick = <T>(items: T[]) => items[Math.floor(next() * items.length)];
    const known = Object.keys(RULES) as AttentionKind[];
    const topics = Array.from({ length: Math.floor(next() * 6) }, (_, i) => {
      const counts: Counts = {};
      const signals: Signal[] = [];
      for (const kind of [...known, ...FUTURE_KINDS]) {
        if (next() >= 0.3) continue;
        const count = 1 + Math.floor(next() * 9);
        const [urgency, lane] = Object.hasOwn(RULES, kind)
          ? RULES[kind as AttentionKind]
          : [pick(URGENCIES), pick(LANES_SENT)];
        if (Object.hasOwn(RULES, kind)) counts[kind as AttentionKind] = count;
        signals.push({
          kind,
          urgency,
          lane: next() < 0.2 ? "elsewhere" : lane,
          count,
        });
      }
      return { ...fieldsFor(counts), topic: `topic-${i}`, signals };
    });
    return payload(topics);
  }

  const leadingNumber = (words: string) => Number(words.match(/^\d+/)?.[0]);

  it.each(Array.from({ length: 200 }, (_, seed) => seed))(
    "agree on answer %i: every signal a row, told as the overview tells it, counted as the nudge counts it",
    (seed) => {
      const answer = generated(seeded(seed + 1));
      const signals = answer.topics.flatMap((t) =>
        t.signals.map((s) => ({ topic: t.topic, ...s })),
      );
      const rows = deriveAttentionRows(answer);

      // The overview draws one row per signal, as sent.
      expect(rows.map((r) => [r.topic, r.kind, r.lane, r.urgency])).toEqual(
        signals.map((s) => [s.topic, s.kind, s.lane, s.urgency]),
      );
      // The table draws each row's icon from its urgency; the overview draws
      // the same signal's from its own look. They must be the same icon.
      signals.forEach((signal, i) => {
        expect(URGENCY_ICON[rows[i].urgency]).toBe(signalWords(signal).icon);
      });

      // The nudge sums each kind's counts; Home and the overview each word the
      // same count, topic by topic.
      for (const kind of COUNTED) {
        const nudge = signals
          .filter((s) => s.kind === kind)
          .reduce((n, s) => n + s.count, 0);
        const told = (words: string[]) =>
          words.reduce((n, w) => n + leadingNumber(w), 0);
        expect(
          told(rows.filter((r) => r.kind === kind).map((r) => r.narration)),
        ).toBe(nudge);
        expect(
          told(
            signals
              .filter((s) => s.kind === kind)
              .map((s) => signalWords(s).text),
          ),
        ).toBe(nudge);
      }
    },
  );
});
