import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import type { CanaryReport } from "../../../types";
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

/**
 * The card's two status lines. The server's `message` and `fix` are shown as
 * sent; the state is a word, never colour alone; the client formats numbers
 * the server sent and derives no state from them.
 */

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

describe("the alarm line, by state, in words", () => {
  it("fired: the word, the server's message verbatim, and a glyph beside them", () => {
    const { container } = render(<CanaryStatus canary={report(frozenFired)} />);
    const line = screen.getByText("Canary alarm fired");
    expect(line.closest("p")?.textContent).toContain(frozenFired.alarm.message);
    expect(container.querySelector("svg[aria-hidden='true']")).not.toBeNull();
    expect(container.querySelector("[data-state='fired']")).not.toBeNull();
  });

  it("quiet: the word and the message, and never a good-news glyph or tone", () => {
    const { container } = render(<CanaryStatus canary={report(frozenQuiet)} />);
    expect(screen.getByText("Canary alarm quiet")).toBeTruthy();
    expect(container.textContent).toContain(frozenQuiet.alarm.message);
    expect(container.querySelector("[data-tone='good']")).toBeNull();
  });

  it("unarmed: the word and the server's own reason sentence", () => {
    const { container } = render(
      <CanaryStatus canary={report(frozenUnarmed)} />,
    );
    expect(screen.getByText("Canary alarm unarmed")).toBeTruthy();
    expect(container.textContent).toContain(frozenUnarmed.alarm.message);
  });

  it("unloadable: names the reason, then the alarm's message", () => {
    const { container } = render(
      <CanaryStatus canary={report(unloadableSeal)} />,
    );
    expect(screen.getByText("Canary unloadable (seal)")).toBeTruthy();
    expect(container.textContent).toContain(unloadableSeal.alarm.message);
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

describe("the canary's facts line", () => {
  it("states the scalar, its band's spread, the baseline and the looks", () => {
    expect(canaryFactsLine(report(frozenQuiet))).toBe(
      "Canary 0.8960 ± 0.0061 · baseline 0.8920 · 14 looks",
    );
  });

  it("keeps the fix off this line: it has a line of its own", () => {
    expect(canaryFactsLine(report(frozenFired))).toBe(
      "Canary 0.8810 ± 0.0061 · baseline 0.8920 · 14 looks",
    );
  });

  it("states the baseline even before the first look", () => {
    const waiting = { ...frozenQuiet, scalar: null, looks: 0 };
    expect(canaryFactsLine(report(waiting))).toBe(
      "Canary: no look yet · baseline 0.8920",
    );
  });

  it("says no band is in use when there is none", () => {
    const withScalar = { ...frozenUnarmed, scalar: 0.88, looks: 2 };
    expect(canaryFactsLine(report(withScalar))).toBe(
      "Canary 0.8800 (no canary band in use) · 2 looks",
    );
  });

  it("says the adopted band is stale when it is", () => {
    const stale = {
      ...frozenQuiet,
      band: { ...frozenQuiet.band, state: "stale", reason: "canary-set" },
    };
    expect(canaryFactsLine(report(stale))).toBe(
      "Canary 0.8960 (no canary band in use: the adopted band is stale) · baseline 0.8920 · 14 looks",
    );
  });

  it("says there is no look yet instead of a number", () => {
    expect(canaryFactsLine(report(frozenUnarmed))).toBe("Canary: no look yet");
  });

  it("says no scored look yet when looks exist and none was scored", () => {
    const unscored = { ...frozenUnarmed, looks: 2 };
    expect(canaryFactsLine(report(unscored))).toBe(
      "Canary: no scored look yet · 2 looks",
    );
  });

  it("counts a single look in the singular", () => {
    const one = { ...frozenQuiet, looks: 1 };
    expect(canaryFactsLine(report(one))).toBe(
      "Canary 0.8960 ± 0.0061 · baseline 0.8920 · 1 look",
    );
  });

  it("says the looks are not counted when the manifest cannot be read", () => {
    expect(canaryFactsLine(report(unloadableManifest))).toBe(
      "Looks are not counted while its manifest cannot be read.",
    );
  });

  it("shows the looks of an unloadable canary that has them", () => {
    expect(canaryFactsLine(report(unloadableSeal))).toBe("14 looks");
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
