import type uPlot from "uplot";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CHART_HEIGHT,
  type ChartPalette,
  BASELINE_CLASS,
  X_AXIS_ROOM,
  baselineSeries,
  generationAxis,
  generationSeries,
  valueAxis,
} from "../chartTheme";

/**
 * The sizes and options both charts hand the plotting library, held as values
 * because the layout itself cannot be measured here. What a person must find
 * in a browser follows from them: the plot area is the chart's height less the
 * x axis' room and the library's own padding.
 */

const PALETTE: ChartPalette = {
  series: "#1a6ba6",
  baseline: "#8a6400",
  axis: "#56564f",
  grid: "#c9c8c2",
  canary: "#d33682",
};

type Fn = (...args: unknown[]) => unknown;

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the x axis keeps its label in the room the tick numbers took", () => {
  // The library gives an unlabelled axis this much, and a label adds its own
  // `labelSize` on top: before the label existed, this was the whole of it.
  const LIBRARY_DEFAULT_AXIS_SIZE = 50;
  // Measured in a browser on the chart before the label: a 180 px chart had a
  // 113 px plot, so the library's own padding and rounding took 17 px.
  const MEASURED_PADDING = 17;
  const PLOT_BEFORE_THE_LABEL = 113;
  const CANARY_PLOT_AT_LEAST = 110;

  it("sizes the tick numbers and the label to the room the numbers alone took", () => {
    const axis = generationAxis(PALETTE, [1, 2, 3]);
    expect(axis.label).toBe("generation");
    expect(X_AXIS_ROOM).toBe(LIBRARY_DEFAULT_AXIS_SIZE);
    expect((axis.size as number) + (axis.labelSize as number)).toBe(
      X_AXIS_ROOM,
    );
  });

  it("leaves the numbers room for their ticks, their gap and one line of text", () => {
    const axis = generationAxis(PALETTE, [1, 2, 3]);
    // 10 px tick, 5 px gap, a 12 px font (about 14 px of glyphs).
    expect(axis.size).toBeGreaterThanOrEqual(10 + 5 + 14);
    // A bold 12 px label needs about this much.
    expect(axis.labelSize).toBeGreaterThanOrEqual(14);
  });

  it("is the same axis whatever the generations are", () => {
    const one = generationAxis(PALETTE, [4]);
    const many = generationAxis(PALETTE, [1, 2, 3, 4, 5, 6, 7]);
    expect([one.size, one.labelSize]).toEqual([many.size, many.labelSize]);
  });

  it("gives both charts one height, so each plot is at least as tall as the main one was", () => {
    expect(CHART_HEIGHT).toBe(180);
    const plot = CHART_HEIGHT - X_AXIS_ROOM - MEASURED_PADDING;
    expect(plot).toBeGreaterThanOrEqual(PLOT_BEFORE_THE_LABEL);
    expect(plot).toBeGreaterThanOrEqual(CANARY_PLOT_AT_LEAST);
  });
});

describe("the legend says which generation is under the pointer", () => {
  it("keeps the x series' row, named as the axis is and with nothing to hide it by", () => {
    const series = generationSeries();
    expect(series.label).toBe("generation");
    expect(series.class).toBeUndefined();
    expect(series.show).not.toBe(false);
  });

  it("writes the hovered generation as a whole number, and a dash when the pointer is off the plot", () => {
    const value = generationSeries().value as (
      u: unknown,
      v: number | null,
    ) => string;
    expect(value(null, 14)).toBe("14");
    expect(value(null, null)).toBe("--");
  });
});

describe("the y axis writes every label to one precision", () => {
  const labels = (splits: number[]): string[] =>
    (valueAxis(PALETTE).values as Fn)(null, splits) as string[];

  it("uses as many decimals as the finest label needs, for all of them", () => {
    expect(labels([0.775, 0.8])).toEqual(["0.775", "0.800"]);
    expect(labels([0.76, 0.78])).toEqual(["0.76", "0.78"]);
    expect(labels([0.8, 0.6])).toEqual(["0.8", "0.6"]);
  });

  it("reads a whole-number axis as whole numbers, as it did before", () => {
    expect(labels([0, 1])).toEqual(["0", "1"]);
    expect(labels([0.94, 0.95, 0.96, 0.97])).toEqual([
      "0.94",
      "0.95",
      "0.96",
      "0.97",
    ]);
  });

  it("ignores the float dust the library's splits carry, and stops at four decimals", () => {
    expect(labels([0.1 + 0.2, 0.7])).toEqual(["0.3", "0.7"]);
    expect(labels([0.123456, 0.2])).toEqual(["0.1235", "0.2000"]);
  });
});

describe("a baseline", () => {
  const baselineOf = (generations: number[]): uPlot.Series =>
    baselineSeries(PALETTE, "Baseline", generations);

  it("is a dashed line in the baseline colour with no marker of its own", () => {
    for (const generations of [[1], [1, 2, 3]]) {
      const series = baselineOf(generations);
      expect(series.label).toBe("Baseline");
      expect(series.stroke).toBe(PALETTE.baseline);
      expect(series.dash).toEqual([6, 4]);
      expect(series.width).toBe(1);
      expect(series.points).toEqual({ show: false });
    }
  });

  it("has no hover dot of its own, so it never covers the readings' rings", () => {
    expect(baselineOf([1, 2]).class).toBe(BASELINE_CLASS);
  });

  it("is the library's own line over several generations", () => {
    expect(baselineOf([1, 2, 3]).paths).toBeUndefined();
  });

  describe("over one generation, which a line has no length through", () => {
    class FakePath {
      moves: Array<[number, number]> = [];
      lines: Array<[number, number]> = [];
      moveTo(x: number, y: number): void {
        this.moves.push([x, y]);
      }
      lineTo(x: number, y: number): void {
        this.lines.push([x, y]);
      }
    }

    function rule(ratio: number): FakePath {
      vi.stubGlobal("Path2D", FakePath);
      vi.stubGlobal("devicePixelRatio", ratio);
      const build = baselineOf([3]).paths as Fn;
      const chart = {
        data: [[3], [0.5], [0.79]],
        series: [{}, {}, { scale: "y" }],
        valToPos: (value: number, scale: string, canvasPixels: boolean) => {
          expect(canvasPixels).toBe(true);
          return scale === "x" ? 100 * ratio : value * 1000 * ratio;
        },
      };
      const paths = build(chart, 2, 0, 0) as { stroke: FakePath };
      return paths.stroke;
    }

    it("is a short horizontal rule at the baseline's height, centred on the generation", () => {
      const stroke = rule(1);
      expect(stroke.moves).toHaveLength(1);
      expect(stroke.lines).toHaveLength(1);
      const [[fromX, fromY]] = stroke.moves;
      const [[toX, toY]] = stroke.lines;
      expect(fromY).toBe(toY);
      expect(fromY).toBe(790);
      expect((fromX + toX) / 2).toBe(100);
      expect(toX - fromX).toBeGreaterThan(14);
    });

    it("is as long on a screen with twice the pixels, in canvas pixels", () => {
      const [[fromX]] = rule(1).moves;
      const [[doubledFrom]] = rule(2).moves;
      const [[toX]] = rule(1).lines;
      const [[doubledTo]] = rule(2).lines;
      expect(doubledTo - doubledFrom).toBe(2 * (toX - fromX));
      expect(fromX).toBeLessThan(100);
    });
  });
});
