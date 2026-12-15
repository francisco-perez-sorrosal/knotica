import { cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { resolveLevel } from "../../paneRouting";
import { TopicTable } from "../TopicTable";
import type {
  OverviewActivity,
  OverviewBand,
  OverviewTopic,
  OverviewTopicRead,
  Signal,
} from "../types";

/**
 * The topic table of one vault's card: a real table whose every cell says its
 * state in words (a colour or an icon is never the only carrier), whose
 * unknowns are never drawn as a zero or as healthy, and whose row header opens
 * the topic's Observe stage.
 */

afterEach(cleanup);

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

  it("names its five columns", () => {
    const { container } = show([topic("a")]);
    const headers = Array.from(
      container.querySelectorAll('thead th[scope="col"]'),
    ).map((th) => th.textContent);
    expect(headers).toEqual([
      "topic",
      "score",
      "trend",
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
    expect(container.querySelector("button, progress, meter")).toBeNull();
    expect(
      container.querySelector("td[data-label=score][data-tone]"),
    ).toBeNull();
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
    cell(show([topic("a", { last_activity })]).rows[0]!, "last activity");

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

  it("spans the four columns and is no link, since its stage cannot open", () => {
    const { rows } = show([hole]);
    expect(rows[0]?.querySelector("td")?.getAttribute("colspan")).toBe("4");
    expect(rows[0]?.querySelector("a")).toBeNull();
  });

  it("is shown beside a topic that reads, which stays real", () => {
    const { rows } = show([hole, topic("fine")]);
    expect(cell(rows[1]!, "score")).toBe("0.9644");
  });
});
