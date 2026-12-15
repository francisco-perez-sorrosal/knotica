import { cleanup, fireEvent, render, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ToolClient } from "../../../toolClient";
import { HomeLane } from "../HomeLane";
import { HumanTouchLine } from "../HumanTouchLine";
import type { AttentionStatus, HumanTouch } from "../types";

vi.mock("../../visibilityPausedPoll", () => ({
  startVisibilityPausedPoll: () => () => {},
}));

afterEach(cleanup);

const MEASURED: HumanTouch = {
  state: "measured",
  touches: 11,
  attributed_changes: 350,
  unattributed_changes: 245,
  touches_per_change: 11 / 350,
};

const NOTHING_ATTRIBUTED: HumanTouch = {
  state: "measured",
  touches: 0,
  attributed_changes: 0,
  unattributed_changes: 566,
  touches_per_change: null,
};

const UNREADABLE: HumanTouch = {
  state: "unavailable",
  reason: "git log failed in /Users/someone/vaults/kb",
};

function lineText(touch: HumanTouch | undefined): string {
  return render(<HumanTouchLine touch={touch} />).container.textContent ?? "";
}

describe("HumanTouchLine", () => {
  it("tells a measured ratio with the counts behind it", () => {
    expect(lineText(MEASURED)).toContain(
      "Human touches per merged change: 0.03 (11 touches over 350 attributed changes; 245 unattributed)",
    );
  });

  it("says no change is attributed yet instead of showing a zero", () => {
    const text = lineText(NOTHING_ATTRIBUTED);
    expect(text).toContain(
      "Human touches per merged change: no attributed change (566 unattributed)",
    );
    expect(text).not.toMatch(/: 0\b/);
  });

  it("says the history could not be read and never shows the reason", () => {
    const text = lineText(UNREADABLE);
    expect(text).toContain(
      "Human touches per merged change: unavailable (history could not be read)",
    );
    expect(text).not.toContain("/Users/someone");
  });

  it("renders no row for a server that sends no metric", () => {
    const { container } = render(<HumanTouchLine touch={undefined} />);
    expect(container.textContent).toBe("");
  });

  it("offers an info affordance titled Human touch", () => {
    const { container } = render(<HumanTouchLine touch={MEASURED} />);
    fireEvent.click(
      within(container as HTMLElement).getByRole("button", {
        name: /about human touch/i,
      }),
    );
    expect(within(container as HTMLElement).getByRole("note")).toHaveProperty(
      "textContent",
      expect.stringContaining("Human touch"),
    );
  });
});

function attention(humanTouch?: HumanTouch): AttentionStatus {
  return {
    schema_version: 1,
    vault_name: "kb",
    topics: [],
    totals: {
      topics: 0,
      pending: 0,
      refused_awaiting_rework: 0,
      compile_ready: 0,
      runners_alive: 0,
    },
    last_lint: { date: null, age_days: null, stale: false },
    drift: { default_collapsed: true, count: null },
    ...(humanTouch ? { human_touch: humanTouch } : {}),
  };
}

async function renderHome(payload: AttentionStatus): Promise<HTMLElement> {
  const wikiStatus = vi.fn(async () => payload);
  const client = { wikiStatus } as unknown as ToolClient;
  const { container } = render(
    <HomeLane client={client} vault="v" onOpenAnchor={vi.fn()} />,
  );
  await vi.waitFor(() => expect(wikiStatus).toHaveBeenCalledTimes(1));
  return container as HTMLElement;
}

describe("HomeLane mounts the human-touch line", () => {
  it("places it between the attention queue and the drift row", async () => {
    const container = await renderHome(attention(MEASURED));
    await vi.waitFor(() =>
      expect(container.textContent).toContain(
        "Human touches per merged change",
      ),
    );
    const text = container.textContent ?? "";
    expect(text.indexOf("Nothing needs you")).toBeLessThan(
      text.indexOf("Human touches per merged change"),
    );
    expect(text.indexOf("Human touches per merged change")).toBeLessThan(
      text.indexOf("Note drift"),
    );
  });

  it("shows no row when the attention view carries no metric", async () => {
    const container = await renderHome(attention());
    await vi.waitFor(() =>
      expect(container.textContent).toContain("Nothing needs you"),
    );
    expect(container.textContent).not.toContain("Human touches");
  });
});
