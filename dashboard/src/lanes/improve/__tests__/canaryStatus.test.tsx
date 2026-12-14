import { cleanup, render, screen } from "@testing-library/preact";
import type uPlot from "uplot";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Icon } from "../../../icons";
import type {
  CanaryMetrics,
  CanaryReport,
  MetricsWindow,
} from "../../../types";
import metricsWindow from "../../../__tests__/fixtures/canary/metrics-window.json";
import frozenFired from "../../../__tests__/fixtures/canary/frozen-fired.json";
import frozenQuiet from "../../../__tests__/fixtures/canary/frozen-quiet.json";
import frozenUnarmed from "../../../__tests__/fixtures/canary/frozen-unarmed.json";
import none from "../../../__tests__/fixtures/canary/none.json";
import unloadableManifest from "../../../__tests__/fixtures/canary/unloadable-manifest.json";
import unloadableSeal from "../../../__tests__/fixtures/canary/unloadable-seal.json";
import {
  CANARY_STATUS_ID,
  CanaryStatus,
  canaryFactsLine,
  canaryReportOf,
} from "../canaryStatus";
import {
  CHART_HEIGHT,
  generationAxis,
  generationScale,
  generationSeries,
  generationTicks,
  paddedRange,
  readChartPalette,
  valueAxis,
} from "../chartTheme";
import { ObserveStage } from "../ObserveStage";

/** The library, replaced by a double that records every chart it is asked for. */
const fake = vi.hoisted(() => {
  const instances: Array<{ data: unknown; destroyed: boolean }> = [];
  class FakeUPlot {
    static sync = vi.fn((key: string) => ({ key }));
    record: (typeof instances)[number];
    constructor(_opts: unknown, data: unknown) {
      this.record = { data, destroyed: false };
      instances.push(this.record);
    }
    setSize(): void {}
    destroy(): void {
      this.record.destroyed = true;
    }
  }
  return { instances, FakeUPlot };
});
vi.mock("uplot", () => ({ default: fake.FakeUPlot }));

/**
 * The card's two status lines. The server's `message` and `fix` are shown as
 * sent; the state is a word, never colour alone; the client formats numbers
 * the server sent and derives no state from them.
 */

beforeEach(() => {
  fake.instances.length = 0;
});

afterEach(cleanup);

const report = (fixture: unknown): CanaryReport => fixture as CanaryReport;

describe("a topic with no canary", () => {
  it("renders nothing at all", () => {
    const { container } = render(<CanaryStatus canary={report(none)} />);
    expect(container.innerHTML).toBe("");
  });

  it("reads an older server's missing key as no canary", () => {
    expect(canaryReportOf(null, "t")).toEqual({ state: "none" });
    expect(canaryReportOf({ topics: [{ topic: "t" }] }, "t")).toEqual({
      state: "none",
    });
    expect(canaryReportOf({ topics: [] }, "t")).toEqual({ state: "none" });
  });

  it("finds the topic's own row among several", () => {
    const status = {
      topics: [
        { topic: "other", canary: report(frozenQuiet) },
        { topic: "t", canary: report(frozenFired) },
      ],
    };
    expect(canaryReportOf(status, "t")).toMatchObject({ state: "frozen" });
    expect(canaryReportOf(status, "t")).toEqual(frozenFired);
  });
});

/** What the alarm line's own glyph draws, as markup. */
function glyphOf(fixture: unknown): string | null {
  const { container, unmount } = render(
    <CanaryStatus canary={report(fixture)} />,
  );
  const glyph = container.querySelector(".canary-alarm-line svg")?.innerHTML;
  unmount();
  return glyph ?? null;
}

function drawn(name: Parameters<typeof Icon>[0]["name"]): string {
  const { container, unmount } = render(<Icon name={name} />);
  const markup = container.querySelector("svg")?.innerHTML ?? "";
  unmount();
  return markup;
}

function alarmLineText(fixture: unknown): string {
  const { container, unmount } = render(
    <CanaryStatus canary={report(fixture)} />,
  );
  const text = container.querySelector(".canary-alarm-line")?.textContent ?? "";
  unmount();
  return text;
}

describe("the alarm line, by state, in words", () => {
  it("fired: the word, the server's message verbatim, and a glyph beside them", () => {
    const { container } = render(<CanaryStatus canary={report(frozenFired)} />);
    const line = screen.getByText("Canary alarm fired");
    expect(line.closest("p")?.textContent).toContain(frozenFired.alarm.message);
    expect(container.querySelector("svg[aria-hidden='true']")).not.toBeNull();
    expect(container.querySelector("[data-state='fired']")).not.toBeNull();
  });

  it("says the state once: the server's sentence already starts with it for quiet and unarmed", () => {
    for (const [fixture, word] of [
      [frozenQuiet, "quiet"],
      [frozenUnarmed, "unarmed"],
    ] as const) {
      const text = alarmLineText(fixture);
      expect(text).toContain(
        (fixture as { alarm: { message: string } }).alarm.message,
      );
      expect(text.match(new RegExp(word, "gi"))).toHaveLength(1);
    }
  });

  it("quiet and unarmed lead with the subject alone, in bold, and never a good-news tone", () => {
    const { container } = render(<CanaryStatus canary={report(frozenQuiet)} />);
    expect(screen.getByText("Canary alarm").tagName).toBe("STRONG");
    expect(container.querySelector("[data-tone='good']")).toBeNull();
  });

  it("unloadable is called one thing: the server's sentence says unarmed and cannot be loaded, the card adds no second name", () => {
    for (const fixture of [unloadableSeal, unloadableManifest]) {
      const text = alarmLineText(fixture);
      expect(text).toContain(fixture.alarm.message);
      expect(text).not.toMatch(/unloadable/i);
    }
  });

  it("keeps the dash and the sentence in one flowing paragraph, in order", () => {
    const { container } = render(<CanaryStatus canary={report(frozenFired)} />);
    const line = container.querySelector(".canary-alarm-line");
    expect([...(line?.children ?? [])].map((node) => node.tagName)).toEqual([
      "svg",
      "STRONG",
      "SPAN",
    ]);
    expect(line?.textContent).toBe(
      `Canary alarm fired ${frozenFired.alarm.message}`,
    );
  });

  it("the tone is a class, and a state tone only for fired and unloadable", () => {
    const toneOf = (fixture: unknown): string | null => {
      const { container, unmount } = render(
        <CanaryStatus canary={report(fixture)} />,
      );
      const tone = container
        .querySelector("[data-tone]")
        ?.getAttribute("data-tone");
      unmount();
      return tone ?? null;
    };
    expect(toneOf(frozenFired)).toBe("warn");
    expect(toneOf(unloadableSeal)).toBe("warn");
    expect(toneOf(frozenQuiet)).toBe("neutral");
    expect(toneOf(frozenUnarmed)).toBe("neutral");
  });
});

describe("the glyph beside each word", () => {
  it("gives a fired alarm the alert glyph, which reads as urgent and not as waiting", () => {
    expect(glyphOf(frozenFired)).toBe(drawn("state:blocked"));
    expect(glyphOf(frozenFired)).not.toBe(drawn("state:pending"));
  });

  it("gives an unloadable canary a glyph of its own, unlike fired and unlike unarmed", () => {
    const unloadable = glyphOf(unloadableSeal);
    expect(unloadable).toBe(drawn("state:pending"));
    expect(unloadable).not.toBe(drawn("close"));
    expect(unloadable).not.toBe(glyphOf(frozenFired));
    expect(unloadable).not.toBe(glyphOf(frozenUnarmed));
    expect(glyphOf(unloadableManifest)).toBe(unloadable);
  });

  it("gives quiet none, and unarmed its own", () => {
    expect(glyphOf(frozenQuiet)).toBeNull();
    expect(glyphOf(frozenUnarmed)).toBe(drawn("state:unknown"));
  });
});

describe("the canary's facts line", () => {
  it("states the scalar, its band's spread, the baseline and the looks taken", () => {
    expect(canaryFactsLine(report(frozenQuiet))).toBe(
      "Canary 0.8960 ± 0.0061 · baseline 0.8920 · 14 looks taken in all",
    );
  });

  it("keeps the fix off this line: it has a line of its own", () => {
    expect(canaryFactsLine(report(frozenFired))).toBe(
      "Canary 0.8810 ± 0.0061 · baseline 0.8920 · 14 looks taken in all",
    );
  });

  it("says no band is in use when there is none", () => {
    const withScalar = { ...frozenUnarmed, scalar: 0.88, looks: 2 };
    expect(canaryFactsLine(report(withScalar))).toBe(
      "Canary 0.8800 (no canary band in use) · 2 looks taken in all",
    );
  });

  it("says the adopted band is stale when it is", () => {
    const stale = {
      ...frozenQuiet,
      band: { ...frozenQuiet.band, state: "stale", reason: "canary-set" },
    };
    expect(canaryFactsLine(report(stale))).toBe(
      "Canary 0.8960 (no canary band in use: the adopted band is stale) · baseline 0.8920 · 14 looks taken in all",
    );
  });

  it("counts a single look in the singular", () => {
    const one = { ...frozenQuiet, looks: 1 };
    expect(canaryFactsLine(report(one))).toBe(
      "Canary 0.8960 ± 0.0061 · baseline 0.8920 · 1 look taken in all",
    );
  });
});

describe("one noun, one count: looks taken, of which readings", () => {
  const TAKEN = "14 looks taken in all";

  it("says how many of the looks are readings, and that the rest are repeats of noise measurements", () => {
    expect(canaryFactsLine(report(frozenQuiet), 9)).toBe(
      `Canary 0.8960 ± 0.0061 · baseline 0.8920 · ${TAKEN}, 9 of them readings, the rest repeats of noise measurements`,
    );
    expect(canaryFactsLine(report(frozenQuiet), 1)).toContain(
      ", 1 of them a reading, the rest",
    );
  });

  it("says all of them are readings when the server's two counts agree", () => {
    expect(canaryFactsLine(report(frozenQuiet), 14)).toBe(
      `Canary 0.8960 ± 0.0061 · baseline 0.8920 · ${TAKEN}, all of them readings`,
    );
  });

  it("says no reading yet, and the repeats that made the band, with a band and no reading", () => {
    const waiting = { ...frozenQuiet, scalar: null, looks: 5 };
    waiting.band = { ...frozenQuiet.band, repeats: 5 };
    expect(canaryFactsLine(report(waiting), 0)).toBe(
      "Canary: no reading yet · baseline 0.8920 · 5 looks taken in all, all of them repeats of noise measurements that set the band",
    );
  });

  it("names the repeats that set the band only as a part when they are a part", () => {
    const waiting = { ...frozenQuiet, scalar: null, looks: 8 };
    waiting.band = { ...frozenQuiet.band, repeats: 5 };
    expect(canaryFactsLine(report(waiting), 0)).toContain(
      "8 looks taken in all, all of them repeats of noise measurements, 5 of which set the band",
    );
  });

  it("counts one look in the singular, whatever it is", () => {
    const one = { ...frozenQuiet, looks: 1 };
    const tail = (readings: number): string =>
      canaryFactsLine(report(one), readings).split(" · ").pop() ?? "";
    expect(tail(1)).toBe("1 look taken in all, the one a reading");
    const waiting = { ...one, scalar: null };
    waiting.band = { ...frozenQuiet.band, repeats: 1 };
    expect(canaryFactsLine(report(waiting), 0)).toContain(
      "1 look taken in all, the one a repeat of a noise measurement that set the band",
    );
  });

  it("never puts two colons in one line", () => {
    const lines = [
      canaryFactsLine(report(frozenQuiet), 9),
      canaryFactsLine(report(unloadableSeal), 6),
      canaryFactsLine(report(frozenUnarmed), 0),
    ];
    for (const line of lines) {
      expect(line.split(":").length - 1).toBeLessThanOrEqual(1);
    }
  });

  it("says no reading yet and nothing about looks when none was taken", () => {
    expect(canaryFactsLine(report(frozenUnarmed), 0)).toBe(
      "Canary: no reading yet",
    );
    expect(canaryFactsLine(report(frozenUnarmed))).toBe(
      "Canary: no reading yet",
    );
  });

  it("with no band, says no reading yet over repeats taken without a band", () => {
    const measured = { ...frozenUnarmed, looks: 3 };
    expect(canaryFactsLine(report(measured), 0)).toBe(
      "Canary: no reading yet · 3 looks taken in all, all of them repeats of noise measurements",
    );
  });

  it("says no scored reading yet when readings exist and none scored", () => {
    const unscored = { ...frozenUnarmed, looks: 2 };
    expect(canaryFactsLine(report(unscored), 2)).toBe(
      "Canary: no scored reading yet · 2 looks taken in all, all of them readings",
    );
    expect(canaryFactsLine(report(unscored))).toBe(
      "Canary: no scored reading yet · 2 looks taken in all",
    );
  });

  it("shows only figures the server sent: the counts, the band's repeats, the baseline", () => {
    const text = canaryFactsLine(report(frozenFired), 9);
    for (const figure of text.match(/\d+(?:\.\d+)?/g) ?? []) {
      const trimmed = figure.replace(/0+$/, "").replace(/\.$/, "");
      expect(`${JSON.stringify(frozenFired)}9`).toContain(trimmed);
    }
  });
});

describe("the facts line of an unloadable canary has its subject", () => {
  it("says the looks are not counted when the manifest cannot be read", () => {
    expect(canaryFactsLine(report(unloadableManifest))).toBe(
      "Canary: looks are not counted while its manifest cannot be read.",
    );
  });

  it("states the looks taken of an unloadable canary that has them, as every other state does", () => {
    expect(canaryFactsLine(report(unloadableSeal))).toBe(
      "Canary: 14 looks taken in all",
    );
    expect(canaryFactsLine(report(unloadableSeal), 6)).toBe(
      "Canary: 14 looks taken in all, 6 of them readings, the rest repeats of noise measurements",
    );
  });

  it("shows no scalar and no baseline for a canary that cannot be loaded", () => {
    expect(canaryFactsLine(report(unloadableSeal))).not.toContain("0.8");
  });
});

describe("what to do next", () => {
  it("is the server's fix, as sent, on its own labelled line, only when fired", () => {
    const { container } = render(<CanaryStatus canary={report(frozenFired)} />);
    const line = container.querySelector(".canary-fix-line");
    expect(line?.textContent).toBe(`What to do next ${frozenFired.alarm.fix}`);
    expect(line?.querySelector("strong")?.textContent).toBe("What to do next");
    cleanup();
    for (const fixture of [frozenQuiet, frozenUnarmed, unloadableSeal]) {
      const { container: other, unmount } = render(
        <CanaryStatus canary={report(fixture)} />,
      );
      expect(other.querySelector(".canary-fix-line")).toBeNull();
      unmount();
    }
  });
});

describe("the element the chart hosts point at", () => {
  it("carries the id both canvases are described by, whatever the state", () => {
    for (const fixture of [
      frozenFired,
      frozenQuiet,
      frozenUnarmed,
      unloadableSeal,
      unloadableManifest,
    ]) {
      const { container, unmount } = render(
        <CanaryStatus canary={report(fixture)} />,
      );
      expect(container.querySelector(`#${CANARY_STATUS_ID}`)).not.toBeNull();
      unmount();
    }
  });

  it("holds the alarm and the facts in that one element, and the fix when fired", () => {
    const quiet = render(<CanaryStatus canary={report(frozenQuiet)} />);
    expect(
      quiet.container
        .querySelector(`#${CANARY_STATUS_ID}`)
        ?.querySelectorAll("p"),
    ).toHaveLength(2);
    cleanup();
    const fired = render(<CanaryStatus canary={report(frozenFired)} />);
    expect(
      fired.container
        .querySelector(`#${CANARY_STATUS_ID}`)
        ?.querySelectorAll("p"),
    ).toHaveLength(3);
  });
});

describe("the readings count reaches the rendered line", () => {
  it("renders the facts line with the count it is given", () => {
    const { container } = render(
      <CanaryStatus canary={report(frozenQuiet)} readingCount={9} />,
    );
    expect(container.querySelector(".canary-facts-line")?.textContent).toBe(
      canaryFactsLine(report(frozenQuiet), 9),
    );
  });
});

describe("the client derives nothing", () => {
  it("shows no number the server did not send", () => {
    const { container } = render(<CanaryStatus canary={report(frozenFired)} />);
    const numbers = (container.textContent ?? "").match(/\d+(?:\.\d+)?/g);
    const sent = JSON.stringify(frozenFired);
    for (const figure of numbers ?? []) {
      const trimmed = figure.replace(/0+$/, "").replace(/\.$/, "");
      expect(sent).toContain(trimmed);
    }
  });
});

describe("the options both charts share", () => {
  it("ticks every generation when there are few, and whole multiples when there are many", () => {
    expect(generationTicks([1, 2, 3, 4, 5])).toEqual([1, 2, 3, 4, 5]);
    expect(generationTicks([4])).toEqual([4]);
    expect(generationTicks([3, 7, 9])).toEqual([3, 7, 9]);
    const many = Array.from({ length: 40 }, (_, index) => index + 1);
    const ticks = generationTicks(many);
    expect(ticks.length).toBeLessThanOrEqual(12);
    expect(ticks.every(Number.isInteger)).toBe(true);
    expect(ticks.every((tick) => tick >= 1 && tick <= 40)).toBe(true);
    const gaps = ticks.slice(1).map((tick, index) => tick - ticks[index]);
    expect(new Set(gaps).size).toBe(1);
  });

  it("pads a scalar range around its values, at least a minimum span wide", () => {
    const [low, high] = paddedRange(0.51, 0.79);
    expect(low).toBeLessThan(0.51);
    expect(high).toBeGreaterThan(0.79);
    const [flatLow, flatHigh] = paddedRange(0.79, 0.79);
    expect(flatLow).toBeLessThan(0.79);
    expect(flatHigh).toBeGreaterThan(0.79);
    expect(flatHigh - flatLow).toBeGreaterThanOrEqual(0.02);
  });
});

// A variable specifier: `@types/node` is not a dependency, as in `themeContrast.test.ts`.
const FS_MODULE_NAME = "fs";
const PATH_MODULE_NAME = "path";
const URL_MODULE_NAME = "url";

interface FsModule {
  readFileSync(path: string, encoding: string): string;
}
interface PathModule {
  dirname(path: string): string;
  join(...parts: string[]): string;
}
interface UrlModule {
  fileURLToPath(url: string): string;
}

/** The declarations of the first rule whose selector is exactly `selector`. */
async function cssRule(selector: string): Promise<string> {
  const fsModule = (await import(FS_MODULE_NAME)) as unknown as FsModule;
  const pathModule = (await import(PATH_MODULE_NAME)) as unknown as PathModule;
  const urlModule = (await import(URL_MODULE_NAME)) as unknown as UrlModule;
  const here = pathModule.dirname(urlModule.fileURLToPath(import.meta.url));
  const css = fsModule.readFileSync(
    pathModule.join(here, "..", "..", "..", "app.css"),
    "utf-8",
  );
  const at = css.search(
    new RegExp(`(^|\\n)${selector.replace(/\./g, "\\.")}\\s*\\{`),
  );
  if (at < 0) throw new Error(`no rule for ${selector}`);
  const open = css.indexOf("{", at);
  return css.slice(open + 1, css.indexOf("}", open));
}

describe("the stylesheet lets the card and its charts follow the window", () => {
  it("lets a chart host shrink: a grid item holds its child's width unless told not to", async () => {
    expect(await cssRule(".observe-details")).toMatch(/min-width:\s*0/);
    expect(await cssRule(".canary-panel")).toMatch(/min-width:\s*0/);
  });

  it("flows the alarm's sentence after its dash: inline pieces, not flex items that wrap after the dash", async () => {
    const rule = await cssRule(".canary-alarm-line");
    expect(rule).not.toMatch(/display:\s*(inline-)?flex/);
    expect(rule).not.toMatch(/flex-wrap/);
  });
});

describe("the stylesheet leaves out what the charts must not say twice", () => {
  it("leaves out the legend's row for the generation: the axis names it", async () => {
    const rule = await cssRule(".observe-details .u-legend .chart-generation");
    expect(rule).toMatch(/display:\s*none/);
  });

  it("leaves out a baseline's hover dot, which would sit over the readings' rings", async () => {
    const rule = await cssRule(".observe-details .u-cursor-pt.chart-baseline");
    expect(rule).toMatch(/display:\s*none/);
  });

  it("never breaks the command across two lines", async () => {
    expect(await cssRule(".canary-command")).toMatch(/white-space:\s*nowrap/);
  });

  it("keeps a narration's line break on Home, where a row says what happened and what to do", async () => {
    expect(await cssRule(".attention-table td.muted")).toMatch(
      /white-space:\s*pre-line/,
    );
  });
});

const WINDOW = metricsWindow as unknown as MetricsWindow;

function observeStage(
  canary: unknown,
  metrics: MetricsWindow,
): preact.JSX.Element {
  const status = {
    loop: {
      stage: null,
      runner: {
        alive: false,
        pid: null,
        beat_at: null,
        interval_seconds: null,
      },
      baseline_scalar: 0.964,
      progress: null,
    },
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

const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

describe("a poll that brings the same data builds no new chart", () => {
  const alive = (): number =>
    fake.instances.filter((chart) => !chart.destroyed).length;

  it("keeps both charts, untouched, when what is drawn has not changed", () => {
    const { rerender } = render(observeStage(frozenFired, WINDOW));
    expect(fake.instances).toHaveLength(2);
    for (let poll = 0; poll < 3; poll += 1) {
      rerender(observeStage(copy(frozenFired), copy(WINDOW)));
    }
    expect(fake.instances).toHaveLength(2);
    expect(alive()).toBe(2);
  });

  it("redraws the main chart alone when only a main scalar changed", () => {
    const { rerender } = render(observeStage(frozenFired, WINDOW));
    const next = copy(WINDOW);
    next.records[next.records.length - 1].scalar += 0.01;
    rerender(observeStage(frozenFired, next));
    expect(fake.instances).toHaveLength(3);
    expect(alive()).toBe(2);
  });

  it("redraws the canary's chart alone when only a reading changed", () => {
    const { rerender } = render(observeStage(frozenFired, WINDOW));
    const next = copy(WINDOW);
    const canary = next.canary as Exclude<CanaryMetrics, { state: "none" }>;
    const scored = canary.readings.find(
      (reading) => reading.outcome === "scored",
    );
    if (scored?.outcome !== "scored") throw new Error("no scored reading");
    scored.scalar -= 0.01;
    rerender(observeStage(frozenFired, next));
    expect(fake.instances).toHaveLength(3);
    expect(alive()).toBe(2);
  });
});

describe("the options hand the real library a plot as tall as before the label", () => {
  // The library reads a canvas and the display's density at once; a stand-in
  // for each is enough for its layout, which is what is being held.
  const NOOP = (): Record<string, never> => ({});

  async function plotHeight(axis: uPlot.Axis): Promise<number> {
    window.matchMedia ??= (() => ({
      addEventListener() {},
      removeEventListener() {},
      matches: false,
    })) as unknown as typeof window.matchMedia;
    vi.stubGlobal(
      "Path2D",
      class {
        moveTo() {}
        lineTo() {}
        rect() {}
        closePath() {}
        arc() {}
      },
    );
    const real = await vi.importActual<{ default: typeof uPlot }>("uplot");
    const host = document.createElement("div");
    const palette = readChartPalette(host);
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
      new Proxy(
        { measureText: () => ({ width: 30 }) },
        { get: (target, key) => (key in target ? target[key as never] : NOOP) },
      ) as unknown as CanvasRenderingContext2D,
    );
    const chart = new real.default(
      {
        width: 862,
        height: CHART_HEIGHT,
        series: [generationSeries(), { label: "Scalar", stroke: "#000" }],
        scales: { x: generationScale() },
        axes: [axis, valueAxis(palette)],
      },
      [
        [1, 2, 3],
        [0.9, 0.91, 0.92],
      ],
      host,
    );
    return chart.bbox.height;
  }

  it("has the same plot area with the label as the axis the chart had without one", async () => {
    const palette = readChartPalette(document.createElement("div"));
    const before: uPlot.Axis = {
      stroke: palette.axis,
      grid: { stroke: palette.grid, width: 1 },
      ticks: { stroke: palette.grid, width: 1 },
    };
    const withLabel = await plotHeight(generationAxis(palette, [1, 2, 3]));
    expect(withLabel).toBe(await plotHeight(before));
    expect(withLabel).toBeGreaterThan(0);
  });

  it("is a real difference: a label left at the library's defaults takes 30 px of the plot", async () => {
    const palette = readChartPalette(document.createElement("div"));
    const {
      size: _size,
      labelSize: _labelSize,
      ...unsized
    } = generationAxis(palette, [1, 2, 3]);
    const plot = await plotHeight(generationAxis(palette, [1, 2, 3]));
    expect(plot - (await plotHeight(unsized))).toBe(30);
  });
});
