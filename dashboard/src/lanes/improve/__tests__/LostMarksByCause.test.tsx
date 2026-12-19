import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LostMarksByCause } from "../LostMarksByCause";
import { ObserveStage } from "../ObserveStage";
import type { DiagnosticsWindow, GenerationDiagnosis } from "../types";

/**
 * `LostMarksByCause` owns the one read of `diagnostics_read`, and the cases
 * here count its calls: once when it opens on a topic (or the topic or vault
 * changes), once more each time the topic's newest generation rises from a
 * known value, and never otherwise.
 */

// The real package calls `window.matchMedia` at import time, which jsdom lacks.
vi.mock("uplot", () => ({ default: class {} }));

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
});

const TOPIC = "agentic-systems";
const OTHER_TOPIC = "decision-making";
const VAULT = "main";
const LOADING = "Reading lost marks by cause…";
const EMPTY =
  "no evaluation recorded for this topic yet — run one from EVAL RUN above, and its lost marks appear here.";

function skipped(generation: number): GenerationDiagnosis {
  return { status: "skipped", generation, reason: "no_trace" };
}

function windowOf(
  topic: string,
  generations: GenerationDiagnosis[],
): DiagnosticsWindow {
  return { topic, generations, has_more: false };
}

/** A client whose answer names the topic it was asked about, one skipped
 * generation each, so a row tells which topic it came from. */
function answeringClient(generation = 7) {
  return {
    diagnosticsRead: vi
      .fn()
      .mockImplementation((topic: string) =>
        Promise.resolve(windowOf(topic, [skipped(generation)])),
      ),
  };
}

type Client = ReturnType<typeof answeringClient>;

/** A client whose every answer waits until the test settles it. */
function deferredClient() {
  const pending: {
    topic: string;
    resolve: (answer: DiagnosticsWindow) => void;
    reject: (error: Error) => void;
  }[] = [];
  const diagnosticsRead = vi.fn().mockImplementation(
    (topic: string) =>
      new Promise<DiagnosticsWindow>((resolve, reject) => {
        pending.push({ topic, resolve, reject });
      }),
  );
  return { client: { diagnosticsRead }, pending };
}

function card(
  client: Client | { diagnosticsRead: Client["diagnosticsRead"] } | null,
  newestGeneration: number | null,
  topic = TOPIC,
  vault = VAULT,
) {
  return (
    <LostMarksByCause
      client={client}
      topic={topic}
      vault={vault}
      newestGeneration={newestGeneration}
    />
  );
}

/** Lets every settled read land before the count is taken. */
async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("the read moments", () => {
  it("reads once on mount, with the topic and the vault and no limit", async () => {
    const client = answeringClient();
    render(card(client, null));
    await settle();

    expect(client.diagnosticsRead.mock.calls).toEqual([[TOPIC, VAULT]]);
  });

  it("does not read again on a poll that brings the same history", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, 23));
    await settle();
    rerender(card(client, 23));
    rerender(card(client, 23));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);
  });

  it("does not read when the history first loads after the stage opened", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, null));
    await settle();
    rerender(card(client, 23));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);
  });

  it("reads when an empty history gains its first generation", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, null));
    await settle();
    rerender(card(client, 0));
    await settle();
    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);

    rerender(card(client, 1));
    await settle();
    expect(client.diagnosticsRead).toHaveBeenCalledTimes(2);
  });

  it("reads once more on each rise from a known value", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, 23));
    await settle();
    rerender(card(client, 24));
    await settle();
    rerender(card(client, 25));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(3);
  });

  it("only moves the mark on a fall, so the next rise reads from there", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, 24));
    await settle();
    rerender(card(client, 23));
    await settle();
    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);

    rerender(card(client, 24));
    await settle();
    expect(client.diagnosticsRead).toHaveBeenCalledTimes(2);
  });

  it("reads the new vault on a vault switch", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, 23));
    await settle();
    rerender(card(client, 30, TOPIC, "other"));
    await settle();

    expect(client.diagnosticsRead.mock.calls).toEqual([
      [TOPIC, VAULT],
      [TOPIC, "other"],
    ]);
  });

  it("never sends a limit, whatever moment reads", async () => {
    const client = answeringClient();
    const { rerender } = render(card(client, 0));
    await settle();
    rerender(card(client, 1));
    rerender(card(client, 1, OTHER_TOPIC));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(3);
    for (const call of client.diagnosticsRead.mock.calls) {
      expect(call).toHaveLength(2);
    }
  });
});

describe("what a person sees", () => {
  it("shows the loading line while the first read is out", async () => {
    const { client } = deferredClient();
    render(card(client, null));

    const loading = screen.getByRole("status");
    expect(loading.textContent).toBe(LOADING);
    expect(loading.className).toContain("muted");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("renders the table once generations arrive", async () => {
    render(card(answeringClient(), null));

    expect(await screen.findByRole("table")).toBeTruthy();
    expect(screen.getByText("7")).toBeTruthy();
    expect(screen.queryByText(LOADING)).toBeNull();
  });

  it("keeps the table while re-reading, until the answer replaces it", async () => {
    const { client, pending } = deferredClient();
    const { rerender } = render(card(client, 7));
    await act(async () => pending[0].resolve(windowOf(TOPIC, [skipped(7)])));
    rerender(card(client, 8));
    await settle();

    expect(pending).toHaveLength(2);
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.queryByText(LOADING)).toBeNull();

    await act(async () => pending[1].resolve(windowOf(TOPIC, [skipped(8)])));
    expect(screen.getByText("8")).toBeTruthy();
    expect(screen.queryByText("7")).toBeNull();
  });

  it("says no evaluation is recorded for a topic with no generation", async () => {
    const client = {
      diagnosticsRead: vi.fn().mockResolvedValue(windowOf(TOPIC, [])),
    };
    render(card(client, 0));

    expect(await screen.findByText(EMPTY)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows the envelope's message and its fix, muted, with no retry button", async () => {
    const client = {
      diagnosticsRead: vi
        .fn()
        .mockRejectedValue(
          new Error(
            "topic 'agentic-systems' not found To fix: pass a topic the vault holds.",
          ),
        ),
    };
    render(card(client, null));

    const message = await screen.findByText(/not found To fix: pass a topic/);
    expect(message.className).toContain("muted");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(LOADING)).toBeNull();
  });

  it("clears the previous topic's rows on a switch and shows the new topic's", async () => {
    const { client, pending } = deferredClient();
    const { rerender } = render(card(client, null));
    await act(async () => pending[0].resolve(windowOf(TOPIC, [skipped(7)])));
    expect(screen.getByText("7")).toBeTruthy();

    rerender(card(client, null, OTHER_TOPIC));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe(LOADING);
  });

  it("clears the previous vault's rows on a vault switch until the new vault answers", async () => {
    const { client, pending } = deferredClient();
    const { rerender } = render(card(client, null));
    await act(async () => pending[0].resolve(windowOf(TOPIC, [skipped(7)])));
    expect(screen.getByText("7")).toBeTruthy();

    rerender(card(client, null, TOPIC, "other"));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe(LOADING);

    await act(async () => pending[1].resolve(windowOf(TOPIC, [skipped(3)])));
    expect(screen.getByText("3")).toBeTruthy();
    expect(screen.queryByText(LOADING)).toBeNull();
  });

  it("drops an answer that lands after a switch", async () => {
    const { client, pending } = deferredClient();
    const { rerender } = render(card(client, null));
    rerender(card(client, null, OTHER_TOPIC));
    await act(async () =>
      pending[1].resolve(windowOf(OTHER_TOPIC, [skipped(4)])),
    );
    await act(async () => pending[0].resolve(windowOf(TOPIC, [skipped(9)])));
    await settle();

    expect(screen.getByText("4")).toBeTruthy();
    expect(screen.queryByText("9")).toBeNull();
  });

  it("reads nothing and renders without a client", async () => {
    render(card(null, 23));
    await settle();

    expect(screen.queryByRole("table")).toBeNull();
  });
});

const STATUS = {
  loop: {
    stage: "idle",
    runner: { alive: false, pid: null, beat_at: null, interval_seconds: null },
    baseline_scalar: 0.62,
    progress: null,
  },
};

function metricsOf(topic: string, generations: number[]) {
  return {
    topic,
    records: generations.map((generation) => ({
      generation,
      scalar: 0.6,
      timestamp: "2026-12-01T00:00:00Z",
    })),
  };
}

function stageClient() {
  return {
    ...answeringClient(),
    loopCadenceRead: vi.fn().mockReturnValue(new Promise(() => {})),
    loopCadence: vi.fn(),
    loopRunEval: vi.fn(),
    goalsRead: vi.fn().mockReturnValue(new Promise(() => {})),
  };
}

function stage(
  client: ReturnType<typeof stageClient>,
  topic: string,
  metrics: ReturnType<typeof metricsOf> | null,
) {
  return (
    <ObserveStage
      client={client}
      topic={topic}
      vault={VAULT}
      status={STATUS}
      metrics={metrics}
    />
  );
}

describe("inside the observe stage", () => {
  it("mounts the card after SCALAR TREND, titled and labelled exactly, with no header action", async () => {
    const { container } = render(
      stage(stageClient(), TOPIC, metricsOf(TOPIC, [7])),
    );
    await settle();

    const cards = Array.from(container.querySelectorAll(".section-card"));
    const titles = cards.map(
      (section) => section.querySelector(".microlabel")?.textContent,
    );
    expect(titles).toEqual([
      "MEASUREMENT",
      "GOALS",
      "EVAL RUN",
      "SCALAR TREND",
      "Lost marks by cause",
    ]);
    const lostMarks = cards[4];
    expect(lostMarks.getAttribute("aria-label")).toBe("Lost marks by cause");
    expect(lostMarks.querySelector(".section-card-head-actions")).toBeNull();
  });

  it("does not count a poll still holding the previous topic's history as the new topic's", async () => {
    const client = stageClient();
    const { rerender } = render(stage(client, TOPIC, metricsOf(TOPIC, [5])));
    await settle();
    rerender(stage(client, OTHER_TOPIC, metricsOf(TOPIC, [5])));
    await settle();
    rerender(stage(client, OTHER_TOPIC, metricsOf(OTHER_TOPIC, [9])));
    await settle();

    expect(client.diagnosticsRead.mock.calls).toEqual([
      [TOPIC, VAULT],
      [OTHER_TOPIC, VAULT],
    ]);
  });

  it("reads when the stage's history rises, an empty loaded history counting as zero", async () => {
    const client = stageClient();
    const { rerender } = render(stage(client, TOPIC, metricsOf(TOPIC, [])));
    await settle();
    rerender(stage(client, TOPIC, metricsOf(TOPIC, [1])));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(2);
  });

  it("does not read on a theme flip or on the SCALAR TREND disclosure", async () => {
    const client = stageClient();
    render(stage(client, TOPIC, metricsOf(TOPIC, [7])));
    await settle();

    await act(async () => {
      document.documentElement.setAttribute("data-theme", "dark");
    });
    await settle();
    fireEvent.click(screen.getByRole("button", { name: /show details/i }));
    await settle();

    expect(client.diagnosticsRead).toHaveBeenCalledTimes(1);
  });
});
