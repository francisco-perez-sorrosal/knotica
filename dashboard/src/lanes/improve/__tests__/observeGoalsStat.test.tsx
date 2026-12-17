import { cleanup, render, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { GoalsSummary } from "../../../types";
import { ObserveStage } from "../ObserveStage";

/**
 * The Observe stage's goals stat: the topic's pass rate in words, read from the
 * topic row the lane already holds. It makes no call of its own.
 */

vi.mock("uplot", () => ({ default: class {} }));

afterEach(cleanup);

const TOPIC = "memory-core";

const status = (rows: { topic: string; goals?: GoalsSummary }[]) => ({
  loop: {
    stage: "idle",
    runner: { alive: false, pid: null, beat_at: null, interval_seconds: null },
    baseline_scalar: null,
    progress: null,
  },
  topics: rows,
});

const CADENCE = {
  topic: TOPIC,
  eval_min_interval_hours: 6,
  eval_window: "",
  eval_num_threads: 4,
  arena_scorer: "heuristic",
};

function clientDouble() {
  return {
    loopCadenceRead: vi.fn(async () => CADENCE),
    loopCadence: vi.fn(),
    loopRunEval: vi.fn(),
    diagnosticsRead: vi.fn(async () => ({
      topic: TOPIC,
      generations: [],
      has_more: false,
    })),
    goalsRead: vi.fn(() => new Promise<never>(() => {})),
  };
}

function show(
  rows: { topic: string; goals?: GoalsSummary }[],
  client: ReturnType<typeof clientDouble> | null = null,
) {
  return render(
    <ObserveStage
      client={client}
      topic={TOPIC}
      vault="knotica-memory"
      status={status(rows)}
      metrics={null}
    />,
  );
}

/** The value beside the label that starts with `GOALS`, as the stat grid draws it. */
function goalsStat(container: Element): string | null {
  const stat = Array.from(container.querySelectorAll(".stat")).find((node) =>
    node.querySelector(".stat-label")?.textContent?.startsWith("GOALS"),
  );
  return stat?.querySelector(".stat-value")?.textContent ?? null;
}

describe("the Observe stage's goals stat", () => {
  it.each([
    [{ state: "absent" }, "no goals"],
    [{ state: "none_approved" }, "none approved"],
    [{ state: "counted", passing: 0, total: 6 }, "0 of 6 passing"],
    [{ state: "counted", passing: 4, total: 5 }, "4 of 5 passing"],
    [{ state: "unreadable", reason: "malformed" }, "unreadable"],
  ] as [GoalsSummary, string][])("says %j as %s", (goals, said) => {
    const { container } = show([{ topic: TOPIC, goals }]);
    expect(goalsStat(container)).toBe(said);
  });

  it("shows a state it does not know as itself, with its spaces", () => {
    const unknown = { state: "held_for_review" } as unknown as GoalsSummary;
    const { container } = show([{ topic: TOPIC, goals: unknown }]);
    expect(goalsStat(container)).toBe("held for review");
  });

  it("reads the row of the topic on screen and no other", () => {
    const { container } = show([
      { topic: "other", goals: { state: "counted", passing: 9, total: 9 } },
      { topic: TOPIC, goals: { state: "none_approved" } },
    ]);
    expect(goalsStat(container)).toBe("none approved");
  });

  it("shows a dash, not a claim, when the server sent no goals", () => {
    const { container } = show([{ topic: TOPIC }]);
    expect(goalsStat(container)).toBe("—");
  });

  it("is a labelled stat in the measurement card", () => {
    const { container } = show([{ topic: TOPIC, goals: { state: "absent" } }]);
    const card = container.querySelector('section[aria-label="Observe"]');
    expect(card?.querySelectorAll(".stat-grid")[0]?.textContent).toContain(
      "GOALS",
    );
  });

  it("makes no call beyond those the stage made without it", async () => {
    const withGoals = clientDouble();
    const without = clientDouble();
    show([{ topic: TOPIC, goals: { state: "absent" } }], withGoals);
    show([{ topic: TOPIC }], without);
    await waitFor(() => expect(withGoals.loopCadenceRead).toHaveBeenCalled());
    await waitFor(() => expect(without.loopCadenceRead).toHaveBeenCalled());
    const calls = (client: ReturnType<typeof clientDouble>) =>
      Object.entries(client).map(([name, fn]) => [name, fn.mock.calls.length]);
    expect(calls(withGoals)).toEqual(calls(without));
    expect(withGoals.loopRunEval).not.toHaveBeenCalled();
    expect(withGoals.loopCadence).not.toHaveBeenCalled();
  });
});
