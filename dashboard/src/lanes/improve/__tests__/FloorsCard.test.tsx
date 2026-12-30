import type { App } from "@modelcontextprotocol/ext-apps";
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BridgeToolClient, type ToolClient } from "../../../toolClient";
import { ToolRefusal } from "../../../toolClientCore";
import { FloorsCard, type FloorsRead, type VerdictRow } from "../FloorsCard";
import { GateStage } from "../GateStage";

/**
 * The gate stage's FLOORS card: the newest recorded verdicts of a topic, read
 * once when the stage opens and after a gate cycle, shown and never set.
 */

afterEach(cleanup);

const HOUR_MS = 3_600_000;
const hoursAgo = (hours: number): string =>
  new Date(Date.now() - hours * HOUR_MS).toISOString();

const row = (over: Partial<VerdictRow> = {}): VerdictRow => ({
  id: "memory-core.3f2a9c1b7d04.5be01c9a",
  kind: "work",
  work_item: "g-002",
  commit: "3f2a9c1b7d04",
  judged_at: hoursAgo(2),
  outcome: "failed",
  failed_floors: ["traceability", "quotations"],
  switch: "off",
  result: { state: "waiting" },
  superseded_by: null,
  ...over,
});

const answer = (
  items: VerdictRow[],
  over: Partial<FloorsRead> = {},
): FloorsRead => ({
  topic: "memory-core",
  floors: {
    switch: "off",
    verdicts: {
      state: "counted",
      total: items.length,
      failed: 0,
      doubtful: 0,
      passed: items.length,
      not_applicable: 0,
    },
  },
  items,
  total_count: items.length,
  has_more: false,
  next_cursor: null,
  skipped: 0,
  ...over,
});

const reading = (read: FloorsRead) => vi.fn(async () => read);

function show(
  floorsRead: ToolClient["floorsRead"],
  props: { vault?: string; gateCycles?: number } = {},
) {
  const client = { floorsRead };
  const card = (gateCycles: number) => (
    <FloorsCard
      client={client}
      topic="memory-core"
      vault={props.vault ?? "kb"}
      gateCycles={gateCycles}
    />
  );
  const view = render(card(props.gateCycles ?? 0));
  return { ...view, redraw: (cycles: number) => view.rerender(card(cycles)) };
}

const rows = (container: Element) =>
  Array.from(container.querySelectorAll(".state-list-row"));

describe("the FLOORS card's read", () => {
  it("reads ten verdicts when it opens, and says it is reading", () => {
    const floorsRead = vi.fn(() => new Promise<never>(() => {}));
    show(floorsRead);
    expect(floorsRead).toHaveBeenCalledExactlyOnceWith("memory-core", "kb", 10);
    expect(screen.getByText("Reading the verdicts")).toBeTruthy();
  });

  it("reads again after a gate cycle, and not on a rerender", async () => {
    const floorsRead = reading(answer([row()]));
    const { redraw } = show(floorsRead);
    await screen.findByText("Showing 1 of 1.");
    redraw(0);
    expect(floorsRead).toHaveBeenCalledTimes(1);
    redraw(1);
    await vi.waitFor(() => expect(floorsRead).toHaveBeenCalledTimes(2));
  });

  it("sends the improve lane's floors read", async () => {
    const calls: unknown[] = [];
    const app = {
      async callServerTool(request: unknown) {
        calls.push(request);
        return { structuredContent: {} };
      },
    } as unknown as App;
    await new BridgeToolClient(app).floorsRead("memory-core", "kb", 10);
    expect(calls).toEqual([
      {
        name: "improve",
        arguments: {
          action: "floors",
          floors_action: "read",
          topic: "memory-core",
          vault: "kb",
          limit: 10,
          principal_surface: "dashboard",
        },
      },
    ]);
  });

  it("is read again by the gate stage once a cycle has run", async () => {
    const floorsRead = reading(answer([row()]));
    const loopRunOnce = vi.fn(async (_topic: string, confirm: string) =>
      confirm
        ? { billed: true, message: "gated" }
        : { confirm_nonce: "n", estimated_cost: "one cycle" },
    );
    const client = { floorsRead, loopRunOnce } as unknown as ToolClient;
    const status = {
      gate: { baseline_unreachable: null },
      loop: {
        pending_candidates: [{ branch: "loop/c/x", sha: "abc", pending: true }],
      },
    } as never;
    render(
      <GateStage
        client={client}
        topic="memory-core"
        vault="kb"
        status={status}
      />,
    );
    await screen.findByText("Showing 1 of 1.");
    fireEvent.click(screen.getByTestId("gate-run-once-preview"));
    fireEvent.click(await screen.findByTestId("gate-run-once-confirm"));
    await vi.waitFor(() => expect(floorsRead).toHaveBeenCalledTimes(2));
  });
});

describe("the FLOORS card's rows", () => {
  it("says each verdict's outcome, subject, failed floors, result and age", async () => {
    const { container } = show(
      reading(
        answer([
          row(),
          row({
            id: "b",
            kind: "source",
            work_item: undefined,
            suggestion_id: "s_1a2b3c4d",
            outcome: "doubtful",
            failed_floors: [],
            result: { state: "merged" },
            judged_at: hoursAgo(25),
          }),
          row({ id: "c", outcome: "not_applicable", failed_floors: [] }),
        ]),
      ),
    );
    await screen.findByText("Showing 3 of 3.");
    const [work, source, none] = rows(container);
    expect(work!.querySelector(".chip")?.textContent).toBe("failed");
    expect(work!.querySelector("svg")).not.toBeNull();
    expect(work!.textContent).toContain("work g-002");
    expect(work!.textContent).toContain("traceability, quotations");
    expect(work!.textContent).toContain("waiting · 2 h ago");
    expect(source!.textContent).toContain("source s_1a2b3c4d");
    expect(source!.textContent).toContain("merged · 1 d ago");
    expect(none!.querySelector(".chip")?.textContent).toBe("not applicable");
  });

  it("says judged again, not waiting, of a verdict another replaced", async () => {
    const { container } = show(
      reading(answer([row({ superseded_by: "memory-core.3f2a9c1b7d04.aa" })])),
    );
    await screen.findByText("Showing 1 of 1.");
    expect(rows(container)[0]!.textContent).toContain("judged again · 2 h ago");
    expect(rows(container)[0]!.textContent).not.toContain("waiting");
  });

  it.each([
    ["off", "A failed floor is recorded and refuses nothing."],
    ["on", "A candidate that fails a floor is refused before its evaluation."],
  ])(
    "shows the switch %s and what it does, with no control",
    async (state, says) => {
      const read = answer([row()]);
      show(reading({ ...read, floors: { ...read.floors, switch: state } }));
      await screen.findByText(says);
      expect(screen.getByText(`switch ${state}`)).toBeTruthy();
      expect(screen.queryByRole("switch")).toBeNull();
      expect(screen.queryByRole("checkbox")).toBeNull();
      expect(screen.getAllByRole("button")).toHaveLength(1); // the copy button
    },
  );

  it.each([
    ["kb", " --vault kb"],
    ["", ""],
  ])(
    "names the command that opens a verdict, vault %j",
    async (vault, scope) => {
      show(reading(answer([row()], { total_count: 14 })), { vault });
      await screen.findByText("Showing 1 of 14.");
      expect(
        screen.getByText(
          `knotica improve floors --topic memory-core${scope} --verdict memory-core.3f2a9c1b7d04.5be01c9a`,
        ),
      ).toBeTruthy();
    },
  );
});

describe("the FLOORS card's other states", () => {
  it("says nothing has been judged yet", async () => {
    show(reading(answer([])));
    await screen.findByText(
      "No candidate has been judged yet. The gate judges the next work or source it takes up.",
    );
    expect(screen.queryByText(/^Showing/)).toBeNull();
  });

  it("shows a refusal's message and fix, and reads again on Retry", async () => {
    const floorsRead = vi
      .fn()
      .mockRejectedValueOnce(
        new ToolRefusal("No topic. To fix: add it.", "TOPIC_NOT_FOUND", {
          message: "No topic.",
          fix: "add it.",
        }),
      )
      .mockResolvedValue(answer([row()]));
    show(floorsRead);
    await screen.findByText("No topic.");
    expect(screen.getByText("To fix: add it.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("Showing 1 of 1.");
    expect(floorsRead).toHaveBeenCalledTimes(2);
  });

  it.each([
    [1, [row()], "1 record could not be read"],
    [2, [], "2 records could not be read"],
  ])(
    "counts %d records that could not be read",
    async (skipped, items, says) => {
      const { container } = show(reading(answer(items, { skipped })));
      await screen.findByText(says);
      expect(rows(container)).toHaveLength(items.length);
      expect(screen.queryByText(/No candidate has been judged/)).toBeNull();
    },
  );
});
