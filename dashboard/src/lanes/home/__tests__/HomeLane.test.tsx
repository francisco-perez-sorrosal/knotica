import { cleanup, fireEvent, render, within } from "@testing-library/preact";
import type { JSX } from "preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ToolClient } from "../../../toolClient";

/**
 * `dashboard/src/lanes/home/HomeLane.tsx` does not exist yet -- this is the
 * RED half of a paired implementation/test step for Home's cross-topic
 * attention inbox (`dec-092`). This suite
 * spawns *before* its paired implementer, per the RED-handshake fix: the
 * standalone run below must fail at collection with a missing-module error,
 * which the paired implementation step is gated on.
 *
 * Loaded through a non-literal dynamic `import()` -- the same device
 * `m5HomeCensus.test.tsx`/`IngestGateStage.test.tsx` used for their own
 * not-yet-existing modules: a literal `import { HomeLane } from
 * "../HomeLane"` would fail `tsc --noEmit` for the whole project the moment
 * this file lands.
 *
 * Load-bearing assumptions the paired implementer may satisfy differently
 * (the paired
 * implementation wins on conflict):
 *
 *   1. `<HomeLane client={...} vault={...} onOpenAnchor={...} />` -- three
 *      props, no `topic`, since Home is cross-topic. The navigation callback
 *      was renamed when it stopped being lane-granular: it now carries the
 *      `(lane, stage)` anchor the row's kind declares.
 *   2. On mount, fetches `client.wikiStatus("", vault, "attention")` --
 *      `ToolClient.wikiStatus`'s new optional third `view` parameter this
 *      same step's implementer adds.
 *   3. Re-fetches on every tick of a `startVisibilityPausedPoll(callback,
 *      10_000)` poll (`dashboard/src/lanes/visibilityPausedPoll.ts`, Step
 *      107) -- its *own* poll, independent of `App.tsx`'s 2 s
 *      `view="summary"` poll used by every other lane's rail. The module is
 *      mocked below so this suite drives the callback directly rather than
 *      depending on real interval timing (already covered by
 *      `visibilityPausedPoll.test.ts`).
 *   4. Each row carries a `[Open]` or `[Watch]` button (`"Watch"` only for
 *      `urgency: "running"` rows) that calls `onOpenAnchor` with the anchor
 *      its `kind` declares in `attentionMeta.ts` -- the stage that holds the
 *      control, not merely the lane that contains it.
 *   5. The drift row renders unconditionally as one line with a `[Check]`
 *      affordance; per its own declared scope, `[Check]` has no click
 *      handler yet -- clicking it must not reach the client beyond the
 *      initial `wikiStatus` fetch and must not call `onOpenAnchor`.
 *   6. Payload shape is pinned from the live server seam
 *      (`core/status.py::_attention_status`/`_attention_row`), not from
 *      the design's illustrative mockup -- see
 *      `attentionRows.test.ts`'s own docblock for the full reasoning.
 *
 * Not tested here (other steps' job): the `[Check]` affordance's eventual
 * click behavior (out of this lane's declared scope), routing/pane wiring
 *, the `deriveAttentionRows` grouping logic itself (unit
 * -tested directly in `attentionRows.test.ts`).
 */

interface AttentionSuggestions {
  pending: number;
  refused_awaiting_rework: number;
}

interface AttentionSignal {
  kind: string;
  urgency: "blocked" | "waiting" | "running";
  lane: string;
  count: number;
}

interface AttentionTopicRow {
  topic: string;
  suggestions: AttentionSuggestions;
  compile_ready: boolean;
  runner: { alive: boolean };
  gaps?: { open_total: number; answered_in_vault?: number };
  signals: AttentionSignal[];
}

interface AttentionStatus {
  schema_version: number;
  vault_name: string;
  topics: AttentionTopicRow[];
  totals: {
    topics: number;
    pending: number;
    refused_awaiting_rework: number;
    compile_ready: number;
    runners_alive: number;
  };
  last_lint: { date: string | null; age_days: number | null; stale: boolean };
  drift: { default_collapsed: boolean; count: number | null };
}

type HomeLaneProps = {
  client: ToolClient | null;
  vault: string;
  onOpenAnchor: (lane: string, stage?: string | null) => void;
};

type HomeLaneComponent = (props: HomeLaneProps) => JSX.Element;

const HOME_LANE_MODULE_PATH = "../HomeLane";
const VAULT = "v";

const QUIET_TOPIC: AttentionTopicRow = {
  topic: "quiet-topic",
  suggestions: { pending: 0, refused_awaiting_rework: 0 },
  compile_ready: false,
  runner: { alive: false },
  signals: [],
};

const BLOCKED_TOPIC: AttentionTopicRow = {
  topic: "rag-patterns",
  suggestions: { pending: 0, refused_awaiting_rework: 1 },
  compile_ready: false,
  runner: { alive: false },
  signals: [
    { kind: "refused_rework", urgency: "blocked", lane: "fill", count: 1 },
  ],
};

const WAITING_TOPIC: AttentionTopicRow = {
  topic: "gap-fill",
  suggestions: { pending: 4, refused_awaiting_rework: 0 },
  compile_ready: false,
  runner: { alive: false },
  signals: [
    { kind: "pending_suggestions", urgency: "waiting", lane: "fill", count: 4 },
  ],
};

const RUNNING_TOPIC: AttentionTopicRow = {
  topic: "agentic-systems",
  suggestions: { pending: 0, refused_awaiting_rework: 0 },
  compile_ready: false,
  runner: { alive: true },
  signals: [
    { kind: "runner_active", urgency: "running", lane: "improve", count: 1 },
  ],
};

function attentionPayload(topics: AttentionTopicRow[]): AttentionStatus {
  return {
    schema_version: 1,
    vault_name: "kb",
    topics,
    totals: {
      topics: topics.length,
      pending: topics.reduce((n, t) => n + t.suggestions.pending, 0),
      refused_awaiting_rework: topics.reduce(
        (n, t) => n + t.suggestions.refused_awaiting_rework,
        0,
      ),
      compile_ready: topics.filter((t) => t.compile_ready).length,
      runners_alive: topics.filter((t) => t.runner.alive).length,
    },
    last_lint: { date: "2026-08-20", age_days: 6, stale: false },
    drift: { default_collapsed: true, count: null },
  };
}

// ---------------------------------------------------------------------------
// `visibilityPausedPoll` is mocked, not exercised for real: its own pause/
// resume contract is that hook's own suite. `startVisibilityPausedPoll` is
// referenced inside the mock factory's *nested* function only, so it reads
// `pollCallback`/`pollTeardown` lazily -- at the time `HomeLane` actually
// calls it during a render inside an `it()` block, by which point these
// bindings are already initialized (mirrors `ImproveLane.test.tsx`'s own
// `captured`-object closure convention).
// ---------------------------------------------------------------------------
let pollCallback: (() => void) | null = null;
let pollIntervalMs: number | null = null;
const pollTeardown = vi.fn();

vi.mock("../../visibilityPausedPoll", () => ({
  startVisibilityPausedPoll: (callback: () => void, intervalMs: number) => {
    pollCallback = callback;
    pollIntervalMs = intervalMs;
    return pollTeardown;
  },
}));

function fakeClient(payload: AttentionStatus) {
  const wikiStatus = vi.fn(async (..._args: unknown[]) => payload);
  const raw = { wikiStatus };
  return { client: raw as unknown as ToolClient, wikiStatus };
}

async function renderHomeLane(
  payload: AttentionStatus,
  onOpenAnchor: (lane: string, stage?: string | null) => void = vi.fn(),
) {
  const { HomeLane } = (await import(HOME_LANE_MODULE_PATH)) as {
    HomeLane: HomeLaneComponent;
  };
  const { client, wikiStatus } = fakeClient(payload);
  // `render(...).container` is typed `Element` by the library but is always
  // a real `<div>` at runtime -- the same cast `IngestGateStage.test.tsx`
  // uses for the identical reason (it is passed into `within()` directly).
  const container = render(
    <HomeLane client={client} vault={VAULT} onOpenAnchor={onOpenAnchor} />,
  ).container as HTMLElement;
  await vi.waitFor(() => expect(wikiStatus).toHaveBeenCalled());
  return { container, wikiStatus, onOpenAnchor, client };
}

beforeEach(() => {
  pollCallback = null;
  pollIntervalMs = null;
  pollTeardown.mockClear();
});

afterEach(cleanup);

describe("fetches the cross-topic attention view on mount", () => {
  it("calls wikiStatus with an empty topic and the attention view", async () => {
    const { wikiStatus } = await renderHomeLane(attentionPayload([]));
    expect(wikiStatus).toHaveBeenCalledWith("", VAULT, "attention");
  });
});

describe("blocked class", () => {
  it("renders a why-it-needs-you narration and routes [Open] to fill's Gate", async () => {
    const onOpenAnchor = vi.fn();
    const { container } = await renderHomeLane(
      attentionPayload([BLOCKED_TOPIC]),
      onOpenAnchor,
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/rag-patterns/),
    );
    fireEvent.click(within(container).getByRole("button", { name: /open/i }));
    expect(onOpenAnchor).toHaveBeenCalledTimes(1);
    expect(onOpenAnchor).toHaveBeenCalledWith("fill", "gate");
  });
});

describe("waiting class", () => {
  it("renders a pending-suggestions row and routes [Open] to fill's Approve", async () => {
    const onOpenAnchor = vi.fn();
    const { container } = await renderHomeLane(
      attentionPayload([WAITING_TOPIC]),
      onOpenAnchor,
    );
    await vi.waitFor(() => expect(container.textContent).toMatch(/gap-fill/));
    fireEvent.click(within(container).getByRole("button", { name: /open/i }));
    expect(onOpenAnchor).toHaveBeenCalledTimes(1);
    expect(onOpenAnchor).toHaveBeenCalledWith("fill", "approve");
  });
});

describe("running class", () => {
  it("renders an in-flight row with a Watch action routed to improve's Observe", async () => {
    const onOpenAnchor = vi.fn();
    const { container } = await renderHomeLane(
      attentionPayload([RUNNING_TOPIC]),
      onOpenAnchor,
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/agentic-systems/),
    );
    fireEvent.click(within(container).getByRole("button", { name: /watch/i }));
    expect(onOpenAnchor).toHaveBeenCalledTimes(1);
    expect(onOpenAnchor).toHaveBeenCalledWith("improve", "observe");
  });
});

describe("the two kinds of an unattended writer", () => {
  const UNATTENDED_TOPIC: AttentionTopicRow = {
    ...QUIET_TOPIC,
    topic: "decision-making",
    signals: [
      {
        kind: "instrument_changed",
        urgency: "blocked",
        lane: "improve",
        count: 1,
      },
      {
        kind: "unattended_commits",
        urgency: "waiting",
        lane: "tend",
        count: 16,
      },
    ],
  };

  it("renders both rows, each naming the preview command with the vault, blocked first", async () => {
    const { container } = await renderHomeLane(
      attentionPayload([UNATTENDED_TOPIC]),
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/decision-making/),
    );
    const cells = Array.from(
      within(container)
        .getByRole("table")
        .querySelectorAll("tbody tr td.muted"),
    ).map((cell) => cell.textContent ?? "");
    expect(cells).toHaveLength(2);
    expect(cells[0]).toMatch(/^1 part\(s\) of the instrument/);
    expect(cells[1]).toMatch(/^16 unpushed commit\(s\)/);
    for (const words of cells) {
      expect(words).toContain("knotica tend doctor unattended --vault kb");
    }
  });

  it("routes the tend row to Doctor in the tend lane", async () => {
    const onOpenAnchor = vi.fn();
    const { container } = await renderHomeLane(
      attentionPayload([UNATTENDED_TOPIC]),
      onOpenAnchor,
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/decision-making/),
    );
    const buttons = within(container).getAllByRole("button", { name: /open/i });
    fireEvent.click(buttons[1]);
    expect(onOpenAnchor).toHaveBeenCalledWith("tend", "doctor");
  });
});

describe("a signal that arrives without the field its words rest on", () => {
  const UNGROUNDED_TOPIC: AttentionTopicRow = {
    ...QUIET_TOPIC,
    topic: "half-told",
    gaps: { open_total: 2 },
    signals: [
      {
        kind: "gaps_answered_in_vault",
        urgency: "waiting",
        lane: "fill",
        count: 2,
      },
      { kind: "canary_alarm", urgency: "waiting", lane: "improve", count: 1 },
      {
        kind: "baseline_unreachable",
        urgency: "blocked",
        lane: "improve",
        count: 1,
      },
    ],
  };

  it("renders every row, the three in their kind's words, beside the others", async () => {
    const { container } = await renderHomeLane(
      attentionPayload([UNGROUNDED_TOPIC, RUNNING_TOPIC]),
    );
    await vi.waitFor(() => expect(container.textContent).toMatch(/half-told/));
    const table = within(container).getByRole("table");
    const cells = Array.from(table.querySelectorAll("tbody tr")).map(
      (tr) => tr.querySelector("td.muted")?.textContent,
    );
    expect(cells).toEqual([
      "baseline unreachable",
      "gaps answered in vault",
      "canary alarm",
      "A loop runner is active.",
    ]);
  });
});

describe("a signal of a kind or a lane this build does not know", () => {
  it("still gets its row, in its kind's words, beside the others", async () => {
    const topic: AttentionTopicRow = {
      ...QUIET_TOPIC,
      topic: "from-a-newer-server",
      signals: [
        {
          kind: "from_the_future",
          urgency: "blocked",
          lane: "elsewhere",
          count: 1,
        },
      ],
    };
    const { container } = await renderHomeLane(
      attentionPayload([topic, RUNNING_TOPIC]),
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/from-a-newer-server/),
    );
    expect(container.textContent).not.toMatch(/nothing needs you/i);
    const table = within(container).getByRole("table");
    const cells = Array.from(table.querySelectorAll("tbody tr")).map(
      (tr) => tr.querySelector("td.muted")?.textContent,
    );
    expect(cells).toEqual(["from the future", "A loop runner is active."]);
    expect(table.querySelector("tr[data-urgency=blocked] button")).toBeNull();
  });
});

describe("empty state -- the success state", () => {
  it("renders 'Nothing needs you' when every topic is quiet", async () => {
    const { container } = await renderHomeLane(attentionPayload([QUIET_TOPIC]));
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/nothing needs you/i),
    );
    expect(container.textContent).not.toMatch(/quiet-topic/);
  });

  it("never renders a row for a quiet topic even alongside busy ones", async () => {
    const { container } = await renderHomeLane(
      attentionPayload([QUIET_TOPIC, RUNNING_TOPIC]),
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/agentic-systems/),
    );
    expect(container.textContent).not.toMatch(/quiet-topic/);
  });
});

describe("Home is an inbox, not a rail", () => {
  it("renders no stage-rail markup", async () => {
    const { container } = await renderHomeLane(
      attentionPayload([BLOCKED_TOPIC, RUNNING_TOPIC]),
    );
    await vi.waitFor(() =>
      expect(container.textContent).toMatch(/rag-patterns/),
    );
    expect(container.querySelector(".lane-rail")).toBeNull();
    expect(container.querySelector(".lane-stage")).toBeNull();
  });
});

describe("drift row -- statement plus an info affordance, no [Check] button", () => {
  /**
   * The prior `[Check]` button had no click handler ("an affordance that
   * lies") and is removed, not wired -- one of exactly two test rewrites
   * the redesign allowed. The statement plus
   * `InfoPopover` replaces it; the popover's remediation slot carries the
   * CLI command instead of a fake in-app action.
   */
  it("renders unconditionally with a not-checked statement and an info affordance", async () => {
    const { container } = await renderHomeLane(
      attentionPayload([BLOCKED_TOPIC]),
    );
    await vi.waitFor(() => expect(container.textContent).toMatch(/drift/i));
    expect(container.textContent).toMatch(/not checked/i);
    expect(
      within(container).getByRole("button", { name: /about note drift/i }),
    ).toBeTruthy();
    expect(
      within(container).queryByRole("button", { name: /^check$/i }),
    ).toBeNull();
  });

  it("makes no client call and no onOpenAnchor call beyond the initial fetch, even when the drift info affordance is clicked", async () => {
    const payload = attentionPayload([BLOCKED_TOPIC]);
    const onOpenAnchor = vi.fn();
    const { client: raw, wikiStatus } = fakeClient(payload);
    const allowed = new Set(["wikiStatus"]);
    const offenders: string[] = [];
    const guarded = new Proxy(raw as unknown as Record<string, unknown>, {
      get(target, prop, receiver) {
        if (typeof prop === "string" && !allowed.has(prop)) {
          offenders.push(prop);
        }
        return Reflect.get(target, prop, receiver);
      },
    }) as unknown as ToolClient;

    const { HomeLane } = (await import(HOME_LANE_MODULE_PATH)) as {
      HomeLane: HomeLaneComponent;
    };
    const container = render(
      <HomeLane client={guarded} vault={VAULT} onOpenAnchor={onOpenAnchor} />,
    ).container as HTMLElement;
    await vi.waitFor(() => expect(wikiStatus).toHaveBeenCalledTimes(1));

    const infoButton = within(container).getByRole("button", {
      name: /about note drift/i,
    });
    fireEvent.click(infoButton);

    expect(offenders).toEqual([]);
    expect(wikiStatus).toHaveBeenCalledTimes(1);
    expect(onOpenAnchor).not.toHaveBeenCalled();
  });
});

describe("the poll is wired through startVisibilityPausedPoll, not a bare interval", () => {
  it("starts the poll at the 10s cadence declared by dec-092", async () => {
    await renderHomeLane(attentionPayload([]));
    expect(pollIntervalMs).toBe(10_000);
    expect(pollCallback).not.toBeNull();
  });

  it("re-fetches only when the poll's own callback fires, never on its own", async () => {
    const { wikiStatus } = await renderHomeLane(attentionPayload([]));
    expect(wikiStatus).toHaveBeenCalledTimes(1);

    // Invoking the mocked poll's captured callback is the *only* thing that
    // should trigger a second fetch -- proving the cadence is delegated to
    // `startVisibilityPausedPoll`, not a `setInterval` HomeLane runs itself.
    pollCallback?.();
    await vi.waitFor(() => expect(wikiStatus).toHaveBeenCalledTimes(2));
  });

  it("tears down the poll on unmount", async () => {
    const { HomeLane } = (await import(HOME_LANE_MODULE_PATH)) as {
      HomeLane: HomeLaneComponent;
    };
    const { client, wikiStatus } = fakeClient(attentionPayload([]));
    const { unmount } = render(
      <HomeLane client={client} vault={VAULT} onOpenAnchor={vi.fn()} />,
    );
    await vi.waitFor(() => expect(wikiStatus).toHaveBeenCalled());
    unmount();
    expect(pollTeardown).toHaveBeenCalledTimes(1);
  });
});
