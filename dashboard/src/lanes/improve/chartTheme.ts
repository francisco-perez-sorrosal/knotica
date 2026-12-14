/**
 * Theme resolution for the one canvas surface in the dashboard, and the
 * options its two charts share.
 *
 * uPlot paints strokes onto a canvas, where a CSS `var()` never arrives — it
 * needs concrete color strings. Every other surface reads its colors straight
 * from `theme.css`, so the chart is the single place where the design language
 * has to be *carried across* rather than inherited. That gap is what let the
 * chart keep a hand-picked Solarized palette through a whole redesign
 * (`td-058`): the `--chart-*` tokens are now aliases of the semantic tones, and
 * this module is the seam that resolves them.
 *
 * Two halves, kept separate so each is testable on its own:
 * `readChartPalette` is a pure read of the live computed style, and
 * `useThemeVersion` is the subscription that tells a chart when to read again.
 *
 * The main chart and the canary's are one pair on one generation axis, so the
 * options that make that axis, the hover values and the width behaviour read
 * alike live here once: a chart that drew its own would drift from the other.
 */

import { useEffect, useRef, useState } from "preact/hooks";
import type uPlot from "uplot";

/** The concrete colors one uPlot instance needs, resolved for the live theme. */
export interface ChartPalette {
  readonly series: string;
  readonly baseline: string;
  readonly axis: string;
  readonly grid: string;
  readonly canary: string;
}

/**
 * Fallbacks for a host that resolves no custom properties at all (jsdom's
 * `getComputedStyle` among them). They are the *light* theme's values, so a
 * palette-less host degrades to a legible chart rather than to uPlot's own
 * black-on-transparent defaults.
 */
const FALLBACK: ChartPalette = {
  series: "#1a6ba6",
  baseline: "#8a6400",
  axis: "#56564f",
  grid: "#c9c8c2",
  canary: "#d33682",
};

/** Resolve the `--chart-*` tokens against `host`'s live computed style. */
export function readChartPalette(host: Element): ChartPalette {
  const computed = getComputedStyle(host);
  const pick = (token: string, fallback: string): string =>
    computed.getPropertyValue(token).trim() || fallback;
  return {
    series: pick("--chart-series", FALLBACK.series),
    baseline: pick("--chart-baseline", FALLBACK.baseline),
    axis: pick("--chart-axis", FALLBACK.axis),
    grid: pick("--chart-grid", FALLBACK.grid),
    canary: pick("--chart-canary", FALLBACK.canary),
  };
}

/**
 * A counter that increments whenever the resolved theme could have changed.
 *
 * Include it in a chart effect's dependency list and the chart is rebuilt with
 * re-resolved colors on a theme flip. Both flip channels are watched, because
 * the app has both: `App.tsx` writes `documentElement.dataset.theme` when an
 * MCP host announces its theme, and the HTTP mount with no host follows
 * `prefers-color-scheme` instead. Watching only the first leaves a
 * system-theme flip painting the old palette until the next data refresh.
 */
export function useThemeVersion(): number {
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const bump = (): void => setVersion((current) => current + 1);

    const root = document.documentElement;
    const observer =
      typeof MutationObserver === "undefined"
        ? undefined
        : new MutationObserver(bump);
    observer?.observe(root, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });

    // Optional-called: jsdom does not implement `matchMedia`, and the chart
    // must still mount there — the tests run in it.
    const query = window.matchMedia?.("(prefers-color-scheme: dark)");
    query?.addEventListener("change", bump);

    return () => {
      observer?.disconnect();
      query?.removeEventListener("change", bump);
    };
  }, []);

  return version;
}

/** Both charts' y axes are this wide, so their plot areas start at one x. */
export const Y_AXIS_SIZE = 56;

/**
 * Both charts are this tall. The plot area is what is left of it after the x
 * axis' room and the library's own padding (17 px, measured in a browser on a
 * 180 px chart with no label): 113 px, which is what the main chart's plot was
 * before the canary was drawn. The canary's chart is as tall, so its own scale
 * has the same room.
 */
export const CHART_HEIGHT = 180;

/**
 * The x axis' room is what the library gives an axis with no label. The
 * generation label shares it with the tick numbers instead of adding its own
 * rows below them: the numbers take their tick, gap and one line of text, the
 * label one bold line, and the plot keeps the height it had before the label.
 */
const X_AXIS_TICKS_SIZE = 32;
const X_AXIS_LABEL_SIZE = 18;
export const X_AXIS_ROOM = X_AXIS_TICKS_SIZE + X_AXIS_LABEL_SIZE;

const AXIS_LABEL = "generation";
const MAX_GENERATION_TICKS = 12;
/** The text hover values carry: as many decimals as the status lines state. */
const SCALAR_DECIMALS = 4;
/** The narrowest span a scalar axis is drawn over, so one value has a scale. */
const MIN_SCALAR_SPAN = 0.02;
/** The share of the span left free on each side of the data. */
const SCALAR_RANGE_PAD = 0.15;
const MISSING_VALUE = "--";
const BASELINE_DASH = [6, 4];
/** A baseline through one generation is this long, either side of the point. */
const BASELINE_RULE_HALF_WIDTH = 14;
/** What a label's decimals may differ from the value by before it is not it. */
const LABEL_TOLERANCE = 1e-9;

/** On a baseline's series, so the stylesheet leaves its hover dot out: it
 * would sit over the readings' rings. Its legend row stays. */
export const BASELINE_CLASS = "chart-baseline";

function* tickSteps(): Generator<number> {
  for (let magnitude = 1; ; magnitude *= 10) {
    for (const multiple of [1, 2, 5]) yield multiple * magnitude;
  }
}

/** Whole generations to tick: each one while they are few, else whole multiples
 * of the first step that keeps the labels readable. Never a half. */
export function generationTicks(generations: readonly number[]): number[] {
  if (generations.length <= MAX_GENERATION_TICKS) return [...generations];
  const low = Math.min(...generations);
  const high = Math.max(...generations);
  for (const step of tickSteps()) {
    const ticks: number[] = [];
    for (let tick = Math.ceil(low / step) * step; tick <= high; tick += step) {
      ticks.push(tick);
    }
    if (ticks.length <= MAX_GENERATION_TICKS) return ticks;
  }
  return [];
}

/** The x scale: generations are not seconds, so the library's time scale is
 * off. A fresh object per chart, as for the axes. */
export function generationScale(): uPlot.Scale {
  return { time: false };
}

/** The legend's first entry: the generation under the pointer, not a time.
 * It stays though the axis names the generation too: past twelve generations
 * the axis thins its ticks, and this row is then the only place that says
 * which generation the hovered values belong to. */
export function generationSeries(): uPlot.Series {
  return {
    label: AXIS_LABEL,
    value: (_u, value) => (value == null ? MISSING_VALUE : String(value)),
  };
}

/** A value series' hover text, to the decimals the status lines use. */
export function scalarValue(_u: uPlot, value: number | null): string {
  return value == null ? MISSING_VALUE : value.toFixed(SCALAR_DECIMALS);
}

/** A fresh object per axis: uPlot writes derived state back onto what it is
 * handed, so one shared object would let the x axis clobber the y. */
function axisBase(palette: ChartPalette): uPlot.Axis {
  return {
    stroke: palette.axis,
    grid: { stroke: palette.grid, width: 1 },
    ticks: { stroke: palette.grid, width: 1 },
  };
}

export function generationAxis(
  palette: ChartPalette,
  generations: readonly number[],
): uPlot.Axis {
  const ticks = generationTicks(generations);
  return {
    ...axisBase(palette),
    label: AXIS_LABEL,
    size: X_AXIS_TICKS_SIZE,
    labelSize: X_AXIS_LABEL_SIZE,
    splits: () => ticks,
    values: (_u, splits) => splits.map(String),
  };
}

export function valueAxis(palette: ChartPalette): uPlot.Axis {
  return {
    ...axisBase(palette),
    size: Y_AXIS_SIZE,
    values: (_u, splits) => sameDecimals(splits),
  };
}

/** Every label of an axis to the fewest decimals the finest of them needs, so
 * one axis never mixes `0.8` with `0.775`. */
function sameDecimals(splits: readonly number[]): string[] {
  let decimals = 0;
  while (
    decimals < SCALAR_DECIMALS &&
    splits.some(
      (split) =>
        Math.abs(Number(split.toFixed(decimals)) - split) > LABEL_TOLERANCE,
    )
  ) {
    decimals += 1;
  }
  return splits.map((split) => split.toFixed(decimals));
}

/** A range around the values with room either side, never narrower than
 * `MIN_SCALAR_SPAN`: with one value the axis still carries more than one number. */
export function paddedRange(min: number, max: number): [number, number] {
  const span = Math.max(max - min, MIN_SCALAR_SPAN);
  const padded = span * (1 + 2 * SCALAR_RANGE_PAD);
  const centre = (min + max) / 2;
  return [centre - padded / 2, centre + padded / 2];
}

/** A baseline over one generation: a short horizontal rule centred on it, at
 * the baseline's height, in canvas pixels. A mark the size of the data point
 * would hide the point; a rule crosses it and leaves it visible. */
const baselineRule: uPlot.Series.PathBuilder = (u, seriesIdx, idx0) => {
  const x = u.valToPos(u.data[0][idx0], "x", true);
  const y = u.valToPos(
    u.data[seriesIdx][idx0] as number,
    u.series[seriesIdx].scale ?? "y",
    true,
  );
  const half = BASELINE_RULE_HALF_WIDTH * (globalThis.devicePixelRatio || 1);
  const stroke = new Path2D();
  stroke.moveTo(x - half, y);
  stroke.lineTo(x + half, y);
  return { stroke, fill: null };
};

/** A chart's baseline: dashed, with no marker; over a single generation, which
 * a dashed line has no length through, the rule above instead. */
export function baselineSeries(
  palette: ChartPalette,
  label: string,
  generations: readonly number[],
): uPlot.Series {
  return {
    label,
    class: BASELINE_CLASS,
    value: scalarValue,
    stroke: palette.baseline,
    width: 1,
    dash: BASELINE_DASH,
    points: { show: false },
    ...(generations.length === 1 ? { paths: baselineRule } : {}),
  };
}

/** Returns `value` itself for as long as what it holds is unchanged, so a poll
 * that brings the same data again hands a chart's effect the same dependency
 * and nothing is torn down and rebuilt. JSON is the comparison: what the charts
 * are given is numbers, strings and nulls. */
export function useStable<T>(value: T): T {
  const held = useRef(value);
  if (JSON.stringify(held.current) !== JSON.stringify(value)) {
    held.current = value;
  }
  return held.current;
}

/** Keeps `chart` as wide as `host`, in both directions. Optional-called: jsdom
 * has no `ResizeObserver` and the charts must still mount there. */
export function followWidth(
  host: HTMLElement,
  chart: uPlot,
  height: number,
): () => void {
  if (typeof ResizeObserver === "undefined") return () => {};
  const observer = new ResizeObserver(() =>
    chart.setSize({ width: host.clientWidth, height }),
  );
  observer.observe(host);
  return () => observer.disconnect();
}
