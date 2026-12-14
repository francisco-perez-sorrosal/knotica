import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/preact";
import type uPlot from "uplot";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  CanaryMetrics,
  CanaryReading,
  CanaryReport,
  MetricsWindow,
} from "../../../types";
import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import frozenQuiet from "../../../__tests__/fixtures/canary/frozen-quiet.json";
import frozenUnarmed from "../../../__tests__/fixtures/canary/frozen-unarmed.json";
import metricsWindow from "../../../__tests__/fixtures/canary/metrics-window.json";
import none from "../../../__tests__/fixtures/canary/none.json";
import unloadableManifest from "../../../__tests__/fixtures/canary/unloadable-manifest.json";
import unloadableSeal from "../../../__tests__/fixtures/canary/unloadable-seal.json";
import {
  CanaryPanel,
  SYNC_KEY,
  planCanaryView,
  undrawnNote,
} from "../CanaryPanel";
import { CANARY_STATUS_ID, canaryFactsLine } from "../canaryStatus";
import { CHART_HEIGHT, paddedRange, Y_AXIS_SIZE } from "../chartTheme";
import { ObserveStage } from "../ObserveStage";

/**
 * The canary's second panel, and the card it sits in. `uplot` is a recording
 * double: what matters here is what the panel asks the chart library to draw,
 * on which data, in which colours, and what it says in text beside it.
 */

interface Instance {
  opts: uPlot.Options;
  data: uPlot.AlignedData;
  host: HTMLElement;
  destroyed: boolean;
  setSize: ReturnType<typeof vi.fn>;
}

const fake = vi.hoisted(() => {
  const instances: Array<{
    opts: unknown;
    data: unknown;
    host: HTMLElement;
    destroyed: boolean;
    setSize: ReturnType<typeof vi.fn>;
  }> = [];
  class FakeUPlot {
    static sync = vi.fn((key: string) => ({ key }));
    record: (typeof instances)[number];
    setSize = vi.fn();
    constructor(opts: unknown, data: unknown, host: HTMLElement) {
      this.record = {
        opts,
        data,
        host,
        destroyed: false,
        setSize: this.setSize,
      };
      instances.push(this.record);
    }
    destroy(): void {
      this.record.destroyed = true;
    }
  }
  return { instances, FakeUPlot };
});
vi.mock("uplot", () => ({ default: fake.FakeUPlot }));

const instances = fake.instances as Instance[];

const resizers: Array<() => void> = [];
const observed: Element[] = [];

beforeEach(() => {
  instances.length = 0;
  resizers.length = 0;
  observed.length = 0;
  fake.FakeUPlot.sync.mockClear();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resizers.push(callback);
      }
      observe(target: Element): void {
        observed.push(target);
      }
      unobserve(): void {}
      disconnect(): void {}
    },
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.theme;
});

const WINDOW = metricsWindow as unknown as MetricsWindow;
const CANARY = WINDOW.canary as Exclude<CanaryMetrics, { state: "none" }>;
const GENERATIONS = WINDOW.records.map((record) => record.generation);
const BASELINE = 0.892;
const PANEL_LABEL =
  "Canary — its own scale; its questions are written from sources";

type Scored = Extract<CanaryReading, { outcome: "scored" }>;
type Unscored = Exclude<CanaryReading, Scored>;

const GIT_COMMIT = `git:${"a".repeat(40)}`;

function reading(overrides: Partial<Scored>): Scored {
  return {
    reading_id: "cr-x",
    principal: { kind: "human", id: "person-1" },
    recorded_at: "2026-12-14T12:00:00Z",
    corpus_ref: GIT_COMMIT,
    outcome: "scored",
    scalar: 0.89,
    detectable_loss_upper: 0.0238,
    paired_generation: 3,
    alarm: { state: "quiet", reason: null },
    ...overrides,
  };
}

/** A look that did not score: it carries no score, pairing or alarm at all. */
function unscored(outcome: Unscored["outcome"]): Unscored {
  return {
    reading_id: "cr-u",
    principal: { kind: "human", id: "person-1" },
    recorded_at: "2026-12-14T12:00:00Z",
    corpus_ref: GIT_COMMIT,
    outcome,
    scalar: null,
    detectable_loss_upper: null,
    paired_generation: null,
    alarm: null,
  };
}

function panel(
  readings: CanaryReading[],
  baseline: number | null = BASELINE,
  { unloadable = false, generations = GENERATIONS } = {},
): ReturnType<typeof render> {
  return render(
    <CanaryPanel
      readings={readings}
      baseline={baseline}
      generations={generations}
      unloadable={unloadable}
      describedBy={CANARY_STATUS_ID}
    />,
  );
}

describe("what the panel plans to draw", () => {
  it("puts the newest scored, paired reading of each generation on one line", () => {
    const view = planCanaryView(CANARY.readings, GENERATIONS);
    expect(view).toMatchObject({ kind: "chart", drawn: 4 });
    if (view.kind !== "chart") return;
    expect(view.layers[0]).toEqual([
      null,
      0.894,
      0.893,
      null,
      null,
      0.886,
      0.881,
    ]);
    expect(view.layers).toHaveLength(1);
    expect(view.newest).toEqual({ scalar: 0.881, generation: 7 });
  });

  it("draws several readings at one generation as separate points", () => {
    const view = planCanaryView(
      [
        reading({ reading_id: "a", scalar: 0.9, paired_generation: 3 }),
        reading({
          reading_id: "b",
          scalar: 0.88,
          paired_generation: 3,
          recorded_at: "2026-12-14T13:00:00Z",
        }),
      ],
      GENERATIONS,
    );
    if (view.kind !== "chart") throw new Error("expected a chart");
    expect(view.layers[0][2]).toBe(0.88);
    expect(view.layers[1][2]).toBe(0.9);
    expect(view.drawn).toBe(2);
  });

  it("leaves out an unscored, an unpaired and an out-of-window reading", () => {
    const view = planCanaryView(
      [
        unscored("failed"),
        reading({ paired_generation: null }),
        reading({ paired_generation: 99 }),
        reading({ paired_generation: 4, scalar: 0.87 }),
      ],
      GENERATIONS,
    );
    if (view.kind !== "chart") throw new Error("expected a chart");
    expect(view.drawn).toBe(1);
    expect(view.layers[0].filter((value) => value !== null)).toEqual([0.87]);
  });

  it("says what is missing instead of drawing an empty chart", () => {
    expect(planCanaryView([], GENERATIONS)).toEqual({
      kind: "empty",
      line: "No canary reading yet. Its first point appears after a person takes a canary look (knotica improve eval --canary).",
    });
  });

  it("says in one line, with what was left out, that no reading can be drawn", () => {
    expect(
      planCanaryView(
        [unscored("ceiling"), unscored("interrupted")],
        GENERATIONS,
      ),
    ).toEqual({
      kind: "empty",
      line: "Nothing to draw. Not drawn: 1 stopped at a per-run ceiling, 1 interrupted (no score recorded).",
    });
    expect(
      planCanaryView([reading({ paired_generation: null })], GENERATIONS),
    ).toEqual({
      kind: "empty",
      line: "Nothing to draw. Not drawn: 1 scored reading with no main generation to pair with.",
    });
  });
});

describe("what the panel says it left out", () => {
  it("says nothing when every look is drawn, or there is no look", () => {
    expect(undrawnNote([reading({})], GENERATIONS)).toBeNull();
    expect(undrawnNote([], GENERATIONS)).toBeNull();
  });

  it("names a look that was not scored by how it ended, never as a zero", () => {
    const note = undrawnNote(
      [
        unscored("ceiling"),
        unscored("failed"),
        unscored("failed"),
        unscored("interrupted"),
        reading({}),
      ],
      GENERATIONS,
    );
    expect(note).toBe(
      "Not drawn: 1 stopped at a per-run ceiling, 2 failed, 1 interrupted (no score recorded).",
    );
  });

  it("names a scored look with no main generation to stand at", () => {
    const note = undrawnNote(
      [
        reading({ paired_generation: null }),
        reading({ paired_generation: 99 }),
        reading({}),
      ],
      GENERATIONS,
    );
    expect(note).toBe(
      "Not drawn: 2 scored readings with no main generation to pair with.",
    );
  });

  it("says both, the looks without a score first", () => {
    expect(
      undrawnNote(
        [unscored("failed"), reading({ paired_generation: null })],
        GENERATIONS,
      ),
    ).toBe(
      "Not drawn: 1 failed (no score recorded); 1 scored reading with no main generation to pair with.",
    );
  });

  it("is shown under the chart, in text, for the fixture's window", () => {
    const { container } = panel(CANARY.readings);
    expect(container.querySelector(".canary-panel-note")?.textContent).toBe(
      "Not drawn: 1 failed (no score recorded); 1 scored reading with no main generation to pair with.",
    );
  });

  it("is not repeated under the empty line, which already carries it", () => {
    const { container } = panel([unscored("interrupted")]);
    expect(container.querySelector(".canary-panel-empty")?.textContent).toBe(
      "Nothing to draw. Not drawn: 1 interrupted (no score recorded).",
    );
    expect(container.querySelector(".canary-panel-note")).toBeNull();
    cleanup();
    expect(
      panel([reading({})]).container.querySelector(".canary-panel-note"),
    ).toBeNull();
  });
});

describe("the panel", () => {
  it("is labelled in visible text with the reason a level gap is no evidence", () => {
    panel(CANARY.readings);
    expect(screen.getByText(PANEL_LABEL)).toBeTruthy();
  });

  it("is an image with a name built from the data, described by the status lines", () => {
    const { container } = panel(CANARY.readings);
    const host = container.querySelector("[role='img']");
    expect(host?.getAttribute("aria-label")).toBe(
      "Canary scalar by main generation: 4 readings drawn, newest 0.8810 at generation 7.",
    );
    expect(host?.getAttribute("aria-describedby")).toBe(CANARY_STATUS_ID);
  });

  it("names a single drawn reading in the singular", () => {
    const { container } = panel([reading({})]);
    expect(
      container.querySelector("[role='img']")?.getAttribute("aria-label"),
    ).toBe(
      "Canary scalar by main generation: 1 reading drawn, newest 0.8900 at generation 3.",
    );
  });

  it("draws one chart, as tall as the main one so its own scale has room, on the main chart's generations", () => {
    panel(CANARY.readings);
    expect(instances).toHaveLength(1);
    expect(instances[0].opts.height).toBe(CHART_HEIGHT);
    expect(instances[0].data[0]).toEqual(GENERATIONS);
  });

  it("draws the canary as hollow circles joined by dotted segments that never span a gap", () => {
    panel(CANARY.readings);
    const series = instances[0].opts.series as uPlot.Series[];
    const canary = series[1];
    expect(canary.label).toBe("Canary");
    expect(canary.dash).toEqual([2, 3]);
    expect(canary.width).toBe(1.5);
    expect(canary.spanGaps).toBe(false);
    expect(canary.points).toMatchObject({ show: true, size: 7 });
    expect(canary.points?.stroke).toBe("#d33682");
    expect(canary.points?.fill).not.toBe(canary.points?.stroke);
  });

  it("draws the canary's own baseline dashed, in the baseline colour", () => {
    panel(CANARY.readings);
    const series = instances[0].opts.series as uPlot.Series[];
    const baseline = series[series.length - 1];
    expect(baseline.label).toBe("Canary baseline");
    expect(baseline.dash).toEqual([6, 4]);
    expect(baseline.width).toBe(1);
    expect(instances[0].data[series.length - 1]).toEqual(
      GENERATIONS.map(() => BASELINE),
    );
  });

  it("draws no baseline when the canary has none", () => {
    panel(CANARY.readings, null);
    const series = instances[0].opts.series as uPlot.Series[];
    expect(series.map((entry) => entry.label)).toEqual([
      "generation",
      "Canary",
    ]);
  });

  it("draws no band", () => {
    panel(CANARY.readings);
    const opts = instances[0].opts;
    expect(opts.bands ?? []).toEqual([]);
  });

  it("syncs its cursor with the main chart's by generation, not by series", () => {
    panel(CANARY.readings);
    expect(fake.FakeUPlot.sync).toHaveBeenCalledWith(SYNC_KEY);
    expect(SYNC_KEY).toBe("observe-trend");
    expect(instances[0].opts.cursor?.sync).toMatchObject({
      key: SYNC_KEY,
      setSeries: false,
    });
  });

  it("draws nothing and says what is missing when there is nothing to draw", () => {
    const { container } = panel([]);
    expect(instances).toHaveLength(0);
    expect(container.textContent).toContain("No canary reading yet.");
    expect(container.querySelector("[role='img']")).toBeNull();
    expect(screen.getByText(PANEL_LABEL)).toBeTruthy();
  });

  it("rebuilds on a theme flip and destroys the old chart", async () => {
    panel(CANARY.readings);
    expect(instances).toHaveLength(1);
    act(() => {
      document.documentElement.dataset.theme = "dark";
    });
    await waitFor(() => expect(instances).toHaveLength(2));
    expect(instances[0].destroyed).toBe(true);
    expect(instances[1].destroyed).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// The card the panel sits in.
// ---------------------------------------------------------------------------

const STATUS_LOOP = {
  stage: null,
  runner: { alive: false, pid: null, beat_at: null, interval_seconds: null },
  baseline_scalar: 0.964,
  progress: null,
};

function stage(canary: unknown, metrics: MetricsWindow | null = WINDOW) {
  const status = {
    loop: STATUS_LOOP,
    topics: [{ topic: "memory-core", canary: canary as CanaryReport }],
  };
  return (
    <ObserveStage
      client={null}
      topic="memory-core"
      vault="kb"
      status={status}
      metrics={metrics}
    />
  );
}

function trendCard(container: Element): HTMLElement {
  const title = [...container.querySelectorAll(".microlabel")].find(
    (label) => label.textContent === "SCALAR TREND",
  );
  const card = title?.closest("section");
  if (!card) throw new Error("SCALAR TREND card not found");
  return card;
}

describe("a fired alarm opens the card", () => {
  it("shows both status lines, the main chart and the canary's panel", () => {
    const { container } = render(stage(frozenFired));
    expect(screen.getByText("Canary alarm fired")).toBeTruthy();
    expect(container.textContent).toContain(frozenFired.alarm.message);
    expect(container.textContent).toContain(frozenFired.alarm.fix);
    expect(screen.getByRole("button", { name: /Hide details/ })).toBeTruthy();
    expect(screen.getByText(PANEL_LABEL)).toBeTruthy();
    expect(instances).toHaveLength(2);
  });

  it("describes both canvases by the one status element and names the main one", () => {
    const { container } = render(stage(frozenFired));
    const hosts = [...container.querySelectorAll("[role='img']")];
    expect(hosts).toHaveLength(2);
    expect(hosts.map((host) => host.getAttribute("aria-describedby"))).toEqual([
      CANARY_STATUS_ID,
      CANARY_STATUS_ID,
    ]);
    expect(hosts[0].getAttribute("aria-label")).toBe(
      "Main scalar by generation, 7 generations.",
    );
    expect(container.querySelectorAll(`#${CANARY_STATUS_ID}`)).toHaveLength(1);
  });

  it("syncs the main chart's cursor with the canary's", () => {
    render(stage(frozenFired));
    const main = instances.find(isMain);
    expect(main?.opts.cursor?.sync).toMatchObject({
      key: SYNC_KEY,
      setSeries: false,
    });
  });

  it("keeps the text when the person closes the chart", () => {
    const { container } = render(stage(frozenFired));
    fireEvent.click(screen.getByRole("button", { name: /Hide details/ }));
    expect(screen.getByRole("button", { name: /Show details/ })).toBeTruthy();
    expect(container.querySelector("[role='img']")).toBeNull();
    expect(screen.getByText("Canary alarm fired")).toBeTruthy();
    expect(container.textContent).toContain(frozenFired.alarm.message);
  });

  it("stays closed for a person who closed it, across a refresh of the same state", () => {
    const { rerender } = render(stage(frozenFired));
    fireEvent.click(screen.getByRole("button", { name: /Hide details/ }));
    rerender(stage({ ...frozenFired }));
    expect(screen.getByRole("button", { name: /Show details/ })).toBeTruthy();
  });

  it("opens by itself when the alarm becomes fired after the card mounted", () => {
    const { rerender } = render(stage(frozenQuiet));
    expect(screen.getByRole("button", { name: /Show details/ })).toBeTruthy();
    rerender(stage(frozenFired));
    expect(screen.getByRole("button", { name: /Hide details/ })).toBeTruthy();
  });
});

describe("any other state leaves the card closed, with its words", () => {
  it.each([
    ["quiet", frozenQuiet],
    ["unarmed", frozenUnarmed],
    ["unloadable", unloadableSeal],
  ])("%s", (_label, fixture) => {
    const { container } = render(stage(fixture));
    expect(screen.getByRole("button", { name: /Show details/ })).toBeTruthy();
    expect(
      container.querySelector(".canary-alarm-line")?.textContent,
    ).toContain(fixture.alarm.message);
    expect(container.querySelector("[role='img']")).toBeNull();
    expect(instances).toHaveLength(0);
  });

  it("draws the panel once the person opens it", () => {
    render(stage(frozenQuiet));
    fireEvent.click(screen.getByRole("button", { name: /Show details/ }));
    expect(screen.getByText(PANEL_LABEL)).toBeTruthy();
    expect(instances).toHaveLength(2);
  });
});

describe("with no main reading the canary's lines still show", () => {
  it("states the alarm and draws no panel", () => {
    const empty = { ...WINDOW, records: [] };
    const { container } = render(stage(frozenFired, empty));
    expect(screen.getByText("Canary alarm fired")).toBeTruthy();
    expect(container.textContent).toContain("No eval has run");
    expect(instances).toHaveLength(0);
  });
});

describe("a topic with no canary", () => {
  const withoutCanary = (): MetricsWindow => {
    const { canary: _canary, ...rest } = WINDOW;
    return rest;
  };

  function dom(element: preact.JSX.Element, open: boolean): string {
    const { container, unmount } = render(element);
    if (open) {
      fireEvent.click(screen.getByRole("button", { name: /Show details/ }));
    }
    const html = container.innerHTML;
    unmount();
    return html;
  }

  it.each([false, true])(
    "renders the card exactly as an older server's payload does (open: %s)",
    (open) => {
      const older = (
        <ObserveStage
          client={null}
          topic="memory-core"
          vault="kb"
          status={{ loop: STATUS_LOOP }}
          metrics={withoutCanary()}
        />
      );
      expect(dom(stage(none, withoutCanary()), open)).toBe(dom(older, open));
    },
  );

  it("draws one chart with no sync and no accessible-name additions", () => {
    const { container } = render(stage(none, withoutCanary()));
    fireEvent.click(screen.getByRole("button", { name: /Show details/ }));
    expect(instances).toHaveLength(1);
    expect(instances[0].opts.cursor).toBeUndefined();
    expect(fake.FakeUPlot.sync).not.toHaveBeenCalled();
    expect(container.querySelector("[role='img']")).toBeNull();
    expect(container.querySelector(`#${CANARY_STATUS_ID}`)).toBeNull();
    expect(trendCard(container).textContent).not.toContain("Canary");
  });
});

const isMain = (chart: Instance): boolean =>
  (chart.opts.series as uPlot.Series[])[1].label === "Scalar";
/** Both charts of an open card: the main one first, the canary's second. */
function bothCharts(canary: unknown = frozenFired): Instance[] {
  render(stage(canary));
  expect(instances).toHaveLength(2);
  return [...instances].sort((a, b) => Number(isMain(b)) - Number(isMain(a)));
}

type Fn = (...args: unknown[]) => unknown;

function option<T>(value: T | undefined, what: string): T {
  if (value === undefined) throw new Error(`the chart was given no ${what}`);
  return value;
}
const axisOf = (chart: Instance, index: number): uPlot.Axis =>
  option(chart.opts.axes?.[index], `axis ${index}`);
const scaleOf = (chart: Instance, key: "x" | "y"): uPlot.Scale =>
  option(chart.opts.scales?.[key], `${key} scale`);

describe("the generation axis reads as generations, on both charts", () => {
  it("turns the time scale off and labels the axis and the legend's first entry generation", () => {
    for (const chart of bothCharts()) {
      expect(scaleOf(chart, "x").time).toBe(false);
      expect(axisOf(chart, 0).label).toBe("generation");
      const first = (chart.opts.series as uPlot.Series[])[0];
      expect(first.label).toBe("generation");
      expect((first.value as Fn)(null, 3)).toBe("3");
      expect((first.value as Fn)(null, null)).toBe("--");
    }
  });

  it("asks for whole generations only, written as whole numbers", () => {
    for (const chart of bothCharts()) {
      const axis = axisOf(chart, 0);
      const ticks = (axis.splits as Fn)() as number[];
      expect(ticks).toEqual(GENERATIONS);
      expect(ticks.every(Number.isInteger)).toBe(true);
      expect((axis.values as Fn)(null, [1, 2, 3])).toEqual(["1", "2", "3"]);
    }
  });

  it("gives both charts the same y axis width, so their plot areas keep lining up", () => {
    for (const chart of bothCharts()) {
      expect(axisOf(chart, 1).size).toBe(Y_AXIS_SIZE);
    }
  });
});

function oneGeneration(): MetricsWindow {
  const first = WINDOW.records[0];
  const canary = WINDOW.canary as Exclude<CanaryMetrics, { state: "none" }>;
  return {
    ...WINDOW,
    records: [first],
    canary: {
      ...canary,
      readings: [reading({ paired_generation: first.generation, scalar: 0.8 })],
    },
  };
}

describe("hovering reads the values the text states, to four decimals", () => {
  it("formats every value series on both charts as the text does", () => {
    for (const chart of bothCharts()) {
      const values = (chart.opts.series as uPlot.Series[]).slice(1);
      expect(values.length).toBeGreaterThan(0);
      for (const series of values) {
        expect((series.value as Fn)(null, 0.783)).toBe("0.7830");
        expect((series.value as Fn)(null, 0.79)).toBe("0.7900");
        expect((series.value as Fn)(null, null)).toBe("--");
      }
    }
  });
});

describe("the canary's own scale has room for more than one number", () => {
  it("asks the library for that range on the canary's chart only", () => {
    const [main, canary] = bothCharts();
    expect(main.opts.scales?.y).toBeUndefined();
    const range = scaleOf(canary, "y").range as Fn;
    const [low, high] = range(null, 0.5, 0.8) as [number, number];
    expect([low, high]).toEqual(paddedRange(0.5, 0.8));
  });
});

describe("a baseline still shows with a single generation", () => {
  const baselineOf = (chart: Instance): uPlot.Series =>
    (chart.opts.series as uPlot.Series[]).slice(-1)[0];

  it("is a rule through the point on one generation, which a dashed line has no length through, and the line alone on several", () => {
    render(stage(frozenFired, oneGeneration()));
    for (const chart of instances) {
      expect(baselineOf(chart).paths).toBeTypeOf("function");
      expect((axisOf(chart, 0).splits as Fn)()).toEqual([1]);
    }
    cleanup();
    instances.length = 0;
    for (const chart of bothCharts()) {
      expect(baselineOf(chart).paths).toBeUndefined();
    }
  });
});

describe("the synced cursor carries the generation, not a height", () => {
  it("syncs the x scale by value, hides the horizontal hairline, on both charts", () => {
    for (const chart of bothCharts()) {
      expect(chart.opts.cursor?.y).toBe(false);
      expect(chart.opts.cursor?.sync?.scales).toEqual(["x", null]);
    }
  });
});

describe("the charts follow their container in both directions", () => {
  function widthOf(chart: Instance, width: number): void {
    Object.defineProperty(chart.host, "clientWidth", {
      configurable: true,
      value: width,
    });
  }

  it("resizes each chart to its host's width when the container grows and when it shrinks", () => {
    const charts = bothCharts();
    expect(new Set(observed)).toEqual(
      new Set(charts.map((chart) => chart.host)),
    );
    expect(resizers).toHaveLength(2);
    for (const chart of charts) {
      const resize = resizers[observed.indexOf(chart.host)];
      widthOf(chart, 900);
      resize();
      widthOf(chart, 640);
      resize();
      widthOf(chart, 1100);
      resize();
      const height = chart.opts.height;
      expect(chart.setSize.mock.calls).toEqual([
        [{ width: 900, height }],
        [{ width: 640, height }],
        [{ width: 1100, height }],
      ]);
    }
  });
});

describe("the disclosure's glyph turns when the card is open", () => {
  it("points right when closed and down when open", () => {
    render(stage(frozenQuiet));
    const glyph = (): string | undefined =>
      screen.getByRole("button", { name: /details/ }).querySelector("span")
        ?.textContent;
    expect(glyph()).toBe("▸");
    fireEvent.click(screen.getByRole("button", { name: /Show details/ }));
    expect(glyph()).toBe("▾");
  });
});

describe("an unloadable canary is never told it has no look yet", () => {
  it("says nothing can be drawn while it cannot be loaded, and names no command", () => {
    const { container } = panel(CANARY.readings, BASELINE, {
      unloadable: true,
    });
    expect(instances).toHaveLength(0);
    expect(container.querySelector(".canary-panel-empty")?.textContent).toBe(
      "Nothing can be drawn while the canary cannot be loaded.",
    );
    expect(container.textContent).not.toMatch(/no canary look yet|knotica /i);
    expect(container.querySelector(".canary-panel-note")).toBeNull();
  });

  it.each([
    ["seal", unloadableSeal],
    ["manifest", unloadableManifest],
  ])("on the card, whose manifest-or-seal reason is %s", (_reason, fixture) => {
    const { container } = render(stage(fixture));
    fireEvent.click(screen.getByRole("button", { name: /Show details/ }));
    expect(trendCard(container).textContent).toContain(
      "Nothing can be drawn while the canary cannot be loaded.",
    );
    expect(trendCard(container).textContent).not.toContain(
      "No canary reading yet",
    );
    expect(trendCard(container).textContent).not.toContain("knotica improve");
  });
});

describe("one count of looks on the card", () => {
  it("states the looks taken in all and how many are the readings the metrics list", () => {
    const { container } = render(stage(frozenFired));
    const line = container.querySelector(".canary-facts-line")?.textContent;
    expect(line).toBe(
      canaryFactsLine(
        frozenFired as unknown as CanaryReport,
        CANARY.readings.length,
      ),
    );
    expect(line).toContain(
      "14 looks taken in all, 6 of them readings, the rest repeats",
    );
  });

  it("states the looks alone while the readings are not known", () => {
    const { container } = render(stage(frozenFired, null));
    const line = container.querySelector(".canary-facts-line")?.textContent;
    expect(line).toBe(canaryFactsLine(frozenFired as unknown as CanaryReport));
    expect(line).toMatch(/14 looks taken in all$/);
  });

  it("does not take another topic's readings for this one's", () => {
    const other = { ...WINDOW, topic: "another" };
    const { container } = render(stage(frozenFired, other));
    expect(container.querySelector(".canary-facts-line")?.textContent).toBe(
      canaryFactsLine(frozenFired as unknown as CanaryReport),
    );
  });
});
