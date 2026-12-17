import { cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ObsidianContext } from "../../../obsidianLinks";
import type { WikiStatus } from "../../../types";
import { ImproveLane } from "../ImproveLane";

/**
 * The `improve` lane says in words whether the loop works on its topic: the
 * topic-scoped status answers `autonomy`, and the lane tells it above its rail
 * as a sentence. It never offers to switch it: that act is the command's, and
 * a person's.
 */

afterEach(cleanup);

// Each stage body is already characterized by its own suite; only the header
// is under test here, so the six are stubs.
vi.mock("../InstrumentStage", () => ({ InstrumentStage: () => <div /> }));
vi.mock("../ObserveStage", () => ({ ObserveStage: () => <div /> }));
vi.mock("../GateStage", () => ({ GateStage: () => <div /> }));
vi.mock("../HealStage", () => ({ HealStage: () => <div /> }));
vi.mock("../PromoteStage", () => ({ PromoteStage: () => <div /> }));
vi.mock("../ProveStage", () => ({ ProveStage: () => <div /> }));

const OBSIDIAN = { vaultName: "", vaultPath: "" } as unknown as ObsidianContext;

const statusOf = (extra: Record<string, unknown>): WikiStatus =>
  ({ topics: [], ...extra }) as unknown as WikiStatus;

function header(status: WikiStatus | null): string {
  const { container } = render(
    <ImproveLane
      client={null}
      topic="decision-making"
      vault="main"
      status={status}
      metrics={null}
      obsidianCtx={OBSIDIAN}
    />,
  );
  return container.querySelector(".improve-autonomy")?.textContent ?? "";
}

describe("the improve lane's topic header", () => {
  it("says the loop works on a topic that reads on, and that its passes may bill", () => {
    expect(header(statusOf({ autonomy: "on" }))).toBe(
      "Autonomy: on. The loop works on this topic from its next cycle, and its passes may bill.",
    );
  });

  it("says the loop leaves a topic that reads off alone", () => {
    expect(header(statusOf({ autonomy: "off" }))).toBe(
      "Autonomy: off. The loop leaves this topic alone.",
    );
  });

  it("reads a status with no autonomy, or none at all yet, as off", () => {
    const off = "Autonomy: off. The loop leaves this topic alone.";
    expect(header(statusOf({}))).toBe(off);
    cleanup();
    expect(header(null)).toBe(off);
  });

  it("shows a value it does not know as itself, and says nothing of the loop", () => {
    expect(header(statusOf({ autonomy: "on_hold" }))).toBe(
      "Autonomy: on hold.",
    );
  });

  it("holds no control: a switch is a person's command, never a button here", () => {
    const { container } = render(
      <ImproveLane
        client={null}
        topic="decision-making"
        vault="main"
        status={statusOf({ autonomy: "on" })}
        metrics={null}
        obsidianCtx={OBSIDIAN}
      />,
    );
    expect(
      container.querySelector(".improve-autonomy button, .improve-autonomy a"),
    ).toBeNull();
  });
});
