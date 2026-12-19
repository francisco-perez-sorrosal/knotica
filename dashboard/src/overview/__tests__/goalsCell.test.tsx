import { cleanup, fireEvent, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { goalsWords } from "../overviewWords";
import { TopicTable } from "../TopicTable";
import type { GoalsSummary, OverviewTopicRead } from "../types";

/**
 * The overview's goals cell and the words both it and the Observe stat read:
 * every state of the topic row's `goals` in words, an unknown state as itself,
 * and nothing coloured by how well a topic does.
 */

afterEach(() => {
  for (const trigger of document.querySelectorAll(
    '.term-hint-trigger[aria-expanded="true"]',
  ))
    fireEvent.click(trigger);
  cleanup();
});

const MALFORMED =
  "The goals record was changed outside knotica and cannot be read. Ask the owner to restore it from the vault's history.";
const READ_FAILED = "The file could not be read; try again.";

const topic = (
  name: string,
  goals: GoalsSummary | undefined,
): OverviewTopicRead => ({
  name,
  status: "read",
  score: null,
  band: { state: "none" },
  trend: { direction: "level" },
  last_activity: {
    status: "read",
    human: null,
    agent: null,
    gate: null,
    policy: null,
    unattributed: null,
  },
  signals: [],
  autonomy: "off",
  ...(goals === undefined ? {} : { goals }),
});

function show(topics: OverviewTopicRead[]) {
  const view = render(
    <TopicTable
      vault="knotica-memory"
      topics={topics}
      now={Date.parse("2026-12-15T12:00:00Z")}
      base="http://localhost:8765/?mcp=http"
    />,
  );
  const cells = Array.from(
    view.container.querySelectorAll('td[data-label="goals"]'),
  );
  return { ...view, cells };
}

describe("the words of each goals state", () => {
  it.each([
    [{ state: "absent" }, "no goals", "no goals"],
    [{ state: "none_approved" }, "no approved goals", "none approved"],
    [
      { state: "counted", passing: 0, total: 6 },
      "0 of 6 passing",
      "0 of 6 passing",
    ],
    [
      { state: "counted", passing: 3, total: 4 },
      "3 of 4 passing",
      "3 of 4 passing",
    ],
    [
      { state: "unreadable", reason: "malformed" },
      "goals unreadable",
      "unreadable",
    ],
  ] as [GoalsSummary, string, string][])(
    "says %j as %s in the cell and %s in the stat",
    (goals, cellText, statText) => {
      expect(goalsWords(goals, "cell").text).toBe(cellText);
      expect(goalsWords(goals, "stat").text).toBe(statText);
    },
  );

  it("shows a state it does not know as itself, with its spaces", () => {
    const unknown = { state: "held_for_review" } as unknown as GoalsSummary;
    expect(goalsWords(unknown, "cell")).toEqual({
      text: "held for review",
      tone: "neutral",
      hint: null,
    });
    expect(goalsWords(unknown, "stat").text).toBe("held for review");
  });

  it("explains an unreadable record by its reason and leaves an unknown reason unexplained", () => {
    const unreadable = (reason: string): GoalsSummary => ({
      state: "unreadable",
      reason,
    });
    expect(goalsWords(unreadable("malformed"), "cell").hint).toBe(MALFORMED);
    expect(goalsWords(unreadable("read_failed"), "cell").hint).toBe(
      READ_FAILED,
    );
    expect(goalsWords(unreadable("something_new"), "cell").hint).toBeNull();
  });

  it("never colours a rate: a count is neutral and an absence is muted", () => {
    const tones = (
      [
        { state: "absent" },
        { state: "none_approved" },
        { state: "counted", passing: 6, total: 6 },
        { state: "counted", passing: 0, total: 6 },
        { state: "unreadable", reason: "malformed" },
      ] as GoalsSummary[]
    ).map((goals) => goalsWords(goals, "cell").tone);
    // Both tones are among those the contrast test measures on each theme.
    expect(new Set(tones)).toEqual(new Set(["muted", "neutral"]));
  });
});

describe("the overview's goals column", () => {
  it("sits after the trend and before the last activity", () => {
    const { container } = show([topic("a", { state: "absent" })]);
    const headers = Array.from(
      container.querySelectorAll('thead th[scope="col"]'),
    ).map((th) => th.textContent);
    expect(headers.slice(2, 5)).toEqual(["score", "trend", "goals"]);
  });

  it.each([
    [{ state: "absent" }, "no goals", "muted"],
    [{ state: "none_approved" }, "no approved goals", "neutral"],
    [{ state: "counted", passing: 0, total: 6 }, "0 of 6 passing", "neutral"],
    [{ state: "counted", passing: 6, total: 6 }, "6 of 6 passing", "neutral"],
  ] as [GoalsSummary, string, string][])(
    "says %j as %s",
    (goals, said, tone) => {
      const { cells } = show([topic("a", goals)]);
      const span = cells[0]?.firstElementChild;
      expect(span?.textContent).toBe(said);
      expect(span?.getAttribute("data-tone")).toBe(tone);
    },
  );

  it("says an unreadable record in words and explains it in a second look", () => {
    const { cells, container } = show([
      topic("a", { state: "unreadable", reason: "malformed" }),
    ]);
    const trigger = cells[0]?.querySelector(".term-hint-trigger");
    expect(trigger?.textContent).toBe("goals unreadable");
    expect(container.textContent).not.toContain(MALFORMED);
    fireEvent.click(trigger as Element);
    expect(container.querySelector('[role="note"]')?.textContent).toContain(
      MALFORMED,
    );
  });

  it("claims nothing for a row an older server sent without the field", () => {
    const { cells } = show([topic("a", undefined)]);
    const span = cells[0]?.firstElementChild;
    expect(span?.textContent).toBe("—");
    expect(span?.getAttribute("data-tone")).toBe("muted");
  });

  it("gives a topic that could not be read no goals cell", () => {
    const { container } = render(
      <TopicTable
        vault="v"
        topics={[{ name: "a", status: "unavailable", reason: "unreadable" }]}
        now={0}
        base="http://localhost:8765/?mcp=http"
      />,
    );
    expect(container.querySelector('td[data-label="goals"]')).toBeNull();
  });

  it("keeps each topic's own words in the answer's order", () => {
    const { cells } = show([
      topic("a", { state: "counted", passing: 1, total: 2 }),
      topic("b", { state: "absent" }),
    ]);
    expect(cells.map((cell) => cell.textContent)).toEqual([
      "1 of 2 passing",
      "no goals",
    ]);
  });
});
