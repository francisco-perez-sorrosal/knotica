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

import { useEffect, useState } from "preact/hooks";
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

const AXIS_LABEL = "generation";
const MAX_GENERATION_TICKS = 12;
/** The text hover values carry: as many decimals as the status lines state. */
const SCALAR_DECIMALS = 4;
/** The narrowest span a scalar axis is drawn over, so one value has a scale. */
const MIN_SCALAR_SPAN = 0.02;
/** The share of the span left free on each side of the data. */
const SCALAR_RANGE_PAD = 0.15;
const MARKER_SIZE = 7;
const MARKER_WIDTH = 1.5;
const MISSING_VALUE = "--";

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

/** The legend's first entry: the generation, not a time. */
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
    splits: () => ticks,
    values: (_u, splits) => splits.map(String),
  };
}

export function valueAxis(palette: ChartPalette): uPlot.Axis {
  return { ...axisBase(palette), size: Y_AXIS_SIZE };
}

/** A range around the values with room either side, never narrower than
 * `MIN_SCALAR_SPAN`: with one value the axis still carries more than one number. */
export function paddedRange(min: number, max: number): [number, number] {
  const span = Math.max(max - min, MIN_SCALAR_SPAN);
  const padded = span * (1 + 2 * SCALAR_RANGE_PAD);
  const centre = (min + max) / 2;
  return [centre - padded / 2, centre + padded / 2];
}

/** A baseline is a dashed line, which has no length through one generation: it
 * is drawn as a mark there, and as the line alone once there are several. */
export function baselinePoints(
  palette: ChartPalette,
  generations: readonly number[],
): uPlot.Series.Points {
  if (generations.length !== 1) return { show: false };
  return {
    show: true,
    size: MARKER_SIZE,
    width: MARKER_WIDTH,
    stroke: palette.baseline,
    fill: palette.baseline,
  };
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
