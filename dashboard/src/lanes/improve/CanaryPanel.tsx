import type { JSX } from "preact";
import { useEffect, useMemo, useRef } from "preact/hooks";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

import { readChartPalette, useThemeVersion } from "./chartTheme";
import type { CanaryReading } from "../../types";

/**
 * The canary's second panel under the main chart, in the same card. The canary
 * is a second frozen exam whose questions are written from sources, so its
 * level is not comparable with the main set's: only movement against its own
 * baseline means anything. It therefore gets its own scale and its own dashed
 * baseline, and the label saying so is visible text, not a tooltip.
 *
 * It shares the main chart's generation axis (the same generations as `x`, so
 * both auto-range alike) and a synced cursor. It draws the server's readings
 * where the server paired them and nothing else: no band, no difference and no
 * margin, because those would be numbers the client computed.
 */

/** The pub/sub key both charts' cursors join. */
export const SYNC_KEY = "observe-trend";

const PANEL_HEIGHT = 120;
const MARKER_SIZE = 7;
const LINE_WIDTH = 1.5;
const SEGMENT_DASH = [2, 3];
const BASELINE_DASH = [6, 4];
const SCALAR_DECIMALS = 4;
/** Where a host that resolves no custom properties paints a marker's inside. */
const FALLBACK_SURFACE = "#ffffff";

const PANEL_LABEL =
  "Canary — its own scale; its questions are written from sources";

/** The cursor option both charts take so hovering one generation reads both. */
export function syncedCursor(): uPlot.Cursor {
  // `setSeries: false`: the two charts' series are different things, so a
  // series toggled or focused in one must not follow in the other.
  return { sync: { key: uPlot.sync(SYNC_KEY).key, setSeries: false } };
}

export type CanaryView =
  | { kind: "empty"; line: string }
  | {
      kind: "chart";
      /** How many readings are drawn. */
      drawn: number;
      /** `layers[0]` is the newest drawable reading at each generation, which
       * the dotted line joins; `layers[k]` the k-th newest, as points alone.
       * Each aligns with the generations and is null where there is none. */
      layers: Array<Array<number | null>>;
      newest: { scalar: number; generation: number };
    };

interface Drawable {
  scalar: number;
  generation: number;
}

function drawableOf(
  reading: CanaryReading,
  generations: readonly number[],
): Drawable | null {
  // A look that did not score has no scalar to draw; it is never read as zero.
  if (reading.outcome !== "scored") return null;
  const { scalar, paired_generation: generation } = reading;
  if (generation === null || !generations.includes(generation)) return null;
  return { scalar, generation };
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

function emptyLine(readings: readonly CanaryReading[], scored: number): string {
  if (readings.length === 0) {
    return "No canary look yet. Its points appear after a person's first canary look (knotica improve eval --canary).";
  }
  if (scored === 0) {
    return `No scored canary look to draw: ${plural(readings.length, "look")}, none scored.`;
  }
  return "No paired canary look to draw: each scored look was taken at a commit with no main reading.";
}

/** How a look that did not score ended, as a phrase that follows a count. */
const UNSCORED_WORDS: Record<
  Exclude<CanaryReading["outcome"], "scored">,
  string
> = {
  ceiling: "stopped at a per-run ceiling",
  failed: "failed",
  interrupted: "interrupted",
};

/** What the chart leaves out and why, in text: the looks that did not score,
 * named by how they ended, and the scored ones with no main generation here to
 * stand at. The facts line counts every look, so this is what accounts for the
 * ones with no point. Null when every look is drawn. */
export function undrawnNote(
  readings: readonly CanaryReading[],
  generations: readonly number[],
): string | null {
  const ended = (
    Object.keys(UNSCORED_WORDS) as Array<keyof typeof UNSCORED_WORDS>
  )
    .map((outcome) => ({
      count: readings.filter((reading) => reading.outcome === outcome).length,
      words: UNSCORED_WORDS[outcome],
    }))
    .filter(({ count }) => count > 0)
    .map(({ count, words }) => `${count} ${words}`);
  const unplaced = readings.filter(
    (reading) =>
      reading.outcome === "scored" && drawableOf(reading, generations) === null,
  ).length;
  const parts = [
    ...(ended.length ? [`${ended.join(", ")} (no score recorded)`] : []),
    ...(unplaced
      ? [`${plural(unplaced, "scored look")} with no main reading to pair with`]
      : []),
  ];
  return parts.length ? `Not drawn: ${parts.join("; ")}.` : null;
}

/** What to draw for these readings (oldest first) on these generations. */
export function planCanaryView(
  readings: readonly CanaryReading[],
  generations: readonly number[],
): CanaryView {
  const drawable = readings
    .map((reading) => drawableOf(reading, generations))
    .filter((entry): entry is Drawable => entry !== null);
  if (drawable.length === 0) {
    const scored = readings.filter(
      (reading) => reading.outcome === "scored",
    ).length;
    return { kind: "empty", line: emptyLine(readings, scored) };
  }
  const layers: Array<Array<number | null>> = [];
  for (const generation of generations) {
    const here = drawable.filter((entry) => entry.generation === generation);
    here.reverse().forEach((entry, rank) => {
      layers[rank] ??= generations.map(() => null);
      layers[rank][generations.indexOf(generation)] = entry.scalar;
    });
  }
  return {
    kind: "chart",
    drawn: drawable.length,
    layers,
    newest: drawable[drawable.length - 1],
  };
}

function chartLabel(view: Extract<CanaryView, { kind: "chart" }>): string {
  const { scalar, generation } = view.newest;
  return `Canary scalar by main generation: ${plural(view.drawn, "look")} drawn, newest ${scalar.toFixed(SCALAR_DECIMALS)} at generation ${generation}.`;
}

export function CanaryPanel({
  readings,
  baseline,
  generations,
  describedBy,
}: {
  readings: readonly CanaryReading[];
  baseline: number | null;
  generations: readonly number[];
  describedBy: string;
}): JSX.Element {
  const host = useRef<HTMLDivElement>(null);
  const view = useMemo(
    () => planCanaryView(readings, generations),
    [readings, generations],
  );
  const note = undrawnNote(readings, generations);
  // A dependency, not a value: a flip rebuilds the chart in re-resolved colours.
  const themeVersion = useThemeVersion();

  useEffect(() => {
    const element = host.current;
    if (!element || view.kind !== "chart") return;
    const chart = buildChart(element, view, generations, baseline);
    // Optional-called, as `useThemeVersion` does for `matchMedia`: jsdom
    // implements no `ResizeObserver` and the tests run in it.
    const resize =
      typeof ResizeObserver === "undefined"
        ? undefined
        : new ResizeObserver(() =>
            chart.setSize({ width: element.clientWidth, height: PANEL_HEIGHT }),
          );
    resize?.observe(element);
    return () => {
      resize?.disconnect();
      chart.destroy?.();
    };
  }, [view, generations, baseline, themeVersion]);

  return (
    <div class="canary-panel">
      <p class="canary-panel-label muted">{PANEL_LABEL}</p>
      {view.kind === "chart" ? (
        <div
          class="observe-details"
          ref={host}
          role="img"
          aria-label={chartLabel(view)}
          aria-describedby={describedBy}
        />
      ) : (
        <p class="muted canary-panel-empty">{view.line}</p>
      )}
      {note ? (
        <p class="muted canary-facts-line canary-panel-note">{note}</p>
      ) : null}
    </div>
  );
}

function buildChart(
  element: HTMLElement,
  view: Extract<CanaryView, { kind: "chart" }>,
  generations: readonly number[],
  baseline: number | null,
): uPlot {
  const palette = readChartPalette(element);
  const surface =
    getComputedStyle(element).getPropertyValue("--surface").trim() ||
    FALLBACK_SURFACE;
  // Hollow: a stroked circle filled with the card's surface, so the dotted
  // segment never shows through a marker.
  const points = (): uPlot.Series.Points => ({
    show: true,
    size: MARKER_SIZE,
    width: LINE_WIDTH,
    stroke: palette.canary,
    fill: surface,
  });
  const series: uPlot.Options["series"] = [
    {},
    {
      label: "Canary",
      stroke: palette.canary,
      width: LINE_WIDTH,
      dash: SEGMENT_DASH,
      // A generation with no reading breaks the line rather than being bridged.
      spanGaps: false,
      points: points(),
    },
  ];
  const data: uPlot.AlignedData = [[...generations], view.layers[0]];
  for (const layer of view.layers.slice(1)) {
    series.push({
      label: "Canary, earlier look",
      stroke: palette.canary,
      paths: () => null,
      points: points(),
    });
    data.push(layer);
  }
  if (baseline !== null) {
    series.push({
      label: "Canary baseline",
      stroke: palette.baseline,
      width: 1,
      dash: BASELINE_DASH,
      points: { show: false },
    });
    data.push(generations.map(() => baseline));
  }
  // A fresh object per axis: uPlot writes derived state back onto what it is handed.
  const axis = (): uPlot.Axis => ({
    stroke: palette.axis,
    grid: { stroke: palette.grid, width: 1 },
    ticks: { stroke: palette.grid, width: 1 },
  });
  return new uPlot(
    {
      width: element.clientWidth,
      height: PANEL_HEIGHT,
      legend: { show: true },
      series,
      axes: [axis(), axis()],
      cursor: syncedCursor(),
    },
    data,
    element,
  );
}
