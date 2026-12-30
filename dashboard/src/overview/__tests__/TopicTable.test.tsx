import { cleanup, fireEvent, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { resolveLevel } from "../../paneRouting";
import { TopicTable } from "../TopicTable";
import type {
  OverviewActivity,
  OverviewBand,
  OverviewTopic,
  OverviewTopicRead,
  Signal,
  TopicFloors,
  WorkInFlight,
} from "../types";

/**
 * The topic table of one vault's card: a real table whose every cell says its
 * state in words (a colour or an icon is never the only carrier), whose
 * unknowns are never drawn as a zero or as healthy, and whose row header opens
 * the topic's Observe stage.
 */

/** A hint left open would stay open for the next test, which shares its signal. */
afterEach(() => {
  for (const trigger of document.querySelectorAll(
    '.term-hint-trigger[aria-expanded="true"]',
  ))
    fireEvent.click(trigger);
  cleanup();
});

const NOW = Date.parse("2026-12-15T12:00:00Z");
const BASE = "http://localhost:8765/?mcp=http";

const NO_ACTIVITY: OverviewActivity = {
  status: "read",
  human: null,
  agent: null,
  gate: null,
  policy: null,
  unattributed: null,
};

const activity = (
  times: Partial<Record<keyof typeof NO_ACTIVITY, string>>,
): OverviewActivity => ({ ...NO_ACTIVITY, ...times }) as OverviewActivity;

const topic = (
  name: string,
  over: Partial<OverviewTopicRead> = {},
): OverviewTopicRead => ({
  name,
  status: "read",
  score: {
    scalar: 0.9644,
    generation: 2,
    timestamp: "t",
    harness_version: "h",
  },
  band: { state: "none" },
  trend: { direction: "level" },
  last_activity: NO_ACTIVITY,
  signals: [],
  autonomy: "off",
  ...over,
});

const signal = (
  kind: string,
  urgency: Signal["urgency"],
  count = 1,
): Signal => ({ kind, urgency, lane: "fill", count });

function show(topics: OverviewTopic[], vault = "knotica-memory") {
  const view = render(
    <TopicTable vault={vault} topics={topics} now={NOW} base={BASE} />,
  );
  const rows = Array.from(view.container.querySelectorAll("tbody tr"));
  return { ...view, rows };
}

/** The cell's first element: its words, before any second look beside them. */
const words = (row: Element, column: string): string =>
  row.querySelector(`td[data-label="${column}"]`)?.firstElementChild
    ?.textContent ?? "";

/** The cell of a row under one column's name. */
const cell = (row: Element, column: string): string =>
  row.querySelector(`td[data-label="${column}"]`)?.textContent ?? "";

describe("the table's frame", () => {
  it("is a table captioned with the vault and the rule against ranking", () => {
    const { container } = show([topic("a")], "decision-making");
    expect(container.querySelector("table caption")?.textContent).toBe(
      "Topics of decision-making. Each score is on its topic's own golden set; scores of two topics are not comparable.",
    );
  });

  it("names its nine columns", () => {
    const { container } = show([topic("a")]);
    const headers = Array.from(
      container.querySelectorAll('thead th[scope="col"]'),
    ).map((th) => th.textContent);
    expect(headers).toEqual([
      "topic",
      "autonomy",
      "score",
      "trend",
      "goals",
      "in flight",
      "floors",
      "last activity",
      "needs you",
    ]);
  });

  it("gives each topic a row header and keeps the answer's order", () => {
    const { rows } = show([topic("zeta"), topic("alpha")]);
    const names = rows.map((row) => row.querySelector('th[scope="row"]'));
    expect(names.map((th) => th?.textContent)).toEqual(["zeta", "alpha"]);
  });

  it("holds no bar, no sort control and no colour by value", () => {
    const { container } = show([topic("a"), topic("b")]);
    expect(
      container.querySelector(
        "button:not(.term-hint-trigger), progress, meter",
      ),
    ).toBeNull();
    expect(
      container.querySelector("td[data-label=score][data-tone]"),
    ).toBeNull();
  });
});

describe("the autonomy column", () => {
  it.each([
    ["on", "on"],
    ["off", "off"],
  ] as const)("says a topic reading %s as %s", (autonomy, said) => {
    const { rows } = show([topic("a", { autonomy })]);
    expect(words(rows[0] as Element, "autonomy")).toBe(said);
  });

  it("reads a row with no autonomy as off, never as on", () => {
    const { autonomy: _dropped, ...bare } = topic("a");
    const { rows } = show([bare as OverviewTopicRead]);
    expect(words(rows[0] as Element, "autonomy")).toBe("off");
  });

  it("shows a value it does not know as itself", () => {
    const { rows } = show([topic("a", { autonomy: "on_hold" })]);
    expect(words(rows[0] as Element, "autonomy")).toBe("on hold");
  });

  it("gives a topic that could not be read no autonomy cell", () => {
    const hole: OverviewTopic = {
      name: "h",
      status: "unavailable",
      reason: "unreadable",
    };
    const { rows } = show([hole]);
    expect(rows[0]?.querySelector('td[data-label="autonomy"]')).toBeNull();
  });
});

describe("the row header", () => {
  it("links to Improve, at Observe, on that topic of that vault", () => {
    const { rows } = show([topic("memory-core")]);
    const link = rows[0]?.querySelector('th[scope="row"] a');
    const level = resolveLevel(
      new URL(link?.getAttribute("href") ?? "", BASE).searchParams,
    );
    expect(level).toEqual({
      kind: "vault",
      vault: "knotica-memory",
      topic: "memory-core",
      anchor: { lane: "improve", stage: "observe" },
    });
  });

  it("keeps the connection the page was opened with", () => {
    const { rows } = show([topic("memory-core")]);
    const href = rows[0]?.querySelector("a")?.getAttribute("href") ?? "";
    expect(new URL(href, BASE).searchParams.get("mcp")).toBe("http");
  });
});

describe("a score", () => {
  it("reads four decimals with no spread when no band is in use", () => {
    const { rows } = show([topic("a")]);
    expect(cell(rows[0]!, "score")).toBe("0.9644");
  });

  it("reads its spread when a band is in use", () => {
    const band: OverviewBand = {
      state: "in_use",
      spread: 0.00288,
      harness_version: "h",
    };
    const { rows } = show([topic("a", { band })]);
    expect(cell(rows[0]!, "score")).toBe("0.9644 ±0.0029");
  });

  it("never reads a stale band's spread", () => {
    const band: OverviewBand = {
      state: "stale",
      reason: "harness_changed",
      spread: 0.5,
      harness_version: "h",
    };
    const { rows } = show([topic("a", { band })]);
    expect(cell(rows[0]!, "score")).toBe("0.9644");
  });

  it("says there is none, and never draws a zero", () => {
    const { rows } = show([topic("a", { score: null })]);
    expect(cell(rows[0]!, "score")).toBe("no score yet");
  });
});

describe("a trend that is going somewhere", () => {
  it.each([
    ["rising", "rising", "good"],
    ["falling", "falling", "warn"],
    ["level", "level", "muted"],
  ])("%s reads as its word with its tone", (direction, word, tone) => {
    const { rows } = show([topic("a", { trend: { direction } })]);
    expect(cell(rows[0]!, "trend")).toContain(word);
    expect(
      rows[0]
        ?.querySelector('td[data-label="trend"] [data-tone]')
        ?.getAttribute("data-tone"),
    ).toBe(tone);
  });

  it("hides the arrow from a screen reader, which reads the word", () => {
    const { rows } = show([topic("a", { trend: { direction: "rising" } })]);
    const arrow = rows[0]?.querySelector(
      'td[data-label="trend"] [aria-hidden]',
    );
    expect(arrow?.textContent).toBe("↑");
  });
});

describe("a trend that is not known", () => {
  it.each([
    ["no_record", "unknown — no evaluation yet"],
    ["one_record", "unknown — one evaluation so far"],
    ["not_comparable", "unknown — last two evaluations not comparable"],
    ["no_band", "unknown — no noise band in use"],
  ])("%s says why, in words", (reason, words) => {
    const trend = { direction: "unknown", reason };
    const { rows } = show([topic("a", { trend })]);
    expect(cell(rows[0]!, "trend")).toBe(words);
  });

  it("draws the unknown icon and never an arrow", () => {
    const trend = { direction: "unknown", reason: "no_record" };
    const { rows } = show([topic("a", { trend })]);
    const trendCell = rows[0]?.querySelector('td[data-label="trend"]');
    expect(trendCell?.querySelector("svg")).not.toBeNull();
    expect(trendCell?.textContent).not.toMatch(/[↑↓→]|level|rising|falling/);
  });
});

describe("last activity", () => {
  const read = (last_activity: OverviewActivity) =>
    words(show([topic("a", { last_activity })]).rows[0]!, "last activity");

  it("is the newest by a person or an agent, labelled", () => {
    expect(
      read(
        activity({
          human: "2026-12-14T12:00:00Z",
          agent: "2026-12-15T10:00:00Z",
          gate: "2026-12-15T11:59:00Z",
        }),
      ),
    ).toBe("agent 2 h ago");
  });

  it("names a person as a person", () => {
    expect(read(activity({ human: "2026-12-14T12:00:00Z" }))).toBe(
      "person 1 d ago",
    );
  });

  it("falls back to the newest of another kind, labelled", () => {
    expect(
      read(
        activity({
          gate: "2026-12-15T11:00:00Z",
          policy: "2026-12-15T11:30:00Z",
          unattributed: "2026-12-09T12:00:00Z",
        }),
      ),
    ).toBe("loop 30 min ago");
  });

  it("holds the time as a machine-readable one", () => {
    const { rows } = show([
      topic("a", {
        last_activity: activity({ agent: "2026-12-15T10:00:00Z" }),
      }),
    ]);
    expect(rows[0]?.querySelector("time")?.getAttribute("datetime")).toBe(
      "2026-12-15T10:00:00Z",
    );
  });

  it("says there is no commit when every kind is empty", () => {
    expect(read(NO_ACTIVITY)).toBe("no commit yet");
  });

  it("says the history is unreadable, which no commit is not", () => {
    expect(read({ status: "unavailable" })).toBe("history unreadable");
  });
});

describe("what needs you", () => {
  const needs = (signals: Signal[]) =>
    show([topic("a", { signals })]).rows[0]!.querySelector(
      'td[data-label="needs you"]',
    )!;

  it("says nothing, in words, when no signal stands", () => {
    expect(needs([]).textContent).toBe("nothing");
  });

  it.each([
    ["blocked", "state:blocked", "bad"],
    ["waiting", "state:pending", "warn"],
    ["running", "state:running", "running"],
  ] as const)(
    "a %s signal has its own shape and tone, and its urgency first",
    (urgency, _icon, tone) => {
      const item = needs([signal("compile_ready", urgency)]).querySelector(
        "li",
      );
      expect(item?.getAttribute("data-tone")).toBe(tone);
      expect(item?.querySelector("svg")).not.toBeNull();
      expect(item?.textContent).toBe(`${urgency}: ready to compile`);
    },
  );

  it("draws the three urgencies as three different shapes", () => {
    const shapes = (["blocked", "waiting", "running"] as const).map(
      (urgency) =>
        needs([signal("compile_ready", urgency)]).querySelector("svg")
          ?.innerHTML,
    );
    expect(new Set(shapes).size).toBe(3);
    cleanup();
  });

  it("counts in words and keeps the answer's order", () => {
    const items = Array.from(
      needs([
        signal("pending_suggestions", "waiting", 51),
        signal("compile_ready", "waiting"),
        signal("runner_active", "running"),
      ]).querySelectorAll("li"),
    ).map((li) => li.textContent);
    expect(items).toEqual([
      "waiting: 51 pending suggestions",
      "waiting: ready to compile",
      "running: runner running",
    ]);
  });

  it("shows a kind it does not know as itself, under its urgency", () => {
    const item = needs([signal("tide_turned", "blocked", 2)]).querySelector(
      "li",
    );
    expect(item?.textContent).toBe("blocked: tide turned (2)");
  });
});

describe("a topic that cannot be read", () => {
  const hole: OverviewTopic = {
    name: "broken",
    status: "unavailable",
    reason: "unreadable",
  };

  it("keeps its name and says why across the other cells", () => {
    const { rows } = show([hole]);
    expect(rows[0]?.querySelector("th")?.textContent).toBe("broken");
    expect(rows[0]?.querySelector("td")?.textContent).toBe(
      "unavailable — its folder cannot be listed",
    );
    expect(rows[0]?.querySelectorAll("td").length).toBe(1);
  });

  it("spans the eight columns and is no link, since its stage cannot open", () => {
    const { rows } = show([hole]);
    expect(rows[0]?.querySelector("td")?.getAttribute("colspan")).toBe("8");
    expect(rows[0]?.querySelector("a")).toBeNull();
  });

  it("is shown beside a topic that reads, which stays real", () => {
    const { rows } = show([hole, topic("fine")]);
    expect(cell(rows[1]!, "score")).toBe("0.9644");
  });
});

describe("the in flight column", () => {
  const flight = (
    open_claims: number,
    awaiting_gate: number,
    awaiting_rework: number,
  ): WorkInFlight => ({ open_claims, awaiting_gate, awaiting_rework });
  const rowOf = (work_in_flight: OverviewTopicRead["work_in_flight"]) =>
    show([topic("a", { work_in_flight })]).rows[0]!;
  const toneOf = (row: Element) =>
    row
      .querySelector('td[data-label="in flight"] [data-tone]')
      ?.getAttribute("data-tone");

  it("names all three counts in words when any is above zero", () => {
    expect(cell(rowOf(flight(2, 1, 1)), "in flight")).toContain(
      "2 claimed · 1 at the gate · 1 refused",
    );
  });

  it("names a zero among them as a zero", () => {
    expect(cell(rowOf(flight(0, 3, 0)), "in flight")).toContain(
      "0 claimed · 3 at the gate · 0 refused",
    );
  });

  it("says none, muted, when all three are zero", () => {
    const row = rowOf(flight(0, 0, 0));
    expect(words(row, "in flight")).toBe("none");
    expect(toneOf(row)).toBe("muted");
  });

  it.each([
    ["absent", undefined],
    ["null, the branches not read", null],
  ])(
    "says a muted dash for a value that is %s, never a zero",
    (_why, value) => {
      const row = rowOf(value);
      expect(cell(row, "in flight")).toBe("—");
      expect(toneOf(row)).toBe("muted");
      expect(hintsOf(row, "in flight")).toHaveLength(0);
    },
  );

  it("warns when refused work awaits rework, and not otherwise", () => {
    expect(toneOf(rowOf(flight(0, 0, 1)))).toBe("warn");
    expect(toneOf(rowOf(flight(2, 1, 0)))).toBe("neutral");
  });

  it.each([
    ["counts", flight(1, 0, 0)],
    ["none", flight(0, 0, 0)],
  ])("explains the three words in a hint beside %s", (_what, value) => {
    const row = rowOf(value);
    expect(hintsOf(row, "in flight")).toHaveLength(1);
    expect(openHint(row, "in flight")).toContain(
      "Work in flight on this topic: open claims are sessions' branches, open until a session publishes them; at the gate is published work waiting to be judged; refused is work the gate kept for rework.",
    );
  });

  it("sits after goals", () => {
    const labels = Array.from(
      rowOf(flight(1, 0, 0)).querySelectorAll("td"),
    ).map((td) => td.getAttribute("data-label"));
    expect(labels.slice(3, 5)).toEqual(["goals", "in flight"]);
  });
});

describe("the floors column", () => {
  const counted = (total: number, failed: number): TopicFloors => ({
    switch: "off",
    verdicts: {
      state: "counted",
      total,
      failed,
      doubtful: total - failed,
      passed: 0,
      not_applicable: 0,
    },
  });
  const rowOf = (floors: OverviewTopicRead["floors"]) =>
    show([topic("a", { floors })]).rows[0]!;

  it("sits between in flight and last activity", () => {
    const labels = Array.from(rowOf(counted(3, 1)).querySelectorAll("td")).map(
      (td) => td.getAttribute("data-label"),
    );
    expect(labels.slice(4, 7)).toEqual([
      "in flight",
      "floors",
      "last activity",
    ]);
  });

  it("names the switch and what was judged, with the four counts in a hint", () => {
    const row = rowOf(counted(3, 1));
    expect(cell(row, "floors")).toContain("off · 3 judged, 1 failed");
    expect(openHint(row, "floors")).toContain(
      "1 failed, 2 doubtful, 0 passed, 0 not applicable.",
    );
  });

  it("says none judged, and explains what a floor is", () => {
    const row = rowOf(counted(0, 0));
    expect(cell(row, "floors")).toContain("off · none judged");
    expect(openHint(row, "floors")).toContain("calls no model");
  });

  it("says the verdicts are unreadable, with no count and the way out", () => {
    const row = rowOf({
      switch: "on",
      verdicts: { state: "unreadable", reason: "malformed" },
    });
    expect(words(row, "floors")).not.toMatch(/judged|failed/);
    expect(cell(row, "floors")).toContain("on · verdicts unreadable");
    expect(openHint(row, "floors")).toContain(
      "Restore the record from the vault's history.",
    );
  });

  it("says a muted dash on a server that predates the field", () => {
    const row = rowOf(undefined);
    expect(cell(row, "floors")).toBe("—");
    expect(
      row.querySelector('td[data-label="floors"] [data-tone="muted"]'),
    ).not.toBeNull();
    expect(hintsOf(row, "floors")).toHaveLength(0);
  });

  it("colours no count and raises nothing in needs you", () => {
    const row = rowOf(counted(3, 3));
    expect(
      row.querySelector(
        'td[data-label="floors"] [data-tone="bad"], td[data-label="floors"] [data-tone="warn"]',
      ),
    ).toBeNull();
    expect(cell(row, "needs you")).toBe("nothing");
  });
});

const hintsOf = (row: Element, column: string) =>
  Array.from(
    row.querySelectorAll(`td[data-label="${column}"] .term-hint-trigger`),
  );

/** Opens the one hint in a cell and returns what it says. */
function openHint(row: Element, column: string): string {
  const [trigger] = hintsOf(row, column);
  fireEvent.click(trigger!);
  return (
    row.querySelector(`td[data-label="${column}"] [role="note"]`)
      ?.textContent ?? ""
  );
}

describe("the second look at last activity", () => {
  const FIVE = activity({
    human: "2026-12-13T18:02:11Z",
    agent: "2026-12-15T10:00:00Z",
    unattributed: "2026-12-09T12:00:00Z",
  });
  const rowOf = (last_activity: OverviewActivity) =>
    show([topic("a", { last_activity })]).rows[0]!;

  it("is a button named by its term, where the history could be read", () => {
    const row = rowOf(FIVE);
    const [trigger] = hintsOf(row, "last activity");
    expect(trigger?.tagName).toBe("BUTTON");
    expect(trigger?.getAttribute("aria-label")).toBe(
      "all five kinds — what this means",
    );
    expect(trigger?.textContent).toBe("all five kinds");
  });

  it("is there with no commit yet, and not where the history is unreadable", () => {
    expect(hintsOf(rowOf(NO_ACTIVITY), "last activity")).toHaveLength(1);
    cleanup();
    expect(
      hintsOf(rowOf({ status: "unavailable" }), "last activity"),
    ).toHaveLength(0);
  });

  it("lists the five kinds in one order, `none` for a null, to the second in UTC", () => {
    const row = rowOf(FIVE);
    openHint(row, "last activity");
    const lines = Array.from(row.querySelectorAll(".activity-hint-line"));
    expect(lines.slice(0, 5).map((line) => line.textContent)).toEqual([
      "person 2026-12-13 18:02:11 UTC",
      "agent 2026-12-15 10:00:00 UTC",
      "gate none",
      "loop none",
      "unattributed 2026-12-09 12:00:00 UTC",
    ]);
  });

  it("says what is counted", () => {
    expect(openHint(rowOf(FIVE), "last activity")).toContain(
      "The newest commit of each kind on the default branch, by its committer date. Unattributed: a commit with no trailer saying who made it, which is all history from before trailers.",
    );
  });

  it("shows a time it cannot read as itself", () => {
    const row = rowOf(activity({ human: "yesterday" }));
    expect(openHint(row, "last activity")).toContain("person yesterday");
  });
});

describe("the second look at a score whose band is stale", () => {
  const stale: OverviewBand = {
    state: "stale",
    reason: "r",
    spread: 0.5,
    harness_version: "h",
  };
  const rowOf = (over: Partial<OverviewTopicRead>) =>
    show([topic("a", over)]).rows[0]!;

  it("is a button named by the score, and says the band is not in use", () => {
    const row = rowOf({ band: stale });
    const [trigger] = hintsOf(row, "score");
    expect(trigger?.getAttribute("aria-label")).toBe(
      "0.9644 — what this means",
    );
    expect(openHint(row, "score")).toContain(
      "A band was measured under another harness or golden set; it is not in use.",
    );
  });

  it.each([
    ["no band", { band: { state: "none" } as OverviewBand }],
    [
      "a band in use",
      {
        band: {
          state: "in_use",
          spread: 0.1,
          harness_version: "h",
        } as OverviewBand,
      },
    ],
    ["no score", { band: stale, score: null }],
  ])("is not there for %s", (_state, over) => {
    expect(hintsOf(rowOf(over), "score")).toHaveLength(0);
  });
});

describe("the second look at a trend that is unknown", () => {
  const rowOf = (trend: OverviewTopicRead["trend"]) =>
    show([topic("a", { trend })]).rows[0]!;

  it.each([
    [
      "not_comparable",
      "unknown — last two evaluations not comparable",
      "The two newest evaluations used different harnesses or golden sets, so their difference says nothing.",
    ],
    [
      "no_band",
      "unknown — no noise band in use",
      "A move counts as a trend only beyond the measured noise, and this topic has no band in use.",
    ],
  ])(
    "%s is a button named by its words, holding the sentence",
    (reason, text, sentence) => {
      const row = rowOf({ direction: "unknown", reason });
      const [trigger] = hintsOf(row, "trend");
      expect(trigger?.getAttribute("aria-label")).toBe(
        `${text} — what this means`,
      );
      expect(openHint(row, "trend")).toContain(sentence);
    },
  );

  it.each([
    [{ direction: "unknown", reason: "no_record" }],
    [{ direction: "unknown", reason: "one_record" }],
    [{ direction: "rising" }],
    [{ direction: "level" }],
  ])("is not there for %j", (trend) => {
    expect(hintsOf(rowOf(trend), "trend")).toHaveLength(0);
  });
});
