import type { JSX } from "preact";
import { useEffect, useRef } from "preact/hooks";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

import {
  CHART_HEIGHT,
  baselineSeries,
  followWidth,
  generationAxis,
  generationScale,
  generationSeries,
  paddedRange,
  readChartPalette,
  scalarValue,
  useStable,
  useThemeVersion,
  valueAxis,
} from "./chartTheme";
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

const MARKER_SIZE = 7;
const LINE_WIDTH = 1.5;
const SEGMENT_DASH = [2, 3];
const SCALAR_DECIMALS = 4;
/** Where a host that resolves no custom properties paints a marker's inside. */
const FALLBACK_SURFACE = "#ffffff";

const PANEL_LABEL =
  "Canary — its own scale; its questions are written from sources";

/** The cursor option both charts take so hovering one generation reads both. */
export function syncedCursor(): uPlot.Cursor {
  // `setSeries: false`: the two charts' series are different things, so a
  // series toggled or focused in one must not follow in the other. The x scale
  // syncs by value (the generation) and the y by nothing: the two scales are
  // not comparable, so a hairline at a height would mean nothing across them,
  // and each chart draws only the vertical one.
  return {
    y: false,
    sync: {
      key: uPlot.sync(SYNC_KEY).key,
      setSeries: false,
      scales: ["x", null],
    },
  };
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

const TAKE_A_LOOK = "knotica improve eval --canary";

/** A reading is what a look leaves for the panel to draw; with none, the panel
 * says so in the page's own words rather than that no look was taken (the facts
 * line may say five were, all of them repeats of noise measurements). */
const NO_READING_LINE = `No canary reading yet. Its first point appears after a person takes a canary look (${TAKE_A_LOOK}).`;

/** What an unloadable canary says instead: nothing is drawn from a canary that
 * cannot be loaded, and the way out is the alarm line's own sentence above. */
const UNLOADABLE_LINE =
  "Nothing can be drawn while the canary cannot be loaded.";

const UNLOADABLE_VIEW: CanaryView = { kind: "empty", line: UNLOADABLE_LINE };

/** How a look that did not score ended, as a phrase that follows a count. */
const UNSCORED_WORDS: Record<
  Exclude<CanaryReading["outcome"], "scored">,
  string
> = {
  ceiling: "stopped at a per-run ceiling",
  failed: "failed",
  interrupted: "interrupted",
};

/** What the chart leaves out and why, in text: the readings that did not
 * score, named by how they ended, and the scored ones with no main generation
 * here to stand at. It accounts for readings and nothing else: the facts line's
 * looks that are repeats of noise measurements were never readings to draw.
 * Null when every reading is drawn. */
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
      ? [
          `${plural(unplaced, "scored reading")} with no main generation to pair with`,
        ]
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
    // One line, not two: every reading there is was left out, and the note says
    // why, so it is the line.
    const note = undrawnNote(readings, generations);
    return {
      kind: "empty",
      line: note ? `Nothing to draw. ${note}` : NO_READING_LINE,
    };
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

/** The command is one unit: a line that wraps does so before it or after it,
 * never inside it. */
function withCommandSet(line: string): JSX.Element {
  const at = line.indexOf(TAKE_A_LOOK);
  if (at < 0) return <>{line}</>;
  return (
    <>
      {line.slice(0, at)}
      <code class="canary-command">{TAKE_A_LOOK}</code>
      {line.slice(at + TAKE_A_LOOK.length)}
    </>
  );
}

function chartLabel(view: Extract<CanaryView, { kind: "chart" }>): string {
  const { scalar, generation } = view.newest;
  return `Canary scalar by main generation: ${plural(view.drawn, "reading")} drawn, newest ${scalar.toFixed(SCALAR_DECIMALS)} at generation ${generation}.`;
}

export function CanaryPanel({
  readings,
  baseline,
  generations,
  unloadable,
  describedBy,
}: {
  readings: readonly CanaryReading[];
  baseline: number | null;
  generations: readonly number[];
  /** The canary cannot be loaded: nothing is drawn, whatever was read. */
  unloadable: boolean;
  describedBy: string;
}): JSX.Element {
  const host = useRef<HTMLDivElement>(null);
  // Stable while what is drawn is unchanged: every poll hands over a new array
  // of readings, and a chart rebuilt for the same data loses the values under
  // a resting pointer.
  const planned = useStable(planCanaryView(readings, generations));
  const view: CanaryView = unloadable ? UNLOADABLE_VIEW : planned;
  const note =
    view.kind === "chart" ? undrawnNote(readings, generations) : null;
  // A dependency, not a value: a flip rebuilds the chart in re-resolved colours.
  const themeVersion = useThemeVersion();

  useEffect(() => {
    const element = host.current;
    if (!element || view.kind !== "chart") return;
    const chart = buildChart(element, view, generations, baseline);
    const stopFollowing = followWidth(element, chart, CHART_HEIGHT);
    return () => {
      stopFollowing();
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
        <p class="muted canary-panel-empty">{withCommandSet(view.line)}</p>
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
    generationSeries(),
    {
      label: "Canary",
      value: scalarValue,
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
      value: scalarValue,
      stroke: palette.canary,
      paths: () => null,
      points: points(),
    });
    data.push(layer);
  }
  if (baseline !== null) {
    series.push(baselineSeries(palette, "Canary baseline", generations));
    data.push(generations.map(() => baseline));
  }
  return new uPlot(
    {
      width: element.clientWidth,
      height: CHART_HEIGHT,
      legend: { show: true },
      series,
      scales: {
        x: generationScale(),
        // Its own scale, drawn around its own values (and its baseline).
        y: { range: (_u, min, max) => paddedRange(min, max) },
      },
      axes: [generationAxis(palette, generations), valueAxis(palette)],
      cursor: syncedCursor(),
    },
    data,
    element,
  );
}
